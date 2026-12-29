"""
Cloudflare Tunnel Manager for Shorts Studio.

Enables secure, zero-config Cloudflare Tunnels (trycloudflare.com) to provide:
- Enterprise-grade Layer 3, 4, and 7 Anti-DDoS mitigation
- Residential origin IP masking (hides user IP from attackers)
- Zero open router ports (no port-forwarding needed)
- Free edge SSL/TLS encryption for multi-device access anywhere
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import CLOUDFLARED_EXECUTABLE, DATA_DIR, PROJECT_ROOT

logger = logging.getLogger("shorts_studio.tunnel")

STATUS_FILE = DATA_DIR / "tunnel_status.json"
TUNNEL_URL_REGEX = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")


def _is_pid_alive(pid: int) -> bool:
    """Check if process with given PID is currently alive on Windows or Linux."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        exit_code = ctypes.c_ulong()
        success = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return bool(success and exit_code.value == STILL_ACTIVE)
    else:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


class TunnelManager:
    """Manages the lifecycle and status of the Cloudflare Tunnel."""

    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._url: Optional[str] = None
        self._started_at: Optional[float] = None
        self._logs: List[str] = []
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None

    @property
    def is_available(self) -> bool:
        """Returns True if cloudflared binary is found on disk."""
        return bool(CLOUDFLARED_EXECUTABLE and os.path.isfile(CLOUDFLARED_EXECUTABLE))

    def _save_status_file(self, running: bool, url: Optional[str], pid: Optional[int]) -> None:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            status_data = {
                "running": running,
                "url": url or "",
                "pid": pid,
                "started_at": self._started_at,
                "updated_at": time.time(),
            }
            with open(STATUS_FILE, "w", encoding="utf-8") as f:
                json.dump(status_data, f, indent=2)
        except Exception as e:
            logger.warning("Failed to save tunnel status file: %s", e)

    def _read_status_file(self) -> Optional[Dict[str, Any]]:
        try:
            if STATUS_FILE.exists():
                with open(STATUS_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return None

    def _read_output(self, proc: subprocess.Popen) -> None:
        """Background worker reading cloudflared log lines to extract tunnel URL."""
        try:
            # cloudflared logs primarily to stderr
            stream = proc.stderr if proc.stderr else proc.stdout
            if not stream:
                return

            for line in iter(stream.readline, ""):
                if not line:
                    break
                clean_line = line.strip()
                with self._lock:
                    self._logs.append(clean_line)
                    if len(self._logs) > 100:
                        self._logs.pop(0)

                match = TUNNEL_URL_REGEX.search(clean_line)
                if match:
                    found_url = match.group(0)
                    with self._lock:
                        self._url = found_url
                    logger.info("Cloudflare Secure Tunnel active: %s", found_url)
                    self._save_status_file(True, found_url, proc.pid)

            proc.wait()
        except Exception as e:
            logger.warning("Tunnel reader encountered error: %s", e)
        finally:
            with self._lock:
                if self._proc == proc:
                    self._proc = None
                    self._url = None
                    self._started_at = None
            self._save_status_file(False, "", None)

    def start_tunnel(self, port: int = 8000, wait_for_url: float = 12.0) -> Dict[str, Any]:
        """
        Start the Cloudflare Quick Tunnel forwarding to http://127.0.0.1:{port}.
        Returns status dictionary.
        """
        if not self.is_available:
            return {
                "success": False,
                "error": "cloudflared binary not found in bin/ or system PATH.",
                "url": "",
                "running": False,
            }

        with self._lock:
            if self._proc and self._proc.poll() is None:
                return {
                    "success": True,
                    "url": self._url or "",
                    "running": True,
                    "pid": self._proc.pid,
                    "message": "Tunnel is already running.",
                }

        cmd = [
            CLOUDFLARED_EXECUTABLE,
            "tunnel",
            "--url",
            f"http://127.0.0.1:{port}",
            "--no-autoupdate",
        ]

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            with self._lock:
                self._proc = proc
                self._started_at = time.time()
                self._url = None
                self._logs = []

            t = threading.Thread(target=self._read_output, args=(proc,), daemon=True)
            t.start()
            self._thread = t

            # Wait briefly for URL extraction
            deadline = time.time() + wait_for_url
            while time.time() < deadline:
                if proc.poll() is not None:
                    # Exited prematurely
                    return {
                        "success": False,
                        "error": "Tunnel process terminated unexpectedly. Check logs.",
                        "logs": self._logs[-5:],
                        "running": False,
                    }
                with self._lock:
                    if self._url:
                        return {
                            "success": True,
                            "url": self._url,
                            "running": True,
                            "pid": proc.pid,
                            "message": "Cloudflare Tunnel successfully established.",
                        }
                time.sleep(0.5)

            return {
                "success": True,
                "url": self._url or "",
                "running": proc.poll() is None,
                "pid": proc.pid,
                "message": "Tunnel starting up, URL will appear shortly.",
            }
        except Exception as e:
            logger.error("Failed to launch cloudflared: %s", e)
            return {
                "success": False,
                "error": str(e),
                "running": False,
            }

    def stop_tunnel(self) -> Dict[str, Any]:
        """Stop the running Cloudflare Tunnel."""
        with self._lock:
            proc = self._proc
            self._proc = None
            self._url = None
            self._started_at = None

        if proc and proc.poll() is None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
            except Exception as e:
                logger.warning("Error stopping tunnel process: %s", e)

        # Also check status file in case another runner process owned it
        saved = self._read_status_file()
        if saved and saved.get("pid"):
            saved_pid = saved["pid"]
            if _is_pid_alive(saved_pid):
                try:
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/F", "/PID", str(saved_pid)], capture_output=True)
                    else:
                        os.kill(saved_pid, 9)
                except Exception:
                    pass

        self._save_status_file(False, "", None)
        return {"success": True, "message": "Tunnel stopped."}

    def get_status(self) -> Dict[str, Any]:
        """Check active status of Cloudflare Tunnel."""
        # 1. In-process check
        with self._lock:
            if self._proc and self._proc.poll() is None:
                return {
                    "available": self.is_available,
                    "running": True,
                    "url": self._url or "",
                    "pid": self._proc.pid,
                    "started_at": self._started_at,
                    "ddos_protection": True,
                    "origin_cloaked": True,
                    "logs": self._logs[-10:],
                }

        # 2. Status file check (in case run via tunnel.py CLI)
        saved = self._read_status_file()
        if saved and saved.get("running") and saved.get("pid"):
            pid = saved["pid"]
            if _is_pid_alive(pid):
                return {
                    "available": self.is_available,
                    "running": True,
                    "url": saved.get("url", ""),
                    "pid": pid,
                    "started_at": saved.get("started_at"),
                    "ddos_protection": True,
                    "origin_cloaked": True,
                    "logs": [],
                }
            else:
                # Process died; clean up stale file
                self._save_status_file(False, "", None)

        return {
            "available": self.is_available,
            "running": False,
            "url": "",
            "pid": None,
            "started_at": None,
            "ddos_protection": False,
            "origin_cloaked": False,
            "logs": [],
        }


# Singleton instance
tunnel_manager = TunnelManager()
