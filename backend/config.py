"""
ClipForge Configuration Management.

Centralizes application settings:
- Dynamic FFmpeg binary resolution (local bin, system PATH, imageio-ffmpeg)
- Output quality presets for 9:16 vertical YouTube Shorts (1080x1920)
- YouTube Shorts UI Safe Zones & animated caption styles
- Storage directories and persistent SQLite database instance
"""

from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Project roots and directories
# ---------------------------------------------------------------------------
PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent
DATA_DIR: Path = PROJECT_ROOT / "data"


def find_ffmpeg() -> str:
    """
    Locate a functional FFmpeg executable across multiple discovery locations:
    1. Environment variable FFMPEG_PATH
    2. Local ClipForge/bin/ffmpeg.exe
    3. System PATH
    4. Bundled imageio_ffmpeg binary
    """
    env_path = os.environ.get("FFMPEG_PATH")
    if env_path and os.path.isfile(env_path):
        return env_path

    local_exe_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    local_bin = PROJECT_ROOT / "bin" / local_exe_name
    if local_bin.is_file():
        return str(local_bin)

    system_which = shutil.which("ffmpeg")
    if system_which:
        return system_which

    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass

    return "ffmpeg"


FFMPEG_EXECUTABLE: str = find_ffmpeg()


def find_ytdlp() -> Optional[str]:
    """
    Locate a functional yt-dlp executable:
    1. Environment variable YTDLP_PATH
    2. Bundled ClipForge/bin/yt-dlp.exe (latest patched build)
    3. System PATH
    """
    env_path = os.environ.get("YTDLP_PATH")
    if env_path and os.path.isfile(env_path):
        return env_path

    local_exe_name = "yt-dlp.exe" if os.name == "nt" else "yt-dlp"
    local_bin = PROJECT_ROOT / "bin" / local_exe_name
    if local_bin.is_file():
        return str(local_bin)

    system_which = shutil.which("yt-dlp")
    if system_which:
        return system_which

    return None


YTDLP_EXECUTABLE: Optional[str] = find_ytdlp()


def find_node() -> Optional[str]:
    """Locate Node.js executable to power yt-dlp JavaScript challenge deciphering."""
    system_which = shutil.which("node")
    if system_which:
        return system_which
    common_win = [
        Path(r"C:\Program Files\nodejs\node.exe"),
        Path(r"C:\Program Files (x86)\nodejs\node.exe"),
    ]
    for p in common_win:
        if p.is_file():
            return str(p)
    return None


NODE_EXECUTABLE: Optional[str] = find_node()


def find_cloudflared() -> Optional[str]:
    """
    Locate cloudflared executable for secure Cloudflare Tunnel:
    1. Environment variable CLOUDFLARED_PATH
    2. Local ShortsStudio/bin/cloudflared.exe
    3. System PATH
    """
    env_path = os.environ.get("CLOUDFLARED_PATH")
    if env_path and os.path.isfile(env_path):
        return env_path

    local_exe_name = "cloudflared.exe" if os.name == "nt" else "cloudflared"
    local_bin = PROJECT_ROOT / "bin" / local_exe_name
    if local_bin.is_file():
        return str(local_bin)

    system_which = shutil.which("cloudflared")
    if system_which:
        return system_which

    return None


CLOUDFLARED_EXECUTABLE: Optional[str] = find_cloudflared()


# ---------------------------------------------------------------------------
# Quality / Resolution presets (Strict 9:16 for YouTube Shorts)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class QualityPreset:
    """Defines encoding parameters for output resolution."""
    width: int
    height: int
    video_bitrate: str
    audio_bitrate: str
    crf: int
    preset: str
    max_fps: int


QUALITY_PRESETS: Dict[str, QualityPreset] = {
    "1080p": QualityPreset(
        width=1080,
        height=1920,
        video_bitrate="8M",
        audio_bitrate="192k",
        crf=20,
        preset="medium",
        max_fps=30,
    ),
    "720p": QualityPreset(
        width=720,
        height=1280,
        video_bitrate="4M",
        audio_bitrate="128k",
        crf=23,
        preset="fast",
        max_fps=30,
    ),
}

PREVIEW_PRESET = QualityPreset(
    width=480,
    height=854,
    video_bitrate="1M",
    audio_bitrate="96k",
    crf=28,
    preset="veryfast",
    max_fps=30,
)

ASPECT_RATIO: Tuple[int, int] = (9, 16)
ASPECT_RATIO_FLOAT: float = 9.0 / 16.0


# ---------------------------------------------------------------------------
# YouTube Shorts UI Safe Zones & Subtitle Placement
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SubtitlePosition:
    """
    Subtitles placed safely inside YouTube Shorts canvas:
    - Avoid bottom 650px (sound icon, channel name, subscribe button, title/description)
    - Positioned in lower third (Y ~1140-1220 in 1080x1920), safely above description and well below center (960px)
    - Avoid top 160px (search bar, header overlays)
    - Avoid right 120px (like, dislike, comment, share icons)
    """
    margin_v: int = 700  # pixels from bottom edge (clears YouTube title/channel overlay completely)
    margin_h: int = 60   # horizontal safety margin
    alignment: int = 2   # ASS alignment: 2 = bottom-center


SUBTITLE_POSITIONS: Dict[str, SubtitlePosition] = {
    "1080p": SubtitlePosition(margin_v=700, margin_h=60),
    "720p": SubtitlePosition(margin_v=460, margin_h=40),
}


# ---------------------------------------------------------------------------
# Subtitle Style Presets
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SubtitleStyleDef:
    """Visual style specification for ASS subtitle rendering."""
    font_name: str
    font_size: int
    primary_color: str      # ASS &HAABBGGRR
    secondary_color: str    # Highlight color for active word
    outline_color: str
    back_color: str
    bold: bool
    outline_width: float
    shadow_depth: float
    border_style: int       # 1 = outline+shadow, 3 = opaque box


SUBTITLE_STYLES: Dict[str, SubtitleStyleDef] = {
    # MrBeast style: Vibrant yellow highlight, ultra-bold, thick black stroke
    "mrbeast": SubtitleStyleDef(
        font_name="Arial",
        font_size=27,
        primary_color="&H00FFFFFF",     # Crisp White (base)
        secondary_color="&H0000FFFF",   # Vibrant Yellow (highlight)
        outline_color="&H00000000",     # Deep Black
        back_color="&H80000000",
        bold=True,
        outline_width=4.5,
        shadow_depth=2.2,
        border_style=1,
    ),
    # Modern Clean: Crisp white with subtle outline
    "bold_white": SubtitleStyleDef(
        font_name="Arial",
        font_size=26,
        primary_color="&H00A0A0A0",     # Soft light grey for inactive words
        secondary_color="&H00FFFFFF",   # Pure Crisp White for active word (NO YELLOW)
        outline_color="&H00000000",     # Solid Black stroke
        back_color="&H00000000",
        bold=True,
        outline_width=4.0,
        shadow_depth=1.8,
        border_style=1,
    ),
    # Cyberpunk Neon: Cyan primary with magenta/neon glow
    "cyberpunk": SubtitleStyleDef(
        font_name="Impact",
        font_size=27,
        primary_color="&H00FFFF00",     # Cyan
        secondary_color="&H00FF00FF",   # Magenta
        outline_color="&H00000000",
        back_color="&H60000000",
        bold=True,
        outline_width=4.2,
        shadow_depth=2.2,
        border_style=1,
    ),
    # Boxed Minimal: Clean white typography inside a translucent dark background
    "boxed": SubtitleStyleDef(
        font_name="Arial",
        font_size=25,
        primary_color="&H00FFFFFF",
        secondary_color="&H0000FFFF",
        outline_color="&H00000000",
        back_color="&HA0151515",        # Rounded dark box
        bold=True,
        outline_width=0.0,
        shadow_depth=0.0,
        border_style=3,
    ),
}


# ---------------------------------------------------------------------------
# Application Settings & Paths
# ---------------------------------------------------------------------------

@dataclass
class AppSettings:
    """Directory structure and runtime configuration."""
    max_concurrent_jobs: int = 2
    job_ttl_seconds: int = 7200
    download_dir: Path = field(default_factory=lambda: DATA_DIR / "downloads")
    clips_dir: Path = field(default_factory=lambda: DATA_DIR / "clips")
    temp_dir: Path = field(default_factory=lambda: DATA_DIR / "temp")
    previews_dir: Path = field(default_factory=lambda: DATA_DIR / "previews")
    assets_dir: Path = field(default_factory=lambda: DATA_DIR / "assets")
    bg_video_dir: Path = field(default_factory=lambda: DATA_DIR / "assets" / "backgrounds")
    music_dir: Path = field(default_factory=lambda: DATA_DIR / "assets" / "music")
    stickers_dir: Path = field(default_factory=lambda: DATA_DIR / "assets" / "stickers")
    sfx_dir: Path = field(default_factory=lambda: DATA_DIR / "assets" / "sfx")
    user_videos_dir: Path = field(default_factory=lambda: DATA_DIR / "uploads" / "videos")
    user_audio_dir: Path = field(default_factory=lambda: DATA_DIR / "uploads" / "audio")
    user_stickers_dir: Path = field(default_factory=lambda: DATA_DIR / "uploads" / "stickers")
    opening_stickers_dir: Path = field(default_factory=lambda: DATA_DIR / "uploads" / "opening_stickers")
    temp_opening_stickers_dir: Path = field(default_factory=lambda: DATA_DIR / "temp" / "opening_stickers")
    user_sfx_dir: Path = field(default_factory=lambda: DATA_DIR / "uploads" / "sfx")
    tts_cache_dir: Path = field(default_factory=lambda: DATA_DIR / "temp" / "tts_cache")
    db_path: Path = field(default_factory=lambda: DATA_DIR / "shorts_factory.db")
    host: str = "127.0.0.1"
    port: int = 8000
    debug: bool = True

    def ensure_directories(self) -> None:
        """Create all required data and asset directories."""
        for d in (
            self.download_dir,
            self.clips_dir,
            self.temp_dir,
            self.previews_dir,
            self.assets_dir,
            self.bg_video_dir,
            self.music_dir,
            self.stickers_dir,
            self.sfx_dir,
            self.user_videos_dir,
            self.user_audio_dir,
            self.user_stickers_dir,
            self.opening_stickers_dir,
            self.temp_opening_stickers_dir,
            self.user_sfx_dir,
            self.tts_cache_dir,
            DATA_DIR,
        ):
            d.mkdir(parents=True, exist_ok=True)


APP_SETTINGS = AppSettings()

# Lazy database instance
_db_instance = None


def get_db():
    global _db_instance
    if _db_instance is None:
        from backend.database import Database
        APP_SETTINGS.ensure_directories()
        _db_instance = Database(APP_SETTINGS.db_path)
    return _db_instance


def get_quality_preset(quality: str) -> QualityPreset:
    return QUALITY_PRESETS.get(quality, QUALITY_PRESETS["1080p"])


def get_subtitle_style(style_name: str) -> SubtitleStyleDef:
    return SUBTITLE_STYLES.get(style_name, SUBTITLE_STYLES["mrbeast"])


def get_subtitle_position(quality: str) -> SubtitlePosition:
    return SUBTITLE_POSITIONS.get(quality, SUBTITLE_POSITIONS["1080p"])
