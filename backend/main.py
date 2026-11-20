"""
ClipForge FastAPI Web Application.

Provides REST endpoints and static file serving for:
- Video generation jobs across all 3 content modes + test mode
- Video streaming, downloading, and thumbnail preview
- ElevenLabs & EdgeTTS voice catalogs
- Background asset library (footage and ducked audio)
- Google OAuth 2.0 and YouTube Data API v3 publishing
- Persistent configuration and credential management
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    BackgroundTasks,
    FastAPI,
    File,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.assets_manager import AssetManager
from backend.config import APP_SETTINGS, FFMPEG_EXECUTABLE, PROJECT_ROOT, get_db
from backend.downloader import get_video_info, validate_url
from backend.models import (
    AnalyzeVODRequest,
    CreateJobRequest,
    GenerateVODClipsRequest,
    InspectUrlRequest,
    PublishJobRequest,
    SettingsUpdateRequest,
    YouTubeAuthRequest,
    YouTubeCallbackRequest,
)
from backend.pipeline import pipeline_runner
from backend.processor import VideoProcessor, get_video_metadata
from backend.tts import FREE_NEURAL_VOICES, ElevenLabsTTS
from backend.vod_analyzer import VODAnalyzer
from backend.youtube import YouTubeService

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("clipforge")

app = FastAPI(
    title="ClipForge Studio — AI Video Clipping & YouTube Shorts Platform",
    description="Professional AI-Powered Video Clipping, Long VOD Analysis & Automated YouTube Shorts Publishing",
    version="2.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def startup_event() -> None:
    """Ensure asset directories, initialize SQLite database, and pre-seed media."""
    APP_SETTINGS.ensure_directories()
    # Initialize DB
    db = get_db()
    # Link main asyncio event loop to pipeline runner
    pipeline_runner.set_loop(asyncio.get_running_loop())
    # Pre-seed background assets asynchronously
    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, AssetManager.initialize_assets)
    logger.info("ClipForge Backend started successfully with FFmpeg: %s", FFMPEG_EXECUTABLE)


# ---------------------------------------------------------------------------
# Status & Diagnostics
# ---------------------------------------------------------------------------

@app.get("/api/status")
def get_system_status() -> Dict[str, Any]:
    db = get_db()
    yt_status = YouTubeService.get_channel_status(db)
    return {
        "status": "online",
        "ffmpeg_executable": FFMPEG_EXECUTABLE,
        "ffmpeg_available": os.path.exists(FFMPEG_EXECUTABLE) or bool(shutil.which("ffmpeg")),
        "youtube": yt_status,
        "active_jobs": len(pipeline_runner._active_tasks),
    }


# ---------------------------------------------------------------------------
# Video Generation Jobs API
# ---------------------------------------------------------------------------

@app.post("/api/jobs", status_code=status.HTTP_201_CREATED)
async def create_job(req: CreateJobRequest) -> Dict[str, Any]:
    """Start an end-to-end Short creation job."""
    db = get_db()
    # If auto-publish requested, verify channel is connected
    if req.auto_publish:
        yt_status = YouTubeService.get_channel_status(db)
        if not yt_status["connected"]:
            logger.warning("Auto-publish enabled but YouTube channel is not connected.")

    job_id = pipeline_runner.start_job(req.model_dump())
    return {
        "job_id": job_id,
        "mode": req.mode,
        "status": "queued",
        "message": "Short generation job successfully created and queued.",
    }


@app.get("/api/jobs")
def list_jobs(limit: int = Query(default=30, ge=1, le=100)) -> List[Dict[str, Any]]:
    """List recent video generation jobs."""
    db = get_db()
    return db.list_jobs(limit=limit)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> Dict[str, Any]:
    """Get single job status and metadata."""
    db = get_db()
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found.")
    return job


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> Dict[str, Any]:
    """Cancel a running job."""
    success = pipeline_runner.cancel_job(job_id)
    return {"job_id": job_id, "cancelled": success}


@app.post("/api/jobs/{job_id}/publish")
def publish_job_to_youtube(job_id: str, req: PublishJobRequest) -> Dict[str, Any]:
    """Publish a completed video to YouTube with specified or auto-generated metadata."""
    db = get_db()
    job = db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    video_path = job.get("video_path")
    if not video_path or not os.path.exists(video_path):
        raise HTTPException(status_code=400, detail="Job has no rendered video file ready for upload.")

    title = req.title or job.get("title") or "YouTube Short #Shorts"
    desc = req.description or job.get("description") or ""
    tags = req.tags or job.get("tags") or ""
    privacy = req.privacy_status or job.get("privacy_status") or "private"

    try:
        result = YouTubeService.upload_short(
            db=db,
            job_id=job_id,
            video_path=video_path,
            title=title,
            description=desc,
            tags=tags,
            privacy_status=privacy,
        )
        return result
    except Exception as e:
        logger.error("Failed to upload short %s: %s", job_id, e)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/uploads")
def list_uploads(limit: int = Query(default=50, ge=1, le=100)) -> List[Dict[str, Any]]:
    """Get YouTube upload history."""
    db = get_db()
    return db.list_uploads(limit=limit)


# ---------------------------------------------------------------------------
# Media Streaming, Previews & Downloads
# ---------------------------------------------------------------------------

@app.get("/api/clips/{filename}/preview")
def preview_clip(filename: str):
    """Stream generated MP4 video for in-browser playback."""
    file_path = APP_SETTINGS.clips_dir / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found.")
    return FileResponse(file_path, media_type="video/mp4")


@app.get("/api/clips/{filename}/download")
def download_clip(filename: str):
    """Download generated MP4 video."""
    file_path = APP_SETTINGS.clips_dir / filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found.")
    return FileResponse(
        file_path,
        media_type="video/mp4",
        filename=filename,
    )


@app.get("/api/clips/{filename}/thumbnail")
def get_thumbnail(filename: str):
    """Serve thumbnail poster image for video card preview."""
    thumb_name = Path(filename).with_suffix(".jpg").name
    thumb_path = APP_SETTINGS.clips_dir / thumb_name
    if not thumb_path.exists():
        raise HTTPException(status_code=404, detail="Thumbnail not found.")
    return FileResponse(thumb_path, media_type="image/jpeg")


# ---------------------------------------------------------------------------
# Voice & Assets Catalog
# ---------------------------------------------------------------------------

@app.get("/api/voices")
def get_voices() -> List[Dict[str, Any]]:
    """Return list of free neural voices and user's ElevenLabs account voices."""
    db = get_db()
    elevenlabs_key = db.get_setting("elevenlabs_api_key", "")
    voices = list(FREE_NEURAL_VOICES)

    if elevenlabs_key:
        el_voices = ElevenLabsTTS.get_voices(elevenlabs_key)
        voices.extend(el_voices)

    return voices


@app.get("/api/assets/backgrounds")
def list_background_assets() -> List[Dict[str, Any]]:
    """List available background video clips."""
    return AssetManager.list_backgrounds()


@app.get("/api/assets/music")
def list_music_assets() -> List[Dict[str, Any]]:
    """List available background audio tracks."""
    return AssetManager.list_music()


# ---------------------------------------------------------------------------
# User Media Management API (Full User Media Control)
# ---------------------------------------------------------------------------

@app.post("/api/media/upload-video")
async def upload_user_video(file: UploadFile = File(...)) -> Dict[str, Any]:
    """Upload user source video (MP4, MOV, WEBM) for clipping or background footage."""
    APP_SETTINGS.user_videos_dir.mkdir(parents=True, exist_ok=True)
    filename = file.filename or "video.mp4"
    ext = Path(filename).suffix.lower()
    if ext not in (".mp4", ".mov", ".mkv", ".webm", ".avi"):
        raise HTTPException(status_code=400, detail="Unsupported video format. Please upload an MP4, MOV, or WEBM.")

    from uuid import uuid4
    media_id = f"vid_{uuid4().hex[:8]}"
    safe_name = f"{media_id}_{re.sub(r'[^a-zA-Z0-9_.-]', '', filename)}"
    dest_path = APP_SETTINGS.user_videos_dir / safe_name

    try:
        with open(dest_path, "wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)

        # Validate file size (ensure not empty)
        if dest_path.stat().st_size < 100:
            dest_path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="Uploaded file is empty or corrupted.")

        # Probe metadata
        meta = get_video_metadata(dest_path)
        thumb_path = dest_path.with_suffix(".jpg")
        try:
            proc = VideoProcessor()
            proc.generate_thumbnail(dest_path, thumb_path)
        except Exception as e:
            logger.warning("Could not generate thumbnail for uploaded video: %s", e)

        db = get_db()
        media_data = {
            "id": media_id,
            "filename": safe_name,
            "filepath": str(dest_path),
            "media_type": "video",
            "duration": meta.get("duration", 0.0),
            "width": meta.get("width", 1080),
            "height": meta.get("height", 1920),
            "thumbnail_path": str(thumb_path) if thumb_path.exists() else "",
        }
        db.save_user_media(media_data)

        return {
            "success": True,
            "id": media_id,
            "filename": safe_name,
            "duration": meta.get("duration", 0.0),
            "resolution": f"{meta.get('width', 1080)}x{meta.get('height', 1920)}",
            "preview_url": f"/api/media/preview/video/{safe_name}",
            "thumbnail_url": f"/api/media/preview/thumb/{safe_name}",
            "filepath": str(dest_path),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to process video upload: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to process uploaded video: {e}")


@app.post("/api/media/upload-audio")
async def upload_user_audio(file: UploadFile = File(...)) -> Dict[str, Any]:
    """Upload user background music or audio (MP3, WAV, M4A, AAC)."""
    APP_SETTINGS.user_audio_dir.mkdir(parents=True, exist_ok=True)
    filename = file.filename or "audio.mp3"
    ext = Path(filename).suffix.lower()
    if ext not in (".mp3", ".wav", ".m4a", ".aac", ".ogg"):
        raise HTTPException(status_code=400, detail="Unsupported audio format. Supported: MP3, WAV, M4A, AAC.")

    from uuid import uuid4
    media_id = f"aud_{uuid4().hex[:8]}"
    safe_name = f"{media_id}_{re.sub(r'[^a-zA-Z0-9_.-]', '', filename)}"
    dest_path = APP_SETTINGS.user_audio_dir / safe_name

    try:
        with open(dest_path, "wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)

        from backend.tts import get_audio_duration
        try:
            duration = get_audio_duration(dest_path)
        except Exception:
            duration = 30.0

        db = get_db()
        media_data = {
            "id": media_id,
            "filename": safe_name,
            "filepath": str(dest_path),
            "media_type": "audio",
            "duration": duration,
            "width": 0,
            "height": 0,
        }
        db.save_user_media(media_data)

        return {
            "success": True,
            "id": media_id,
            "filename": safe_name,
            "duration": duration,
            "preview_url": f"/api/media/preview/audio/{safe_name}",
            "filepath": str(dest_path),
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to process audio upload: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to process uploaded audio: {e}")


@app.post("/api/media/inspect-url")
def inspect_media_url(req: InspectUrlRequest) -> Dict[str, Any]:
    """Inspect and validate a YouTube or web video URL before processing."""
    url = req.url.strip()
    if not validate_url(url):
        return {
            "valid": False,
            "error": "Not a recognized YouTube URL format. (e.g. https://www.youtube.com/watch?v=...)",
            "suggestion": "Please paste a valid YouTube video link, or upload your source video directly as an MP4.",
        }

    try:
        info = get_video_info(url)
        return {
            "valid": True,
            "title": info.get("title", "Video Source"),
            "duration": info.get("duration", 0),
            "thumbnail": info.get("thumbnail", ""),
            "channel": info.get("channel", ""),
        }
    except Exception as e:
        err_msg = str(e)
        logger.warning("URL inspection failed for %s: %s", url, err_msg)
        return {
            "valid": False,
            "error": f"Direct extraction unavailable: {err_msg}",
            "suggestion": "The video may be restricted, age-gated, or protected. Please upload your authorized source video directly as an MP4.",
        }


@app.get("/api/media/sources")
def list_available_sources() -> Dict[str, Any]:
    """Return all available user-uploaded media and library assets."""
    db = get_db()
    user_videos = db.list_user_media(media_type="video")
    user_audio = db.list_user_media(media_type="audio")
    lib_bgs = AssetManager.list_backgrounds()
    lib_music = AssetManager.list_music()

    return {
        "user_videos": user_videos,
        "user_audio": user_audio,
        "library_backgrounds": lib_bgs,
        "library_music": lib_music,
    }


@app.get("/api/media/preview/{media_type}/{filename}")
def stream_user_media(media_type: str, filename: str):
    """Stream user-uploaded video or audio for preview."""
    if media_type == "video":
        target = APP_SETTINGS.user_videos_dir / filename
        mtype = "video/mp4"
    elif media_type == "thumb":
        target = (APP_SETTINGS.user_videos_dir / filename).with_suffix(".jpg")
        mtype = "image/jpeg"
    else:
        target = APP_SETTINGS.user_audio_dir / filename
        mtype = "audio/mpeg"

    if not target.exists():
        raise HTTPException(status_code=404, detail="Media file not found.")
    return FileResponse(target, media_type=mtype)


# ---------------------------------------------------------------------------
# AI Stream Clipper & VOD Analysis API
# ---------------------------------------------------------------------------

@app.post("/api/vod/analyze")
async def analyze_vod_stream(req: AnalyzeVODRequest) -> Dict[str, Any]:
    """
    Analyze long-form VOD/stream for entertaining moments, funny reactions,
    gameplay clutches, and drama for YouTube Shorts.
    """
    db = get_db()
    from uuid import uuid4
    analysis_id = f"vod_{uuid4().hex[:8]}"

    is_url = req.source_type == "url"
    source = req.source.strip()

    # If it's an uploaded file, resolve path
    if not is_url:
        cand_path = APP_SETTINGS.user_videos_dir / source
        if cand_path.exists():
            source = str(cand_path)
        elif not os.path.exists(source):
            raise HTTPException(status_code=400, detail=f"Source video file not found: {source}")

    db.create_vod_analysis({
        "id": analysis_id,
        "source_type": req.source_type,
        "source": source,
        "title": f"VOD Analysis ({req.source_type})",
        "status": "analyzing",
        "candidates": [],
    })

    try:
        loop = asyncio.get_event_loop()
        candidates = await loop.run_in_executor(
            None,
            lambda: VODAnalyzer.analyze_vod(
                source_path_or_url=source,
                is_url=is_url,
                target_clip_duration=req.target_clip_duration,
                num_clips=req.num_clips,
                llm_provider=db.get_setting("llm_provider", "offline"),
                api_key=db.get_setting("llm_api_key", ""),
            )
        )

        candidates_dict = [c.to_dict() for c in candidates]
        db.update_vod_analysis(analysis_id, {
            "status": "completed",
            "candidates": candidates_dict,
        })

        return {
            "success": True,
            "analysis_id": analysis_id,
            "status": "completed",
            "candidates_count": len(candidates_dict),
            "candidates": candidates_dict,
        }
    except Exception as e:
        logger.error("VOD analysis failed for %s: %s", source, e, exc_info=True)
        db.update_vod_analysis(analysis_id, {
            "status": "failed",
            "error_message": str(e),
        })
        raise HTTPException(status_code=500, detail=f"VOD analysis error: {e}")


@app.get("/api/vod/analyses/{analysis_id}")
def get_vod_analysis_status(analysis_id: str) -> Dict[str, Any]:
    """Retrieve candidate clips from a previous VOD analysis."""
    db = get_db()
    res = db.get_vod_analysis(analysis_id)
    if not res:
        raise HTTPException(status_code=404, detail="Analysis session not found.")
    return res


@app.post("/api/vod/generate-clips")
async def generate_vod_clips(req: GenerateVODClipsRequest) -> Dict[str, Any]:
    """Generate production Shorts for user-selected candidate clips."""
    db = get_db()
    analysis = db.get_vod_analysis(req.analysis_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Analysis session not found.")

    source = analysis["source"]
    source_type = analysis["source_type"]
    created_jobs = []

    for clip in req.selected_clips:
        job_payload = {
            "mode": "streamer",
            "target_duration": int(clip.end_time - clip.start_time),
            "manual_start": clip.start_time,
            "manual_end": clip.end_time,
            "title": clip.title or "VOD Highlight Short #Shorts",
            "caption_style": clip.caption_style or "mrbeast",
            "music_track": clip.music_track or "none",
            "privacy_status": clip.privacy_status or "private",
            "auto_publish": clip.auto_publish,
            "license_confirmed": True,
        }
        if source_type == "url":
            job_payload["source_url"] = source
        else:
            job_payload["source_file"] = source

        job_id = pipeline_runner.start_job(job_payload)
        created_jobs.append({
            "job_id": job_id,
            "candidate_id": clip.candidate_id,
            "title": clip.title,
            "status": "queued",
        })

    return {
        "success": True,
        "analysis_id": req.analysis_id,
        "created_jobs": created_jobs,
        "message": f"Successfully queued {len(created_jobs)} Short(s) for rendering.",
    }


@app.post("/api/assets/upload")
async def upload_asset(
    file: UploadFile = File(...),
    asset_type: str = Query(..., regex="^(background|music)$"),
):
    """Upload custom footage or background audio."""
    dest_dir = APP_SETTINGS.bg_video_dir if asset_type == "background" else APP_SETTINGS.music_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    raw_name = file.filename or ("footage.mp4" if asset_type == "background" else "music.mp3")
    safe_name = re.sub(r"[^a-zA-Z0-9_.-]", "", raw_name)
    dest_path = dest_dir / safe_name

    with open(dest_path, "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)

    return {
        "success": True,
        "filename": safe_name,
        "asset_type": asset_type,
        "path": str(dest_path),
    }


# ---------------------------------------------------------------------------
# Settings & Credentials API
# ---------------------------------------------------------------------------

@app.get("/api/settings")
def get_settings() -> Dict[str, Any]:
    """Return application settings with sensitive keys masked."""
    db = get_db()
    all_s = db.get_all_settings()

    def mask(val: str) -> str:
        if not val:
            return ""
        if len(val) <= 8:
            return "********"
        return f"{val[:4]}...{val[-4:]}"

    return {
        "elevenlabs_api_key_masked": mask(all_s.get("elevenlabs_api_key", "")),
        "elevenlabs_configured": bool(all_s.get("elevenlabs_api_key")),
        "elevenlabs_voice_id": all_s.get("elevenlabs_voice_id", ""),
        "llm_provider": all_s.get("llm_provider", "gemini"),
        "llm_api_key_masked": mask(all_s.get("llm_api_key", "")),
        "llm_configured": bool(all_s.get("llm_api_key")),
        "youtube_client_id": all_s.get("youtube_client_id", ""),
        "youtube_client_id_masked": mask(all_s.get("youtube_client_id", "")),
        "youtube_configured": bool(all_s.get("youtube_refresh_token")),
        "youtube_channel_name": all_s.get("youtube_channel_name", ""),
        "youtube_channel_id": all_s.get("youtube_channel_id", ""),
        "default_voice": all_s.get("default_voice", "en-US-ChristopherNeural"),
        "default_duration": all_s.get("default_duration", "30"),
        "default_caption_style": all_s.get("default_caption_style", "mrbeast"),
        "default_privacy": all_s.get("default_privacy", "private"),
        "auto_publish_enabled": all_s.get("auto_publish_enabled", "false") == "true",
        "daily_upload_limit": all_s.get("daily_upload_limit", "5"),
    }


@app.post("/api/settings")
def update_settings(req: SettingsUpdateRequest) -> Dict[str, Any]:
    """Save updated application configuration and credentials."""
    db = get_db()
    updates = {}
    for field, val in req.model_dump(exclude_unset=True).items():
        if val is not None:
            updates[field] = str(val)

    db.update_settings(updates)
    return {"success": True, "message": "Settings updated successfully."}


# ---------------------------------------------------------------------------
# YouTube OAuth Endpoints
# ---------------------------------------------------------------------------

@app.post("/api/youtube/auth-url")
def get_youtube_auth_url(req: YouTubeAuthRequest) -> Dict[str, str]:
    """Generate Google OAuth authorization URL with PKCE verifier."""
    db = get_db()
    try:
        data = YouTubeService.get_auth_url(
            client_id=req.client_id,
            client_secret=req.client_secret,
            redirect_uri=req.redirect_uri,
            db=db,
        )
        return data
    except Exception as e:
        logger.exception("Failed to generate OAuth authorization URL: %s", e)
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/youtube/callback")
def handle_youtube_callback(req: YouTubeCallbackRequest) -> Dict[str, Any]:
    """Exchange authorization code for refresh tokens and save in DB using PKCE."""
    db = get_db()
    try:
        res = YouTubeService.exchange_code_and_save(
            db=db,
            client_id=req.client_id,
            client_secret=req.client_secret,
            redirect_uri=req.redirect_uri,
            code=req.code,
            state=req.state,
            code_verifier=req.code_verifier,
        )
        return {"success": True, "details": res}
    except Exception as e:
        logger.exception("Failed to exchange OAuth authorization code: %s", e)
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/youtube/status")
def get_youtube_status() -> Dict[str, Any]:
    """Get channel connectivity and daily upload limit info."""
    db = get_db()
    return YouTubeService.get_channel_status(db)


@app.post("/api/youtube/test-connection")
def test_youtube_connection() -> Dict[str, Any]:
    """Actively test YouTube OAuth refresh token and channel connection."""
    db = get_db()
    return YouTubeService.test_connection(db)


# ---------------------------------------------------------------------------
# Static Frontend Serving
# ---------------------------------------------------------------------------

frontend_dir = PROJECT_ROOT / "frontend"
uploads_dir = APP_SETTINGS.user_videos_dir.parent
if uploads_dir.exists():
    app.mount("/uploads", StaticFiles(directory=str(uploads_dir)), name="uploads")

if frontend_dir.exists():
    css_dir = frontend_dir / "css"
    js_dir = frontend_dir / "js"
    if css_dir.exists():
        app.mount("/css", StaticFiles(directory=str(css_dir)), name="css")
    if js_dir.exists():
        app.mount("/js", StaticFiles(directory=str(js_dir)), name="js")
    app.mount("/static", StaticFiles(directory=str(frontend_dir)), name="static")

    @app.get("/")
    def serve_index():
        return FileResponse(frontend_dir / "index.html")
