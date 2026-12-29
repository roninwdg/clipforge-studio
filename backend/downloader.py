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

from backend.config import APP_SETTINGS, FFMPEG_EXECUTABLE, NODE_EXECUTABLE, YTDLP_EXECUTABLE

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
            ]
            if NODE_EXECUTABLE and Path(NODE_EXECUTABLE).exists():
                cmd.extend(["--no-js-runtimes", "--js-runtimes", f"node:{NODE_EXECUTABLE}"])
            cmd.append(url.strip())
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=35,
            )
            if res.returncode == 0 and res.stdout.strip():
                stdout_str = res.stdout.strip()
                s_idx = stdout_str.find("{")
                e_idx = stdout_str.rfind("}")
                if s_idx != -1 and e_idx != -1:
                    info = json.loads(stdout_str[s_idx : e_idx + 1])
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
    start_time: Optional[float] = None,
    end_time: Optional[float] = None,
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
    has_section = (
        start_time is not None
        and end_time is not None
        and float(end_time) > float(start_time)
    )

    # Primary: Standalone patched yt-dlp binary
    if YTDLP_EXECUTABLE and Path(YTDLP_EXECUTABLE).exists():
        if progress_callback:
            if has_section:
                progress_callback(0.05, f"Connecting and seeking to {start_time:.0f}s - {end_time:.0f}s...")
            else:
                progress_callback(0.05, "Initializing video download stream...")

        cmd = [
            str(YTDLP_EXECUTABLE),
            "--format", "bv*[height<=1080][protocol^=http]+ba[protocol^=http]/b[height<=1080][protocol^=http]/bv*[height<=1080]+ba/b[height<=1080]/best",
            "--downloader-args", "ffmpeg:-strict -2",
            "--postprocessor-args", "Merger:-c:a aac -b:a 192k -strict -2",
            "--merge-output-format", "mp4",
            "--ffmpeg-location", str(FFMPEG_EXECUTABLE),
            "--no-playlist",
            "--newline",
            "--socket-timeout", "25",
            "--retries", "3",
        ]

        if NODE_EXECUTABLE and Path(NODE_EXECUTABLE).exists():
            cmd.extend(["--no-js-runtimes", "--js-runtimes", f"node:{NODE_EXECUTABLE}"])

        if has_section:
            # Download ONLY the precise target section - never the whole video!
            cmd.extend([
                "--download-sections", f"*{float(start_time):.2f}-{float(end_time):.2f}",
            ])

        cmd.extend([
            "--output", output_template,
            url.strip(),
        ])

        logger.info("Running yt-dlp download: %s", " ".join(cmd[:10]))
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # Merge stderr into stdout to prevent pipe buffer deadlock
            text=True,
            bufsize=1,
            universal_newlines=True,
        )

        pct_re = re.compile(r"(\d+(?:\.\d+)?)%")
        time_re = re.compile(r"time=(\d+):(\d+):(\d+\.?\d*)")
        sec_dur = float(end_time - start_time) if (has_section and end_time and start_time) else 0.0
        output_lines = []

        if proc.stdout:
            for raw_line in iter(proc.stdout.readline, ""):
                line = raw_line.strip()
                if not line:
                    continue
                output_lines.append(line)
                m = pct_re.search(line)
                mt = time_re.search(line)
                if mt and sec_dur > 0 and progress_callback:
                    try:
                        h, mn, s = mt.groups()
                        curr_sec = int(h) * 3600 + int(mn) * 60 + float(s)
                        pct_val = min(0.92, max(0.08, curr_sec / sec_dur))
                        progress_callback(pct_val * 0.90, f"Streaming clip segment ({int(pct_val * 100)}%)...")
                    except Exception:
                        pass
                elif m and progress_callback:
                    try:
                        pct_val = float(m.group(1)) / 100.0
                        msg = f"Downloading clip section ({int(pct_val * 100)}%)..." if has_section else f"Downloading video ({int(pct_val * 100)}%)..."
                        progress_callback(min(0.90, pct_val * 0.90), msg)
                    except Exception:
                        pass
                elif "[Merger]" in line or "Merging" in line or "[ffmpeg]" in line:
                    if progress_callback:
                        progress_callback(0.95, "Finalizing audio and video streams...")
                elif "[download]" in line and progress_callback:
                    if has_section:
                        progress_callback(0.25, f"Seeking and downloading section ({start_time:.0f}s - {end_time:.0f}s)...")

        proc.wait()

        if proc.returncode != 0:
            err_text = "\n".join(output_lines[-15:]).lower()
            logger.warning("yt-dlp binary download error (code %d): %s", proc.returncode, err_text[:300])
            if any(k in err_text for k in ("private", "age", "unavailable", "not available", "precondition", "bot")):
                raise RuntimeError(
                    "This video is unavailable or restricted by YouTube. Please upload your authorized source video directly as an MP4."
                )
            # Find the actual error message line rather than a benign warning
            actual_err = ""
            for l in reversed(output_lines):
                if "error:" in l.lower() or "[error]" in l.lower():
                    actual_err = l
                    break
            if not actual_err and output_lines:
                actual_err = output_lines[-1]
            logger.info("yt-dlp binary failed (%s), attempting fallback...", actual_err)
        else:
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
                    "duration": float(end_time - start_time) if has_section else 0.0,
                    "resolution": "1080p",
                    "section_downloaded": has_section,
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
