"""
ClipForge Database Engine.

Provides persistent SQLite storage for:
- Job history & lifecycle status
- YouTube upload history & duplicate prevention
- Application settings & API credentials
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS = {
    "elevenlabs_api_key": "",
    "elevenlabs_voice_id": "21m00Tcm4TlvDq8ikWAM",  # Rachel
    "llm_provider": "gemini",  # "gemini" | "openai" | "offline"
    "llm_api_key": "",
    "youtube_client_id": "",
    "youtube_client_secret": "",
    "youtube_refresh_token": "",
    "youtube_channel_name": "",
    "youtube_channel_id": "",
    "default_voice": "en-US-ChristopherNeural",
    "default_duration": "30",
    "default_caption_style": "mrbeast",
    "default_privacy": "private",  # private | unlisted | public
    "auto_publish_enabled": "false",
    "daily_upload_limit": "5",
    "language": "en",
    "title_template": "{hook} #Shorts",
    "desc_template": "{summary}\n\nLicensed footage used under fair use/permission.\n#shorts #viral",
}


class Database:
    """Thread-safe SQLite database manager for ClipForge."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_db(self) -> None:
        """Create tables if they do not exist and seed default settings."""
        with self._get_connection() as conn:
            cursor = conn.cursor()

            # Settings table
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

            # Jobs table
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress REAL DEFAULT 0.0,
                    message TEXT DEFAULT '',
                    source_url TEXT DEFAULT '',
                    source_title TEXT DEFAULT '',
                    license_info TEXT DEFAULT '',
                    attribution TEXT DEFAULT '',
                    duration REAL DEFAULT 0.0,
                    target_duration INTEGER DEFAULT 30,
                    voice_id TEXT DEFAULT '',
                    caption_style TEXT DEFAULT 'mrbeast',
                    music_track TEXT DEFAULT 'none',
                    script TEXT DEFAULT '',
                    title TEXT DEFAULT '',
                    description TEXT DEFAULT '',
                    tags TEXT DEFAULT '',
                    hashtags TEXT DEFAULT '',
                    video_path TEXT DEFAULT '',
                    preview_url TEXT DEFAULT '',
                    download_url TEXT DEFAULT '',
                    youtube_video_id TEXT DEFAULT '',
                    youtube_video_url TEXT DEFAULT '',
                    privacy_status TEXT DEFAULT 'private',
                    auto_publish INTEGER DEFAULT 0,
                    error_message TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

            # Uploads table
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS uploads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT,
                    youtube_video_id TEXT,
                    youtube_video_url TEXT,
                    title TEXT,
                    privacy_status TEXT,
                    scheduled_at TEXT DEFAULT '',
                    uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    status TEXT,
                    error TEXT DEFAULT '',
                    FOREIGN KEY(job_id) REFERENCES jobs(id)
                );
                """
            )

            # Auto-migrate uploads table for scheduled_at if missing
            try:
                cursor.execute("ALTER TABLE uploads ADD COLUMN scheduled_at TEXT DEFAULT '';")
            except Exception:
                pass

            # OAuth states table for PKCE code_verifier persistence
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS oauth_states (
                    state TEXT PRIMARY KEY,
                    code_verifier TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

            # VOD analysis results table
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS vod_analyses (
                    id TEXT PRIMARY KEY,
                    source_type TEXT NOT NULL,
                    source TEXT NOT NULL,
                    title TEXT DEFAULT '',
                    duration REAL DEFAULT 0.0,
                    status TEXT NOT NULL,
                    candidates_json TEXT DEFAULT '[]',
                    error_message TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

            # User uploaded / managed media table
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS user_media (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    filepath TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    duration REAL DEFAULT 0.0,
                    width INTEGER DEFAULT 0,
                    height INTEGER DEFAULT 0,
                    thumbnail_path TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

            # Auto-migrate jobs table with source reference tracking columns if missing
            for col in ("background_id", "source_file", "sticker_id", "sfx_id"):
                try:
                    cursor.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT DEFAULT '';")
                except Exception:
                    pass

            # Seed default settings if missing
            for key, val in DEFAULT_SETTINGS.items():
                cursor.execute(
                    "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?);",
                    (key, val),
                )

            conn.commit()
            logger.info("Database initialized successfully at %s", self.db_path)

    # -----------------------------------------------------------------------
    # Settings API
    # -----------------------------------------------------------------------

    def get_setting(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
            if row is not None:
                return row["value"]
            return default

    def set_setting(self, key: str, value: str) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value, updated_at)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(key) DO UPDATE SET
                    value = excluded.value,
                    updated_at = CURRENT_TIMESTAMP;
                """,
                (key, value),
            )
            conn.commit()

    def get_all_settings(self) -> Dict[str, str]:
        with self._get_connection() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
            return {row["key"]: row["value"] for row in rows}

    def update_settings(self, settings_dict: Dict[str, str]) -> None:
        with self._get_connection() as conn:
            for key, val in settings_dict.items():
                conn.execute(
                    """
                    INSERT INTO settings (key, value, updated_at)
                    VALUES (?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(key) DO UPDATE SET
                        value = excluded.value,
                        updated_at = CURRENT_TIMESTAMP;
                    """,
                    (key, str(val)),
                )
            conn.commit()

    # -----------------------------------------------------------------------
    # Jobs API
    # -----------------------------------------------------------------------

    def create_job(self, job_data: Dict[str, Any]) -> None:
        now = job_data.get("created_at") or datetime.now(timezone.utc).isoformat()
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, mode, status, progress, message, source_url, source_title,
                    license_info, attribution, duration, target_duration, voice_id,
                    caption_style, music_track, script, title, description, tags,
                    hashtags, video_path, preview_url, download_url, youtube_video_id,
                    youtube_video_url, privacy_status, auto_publish, error_message,
                    background_id, source_file, sticker_id, sfx_id,
                    created_at, updated_at
                ) VALUES (
                    :id, :mode, :status, :progress, :message, :source_url, :source_title,
                    :license_info, :attribution, :duration, :target_duration, :voice_id,
                    :caption_style, :music_track, :script, :title, :description, :tags,
                    :hashtags, :video_path, :preview_url, :download_url, :youtube_video_id,
                    :youtube_video_url, :privacy_status, :auto_publish, :error_message,
                    :background_id, :source_file, :sticker_id, :sfx_id,
                    :created_at, :updated_at
                );
                """,
                {
                    "id": job_data["id"],
                    "mode": job_data.get("mode", "streamer"),
                    "status": job_data.get("status", "queued"),
                    "progress": float(job_data.get("progress", 0.0)),
                    "message": job_data.get("message", "Job queued"),
                    "source_url": job_data.get("source_url", ""),
                    "source_title": job_data.get("source_title", ""),
                    "license_info": job_data.get("license_info", ""),
                    "attribution": job_data.get("attribution", ""),
                    "duration": float(job_data.get("duration", 0.0)),
                    "target_duration": int(job_data.get("target_duration", 30)),
                    "voice_id": job_data.get("voice_id", ""),
                    "caption_style": job_data.get("caption_style", "mrbeast"),
                    "music_track": job_data.get("music_track", "none"),
                    "script": job_data.get("script", ""),
                    "title": job_data.get("title", ""),
                    "description": job_data.get("description", ""),
                    "tags": job_data.get("tags", ""),
                    "hashtags": job_data.get("hashtags", ""),
                    "video_path": job_data.get("video_path", ""),
                    "preview_url": job_data.get("preview_url", ""),
                    "download_url": job_data.get("download_url", ""),
                    "youtube_video_id": job_data.get("youtube_video_id", ""),
                    "youtube_video_url": job_data.get("youtube_video_url", ""),
                    "privacy_status": job_data.get("privacy_status", "private"),
                    "auto_publish": 1 if job_data.get("auto_publish") else 0,
                    "error_message": job_data.get("error_message", ""),
                    "background_id": job_data.get("background_id") or "",
                    "source_file": job_data.get("source_file") or "",
                    "sticker_id": job_data.get("sticker_id") or "",
                    "sfx_id": job_data.get("sfx_id") or "",
                    "created_at": now,
                    "updated_at": now,
                },
            )
            conn.commit()

    def update_job(self, job_id: str, updates: Dict[str, Any]) -> None:
        if not updates:
            return
        fields = []
        params: List[Any] = []
        for k, v in updates.items():
            if k == "auto_publish":
                v = 1 if v else 0
            fields.append(f"{k} = ?")
            params.append(v)
        fields.append("updated_at = CURRENT_TIMESTAMP")
        params.append(job_id)

        query = f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?"
        with self._get_connection() as conn:
            conn.execute(query, params)
            conn.commit()

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if row:
                return dict(row)
            return None

    def list_jobs(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY datetime(created_at) DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # -----------------------------------------------------------------------
    # Uploads API
    # -----------------------------------------------------------------------

    def record_upload(
        self,
        job_id: str,
        youtube_video_id: str,
        youtube_video_url: str,
        title: str,
        privacy_status: str,
        status: str = "success",
        error: str = "",
        scheduled_at: Optional[str] = None,
    ) -> int:
        with self._get_connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO uploads (
                    job_id, youtube_video_id, youtube_video_url, title,
                    privacy_status, status, error, scheduled_at, uploaded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP);
                """,
                (
                    job_id,
                    youtube_video_id,
                    youtube_video_url,
                    title,
                    privacy_status,
                    status,
                    error,
                    scheduled_at or "",
                ),
            )
            conn.commit()
            return cursor.lastrowid

    def list_uploads(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM uploads ORDER BY datetime(uploaded_at) DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    # -----------------------------------------------------------------------
    # OAuth PKCE State Persistence
    # -----------------------------------------------------------------------

    def save_oauth_state(self, state: str, code_verifier: str) -> None:
        """Persist PKCE code_verifier associated with OAuth state."""
        with self._get_connection() as conn:
            # Clean up states older than 1 hour
            conn.execute(
                "DELETE FROM oauth_states WHERE created_at < datetime('now', '-1 hour');"
            )
            conn.execute(
                "INSERT OR REPLACE INTO oauth_states (state, code_verifier) VALUES (?, ?);",
                (state, code_verifier),
            )
            conn.commit()

    def get_oauth_verifier(self, state: str) -> Optional[str]:
        """Retrieve and consume (delete) the PKCE code_verifier for given state."""
        with self._get_connection() as conn:
            row = conn.execute(
                "SELECT code_verifier FROM oauth_states WHERE state = ?;",
                (state,),
            ).fetchone()
            if row:
                conn.execute("DELETE FROM oauth_states WHERE state = ?;", (state,))
                conn.commit()
                return str(row["code_verifier"])
            return None

    def count_today_uploads(self) -> int:
        with self._get_connection() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) as count FROM uploads
                WHERE date(uploaded_at) = date('now')
                  AND status = 'success';
                """
            ).fetchone()
            return row["count"] if row else 0

    # -----------------------------------------------------------------------
    # VOD Analyses API
    # -----------------------------------------------------------------------

    def create_vod_analysis(self, analysis_data: Dict[str, Any]) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO vod_analyses (
                    id, source_type, source, title, duration, status, candidates_json, error_message, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP);
                """,
                (
                    analysis_data["id"],
                    analysis_data.get("source_type", "url"),
                    analysis_data.get("source", ""),
                    analysis_data.get("title", ""),
                    float(analysis_data.get("duration", 0.0)),
                    analysis_data.get("status", "analyzing"),
                    json.dumps(analysis_data.get("candidates", [])),
                    analysis_data.get("error_message", ""),
                ),
            )
            conn.commit()

    def update_vod_analysis(self, analysis_id: str, updates: Dict[str, Any]) -> None:
        fields = []
        params: List[Any] = []
        for k, v in updates.items():
            if k == "candidates":
                fields.append("candidates_json = ?")
                params.append(json.dumps(v))
            else:
                fields.append(f"{k} = ?")
                params.append(v)
        fields.append("updated_at = CURRENT_TIMESTAMP")
        params.append(analysis_id)

        query = f"UPDATE vod_analyses SET {', '.join(fields)} WHERE id = ?"
        with self._get_connection() as conn:
            conn.execute(query, params)
            conn.commit()

    def get_vod_analysis(self, analysis_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM vod_analyses WHERE id = ?", (analysis_id,)).fetchone()
            if not row:
                return None
            data = dict(row)
            try:
                data["candidates"] = json.loads(data.get("candidates_json") or "[]")
            except Exception:
                data["candidates"] = []
            return data

    # -----------------------------------------------------------------------
    # User Media API
    # -----------------------------------------------------------------------

    def save_user_media(self, media_data: Dict[str, Any]) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO user_media (
                    id, filename, filepath, media_type, duration, width, height, thumbnail_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    media_data["id"],
                    media_data["filename"],
                    media_data["filepath"],
                    media_data["media_type"],
                    float(media_data.get("duration", 0.0)),
                    int(media_data.get("width", 0)),
                    int(media_data.get("height", 0)),
                    media_data.get("thumbnail_path", ""),
                ),
            )
            conn.commit()

    def update_user_media_filepath(self, media_id: str, filepath: str, thumbnail_path: Optional[str] = None) -> None:
        with self._get_connection() as conn:
            if thumbnail_path is not None:
                conn.execute(
                    "UPDATE user_media SET filepath = ?, thumbnail_path = ? WHERE id = ?",
                    (filepath, thumbnail_path, media_id),
                )
            else:
                conn.execute(
                    "UPDATE user_media SET filepath = ? WHERE id = ?",
                    (filepath, media_id),
                )
            conn.commit()

    def list_user_media(self, media_type: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            if media_type:
                rows = conn.execute(
                    "SELECT * FROM user_media WHERE media_type = ? ORDER BY datetime(created_at) DESC",
                    (media_type,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM user_media ORDER BY datetime(created_at) DESC"
                ).fetchall()
            return [dict(r) for r in rows]

    def get_user_media(self, media_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            row = conn.execute("SELECT * FROM user_media WHERE id = ?", (media_id,)).fetchone()
            return dict(row) if row else None

    def get_user_media_by_filename(self, filename: str, media_type: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            if media_type:
                rows = conn.execute(
                    "SELECT * FROM user_media WHERE filename = ? AND media_type = ?",
                    (filename, media_type),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM user_media WHERE filename = ?",
                    (filename,),
                ).fetchall()
            return [dict(r) for r in rows]

    def delete_user_media(self, identifier: str) -> List[Dict[str, Any]]:
        """Delete user_media rows matching id or filename and return removed records."""
        with self._get_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM user_media WHERE id = ? OR filename = ?",
                (identifier, identifier),
            ).fetchall()
            records = [dict(r) for r in rows]
            if records:
                conn.execute(
                    "DELETE FROM user_media WHERE id = ? OR filename = ?",
                    (identifier, identifier),
                )
                conn.commit()
            return records

    def find_media_references(self, filename: str, filepath: str = "") -> Dict[str, Any]:
        """
        Inspect jobs and VOD analyses to determine whether a stored media asset is actively in use
        or referenced by saved projects.
        """
        active_statuses = {
            "queued", "initializing", "downloading", "transcribing",
            "generating_script", "synthesizing_audio", "generating_subtitles",
            "rendering", "generating_metadata", "uploading", "analyzing",
        }
        needles = {n.strip() for n in (filename, Path(filename).name if filename else "", filepath) if n and n.strip()}
        active_refs: List[Dict[str, Any]] = []
        past_refs: List[Dict[str, Any]] = []

        if not needles:
            return {"active_jobs": [], "past_projects": [], "in_use": False, "active_in_use": False}

        with self._get_connection() as conn:
            job_rows = conn.execute(
                """
                SELECT id, mode, status, title, source_title, music_track, background_id, source_file, sticker_id, sfx_id, video_path
                FROM jobs
                ORDER BY datetime(created_at) DESC
                """
            ).fetchall()
            for r in job_rows:
                d = dict(r)
                fields_to_check = [
                    d.get("music_track", ""),
                    d.get("background_id", ""),
                    d.get("source_file", ""),
                    d.get("sticker_id", ""),
                    d.get("sfx_id", ""),
                    d.get("source_title", ""),
                ]
                if any(f in needles or (Path(f).name in needles if f else False) for f in fields_to_check if f):
                    ref_info = {
                        "type": "job",
                        "id": d["id"],
                        "title": d.get("title") or d.get("source_title") or f"{d['mode']} project ({d['id']})",
                        "status": d.get("status", ""),
                    }
                    if d.get("status") in active_statuses:
                        active_refs.append(ref_info)
                    else:
                        past_refs.append(ref_info)

            vod_rows = conn.execute(
                "SELECT id, title, source, status FROM vod_analyses ORDER BY datetime(created_at) DESC"
            ).fetchall()
            for r in vod_rows:
                d = dict(r)
                src = d.get("source", "")
                if src and (src in needles or Path(src).name in needles):
                    ref_info = {
                        "type": "vod_analysis",
                        "id": d["id"],
                        "title": d.get("title") or f"VOD Analysis ({d['id']})",
                        "status": d.get("status", ""),
                    }
                    if d.get("status") in active_statuses:
                        active_refs.append(ref_info)
                    else:
                        past_refs.append(ref_info)

        return {
            "active_jobs": active_refs,
            "past_projects": past_refs,
            "in_use": bool(active_refs or past_refs),
            "active_in_use": bool(active_refs),
        }

    def clear_media_references(self, filename: str, filepath: str = "") -> None:
        """Safely neutralize dangling source references in historical records while keeping rendered clips intact."""
        needles = [n.strip() for n in (filename, Path(filename).name if filename else "", filepath) if n and n.strip()]
        if not needles:
            return
        placeholder = f"[Deleted: {Path(filename).name}]"
        with self._get_connection() as conn:
            for n in needles:
                conn.execute("UPDATE jobs SET music_track = ? WHERE music_track = ?", (placeholder, n))
                conn.execute("UPDATE jobs SET background_id = ? WHERE background_id = ?", (placeholder, n))
                conn.execute("UPDATE jobs SET source_file = ? WHERE source_file = ?", (placeholder, n))
                conn.execute("UPDATE jobs SET sticker_id = '' WHERE sticker_id = ?", (n,))
                conn.execute("UPDATE jobs SET sfx_id = 'none' WHERE sfx_id = ?", (n,))
                conn.execute("UPDATE vod_analyses SET source = ? WHERE source = ?", (placeholder, n))
            conn.commit()
