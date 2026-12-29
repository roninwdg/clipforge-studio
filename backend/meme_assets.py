"""
Shorts Studio - Meme Stickers & Sound Effects Asset Generator.

Provides bundled royalty-free meme stickers (transparent PNGs) and
signature sound effects (SFX) such as Vine Boom, Bruh, Bell Ding, etc.
Supports user custom uploads and automated preset generation.
"""

from __future__ import annotations

import logging
import math
import struct
import subprocess
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.config import APP_SETTINGS, FFMPEG_EXECUTABLE

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Pure Python RGBA PNG Writer (Zero External Image Library Dependencies)
# ---------------------------------------------------------------------------

def write_rgba_png(filepath: Path, width: int, height: int, rgba_buffer: bytes) -> None:
    """Encode raw RGBA buffer into a valid 32-bit transparent PNG file."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw_scanlines = b""
    row_bytes = width * 4
    for y in range(height):
        raw_scanlines += b"\x00" + rgba_buffer[y * row_bytes : (y + 1) * row_bytes]

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw_scanlines, level=6))
        + chunk(b"IEND", b"")
    )
    filepath.parent.mkdir(parents=True, exist_ok=True)
    with open(filepath, "wb") as f:
        f.write(png)


class Canvas2D:
    """Lightweight 2D raster canvas with smooth anti-aliased alpha blending."""

    def __init__(self, width: int = 256, height: int = 256):
        self.w = width
        self.h = height
        self.buf = bytearray(width * height * 4)

    def to_bytes(self) -> bytes:
        return bytes(self.buf)

    def set_pixel(self, x: int, y: int, r: int, g: int, b: int, a: float = 1.0) -> None:
        if 0 <= x < self.w and 0 <= y < self.h and a > 0:
            idx = (y * self.w + x) * 4
            src_a = max(0.0, min(1.0, a))
            dst_a = self.buf[idx + 3] / 255.0
            out_a = src_a + dst_a * (1.0 - src_a)
            if out_a > 0:
                self.buf[idx] = int((r * src_a + self.buf[idx] * dst_a * (1.0 - src_a)) / out_a)
                self.buf[idx + 1] = int((g * src_a + self.buf[idx + 1] * dst_a * (1.0 - src_a)) / out_a)
                self.buf[idx + 2] = int((b * src_a + self.buf[idx + 2] * dst_a * (1.0 - src_a)) / out_a)
                self.buf[idx + 3] = int(out_a * 255)

    def draw_circle(self, cx: float, cy: float, radius: float, r: int, g: int, b: int, a: float = 1.0) -> None:
        min_x = max(0, int(cx - radius - 1))
        max_x = min(self.w, int(cx + radius + 2))
        min_y = max(0, int(cy - radius - 1))
        max_y = min(self.h, int(cy + radius + 2))
        for y in range(min_y, max_y):
            for x in range(min_x, max_x):
                d = math.hypot(x - cx, y - cy)
                if d <= radius:
                    alpha = a * max(0.0, min(1.0, radius - d + 0.5))
                    self.set_pixel(x, y, r, g, b, alpha)

    def draw_ellipse(self, cx: float, cy: float, rx: float, ry: float, r: int, g: int, b: int, a: float = 1.0) -> None:
        min_x = max(0, int(cx - rx - 1))
        max_x = min(self.w, int(cx + rx + 2))
        min_y = max(0, int(cy - ry - 1))
        max_y = min(self.h, int(cy + ry + 2))
        for y in range(min_y, max_y):
            for x in range(min_x, max_x):
                nx = (x - cx) / rx
                ny = (y - cy) / ry
                d2 = nx * nx + ny * ny
                if d2 <= 1.0:
                    edge = (1.0 - math.sqrt(d2)) * min(rx, ry)
                    alpha = a * max(0.0, min(1.0, edge + 0.5))
                    self.set_pixel(x, y, r, g, b, alpha)

    def draw_rect(self, x1: int, y1: int, x2: int, y2: int, r: int, g: int, b: int, a: float = 1.0) -> None:
        for y in range(max(0, y1), min(self.h, y2)):
            for x in range(max(0, x1), min(self.w, x2)):
                self.set_pixel(x, y, r, g, b, a)


# ---------------------------------------------------------------------------
# Procedural Meme Sticker Presets
# ---------------------------------------------------------------------------

def render_crying_face(path: Path) -> None:
    """Crying Face with overflowing blue tears streams (matches 😭 emoji)."""
    c = Canvas2D(256, 256)
    # Yellow face base with soft stroke
    c.draw_circle(128, 128, 114, 255, 179, 0)
    c.draw_circle(128, 128, 110, 255, 204, 77)

    # Closed crying eyes (arches)
    for x in range(60, 102):
        y = 95 - int(math.sin((x - 60) / 42.0 * math.pi) * 16)
        c.draw_circle(x, y, 6, 92, 58, 20)
    for x in range(154, 196):
        y = 95 - int(math.sin((x - 154) / 42.0 * math.pi) * 16)
        c.draw_circle(x, y, 6, 92, 58, 20)

    # Wide wailing open mouth
    c.draw_ellipse(128, 184, 46, 32, 92, 58, 20)
    c.draw_ellipse(128, 186, 42, 28, 180, 40, 40)
    # Tongue
    c.draw_ellipse(128, 200, 26, 14, 245, 115, 125)

    # Streaming blue tears cascades down from eyes past bottom of face
    for x in range(70, 94):
        for y in range(95, 250):
            wobble = int(math.sin(y / 15.0) * 3)
            c.set_pixel(x + wobble, y, 93, 173, 226, 0.95)
    for x in range(162, 186):
        for y in range(95, 250):
            wobble = int(math.sin(y / 15.0) * 3)
            c.set_pixel(x + wobble, y, 93, 173, 226, 0.95)

    # Tear highlights
    for y in range(110, 240, 20):
        c.draw_circle(76, y, 4, 220, 245, 255, 0.9)
        c.draw_circle(168, y, 4, 220, 245, 255, 0.9)

    write_rgba_png(path, 256, 256, c.to_bytes())


def render_laughing_crying(path: Path) -> None:
    """Tears of Joy Laughing Face (😂)."""
    c = Canvas2D(256, 256)
    c.draw_circle(128, 128, 114, 255, 179, 0)
    c.draw_circle(128, 128, 110, 255, 204, 77)

    # Squinting smile eyes (turned sideways V shapes)
    for x in range(65, 105):
        y = 100 - int(math.sin((x - 65) / 40.0 * math.pi) * 14)
        c.draw_circle(x, y, 6, 92, 58, 20)
    for x in range(151, 191):
        y = 100 - int(math.sin((x - 151) / 40.0 * math.pi) * 14)
        c.draw_circle(x, y, 6, 92, 58, 20)

    # Huge laughing open mouth
    c.draw_ellipse(128, 175, 55, 38, 92, 58, 20)
    c.draw_ellipse(128, 178, 51, 34, 180, 40, 40)
    # Upper teeth
    c.draw_rect(88, 148, 168, 165, 255, 255, 255)

    # Side tears shooting out
    c.draw_ellipse(48, 125, 24, 15, 93, 173, 226, 0.95)
    c.draw_ellipse(208, 125, 24, 15, 93, 173, 226, 0.95)
    c.draw_circle(44, 122, 6, 255, 255, 255, 0.8)
    c.draw_circle(204, 122, 6, 255, 255, 255, 0.8)

    write_rgba_png(path, 256, 256, c.to_bytes())


def render_skull(path: Path) -> None:
    """Skull Meme (💀 'I'm dead')."""
    c = Canvas2D(256, 256)
    # Cranium
    c.draw_circle(128, 115, 95, 200, 205, 215)
    c.draw_circle(128, 115, 90, 245, 248, 252)

    # Jaw block
    c.draw_rect(90, 165, 166, 225, 200, 205, 215)
    c.draw_rect(94, 165, 162, 220, 245, 248, 252)

    # Hollow dark eye sockets
    c.draw_circle(92, 125, 24, 30, 32, 40)
    c.draw_circle(164, 125, 24, 30, 32, 40)

    # Nose cavity (inverted heart / triangle)
    c.draw_ellipse(128, 160, 10, 15, 30, 32, 40)

    # Teeth lines
    for tx in (108, 121, 134, 147):
        c.draw_rect(tx, 185, tx + 4, 215, 50, 52, 60)
    c.draw_rect(92, 198, 164, 202, 50, 52, 60)

    write_rgba_png(path, 256, 256, c.to_bytes())


def render_fire(path: Path) -> None:
    """Fire Flame Reaction (🔥)."""
    c = Canvas2D(256, 256)
    # Outer red-orange flame body
    c.draw_ellipse(128, 150, 85, 95, 255, 87, 34)
    c.draw_circle(100, 120, 55, 255, 112, 67)
    c.draw_circle(156, 120, 55, 255, 112, 67)
    c.draw_circle(128, 70, 35, 255, 87, 34)
    c.draw_circle(128, 45, 18, 255, 87, 34)

    # Inner bright yellow core
    c.draw_ellipse(128, 165, 52, 65, 255, 214, 0)
    c.draw_circle(128, 120, 32, 255, 235, 59)
    c.draw_circle(128, 95, 16, 255, 249, 196)

    write_rgba_png(path, 256, 256, c.to_bytes())


def render_thug_life_shades(path: Path) -> None:
    """8-Bit Pixel Thug Life Sunglasses (🕶️)."""
    c = Canvas2D(256, 256)
    pixel_size = 14
    # Frame shape matrix (1 = black, 2 = white shine)
    matrix = [
        [1,1,1,1,1,1,1,1,0,0,0,1,1,1,1,1,1,1,1],
        [1,2,1,1,1,1,1,1,1,1,1,1,1,2,1,1,1,1,1],
        [1,2,2,1,1,1,1,1,0,0,0,1,1,2,2,1,1,1,1],
        [0,1,2,2,1,1,1,0,0,0,0,0,1,2,2,1,1,1,0],
        [0,0,1,1,1,1,0,0,0,0,0,0,0,1,1,1,1,0,0],
    ]
    start_x = 128 - (len(matrix[0]) * pixel_size) // 2
    start_y = 110
    for row_idx, row in enumerate(matrix):
        for col_idx, val in enumerate(row):
            px = start_x + col_idx * pixel_size
            py = start_y + row_idx * pixel_size
            if val == 1:
                c.draw_rect(px, py, px + pixel_size, py + pixel_size, 15, 15, 20)
            elif val == 2:
                c.draw_rect(px, py, px + pixel_size, py + pixel_size, 255, 255, 255)

    write_rgba_png(path, 256, 256, c.to_bytes())


def render_crying_cat(path: Path) -> None:
    """Crying Cat Meme Sticker."""
    c = Canvas2D(256, 256)
    # Cat face base
    c.draw_circle(128, 140, 85, 230, 230, 235)
    # Pointy ears
    for offset, sign in ((70, -1), (186, 1)):
        for h in range(45):
            c.draw_rect(offset - 25 + int(h * 0.5), 70 + h, offset + 25 - int(h * 0.5), 75 + h, 210, 210, 215)
            c.draw_rect(offset - 15 + int(h * 0.5), 75 + h, offset + 15 - int(h * 0.5), 75 + h, 255, 180, 190)

    # Giant watery crying eyes (glazed glass look)
    c.draw_ellipse(90, 135, 26, 30, 93, 173, 226)
    c.draw_ellipse(166, 135, 26, 30, 93, 173, 226)
    # Pupils
    c.draw_ellipse(90, 135, 12, 16, 20, 25, 40)
    c.draw_ellipse(166, 135, 12, 16, 20, 25, 40)
    # Glistening white highlights (huge anime tear reflection)
    c.draw_circle(82, 125, 9, 255, 255, 255, 0.95)
    c.draw_circle(96, 145, 5, 255, 255, 255, 0.9)
    c.draw_circle(158, 125, 9, 255, 255, 255, 0.95)
    c.draw_circle(172, 145, 5, 255, 255, 255, 0.9)

    # Sad trembling mouth
    c.draw_ellipse(128, 178, 6, 4, 255, 140, 160)
    for x in range(112, 144):
        y = 190 + int(math.sin((x - 112) / 32.0 * math.pi) * 8)
        c.draw_circle(x, y, 3, 50, 50, 60)

    write_rgba_png(path, 256, 256, c.to_bytes())


def render_gigachad(path: Path) -> None:
    """Gigachad / Moai Silhouette (🗿)."""
    c = Canvas2D(256, 256)
    # Moai Stone Head silhouette
    c.draw_rect(88, 50, 168, 220, 120, 125, 135)
    # Brow ridge
    c.draw_rect(76, 75, 180, 95, 145, 150, 160)
    # Long nose
    c.draw_rect(112, 95, 144, 165, 160, 165, 175)
    # Prominent chiseled jaw / lips
    c.draw_rect(96, 170, 160, 188, 135, 140, 150)
    c.draw_rect(82, 195, 174, 220, 95, 100, 110)
    # Eye shadows
    c.draw_rect(88, 92, 112, 106, 60, 62, 70)
    c.draw_rect(144, 92, 168, 106, 60, 62, 70)

    write_rgba_png(path, 256, 256, c.to_bytes())


# ---------------------------------------------------------------------------
# Default Sound Effects Synthesis (FFmpeg Procedural Audio)
# ---------------------------------------------------------------------------

def synthesize_vine_boom(path: Path) -> None:
    """Deep distorted 55Hz bass punch with sub-bass rumble."""
    cmd = [
        FFMPEG_EXECUTABLE,
        "-y",
        "-f", "lavfi",
        "-i", "sine=f=55:d=1.6,afade=t=out:st=0.6:d=1.0,volume=3.5,lowpass=f=280",
        "-c:a", "aac",
        "-b:a", "128k",
        str(path),
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)


def synthesize_bruh(path: Path) -> None:
    """Punchy low-mid resonant vocal formant thud."""
    cmd = [
        FFMPEG_EXECUTABLE,
        "-y",
        "-f", "lavfi",
        "-i", "sine=f=110:d=0.75,afade=t=out:st=0.25:d=0.5,volume=2.6,bandpass=f=380:w=180",
        "-c:a", "aac",
        "-b:a", "128k",
        str(path),
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)


def synthesize_record_scratch(path: Path) -> None:
    """Meme record stop noise scratch."""
    cmd = [
        FFMPEG_EXECUTABLE,
        "-y",
        "-f", "lavfi",
        "-i", "anoisesrc=d=0.35:c=pink,highpass=f=900,lowpass=f=3200,volume=2.2,afade=t=out:st=0.2:d=0.15",
        "-c:a", "aac",
        "-b:a", "128k",
        str(path),
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)


def synthesize_bell_ding(path: Path) -> None:
    """Bright sparkling 1760Hz bell chime."""
    cmd = [
        FFMPEG_EXECUTABLE,
        "-y",
        "-f", "lavfi",
        "-i", "sine=f=1760:d=1.2,afade=t=out:st=0.08:d=1.12,volume=1.9",
        "-c:a", "aac",
        "-b:a", "128k",
        str(path),
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)


def synthesize_cartoon_pop(path: Path) -> None:
    """Crisp cartoon bubble pop sound."""
    cmd = [
        FFMPEG_EXECUTABLE,
        "-y",
        "-f", "lavfi",
        "-i", "sine=f=880:d=0.14,afade=t=out:st=0.03:d=0.11,volume=2.8",
        "-c:a", "aac",
        "-b:a", "128k",
        str(path),
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)


def synthesize_dramatic_horn(path: Path) -> None:
    """Dramatic brass movie trailer horn / sting."""
    cmd = [
        FFMPEG_EXECUTABLE,
        "-y",
        "-f", "lavfi",
        "-i", "sine=f=130:d=1.5,afade=t=out:st=0.6:d=0.9,volume=2.4",
        "-c:a", "aac",
        "-b:a", "128k",
        str(path),
    ]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)


# ---------------------------------------------------------------------------
# Initializer
# ---------------------------------------------------------------------------

MYINSTANTS_SFX_URLS = {
    "vine_boom.mp3": "https://www.myinstants.com/media/sounds/vine-boom.mp3",
    "bruh.mp3": "https://www.myinstants.com/media/sounds/movie_1.mp3",
    "record_scratch.mp3": "https://www.myinstants.com/media/sounds/record-scratch_1.mp3",
    "bell_ding.mp3": "https://www.myinstants.com/media/sounds/ding-sound-effect_2.mp3",
    "cartoon_pop.mp3": "https://www.myinstants.com/media/sounds/pop-sound-effect.mp3",
    "dramatic_horn.mp3": "https://www.myinstants.com/media/sounds/inceptionbutton.mp3",
    "emotional_damage.mp3": "https://www.myinstants.com/media/sounds/emotional-damage-meme.mp3",
    "anime_wow.mp3": "https://www.myinstants.com/media/sounds/anime-wow-sound-effect.mp3",
    "what_the_dog_doin.mp3": "https://www.myinstants.com/media/sounds/what-da-dog-doin.mp3",
    "huh.mp3": "https://www.myinstants.com/media/sounds/huh_cW9XU8p.mp3",
}


def _load_deleted_defaults(sfx_dir: Path) -> set[str]:
    marker = sfx_dir / ".deleted_defaults.json"
    if marker.exists():
        try:
            import json
            return set(json.loads(marker.read_text(encoding="utf-8")))
        except Exception:
            pass
    return set()


def mark_default_sfx_deleted(sfx_dir: Path, filename: str) -> None:
    """Persist tombstone so deleted preset SFX are never re-downloaded."""
    import json
    sfx_dir.mkdir(parents=True, exist_ok=True)
    deleted = _load_deleted_defaults(sfx_dir)
    deleted.add(filename)
    (sfx_dir / ".deleted_defaults.json").write_text(json.dumps(sorted(deleted)), encoding="utf-8")
    (sfx_dir / ".initialized").write_text("1", encoding="utf-8")


def ensure_default_meme_assets(force: bool = False) -> None:
    """Seed authentic Myinstants sound effects once on initial setup. Respects user deletions."""
    stickers_dir = APP_SETTINGS.stickers_dir
    sfx_dir = APP_SETTINGS.sfx_dir
    stickers_dir.mkdir(parents=True, exist_ok=True)
    sfx_dir.mkdir(parents=True, exist_ok=True)

    sentinel = sfx_dir / ".initialized"
    if sentinel.exists() and not force:
        return

    deleted_defaults = _load_deleted_defaults(sfx_dir)

    # Clean up any legacy synthetic .aac files so only authentic Myinstants MP3s are used
    for aac_file in sfx_dir.glob("*.aac"):
        try:
            aac_file.unlink(missing_ok=True)
        except Exception:
            pass

    # Authentic Myinstants Sound Effects
    import urllib.request
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    for filename, url in MYINSTANTS_SFX_URLS.items():
        if filename in deleted_defaults:
            continue
        target = sfx_dir / filename
        if not target.exists() or target.stat().st_size < 1000:
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=8) as resp:
                    if resp.status == 200:
                        content = resp.read()
                        if len(content) > 1000:
                            with open(target, "wb") as f:
                                f.write(content)
                            logger.info("Downloaded authentic Myinstants sound effect: %s (%d bytes)", filename, len(content))
            except Exception as e:
                logger.warning("Could not download %s from Myinstants: %s", filename, e)

    try:
        sentinel.write_text("1", encoding="utf-8")
    except Exception:
        pass


