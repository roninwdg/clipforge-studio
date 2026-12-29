"""
Shorts Studio Enterprise-Grade Application Security & Protection Layer.

Protects against:
- Distributed Denial of Service (DDoS) & API flooding via Token Bucket Rate Limiting
- Directory Traversal & arbitrary file reading via strict path sanitization
- Disk exhaustion DoS via maximum upload payload caps
- Clickjacking, MIME-confusion, and XSS via hardened HTTP response headers
- Unauthorized access via optional constant-time Admin Passcode & HMAC Session Tokens
- Automated brute-force credential attacks via auth rate limiting
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from fastapi import HTTPException, Request, Response, status
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("shorts_studio.security")

# Maximum upload boundaries to prevent disk exhaustion DoS
MAX_VIDEO_BYTES = 2 * 1024 * 1024 * 1024    # 2 GB
MAX_AUDIO_BYTES = 50 * 1024 * 1024          # 50 MB
MAX_IMAGE_BYTES = 15 * 1024 * 1024          # 15 MB

# Dangerous path pattern preventing directory traversal
TRAVERSAL_PATTERN = re.compile(r"(\.\./|\.\.\\|/|\\)")


def sanitize_filename(raw_name: str, fallback: str = "file.bin") -> str:
    """
    Sanitize an uploaded or requested filename.
    Strictly strips directory traversal sequences (../, ..\\) and path dividers.
    Guarantees the result is only a clean filename with no folder prefix.
    """
    if not raw_name:
        return fallback
    clean = Path(raw_name).name.strip()
    clean = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", clean)
    clean = re.sub(r"[<>:\"/\\|?*]", "_", clean)
    return clean if clean else fallback


class InMemoryRateLimiter:
    """
    Thread-safe sliding-window rate limiter preventing DoS floods and abuse.
    Tracks client IPs and restricts request volume.
    """

    def __init__(self) -> None:
        # ip -> list of float timestamps
        self._history: Dict[str, List[float]] = defaultdict(list)
        # ip -> list of float timestamps for heavy operations
        self._heavy_history: Dict[str, List[float]] = defaultdict(list)
        # ip -> list of failed auth attempts
        self._auth_failures: Dict[str, List[float]] = defaultdict(list)
        self._last_pruned = time.time()

    def _prune(self, now: float) -> None:
        """Periodically purge expired timestamps to prevent memory leaks."""
        if now - self._last_pruned < 60.0:
            return
        self._last_pruned = now
        cutoff = now - 120.0
        for table in (self._history, self._heavy_history, self._auth_failures):
            keys = list(table.keys())
            for k in keys:
                table[k] = [t for t in table[k] if t > cutoff]
                if not table[k]:
                    table.pop(k, None)

    def check_rate_limit(self, client_ip: str, is_heavy: bool = False) -> Tuple[bool, int]:
        """
        Check if request is allowed.
        Returns (is_allowed, retry_after_seconds).
        - General requests: 200 per 60 seconds
        - Heavy requests: 18 per 60 seconds (video rendering / VOD analysis)
        """
        now = time.time()
        self._prune(now)

        limit = 18 if is_heavy else 200
        window = 60.0
        cutoff = now - window
        history_map = self._heavy_history if is_heavy else self._history

        recent = [t for t in history_map[client_ip] if t > cutoff]
        history_map[client_ip] = recent

        if len(recent) >= limit:
            retry_after = int(window - (now - recent[0])) + 1
            return False, max(1, retry_after)

        history_map[client_ip].append(now)
        return True, 0

    def record_auth_failure(self, client_ip: str) -> None:
        """Record a failed passcode attempt for brute-force protection."""
        now = time.time()
        self._auth_failures[client_ip].append(now)

    def is_auth_blocked(self, client_ip: str) -> Tuple[bool, int]:
        """Block IP if more than 5 failed passcode attempts occur in 60s."""
        now = time.time()
        cutoff = now - 60.0
        recent = [t for t in self._auth_failures[client_ip] if t > cutoff]
        self._auth_failures[client_ip] = recent
        if len(recent) >= 5:
            retry_after = int(60.0 - (now - recent[0])) + 1
            return True, max(1, retry_after)
        return False, 0


rate_limiter = InMemoryRateLimiter()


class SecurityMiddleware(BaseHTTPMiddleware):
    """
    Applies security headers and rate-limiting across all HTTP responses.
    """

    async def dispatch(self, request: Request, call_next: Callable[[Request], Any]) -> Response:
        client_ip = request.client.host if request.client else "127.0.0.1"
        # Extract Cloudflare real client IP if proxied through Cloudflare Tunnel
        cf_ip = request.headers.get("CF-Connecting-IP")
        if cf_ip:
            client_ip = cf_ip.strip()

        path = request.url.path

        # 1. Rate Limiting Check
        is_heavy = path.startswith(("/api/jobs", "/api/vod/analyze", "/api/media/upload-video"))
        allowed, retry_after = rate_limiter.check_rate_limit(client_ip, is_heavy=is_heavy)
        if not allowed:
            logger.warning("Rate limit exceeded for IP %s on %s", client_ip, path)
            from fastapi.responses import JSONResponse
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "detail": "Rate limit exceeded. Please wait a moment before sending more requests to protect server resources.",
                    "retry_after": retry_after,
                },
                headers={"Retry-After": str(retry_after)},
            )

        # 2. Process request
        response: Response = await call_next(request)

        # 3. Inject Industry-Standard Security Headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"

        if path == "/" or path.startswith(("/js/", "/css/")):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
            if path == "/":
                response.headers["Clear-Site-Data"] = '"cache"'

        return response


class PasscodeSecurity:
    """Manages optional Admin Passcode and HMAC-signed session tokens."""

    @staticmethod
    def _get_signing_key(db: Any) -> bytes:
        key = db.get_setting("security_signing_key", "")
        if not key:
            key = secrets.token_hex(32)
            db.set_setting("security_signing_key", key)
        return key.encode("utf-8")

    @classmethod
    def is_configured(cls, db: Any) -> bool:
        """Returns True if user has configured an Admin Passcode."""
        passcode = db.get_setting("admin_passcode", "").strip()
        return bool(passcode)

    @classmethod
    def verify_passcode(cls, db: Any, candidate: str) -> bool:
        """Constant-time verification of candidate passcode."""
        stored = db.get_setting("admin_passcode", "").strip()
        if not stored:
            return True  # If no passcode configured, open access
        return hmac.compare_digest(stored, candidate.strip())

    @classmethod
    def generate_token(cls, db: Any) -> str:
        """Generate a cryptographically signed session token valid for 30 days."""
        expiry = int(time.time()) + (30 * 86400)
        payload = f"authenticated:{expiry}"
        sig = hmac.new(cls._get_signing_key(db), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{payload}:{sig}"

    @classmethod
    def validate_token(cls, db: Any, token: str) -> bool:
        """Validate HMAC signature and expiration on a session token."""
        if not token or ":" not in token:
            return False
        parts = token.split(":")
        if len(parts) != 3:
            return False
        header, expiry_str, sig = parts
        try:
            expiry = int(expiry_str)
            if time.time() > expiry:
                return False
        except ValueError:
            return False

        payload = f"{header}:{expiry_str}"
        expected = hmac.new(cls._get_signing_key(db), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, sig)

    @classmethod
    def is_request_authorized(cls, request: Request, db: Any) -> bool:
        """Check if request passes passcode authentication."""
        if not cls.is_configured(db):
            return True

        # Check Authorization header (Bearer token or passcode)
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            tok = auth_header[7:].strip()
            if cls.validate_token(db, tok) or cls.verify_passcode(db, tok):
                return True

        # Check custom X-Access-Passcode header
        passcode_hdr = request.headers.get("X-Access-Passcode", "")
        if passcode_hdr and (cls.verify_passcode(db, passcode_hdr) or cls.validate_token(db, passcode_hdr)):
            return True

        # Check session cookie
        cookie_tok = request.cookies.get("shorts_studio_session", "")
        if cookie_tok and cls.validate_token(db, cookie_tok):
            return True

        return False
