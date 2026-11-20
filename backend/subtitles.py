"""
ClipForge Subtitle & Caption Styler.

Generates Advanced SubStation Alpha (.ass) subtitles with:
- Word-by-word active highlighting (MrBeast style, Cyberpunk, Bold Clean, Boxed)
- Mobile-optimized line lengths (3-5 words per card for maximum engagement)
- YouTube Shorts UI Safe Zone compliance (avoids bottom player overlays and top search bar)
"""

from __future__ import annotations

import logging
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
    margin_v: int = 240,
    margin_h: int = 50,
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


def generate_animated_ass(
    words: List[WordTimestamp],
    output_ass_path: Path,
    style_name: str = "mrbeast",
    quality: str = "1080p",
    words_per_card: int = 4,
) -> Path:
    """
    Generate an ASS subtitle file from a list of WordTimestamps.
    Groups words into short phrases (cards) and highlights the currently spoken word.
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

    style = get_subtitle_style(style_name)
    preset = QUALITY_PRESETS.get(quality, QUALITY_PRESETS["1080p"])
    pos = get_subtitle_position(quality)

    header = create_ass_header(style, preset.width, preset.height, pos.margin_v, pos.margin_h)
    dialogue_lines: List[str] = []

    # Group words into chunks of `words_per_card`
    chunks: List[List[WordTimestamp]] = []
    for i in range(0, len(words), words_per_card):
        chunks.append(words[i : i + words_per_card])

    for chunk in chunks:
        card_start = chunk[0].start
        card_end = max(chunk[-1].end, card_start + 0.5)

        # For word-level active highlighting:
        # Create a dialogue line for each word in the chunk
        for current_idx, current_word in enumerate(chunk):
            w_start = format_ass_time(current_word.start)
            # Active until next word starts, or card ends
            next_start = chunk[current_idx + 1].start if current_idx + 1 < len(chunk) else card_end
            w_end = format_ass_time(max(current_word.end, next_start))

            # Assemble card text with current word highlighted
            card_pieces = []
            for j, w in enumerate(chunk):
                raw_text = w.word.replace("{", "").replace("}", "").upper()
                if j == current_idx:
                    # Highlighted active word: pop color
                    if style_name == "mrbeast":
                        card_pieces.append(f"{{\\c&H0000FFFF&\\fscx115\\fscy115}}{raw_text}{{\\r}}")
                    elif style_name == "cyberpunk":
                        card_pieces.append(f"{{\\c&H00FF00FF&\\fscx112\\fscy112}}{raw_text}{{\\r}}")
                    elif style_name == "bold_white":
                        card_pieces.append(f"{{\\c&H0000FFFF&\\fscx110\\fscy110}}{raw_text}{{\\r}}")
                    else:
                        card_pieces.append(f"{{\\c&H0000FFFF&}}{raw_text}{{\\r}}")
                else:
                    card_pieces.append(f"{{\\c&H00FFFFFF&}}{raw_text}")

            line_text = " ".join(card_pieces)
            dialogue_lines.append(f"Dialogue: 0,{w_start},{w_end},Default,,0,0,0,,{line_text}")

    full_ass_content = header + "\n".join(dialogue_lines) + "\n"
    output_ass_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_ass_path, "w", encoding="utf-8") as f:
        f.write(full_ass_content)

    return output_ass_path
