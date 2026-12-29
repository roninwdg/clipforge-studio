"""
ClipForge Audio Transcriber & Auto-Caption Engine.

Extracts audio from video files and performs millisecond-level word timestamp
transcription using OpenAI Whisper API (verbose_json with word granularities).
Powers:
- "Auto-Caption" mode (listen to video speech and burn in synchronized animated subtitles)
- AI Stream Clipper speech analysis
"""

from __future__ import annotations

import hashlib
import json
import logging
import subprocess
from pathlib import Path
from typing import List, Optional

import requests

from backend.config import APP_SETTINGS, FFMPEG_EXECUTABLE
from backend.tts import WordTimestamp

logger = logging.getLogger(__name__)


def extract_audio_from_video(video_path: Path | str, output_audio: Optional[Path | str] = None) -> Path:
    """Extract an MP3 audio track from a video file using FFmpeg."""
    v_path = Path(video_path)
    if not v_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    if output_audio:
        out_path = Path(output_audio)
    else:
        out_path = APP_SETTINGS.temp_dir / f"extracted_{v_path.stem[:12]}.mp3"

    out_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(FFMPEG_EXECUTABLE),
        "-y",
        "-i", str(v_path),
        "-vn",
        "-acodec", "libmp3lame",
        "-q:a", "2",
        "-ar", "44100",
        "-ac", "2",
        str(out_path),
    ]

    res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
    if res.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
        logger.error("FFmpeg audio extraction failed: %s", res.stderr[:300])
        raise RuntimeError("Failed to extract audio from video. The video might not contain an audio track.")

    return out_path


def get_transcription_cache_path(audio_path: Path) -> Path:
    """Compute cache file path for transcribed audio based on file hash and size."""
    try:
        h = hashlib.sha256()
        with open(audio_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        digest = h.hexdigest()[:16]
    except Exception:
        digest = f"{audio_path.stem}_{audio_path.stat().st_size}"
    cache_dir = APP_SETTINGS.temp_dir / "tts_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / f"whisper_{digest}.json"


def transcribe_audio_with_whisper(
    audio_path: Path | str,
    api_key: str,
) -> List[WordTimestamp]:
    """
    Transcribe audio using OpenAI Whisper API with exact word-level timestamps.
    Returns a list of WordTimestamp objects.
    """
    a_path = Path(audio_path)
    if not a_path.exists():
        raise FileNotFoundError(f"Audio file not found: {audio_path}")

    if not api_key:
        raise ValueError(
            "OpenAI API key is required for Auto-Caption transcription. "
            "Please configure your OpenAI API key in Settings."
        )

    cache_file = get_transcription_cache_path(a_path)
    if cache_file.exists() and cache_file.stat().st_size > 10:
        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                words = [WordTimestamp(w["word"], float(w["start"]), float(w["end"])) for w in data]
                logger.info("Loaded %d cached Whisper word timestamps from %s", len(words), cache_file.name)
                return words
        except Exception as e:
            logger.warning("Failed reading cached transcription: %s", e)

    url = "https://api.openai.com/v1/audio/transcriptions"
    headers = {"Authorization": f"Bearer {api_key}"}

    # Upload to Whisper
    logger.info("Sending audio (%d bytes) to OpenAI Whisper API for word timestamps...", a_path.stat().st_size)
    with open(a_path, "rb") as f:
        files = {"file": (a_path.name, f, "audio/mp3")}
        data = {
            "model": "whisper-1",
            "response_format": "verbose_json",
            "timestamp_granularities[]": "word",
        }
        resp = requests.post(url, headers=headers, files=files, data=data, timeout=60)

    if resp.status_code != 200:
        err_msg = resp.text[:200]
        logger.error("OpenAI Whisper API error (%d): %s", resp.status_code, err_msg)
        raise RuntimeError(f"Whisper transcription failed ({resp.status_code}): {err_msg}")

    result = resp.json()
    words_data = result.get("words", [])
    if not words_data:
        # Fallback to segments if words not present
        segments = result.get("segments", [])
        words_data = []
        for seg in segments:
            seg_text = seg.get("text", "").strip()
            st = float(seg.get("start", 0.0))
            et = float(seg.get("end", st + 1.0))
            tokens = seg_text.split()
            if tokens:
                step = (et - st) / len(tokens)
                for idx, tok in enumerate(tokens):
                    words_data.append({
                        "word": tok,
                        "start": round(st + idx * step, 3),
                        "end": round(st + (idx + 1) * step, 3),
                    })

    words: List[WordTimestamp] = []
    for item in words_data:
        w_text = item.get("word", "").strip()
        if w_text:
            words.append(WordTimestamp(
                word=w_text,
                start=round(float(item.get("start", 0.0)), 3),
                end=round(float(item.get("end", 0.0)), 3),
            ))

    # Cache result
    try:
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump([{"word": w.word, "start": w.start, "end": w.end} for w in words], f)
    except Exception:
        pass

    logger.info("Successfully transcribed %d words with timestamps via Whisper.", len(words))
    return words


def transcribe_video_audio(
    video_path: Path | str,
    api_key: str,
    temp_dir: Optional[Path] = None,
) -> List[WordTimestamp]:
    """Extract audio from video and transcribe it with Whisper word timestamps."""
    v_path = Path(video_path)
    target_dir = temp_dir or APP_SETTINGS.temp_dir
    extracted_audio = target_dir / f"extracted_{v_path.stem[:12]}.mp3"
    extract_audio_from_video(v_path, extracted_audio)
    return transcribe_audio_with_whisper(extracted_audio, api_key)
