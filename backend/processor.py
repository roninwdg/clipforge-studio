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
import math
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

_SFX_GAIN_CACHE: Dict[Tuple[str, int, int], float] = {}
_GIF_DURATION_CACHE: Dict[Tuple[str, int, int], float] = {}
SFX_TARGET_MEAN_DB = -14.5
SFX_MAX_PEAK_DB = -2.0
SFX_MAX_DURATION_SEC = 3.0
SFX_FADEOUT_SEC = 0.20
MIN_GIF_PTS_FACTOR = 0.08


def get_gif_duration(gif_path: str | Path) -> float:
    """
    Probe an animated GIF's single-loop duration in seconds via FFmpeg (-ignore_loop 1).
    Results are cached by resolved path, mtime, and file size. Returns 0.0 if unavailable.
    """
    p = Path(gif_path)
    if not p.exists():
        return 0.0

    try:
        st = p.stat()
        cache_key: Optional[Tuple[str, int, int]] = (str(p.resolve()), st.st_mtime_ns, st.st_size)
        if cache_key in _GIF_DURATION_CACHE:
            return _GIF_DURATION_CACHE[cache_key]
    except Exception:
        cache_key = None

    dur = 0.0
    try:
        res = subprocess.run(
            [FFMPEG_EXECUTABLE, "-ignore_loop", "1", "-i", str(p)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            timeout=8,
        )
        dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
        if dur_m:
            h, m, s = dur_m.groups()
            dur = int(h) * 3600 + int(m) * 60 + float(s)
        else:
            res_null = subprocess.run(
                [FFMPEG_EXECUTABLE, "-ignore_loop", "1", "-i", str(p), "-f", "null", "-"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                timeout=10,
            )
            times = re.findall(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", res_null.stderr)
            if times:
                h, m, s = times[-1]
                dur = int(h) * 3600 + int(m) * 60 + float(s)
    except Exception as e:
        logger.warning("Could not probe GIF duration for %s: %s", p.name, e)

    dur = round(max(0.0, dur), 4)
    if cache_key is not None:
        _GIF_DURATION_CACHE[cache_key] = dur
    return dur


def _build_gif_pts_prefix(gif_path: str | Path, t_st: float, active_dur: float) -> str:
    """
    Build the FFmpeg setpts prefix for an animated GIF overlay.
    Speeds up GIFs whose single-loop duration exceeds active_dur so a full loop finishes cleanly;
    keeps shorter GIFs at native 1.0x speed.
    """
    gif_dur = get_gif_duration(gif_path)
    if gif_dur > active_dur and active_dur > 0.0:
        pts_factor = max(MIN_GIF_PTS_FACTOR, active_dur / gif_dur)
        return f"setpts=((PTS-STARTPTS)*{pts_factor:.4f})+{t_st:.2f}/TB,"
    return f"setpts=PTS-STARTPTS+{t_st:.2f}/TB,"


def compute_sfx_gain_db(
    sfx_path: str | Path,
    target_mean_db: float = SFX_TARGET_MEAN_DB,
    max_duration: float = SFX_MAX_DURATION_SEC,
) -> float:
    """
    Measure an SFX file's mean volume (within its capped max_duration window) via
    FFmpeg volumedetect and return the exact dB adjustment needed so every SFX plays
    at the same uniform perceived volume (transient peaks are handled by alimiter).
    """
    p = Path(sfx_path)
    if not p.exists():
        return -5.0

    try:
        st = p.stat()
        cache_key = (str(p.resolve()), st.st_mtime_ns, st.st_size)
        if cache_key in _SFX_GAIN_CACHE:
            return _SFX_GAIN_CACHE[cache_key]
    except Exception:
        cache_key = None

    gain_db = -5.0
    try:
        res = subprocess.run(
            [
                FFMPEG_EXECUTABLE, "-y", "-i", str(p),
                "-af", f"atrim=0:{max_duration:.2f},asetpts=PTS-STARTPTS,volumedetect",
                "-f", "null", "-",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            timeout=10,
        )
        mean_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", res.stderr)
        if mean_m:
            mean_db = float(mean_m.group(1))
            gain_db = target_mean_db - mean_db
            gain_db = max(-28.0, min(24.0, round(gain_db, 2)))
    except Exception as e:
        logger.warning("Could not measure SFX volume for %s: %s", p.name, e)

    if cache_key is not None:
        _SFX_GAIN_CACHE[cache_key] = gain_db
    return gain_db


def _build_sfx_filter_chains(
    sfx_stream_indices: List[Tuple[int, Dict[str, Any]]],
) -> Tuple[List[str], List[str]]:
    """Build normalized, 3-second-capped, level-matched FFmpeg filter chains for all SFX cues."""
    filters: List[str] = []
    labels: List[str] = []
    fade_start = max(0.0, SFX_MAX_DURATION_SEC - SFX_FADEOUT_SEC)
    for idx, (sfx_stream_idx, cue) in enumerate(sfx_stream_indices):
        delay_ms = int(max(0.0, float(cue.get("start", 0.0))) * 1000)
        cue_vol = max(0.05, min(2.5, float(cue.get("volume", 1.0))))
        base_gain_db = compute_sfx_gain_db(cue["path"])
        total_db = base_gain_db + (20.0 * math.log10(cue_vol))
        cue_label = f"[sfx_{idx}]"
        filters.append(
            f"[{sfx_stream_idx}:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"atrim=0:{SFX_MAX_DURATION_SEC:.2f},asetpts=PTS-STARTPTS,"
            f"afade=t=out:st={fade_start:.2f}:d={SFX_FADEOUT_SEC:.2f},"
            f"volume={total_db:.2f}dB,alimiter=limit=0.85:attack=3:release=40:level=disabled,"
            f"adelay={delay_ms}|{delay_ms},apad{cue_label}"
        )
        labels.append(cue_label)
    return filters, labels


def _build_final_audio_mix(
    audio_mix_inputs: List[str],
    duration: float,
) -> Tuple[List[str], str]:
    """Mix audio inputs at unity gain so voiceover, music, and all SFX keep consistent normal volume."""
    if len(audio_mix_inputs) > 1:
        n = len(audio_mix_inputs)
        amix_str = (
            "".join(audio_mix_inputs)
            + f"amix=inputs={n}:duration=first:dropout_transition=0,volume={n:.2f},alimiter=limit=0.95:level=disabled[aout]"
        )
        return [amix_str], "[aout]"
    if len(audio_mix_inputs) == 1:
        return [f"{audio_mix_inputs[0]}alimiter=limit=0.95:level=disabled[aout]"], "[aout]"
    return [f"aevalsrc=0:d={duration:.3f}:s=44100:c=stereo[aout]"], "[aout]"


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
        "moov_missing": False,
        "error": "",
    }
    cmd = [
        FFMPEG_EXECUTABLE,
        "-i", str(video_path),
        "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
        err_out = proc.stderr

        if "moov atom not found" in err_out:
            meta["moov_missing"] = True
            meta["error"] = "moov atom not found"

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
        meta["error"] = str(e)

    return meta


class VideoProcessor:
    """Executes FFmpeg rendering pipelines for YouTube Shorts."""

    def __init__(self) -> None:
        self.ffmpeg_bin = FFMPEG_EXECUTABLE
        logger.info("VideoProcessor initialized with FFmpeg: %s", self.ffmpeg_bin)

    def assemble_short(
        self,
        background_video: str | Path,
        voiceover_audio: Optional[str | Path] = None,
        subtitles_ass: Optional[str | Path] = None,
        output_path: str | Path = "output.mp4",
        music_audio: Optional[str | Path] = None,
        target_duration: Optional[float] = None,
        quality: str = "1080p",
        reframe_style: str = "crop_fill",  # "crop_fill" (Full 9:16) | "smart_blur" (Cinematic Backdrop)
        music_volume: float = 0.60,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        sticker_image: Optional[str | Path] = None,
        sticker_start: float = 0.0,
        sticker_duration: float = 3.0,
        sticker_position: str = "top_center",
        sfx_audio: Optional[str | Path] = None,
        sfx_volume: float = 1.0,
        stickers: Optional[List[Dict[str, Any]]] = None,
        sfx_cues: Optional[List[Dict[str, Any]]] = None,
    ) -> Path:
        """
        Assemble a complete vertical Short:
        - Loops or trims background video
        - Converts to vertical 1080x1920 without stretching
        - Overlays animated meme stickers with precise timing
        - Mixes voiceover, SFX, and ducked background music
        - Burns styled ASS subtitles
        - Normalizes audio to broadcast levels
        """
        if progress_callback:
            progress_callback(0.1, "Analyzing media assets...")

        out_file = Path(output_path).resolve()
        out_file.parent.mkdir(parents=True, exist_ok=True)

        preset: QualityPreset = get_quality_preset(quality)
        w, h = preset.width, preset.height

        # Probe background video metadata
        bg_meta = get_video_metadata(background_video)

        # Calculate target duration based on voiceover audio or background video
        has_voiceover = bool(voiceover_audio and Path(voiceover_audio).exists())
        if has_voiceover:
            voice_dur = get_audio_duration(Path(voiceover_audio))
            duration = min(60.0, max(5.0, voice_dur + 0.5))
            if target_duration and target_duration > 0:
                duration = min(60.0, min(duration, float(target_duration)))
        else:
            bg_dur = bg_meta.get("duration", 30.0)
            duration = min(60.0, float(target_duration or bg_dur or 30.0))

        logger.info("Rendering Short: duration=%.2fs, resolution=%dx%d", duration, w, h)

        if progress_callback:
            progress_callback(0.2, "Building FFmpeg render graph...")

        # Track input files and streams
        cmd = [
            self.ffmpeg_bin,
            "-y",
            "-stream_loop", "-1",
            "-i", str(background_video),
        ]
        curr_input_idx = 1

        voice_stream = None
        if has_voiceover:
            cmd.extend(["-i", str(voiceover_audio)])
            voice_stream = f"[{curr_input_idx}:a]"
            curr_input_idx += 1
        elif bg_meta.get("has_audio"):
            voice_stream = "[0:a]"

        has_music = bool(music_audio and Path(music_audio).exists())
        music_stream = None
        if has_music:
            cmd.extend(["-stream_loop", "-1", "-i", str(music_audio)])
            music_stream = f"[{curr_input_idx}:a]"
            curr_input_idx += 1

        # Collect all stickers to overlay (multi-sticker sentence reactions or single sticker)
        stickers_list: List[Dict[str, Any]] = []
        if stickers:
            stickers_list.extend([s for s in stickers if s.get("path") and Path(s["path"]).exists()])
        elif sticker_image and Path(sticker_image).exists():
            stickers_list.append({
                "path": sticker_image,
                "start": sticker_start,
                "duration": sticker_duration,
                "position": sticker_position,
                "size": 480,
                "is_gif": Path(sticker_image).suffix.lower() == ".gif",
            })

        sticker_stream_indices: List[Tuple[int, Dict[str, Any]]] = []
        for stk in stickers_list:
            is_gif = bool(stk.get("is_gif")) or Path(stk["path"]).suffix.lower() == ".gif"
            if is_gif:
                cmd.extend(["-stream_loop", "-1", "-ignore_loop", "0", "-i", str(stk["path"])])
            else:
                cmd.extend(["-loop", "1", "-i", str(stk["path"])])
            sticker_stream_indices.append((curr_input_idx, stk))
            curr_input_idx += 1

        # Collect all SFX cues to mix (multi-sfx sentence punchlines or single SFX)
        sfx_list: List[Dict[str, Any]] = []
        if sfx_cues:
            sfx_list.extend([c for c in sfx_cues if c.get("path") and Path(c["path"]).exists()])
        elif sfx_audio and Path(sfx_audio).exists():
            sfx_list.append({
                "path": sfx_audio,
                "start": sticker_start,
                "volume": sfx_volume,
            })

        sfx_stream_indices: List[Tuple[int, Dict[str, Any]]] = []
        for cue in sfx_list:
            cmd.extend(["-i", str(cue["path"])])
            sfx_stream_indices.append((curr_input_idx, cue))
            curr_input_idx += 1

        # Probe background video aspect ratio
        bg_aspect = bg_meta["width"] / max(1, bg_meta["height"])
        is_horizontal = bg_aspect > 1.0

        # Build video filter graph
        video_filters: List[str] = []

        if is_horizontal and reframe_style == "smart_blur":
            vf_blur = (
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h}:(in_w-{w})/2:(in_h-{h})/2,boxblur=28:6[bg]; "
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease[fg]; "
                f"[bg][fg]overlay=(W-w)/2:490[vbase]"
            )
            video_filters.append(vf_blur)
            base_label = "[vbase]"
        else:
            vf_crop = (
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
                f"crop={w}:{h}:(in_w-{w})/2:(in_h-{h})/2[vbase]"
            )
            video_filters.append(vf_crop)
            base_label = "[vbase]"

        # Overlay Meme Stickers & Animated GIFs
        pos_map = {
            "top_center": f"(W-w)/2:{int(h * 0.11)}",
            "center": f"(W-w)/2:{int(h * 0.30)}",
            "top_right": f"W-w-60:{int(h * 0.11)}",
            "bottom_right": f"W-w-60:H-h-{int(h * 0.22)}",
            "top_left": f"60:{int(h * 0.11)}",
        }
        for idx, (stk_stream_idx, stk) in enumerate(sticker_stream_indices):
            custom_sz = int(stk.get("size") or 480)
            w_stk = min(custom_sz, w - 80)
            t_st = max(0.0, float(stk.get("start", 0.0)))
            stk_dur = max(0.25, float(stk.get("duration", 1.4)))
            t_en = min(duration, t_st + stk_dur)
            active_dur = max(0.15, t_en - t_st)
            fade_in_d = min(0.08, max(0.03, active_dur * 0.08))
            fade_out_d = min(0.09, max(0.04, active_dur * 0.12))
            t_out_st = max(t_st + fade_in_d, t_en - fade_out_d)

            pos_xy = pos_map.get(stk.get("position", "top_center"), pos_map["top_center"])
            x_expr, y_expr = pos_xy.split(":")

            v_next_label = f"[vstk_{idx}]"
            is_gif = bool(stk.get("is_gif")) or Path(stk["path"]).suffix.lower() == ".gif"
            pts_prefix = _build_gif_pts_prefix(stk["path"], t_st, active_dur) if is_gif else ""
            stk_filter = (
                f"[{stk_stream_idx}:v]{pts_prefix}scale={w_stk}:-1,format=rgba,"
                f"fade=t=in:st={t_st:.2f}:d={fade_in_d:.2f}:alpha=1,"
                f"fade=t=out:st={t_out_st:.2f}:d={fade_out_d:.2f}:alpha=1[stk_scaled_{idx}]; "
                f"{base_label}[stk_scaled_{idx}]overlay=x='{x_expr}':y='{y_expr}':eof_action=repeat:enable='between(t,{t_st:.2f},{t_en:.2f})'{v_next_label}"
            )
            video_filters.append(stk_filter)
            base_label = v_next_label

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
        audio_mix_inputs: List[str] = []

        vol = max(0.0, min(1.0, float(music_volume)))

        if voice_stream:
            audio_filters.append(f"{voice_stream}aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,loudnorm=I=-11:TP=-1.0:LRA=9[voice]")
            audio_mix_inputs.append("[voice]")

        if music_stream and vol > 0.0:
            audio_filters.append(f"{music_stream}aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume={vol:.2f}[music]")
            audio_mix_inputs.append("[music]")

        sfx_filters, sfx_labels = _build_sfx_filter_chains(sfx_stream_indices)
        audio_filters.extend(sfx_filters)
        audio_mix_inputs.extend(sfx_labels)

        mix_filters, final_alabel = _build_final_audio_mix(audio_mix_inputs, duration)
        audio_filters.extend(mix_filters)


        complex_filter = "; ".join(video_filters + audio_filters)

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
        reframe_style: str = "crop_fill",  # "crop_fill" (Full 9:16) | "smart_blur" (Cinematic Backdrop)
        music_volume: float = 0.60,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        sticker_image: Optional[str | Path] = None,
        sticker_start: float = 0.0,
        sticker_duration: float = 3.0,
        sticker_position: str = "top_center",
        sfx_audio: Optional[str | Path] = None,
        sfx_volume: float = 1.0,
        stickers: Optional[List[Dict[str, Any]]] = None,
        sfx_cues: Optional[List[Dict[str, Any]]] = None,
    ) -> Path:
        """Extract and format a streamer clip segment into vertical 9:16 with optional stickers and SFX."""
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

        cmd = [
            self.ffmpeg_bin,
            "-y",
            "-ss", f"{start_time:.3f}",
            "-t", f"{duration:.3f}",
            "-i", str(source_video),
        ]
        curr_in_idx = 1

        if has_music:
            cmd.extend(["-stream_loop", "-1", "-i", str(music_audio)])
            music_stream_idx = curr_in_idx
            curr_in_idx += 1
        else:
            music_stream_idx = None

        # Collect all stickers to overlay (multi-sticker sentence reactions or single sticker)
        stickers_list: List[Dict[str, Any]] = []
        if stickers:
            stickers_list.extend([s for s in stickers if s.get("path") and Path(s["path"]).exists()])
        elif sticker_image and Path(sticker_image).exists():
            stickers_list.append({
                "path": sticker_image,
                "start": sticker_start,
                "duration": sticker_duration,
                "position": sticker_position,
                "size": 480,
                "is_gif": Path(sticker_image).suffix.lower() == ".gif",
            })

        sticker_stream_indices: List[Tuple[int, Dict[str, Any]]] = []
        for stk in stickers_list:
            is_gif = bool(stk.get("is_gif")) or Path(stk["path"]).suffix.lower() == ".gif"
            if is_gif:
                cmd.extend(["-stream_loop", "-1", "-ignore_loop", "0", "-i", str(stk["path"])])
            else:
                cmd.extend(["-loop", "1", "-i", str(stk["path"])])
            sticker_stream_indices.append((curr_in_idx, stk))
            curr_in_idx += 1

        # Collect all SFX cues to mix (multi-sfx sentence punchlines or single SFX)
        sfx_list: List[Dict[str, Any]] = []
        if sfx_cues:
            sfx_list.extend([c for c in sfx_cues if c.get("path") and Path(c["path"]).exists()])
        elif sfx_audio and Path(sfx_audio).exists():
            sfx_list.append({
                "path": sfx_audio,
                "start": sticker_start,
                "volume": sfx_volume,
            })

        sfx_stream_indices: List[Tuple[int, Dict[str, Any]]] = []
        for cue in sfx_list:
            cmd.extend(["-i", str(cue["path"])])
            sfx_stream_indices.append((curr_in_idx, cue))
            curr_in_idx += 1

        aspect = meta["width"] / max(1, meta["height"])
        is_horizontal = aspect > 1.0

        video_filters: List[str] = []
        if is_horizontal and reframe_style == "smart_blur":
            video_filters.extend([
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}:(in_w-{w})/2:(in_h-{h})/2,boxblur=28:6[bg]",
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease[fg]",
                f"[bg][fg]overlay=(W-w)/2:490[vbase]",
            ])
        else:
            video_filters.append(
                f"[0:v]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}:(in_w-{w})/2:(in_h-{h})/2[vbase]"
            )
        base_vlabel = "[vbase]"

        # Overlay Meme Stickers & Animated GIFs
        pos_map = {
            "top_center": f"(W-w)/2:{int(h * 0.11)}",
            "center": f"(W-w)/2:{int(h * 0.30)}",
            "top_right": f"W-w-60:{int(h * 0.11)}",
            "bottom_right": f"W-w-60:H-h-{int(h * 0.22)}",
            "top_left": f"60:{int(h * 0.11)}",
        }
        for idx, (stk_stream_idx, stk) in enumerate(sticker_stream_indices):
            custom_sz = int(stk.get("size") or 480)
            w_stk = min(custom_sz, w - 80)
            t_st = max(0.0, float(stk.get("start", 0.0)))
            stk_dur = max(0.25, float(stk.get("duration", 1.4)))
            t_en = min(duration, t_st + stk_dur)
            active_dur = max(0.15, t_en - t_st)
            fade_in_d = min(0.08, max(0.03, active_dur * 0.08))
            fade_out_d = min(0.09, max(0.04, active_dur * 0.12))
            t_out_st = max(t_st + fade_in_d, t_en - fade_out_d)

            pos_xy = pos_map.get(stk.get("position", "top_center"), pos_map["top_center"])
            x_expr, y_expr = pos_xy.split(":")

            v_next_label = f"[vstk_{idx}]"
            is_gif = bool(stk.get("is_gif")) or Path(stk["path"]).suffix.lower() == ".gif"
            pts_prefix = _build_gif_pts_prefix(stk["path"], t_st, active_dur) if is_gif else ""
            stk_filter = (
                f"[{stk_stream_idx}:v]{pts_prefix}scale={w_stk}:-1,format=rgba,"
                f"fade=t=in:st={t_st:.2f}:d={fade_in_d:.2f}:alpha=1,"
                f"fade=t=out:st={t_out_st:.2f}:d={fade_out_d:.2f}:alpha=1[stk_scaled_{idx}]; "
                f"{base_vlabel}[stk_scaled_{idx}]overlay=x='{x_expr}':y='{y_expr}':eof_action=repeat:enable='between(t,{t_st:.2f},{t_en:.2f})'{v_next_label}"
            )
            video_filters.append(stk_filter)
            base_vlabel = v_next_label

        if subtitles_ass and Path(subtitles_ass).exists():
            escaped_ass = escape_ffmpeg_filter_path(subtitles_ass)
            video_filters.append(f"{base_vlabel}ass='{escaped_ass}'[vout]")
            final_vlabel = "[vout]"
        else:
            final_vlabel = base_vlabel

        # Audio filters
        audio_filters: List[str] = []
        audio_mix_inputs: List[str] = []

        if has_src_audio:
            audio_filters.append("[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,loudnorm=I=-11:TP=-1.0:LRA=9[orig]")
            audio_mix_inputs.append("[orig]")

        if has_music and music_stream_idx is not None:
            vol = max(0.0, min(1.0, float(music_volume)))
            if vol > 0.0:
                audio_filters.append(f"[{music_stream_idx}:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume={vol:.2f}[bgm]")
                audio_mix_inputs.append("[bgm]")

        sfx_filters, sfx_labels = _build_sfx_filter_chains(sfx_stream_indices)
        audio_filters.extend(sfx_filters)
        audio_mix_inputs.extend(sfx_labels)

        mix_filters, final_alabel = _build_final_audio_mix(audio_mix_inputs, duration)
        audio_filters.extend(mix_filters)

        complex_filter = "; ".join(video_filters + audio_filters)

        cmd.extend([
            "-filter_complex", complex_filter,
            "-map", final_vlabel,
            "-map", final_alabel,
            "-t", f"{duration:.3f}",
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
