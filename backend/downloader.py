"""
ClipForge YouTube Downloader.

Provides URL validation, metadata retrieval, and video downloading using
the bundled yt-dlp binary (with fallback to yt-dlp Python API). Downloads the
best available quality up to 1080p, merges video + audio into a single MP4 container,
and reports progress via callback.
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import yt_dlp

from backend.config import APP_SETTINGS, FFMPEG_EXECUTABLE, YTDLP_EXECUTABLE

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
    """
    if not validate_url(url):
        raise ValueError(f"Invalid YouTube URL: {url}")

    # Primary: Standalone patched yt-dlp binary
    if YTDLP_EXECUTABLE and Path(YTDLP_EXECUTABLE).exists():
        try:
            cmd = [
                str(YTDLP_EXECUTABLE),
                "--dump-single-json",
                "--skip-download",
                "--no-warnings",
                "--no-playlist",
                url.strip(),
            ]
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=35,
            )
            if res.returncode == 0 and res.stdout.strip():
                info = json.loads(res.stdout.strip())
                return {
                    "title": info.get("title", "Untitled"),
                    "duration": float(info.get("duration", 0)),
                    "thumbnail": info.get("thumbnail", ""),
                    "channel": info.get("channel", info.get("uploader", "")),
                    "view_count": int(info.get("view_count", 0)),
                    "description": info.get("description", ""),
                    "upload_date": info.get("upload_date", ""),
                }
            else:
                logger.warning("yt-dlp binary returned non-zero (%d): %s", res.returncode, res.stderr[:200])
        except Exception as e:
            logger.warning("Failed metadata extraction via yt-dlp binary: %s", e)

    # Fallback: Python yt-dlp module with ignore_no_formats_error
    ydl_opts: Dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "no_color": True,
        "ignore_no_formats_error": True,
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

    # Primary: Standalone patched yt-dlp binary
    if YTDLP_EXECUTABLE and Path(YTDLP_EXECUTABLE).exists():
        if progress_callback:
            progress_callback(0.05, "Initializing video download stream...")

        cmd = [
            str(YTDLP_EXECUTABLE),
            "--format", "bestvideo[height<=1080]+bestaudio/best[height<=1080]/bestvideo+bestaudio/best",
            "--merge-output-format", "mp4",
            "--ffmpeg-location", str(FFMPEG_EXECUTABLE),
            "--no-playlist",
            "--newline",
            "--output", output_template,
            url.strip(),
        ]

        logger.info("Running yt-dlp download: %s", " ".join(cmd[:6]))
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            universal_newlines=True,
        )

        pct_re = re.compile(r"(\d+(?:\.\d+)?)%")
        stderr_lines = []

        if proc.stdout:
            for raw_line in iter(proc.stdout.readline, ""):
                line = raw_line.strip()
                if not line:
                    continue
                m = pct_re.search(line)
                if m and progress_callback:
                    try:
                        pct_val = float(m.group(1)) / 100.0
                        progress_callback(min(0.90, pct_val * 0.90), f"Downloading video ({int(pct_val * 100)}%)...")
                    except Exception:
                        pass
                elif "[Merger]" in line or "Merging" in line:
                    if progress_callback:
                        progress_callback(0.95, "Merging video and audio streams...")

        stdout, stderr = proc.communicate()
        if stderr:
            stderr_lines.append(stderr)

        if proc.returncode != 0:
            err_text = "".join(stderr_lines).lower()
            logger.warning("yt-dlp binary download error (code %d): %s", proc.returncode, err_text[:300])
            if any(k in err_text for k in ("private", "age", "unavailable", "not available", "precondition", "bot")):
                raise RuntimeError(
                    "This video is unavailable or restricted by YouTube. Please upload your authorized source video directly as an MP4."
                )
            raise RuntimeError(
                f"YouTube download failed: {stderr_lines[-1][:120] if stderr_lines else 'Process exited with error'}. "
                "Please upload your source video directly as an MP4."
            )

        # Locate output file
        final_file = out_path / f"{job_id}.mp4"
        if not final_file.exists():
            for f in out_path.iterdir():
                if f.stem.startswith(job_id) and f.suffix in (".mp4", ".mkv", ".webm"):
                    final_file = f
                    break

        if final_file and final_file.exists():
            if progress_callback:
                progress_callback(1.0, "Download complete.")
            return {
                "filepath": str(final_file),
                "file_path": str(final_file),
                "title": f"Video_{job_id}",
                "duration": 0.0,
                "resolution": "1080p",
            }

    # Fallback: Python yt-dlp API
    def _progress_hook(d: Dict[str, Any]) -> None:
        if progress_callback is None:
            return
        status = d.get("status", "")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes", 0)
            frac = min(downloaded / total, 1.0) if total > 0 else 0.0
            progress_callback(frac * 0.9, "Downloading video…")
        elif status == "finished":
            progress_callback(0.95, "Merging video and audio…")

    ydl_opts = {
        "format": "bestvideo[height<=1080]+bestaudio/best[height<=1080]/bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "outtmpl": output_template,
        "progress_hooks": [_progress_hook],
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "retries": 3,
        "ffmpeg_location": FFMPEG_EXECUTABLE,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True) or {}
    except Exception as exc:
        raise RuntimeError(
            "This video is unavailable or restricted by YouTube. Please upload your authorized source video directly as an MP4."
        ) from exc

    candidate = out_path / f"{job_id}.mp4"
    if candidate.exists():
        final_path = candidate
    else:
        final_path = None
        for f in out_path.iterdir():
            if f.stem.startswith(job_id) and f.suffix in (".mp4", ".mkv", ".webm"):
                final_path = f
                break

    if final_path is None or not final_path.exists():
        raise RuntimeError("Download appeared to succeed but the output file was not found.")

    if progress_callback:
        progress_callback(1.0, "Download complete.")

    return {
        "filepath": str(final_path),
        "file_path": str(final_path),
        "title": info.get("title", "Untitled"),
        "duration": float(info.get("duration", 0)),
        "resolution": f"{info.get('width', 1080)}x{info.get('height', 1920)}",
    }
