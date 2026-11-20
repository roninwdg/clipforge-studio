"""
ClipForge Text-to-Speech (TTS) Engine.

Supports:
1. ElevenLabs API (Premium neural voices, account voice selection, audio caching)
2. EdgeTTS (100% Free high-quality Microsoft Neural voices, zero API key required,
   with native word-boundary timestamps for precise subtitle synchronization)
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from backend.config import APP_SETTINGS

logger = logging.getLogger(__name__)

# Curated list of high-quality free neural voices
FREE_NEURAL_VOICES = [
    {
        "id": "en-US-ChristopherNeural",
        "name": "Christopher (Authoritative, Storyteller - Free)",
        "gender": "Male",
        "provider": "edge-tts",
    },
    {
        "id": "en-US-JennyNeural",
        "name": "Jenny (Energetic, Modern - Free)",
        "gender": "Female",
        "provider": "edge-tts",
    },
    {
        "id": "en-US-GuyNeural",
        "name": "Guy (Casual, Streamer - Free)",
        "gender": "Male",
        "provider": "edge-tts",
    },
    {
        "id": "en-US-EricNeural",
        "name": "Eric (Warm, Motivational - Free)",
        "gender": "Male",
        "provider": "edge-tts",
    },
    {
        "id": "en-GB-SoniaNeural",
        "name": "Sonia (Polished British - Free)",
        "gender": "Female",
        "provider": "edge-tts",
    },
]


@dataclass
class WordTimestamp:
    """Represents the start and end timestamps of a spoken word in seconds."""
    word: str
    start: float
    end: float


def get_tts_cache_path(text: str, voice_id: str, provider: str) -> Path:
    """Generate deterministic cache file path based on content and voice."""
    key = f"{provider}:{voice_id}:{text.strip()}".encode("utf-8")
    hash_str = hashlib.sha256(key).hexdigest()
    return APP_SETTINGS.tts_cache_dir / f"{hash_str}.mp3"


# ---------------------------------------------------------------------------
# ElevenLabs API Integration
# ---------------------------------------------------------------------------

class ElevenLabsTTS:
    """Handles communication with ElevenLabs Text-to-Speech API."""

    BASE_URL = "https://api.elevenlabs.io/v1"

    @classmethod
    def get_voices(cls, api_key: str) -> List[Dict[str, Any]]:
        """Fetch all available voices associated with the user's ElevenLabs account."""
        if not api_key:
            return []

        try:
            resp = requests.get(
                f"{cls.BASE_URL}/voices",
                headers={"xi-api-key": api_key},
                timeout=10,
            )
            if resp.status_code == 200:
                data = resp.json()
                voices = []
                for v in data.get("voices", []):
                    voices.append({
                        "id": v["voice_id"],
                        "name": f"{v['name']} (ElevenLabs)",
                        "category": v.get("category", "custom"),
                        "preview_url": v.get("preview_url", ""),
                        "provider": "elevenlabs",
                    })
                return voices
            elif resp.status_code == 401:
                logger.error("ElevenLabs API Key is invalid.")
                return []
            else:
                logger.warning("Failed to fetch ElevenLabs voices: %s", resp.text)
                return []
        except Exception as e:
            logger.error("Error connecting to ElevenLabs API: %s", e)
            return []

    @classmethod
    def synthesize(
        cls,
        text: str,
        voice_id: str,
        api_key: str,
        output_path: Optional[Path] = None,
    ) -> Path:
        """
        Synthesize speech using ElevenLabs API.
        Caches generated audio to prevent burning credits on duplicate requests.
        """
        if not api_key:
            raise ValueError("ElevenLabs API Key is required for ElevenLabs voice generation.")

        cache_file = get_tts_cache_path(text, voice_id, "elevenlabs")
        if cache_file.exists() and cache_file.stat().st_size > 1024:
            logger.info("Using cached ElevenLabs audio from %s", cache_file)
            if output_path and output_path != cache_file:
                import shutil
                shutil.copy2(cache_file, output_path)
                return output_path
            return cache_file

        url = f"{cls.BASE_URL}/text-to-speech/{voice_id}"
        headers = {
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
            "xi-api-key": api_key,
        }
        payload = {
            "text": text,
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {
                "stability": 0.5,
                "similarity_boost": 0.75,
                "style": 0.0,
                "use_speaker_boost": True,
            },
        }

        logger.info("Synthesizing audio with ElevenLabs voice: %s", voice_id)
        resp = requests.post(url, json=payload, headers=headers, timeout=60)

        if resp.status_code == 401:
            raise RuntimeError("ElevenLabs error: Invalid API Key. Check your Settings.")
        elif resp.status_code == 429:
            raise RuntimeError("ElevenLabs error: Rate limit reached or insufficient subscription credits.")
        elif resp.status_code != 200:
            raise RuntimeError(f"ElevenLabs error ({resp.status_code}): {resp.text}")

        target_file = output_path or cache_file
        target_file.parent.mkdir(parents=True, exist_ok=True)
        with open(target_file, "wb") as f:
            f.write(resp.content)

        # Also store to cache if output_path was given
        if output_path and output_path != cache_file:
            with open(cache_file, "wb") as f:
                f.write(resp.content)

        return target_file


# ---------------------------------------------------------------------------
# EdgeTTS (Free Neural TTS with Word-Level Timestamps)
# ---------------------------------------------------------------------------

class EdgeTTSManager:
    """
    Synthesizes speech using Microsoft Edge Neural TTS.
    Extracts word timestamps for automated subtitle synchronization.
    """

    @classmethod
    async def synthesize(
        cls,
        text: str,
        voice: str = "en-US-ChristopherNeural",
        output_path: Optional[Path] = None,
    ) -> Tuple[Path, List[WordTimestamp]]:
        import edge_tts

        cache_audio = get_tts_cache_path(text, voice, "edgetts")
        cache_meta = cache_audio.with_suffix(".json")

        if cache_audio.exists() and cache_meta.exists() and cache_audio.stat().st_size > 1024:
            logger.info("Using cached EdgeTTS audio from %s", cache_audio)
            try:
                with open(cache_meta, "r", encoding="utf-8") as f:
                    meta_words = json.load(f)
                    words = [WordTimestamp(w["word"], w["start"], w["end"]) for w in meta_words]
                if output_path and output_path != cache_audio:
                    import shutil
                    shutil.copy2(cache_audio, output_path)
                    return output_path, words
                return cache_audio, words
            except Exception:
                pass  # Re-synthesize if cache read fails

        target_file = output_path or cache_audio
        target_file.parent.mkdir(parents=True, exist_ok=True)

        communicate = edge_tts.Communicate(text, voice)
        words: List[WordTimestamp] = []

        with open(target_file, "wb") as f:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    f.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    start_sec = chunk["offset"] / 10_000_000.0
                    duration_sec = chunk["duration"] / 10_000_000.0
                    word_text = chunk["text"]
                    words.append(WordTimestamp(
                        word=word_text,
                        start=round(start_sec, 3),
                        end=round(start_sec + duration_sec, 3),
                    ))
                elif chunk["type"] == "SentenceBoundary":
                    # Extract sentence-level timing and interpolate word timings
                    s_offset = chunk["offset"] / 10_000_000.0
                    s_duration = chunk["duration"] / 10_000_000.0
                    s_text = chunk["text"].strip()
                    s_words = s_text.split()
                    if s_words:
                        total_len = sum(len(w) for w in s_words) or 1
                        curr_t = s_offset
                        for w in s_words:
                            w_dur = max(0.15, (len(w) / total_len) * s_duration)
                            words.append(WordTimestamp(
                                word=w,
                                start=round(curr_t, 3),
                                end=round(curr_t + w_dur, 3),
                            ))
                            curr_t += w_dur

        # Save cache
        if target_file != cache_audio:
            import shutil
            shutil.copy2(target_file, cache_audio)

        with open(cache_meta, "w", encoding="utf-8") as f:
            json.dump([{"word": w.word, "start": w.start, "end": w.end} for w in words], f)

        return target_file, words


# ---------------------------------------------------------------------------
# High-Level TTS Dispatcher
# ---------------------------------------------------------------------------

async def generate_narration(
    text: str,
    voice_id: str,
    elevenlabs_api_key: Optional[str] = None,
    output_path: Optional[Path] = None,
) -> Tuple[Path, List[WordTimestamp]]:
    """
    Generate voiceover narration from script text.
    Automatically routes to ElevenLabs if an ElevenLabs voice is selected,
    otherwise uses the free EdgeTTS neural engine.
    """
    text_clean = text.strip()
    if not text_clean:
        raise ValueError("Cannot synthesize narration for empty text.")

    # Check if voice_id belongs to ElevenLabs or EdgeTTS
    is_elevenlabs = False
    if elevenlabs_api_key and voice_id and not voice_id.startswith("en-"):
        is_elevenlabs = True

    if is_elevenlabs:
        try:
            audio_path = ElevenLabsTTS.synthesize(
                text=text_clean,
                voice_id=voice_id,
                api_key=elevenlabs_api_key,
                output_path=output_path,
            )
            # Estimate word timing proportional to word length if provider doesn't emit cues
            words_list = text_clean.split()
            # Get actual audio duration using mutagen or fallback
            duration = get_audio_duration(audio_path)
            total_chars = sum(len(w) for w in words_list) or 1
            current_time = 0.0
            word_timestamps: List[WordTimestamp] = []
            for w in words_list:
                w_dur = max(0.2, (len(w) / total_chars) * duration)
                word_timestamps.append(WordTimestamp(
                    word=w,
                    start=round(current_time, 2),
                    end=round(min(duration, current_time + w_dur), 2),
                ))
                current_time += w_dur
            return audio_path, word_timestamps
        except Exception as e:
            logger.warning("ElevenLabs synthesis failed: %s. Falling back to free neural TTS.", e)

    # Free neural TTS fallback
    selected_voice = voice_id if voice_id and voice_id.startswith("en-") else "en-US-ChristopherNeural"
    return await EdgeTTSManager.synthesize(
        text=text_clean,
        voice=selected_voice,
        output_path=output_path,
    )


def get_audio_duration(audio_path: Path) -> float:
    """Determine duration of an audio file in seconds."""
    try:
        from mutagen.mp3 import MP3
        audio = MP3(str(audio_path))
        return float(audio.info.length)
    except Exception:
        pass

    try:
        import subprocess
        from backend.config import FFMPEG_EXECUTABLE
        cmd = [
            FFMPEG_EXECUTABLE,
            "-i", str(audio_path),
            "-f", "null", "-",
        ]
        res = subprocess.run(cmd, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)
        # Parse Duration: 00:00:15.34 from stderr
        for line in res.stderr.splitlines():
            if "Duration:" in line:
                dur_str = line.split("Duration:")[1].split(",")[0].strip()
                h, m, s = dur_str.split(":")
                return float(h) * 3600 + float(m) * 60 + float(s)
    except Exception:
        pass

    return 30.0
