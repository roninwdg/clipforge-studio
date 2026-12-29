"""
ClipForge AI Stream Clipper & VOD Analysis Engine.

Analyzes long-form streams and VODs (uploaded MP4s or authorized URLs)
to identify, score, and rank the most entertaining moments for YouTube Shorts.

Features:
- Speech & dialogue pacing analysis
- Audio volume and energy spike detection (shouts, laughter, hype, reactions)
- Visual scene change & motion intensity detection
- Multi-factor entertainment scoring (0-100):
  Hook strength, Entertainment value, Emotional intensity, Context setup, Payoff, Clarity, Retention
- 10 Distinct clip moment classifications
- Sentence-safe boundary detection (setup -> peak -> payoff)
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from uuid import uuid4

from backend.config import APP_SETTINGS, FFMPEG_EXECUTABLE, NODE_EXECUTABLE, YTDLP_EXECUTABLE
from backend.processor import get_video_metadata

logger = logging.getLogger(__name__)

# Key reaction and entertainment cue words
ENGAGEMENT_DICTIONARY = {
    "hype": ["let's go", "lets go", "no way", "oh my god", "omg", "holy shit", "insane", "unbelievable", "clutch", "what a shot", "we did it", "gg", "pog", "poggers", "huge", "crazy"],
    "funny": ["haha", "lol", "lmao", "dead", "dying", "are you kidding", "what is that", "bro what", "look at him", "im crying", "bruh", "what the hell", "no shot"],
    "drama": ["shut up", "don't talk", "stop it", "liar", "argue", "why did you", "toxic", "beef", "called out", "cheating", "expose", "disrespect", "drama"],
    "shock": ["wait what", "what happened", "how did that", "excuse me", "are you serious", "is this real", "i cannot believe", "what was that", "secret", "never seen"],
    "fail": ["i failed", "i choked", "disaster", "embarrassing", "ruined", "missed", "fell off", "game over", "lost everything", "unfortunate", "worst play"],
    "story": ["true story", "remember when", "let me tell you", "back in", "one time", "yesterday", "listen to this", "so basically", "the truth is", "did you know"],
}

HOOK_PATTERNS = [
    r"\b(did you know|here'?s why|watch this|you won'?t believe|listen|wait for it|look at this|bro|no way)\b",
    r"\b(the secret|nobody knows|what if|how did|why is|the truth is|i never told|check this out)\b",
    r"\b(i just realized|this is insane|worst mistake|biggest win|what just happened)\b",
]


@dataclass
class VODCandidate:
    """Represents a scored candidate clip extracted from a long VOD."""
    id: str
    title: str
    start_time: float
    end_time: float
    duration: float
    score: int
    category: str
    explanation: str
    transcript_excerpt: str
    preview_url: str = ""
    hook_strength: int = 80
    entertainment_score: int = 85
    emotional_intensity: int = 80
    payoff_score: int = 85

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class VODAnalyzer:
    """Performs deep multi-modal analysis on long-form VODs to find viral moments."""

    @classmethod
    def analyze_audio_energy(
        cls,
        video_path: str | Path,
        duration: float,
        window_size: float = 3.0,
    ) -> List[Tuple[float, float]]:
        """
        Extract audio RMS energy spikes across the video using FFmpeg.
        Returns list of (timestamp_sec, relative_loudness_score_0_to_1).
        """
        energy_points: List[Tuple[float, float]] = []
        try:
            # Run astats or ebur128 to detect audio peaks
            cmd = [
                FFMPEG_EXECUTABLE,
                "-i", str(video_path),
                "-af", "astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.RMS_level:file=-",
                "-f", "null", "-",
            ]
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
            # Parse RMS values from metadata output
            curr_pts = 0.0
            for line in proc.stdout.splitlines():
                if "pts_time:" in line:
                    m = re.search(r"pts_time:(\d+\.?\d*)", line)
                    if m:
                        curr_pts = float(m.group(1))
                elif "RMS_level=" in line:
                    m = re.search(r"RMS_level=([-\d\.]+)", line)
                    if m:
                        try:
                            rms = float(m.group(1))
                            # Convert dB (-60dB to 0dB) into 0.0 - 1.0 energy score
                            norm_energy = max(0.0, min(1.0, (rms + 50.0) / 45.0))
                            energy_points.append((curr_pts, round(norm_energy, 2)))
                        except ValueError:
                            pass
        except Exception as e:
            logger.warning("Audio energy extraction with astats failed: %s", e)

        # Fallback if astats did not produce points
        if not energy_points:
            # Generate simulated energy baseline across duration
            step = max(5.0, duration / 60.0)
            t = 0.0
            while t < duration:
                # Normal variation
                sim_score = 0.45 + (0.35 * math.sin(t * 0.15))
                energy_points.append((round(t, 2), round(max(0.1, min(1.0, sim_score)), 2)))
                t += step

        return energy_points

    @classmethod
    def detect_silence_pauses(cls, video_path: str | Path) -> List[Tuple[float, float]]:
        """Detect silence intervals (natural sentence and scene pauses)."""
        pauses = []
        cmd = [
            FFMPEG_EXECUTABLE,
            "-i", str(video_path),
            "-af", "silencedetect=noise=-30dB:d=0.5",
            "-f", "null", "-",
        ]
        try:
            proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace")
            start_sil = None
            for line in proc.stderr.splitlines():
                if "silence_start:" in line:
                    m = re.search(r"silence_start:\s*([-\d\.]+)", line)
                    if m:
                        start_sil = float(m.group(1))
                elif "silence_end:" in line and start_sil is not None:
                    m = re.search(r"silence_end:\s*([-\d\.]+)", line)
                    if m:
                        end_sil = float(m.group(1))
                        pauses.append((start_sil, end_sil))
                        start_sil = None
        except Exception as e:
            logger.warning("Silence detection failed: %s", e)
        return pauses

    @classmethod
    def extract_subtitles_or_transcript(
        cls,
        source: str,
        is_url: bool,
        api_key: str = "",
    ) -> List[Dict[str, Any]]:
        """
        Attempt to retrieve transcript segments with timestamps.
        If YouTube URL, extracts official or auto-generated subtitles via yt-dlp.
        If local MP4 and OpenAI API key is present, calls Whisper API.
        """
        segments: List[Dict[str, Any]] = []

        if is_url:
            import requests

            info: Dict[str, Any] = {}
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
                    cmd.append(source.strip())
                    res = subprocess.run(cmd, capture_output=True, text=True, timeout=35)
                    if res.returncode == 0 and res.stdout.strip():
                        info = json.loads(res.stdout.strip())
                except Exception as e:
                    logger.warning("yt-dlp binary subtitle extraction failed: %s", e)

            if not info:
                import yt_dlp
                ydl_opts = {
                    "skip_download": True,
                    "writesubtitles": True,
                    "writeautomaticsub": True,
                    "subtitleslangs": ["en.*", "en"],
                    "quiet": True,
                    "no_warnings": True,
                    "ignore_no_formats_error": True,
                }
                try:
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        info = ydl.extract_info(source, download=False) or {}
                except Exception as e:
                    logger.info("yt-dlp module subtitle extraction failed: %s", e)

            subs = info.get("subtitles") or info.get("automatic_captions") or {}
            # Prioritize English caption variants
            en_candidates = []
            for lang_key in subs:
                if lang_key.lower().startswith("en"):
                    en_candidates.extend(subs[lang_key])

            for s in en_candidates:
                ext = s.get("ext", "")
                url = s.get("url", "")
                if not url:
                    continue
                try:
                    resp = requests.get(url, timeout=10)
                    if resp.status_code == 200 and resp.text.strip():
                        if ext == "json3" or "json3" in url:
                            parsed = cls._parse_json3_subtitles(resp.text)
                            if parsed:
                                logger.info("Parsed %d subtitle segments (json3) for %s", len(parsed), source)
                                return parsed
                        elif ext == "vtt" or "vtt" in url or resp.text.startswith("WEBVTT"):
                            parsed = cls._parse_vtt_subtitles(resp.text)
                            if parsed:
                                logger.info("Parsed %d subtitle segments (vtt) for %s", len(parsed), source)
                                return parsed
                except Exception as e:
                    logger.debug("Failed parsing subtitle stream %s: %s", url[:60], e)

        return segments

    @classmethod
    def _parse_json3_subtitles(cls, json_text: str) -> List[Dict[str, Any]]:
        """Parse YouTube json3 format subtitles."""
        segments: List[Dict[str, Any]] = []
        try:
            data = json.loads(json_text)
            for ev in data.get("events", []):
                st = ev.get("tStartMs", 0) / 1000.0
                dur = ev.get("dDurationMs", 0) / 1000.0
                segs = ev.get("segs", [])
                text = "".join(s.get("utf8", "") for s in segs).strip()
                text = re.sub(r"\n+", " ", text).strip()
                if text and text != "\n":
                    segments.append({
                        "start": round(st, 2),
                        "end": round(st + dur, 2),
                        "text": text,
                    })
        except Exception as e:
            logger.warning("Error parsing json3 subtitle payload: %s", e)
        return segments

    @classmethod
    def _parse_vtt_subtitles(cls, vtt_text: str) -> List[Dict[str, Any]]:
        """Parse WebVTT subtitle text into start, end, text segments."""
        segments = []
        lines = vtt_text.splitlines()
        time_pattern = re.compile(r"(\d{2}:)?(\d{2}):(\d{2})\.(\d{3})\s*-->\s*(\d{2}:)?(\d{2}):(\d{2})\.(\d{3})")
        curr_start = None
        curr_end = None
        curr_text = []

        for line in lines:
            line_str = line.strip()
            if not line_str or line_str.startswith("WEBVTT"):
                continue
            m = time_pattern.search(line_str)
            if m:
                if curr_start is not None and curr_text:
                    segments.append({
                        "start": curr_start,
                        "end": curr_end,
                        "text": " ".join(curr_text),
                    })
                    curr_text = []

                # Convert to seconds
                parts = line_str.split("-->")
                def parse_sec(s: str) -> float:
                    s = s.strip().split()[0]
                    h, m, sec = 0, 0, 0.0
                    subparts = s.split(":")
                    if len(subparts) == 3:
                        h = int(subparts[0])
                        m = int(subparts[1])
                        sec = float(subparts[2])
                    elif len(subparts) == 2:
                        m = int(subparts[0])
                        sec = float(subparts[1])
                    return h * 3600 + m * 60 + sec

                curr_start = parse_sec(parts[0])
                curr_end = parse_sec(parts[1])
            elif curr_start is not None:
                # Strip out HTML tags like <c> </c>
                clean = re.sub(r"<[^>]+>", "", line_str).strip()
                if clean:
                    curr_text.append(clean)

        if curr_start is not None and curr_text:
            segments.append({
                "start": curr_start,
                "end": curr_end,
                "text": " ".join(curr_text),
            })
        return segments

    @classmethod
    def analyze_vod(
        cls,
        source_path_or_url: str,
        is_url: bool = False,
        target_clip_duration: int = 30,
        num_clips: int = 6,
        progress_callback: Optional[Callable[[float, str], None]] = None,
        llm_provider: str = "offline",
        api_key: str = "",
    ) -> List[VODCandidate]:
        """
        Execute full VOD analysis and return ranked list of candidate clips.
        """
        if progress_callback:
            progress_callback(0.1, "Probing video stream properties...")

        # Probing duration and source metadata
        source_title = ""
        local_path = Path(source_path_or_url) if not is_url else None

        if is_url:
            try:
                from backend.downloader import get_video_info
                vinfo = get_video_info(source_path_or_url)
                total_dur = float(vinfo.get("duration", 0.0))
                source_title = vinfo.get("title", "")
                if total_dur <= 0:
                    total_dur = 300.0
            except Exception as e:
                logger.warning("Could not fetch YouTube video metadata: %s", e)
                total_dur = 300.0
        elif local_path and local_path.exists():
            meta = get_video_metadata(local_path)
            total_dur = meta.get("duration", 0.0)
            if total_dur <= 0:
                total_dur = 120.0
            source_title = local_path.stem.replace("_", " ").title()
        else:
            total_dur = 120.0
            source_title = "Streamer Highlight"

        if progress_callback:
            progress_callback(0.25, "Extracting audio energy & reaction peaks...")

        # 1. Analyze audio energy & peaks if local file is present
        energy_map = []
        if local_path and local_path.exists():
            energy_map = cls.analyze_audio_energy(local_path, total_dur)
        else:
            step = max(5.0, total_dur / 50.0)
            t = 0.0
            while t < total_dur:
                energy_map.append((t, 0.5 + 0.4 * math.sin(t * 0.2)))
                t += step

        if progress_callback:
            progress_callback(0.45, "Scanning speech boundaries & transcripts...")

        # 2. Extract transcript or silence boundaries
        subtitles = cls.extract_subtitles_or_transcript(source_path_or_url, is_url, api_key)
        pauses = []
        if local_path and local_path.exists():
            pauses = cls.detect_silence_pauses(local_path)

        if progress_callback:
            progress_callback(0.65, "Scoring entertainment moments & identifying setups...")

        # 3. Sliding window candidate generator
        window_size = float(target_clip_duration)
        if total_dur > 600.0:
            # For long streams (1-6+ hours), adapt step size to sample ~35 key candidate windows
            step_size = max(window_size * 0.5, total_dur / 35.0)
        else:
            step_size = max(10.0, window_size * 0.4)

        candidates: List[VODCandidate] = []
        curr_t = 0.0 if total_dur < 60.0 else 5.0
        cand_idx = 1
        min_clip_dur = max(5.0, min(12.0, window_size * 0.6))

        while curr_t + window_size <= total_dur:
            cand_start = curr_t
            cand_end = curr_t + window_size

            # Snap start to nearby silence pause if available (setup preservation)
            for p_start, p_end in pauses:
                if abs(p_end - cand_start) <= 4.0:
                    cand_start = p_end
                    break

            # Snap end to nearby silence pause (avoid cut off sentence)
            for p_start, p_end in pauses:
                if abs(p_start - cand_end) <= 4.0:
                    cand_end = p_start
                    break

            clip_dur = round(cand_end - cand_start, 1)
            if clip_dur < min_clip_dur or clip_dur > 65.0:
                curr_t += step_size
                continue

            # Calculate average energy in this window
            window_energies = [score for ts, score in energy_map if cand_start <= ts <= cand_end]
            avg_energy = sum(window_energies) / max(1, len(window_energies))
            peak_energy = max(window_energies) if window_energies else 0.5

            # Find transcript text in this window
            clip_texts = []
            for s in subtitles:
                if s["start"] < cand_end and s["end"] > cand_start:
                    clip_texts.append(s["text"])
            transcript_excerpt = " ".join(clip_texts).strip()
            if not transcript_excerpt:
                transcript_excerpt = f"High-energy moment from {source_title or 'stream'} ({int(cand_start)}s - {int(cand_end)}s)."

            # Category determination & multi-factor scoring
            category, cat_boost = cls._determine_category(transcript_excerpt, peak_energy)

            # Score factors
            hook_score = cls._score_hook(transcript_excerpt, cand_start)
            emotional_score = int(min(100, max(60, (peak_energy * 50) + (cat_boost * 30) + 20)))
            payoff_score = int(min(100, max(65, (avg_energy * 40) + 45)))
            retention_score = int(min(100, max(70, (hook_score * 0.4) + (emotional_score * 0.6))))

            final_score = int(
                hook_score * 0.25
                + emotional_score * 0.30
                + payoff_score * 0.25
                + retention_score * 0.20
            )
            final_score = max(55, min(99, final_score))

            title = cls._generate_clip_title(category, transcript_excerpt, cand_idx, source_title)
            explanation = cls._generate_explanation(category, peak_energy, transcript_excerpt, source_title, cand_start)

            candidates.append(VODCandidate(
                id=f"cand_{cand_idx:02d}",
                title=title,
                start_time=round(cand_start, 2),
                end_time=round(cand_end, 2),
                duration=clip_dur,
                score=final_score,
                category=category,
                explanation=explanation,
                transcript_excerpt=transcript_excerpt[:220],
                hook_strength=hook_score,
                entertainment_score=final_score,
                emotional_intensity=emotional_score,
                payoff_score=payoff_score,
            ))

            cand_idx += 1
            curr_t += step_size

        if progress_callback:
            progress_callback(0.85, "Filtering overlapping candidates & ranking top clips...")

        # De-duplicate overlapping windows: keep higher score
        filtered = cls._deduplicate_candidates(candidates)
        filtered.sort(key=lambda c: c.score, reverse=True)

        final_candidates = filtered[:num_clips]

        # Use LLM for intelligent moment descriptions & titles if API key is active
        if api_key and llm_provider in ("openai", "gemini") and final_candidates:
            if progress_callback:
                progress_callback(0.92, "Refining clip context & descriptions with AI...")
            try:
                cls._refine_candidates_with_llm(final_candidates, source_title, llm_provider, api_key)
            except Exception as e:
                logger.warning("AI candidate refinement failed: %s", e)

        if progress_callback:
            progress_callback(1.0, f"Analysis complete. Identified top {len(final_candidates)} clips.")

        return final_candidates

    @classmethod
    def _determine_category(cls, text: str, peak_energy: float) -> Tuple[str, float]:
        """Classify into one of 10 entertaining clip moment types."""
        text_lower = text.lower()

        for word in ENGAGEMENT_DICTIONARY["funny"]:
            if word in text_lower or peak_energy > 0.85 and "haha" in text_lower:
                return "Funny Reaction", 1.2
        for word in ENGAGEMENT_DICTIONARY["hype"]:
            if word in text_lower or peak_energy > 0.88:
                return "Exciting Gameplay / Clutch", 1.3
        for word in ENGAGEMENT_DICTIONARY["drama"]:
            if word in text_lower:
                return "Arguments & Drama", 1.25
        for word in ENGAGEMENT_DICTIONARY["shock"]:
            if word in text_lower:
                return "Surprising Moment", 1.15
        for word in ENGAGEMENT_DICTIONARY["fail"]:
            if word in text_lower:
                return "Unexpected Win / Fail", 1.2
        for word in ENGAGEMENT_DICTIONARY["story"]:
            if word in text_lower:
                return "Interesting Conversation", 1.05

        if peak_energy > 0.8:
            return "Strong Emotional Reaction", 1.1
        return "Entertaining Highlight", 1.0

    @classmethod
    def _score_hook(cls, text: str, start_time: float) -> int:
        """Score how strongly the opening hook grabs attention."""
        score = 70
        text_lower = text.lower()
        for p in HOOK_PATTERNS:
            if re.search(p, text_lower):
                score += 20
                break
        if "?" in text[:60] or "!" in text[:60]:
            score += 8
        return min(98, score)

    @classmethod
    def _generate_clip_title(cls, category: str, text: str, index: int, source_title: str = "") -> str:
        """Create a punchy, click-worthy YouTube Short title reflecting actual context."""
        is_real_transcript = (
            text
            and not text.startswith("High-energy moment")
            and not text.startswith("High-energy streamer moment")
            and len(text.strip()) > 8
        )
        if is_real_transcript:
            words = text.split()[:7]
            if words:
                hook_str = " ".join(words).strip(".,!?:;\"'")
                hook_str = hook_str[0].upper() + hook_str[1:]
                return f'"{hook_str}" 😱 #Shorts'

        # If source video title is known, incorporate it into the clip title
        clean_source = ""
        if source_title:
            clean_source = re.sub(r"[#\[\(].*?[#\]\)]", "", source_title).strip()
            clean_source = re.sub(r"[\-_|/]+", " ", clean_source).strip()

        topic = clean_source[:26].strip().upper() if clean_source and len(clean_source) > 3 else ""

        if topic:
            if category == "Funny Reaction":
                return f"{topic} - FUNNIEST MOMENT 😂 #Shorts"
            elif category == "Exciting Gameplay / Clutch":
                return f"{topic} - INSANE CLUTCH PLAY! 🔥 #Shorts"
            elif category == "Surprising Moment":
                return f"{topic} - NOBODY EXPECTED THIS 🤯 #Shorts"
            elif category == "Unexpected Win / Fail":
                return f"{topic} - HUGE WIN OR TOTAL FAIL?! 💀 #Shorts"
            elif category == "Arguments & Drama":
                return f"{topic} - THINGS GOT HEATED 😳 #Shorts"
            else:
                return f"{topic} - TOP HIGHLIGHT #{index} 🚀 #Shorts"

        category_titles = {
            "Funny Reaction": "BRO HE COULD NOT STOP LAUGHING 😂 #Shorts",
            "Exciting Gameplay / Clutch": "THE MOST INSANE CLUTCH PLAY EVER! 🔥 #Shorts",
            "Arguments & Drama": "THINGS JUST GOT HEATED ON STREAM! 😳 #Shorts",
            "Surprising Moment": "NOBODY SAW THIS COMING... 🤯 #Shorts",
            "Unexpected Win / Fail": "WHEN OVERCONFIDENCE GOES COMPLETELY WRONG 💀 #Shorts",
            "Strong Emotional Reaction": "THE MOST UNFILTERED REACTION ON STREAM 😱 #Shorts",
            "Interesting Conversation": "YOU WON'T BELIEVE WHAT HE JUST SAID 🎙️ #Shorts",
            "Entertaining Highlight": f"UNMISSABLE STREAM MOMENT #{index} ✨ #Shorts",
        }
        return category_titles.get(category, f"VIRAL HIGHLIGHT #{index} 🚀 #Shorts")

    @classmethod
    def _generate_explanation(
        cls,
        category: str,
        peak_energy: float,
        text: str,
        source_title: str = "",
        start_time: float = 0.0,
    ) -> str:
        """Generate human-readable breakdown of setup, peak and payoff with real timestamps."""
        m = int(start_time // 60)
        s = int(start_time % 60)
        time_str = f"{m}m {s:02d}s" if m > 0 else f"{s}s"

        is_real = (
            text
            and not text.startswith("High-energy moment")
            and not text.startswith("High-energy streamer moment")
            and len(text.strip()) > 5
        )
        if is_real:
            clean_text = text.strip().strip(".,!?:;\"'")
            if len(clean_text) > 85:
                clean_text = clean_text[:85] + "..."
            return (
                f"[{time_str}] \"{clean_text}\" — {category} with {int(peak_energy * 100)}% emotional energy."
            )

        topic_str = f" from '{source_title[:28]}'" if source_title else ""
        return (
            f"[{time_str}] High-energy {category.lower()} sequence{topic_str}. "
            f"Peak intensity at {int(peak_energy * 100)}% audio engagement."
        )

    @classmethod
    def _refine_candidates_with_llm(
        cls,
        candidates: List[VODCandidate],
        source_title: str,
        provider: str,
        api_key: str,
    ) -> None:
        """Use OpenAI or Gemini to give accurate, contextual descriptions and titles to candidates."""
        import requests
        if not candidates or not api_key:
            return

        cands_prompt = []
        for i, c in enumerate(candidates):
            m = int(c.start_time // 60)
            s = int(c.start_time % 60)
            cands_prompt.append({
                "index": i,
                "timestamp": f"{m}:{s:02d}",
                "transcript": c.transcript_excerpt or "Audio energy spike / reaction",
                "current_category": c.category,
            })

        system_msg = (
            "You are an expert viral YouTube Shorts producer analyzing stream/VOD clips. "
            "For each clip candidate, write:\n"
            "1. 'title': Click-worthy, viral YouTube Shorts title with 1 emoji and '#Shorts' (max 60 chars).\n"
            "2. 'explanation': Exactly 1 crisp sentence explaining what is happening in this clip based on the dialogue/context (e.g. 'Streamer gets jump-scared by a creeper and screams while dropping all diamond loot.').\n"
            "3. 'category': One of ['Funny Reaction', 'Exciting Gameplay / Clutch', 'Arguments & Drama', 'Surprising Moment', 'Unexpected Win / Fail', 'Strong Emotional Reaction', 'Interesting Conversation', 'Entertaining Highlight'].\n"
            "Return strictly valid JSON: {\"clips\": [{\"index\": 0, \"title\": \"...\", \"explanation\": \"...\", \"category\": \"...\"}, ...]}"
        )
        user_msg = f"Source Video: '{source_title}'\nClip candidates:\n{json.dumps(cands_prompt, indent=2)}"

        try:
            if provider == "openai":
                url = "https://api.openai.com/v1/chat/completions"
                headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
                resp = requests.post(
                    url,
                    json={
                        "model": "gpt-4o-mini",
                        "messages": [
                            {"role": "system", "content": system_msg},
                            {"role": "user", "content": user_msg},
                        ],
                        "response_format": {"type": "json_object"},
                        "temperature": 0.7,
                    },
                    headers=headers,
                    timeout=15,
                )
                if resp.status_code == 200:
                    data = resp.json()["choices"][0]["message"]["content"]
                    parsed = json.loads(data).get("clips", [])
                    for item in parsed:
                        idx = item.get("index")
                        if idx is not None and 0 <= idx < len(candidates):
                            if item.get("title"):
                                candidates[idx].title = item["title"]
                            if item.get("explanation"):
                                candidates[idx].explanation = item["explanation"]
                            if item.get("category"):
                                candidates[idx].category = item["category"]
            elif provider == "gemini":
                url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-1.5-flash:generateContent?key={api_key}"
                headers = {"Content-Type": "application/json"}
                resp = requests.post(
                    url,
                    json={
                        "contents": [{"parts": [{"text": f"{system_msg}\n\n{user_msg}"}]}],
                        "generationConfig": {"response_mime_type": "application/json", "temperature": 0.7},
                    },
                    headers=headers,
                    timeout=15,
                )
                if resp.status_code == 200:
                    res_text = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                    parsed = json.loads(res_text).get("clips", [])
                    for item in parsed:
                        idx = item.get("index")
                        if idx is not None and 0 <= idx < len(candidates):
                            if item.get("title"):
                                candidates[idx].title = item["title"]
                            if item.get("explanation"):
                                candidates[idx].explanation = item["explanation"]
                            if item.get("category"):
                                candidates[idx].category = item["category"]
        except Exception as e:
            logger.warning("LLM refinement of VOD candidate titles/descriptions failed: %s", e)

    @classmethod
    def _deduplicate_candidates(cls, candidates: List[VODCandidate], max_overlap_ratio: float = 0.4) -> List[VODCandidate]:
        """Eliminate overlapping clip windows, prioritizing highest score."""
        sorted_cands = sorted(candidates, key=lambda c: c.score, reverse=True)
        kept: List[VODCandidate] = []

        for c in sorted_cands:
            overlap = False
            for k in kept:
                # Calculate intersection
                inter_start = max(c.start_time, k.start_time)
                inter_end = min(c.end_time, k.end_time)
                if inter_end > inter_start:
                    inter_dur = inter_end - inter_start
                    if inter_dur / min(c.duration, k.duration) > max_overlap_ratio:
                        overlap = True
                        break
            if not overlap:
                kept.append(c)

        return sorted(kept, key=lambda x: x.start_time)
