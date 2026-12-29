"""
Shorts Studio - Sentence Ending & Dynamic Reaction Timing Engine.

Synchronizes meme stickers, animated GIFs, and sound effects with spoken narration:
- Detects sentence endings and punchlines from frame-accurate WordTimestamps
- Schedules sound effects precisely when the final word of each sentence is spoken
- Cycles through different meme stickers and animated GIFs across sentence endings
- Ensures stickers remain in safe zones without overlapping subtitles
"""

from __future__ import annotations

import logging
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.assets_manager import AssetManager
from backend.tts import WordTimestamp

logger = logging.getLogger("shorts_studio.sentence_editor")

# Punctuation characters that indicate a sentence boundary
SENTENCE_PUNCTUATION = (".", "!", "?", '."', '!"', '?"', ".)", "!)", "?)")


@dataclass
class SentenceEnding:
    """Represents a detected sentence ending in spoken audio."""
    sentence_index: int
    last_word: str
    punchline_time: float      # Word start timestamp (seconds)
    end_time: float            # Word end timestamp (seconds)
    duration: float            # Word duration
    is_emphatic: bool          # True if ends with ! or ?
    sentence_text: str = ""


# Sound effect category definitions
SFX_CATEGORIES = {
    "comedic": ["bruh.mp3", "emotional_damage.mp3", "what_the_dog_doin.mp3", "huh.mp3"],
    "dramatic": ["vine_boom.mp3", "dramatic_horn.mp3"],
    "cartoon": ["cartoon_pop.mp3", "bell_ding.mp3"],
    "reactions": ["huh.mp3", "anime_wow.mp3", "bruh.mp3"],
    "viral": [
        "vine_boom.mp3",
        "bruh.mp3",
        "record_scratch.mp3",
        "huh.mp3",
        "anime_wow.mp3",
        "what_the_dog_doin.mp3",
        "dramatic_horn.mp3",
        "bell_ding.mp3",
        "cartoon_pop.mp3",
        "emotional_damage.mp3",
    ],
}

DEFAULT_STICKER_DURATION = 1.4


def _is_vine_boom_path(path: Path) -> bool:
    stem_norm = re.sub(r"[^a-z0-9]+", " ", path.stem.lower()).strip()
    return "vine boom" in stem_norm


def _pick_random_sfx(
    pool: List[Path],
    rng: random.Random,
    last_chosen: Optional[Path] = None,
    favor_vine_boom: bool = True,
) -> Optional[Path]:
    """Select an SFX at random from pool, favoring Vine Boom without fixed repetition."""
    if not pool:
        return None
    if len(pool) == 1:
        return pool[0]

    weights: List[float] = []
    for p in pool:
        is_favorite = favor_vine_boom and _is_vine_boom_path(p)
        w = 3.2 if is_favorite else 1.0
        if last_chosen is not None and p == last_chosen:
            # Avoid immediate back-to-back repeats of non-favorites; temper repeat favorite slightly
            w = 0.85 if is_favorite else 0.0
        weights.append(w)

    if sum(weights) <= 0:
        weights = [1.0] * len(pool)

    return rng.choices(pool, weights=weights, k=1)[0]


def extract_sentence_endings(
    words: List[WordTimestamp],
    min_gap_between_cues: float = 1.2,
) -> List[SentenceEnding]:
    """
    Extract sentence ending positions from word timestamps.
    A sentence boundary is detected when:
    1. A word ends with ., !, or ?
    2. An inter-word acoustic pause of >= 0.50s occurs
    3. The narration reaches its final word
    """
    if not words:
        return []

    endings: List[SentenceEnding] = []
    current_sentence_words: List[str] = []
    last_cue_time = -999.0

    for idx, w in enumerate(words):
        raw_word = w.word.strip()
        current_sentence_words.append(raw_word)

        is_last_word = (idx == len(words) - 1)
        has_punct = any(raw_word.endswith(p) for p in SENTENCE_PUNCTUATION)

        has_pause = False
        if idx + 1 < len(words):
            next_w = words[idx + 1]
            if (next_w.start - w.end) >= 0.50:
                has_pause = True

        if has_punct or has_pause or is_last_word:
            punchline_time = max(0.0, float(w.start))
            # Debounce: avoid placing cues too close to each other
            if (punchline_time - last_cue_time) >= min_gap_between_cues or is_last_word:
                is_emphatic = any(raw_word.endswith(p) for p in ("!", "?", '!"', '?"'))
                sentence_str = " ".join(current_sentence_words)
                endings.append(SentenceEnding(
                    sentence_index=len(endings),
                    last_word=raw_word,
                    punchline_time=round(punchline_time, 3),
                    end_time=round(float(w.end), 3),
                    duration=round(max(0.15, float(w.end - w.start)), 3),
                    is_emphatic=is_emphatic,
                    sentence_text=sentence_str,
                ))
                last_cue_time = punchline_time
            current_sentence_words = []

    return endings


def plan_sentence_reactions(
    words: List[WordTimestamp],
    target_duration: float,
    timing_mode: str = "sentence_ending",
    selected_sticker_id: Optional[str] = None,
    sticker_cycle: bool = True,
    sticker_duration: float = DEFAULT_STICKER_DURATION,
    sticker_position: str = "top_center",
    sticker_size: int = 480,
    selected_sfx_id: Optional[str] = None,
    sfx_category: str = "viral",
    sfx_cycle: bool = True,
    sfx_volume: float = 1.0,
    enable_sticker: bool = True,
    enable_sfx: bool = True,
    opening_sticker_path: Optional[Path] = None,
    opening_sticker_duration: float = 1.0,
    opening_sticker_position: str = "top_center",
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Plan a synchronized timeline of meme stickers and sound effects.
    Supports:
    - "sentence_ending": Every sentence ending
    - "sentence_ending_alt": Every 2nd sentence ending (balanced)
    - "punchlines_only": Sentences ending with ! or ?
    - "beginning": Single reaction at video hook (0.0s)
    - "first_5s": Single reaction across first 5 seconds
    - "custom": Custom user-specified start & duration
    """
    stickers: List[Dict[str, Any]] = []
    sfx_cues: List[Dict[str, Any]] = []
    rng = random.SystemRandom()

    # Normalize legacy "auto" SFX category cleanly to "viral"
    if not sfx_category or sfx_category == "auto":
        sfx_category = "viral"

    # Build available SFX pool up front
    sfx_pool: List[Path] = []
    if sfx_category in SFX_CATEGORIES:
        for name in SFX_CATEGORIES[sfx_category]:
            p = AssetManager.get_sfx_path(name)
            if p and p.exists() and p not in sfx_pool:
                sfx_pool.append(p)

    # For "viral" mixed & "all", include all stored/custom SFX so new viral uploads enter the mix
    if sfx_category in ("viral", "all") or not sfx_pool:
        for s in AssetManager.list_sfx():
            if s["id"] != "none" and s.get("path"):
                p = Path(s["path"])
                if p.exists() and p not in sfx_pool:
                    sfx_pool.append(p)

    primary_sfx_path = AssetManager.get_sfx_path(selected_sfx_id) if selected_sfx_id and selected_sfx_id not in ("none", "null", "") else None
    if primary_sfx_path and primary_sfx_path.exists() and primary_sfx_path not in sfx_pool:
        sfx_pool.insert(0, primary_sfx_path)

    has_dedicated_opening = bool(opening_sticker_path and opening_sticker_path.exists())
    open_dur = max(0.4, min(float(opening_sticker_duration), float(target_duration)))

    # 1. Handle legacy / beginning / custom single-shot timing
    if timing_mode in ("beginning", "first_5s", "custom") or not words:
        if has_dedicated_opening:
            stickers.append({
                "path": opening_sticker_path,
                "start": 0.0,
                "duration": round(open_dur, 3),
                "position": opening_sticker_position,
                "size": sticker_size,
                "is_gif": opening_sticker_path.suffix.lower() == ".gif",
            })

        if timing_mode == "beginning":
            st_start, st_dur = 0.0, 1.5
        elif timing_mode == "first_5s":
            st_start, st_dur = 0.0, 5.0
        else:
            st_start, st_dur = 0.0, float(sticker_duration)

        if enable_sticker and selected_sticker_id and not has_dedicated_opening:
            stk_path = AssetManager.get_sticker_path(selected_sticker_id)
            if stk_path and stk_path.exists():
                stickers.append({
                    "path": stk_path,
                    "start": st_start,
                    "duration": st_dur,
                    "position": sticker_position,
                    "size": sticker_size,
                    "is_gif": stk_path.suffix.lower() == ".gif",
                })

        if enable_sfx and selected_sfx_id not in ("none", "null"):
            sfx_path = None
            if sfx_cycle and sfx_pool:
                sfx_path = _pick_random_sfx(
                    sfx_pool, rng, favor_vine_boom=(sfx_category in ("viral", "dramatic", "all"))
                )
            elif primary_sfx_path and primary_sfx_path.exists():
                sfx_path = primary_sfx_path

            if sfx_path and sfx_path.exists():
                sfx_cues.append({
                    "path": sfx_path,
                    "start": st_start,
                    "volume": sfx_volume,
                })
        return stickers, sfx_cues

    # 2. Extract sentence endings for dynamic multi-reaction timing
    endings = extract_sentence_endings(words)
    if not endings:
        # Fallback if no endings detected
        endings = [SentenceEnding(0, "end", 0.0, 1.5, 1.5, True, "")]

    # Filter endings based on mode
    if "sentence_ending_alt" in timing_mode:
        filtered_endings = [e for i, e in enumerate(endings) if i % 2 == 0 or i == len(endings) - 1]
    elif "punchlines" in timing_mode:
        filtered_endings = [e for e in endings if e.is_emphatic]
        if not filtered_endings:
            # Fallback to last sentence if no explicit ! or ? found
            filtered_endings = [endings[-1]]
    else:  # "sentence_ending" or "hook_and_sentence_ending"
        filtered_endings = list(endings)

    # Check if beginning hook should be combined with sentence endings
    if timing_mode.startswith("hook_and_") or timing_mode == "hook_and_sentence_ending":
        first_time = filtered_endings[0].punchline_time if filtered_endings else 2.0
        hook_dur = min(float(sticker_duration), DEFAULT_STICKER_DURATION, max(0.45, first_time - 0.15))
        hook_ending = SentenceEnding(
            sentence_index=-1,
            last_word="HOOK",
            punchline_time=0.0,
            end_time=round(hook_dur, 3),
            duration=round(hook_dur, 3),
            is_emphatic=True,
            sentence_text="Hook Reaction",
        )
        if not filtered_endings or filtered_endings[0].punchline_time > 0.05:
            filtered_endings.insert(0, hook_ending)

    # 0. Dedicated Opening Sticker at t=0.0s (clamped before early sentence punchlines so stickers never overlap)
    if has_dedicated_opening:
        real_endings = [e for e in filtered_endings if e.punchline_time > 0.05 and e.punchline_time < target_duration - 0.5]
        if real_endings:
            first_punch = real_endings[0].punchline_time
            first_stk_st = max(0.0, first_punch - 0.05)
            if 0.65 < first_punch and first_stk_st < open_dur + 0.15:
                open_dur = max(0.6, first_stk_st - 0.15)
        open_dur = round(max(0.4, min(open_dur, float(target_duration))), 3)
        stickers.append({
            "path": opening_sticker_path,
            "start": 0.0,
            "duration": open_dur,
            "position": opening_sticker_position,
            "size": sticker_size,
            "is_gif": opening_sticker_path.suffix.lower() == ".gif",
        })

    # Gather available stickers and shuffle for fresh variety across videos
    available_stickers = [
        Path(s["path"]) for s in AssetManager.list_stickers()
        if s.get("path") and Path(s["path"]).exists()
    ]
    if available_stickers and sticker_cycle:
        rng.shuffle(available_stickers)

    primary_sticker_path = AssetManager.get_sticker_path(selected_sticker_id) if selected_sticker_id else None
    if primary_sticker_path and primary_sticker_path.exists():
        if primary_sticker_path not in available_stickers:
            available_stickers.insert(0, primary_sticker_path)

    # Shuffle SFX pool each run so order never repeats deterministically
    if sfx_pool:
        rng.shuffle(sfx_pool)

    last_chosen_sfx: Optional[Path] = None

    # Schedule reactions for each chosen sentence ending
    for idx, ending in enumerate(filtered_endings):
        t_punch = ending.punchline_time

        # Ensure cue doesn't exceed video duration
        if t_punch >= target_duration - 0.5:
            continue

        # Next sentence time boundary (fast crisp disappearance before next phrase)
        next_ending_time = filtered_endings[idx + 1].punchline_time if idx + 1 < len(filtered_endings) else target_duration
        next_visual_start = max(0.0, next_ending_time - 0.05) if idx + 1 < len(filtered_endings) else target_duration
        stk_st = 0.0 if t_punch == 0.0 else max(0.0, t_punch - 0.05)
        max_allowed_dur = max(0.35, min(float(sticker_duration), next_visual_start - stk_st - 0.10))

        # --- A. Schedule Sound Effect ---
        if enable_sfx and (selected_sfx_id != "none"):
            chosen_sfx: Optional[Path] = None
            if not sfx_cycle and primary_sfx_path:
                chosen_sfx = primary_sfx_path
            elif sfx_pool:
                chosen_sfx = _pick_random_sfx(
                    sfx_pool,
                    rng,
                    last_chosen=last_chosen_sfx,
                    favor_vine_boom=(sfx_category in ("viral", "dramatic", "all")),
                )

            if chosen_sfx and chosen_sfx.exists():
                last_chosen_sfx = chosen_sfx
                sfx_cues.append({
                    "path": chosen_sfx,
                    "start": t_punch,
                    "volume": sfx_volume,
                })

        # --- B. Schedule Meme Sticker / Animated GIF ---
        if enable_sticker:
            # Never overlap with an active dedicated opening picture
            if has_dedicated_opening and stk_st < (open_dur + 0.15 - 1e-6):
                continue

            chosen_stk: Optional[Path] = None
            if not sticker_cycle and primary_sticker_path:
                chosen_stk = primary_sticker_path
            elif available_stickers:
                # Cycle through stickers in library
                chosen_stk = available_stickers[idx % len(available_stickers)]
            elif primary_sticker_path:
                chosen_stk = primary_sticker_path

            if chosen_stk and chosen_stk.exists():
                stickers.append({
                    "path": chosen_stk,
                    "start": round(stk_st, 3),
                    "duration": round(max_allowed_dur, 3),
                    "position": sticker_position,
                    "size": sticker_size,
                    "is_gif": chosen_stk.suffix.lower() == ".gif",
                })

    # Enforce strict non-overlap invariant across all scheduled stickers
    if len(stickers) > 1:
        stickers.sort(key=lambda s: float(s["start"]))
        non_overlapping: List[Dict[str, Any]] = []
        for stk in stickers:
            curr_st = round(float(stk["start"]), 3)
            curr_dur = round(float(stk["duration"]), 3)
            if non_overlapping:
                prev = non_overlapping[-1]
                prev_st = float(prev["start"])
                prev_end = prev_st + float(prev["duration"])
                if prev_end > curr_st:
                    avail = round(curr_st - prev_st - 0.05, 3)
                    if avail >= 0.25:
                        prev["duration"] = avail
                    else:
                        # Skip current sticker if it starts nearly simultaneously with previous
                        continue
            stk["start"] = curr_st
            stk["duration"] = curr_dur
            non_overlapping.append(stk)
        stickers = non_overlapping

    logger.info(
        "Planned sentence reactions: %d sentence endings, %d stickers scheduled, %d SFX cues scheduled.",
        len(filtered_endings), len(stickers), len(sfx_cues)
    )
    return stickers, sfx_cues
