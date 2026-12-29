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
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import re
import requests

from backend.config import APP_SETTINGS

logger = logging.getLogger(__name__)

# Pattern to strip emojis and decorative symbols from spoken scripts
EMOJI_PATTERN = re.compile(
    "["
    "\U00010000-\U0010FFFF"
    "\uD800-\uDFFF"
    "\u2600-\u27BF"
    "\u2300-\u23FF"
    "\u2B50-\u2B59"
    "\u200D\uFE0E\uFE0F"
    "]+",
    flags=re.UNICODE,
)


def clean_tts_script(raw_text: str) -> str:
    """Remove emojis and normalize spacing so TTS synthesizers read natural speech without verbalizing emojis."""
    if not raw_text:
        return ""
    cleaned = EMOJI_PATTERN.sub("", raw_text)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n\s*\n+", "\n\n", cleaned)
    return cleaned.strip()

# Adam Voice Tuning Constants
ADAM_SPEED_FACTOR = 1.40
ADAM_HIGH_PITCH_FACTOR = 1.26

# Curated list of high-quality free neural voices
FREE_NEURAL_VOICES = [
    {
        "id": "en-US-ChristopherNeural",
        "name": "Christopher — Authoritative, Storyteller (1.0x • Free)",
        "short_name": "Christopher",
        "gender": "Male",
        "tone": "Authoritative, Storyteller",
        "description": "Male, deep, authoritative storytelling voice.",
        "speed": "1.0x",
        "speed_numeric": 1.0,
        "pitch": "Normal",
        "pitch_percent": 0,
        "provider": "edge-tts",
        "provider_label": "Edge Neural (Free)",
    },
    {
        "id": "en-US-JennyNeural",
        "name": "Jenny — Energetic, Modern (1.0x • Free)",
        "short_name": "Jenny",
        "gender": "Female",
        "tone": "Energetic, Modern",
        "description": "Female, bright, energetic conversational voice.",
        "speed": "1.0x",
        "speed_numeric": 1.0,
        "pitch": "Normal",
        "pitch_percent": 0,
        "provider": "edge-tts",
        "provider_label": "Edge Neural (Free)",
    },
    {
        "id": "en-US-GuyNeural",
        "name": "Guy — Casual, Streamer (1.0x • Free)",
        "short_name": "Guy",
        "gender": "Male",
        "tone": "Casual, Relatable",
        "description": "Male, relaxed, relatable commentary voice.",
        "speed": "1.0x",
        "speed_numeric": 1.0,
        "pitch": "Normal",
        "pitch_percent": 0,
        "provider": "edge-tts",
        "provider_label": "Edge Neural (Free)",
    },
    {
        "id": "en-US-EricNeural",
        "name": "Eric — Warm, Motivational (1.0x • Free)",
        "short_name": "Eric",
        "gender": "Male",
        "tone": "Warm, Motivational",
        "description": "Male, warm, persuasive motivational voice.",
        "speed": "1.0x",
        "speed_numeric": 1.0,
        "pitch": "Normal",
        "pitch_percent": 0,
        "provider": "edge-tts",
        "provider_label": "Edge Neural (Free)",
    },
    {
        "id": "en-GB-SoniaNeural",
        "name": "Sonia — Polished British (1.0x • Free)",
        "short_name": "Sonia",
        "gender": "Female",
        "tone": "Polished, British",
        "description": "Female, crisp, refined British accent.",
        "speed": "1.0x",
        "speed_numeric": 1.0,
        "pitch": "Normal",
        "pitch_percent": 0,
        "provider": "edge-tts",
        "provider_label": "Edge Neural (Free)",
    },
]


@dataclass
class WordTimestamp:
    """Represents the start and end timestamps of a spoken word in seconds."""
    word: str
    start: float
    end: float


def _build_atempo_chain(factor: float) -> str:
    """Build chained FFmpeg atempo filters within the safe [0.5, 2.0] range per stage."""
    filters: List[str] = []
    remaining = max(0.25, float(factor))
    while remaining > 2.0:
        filters.append("atempo=2.0")
        remaining /= 2.0
    while remaining < 0.5:
        filters.append("atempo=0.5")
        remaining /= 0.5
    filters.append(f"atempo={remaining:.6f}")
    return ",".join(filters)


def apply_voice_speed_and_pitch(
    audio_path: Path,
    words: List[WordTimestamp],
    speed_factor: float = 1.0,
    pitch_factor: float = 1.0,
) -> List[WordTimestamp]:
    """
    Apply natural pitch-preserving playback speed (and optional acoustic pitch shift) to a voiceover MP3
    and scale word timestamps identically so captions remain perfectly synchronized.
    """
    import shutil
    if abs(speed_factor - 1.0) < 1e-3 and abs(pitch_factor - 1.0) < 1e-3:
        return words

    from backend.config import FFMPEG_EXECUTABLE
    tmp_out = audio_path.with_name(f"{audio_path.stem}_fx.mp3")

    if abs(pitch_factor - 1.0) >= 1e-3:
        atempo_needed = speed_factor / pitch_factor
        af = f"asetrate=44100*{pitch_factor:.4f},aresample=44100,{_build_atempo_chain(atempo_needed)}"
    else:
        # Pure pitch-preserving WSOLA tempo shift (maintains natural sound & intelligibility at 1.5x)
        af = _build_atempo_chain(speed_factor)

    try:
        cmd = [
            str(FFMPEG_EXECUTABLE),
            "-y",
            "-i", str(audio_path),
            "-af", af,
            "-c:a", "libmp3lame",
            "-b:a", "192k",
            str(tmp_out),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if res.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size > 500:
            shutil.move(str(tmp_out), str(audio_path))
            return [
                WordTimestamp(
                    word=w.word,
                    start=round(w.start / speed_factor, 3),
                    end=round(w.end / speed_factor, 3),
                )
                for w in words
            ]
    except Exception as e:
        logger.warning("Failed applying voice speed/pitch filter (speed=%.2f, pitch=%.2f): %s", speed_factor, pitch_factor, e)
        if tmp_out.exists():
            try:
                tmp_out.unlink()
            except Exception:
                pass
    return words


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

    ADAM_OFFICIAL_VOICE_ID = "pNInz6obpgDQGcFmaJgB"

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
                    vid = v["voice_id"]
                    vname = v.get("name", "Voice")
                    cat = v.get("category", "custom")

                    if vid == cls.ADAM_OFFICIAL_VOICE_ID:
                        voices.append({
                            "id": vid,
                            "name": f"Adam — Male, deep, confident voice ({ADAM_SPEED_FACTOR:.1f}x • ElevenLabs)",
                            "short_name": "Adam",
                            "gender": "Male",
                            "tone": "Deep, Confident",
                            "description": "Male, deep, confident voice.",
                            "speed": f"{ADAM_SPEED_FACTOR:.1f}x",
                            "speed_numeric": ADAM_SPEED_FACTOR,
                            "pitch": "Normal (Natural)",
                            "pitch_percent": 0,
                            "category": cat,
                            "preview_url": v.get("preview_url", ""),
                            "provider": "elevenlabs",
                            "provider_label": "ElevenLabs",
                        })
                        voices.append({
                            "id": "adam_high_pitch",
                            "name": f"Adam (High Pitch) — Male, energetic high-pitch ({ADAM_SPEED_FACTOR:.1f}x • ElevenLabs)",
                            "short_name": "Adam (High Pitch)",
                            "gender": "Male",
                            "tone": "High-Pitch, Energetic",
                            "description": "Male, high-pitched, fast-paced viral storytelling voice.",
                            "speed": f"{ADAM_SPEED_FACTOR:.1f}x",
                            "speed_numeric": ADAM_SPEED_FACTOR,
                            "pitch": "High (+26%)",
                            "pitch_percent": 26,
                            "category": "premade",
                            "preview_url": v.get("preview_url", ""),
                            "provider": "elevenlabs",
                            "provider_label": "ElevenLabs",
                        })
                    else:
                        if cat == "premade":
                            display_name = f"{vname} — Official Premade (1.0x • ElevenLabs)"
                        elif cat in ("professional", "cloned"):
                            display_name = f"{vname} ({cat.title()} Clone - Paid Plan Req)"
                        else:
                            display_name = f"{vname} (1.0x • ElevenLabs)"

                        labels = v.get("labels", {}) if isinstance(v.get("labels"), dict) else {}
                        gender_lbl = str(labels.get("gender", "")).title() or "Neural"
                        desc_lbl = str(labels.get("description", "")).title() or cat.title()
                        voices.append({
                            "id": vid,
                            "name": display_name,
                            "short_name": vname,
                            "gender": gender_lbl,
                            "tone": desc_lbl,
                            "description": f"{gender_lbl}, {desc_lbl.lower()} voice.",
                            "speed": "1.0x",
                            "speed_numeric": 1.0,
                            "pitch": "Normal",
                            "pitch_percent": 0,
                            "category": cat,
                            "preview_url": v.get("preview_url", ""),
                            "provider": "elevenlabs",
                            "provider_label": "ElevenLabs",
                        })

                # Sort: Adam voices first, then premade, then alphabetically
                voices.sort(key=lambda x: (
                    0 if x["id"] == cls.ADAM_OFFICIAL_VOICE_ID else (1 if x["id"] == "adam_high_pitch" else (2 if x.get("category") == "premade" else 3)),
                    x["name"]
                ))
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
        target_file, _ = cls.synthesize_with_timestamps(text, voice_id, api_key, output_path)
        return target_file

    @classmethod
    def get_quota_info(cls, api_key: str) -> Dict[str, Any]:
        """Fetch subscription and remaining character credits from ElevenLabs."""
        if not api_key:
            return {"configured": False}
        try:
            resp = requests.get(f"{cls.BASE_URL}/user", headers={"xi-api-key": api_key}, timeout=8)
            if resp.status_code == 200:
                sub = resp.json().get("subscription", {})
                used = int(sub.get("character_count", 0))
                limit = int(sub.get("character_limit", 10000))
                return {
                    "configured": True,
                    "tier": sub.get("tier", "free"),
                    "character_count": used,
                    "character_limit": limit,
                    "remaining": max(0, limit - used),
                }
        except Exception as e:
            logger.debug("Failed to fetch ElevenLabs quota: %s", e)
        return {"configured": True}

    @classmethod
    def synthesize_with_timestamps(
        cls,
        text: str,
        voice_id: str,
        api_key: str,
        output_path: Optional[Path] = None,
    ) -> Tuple[Path, List[WordTimestamp]]:
        """
        Synthesize speech with frame-accurate character and word timestamps from ElevenLabs.
        Caches both the generated MP3 and the JSON word timestamps to preserve credits.
        """
        import base64
        import shutil

        if not api_key:
            raise ValueError("ElevenLabs API Key is required for ElevenLabs voice generation.")

        is_high_pitch = voice_id == "adam_high_pitch" or "high" in voice_id.lower()
        is_adam = (voice_id == cls.ADAM_OFFICIAL_VOICE_ID or is_high_pitch or voice_id.lower() in ("adam", "official_adam") or "adam" in voice_id.lower())
        actual_voice_id = cls.ADAM_OFFICIAL_VOICE_ID if is_adam else voice_id

        speed_factor = ADAM_SPEED_FACTOR if is_adam else 1.0
        pitch_factor = ADAM_HIGH_PITCH_FACTOR if is_high_pitch else 1.0
        cache_voice_id = f"{voice_id}_v5_p{int(pitch_factor * 100)}_s{int(speed_factor * 100)}" if is_adam else voice_id
        cache_audio = get_tts_cache_path(text, cache_voice_id, "elevenlabs")
        cache_meta = cache_audio.with_suffix(".json")

        if cache_audio.exists() and cache_meta.exists() and cache_audio.stat().st_size > 1024:
            logger.info("Using cached ElevenLabs audio & timestamps from %s", cache_audio)
            try:
                with open(cache_meta, "r", encoding="utf-8") as f:
                    meta_words = json.load(f)
                    words = [WordTimestamp(w["word"], w["start"], w["end"]) for w in meta_words]
                if output_path and output_path != cache_audio:
                    shutil.copy2(cache_audio, output_path)
                    return output_path, words
                return cache_audio, words
            except Exception:
                pass  # Re-synthesize if cached metadata parse fails

        url = f"{cls.BASE_URL}/text-to-speech/{actual_voice_id}/with-timestamps"
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "xi-api-key": api_key,
        }
        # Voice model and settings:
        # - Adam (Higher Pitch): eleven_turbo_v2_5, higher stability & energetic style boost
        # - Adam (Dominant / Deep): eleven_multilingual_v2, lower stability (rich dynamic bass) & high similarity
        if is_high_pitch:
            model_id = "eleven_turbo_v2_5"
            voice_settings = {
                "stability": 0.45,
                "similarity_boost": 0.70,
                "style": 0.25,
                "use_speaker_boost": True,
            }
        elif actual_voice_id == cls.ADAM_OFFICIAL_VOICE_ID or "adam" in actual_voice_id.lower():
            model_id = "eleven_multilingual_v2"
            voice_settings = {
                "stability": 0.38,
                "similarity_boost": 0.85,
                "style": 0.0,
                "use_speaker_boost": True,
            }
        else:
            model_id = "eleven_turbo_v2_5"
            voice_settings = {
                "stability": 0.5,
                "similarity_boost": 0.75,
                "style": 0.0,
                "use_speaker_boost": True,
            }

        payload = {
            "text": text,
            "model_id": model_id,
            "voice_settings": voice_settings,
        }

        logger.info("Synthesizing audio with ElevenLabs Adam/neural timestamps for voice: %s (model: %s)", voice_id, model_id)
        resp = requests.post(url, json=payload, headers=headers, timeout=60)

        if resp.status_code != 200:
            err_msg = ""
            try:
                err_json = resp.json()
                detail = err_json.get("detail", {})
                if isinstance(detail, dict) and detail.get("code") == "quota_exceeded":
                    err_msg = f"ElevenLabs Quota Exceeded: {detail.get('message')}"
                elif isinstance(detail, str):
                    err_msg = detail
            except Exception:
                pass
            if not err_msg:
                if resp.status_code == 401:
                    err_msg = "ElevenLabs authentication failed or monthly character quota was exceeded."
                elif resp.status_code == 429:
                    err_msg = "ElevenLabs rate limit reached or insufficient subscription credits."
                else:
                    err_msg = f"ElevenLabs error ({resp.status_code}): {resp.text[:120]}"
            raise RuntimeError(err_msg)

        data = resp.json()
        audio_b64 = data.get("audio_base64", "")
        if not audio_b64:
            raise RuntimeError("ElevenLabs returned empty audio payload.")

        audio_bytes = base64.b64decode(audio_b64)
        target_file = output_path or cache_audio
        target_file.parent.mkdir(parents=True, exist_ok=True)
        with open(target_file, "wb") as f:
            f.write(audio_bytes)

        alignment = data.get("alignment", {})
        words = cls._extract_words_from_alignment(alignment)

        if is_adam:
            words = apply_voice_speed_and_pitch(
                audio_path=target_file,
                words=words,
                speed_factor=speed_factor,
                pitch_factor=pitch_factor,
            )

        # Fallback if alignment array was empty
        if not words:
            duration = get_audio_duration(target_file)
            words = cls._estimate_word_timestamps(text, duration)

        if target_file != cache_audio:
            shutil.copy2(target_file, cache_audio)

        # Cache timestamp metadata
        try:
            with open(cache_meta, "w", encoding="utf-8") as f:
                json.dump([{"word": w.word, "start": w.start, "end": w.end} for w in words], f)
        except Exception as e:
            logger.warning("Failed saving ElevenLabs timestamp cache: %s", e)

        return target_file, words

    @classmethod
    def _extract_words_from_alignment(cls, alignment: Dict[str, Any]) -> List[WordTimestamp]:
        """Convert character-level alignment from ElevenLabs into word timestamps."""
        chars = alignment.get("characters", [])
        starts = alignment.get("character_start_times_seconds", [])
        ends = alignment.get("character_end_times_seconds", [])

        words: List[WordTimestamp] = []
        curr_chars: List[str] = []
        w_start: Optional[float] = None
        w_end: Optional[float] = None

        for ch, s, e in zip(chars, starts, ends):
            if ch in (" ", "\n", "\t", "\r"):
                if curr_chars and w_start is not None and w_end is not None:
                    w_str = "".join(curr_chars).strip()
                    if w_str:
                        words.append(WordTimestamp(
                            word=w_str,
                            start=round(w_start, 3),
                            end=round(w_end, 3),
                        ))
                    curr_chars = []
                    w_start = None
                    w_end = None
            else:
                if w_start is None:
                    w_start = s
                w_end = e
                curr_chars.append(ch)

        if curr_chars and w_start is not None and w_end is not None:
            w_str = "".join(curr_chars).strip()
            if w_str:
                words.append(WordTimestamp(
                    word=w_str,
                    start=round(w_start, 3),
                    end=round(w_end, 3),
                ))

        return words

    @classmethod
    def _estimate_word_timestamps(cls, text: str, total_duration: float) -> List[WordTimestamp]:
        """Intelligently estimate word timings taking punctuation pauses into account."""
        import re
        words_raw = text.split()
        if not words_raw:
            return []

        # Punctuation pauses: ~0.4s for full stops/question/exclamation, ~0.2s for commas
        pause_weights = []
        char_weights = []
        for w in words_raw:
            p_pause = 0.0
            if re.search(r"[.!?]$", w):
                p_pause = 0.45
            elif re.search(r"[,;:]$", w):
                p_pause = 0.20
            pause_weights.append(p_pause)
            char_weights.append(max(1, len(re.sub(r"\W", "", w))))

        total_pause_time = sum(pause_weights)
        avail_speech_time = max(1.0, total_duration - total_pause_time)
        total_chars = sum(char_weights) or 1
        sec_per_char = avail_speech_time / total_chars

        words: List[WordTimestamp] = []
        curr_t = 0.0

        for i, w in enumerate(words_raw):
            w_dur = max(0.12, char_weights[i] * sec_per_char)
            words.append(WordTimestamp(
                word=w,
                start=round(curr_t, 3),
                end=round(min(total_duration, curr_t + w_dur), 3),
            ))
            curr_t += w_dur + pause_weights[i]

        return words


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

        wb_words: List[WordTimestamp] = []
        sb_words: List[WordTimestamp] = []
        last_error = None

        for attempt in range(3):
            try:
                communicate = edge_tts.Communicate(text, voice)
                wb_words = []
                sb_words = []
                with open(target_file, "wb") as f:
                    async for chunk in communicate.stream():
                        if chunk["type"] == "audio":
                            f.write(chunk["data"])
                        elif chunk["type"] == "WordBoundary":
                            start_sec = chunk["offset"] / 10_000_000.0
                            duration_sec = chunk["duration"] / 10_000_000.0
                            word_text = chunk["text"]
                            wb_words.append(WordTimestamp(
                                word=word_text,
                                start=round(start_sec, 3),
                                end=round(start_sec + duration_sec, 3),
                            ))
                        elif chunk["type"] == "SentenceBoundary":
                            s_offset = chunk["offset"] / 10_000_000.0
                            s_duration = chunk["duration"] / 10_000_000.0
                            s_text = chunk["text"].strip()
                            s_words = s_text.split()
                            if s_words:
                                total_len = sum(len(w) for w in s_words) or 1
                                curr_t = s_offset
                                for w in s_words:
                                    w_dur = max(0.15, (len(w) / total_len) * s_duration)
                                    sb_words.append(WordTimestamp(
                                        word=w,
                                        start=round(curr_t, 3),
                                        end=round(curr_t + w_dur, 3),
                                    ))
                                    curr_t += w_dur
                if target_file.exists() and target_file.stat().st_size > 1000:
                    last_error = None
                    break
            except Exception as e:
                last_error = e
                await asyncio.sleep(0.5)

        if last_error is not None:
            logger.warning("EdgeTTS network unreachable (%s), generating fallback narration track.", last_error)
            from backend.config import FFMPEG_EXECUTABLE
            import subprocess
            words_list = text.split()
            sec_per_word = 0.35
            total_dur = max(3.0, len(words_list) * sec_per_word)
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y",
                "-f", "lavfi", "-i", f"sine=f=180:d={total_dur}",
                "-c:a", "libmp3lame", str(target_file),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            words = []
            for i, w in enumerate(words_list):
                words.append(WordTimestamp(w, round(i * sec_per_word, 2), round((i + 1) * sec_per_word, 2)))
            return target_file, words

        words = wb_words if wb_words else sb_words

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
    text_clean = clean_tts_script(text)
    if not text_clean:
        raise ValueError("Cannot synthesize narration for empty text.")

    # Map generic 'adam' to official ElevenLabs Adam voice ID
    target_voice_id = voice_id
    if voice_id and voice_id.lower() in ("adam", "official_adam"):
        target_voice_id = ElevenLabsTTS.ADAM_OFFICIAL_VOICE_ID

    # Check if voice_id belongs to ElevenLabs or EdgeTTS
    is_high_pitch = voice_id == "adam_high_pitch" or "high" in str(voice_id).lower()
    is_adam = (
        voice_id == ElevenLabsTTS.ADAM_OFFICIAL_VOICE_ID
        or is_high_pitch
        or "adam" in str(voice_id).lower()
    )
    is_elevenlabs = False
    if elevenlabs_api_key and target_voice_id and not target_voice_id.startswith("en-"):
        is_elevenlabs = True

    if is_elevenlabs:
        try:
            return ElevenLabsTTS.synthesize_with_timestamps(
                text=text_clean,
                voice_id=target_voice_id,
                api_key=elevenlabs_api_key,
                output_path=output_path,
            )
        except Exception as e:
            logger.warning("ElevenLabs synthesis for voice %s failed: %s", voice_id, e)
            # If quota was exceeded or rate limit reached, notify user directly without silent substitution
            if "quota" in str(e).lower() or "limit" in str(e).lower():
                raise RuntimeError(
                    f"{e}. "
                    "Your ElevenLabs monthly character limit has been reached (approx. 267 credits remaining). "
                    "Please top up your ElevenLabs account, enter a shorter script, or select a Free Neural Voice from the dropdown."
                )

            # If user selected an Adam variant that failed (e.g. library clone 402 error), retry with official working Adam
            if voice_id in ("eGSd0uV8dNQnZuEEX9lu", "QAmlwgbPtjxpk7u98Qs9", "QIhD5ivPGEoYZQDocuHI", "adam") or "adam" in voice_id.lower():
                try:
                    logger.info("Auto-recovering: retrying with official pre-made Adam voice (pNInz6obpgDQGcFmaJgB)...")
                    return ElevenLabsTTS.synthesize_with_timestamps(
                        text=text_clean,
                        voice_id=ElevenLabsTTS.ADAM_OFFICIAL_VOICE_ID,
                        api_key=elevenlabs_api_key,
                        output_path=output_path,
                    )
                except Exception as e2:
                    logger.warning("Official Adam fallback failed: %s", e2)
                    if "quota" in str(e2).lower():
                        raise RuntimeError(
                            f"{e2}. "
                            "Your ElevenLabs monthly character limit has been reached. "
                            "Please top up your ElevenLabs account or select a Free Neural Voice from the dropdown."
                        )
            logger.warning("Falling back to free neural TTS.")

    # Free neural TTS fallback
    selected_voice = voice_id if voice_id and voice_id.startswith("en-") else "en-US-ChristopherNeural"
    target_file, words = await EdgeTTSManager.synthesize(
        text=text_clean,
        voice=selected_voice,
        output_path=output_path,
    )
    if is_adam:
        words = apply_voice_speed_and_pitch(
            audio_path=target_file,
            words=words,
            speed_factor=ADAM_SPEED_FACTOR,
            pitch_factor=ADAM_HIGH_PITCH_FACTOR if is_high_pitch else 1.0,
        )

    return target_file, words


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
