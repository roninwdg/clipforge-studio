"""
ClipForge Assets & Royalty-Free Library Manager.

Manages:
- Licensed & CC0 vertical 9:16 background videos (parkour, satisfying loops)
- Royalty-free background music tracks with volume ducking
- Automatic procedural generation of fallback 1080x1920 background loops and ambient music
"""

from __future__ import annotations

import logging
import os
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import APP_SETTINGS, FFMPEG_EXECUTABLE
from backend.meme_assets import ensure_default_meme_assets, mark_default_sfx_deleted
from backend.security import sanitize_filename

logger = logging.getLogger(__name__)


class AssetManager:
    """Manages background videos, background music, meme stickers, sound effects, and user-uploaded media."""

    @classmethod
    def initialize_assets(cls) -> None:
        """Ensure default background video loops, music tracks, meme stickers, and sound effects are ready."""
        APP_SETTINGS.ensure_directories()
        cls._ensure_default_backgrounds()
        cls._ensure_default_music()
        ensure_default_meme_assets()

    @classmethod
    def _ensure_default_backgrounds(cls, force: bool = False) -> None:
        """Create high-quality 1080x1920 60s background loops once on initial setup."""
        bg_dir = APP_SETTINGS.bg_video_dir
        bg_dir.mkdir(parents=True, exist_ok=True)
        sentinel = bg_dir / ".initialized"
        if sentinel.exists() and not force:
            return

        neon_video = bg_dir / "satisfying_neon_flow.mp4"
        if not neon_video.exists() or neon_video.stat().st_size < 10000:
            logger.info("Generating procedural 1080x1920 background loop: %s", neon_video.name)
            cmd = [
                FFMPEG_EXECUTABLE,
                "-y",
                "-f", "lavfi",
                "-i", "testsrc2=duration=60:size=1080x1920:rate=30",
                "-vf", "hue=s=1.5:H=2*PI*t/30,boxblur=2:1,eq=contrast=1.2:brightness=-0.05",
                "-c:v", "libx264",
                "-preset", "ultrafast",
                "-pix_fmt", "yuv420p",
                "-an",
                str(neon_video),
            ]
            try:
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
            except Exception as e:
                logger.warning("Failed to generate neon background loop: %s", e)

        grid_video = bg_dir / "cyber_grid.mp4"
        if not grid_video.exists() or grid_video.stat().st_size < 10000:
            logger.info("Generating cyber grid background loop: %s", grid_video.name)
            cmd = [
                FFMPEG_EXECUTABLE,
                "-y",
                "-f", "lavfi",
                "-i", "mptestsrc=duration=60:rate=30",
                "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,hue=s=0.8,eq=contrast=1.3:brightness=-0.1",
                "-c:v", "libx264",
                "-preset", "ultrafast",
                "-pix_fmt", "yuv420p",
                "-an",
                str(grid_video),
            ]
            try:
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
            except Exception as e:
                logger.warning("Failed to generate cyber grid loop: %s", e)

        try:
            sentinel.write_text("1", encoding="utf-8")
        except Exception:
            pass

    @classmethod
    def _ensure_default_music(cls) -> None:
        """Create royalty-free soothing background music tracks once on initial setup."""
        music_dir = APP_SETTINGS.music_dir
        music_dir.mkdir(parents=True, exist_ok=True)
        sentinel = music_dir / ".initialized"
        if sentinel.exists():
            return

        ambient_music = music_dir / "chill_ambient.aac"
        if not ambient_music.exists() or ambient_music.stat().st_size < 5000:
            logger.info("Generating ambient background audio: %s", ambient_music.name)
            cmd = [
                FFMPEG_EXECUTABLE,
                "-y",
                "-f", "lavfi", "-i", "sine=f=220:d=60",
                "-f", "lavfi", "-i", "sine=f=330:d=60",
                "-filter_complex", "[0:a][1:a]amix=inputs=2:duration=first,volume=0.25,lowpass=f=900",
                "-c:a", "aac",
                "-b:a", "128k",
                str(ambient_music),
            ]
            try:
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
            except Exception as e:
                logger.warning("Failed to generate ambient music: %s", e)

        upbeat_music = music_dir / "upbeat_pulse.aac"
        if not upbeat_music.exists() or upbeat_music.stat().st_size < 5000:
            cmd = [
                FFMPEG_EXECUTABLE,
                "-y",
                "-f", "lavfi", "-i", "sine=f=174:d=60",
                "-f", "lavfi", "-i", "sine=f=261:d=60",
                "-filter_complex", "[0:a][1:a]amix=inputs=2:duration=first,volume=0.2,lowpass=f=1200",
                "-c:a", "aac",
                "-b:a", "128k",
                str(upbeat_music),
            ]
            try:
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
            except Exception as e:
                logger.warning("Failed to generate upbeat music: %s", e)

        try:
            sentinel.write_text("1", encoding="utf-8")
        except Exception:
            pass

    @classmethod
    def list_music(cls) -> List[Dict[str, Any]]:
        """List all available royalty-free background audio tracks."""
        cls.initialize_assets()
        results = [
            {
                "id": "none",
                "name": "No Background Music (Voice Only)",
                "path": "",
                "license": "N/A",
            }
        ]
        for p in sorted(APP_SETTINGS.music_dir.glob("*.*")):
            if p.suffix.lower() not in (".aac", ".mp3", ".wav", ".m4a", ".ogg", ".flac", ".opus"):
                continue
            results.append({
                "id": p.name,
                "name": p.name,
                "path": str(p),
                "size_bytes": p.stat().st_size,
                "license": "Royalty-Free / CC-BY / Open Source",
            })
        return results

    @classmethod
    def delete_background(cls, filename: str) -> bool:
        """Delete a library background video permanently (without re-creating it)."""
        raw = urllib.parse.unquote(filename)
        clean_name = sanitize_filename(raw)
        APP_SETTINGS.bg_video_dir.mkdir(parents=True, exist_ok=True)
        (APP_SETTINGS.bg_video_dir / ".initialized").write_text("1", encoding="utf-8")
        deleted = False
        for name in {raw, clean_name}:
            if not name:
                continue
            target = APP_SETTINGS.bg_video_dir / name
            if target.exists() and target.is_file():
                target.unlink()
                deleted = True
        return deleted

    @classmethod
    def delete_music(cls, filename: str) -> bool:
        """Delete a library background music track permanently (without re-creating it)."""
        raw = urllib.parse.unquote(filename)
        clean_name = sanitize_filename(raw)
        APP_SETTINGS.music_dir.mkdir(parents=True, exist_ok=True)
        (APP_SETTINGS.music_dir / ".initialized").write_text("1", encoding="utf-8")
        deleted = False
        for name in {raw, clean_name}:
            if not name:
                continue
            target = APP_SETTINGS.music_dir / name
            if target.exists() and target.is_file():
                target.unlink()
                deleted = True
        return deleted

    @classmethod
    def list_backgrounds(cls) -> List[Dict[str, Any]]:
        """List all available background videos with licensing details."""
        cls.initialize_assets()
        results = []
        for p in sorted(APP_SETTINGS.bg_video_dir.glob("*.*")):
            if p.suffix.lower() not in (".mp4", ".mov", ".mkv", ".webm"):
                continue
            results.append({
                "id": p.name,
                "name": p.name,
                "path": str(p),
                "license": "Royalty-Free / CC0 Creative Commons",
                "attribution": "Shorts Studio Open Asset",
            })
        return results


    @classmethod
    def get_background_path(cls, bg_id: Optional[str]) -> Path:
        """Resolve a background video path, falling back to first available or generating clean loop."""
        cls.initialize_assets()
        if bg_id:
            # 1. Direct path check
            p = Path(bg_id)
            if p.exists() and p.is_file():
                return p
            # 2. Check bg_video_dir
            custom_path = APP_SETTINGS.bg_video_dir / bg_id
            if custom_path.exists():
                return custom_path
            # 3. Check user_videos_dir
            user_path = APP_SETTINGS.user_videos_dir / bg_id
            if user_path.exists():
                return user_path
            # 4. Check download_dir
            dl_path = APP_SETTINGS.download_dir / bg_id
            if dl_path.exists():
                return dl_path

        # Return first available in assets or user uploads
        all_bgs = list(APP_SETTINGS.bg_video_dir.glob("*.mp4"))
        if all_bgs:
            return all_bgs[0]

        user_bgs = list(APP_SETTINGS.user_videos_dir.glob("*.mp4"))
        if user_bgs:
            return user_bgs[0]

        # Generate procedural fallback to ensure we NEVER fail or output black video
        cls._ensure_default_backgrounds(force=True)
        neon_video = APP_SETTINGS.bg_video_dir / "satisfying_neon_flow.mp4"
        if neon_video.exists():
            return neon_video

        raise FileNotFoundError("No background videos found and could not generate fallback.")

    @classmethod
    def get_music_path(cls, music_id: Optional[str]) -> Optional[Path]:
        """Resolve background music track path."""
        if not music_id or music_id == "none" or music_id == "null":
            return None
        # 1. Direct path check
        p = Path(music_id)
        if p.exists() and p.is_file():
            return p
        # 2. Check music_dir
        music_path = APP_SETTINGS.music_dir / music_id
        if music_path.exists():
            return music_path
        # 3. Check user_audio_dir
        user_music = APP_SETTINGS.user_audio_dir / music_id
        if user_music.exists():
            return user_music
        return None

    # -----------------------------------------------------------------------
    # Meme Stickers Library
    # -----------------------------------------------------------------------

    @classmethod
    def list_stickers(cls) -> List[Dict[str, Any]]:
        """List all available meme stickers (bundled presets + custom user uploads)."""
        cls.initialize_assets()
        results: List[Dict[str, Any]] = []

        for p in sorted(APP_SETTINGS.stickers_dir.glob("*.*")):
            if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                results.append({
                    "id": p.name,
                    "name": p.name,
                    "filename": p.name,
                    "path": str(p),
                    "url": f"/api/stickers/file/{urllib.parse.quote(p.name)}",
                    "is_custom": False,
                    "is_gif": p.suffix.lower() == ".gif",
                })

        for p in sorted(APP_SETTINGS.user_stickers_dir.glob("*.*")):
            if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                results.append({
                    "id": p.name,
                    "name": p.name,
                    "filename": p.name,
                    "path": str(p),
                    "url": f"/api/stickers/file/{urllib.parse.quote(p.name)}",
                    "is_custom": True,
                    "is_gif": p.suffix.lower() == ".gif",
                })

        return results

    @classmethod
    def get_sticker_path(cls, sticker_id: Optional[str]) -> Optional[Path]:
        """Resolve a meme sticker image path."""
        if not sticker_id or sticker_id in ("none", "null", ""):
            return None
        # Direct path
        p = Path(sticker_id)
        if p.exists() and p.is_file():
            return p
        # Check bundled presets (exact name)
        preset = APP_SETTINGS.stickers_dir / sticker_id
        if preset.exists():
            return preset
        # Check bundled presets by stem match
        stem = Path(sticker_id).stem
        for match in APP_SETTINGS.stickers_dir.glob(f"{stem}.*"):
            if match.is_file():
                return match
        # Check user uploads
        user_sticker = APP_SETTINGS.user_stickers_dir / sticker_id
        if user_sticker.exists():
            return user_sticker
        for match in APP_SETTINGS.user_stickers_dir.glob(f"{stem}.*"):
            if match.is_file():
                return match
        return None

    @classmethod
    def save_custom_sticker(cls, file_bytes: bytes, filename: str) -> Path:
        """Save user-uploaded meme sticker picture preserving exact filename."""
        clean_name = sanitize_filename(filename, fallback="meme_sticker.png")
        target = APP_SETTINGS.user_stickers_dir / clean_name
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as f:
            f.write(file_bytes)
        return target

    @classmethod
    def delete_sticker(cls, filename: str) -> bool:
        """Delete meme sticker cleanly and permanently from library and user uploads."""
        raw_name = urllib.parse.unquote(filename).strip()
        clean_name = sanitize_filename(raw_name)
        candidates = {raw_name, clean_name}
        deleted = False
        for directory in (APP_SETTINGS.user_stickers_dir, APP_SETTINGS.stickers_dir):
            if not directory.exists():
                continue
            for name in candidates:
                if not name:
                    continue
                target = directory / name
                if target.exists() and target.is_file():
                    target.unlink()
                    deleted = True
            if not deleted:
                # Fallback exact stem match (safe against special chars like [] or ())
                target_stem = Path(clean_name).stem
                for p in directory.iterdir():
                    if p.is_file() and p.stem == target_stem:
                        p.unlink()
                        deleted = True
        return deleted

    @classmethod
    def delete_custom_sticker(cls, filename: str) -> bool:
        """Backward-compatible alias for delete_sticker."""
        return cls.delete_sticker(filename)

    # -----------------------------------------------------------------------
    # Opening Stickers Library (Dedicated Folder + One-Time Temp Uploads)
    # -----------------------------------------------------------------------

    @classmethod
    def list_opening_stickers(cls) -> List[Dict[str, Any]]:
        """List stored opening stickers from data/uploads/opening_stickers."""
        APP_SETTINGS.opening_stickers_dir.mkdir(parents=True, exist_ok=True)
        results: List[Dict[str, Any]] = []
        for p in sorted(APP_SETTINGS.opening_stickers_dir.glob("*.*")):
            if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                results.append({
                    "id": p.name,
                    "name": p.name,
                    "filename": p.name,
                    "path": str(p),
                    "url": f"/api/opening-stickers/file/{urllib.parse.quote(p.name)}",
                    "is_custom": True,
                    "is_gif": p.suffix.lower() == ".gif",
                })
        return results

    @classmethod
    def get_opening_sticker_path(cls, sticker_id: Optional[str]) -> Optional[Path]:
        """Resolve an opening sticker path from opening_stickers_dir or temp_opening_stickers_dir."""
        if not sticker_id or sticker_id in ("none", "null", ""):
            return None
        p = Path(sticker_id)
        if p.exists() and p.is_file():
            return p
        for d in (APP_SETTINGS.opening_stickers_dir, APP_SETTINGS.temp_opening_stickers_dir):
            cand = d / sticker_id
            if cand.exists() and cand.is_file():
                return cand
        return None

    @classmethod
    def save_opening_sticker(cls, file_bytes: bytes, filename: str, one_time: bool = False) -> Path:
        """Save an opening sticker either permanently or in temp_opening_stickers_dir for one-time use."""
        from uuid import uuid4
        clean_name = sanitize_filename(filename, fallback="opening_sticker.png")
        if one_time:
            target_dir = APP_SETTINGS.temp_opening_stickers_dir
            target_name = f"onetime_{uuid4().hex[:8]}_{clean_name}"
        else:
            target_dir = APP_SETTINGS.opening_stickers_dir
            target_name = clean_name
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / target_name
        with open(target, "wb") as f:
            f.write(file_bytes)
        return target

    @classmethod
    def delete_opening_sticker(cls, filename: str) -> bool:
        """Delete an opening sticker from opening_stickers_dir or temp_opening_stickers_dir."""
        raw_name = urllib.parse.unquote(filename).strip()
        clean_name = sanitize_filename(raw_name)
        deleted = False
        for d in (APP_SETTINGS.opening_stickers_dir, APP_SETTINGS.temp_opening_stickers_dir):
            if not d.exists():
                continue
            for name in {raw_name, clean_name}:
                if not name:
                    continue
                target = d / name
                if target.exists() and target.is_file():
                    target.unlink()
                    deleted = True
        return deleted

    # -----------------------------------------------------------------------
    # Sound Effects (SFX) Library
    # -----------------------------------------------------------------------

    @classmethod
    def list_sfx(cls) -> List[Dict[str, Any]]:
        """List all available meme sound effects (bundled presets + custom uploads)."""
        cls.initialize_assets()
        results: List[Dict[str, Any]] = [
            {
                "id": "none",
                "name": "No Sound Effect (Visual Sticker Only)",
                "filename": "",
                "path": "",
                "url": "",
                "is_custom": False,
            }
        ]

        # Bundled sounds (from Myinstants)
        sfx_exts = (".mp3", ".wav", ".aac", ".m4a", ".ogg", ".flac", ".opus", ".webm")
        for p in sorted(APP_SETTINGS.sfx_dir.glob("*.*")):
            if p.suffix.lower() in sfx_exts:
                results.append({
                    "id": p.name,
                    "name": p.name,
                    "filename": p.name,
                    "path": str(p),
                    "url": f"/api/sfx/file/{urllib.parse.quote(p.name)}",
                    "is_custom": False,
                })

        # User uploaded sounds
        for p in sorted(APP_SETTINGS.user_sfx_dir.glob("*.*")):
            if p.suffix.lower() in sfx_exts:
                results.append({
                    "id": p.name,
                    "name": p.name,
                    "filename": p.name,
                    "path": str(p),
                    "url": f"/api/sfx/file/{urllib.parse.quote(p.name)}",
                    "is_custom": True,
                })

        return results

    @classmethod
    def get_sfx_path(cls, sfx_id: Optional[str]) -> Optional[Path]:
        """Resolve a sound effect file path flexibly."""
        if not sfx_id or sfx_id in ("none", "null", ""):
            return None
        p = Path(sfx_id)
        if p.exists() and p.is_file():
            return p
        # Exact match in sfx_dir
        preset = APP_SETTINGS.sfx_dir / sfx_id
        if preset.exists():
            return preset
        # Stem match in sfx_dir (e.g. vine_boom.aac -> vine_boom.mp3)
        stem = Path(sfx_id).stem
        for match in APP_SETTINGS.sfx_dir.glob(f"{stem}.*"):
            if match.is_file():
                return match
        # Exact match in user_sfx_dir
        user_sfx = APP_SETTINGS.user_sfx_dir / sfx_id
        if user_sfx.exists():
            return user_sfx
        for match in APP_SETTINGS.user_sfx_dir.glob(f"{stem}.*"):
            if match.is_file():
                return match
        return None

    @classmethod
    def save_custom_sfx(cls, file_bytes: bytes, filename: str) -> Path:
        """Save user-uploaded meme sound effect audio preserving exact filename."""
        clean_name = sanitize_filename(filename, fallback="meme_sfx.mp3")
        target = APP_SETTINGS.user_sfx_dir / clean_name
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "wb") as f:
            f.write(file_bytes)
        return target

    @classmethod
    def delete_sfx(cls, filename: str) -> bool:
        """Delete sound effect permanently from library and user uploads (never re-downloaded)."""
        raw_name = urllib.parse.unquote(filename).strip()
        clean_name = sanitize_filename(raw_name)
        candidates = {raw_name, clean_name}
        deleted = False
        deleted_names: set[str] = set()

        for directory in (APP_SETTINGS.user_sfx_dir, APP_SETTINGS.sfx_dir):
            if not directory.exists():
                continue
            for name in candidates:
                if not name:
                    continue
                target = directory / name
                if target.exists() and target.is_file():
                    target.unlink()
                    deleted = True
                    deleted_names.add(target.name)
            if not deleted:
                target_stem = Path(clean_name).stem
                for p in directory.iterdir():
                    if p.is_file() and not p.name.startswith(".") and p.stem == target_stem:
                        p.unlink()
                        deleted = True
                        deleted_names.add(p.name)

        if deleted:
            for dname in deleted_names:
                mark_default_sfx_deleted(APP_SETTINGS.sfx_dir, dname)
        return deleted

    @classmethod
    def delete_custom_sfx(cls, filename: str) -> bool:
        """Backward-compatible alias for delete_sfx."""
        return cls.delete_sfx(filename)


