"""
ClipForge YouTube Data API v3 Integration.

Provides:
- Google OAuth 2.0 authorization flow (offline access, refresh token store)
- Channel connectivity status and profile inspection
- Resumable video uploads with Shorts metadata (title, description, tags, category 24)
- Configurable privacy status (private, unlisted, public)
- Duplicate upload prevention and daily quota management
- Real-time upload progress tracking
"""

from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import Flow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

logger = logging.getLogger(__name__)

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


class YouTubeService:
    """Manages YouTube OAuth and video uploads via YouTube Data API v3."""

    @classmethod
    def get_auth_url(
        cls,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        db: Optional[Any] = None,
    ) -> Dict[str, str]:
        """Construct Google OAuth 2.0 authorization URL with PKCE verifier."""
        if not client_id or not client_secret:
            raise ValueError("YouTube Client ID and Client Secret are required. Configure them in Settings.")

        client_config = {
            "web": {
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        }

        # autogenerate_code_verifier=True creates PKCE code_verifier and code_challenge
        flow = Flow.from_client_config(
            client_config,
            scopes=YOUTUBE_SCOPES,
            redirect_uri=redirect_uri,
            autogenerate_code_verifier=True,
        )

        auth_url, state = flow.authorization_url(
            access_type="offline",
            include_granted_scopes="true",
            prompt="consent",
        )

        code_verifier = flow.code_verifier or ""
        logger.info(
            "Generated OAuth authorization URL with PKCE. State length: %d, Verifier present: %s",
            len(state) if state else 0,
            bool(code_verifier),
        )

        # Persist state -> code_verifier mapping in database
        if db is not None and state and code_verifier:
            db.save_oauth_state(state, code_verifier)
            logger.info("Persisted PKCE code_verifier in database for OAuth state.")

        return {
            "auth_url": auth_url,
            "state": state,
            "code_verifier": code_verifier,
        }

    @classmethod
    def exchange_code_and_save(
        cls,
        db: Any,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        code: str,
        state: Optional[str] = None,
        code_verifier: Optional[str] = None,
    ) -> Dict[str, str]:
        """Exchange authorization code for tokens using original PKCE verifier and store in database."""
        # 1. Resolve the original code_verifier
        resolved_verifier = code_verifier or ""
        if not resolved_verifier and state:
            db_verifier = db.get_oauth_verifier(state)
            if db_verifier:
                resolved_verifier = db_verifier
                logger.info("Retrieved PKCE code_verifier from database via OAuth state.")

        logger.info(
            "Exchanging authorization code. Has state: %s, Has verifier: %s",
            bool(state),
            bool(resolved_verifier),
        )

        client_config = {
            "web": {
                "client_id": client_id.strip(),
                "client_secret": client_secret.strip(),
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        }

        # If a verifier was used, supply it and disable auto-generating a new one
        flow_kwargs: Dict[str, Any] = {
            "redirect_uri": redirect_uri,
            "autogenerate_code_verifier": False,
        }
        if state:
            flow_kwargs["state"] = state
        if resolved_verifier:
            flow_kwargs["code_verifier"] = resolved_verifier

        flow = Flow.from_client_config(
            client_config,
            scopes=YOUTUBE_SCOPES,
            **flow_kwargs,
        )

        # Execute token exchange with the verifier
        fetch_kwargs: Dict[str, Any] = {"code": code}
        if resolved_verifier:
            fetch_kwargs["code_verifier"] = resolved_verifier

        flow.fetch_token(**fetch_kwargs)
        credentials = flow.credentials

        refresh_token = credentials.refresh_token or ""
        access_token = credentials.token or ""

        # Query channel identity
        channel_title = "Connected Channel"
        channel_id = ""
        try:
            youtube = build("youtube", "v3", credentials=credentials)
            res = youtube.channels().list(mine=True, part="snippet").execute()
            items = res.get("items", [])
            if items:
                channel_title = items[0]["snippet"]["title"]
                channel_id = items[0]["id"]
        except Exception as e:
            logger.warning("Could not fetch channel details: %s", e)

        # Update database settings
        db.update_settings({
            "youtube_client_id": client_id.strip(),
            "youtube_client_secret": client_secret.strip(),
            "youtube_refresh_token": refresh_token,
            "youtube_channel_name": channel_title,
            "youtube_channel_id": channel_id,
        })

        return {
            "channel_title": channel_title,
            "channel_id": channel_id,
            "has_refresh_token": bool(refresh_token),
        }

    @classmethod
    def get_authenticated_service(cls, db: Any) -> Tuple[Optional[Any], str]:
        """
        Construct an authorized googleapiclient service using saved refresh token.
        Returns (service, error_message).
        """
        client_id = db.get_setting("youtube_client_id", "")
        client_secret = db.get_setting("youtube_client_secret", "")
        refresh_token = db.get_setting("youtube_refresh_token", "")

        if not client_id or not client_secret or not refresh_token:
            return None, "YouTube credentials not configured. Please connect your channel in Settings."

        creds = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri="https://oauth2.googleapis.com/token",
            client_id=client_id,
            client_secret=client_secret,
            scopes=YOUTUBE_SCOPES,
        )

        try:
            creds.refresh(Request())
            service = build("youtube", "v3", credentials=creds)
            return service, ""
        except Exception as e:
            err_str = str(e)
            logger.error("Failed to refresh YouTube OAuth credentials: %s", err_str)
            if "invalid_grant" in err_str.lower():
                return None, "YouTube OAuth refresh token expired or was revoked. Please click 'Reconnect Channel' in Settings."
            return None, f"Could not authenticate with YouTube: {err_str}. Please verify internet access and re-authorize in Settings."

    @classmethod
    def test_connection(cls, db: Any) -> Dict[str, Any]:
        """Verify stored credentials by actively refreshing token and querying channel info."""
        service, err = cls.get_authenticated_service(db)
        if not service:
            return {
                "success": False,
                "error": err,
                "connected": False,
            }

        try:
            res = service.channels().list(mine=True, part="snippet").execute()
            items = res.get("items", [])
            channel_title = items[0]["snippet"]["title"] if items else "Connected Channel"
            channel_id = items[0]["id"] if items else ""

            db.update_settings({
                "youtube_channel_name": channel_title,
                "youtube_channel_id": channel_id,
            })

            return {
                "success": True,
                "connected": True,
                "channel_name": channel_title,
                "channel_id": channel_id,
                "message": f"Channel '{channel_title}' connected and verified successfully!",
            }
        except Exception as e:
            return {
                "success": False,
                "connected": False,
                "error": f"Channel verification failed: {e}",
            }

    @classmethod
    def get_channel_status(cls, db: Any) -> Dict[str, Any]:
        """Return connectivity state and today's upload statistics."""
        channel_name = db.get_setting("youtube_channel_name", "")
        channel_id = db.get_setting("youtube_channel_id", "")
        refresh_token = db.get_setting("youtube_refresh_token", "")
        limit_str = db.get_setting("daily_upload_limit", "5")
        try:
            daily_limit = int(limit_str)
        except ValueError:
            daily_limit = 5

        today_count = db.count_today_uploads()
        is_connected = bool(refresh_token and channel_name)

        return {
            "connected": is_connected,
            "channel_name": channel_name if is_connected else "Not Connected",
            "channel_id": channel_id,
            "today_uploads": today_count,
            "daily_limit": daily_limit,
            "can_upload": is_connected and (today_count < daily_limit),
        }

    @classmethod
    def upload_short(
        cls,
        db: Any,
        job_id: str,
        video_path: str | Path,
        title: str,
        description: str,
        tags: str = "",
        privacy_status: str = "private",
        progress_callback: Optional[Callable[[float, str], None]] = None,
        publish_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Upload a completed vertical MP4 to YouTube Shorts using resumable upload.
        Supports instant publishing (private/unlisted/public) or scheduled release (publishAt).
        Prevents duplicate uploads of the same job.
        """
        # 1. Duplicate check
        existing_uploads = [
            u for u in db.list_uploads() if u.get("job_id") == job_id and u.get("status") == "success"
        ]
        if existing_uploads:
            prev = existing_uploads[0]
            logger.info("Job %s already uploaded to YouTube: %s", job_id, prev["youtube_video_url"])
            return {
                "success": True,
                "video_id": prev["youtube_video_id"],
                "video_url": prev["youtube_video_url"],
                "scheduled": bool(prev.get("scheduled_at")),
                "scheduled_at": prev.get("scheduled_at", ""),
                "duplicate_prevented": True,
            }

        # 2. Daily limit check
        channel_status = cls.get_channel_status(db)
        if not channel_status["connected"]:
            raise RuntimeError("YouTube channel is not connected. Please authorize in Settings.")

        if channel_status["today_uploads"] >= channel_status["daily_limit"]:
            raise RuntimeError(
                f"Daily YouTube upload limit reached ({channel_status['today_uploads']}/{channel_status['daily_limit']}). "
                "Adjust limit in Settings or wait until tomorrow."
            )

        # 3. Authenticate
        youtube, auth_err = cls.get_authenticated_service(db)
        if not youtube:
            raise RuntimeError(auth_err or "Could not authenticate with YouTube. Please re-authorize your channel in Settings.")

        video_file = Path(video_path)
        if not video_file.exists():
            raise FileNotFoundError(f"Video file to upload not found: {video_path}")

        # Ensure title has around 3-4 hashtags within strictly <= 100 characters
        from backend.ai_metadata import format_shorts_title
        clean_desc = re.sub(r"(?i)\n*Footage\s*/\s*Source\s*Attribution:[^\n]*", "", description)
        clean_desc = re.sub(r"(?i)\n*License:[^\n]*", "", clean_desc).strip()
        clean_desc = re.sub(r"(?i)Subscribe for daily vertical shorts!?\s*", "", clean_desc).strip()

        # Keep description short and punchy (1-2 sentence hook + clean hashtags)
        desc_paragraphs = [p.strip() for p in clean_desc.split("\n\n") if p.strip()]
        if len(desc_paragraphs) > 2:
            hook_part = desc_paragraphs[0]
            tag_part = desc_paragraphs[-1] if "#" in desc_paragraphs[-1] else ""
            clean_desc = f"{hook_part}\n\n{tag_part}".strip() if tag_part else hook_part

        job_mode = ""
        if db:
            try:
                job_obj = db.get_job(job_id)
                if job_obj:
                    job_mode = job_obj.get("mode", "")
            except Exception:
                pass

        upload_title = format_shorts_title(title, content_text=f"{title} {clean_desc}", mode=job_mode)

        tag_list = [t.strip() for t in tags.split(",") if t.strip()]
        if "Shorts" not in tag_list:
            tag_list.append("Shorts")

        status_body: Dict[str, Any] = {
            "selfDeclaredMadeForKids": False,
        }
        if publish_at:
            # YouTube API mandates privacyStatus must be 'private' when publishAt schedule is set
            status_body["privacyStatus"] = "private"
            status_body["publishAt"] = publish_at
        else:
            status_body["privacyStatus"] = privacy_status

        body = {
            "snippet": {
                "title": upload_title,
                "description": clean_desc[:5000],
                "tags": tag_list[:25],
                "categoryId": "24",  # Entertainment
            },
            "status": status_body,
        }

        if progress_callback:
            progress_callback(0.1, "Initiating resumable upload session...")

        media = MediaFileUpload(
            str(video_file),
            chunksize=1024 * 1024 * 2,  # 2MB chunks
            resumable=True,
            mimetype="video/mp4",
        )

        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=media,
        )

        response = None
        retries = 0
        max_retries = 5

        while response is None:
            try:
                status, response = request.next_chunk()
                if status:
                    pct = float(status.progress())
                    logger.info("Upload progress: %.1f%%", pct * 100)
                    if progress_callback:
                        progress_callback(0.1 + (pct * 0.8), f"Uploading to YouTube: {int(pct * 100)}%...")
            except HttpError as e:
                if e.resp.status in [500, 502, 503, 504] and retries < max_retries:
                    retries += 1
                    sleep_sec = 2 ** retries
                    logger.warning("Upload transient error %s. Retrying in %ds...", e, sleep_sec)
                    time.sleep(sleep_sec)
                else:
                    err_msg = f"YouTube API Error ({e.resp.status}): {e.content.decode('utf-8', errors='ignore')}"
                    logger.error(err_msg)
                    db.record_upload(job_id, "", "", title, privacy_status, status="failed", error=err_msg)
                    raise RuntimeError(err_msg)
            except Exception as e:
                err_msg = f"Upload connection error: {e}"
                logger.error(err_msg)
                db.record_upload(job_id, "", "", title, privacy_status, status="failed", error=err_msg)
                raise RuntimeError(err_msg)

        video_id = response.get("id")
        video_url = f"https://youtube.com/shorts/{video_id}"
        logger.info("Video uploaded successfully! ID: %s, URL: %s", video_id, video_url)

        # Record upload in DB
        db.record_upload(
            job_id=job_id,
            youtube_video_id=video_id,
            youtube_video_url=video_url,
            title=upload_title,
            privacy_status=privacy_status if not publish_at else f"scheduled ({publish_at})",
            status="success",
            scheduled_at=publish_at or "",
        )

        pub_message = f"Scheduled for YouTube release ({publish_at})" if publish_at else f"Published to YouTube ({privacy_status})"
        # Update job record
        db.update_job(job_id, {
            "status": "published",
            "progress": 1.0,
            "message": pub_message,
            "youtube_video_id": video_id,
            "youtube_video_url": video_url,
        })

        if progress_callback:
            progress_callback(1.0, f"Published to YouTube! {video_url}")

        return {
            "success": True,
            "video_id": video_id,
            "video_url": video_url,
            "scheduled": bool(publish_at),
            "scheduled_at": publish_at,
            "duplicate_prevented": False,
        }
