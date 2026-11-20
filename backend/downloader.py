"""
ClipForge YouTube Downloader.

Provides URL validation, metadata retrieval, and video downloading using
the yt-dlp Python API.  Downloads the best available quality up to 1080p,
merges video + audio into a single MP4 container, and reports progress
via an async callback.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import yt_dlp

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# URL validation
# ---------------------------------------------------------------------------

_YOUTUBE_URL_RE = re.compile(
    r"^(https?://)?(www\.)?"
    r"(youtube\.com/(watch\?v=|embed/|v/|shorts/)"
    r"|youtu\.be/)"
    r"[A-Za-z0-9_\-]{11}"
)


def validate_url(url: str) -> bool:
    """
    Check whether *url* looks like a valid YouTube video URL.

    Supports:
      - https://www.youtube.com/watch?v=XXXXXXXXXXX
      - https://youtu.be/XXXXXXXXXXX
      - https://www.youtube.com/embed/XXXXXXXXXXX
      - https://www.youtube.com/shorts/XXXXXXXXXXX

    Returns ``True`` if the pattern matches; does **not** verify the video
    actually exists.
    """
    if not url or not isinstance(url, str):
        return False
    return bool(_YOUTUBE_URL_RE.search(url.strip()))


# ---------------------------------------------------------------------------
# Video info (no download)
# ---------------------------------------------------------------------------

def get_video_info(url: str) -> Dict[str, Any]:
    """
    Fetch video metadata without downloading the media.

    Returns a dict with keys:
      - ``title``        (str)
      - ``duration``     (float, seconds)
      - ``thumbnail``    (str, URL)
      - ``channel``      (str)
      - ``view_count``   (int)
      - ``description``  (str)
      - ``upload_date``  (str)

    Raises ``ValueError`` for invalid URLs and ``RuntimeError`` for
    yt-dlp extraction errors (private video, age-restricted, etc.).
    """
    if not validate_url(url):
        raise ValueError(f"Invalid YouTube URL: {url}")

    ydl_opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "no_color": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info: Dict[str, Any] = ydl.extract_info(url, download=False) or {}
    except yt_dlp.utils.DownloadError as exc:
        raise RuntimeError(f"Failed to retrieve video info: {exc}") from exc

    return {
        "title": info.get("title", "Untitled"),
        "duration": float(info.get("duration", 0)),
        "thumbnail": info.get("thumbnail", ""),
        "channel": info.get("channel", info.get("uploader", "")),
        "view_count": int(info.get("view_count", 0)),
        "description": info.get("description", ""),
        "upload_date": info.get("upload_date", ""),
    }


# ---------------------------------------------------------------------------
# Video download
# ---------------------------------------------------------------------------

def download_video(
    url: str,
    output_dir: Optional[str | Path] = None,
    job_id: Optional[str] = None,
    progress_callback: Optional[Callable[[float, str], None]] = None,
) -> Dict[str, Any]:
    from backend.config import APP_SETTINGS, FFMPEG_EXECUTABLE
    from uuid import uuid4

    if not validate_url(url):
        raise ValueError(f"Invalid YouTube URL: {url}")

    if output_dir is None:
        output_dir = APP_SETTINGS.download_dir
    if job_id is None:
        job_id = str(uuid4())[:8]

    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    output_template = str(out_path / f"{job_id}.%(ext)s")

    # ---- progress hook --------------------------------------------------
    def _progress_hook(d: Dict[str, Any]) -> None:
        if progress_callback is None:
            return

        status = d.get("status", "")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes", 0)
            if total > 0:
                frac = min(downloaded / total, 1.0)
            else:
                frac = 0.0
            # Scale download progress to 0-0.9 (reserve 0.9-1.0 for merge)
            progress_callback(frac * 0.9, "Downloading video…")
        elif status == "finished":
            progress_callback(0.95, "Merging video and audio…")
        elif status == "error":
            logger.error("yt-dlp reported an error during download.")

    # ---- yt-dlp options -------------------------------------------------
    ydl_opts: Dict[str, Any] = {
        "format": (
            "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]"
            "/bestvideo[height<=1080]+bestaudio"
            "/best[height<=1080]"
            "/best"
        ),
        "merge_output_format": "mp4",
        "outtmpl": output_template,
        "progress_hooks": [_progress_hook],
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "retries": 3,
        "fragment_retries": 3,
        "ffmpeg_location": FFMPEG_EXECUTABLE,
        "postprocessors": [
            {
                "key": "FFmpegVideoConvertor",
                "preferedformat": "mp4",
            }
        ],
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info: Dict[str, Any] = ydl.extract_info(url, download=True) or {}
    except yt_dlp.utils.DownloadError as exc:
        _msg = str(exc).lower()
        if "private" in _msg:
            raise RuntimeError("This video is private. Please upload your authorized source video directly as an MP4.") from exc
        if "age" in _msg:
            raise RuntimeError("This video is age-restricted and requires login. Please upload the source video directly as an MP4.") from exc
        if "unavailable" in _msg or "not available" in _msg:
            raise RuntimeError("This video is unavailable or restricted by YouTube. Please upload your authorized source video directly as an MP4.") from exc
        raise RuntimeError(f"YouTube extraction failed: {exc}. Please upload your source video directly as an MP4.") from exc
    except Exception as exc:
        raise RuntimeError(f"Unexpected error during download: {exc}. Please upload your source video directly as an MP4.") from exc

    # ---- Locate the final file ------------------------------------------
    final_path: Optional[Path] = None

    # yt-dlp may have already merged to .mp4
    candidate = out_path / f"{job_id}.mp4"
    if candidate.exists():
        final_path = candidate
    else:
        # Fallback: look for any file starting with job_id
        for f in out_path.iterdir():
            if f.stem.startswith(job_id) and f.suffix in (".mp4", ".mkv", ".webm"):
                final_path = f
                break

    if final_path is None or not final_path.exists():
        raise RuntimeError(
            "Download appeared to succeed but the output file was not found."
        )

    # Determine resolution string
    width = info.get("width", 0)
    height = info.get("height", 0)
    resolution = f"{width}x{height}" if width and height else "unknown"

    if progress_callback:
        progress_callback(1.0, "Download complete.")

    return {
        "filepath": str(final_path),
        "file_path": str(final_path),
        "title": info.get("title", "Untitled"),
        "duration": float(info.get("duration", 0)),
        "resolution": resolution,
    }
