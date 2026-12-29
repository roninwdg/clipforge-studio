"""
ClipForge Subtitle & Caption Styler.

Generates Advanced SubStation Alpha (.ass) subtitles with:
- Word-by-word active highlighting (MrBeast style, Cyberpunk, Bold White, Boxed)
- Mobile-optimized line lengths (3-5 words per card for maximum engagement)
- YouTube Shorts UI Safe Zone compliance (avoids bottom player overlays and top search bar)
- Strict non-overlapping dialogue timeline guaranteeing NO double lines or stacked duplicate text
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import List, Optional

from backend.config import (
    QUALITY_PRESETS,
    SUBTITLE_STYLES,
    SubtitleStyleDef,
    get_subtitle_position,
    get_subtitle_style,
)
from backend.tts import WordTimestamp

logger = logging.getLogger(__name__)

# Unicode ranges for emojis, pictographs, dingbats, and variation selectors
EMOJI_PATTERN = re.compile(
    "["
    "\U00010000-\U0010FFFF"  # Supplementary planes (emojis & pictographs)
    "\uD800-\uDFFF"          # Surrogates
    "\u2600-\u27BF"          # Miscellaneous Symbols & Dingbats
    "\u2300-\u23FF"          # Miscellaneous Technical
    "\u2B50-\u2B59"          # Stars & other symbols
    "\u200D\uFE0E\uFE0F"     # Zero-width joiner & variation selectors
    "]+",
    flags=re.UNICODE,
)


def sanitize_subtitle_word(raw_word: str) -> str:
    """
    Remove Unicode emojis, Dingbats, surrogates, and ASS control braces from subtitle words.
    Prevents missing glyph boxes ([?]/tofu) in libass while keeping alphanumeric punctuation intact.
    """
    if not raw_word:
        return ""
    cleaned = EMOJI_PATTERN.sub("", raw_word)
    cleaned = re.sub(r"[{}\\\x00-\x1f\x7f-\x9f]", "", cleaned)
    return cleaned.strip()


def format_ass_time(seconds: float) -> str:
    """Format seconds into ASS timestamp format: H:MM:SS.cs"""
    if seconds < 0:
        seconds = 0.0
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centis = int(round((seconds - int(seconds)) * 100))
    if centis >= 100:
        secs += 1
        centis = 0
    return f"{hrs}:{mins:02d}:{secs:02d}.{centis:02d}"


def create_ass_header(
    style: SubtitleStyleDef,
    res_w: int = 1080,
    res_h: int = 1920,
    margin_v: int = 700,
    margin_h: int = 60,
) -> str:
    """Generate ASS script header and style definitions."""
    bold_flag = -1 if style.bold else 0
    return f"""[Script Info]
Title: YouTube Shorts Captions
ScriptType: v4.00+
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: None
PlayResX: {res_w}
PlayResY: {res_h}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{style.font_name},{style.font_size * 2},{style.primary_color},{style.secondary_color},{style.outline_color},{style.back_color},{bold_flag},0,0,0,100,100,0,0,{style.border_style},{style.outline_width * 2},{style.shadow_depth * 2},2,{margin_h},{margin_h},{margin_v},1
Style: Highlight,{style.font_name},{int(style.font_size * 2.1)},{style.secondary_color},{style.primary_color},{style.outline_color},{style.back_color},{bold_flag},0,0,0,105,105,0,0,{style.border_style},{style.outline_width * 2.2},{style.shadow_depth * 2},2,{margin_h},{margin_h},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _wrap_card_pieces(
    chunk: List[WordTimestamp],
    current_idx: int,
    hi_col: str,
    in_col: str,
    max_chars_per_row: int,
) -> str:
    """Format a word card with active-word color and explicit \\N row breaks to stay within screen width."""
    rows: List[List[str]] = []
    curr_row: List[str] = []
    curr_len = 0

    for j, w in enumerate(chunk):
        raw_text = w.word.upper()
        col = hi_col if j == current_idx else in_col
        piece = f"{{\\c{col}}}{raw_text}"
        word_len = len(raw_text)
        added_len = word_len if not curr_row else word_len + 1

        if curr_row and curr_len + added_len > max_chars_per_row:
            rows.append(curr_row)
            curr_row = [piece]
            curr_len = word_len
        else:
            curr_row.append(piece)
            curr_len += added_len

    if curr_row:
        rows.append(curr_row)

    return r"\N".join(" ".join(row) for row in rows)


def generate_animated_ass(
    words: List[WordTimestamp],
    output_ass_path: Path,
    style_name: str = "mrbeast",
    quality: str = "1080p",
    words_per_card: int = 4,
    lead_in_seconds: float = 0.06,
) -> Path:
    """
    Generate an ASS subtitle file from a list of WordTimestamps.
    Groups words into short phrases (cards) and highlights the currently spoken word.

    STRICT GUARANTEE:
    Every dialogue event begins at or after the previous event ends.
    There is NEVER any temporal overlap between lines, completely preventing
    duplicate/stacked text when transitioning between words or sentences.
    """
    if not words:
        # Create an empty but valid ASS file
        style = get_subtitle_style(style_name)
        preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["1080p"])
        pos = get_subtitle_position(quality)
        content = create_ass_header(style, preset.width, preset.height, pos.margin_v, pos.margin_h)
        output_ass_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_ass_path, "w", encoding="utf-8") as f:
            f.write(content)
        return output_ass_path

    # Clean and filter word list (strips emojis and unprintable glyphs)
    clean_words: List[WordTimestamp] = []
    for w in words:
        text = sanitize_subtitle_word(w.word)
        if text:
            clean_words.append(WordTimestamp(
                word=text,
                start=max(0.0, float(w.start)),
                end=max(float(w.start) + 0.05, float(w.end)),
            ))

    if not clean_words:
        clean_words = [WordTimestamp(word="...", start=0.0, end=1.0)]

    style = get_subtitle_style(style_name)
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["1080p"])
    pos = get_subtitle_position(quality)

    header = create_ass_header(style, preset.width, preset.height, pos.margin_v, pos.margin_h)
    dialogue_lines: List[str] = []

    # Group words into chunks of `words_per_card` with character-length safeguards
    chunks: List[List[WordTimestamp]] = []
    curr_chunk: List[WordTimestamp] = []

    for w in clean_words:
        curr_chunk.append(w)
        chunk_char_len = sum(len(x.word) for x in curr_chunk) + len(curr_chunk) - 1
        has_punct = any(w.word.endswith(p) for p in (".", "!", "?", ":", ";"))
        if len(curr_chunk) >= words_per_card or (has_punct and len(curr_chunk) >= 2) or chunk_char_len >= 22:
            chunks.append(curr_chunk)
            curr_chunk = []
    if curr_chunk:
        chunks.append(curr_chunk)

    # Rebalance to eliminate awkward single-word orphan chunks at the end of a phrase
    if len(chunks) > 1 and len(chunks[-1]) == 1 and len(chunks[-2]) > 2:
        chunks[-1].insert(0, chunks[-2].pop())

    pos_x = preset.width // 2
    pos_y = preset.height - pos.margin_v
    usable_width = max(200, preset.width - 2 * pos.margin_h)
    max_chars_per_row = max(8, int(usable_width / (style.font_size * 2 * 0.85)))
    prev_event_end_sec = 0.0

    active_color_map = {
        "mrbeast": "&H0000FFFF&",    # Bright Yellow
        "cyberpunk": "&H00FF00FF&",  # Vibrant Magenta
        "bold_white": "&H00FFFFFF&", # Pure White
        "boxed": "&H0000FFFF&",      # Bright Yellow
    }
    inactive_color_map = {
        "mrbeast": "&H00FFFFFF&",    # Crisp White
        "cyberpunk": "&H00FFFF00&",  # Cyan
        "bold_white": "&H00A0A0A0&", # Soft Grey
        "boxed": "&H00FFFFFF&",      # Crisp White
    }

    hi_col = active_color_map.get(style_name, "&H0000FFFF&")
    in_col = inactive_color_map.get(style_name, "&H00FFFFFF&")

    for chunk_idx, chunk in enumerate(chunks):
        next_chunk = chunks[chunk_idx + 1] if chunk_idx + 1 < len(chunks) else None

        # Card acoustic boundary with slight lead-in
        card_start = max(0.0, chunk[0].start - lead_in_seconds)
        card_start = max(card_start, prev_event_end_sec)

        # Card acoustic end with seamless sentence bridging
        raw_card_end = max(chunk[-1].end + 0.20, card_start + 0.3)
        if next_chunk:
            next_start = max(0.0, next_chunk[0].start - lead_in_seconds)
            # Smooth sentence-to-sentence transition: if next sentence begins within 0.50s,
            # bridge the gap so the sentence doesn't flash black before the next one starts
            if next_start - chunk[-1].end <= 0.50:
                card_end = max(card_start + 0.20, next_start)
            else:
                card_end = max(card_start + 0.20, min(raw_card_end, next_start))
        else:
            card_end = raw_card_end

        # Render word-level events inside this card
        curr_t = card_start

        for current_idx, current_word in enumerate(chunk):
            w_start_sec = curr_t

            if current_idx + 1 < len(chunk):
                # Next word in the same card
                next_word_target = max(w_start_sec + 0.05, chunk[current_idx + 1].start - lead_in_seconds)
                w_end_sec = min(card_end, next_word_target)
                if w_end_sec <= w_start_sec:
                    w_end_sec = w_start_sec + 0.08
            else:
                # Last word in the card: stays active until card_end
                w_end_sec = max(w_start_sec + 0.08, card_end)

            w_start_str = format_ass_time(w_start_sec)
            w_end_str = format_ass_time(w_end_sec)

            # Assemble card text with current word highlighted by color only and explicit multi-row wrapping
            line_text = _wrap_card_pieces(chunk, current_idx, hi_col, in_col, max_chars_per_row)
            # Explicitly anchor with \\an2\\pos to lock coordinates and completely eliminate libass collision stacking
            dialogue_lines.append(f"Dialogue: 0,{w_start_str},{w_end_str},Default,,0,0,0,,{{\\an2\\pos({pos_x},{pos_y})}}{line_text}")

            # Advance current time seamlessly: next word starts immediately when this one ends (0 blank frames)
            curr_t = w_end_sec
            prev_event_end_sec = w_end_sec

    full_ass_content = header + "\n".join(dialogue_lines) + "\n"
    output_ass_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_ass_path, "w", encoding="utf-8") as f:
        f.write(full_ass_content)

    return output_ass_path
