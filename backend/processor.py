"""
ClipForge Automated Video Production Engine.

Handles:
- Full 1080x1920 (9:16) vertical rendering for YouTube Shorts
- Intelligent smart-reframe and blurred-letterbox for 16:9 source footage
- Voiceover normalization (EBU R128 loudnorm)
- Background music volume ducking beneath narration
- Burning styled word-highlighted ASS subtitles into video
- Video validation (duration, resolution, audio integrity)
- Thumbnail extraction for dashboard preview
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.config import (
    ASPECT_RATIO_FLOAT,
    FFMPEG_EXECUTABLE,
    QUALITY_PRESETS,
    QualityPreset,
    get_quality_preset,
)
from backend.tts import get_audio_duration

logger = logging.getLogger(__name__)


def escape_ffmpeg_filter_path(filepath: str | Path) -> str:
    """
    Escape Windows paths for FFmpeg filter arguments (subtitles/ass filters).
    - Convert backslashes to forward slashes
    - Escape colon after drive letter: C:/ -> C\\:/
    - Escape single quotes
    """
    p = str(filepath).replace("\\", "/")
    p = p.replace(":", "\\:")
    p = p.replace("'", "'\\\\''")
    return p


def get_video_metadata(video_path: str | Path) -> Dict[str, Any]:
    """Retrieve resolution, duration, and stream info using FFmpeg/FFprobe."""
    meta = {
        "width": 1080,
        "height": 1920,
        "duration": 0.0,
        "has_audio": False,
        "has_video": False,
    }
    cmd = [
        FFMPEG_EXECUTABLE,
        "-i", str(video_path),
        "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
        err_out = proc.stderr

        # Duration
        dur_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", err_out)
        if dur_match:
            h, m, s = dur_match.groups()
            meta["duration"] = int(h) * 3600 + int(m) * 60 + float(s)

        # Resolution
        res_match = re.search(r"Video:.*,\s*(\d{3,4})x(\d{3,4})", err_out)
        if res_match:
            meta["width"] = int(res_match.group(1))
            meta["height"] = int(res_match.group(2))
            meta["has_video"] = True

        if "Audio:" in err_out:
            meta["has_audio"] = True
    except Exception as e:
        logger.warning("Failed to probe video %s: %s", video_path, e)

    return meta


class VideoProcessor:
    """Executes FFmpeg rendering pipelines for YouTube Shorts."""

    def __init__(self) -> None:
        self.ffmpeg_bin = FFMPEG_EXECUTABLE
        logger.info("VideoProcessor initialized with FFmpeg: %s", self.ffmpeg_bin)

    def assemble_short(
        self,
        background_video: str | Path,
        voiceover_audio: str | Path,
        subtitles_ass: Optional[str | Path] = None,
        output_path: str | Path = "output.mp4",
        music_audio: Optional[str | Path] = None,
        target_duration: Optional[float] = None,
        quality: str = "1080p",
        reframe_style: str = "smart_blur",  # "smart_blur" | "center_crop"
        progress_callback: Optional[Callable[[float, str], None]] = None,
    ) -> Path:
        """
        Assemble a complete vertical Short:
        - Loops or trims background video
        - Converts to vertical 1080x1920 without stretching
        - Mixes voiceover with ducked background music
        - Burns styled ASS subtitles
        - Normalizes audio to broadcast levels
        """
        if progress_callback:
            progress_callback(0.1, "Analyzing media assets...")

        out_file = Path(output_path).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)

        preset: QualityPreset = get_quality_preset(quality)
        w, h = preset.width, preset.height

        # Calculate target duration based on voiceover audio
        voice_dur = get_audio_duration(Path(voiceover_audio))
        duration = min(60.0, max(5.0, voice_dur + 0.5))
        if target_duration and target_duration > 0:
            duration = min(60.0, min(duration, float(target_duration)))

        logger.info("Rendering Short: duration=%.2fs, resolution=%dx%d", duration, w, h)

        if progress_callback:
            progress_callback(0.2, "Building FFmpeg render graph...")

        # Probe background video aspect ratio
        bg_meta = get_video_metadata(background_video)
        bg_aspect = bg_meta["width"] / max(1, bg_meta["height"])
        is_horizontal = bg_aspect > 1.0

        # Build video filter graph
        # Stream 0: Background video (stream_loop -1 to ensure infinite loop for duration)
        # Stream 1: Voiceover audio
        # Stream 2: Optional background music
        video_filters: List[str] = []

        if is_horizontal and reframe_style == "smart_blur":
            # High-end production: 9:16 blurred background + centered crisp original
            vf_blur = (
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=25:5[bg]; "
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease[fg]; "
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2[vbase]"
            )
            video_filters.append(vf_blur)
            base_label = "[vbase]"
        else:
            # Center crop to 9:16
            vf_crop = (
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h}:(in_w-{w})/2:(in_h-{h})/2[vbase]"
            )
            video_filters.append(vf_crop)
            base_label = "[vbase]"

        # Add subtitles overlay if ASS file is present
        if subtitles_ass and Path(subtitles_ass).exists():
            escaped_ass = escape_ffmpeg_filter_path(subtitles_ass)
            vf_subs = f"{base_label}ass='{escaped_ass}'[vout]"
            video_filters.append(vf_subs)
            final_vlabel = "[vout]"
        else:
            final_vlabel = base_label

        # Build audio filter graph
        audio_filters: List[str] = []
        has_music = bool(music_audio and Path(music_audio).exists())

        if has_music:
            # Voiceover normalized, music volume ducked beneath voice (-18dB), robustly resampled
            af = (
                "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,loudnorm=I=-16:TP=-1.5:LRA=11[voice]; "
                "[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=0.12[music]; "
                "[voice][music]amix=inputs=2:duration=first:dropout_transition=2[aout]"
            )
            audio_filters.append(af)
            final_alabel = "[aout]"
        else:
            af = "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,loudnorm=I=-16:TP=-1.5:LRA=11[aout]"
            audio_filters.append(af)
            final_alabel = "[aout]"

        complex_filter = "; ".join(video_filters + audio_filters)

        # Assemble full FFmpeg command
        cmd = [
            self.ffmpeg_bin,
            "-y",
            "-stream_loop", "-1",
            "-i", str(background_video),
            "-i", str(voiceover_audio),
        ]

        if has_music:
            cmd.extend(["-stream_loop", "-1", "-i", str(music_audio)])

        cmd.extend([
            "-filter_complex", complex_filter,
            "-map", final_vlabel,
            "-map", final_alabel,
            "-t", f"{duration:.3f}",
            "-c:v", "libx264",
            "-preset", preset.preset,
            "-crf", str(preset.crf),
            "-b:v", preset.video_bitrate,
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", preset.audio_bitrate,
            "-ar", "44100",
            "-movflags", "+faststart",
            str(out_file),
        ])

        if progress_callback:
            progress_callback(0.4, "Rendering 9:16 vertical video with subtitles...")

        logger.info("Executing FFmpeg command: %s", " ".join(cmd[:10]) + " ...")
        proc = subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
        )

        if proc.returncode != 0:
            logger.error("FFmpeg render failed:\n%s", proc.stderr)
            raise RuntimeError(f"FFmpeg rendering failed: {proc.stderr[-500:]}")

        if progress_callback:
            progress_callback(0.85, "Validating rendered Short...")

        # Validate generated video file
        self.validate_rendered_video(out_file, max_duration=65.0)

        # Generate preview poster thumbnail
        thumb_path = out_file.with_suffix(".jpg")
        self.generate_thumbnail(out_file, thumb_path)

        if progress_callback:
            progress_callback(1.0, "Short rendered successfully!")

        return out_file

    def process_streamer_clip(
        self,
        source_video: str | Path,
        start_time: float,
        end_time: float,
        subtitles_ass: Optional[str | Path] = None,
        output_path: str | Path = "clip.mp4",
        music_audio: Optional[str | Path] = None,
        quality: str = "1080p",
        progress_callback: Optional[Callable[[float, str], None]] = None,
    ) -> Path:
        """Extract and format a streamer clip segment into vertical 9:16."""
        if progress_callback:
            progress_callback(0.2, "Clipping and reframing streamer segment...")

        out_file = Path(output_path).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)

        preset = get_quality_preset(quality)
        w, h = preset.width, preset.height
        duration = max(1.0, end_time - start_time)

        # Probe video
        meta = get_video_metadata(source_video)
        has_src_audio = meta.get("has_audio", True)
        has_music = bool(music_audio and Path(music_audio).exists())

        # Smart blur background + centered crisp video
        video_filters: List[str] = [
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},boxblur=25:5[bg]",
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease[fg]",
            "[bg][fg]overlay=(W-w)/2:(H-h)/2[vbase]",
        ]
        base_vlabel = "[vbase]"

        if subtitles_ass and Path(subtitles_ass).exists():
            escaped_ass = escape_ffmpeg_filter_path(subtitles_ass)
            video_filters.append(f"{base_vlabel}ass='{escaped_ass}'[vout]")
            final_vlabel = "[vout]"
        else:
            final_vlabel = base_vlabel

        # Audio filters
        audio_filters: List[str] = []
        if has_src_audio and has_music:
            af = (
                "[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,loudnorm=I=-16:TP=-1.5:LRA=11[orig]; "
                "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=0.10[bgm]; "
                "[orig][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]"
            )
            audio_filters.append(af)
        elif has_src_audio:
            audio_filters.append("[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,loudnorm=I=-16:TP=-1.5:LRA=11[aout]")
        elif has_music:
            audio_filters.append("[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=0.8[aout]")
        else:
            # Generate silent audio if neither source audio nor music is present
            audio_filters.append(f"aevalsrc=0:d={duration:.3f}:s=44100:c=stereo[aout]")

        complex_filter = "; ".join(video_filters + audio_filters)

        cmd = [
            self.ffmpeg_bin,
            "-y",
            "-ss", f"{start_time:.3f}",
            "-t", f"{duration:.3f}",
            "-i", str(source_video),
        ]

        if has_music:
            cmd.extend(["-stream_loop", "-1", "-i", str(music_audio)])

        cmd.extend([
            "-filter_complex", complex_filter,
            "-map", final_vlabel,
            "-map", "[aout]",
            "-c:v", "libx264",
            "-preset", preset.preset,
            "-crf", str(preset.crf),
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", preset.audio_bitrate,
            "-movflags", "+faststart",
            str(out_file),
        ])

        proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
        if proc.returncode != 0:
            logger.error("Streamer clip processing failed:\n%s", proc.stderr)
            raise RuntimeError(f"FFmpeg streamer render failed: {proc.stderr[-500:]}")

        self.validate_rendered_video(out_file)
        thumb_path = out_file.with_suffix(".jpg")
        self.generate_thumbnail(out_file, thumb_path)

        if progress_callback:
            progress_callback(1.0, "Streamer clip rendered successfully!")

        return out_file

    def validate_rendered_video(self, video_path: Path, max_duration: float = 65.0) -> None:
        """Ensure the produced file is a valid, playable YouTube Short."""
        if not video_path.exists():
            raise FileNotFoundError(f"Rendered video does not exist: {video_path}")

        file_size = video_path.stat().st_size
        if file_size < 10000:
            raise ValueError(f"Rendered video file is too small ({file_size} bytes). Encoding corrupted.")

        meta = get_video_metadata(video_path)
        if not meta["has_video"]:
            raise ValueError("Rendered file does not contain a valid video stream.")
        if not meta["has_audio"]:
            raise ValueError("Rendered file does not contain a valid audio stream.")
        if meta["duration"] <= 0.0:
            raise ValueError("Rendered file reports 0 seconds duration.")
        if meta["duration"] > max_duration:
            logger.warning("Rendered video duration (%.1fs) exceeds YouTube Shorts limit (60s).", meta["duration"])

        logger.info(
            "Video validation passed: %s (%dx%d, %.2fs, %d KB)",
            video_path.name,
            meta["width"],
            meta["height"],
            meta["duration"],
            file_size // 1024,
        )

    def generate_thumbnail(self, video_path: Path, thumb_output_path: Path) -> Path:
        """Extract a single frame at 1.5 seconds for poster preview."""
        cmd = [
            self.ffmpeg_bin,
            "-y",
            "-ss", "00:00:01.500",
            "-i", str(video_path),
            "-vframes", "1",
            "-q:v", "2",
            str(thumb_output_path),
        ]
        try:
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        except Exception:
            # Fallback at 0s if video is shorter
            cmd[2] = "00:00:00.200"
            subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return thumb_output_path
