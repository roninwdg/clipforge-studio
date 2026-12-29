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
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import (
    BackgroundTasks,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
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
    ImportPinterestMemeRequest,
    InspectUrlRequest,
    PublishJobRequest,
    SettingsUpdateRequest,
    YouTubeAuthRequest,
    YouTubeCallbackRequest,
)
from backend.meme_discovery import (
    POPULAR_MEME_QUERIES,
    download_and_save_sticker,
    resolve_pinterest_image,
    search_pinterest_memes,
    verify_pinterest_session,
)
from backend.sentence_editor import SFX_CATEGORIES
from backend.pipeline import pipeline_runner
from backend.processor import VideoProcessor, get_video_metadata
from backend.security import (
    MAX_AUDIO_BYTES,
    MAX_IMAGE_BYTES,
    MAX_VIDEO_BYTES,
    PasscodeSecurity,
    SecurityMiddleware,
    rate_limiter,
    sanitize_filename,
)
from backend.tts import ADAM_SPEED_FACTOR, FREE_NEURAL_VOICES, ElevenLabsTTS
from backend.tunnel_manager import tunnel_manager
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
app.add_middleware(SecurityMiddleware)


@app.on_event("startup")
async def startup_event() -> None:
    """Ensure asset directories, initialize SQLite database, and pre-seed media."""
    APP_SETTINGS.ensure_directories()
    # Initialize DB
    db = get_db()
    # Link main asyncio event loop to pipeline runner
    pipeline_runner.set_loop(asyncio.get_running_loop())
    # Pre-seed background assets and reconcile disk media asynchronously
    loop = asyncio.get_event_loop()
    loop.run_in_executor(None, AssetManager.initialize_assets)
    loop.run_in_executor(None, reconcile_disk_media, db)
    logger.info("ClipForge Backend started successfully with FFmpeg: %s", FFMPEG_EXECUTABLE)


# ---------------------------------------------------------------------------
# Status & Diagnostics
# ---------------------------------------------------------------------------

def get_lan_ip() -> str:
    """Detect LAN IPv4 address for multi-device access."""
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


@app.get("/api/status")
def get_system_status(request: Request) -> Dict[str, Any]:
    db = get_db()
    yt_status = YouTubeService.get_channel_status(db)
    eleven_key = db.get_setting("elevenlabs_api_key", "")
    from backend.tts import ElevenLabsTTS
    eleven_quota = ElevenLabsTTS.get_quota_info(eleven_key) if eleven_key else {"configured": False}
    lan_ip = get_lan_ip()
    tunnel_status = tunnel_manager.get_status()
    passcode_configured = PasscodeSecurity.is_configured(db)
    is_authenticated = PasscodeSecurity.is_request_authorized(request, db)
    return {
        "status": "online",
        "lan_ip": lan_ip,
        "network_url": f"http://{lan_ip}:8000",
        "ffmpeg_executable": FFMPEG_EXECUTABLE,
        "ffmpeg_available": os.path.exists(FFMPEG_EXECUTABLE) or bool(shutil.which("ffmpeg")),
        "youtube": yt_status,
        "elevenlabs": eleven_quota,
        "active_jobs": len(pipeline_runner._active_tasks),
        "tunnel": tunnel_status,
        "security": {
            "rate_limiting": True,
            "passcode_configured": passcode_configured,
            "is_authenticated": is_authenticated,
            "ddos_shield": tunnel_status.get("running", False),
        },
    }


# ---------------------------------------------------------------------------
# Security & Cloudflare Anti-DDoS Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/security/status")
def get_security_status(request: Request) -> Dict[str, Any]:
    """Get security protection status, passcode configuration, and Cloudflare tunnel state."""
    db = get_db()
    tunnel_status = tunnel_manager.get_status()
    passcode_configured = PasscodeSecurity.is_configured(db)
    is_authenticated = PasscodeSecurity.is_request_authorized(request, db)
    lan_ip = get_lan_ip()
    return {
        "passcode_configured": passcode_configured,
        "is_authenticated": is_authenticated,
        "rate_limiting_active": True,
        "ddos_shield_active": tunnel_status.get("running", False),
        "tunnel": tunnel_status,
        "lan_ip": lan_ip,
        "network_url": f"http://{lan_ip}:8000",
    }


@app.post("/api/security/verify")
def verify_security_passcode(payload: Dict[str, str], request: Request) -> Response:
    """Verify admin passcode and return secure session token with HTTP-only cookie."""
    db = get_db()
    client_ip = request.headers.get("CF-Connecting-IP") or (request.client.host if request.client else "127.0.0.1")
    blocked, retry_after = rate_limiter.is_auth_blocked(client_ip)
    if blocked:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed passcode attempts. Please wait {retry_after} seconds before trying again.",
        )

    candidate = payload.get("passcode", "").strip()
    if not PasscodeSecurity.verify_passcode(db, candidate):
        rate_limiter.record_auth_failure(client_ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin passcode.")

    token = PasscodeSecurity.generate_token(db)
    resp = JSONResponse(content={"success": True, "token": token, "message": "Authentication successful."})
    resp.set_cookie(
        key="shorts_studio_session",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=30 * 86400,
    )
    return resp


@app.post("/api/security/set-passcode")
def set_security_passcode(payload: Dict[str, str], request: Request) -> Dict[str, Any]:
    """Configure or remove an admin passcode for the studio."""
    db = get_db()
    if PasscodeSecurity.is_configured(db):
        old_passcode = payload.get("old_passcode", "").strip()
        if not (PasscodeSecurity.is_request_authorized(request, db) or PasscodeSecurity.verify_passcode(db, old_passcode)):
            raise HTTPException(status_code=401, detail="Current passcode verification failed.")

    new_passcode = payload.get("new_passcode", "").strip()
    db.set_setting("admin_passcode", new_passcode)
    return {
        "success": True,
        "passcode_configured": bool(new_passcode),
        "message": "Admin passcode set successfully. Studio is protected." if new_passcode else "Admin passcode removed. Studio is open on local network.",
    }


@app.post("/api/security/logout")
def logout_security() -> Response:
    """Clear session cookie to lock the studio."""
    resp = JSONResponse(content={"success": True, "message": "Logged out."})
    resp.delete_cookie("shorts_studio_session")
    return resp


@app.get("/api/security/tunnel-status")
def get_tunnel_status() -> Dict[str, Any]:
    """Get active Cloudflare Tunnel status and ephemeral URL."""
    return tunnel_manager.get_status()


@app.post("/api/security/tunnel/start")
def start_cloudflare_tunnel(request: Request) -> Dict[str, Any]:
    """Launch Cloudflare Zero-Trust Anti-DDoS Tunnel."""
    db = get_db()
    if not PasscodeSecurity.is_request_authorized(request, db):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return tunnel_manager.start_tunnel()


@app.post("/api/security/tunnel/stop")
def stop_cloudflare_tunnel(request: Request) -> Dict[str, Any]:
    """Stop active Cloudflare Tunnel."""
    db = get_db()
    if not PasscodeSecurity.is_request_authorized(request, db):
        raise HTTPException(status_code=401, detail="Unauthorized")
    return tunnel_manager.stop_tunnel()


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
def list_jobs(limit: int = Query(default=100, ge=1, le=500)) -> List[Dict[str, Any]]:
    """List recent video generation jobs (including recovered clips on disk)."""
    db = get_db()
    reconcile_disk_media(db, sync_uploads=False, sync_clips=True)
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
            publish_at=req.publish_at,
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
    clean = sanitize_filename(filename)
    file_path = APP_SETTINGS.clips_dir / clean
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found.")
    return FileResponse(file_path, media_type="video/mp4")


@app.get("/api/clips/{filename}/download")
def download_clip(filename: str):
    """Download generated MP4 video."""
    clean = sanitize_filename(filename)
    file_path = APP_SETTINGS.clips_dir / clean
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found.")
    return FileResponse(
        file_path,
        media_type="video/mp4",
        filename=clean,
    )


@app.get("/api/clips/{filename}/thumbnail")
def get_thumbnail(filename: str):
    """Serve thumbnail poster image for video card preview."""
    clean = sanitize_filename(filename)
    thumb_name = Path(clean).with_suffix(".jpg").name
    thumb_path = APP_SETTINGS.clips_dir / thumb_name
    if not thumb_path.exists():
        raise HTTPException(status_code=404, detail="Thumbnail not found.")
    return FileResponse(thumb_path, media_type="image/jpeg")


# ---------------------------------------------------------------------------
# Voice & Assets Catalog
# ---------------------------------------------------------------------------

@app.get("/api/voices")
def get_voices(response: Response) -> List[Dict[str, Any]]:
    """Return list of free neural voices and user's ElevenLabs account voices with full metadata."""
    response.headers["Cache-Control"] = "no-store"
    db = get_db()
    elevenlabs_key = db.get_setting("elevenlabs_api_key", "")
    voices: List[Dict[str, Any]] = []

    if elevenlabs_key:
        adam_defaults = [
            {
                "id": ElevenLabsTTS.ADAM_OFFICIAL_VOICE_ID,
                "name": f"Adam — Male, deep, confident voice ({ADAM_SPEED_FACTOR:.1f}x • ElevenLabs)",
                "short_name": "Adam",
                "gender": "Male",
                "tone": "Deep, Confident",
                "description": "Male, deep, confident voice.",
                "speed": f"{ADAM_SPEED_FACTOR:.1f}x",
                "speed_numeric": ADAM_SPEED_FACTOR,
                "pitch": "Normal (Natural)",
                "pitch_percent": 0,
                "category": "premade",
                "preview_url": "",
                "provider": "elevenlabs",
                "provider_label": "ElevenLabs",
            },
            {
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
                "preview_url": "",
                "provider": "elevenlabs",
                "provider_label": "ElevenLabs",
            },
        ]
        try:
            el_voices = ElevenLabsTTS.get_voices(elevenlabs_key)
        except Exception:
            el_voices = []

        seen_ids = set()
        for v in el_voices + adam_defaults:
            if v["id"] not in seen_ids:
                seen_ids.add(v["id"])
                voices.append(v)

    voices.extend(FREE_NEURAL_VOICES)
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
# Meme Stickers & Sound Effects API
# ---------------------------------------------------------------------------

@app.get("/api/stickers")
@app.get("/api/assets/stickers")
def list_stickers_endpoint(response: Response) -> List[Dict[str, Any]]:
    """List available meme stickers (bundled presets and custom user uploads)."""
    response.headers["Cache-Control"] = "no-store"
    return AssetManager.list_stickers()


@app.post("/api/stickers/upload")
async def upload_sticker_endpoint(file: UploadFile = File(...)) -> Dict[str, Any]:
    """Upload custom meme sticker image (PNG, JPG, WEBP, GIF). Preserves exact filename."""
    filename = sanitize_filename(file.filename or "meme_sticker.png", fallback="meme_sticker.png")
    ext = Path(filename).suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        raise HTTPException(status_code=400, detail="Invalid image format. Supported: PNG, JPG, WEBP, GIF.")
    content = await file.read()
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail=f"Image exceeds maximum size limit of {MAX_IMAGE_BYTES // (1024 * 1024)}MB.")
    saved = AssetManager.save_custom_sticker(content, filename)
    return {
        "success": True,
        "filename": saved.name,
        "url": f"/api/stickers/file/{urllib.parse.quote(saved.name)}",
        "name": saved.name,
        "is_gif": saved.suffix.lower() == ".gif",
        "is_custom": True,
    }


@app.delete("/api/stickers/{filename}")
def delete_sticker_endpoint(filename: str, force: bool = Query(default=False)) -> Dict[str, Any]:
    """Delete meme sticker rapidly and safely."""
    raw = urllib.parse.unquote(filename).strip()
    clean = sanitize_filename(raw)
    db = get_db()
    refs = db.find_media_references(clean)
    if refs["active_in_use"]:
        titles = ", ".join(r["title"] for r in refs["active_jobs"])
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete '{clean}': currently in use by active job(s): {titles}.",
        )
    if refs["past_projects"] and not force:
        # Clear historical UI sticker selection while preserving already rendered clips cleanly
        db.clear_media_references(clean)
    deleted = AssetManager.delete_sticker(clean)
    if not deleted:
        raise HTTPException(status_code=404, detail="Sticker not found or already deleted.")
    if refs["past_projects"]:
        db.clear_media_references(clean)
    return {"success": True, "deleted": clean}


@app.get("/api/stickers/file/{filename}")
def get_sticker_file(filename: str):
    """Serve sticker image file."""
    clean = sanitize_filename(urllib.parse.unquote(filename))
    path = AssetManager.get_sticker_path(clean)
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Sticker not found")
    media_type = "image/png"
    if path.suffix.lower() in (".jpg", ".jpeg"):
        media_type = "image/jpeg"
    elif path.suffix.lower() == ".webp":
        media_type = "image/webp"
    elif path.suffix.lower() == ".gif":
        media_type = "image/gif"
    return FileResponse(str(path), media_type=media_type, headers={"Cache-Control": "no-store"})


@app.get("/api/opening-stickers")
def list_opening_stickers_endpoint(response: Response) -> List[Dict[str, Any]]:
    """List saved opening stickers from data/uploads/opening_stickers."""
    response.headers["Cache-Control"] = "no-store"
    return AssetManager.list_opening_stickers()


@app.post("/api/opening-stickers/upload")
async def upload_opening_sticker_endpoint(
    file: UploadFile = File(...),
    one_time: bool = Form(default=False),
) -> Dict[str, Any]:
    """Upload an opening sticker (stored in opening_stickers folder, or temp folder if one_time=true)."""
    filename = sanitize_filename(file.filename or "opening_sticker.png", fallback="opening_sticker.png")
    ext = Path(filename).suffix.lower()
    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
        raise HTTPException(status_code=400, detail="Invalid image format. Supported: PNG, JPG, WEBP, GIF.")
    content = await file.read()
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail=f"Image exceeds maximum size limit of {MAX_IMAGE_BYTES // (1024 * 1024)}MB.")
    saved = AssetManager.save_opening_sticker(content, filename, one_time=one_time)
    return {
        "success": True,
        "filename": saved.name,
        "url": f"/api/opening-stickers/file/{urllib.parse.quote(saved.name)}",
        "name": filename if one_time else saved.name,
        "is_gif": saved.suffix.lower() == ".gif",
        "one_time": one_time,
    }


@app.get("/api/opening-stickers/file/{filename}")
def get_opening_sticker_file(filename: str):
    """Serve opening sticker image file."""
    clean = sanitize_filename(urllib.parse.unquote(filename))
    path = AssetManager.get_opening_sticker_path(clean)
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Opening sticker not found")
    media_type = "image/png"
    if path.suffix.lower() in (".jpg", ".jpeg"):
        media_type = "image/jpeg"
    elif path.suffix.lower() == ".webp":
        media_type = "image/webp"
    elif path.suffix.lower() == ".gif":
        media_type = "image/gif"
    return FileResponse(str(path), media_type=media_type, headers={"Cache-Control": "no-store"})


@app.delete("/api/opening-stickers/{filename}")
def delete_opening_sticker_endpoint(filename: str) -> Dict[str, Any]:
    """Delete a saved opening sticker."""
    clean = sanitize_filename(urllib.parse.unquote(filename).strip())
    if not AssetManager.delete_opening_sticker(clean):
        raise HTTPException(status_code=404, detail="Opening sticker not found.")
    return {"success": True, "deleted": clean}


@app.get("/api/pinterest/status")
def get_pinterest_status_endpoint() -> Dict[str, Any]:
    """Check whether a Pinterest account session is connected."""
    db = get_db()
    cookie = (db.get_setting("pinterest_cookie") or "").strip()
    return {"connected": bool(cookie)}


@app.post("/api/pinterest/connect")
async def connect_pinterest_endpoint(request: Request) -> Dict[str, Any]:
    """Verify and store the user's Pinterest session cookie for personalized search & For You feed."""
    body = await request.json()
    raw_cookie = str(body.get("cookie") or "").strip()
    if not raw_cookie:
        raise HTTPException(status_code=400, detail="Please paste your _pinterest_sess cookie value.")
    check = verify_pinterest_session(raw_cookie)
    if not check.get("success"):
        raise HTTPException(status_code=400, detail=check.get("error", "Pinterest authentication failed."))
    db = get_db()
    db.set_setting("pinterest_cookie", raw_cookie)
    return {
        "success": True,
        "connected": True,
        "message": check.get("message", "Pinterest account connected!"),
    }


@app.post("/api/pinterest/disconnect")
def disconnect_pinterest_endpoint() -> Dict[str, Any]:
    """Remove stored Pinterest session cookie."""
    db = get_db()
    db.set_setting("pinterest_cookie", "")
    return {"success": True, "connected": False, "message": "Pinterest account disconnected."}


@app.get("/api/memes/search")
def search_memes_endpoint(query: str = Query("Memes"), limit: int = Query(24, ge=1, le=60)) -> Dict[str, Any]:
    """Search memes and animated GIFs with Pinterest discovery and suggestions."""
    db = get_db()
    pin_cookie = (db.get_setting("pinterest_cookie") or "").strip()
    results = search_pinterest_memes(query=query, limit=limit, pinterest_cookie=pin_cookie)
    return {
        "success": True,
        "query": query,
        "pinterest_connected": bool(pin_cookie),
        "suggestions": POPULAR_MEME_QUERIES,
        "count": len(results),
        "results": results,
    }


@app.post("/api/memes/resolve-url")
def resolve_meme_url_endpoint(payload: ImportPinterestMemeRequest) -> Dict[str, Any]:
    """Resolve direct image or animated GIF from any Pinterest link or Pin URL."""
    res = resolve_pinterest_image(payload.url)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Failed to resolve Pinterest image"))
    return res


@app.post("/api/memes/import-pinterest")
def import_pinterest_meme_endpoint(payload: ImportPinterestMemeRequest) -> Dict[str, Any]:
    """1-Click download and import a Pinterest image or animated GIF into local library."""
    try:
        saved = download_and_save_sticker(
            payload.url,
            custom_name=payload.name,
            fallback_url=payload.fallback_url,
        )
        if not saved.exists() or saved.stat().st_size < 100:
            raise RuntimeError("Imported image file is missing or empty after download.")
        return {
            "success": True,
            "id": saved.name,
            "filename": saved.name,
            "url": f"/api/stickers/file/{urllib.parse.quote(saved.name)}",
            "name": saved.name,
            "category": "Meme Stickers",
            "size_bytes": saved.stat().st_size,
            "is_custom": True,
            "is_gif": saved.suffix.lower() == ".gif",
        }
    except Exception as e:
        logger.error("Failed to import meme from URL %s: %s", payload.url, e)
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/sfx/categories")
def get_sfx_categories_endpoint() -> Dict[str, Any]:
    """Get sound effect category definitions for comedic timing."""
    return {
        "success": True,
        "categories": SFX_CATEGORIES,
    }


@app.get("/api/sfx")
@app.get("/api/assets/sfx")
def list_sfx_endpoint(response: Response) -> List[Dict[str, Any]]:
    """List available sound effects."""
    response.headers["Cache-Control"] = "no-store"
    return AssetManager.list_sfx()


@app.post("/api/sfx/upload")
async def upload_sfx_endpoint(file: UploadFile = File(...)) -> Dict[str, Any]:
    """Upload custom meme sound effect (MP3, WAV, AAC, M4A, OGG). Preserves exact filename."""
    filename = sanitize_filename(file.filename or "meme_sfx.mp3", fallback="meme_sfx.mp3")
    ext = Path(filename).suffix.lower()
    if ext not in (".mp3", ".wav", ".aac", ".m4a", ".ogg"):
        raise HTTPException(status_code=400, detail="Invalid audio format. Supported: MP3, WAV, AAC, M4A, OGG.")
    content = await file.read()
    if len(content) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail=f"Audio exceeds maximum size limit of {MAX_AUDIO_BYTES // (1024 * 1024)}MB.")
    saved = AssetManager.save_custom_sfx(content, filename)
    return {
        "success": True,
        "filename": saved.name,
        "url": f"/api/sfx/file/{urllib.parse.quote(saved.name)}",
        "name": saved.name,
    }


@app.delete("/api/sfx/{filename}")
def delete_sfx_endpoint(filename: str, force: bool = Query(default=False)) -> Dict[str, Any]:
    """Delete sound effect permanently (never re-downloaded)."""
    raw = urllib.parse.unquote(filename).strip()
    clean = sanitize_filename(raw)
    db = get_db()
    refs = db.find_media_references(clean)
    if refs["active_in_use"]:
        titles = ", ".join(r["title"] for r in refs["active_jobs"])
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete '{clean}': currently used by active job(s): {titles}.",
        )
    deleted = AssetManager.delete_sfx(clean)
    if not deleted:
        raise HTTPException(status_code=404, detail="Sound effect not found or already deleted.")
    if refs["past_projects"]:
        db.clear_media_references(clean)
    return {"success": True, "deleted": clean, "cleared_references": len(refs["past_projects"])}


@app.get("/api/sfx/file/{filename}")
def get_sfx_file(filename: str):
    """Serve sound effect audio file."""
    clean = sanitize_filename(urllib.parse.unquote(filename))
    path = AssetManager.get_sfx_path(clean)
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="Sound effect not found")
    media_type = "audio/aac"
    if path.suffix.lower() == ".mp3":
        media_type = "audio/mpeg"
    elif path.suffix.lower() == ".wav":
        media_type = "audio/wav"
    elif path.suffix.lower() == ".ogg":
        media_type = "audio/ogg"
    return FileResponse(str(path), media_type=media_type, headers={"Cache-Control": "no-store"})


@app.get("/api/sfx/myinstants-search")
def search_myinstants(query: str = Query(..., min_length=1)) -> Dict[str, Any]:
    """Search myinstants.com for sound effects using their official public API."""
    import json
    encoded_q = urllib.parse.quote(query.strip())
    url = f"https://www.myinstants.com/api/v1/instants/?format=json&name={encoded_q}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            results = []
            for item in data.get("results", [])[:20]:
                sound_url = item.get("sound", "")
                sound_name = item.get("name", "")
                if sound_url:
                    results.append({
                        "name": sound_name,
                        "url": sound_url,
                        "filename": Path(sound_url).name,
                    })
            return {"success": True, "count": len(results), "results": results}
    except Exception as e:
        logger.warning("Myinstants search failed: %s", e)
        return {"success": False, "count": 0, "results": [], "error": str(e)}


@app.post("/api/sfx/myinstants-import")
async def import_myinstants(payload: Dict[str, str]) -> Dict[str, Any]:
    """Download and import an authentic sound effect directly from Myinstants into the library."""
    sound_url = payload.get("url", "").strip()
    custom_name = payload.get("name", "").strip()
    if not sound_url or not sound_url.startswith("http"):
        raise HTTPException(status_code=400, detail="Invalid Myinstants audio URL.")

    # Determine filename
    url_filename = Path(urllib.parse.urlparse(sound_url).path).name or "myinstants_sound.mp3"
    if custom_name:
        clean_stem = re.sub(r"[^\w\s-]", "", custom_name).strip().replace(" ", "_")
        filename = f"{clean_stem}.mp3" if clean_stem else url_filename
    else:
        filename = url_filename

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        req = urllib.request.Request(sound_url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            content = resp.read()
            if len(content) < 500:
                raise HTTPException(status_code=400, detail="Downloaded sound file is empty or invalid.")

        dest = AssetManager.save_custom_sfx(content, filename)
        return {
            "success": True,
            "filename": dest.name,
            "name": dest.name,
            "url": f"/api/sfx/file/{dest.name}",
            "message": f"Successfully imported '{dest.name}' from Myinstants!",
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed importing from Myinstants: %s", e)
        raise HTTPException(status_code=500, detail=f"Failed importing sound from Myinstants: {e}")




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
    safe_name = sanitize_filename(filename, fallback="video.mp4")
    dest_path = APP_SETTINGS.user_videos_dir / safe_name

    try:
        total_bytes = 0
        with open(dest_path, "wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_VIDEO_BYTES:
                    f.close()
                    dest_path.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=413,
                        detail=f"Video file exceeds maximum allowed size ({MAX_VIDEO_BYTES // (1024 * 1024 * 1024)}GB).",
                    )
                f.write(chunk)

        # Validate file size (ensure not empty)
        if dest_path.stat().st_size < 100:
            dest_path.unlink(missing_ok=True)
            raise HTTPException(status_code=400, detail="Uploaded file is empty or corrupted.")

        # Probe metadata
        meta = get_video_metadata(dest_path)
        if meta.get("moov_missing"):
            # Attempt automatic faststart remux repair
            repaired_path = dest_path.with_name(f"fixed_{dest_path.name}")
            repair_cmd = [
                FFMPEG_EXECUTABLE, "-y", "-i", str(dest_path), "-c", "copy", "-movflags", "+faststart", str(repaired_path)
            ]
            repair_res = subprocess.run(repair_cmd, capture_output=True, text=True)
            if repair_res.returncode == 0 and repaired_path.exists() and repaired_path.stat().st_size > 100:
                dest_path.unlink(missing_ok=True)
                repaired_path.rename(dest_path)
                meta = get_video_metadata(dest_path)

        if meta.get("moov_missing") or (not meta.get("has_video") and meta.get("duration", 0) <= 0):
            dest_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=400,
                detail="The uploaded video file is missing its MP4 container index (MOOV atom not found). This happens when an OBS or screen recording is interrupted before stopping. Please verify the video plays locally and upload a complete MP4 or WEBM.",
            )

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
    safe_name = sanitize_filename(filename, fallback="audio.mp3")
    dest_path = APP_SETTINGS.user_audio_dir / safe_name

    try:
        total_bytes = 0
        with open(dest_path, "wb") as f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_AUDIO_BYTES:
                    f.close()
                    dest_path.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=413,
                        detail=f"Audio file exceeds maximum allowed size ({MAX_AUDIO_BYTES // (1024 * 1024)}MB).",
                    )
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


def reconcile_disk_media(db: Any, sync_uploads: bool = True, sync_clips: bool = True) -> None:
    """
    Reconcile files on disk in data/uploads/ and data/clips/ with SQLite records.
    - Repairs stale absolute paths (e.g. after moving folders or Windows profile renames).
    - Registers any video/audio uploads or rendered clips found on disk that are missing from DB.
    """
    from datetime import datetime, timezone
    from uuid import uuid4

    if sync_uploads:
        video_exts = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
        audio_exts = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus", ".webm"}
        known_videos: set[str] = set()
        known_audio: set[str] = set()

        for row in db.list_user_media():
            mtype = row.get("media_type", "")
            fname = row.get("filename", "")
            fpath = Path(row["filepath"]) if row.get("filepath") else None
            if mtype == "video":
                known_videos.add(fname)
                expected = APP_SETTINGS.user_videos_dir / fname
                if (not fpath or not fpath.exists()) and expected.is_file():
                    thumb = expected.with_suffix(".jpg")
                    db.update_user_media_filepath(
                        row["id"],
                        str(expected),
                        str(thumb) if thumb.is_file() else "",
                    )
            elif mtype == "audio":
                known_audio.add(fname)
                expected = APP_SETTINGS.user_audio_dir / fname
                if (not fpath or not fpath.exists()) and expected.is_file():
                    db.update_user_media_filepath(row["id"], str(expected))

        if APP_SETTINGS.user_videos_dir.exists():
            for p in sorted(APP_SETTINGS.user_videos_dir.iterdir()):
                if not p.is_file() or p.name.startswith(".") or p.name.startswith("fixed_"):
                    continue
                if p.suffix.lower() not in video_exts or p.name in known_videos:
                    continue
                try:
                    meta = get_video_metadata(p)
                except Exception:
                    meta = {}
                thumb_path = p.with_suffix(".jpg")
                if not thumb_path.exists():
                    try:
                        VideoProcessor().generate_thumbnail(p, thumb_path)
                    except Exception:
                        pass
                db.save_user_media({
                    "id": f"vid_{uuid4().hex[:8]}",
                    "filename": p.name,
                    "filepath": str(p),
                    "media_type": "video",
                    "duration": meta.get("duration", 0.0),
                    "width": meta.get("width", 1080),
                    "height": meta.get("height", 1920),
                    "thumbnail_path": str(thumb_path) if thumb_path.exists() else "",
                })

        if APP_SETTINGS.user_audio_dir.exists():
            from backend.tts import get_audio_duration
            for p in sorted(APP_SETTINGS.user_audio_dir.iterdir()):
                if not p.is_file() or p.name.startswith("."):
                    continue
                if p.suffix.lower() not in audio_exts or p.name in known_audio:
                    continue
                try:
                    duration = get_audio_duration(p)
                except Exception:
                    duration = 0.0
                db.save_user_media({
                    "id": f"aud_{uuid4().hex[:8]}",
                    "filename": p.name,
                    "filepath": str(p),
                    "media_type": "audio",
                    "duration": duration,
                    "width": 0,
                    "height": 0,
                })

    if sync_clips and APP_SETTINGS.clips_dir.exists():
        known_clips: set[str] = set()
        for j in db.list_jobs(limit=500):
            vp = j.get("video_path") or ""
            if not vp:
                continue
            vp_name = Path(vp).name
            known_clips.add(vp_name)
            expected_clip = APP_SETTINGS.clips_dir / vp_name
            if not Path(vp).exists() and expected_clip.is_file():
                db.update_job(j["id"], {"video_path": str(expected_clip)})

        clip_exts = {".mp4", ".mov", ".mkv", ".webm"}
        for p in sorted(APP_SETTINGS.clips_dir.iterdir()):
            if not p.is_file() or p.name.startswith(".") or p.suffix.lower() not in clip_exts:
                continue
            if p.name in known_clips:
                continue
            try:
                meta = get_video_metadata(p)
                dur = round(float(meta.get("duration", 0.0)), 1)
            except Exception:
                dur = 0.0
            mtime_iso = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat()
            title = p.stem.replace("_", " ").strip() or p.name
            db.create_job({
                "id": f"clip_{uuid4().hex[:8]}",
                "mode": "clip",
                "status": "ready_for_review",
                "progress": 1.0,
                "message": "Recovered from clips folder",
                "title": title,
                "duration": dur,
                "target_duration": int(round(dur)) if dur else 30,
                "video_path": str(p),
                "preview_url": f"/api/clips/{urllib.parse.quote(p.name)}/preview",
                "download_url": f"/api/clips/{urllib.parse.quote(p.name)}/download",
                "created_at": mtime_iso,
            })


def _deduplicate_user_media(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deduplicate user_media records and ensure underlying files still exist on disk."""
    seen = set()
    cleaned: List[Dict[str, Any]] = []
    for row in rows:
        fname = row.get("filename", "")
        fpath = Path(row.get("filepath", "")) if row.get("filepath") else None
        if not fname or fname in seen:
            continue
        if fpath and not fpath.exists():
            mtype = row.get("media_type", "")
            fallback = (
                APP_SETTINGS.user_videos_dir / fname
                if mtype == "video"
                else APP_SETTINGS.user_audio_dir / fname
            )
            if fallback.is_file():
                row = dict(row)
                row["filepath"] = str(fallback)
                fpath = fallback
            else:
                continue
        seen.add(fname)
        cleaned.append(row)
    return cleaned


@app.get("/api/media/sources")
def list_available_sources(response: Response) -> Dict[str, Any]:
    """Return all available user-uploaded media and library assets."""
    response.headers["Cache-Control"] = "no-store"
    db = get_db()
    reconcile_disk_media(db, sync_uploads=True, sync_clips=False)
    user_videos = _deduplicate_user_media(db.list_user_media(media_type="video"))
    user_audio = _deduplicate_user_media(db.list_user_media(media_type="audio"))
    lib_bgs = AssetManager.list_backgrounds()
    lib_music = AssetManager.list_music()
    stickers = AssetManager.list_stickers()
    sfx = AssetManager.list_sfx()

    return {
        "user_videos": user_videos,
        "user_audio": user_audio,
        "library_backgrounds": lib_bgs,
        "library_music": lib_music,
        "stickers": stickers,
        "sfx": sfx,
    }


@app.get("/api/media/library")
def get_media_library(response: Response) -> Dict[str, Any]:
    """
    Comprehensive view of all stored media in library & user uploads,
    including file sizes, preview URLs, and project usage references.
    """
    response.headers["Cache-Control"] = "no-store"
    db = get_db()
    reconcile_disk_media(db, sync_uploads=True, sync_clips=False)

    videos: List[Dict[str, Any]] = []
    for v in _deduplicate_user_media(db.list_user_media(media_type="video")):
        p = Path(v["filepath"])
        refs = db.find_media_references(v["filename"], str(p))
        videos.append({
            "id": v["filename"],
            "db_id": v["id"],
            "name": v["filename"],
            "category": "uploaded_video",
            "category_label": "Imported Video",
            "duration": round(float(v.get("duration", 0.0)), 1),
            "resolution": f"{v.get('width', 0)}x{v.get('height', 0)}" if v.get("width") else "",
            "size_bytes": p.stat().st_size if p.exists() else 0,
            "preview_url": f"/api/media/preview/video/{urllib.parse.quote(v['filename'])}",
            "thumbnail_url": f"/api/media/preview/thumb/{urllib.parse.quote(v['filename'])}" if v.get("thumbnail_path") else "",
            "in_use": refs["in_use"],
            "active_in_use": refs["active_in_use"],
            "used_by": refs["active_jobs"] + refs["past_projects"],
        })

    for bg in AssetManager.list_backgrounds():
        p = Path(bg["path"])
        refs = db.find_media_references(bg["id"], str(p))
        videos.append({
            "id": bg["id"],
            "name": bg["name"],
            "category": "library_background",
            "category_label": "Background Stock",
            "duration": 60.0,
            "resolution": "1080x1920",
            "size_bytes": p.stat().st_size if p.exists() else 0,
            "preview_url": f"/api/media/preview/video/{urllib.parse.quote(bg['id'])}",
            "thumbnail_url": "",
            "in_use": refs["in_use"],
            "active_in_use": refs["active_in_use"],
            "used_by": refs["active_jobs"] + refs["past_projects"],
        })

    audio: List[Dict[str, Any]] = []
    for a in _deduplicate_user_media(db.list_user_media(media_type="audio")):
        p = Path(a["filepath"])
        refs = db.find_media_references(a["filename"], str(p))
        audio.append({
            "id": a["filename"],
            "db_id": a["id"],
            "name": a["filename"],
            "category": "uploaded_audio",
            "category_label": "Imported Music / Audio",
            "duration": round(float(a.get("duration", 0.0)), 1),
            "size_bytes": p.stat().st_size if p.exists() else 0,
            "preview_url": f"/api/media/preview/audio/{urllib.parse.quote(a['filename'])}",
            "in_use": refs["in_use"],
            "active_in_use": refs["active_in_use"],
            "used_by": refs["active_jobs"] + refs["past_projects"],
        })

    for m in AssetManager.list_music():
        if m["id"] == "none" or not m.get("path"):
            continue
        p = Path(m["path"])
        refs = db.find_media_references(m["id"], str(p))
        audio.append({
            "id": m["id"],
            "name": m["name"],
            "category": "library_music",
            "category_label": "Library Music",
            "duration": 60.0,
            "size_bytes": p.stat().st_size if p.exists() else 0,
            "preview_url": f"/api/media/preview/audio/{urllib.parse.quote(m['id'])}",
            "in_use": refs["in_use"],
            "active_in_use": refs["active_in_use"],
            "used_by": refs["active_jobs"] + refs["past_projects"],
        })

    sfx_list: List[Dict[str, Any]] = []
    for s in AssetManager.list_sfx():
        if s["id"] == "none" or not s.get("path"):
            continue
        p = Path(s["path"])
        refs = db.find_media_references(s["id"], str(p))
        sfx_list.append({
            "id": s["id"],
            "name": s["name"],
            "filename": s["filename"],
            "category": "sfx",
            "category_label": "Custom SFX" if s.get("is_custom") else "Preset SFX",
            "is_custom": s.get("is_custom", False),
            "size_bytes": p.stat().st_size if p.exists() else 0,
            "preview_url": f"/api/sfx/file/{urllib.parse.quote(s['id'])}",
            "in_use": refs["in_use"],
            "active_in_use": refs["active_in_use"],
            "used_by": refs["active_jobs"] + refs["past_projects"],
        })

    stickers_list: List[Dict[str, Any]] = []
    for st in AssetManager.list_stickers():
        p = Path(st["path"])
        refs = db.find_media_references(st["id"], str(p))
        stickers_list.append({
            "id": st["id"],
            "name": st["name"],
            "filename": st["filename"],
            "category": "sticker",
            "category_label": "Animated GIF" if st.get("is_gif") else "Meme Sticker",
            "is_custom": st.get("is_custom", False),
            "is_gif": st.get("is_gif", False),
            "size_bytes": p.stat().st_size if p.exists() else 0,
            "preview_url": f"/api/stickers/file/{urllib.parse.quote(st['id'])}",
            "in_use": refs["in_use"],
            "active_in_use": refs["active_in_use"],
            "used_by": refs["active_jobs"] + refs["past_projects"],
        })

    opening_stickers_list: List[Dict[str, Any]] = []
    for st in AssetManager.list_opening_stickers():
        p = Path(st["path"])
        opening_stickers_list.append({
            "id": st["id"],
            "name": st["name"],
            "category": "opening_sticker",
            "category_label": "Opening GIF" if st.get("is_gif") else "Opening Sticker",
            "is_custom": True,
            "is_gif": st.get("is_gif", False),
            "size_bytes": p.stat().st_size if p.exists() else 0,
            "preview_url": f"/api/opening-stickers/file/{urllib.parse.quote(st['id'])}",
            "in_use": False,
            "active_in_use": False,
            "used_by": [],
        })

    return {
        "videos": videos,
        "audio": audio,
        "sfx": sfx_list,
        "stickers": stickers_list,
        "opening_stickers": opening_stickers_list,
    }


@app.delete("/api/media/item/{category}/{identifier}")
def delete_stored_media_item(
    category: str,
    identifier: str,
    force: bool = Query(default=False),
) -> Dict[str, Any]:
    """
    Safely delete an imported video, music/audio file, background stock, SFX, or sticker.
    Blocks deletion if actively used by an in-progress job; requests confirmation when referenced
    by historical projects unless force=true; safely updates references before unlinking disk files.
    """
    raw_id = urllib.parse.unquote(identifier).strip()
    clean_name = sanitize_filename(raw_id)
    db = get_db()

    cat = category.lower().strip()
    filepath_hint = ""
    target_filename = clean_name

    if cat in ("uploaded_video", "video", "uploaded_audio", "audio"):
        records = db.get_user_media_by_filename(clean_name)
        if not records:
            rec = db.get_user_media(raw_id)
            if rec:
                records = [rec]
        if records:
            target_filename = records[0]["filename"]
            filepath_hint = records[0].get("filepath", "")

    refs = db.find_media_references(target_filename, filepath_hint)
    if refs["active_in_use"]:
        active_names = ", ".join(r["title"] for r in refs["active_jobs"])
        raise HTTPException(
            status_code=409,
            detail=f"Cannot delete '{target_filename}': actively being used right now by {active_names}. Wait for it to finish or cancel the job first.",
        )

    if refs["past_projects"] and not force:
        proj_names = ", ".join(r["title"] for r in refs["past_projects"][:5])
        more = f" (+{len(refs['past_projects']) - 5} more)" if len(refs["past_projects"]) > 5 else ""
        return {
            "success": False,
            "requires_confirmation": True,
            "filename": target_filename,
            "used_by": refs["past_projects"],
            "message": (
                f"'{target_filename}' is referenced by {len(refs['past_projects'])} project(s): {proj_names}{more}. "
                "Rendered Short MP4s already generated will still work, but this source asset will no longer be available for new re-renders. Delete permanently?"
            ),
        }

    deleted_any = False

    if cat in ("uploaded_video", "video"):
        removed_rows = db.delete_user_media(target_filename)
        if not removed_rows and raw_id != target_filename:
            removed_rows = db.delete_user_media(raw_id)
        for row in removed_rows:
            for key in ("filepath", "thumbnail_path"):
                if row.get(key):
                    p = Path(row[key])
                    if p.exists() and p.is_file():
                        p.unlink(missing_ok=True)
                        deleted_any = True
        # Also remove direct file from user_videos_dir + matching thumbnail if untracked in DB
        for cand in {APP_SETTINGS.user_videos_dir / clean_name, APP_SETTINGS.user_videos_dir / raw_id}:
            if cand.exists() and cand.is_file():
                cand.unlink(missing_ok=True)
                deleted_any = True
                thumb = cand.with_suffix(".jpg")
                if thumb.exists() and thumb.is_file():
                    thumb.unlink(missing_ok=True)
        deleted_any = deleted_any or bool(removed_rows)

    elif cat in ("library_background", "background"):
        deleted_any = AssetManager.delete_background(raw_id)

    elif cat in ("uploaded_audio", "audio"):
        removed_rows = db.delete_user_media(target_filename)
        if not removed_rows and raw_id != target_filename:
            removed_rows = db.delete_user_media(raw_id)
        for row in removed_rows:
            if row.get("filepath"):
                p = Path(row["filepath"])
                if p.exists() and p.is_file():
                    p.unlink(missing_ok=True)
                    deleted_any = True
        for cand in {APP_SETTINGS.user_audio_dir / clean_name, APP_SETTINGS.user_audio_dir / raw_id}:
            if cand.exists() and cand.is_file():
                cand.unlink(missing_ok=True)
                deleted_any = True
        deleted_any = deleted_any or bool(removed_rows)

    elif cat in ("library_music", "music"):
        deleted_any = AssetManager.delete_music(raw_id)

    elif cat == "sfx":
        deleted_any = AssetManager.delete_sfx(raw_id)

    elif cat == "sticker":
        deleted_any = AssetManager.delete_sticker(raw_id)

    elif cat == "opening_sticker":
        deleted_any = AssetManager.delete_opening_sticker(raw_id)

    else:
        raise HTTPException(status_code=400, detail=f"Unknown media category: {category}")

    if not deleted_any:
        raise HTTPException(status_code=404, detail=f"Media item '{target_filename}' not found.")

    if refs["past_projects"]:
        db.clear_media_references(target_filename, filepath_hint)

    return {
        "success": True,
        "deleted": target_filename,
        "category": cat,
        "cleared_references": len(refs["past_projects"]),
    }


@app.get("/api/media/preview/{media_type}/{filename}")
@app.get("/api/media/preview/{filename}")
def stream_user_media(filename: str, media_type: Optional[str] = None):
    """Stream uploaded or library video/audio/thumbnail for preview."""
    clean = sanitize_filename(urllib.parse.unquote(filename))
    if media_type not in ("video", "thumb", "audio"):
        ext = Path(clean).suffix.lower()
        if ext in (".jpg", ".jpeg", ".png"):
            media_type = "thumb"
        elif ext in (".mp3", ".wav", ".aac", ".ogg", ".m4a"):
            media_type = "audio"
        else:
            media_type = "video"

    if media_type == "video":
        target = APP_SETTINGS.user_videos_dir / clean
        if not target.exists():
            target = APP_SETTINGS.bg_video_dir / clean
        mtype = "video/mp4"
    elif media_type == "thumb":
        target = (APP_SETTINGS.user_videos_dir / clean).with_suffix(".jpg")
        mtype = "image/jpeg"
    else:
        target = APP_SETTINGS.user_audio_dir / clean
        if not target.exists():
            target = APP_SETTINGS.music_dir / clean
        mtype = "audio/aac" if target.suffix.lower() == ".aac" else "audio/mpeg"

    if not target.exists():
        if (APP_SETTINGS.user_videos_dir / clean).exists():
            target = APP_SETTINGS.user_videos_dir / clean
            mtype = "video/mp4"
        elif (APP_SETTINGS.bg_video_dir / clean).exists():
            target = APP_SETTINGS.bg_video_dir / clean
            mtype = "video/mp4"
        elif (APP_SETTINGS.clips_dir / clean).exists():
            target = APP_SETTINGS.clips_dir / clean
            mtype = "video/mp4"
        else:
            raise HTTPException(status_code=404, detail="Media file not found.")
    return FileResponse(target, media_type=mtype, headers={"Cache-Control": "no-store"})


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
            "reframe_style": getattr(clip, "reframe_style", "crop_fill") or "crop_fill",
            "music_track": clip.music_track or "none",
            "music_volume": getattr(clip, "music_volume", 0.60) if getattr(clip, "music_volume", None) is not None else 0.60,
            "privacy_status": clip.privacy_status or "private",
            "auto_publish": clip.auto_publish,
            "license_confirmed": True,
            "enable_sticker": getattr(clip, "enable_sticker", False),
            "sticker_id": getattr(clip, "sticker_id", "crying_face.png"),
            "sticker_timing": getattr(clip, "sticker_timing", "beginning"),
            "sticker_start": getattr(clip, "sticker_start", 0.0),
            "sticker_duration": getattr(clip, "sticker_duration", 3.0),
            "sticker_position": getattr(clip, "sticker_position", "top_center"),
            "sfx_id": getattr(clip, "sfx_id", "vine_boom.mp3"),
            "sfx_volume": getattr(clip, "sfx_volume", 1.0),
        }

        # Look up candidate details from analysis to pass real transcript & context
        cand_match = next((c for c in analysis.get("candidates", []) if c.get("id") == clip.candidate_id), None)
        if cand_match:
            job_payload["transcript"] = cand_match.get("transcript_excerpt", "")
            job_payload["explanation"] = cand_match.get("explanation", "")
            job_payload["category"] = cand_match.get("category", "")
            if not clip.title:
                job_payload["title"] = cand_match.get("title", "")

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
    """Upload custom footage or background audio with size checks and path sanitization."""
    dest_dir = APP_SETTINGS.bg_video_dir if asset_type == "background" else APP_SETTINGS.music_dir
    dest_dir.mkdir(parents=True, exist_ok=True)
    raw_name = file.filename or ("footage.mp4" if asset_type == "background" else "music.mp3")
    safe_name = sanitize_filename(raw_name, fallback="asset.bin")
    dest_path = dest_dir / safe_name
    max_bytes = MAX_VIDEO_BYTES if asset_type == "background" else MAX_AUDIO_BYTES

    total_bytes = 0
    with open(dest_path, "wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                f.close()
                dest_path.unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Asset exceeds maximum allowable size limit.")
            f.write(chunk)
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
    client_id = (req.client_id or "").strip() or db.get_setting("youtube_client_id", "")
    client_secret = (req.client_secret or "").strip() or db.get_setting("youtube_client_secret", "")
    if client_id and client_secret:
        db.update_settings({"youtube_client_id": client_id, "youtube_client_secret": client_secret})
    try:
        data = YouTubeService.get_auth_url(
            client_id=client_id,
            client_secret=client_secret,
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
    client_id = (req.client_id or "").strip() or db.get_setting("youtube_client_id", "")
    client_secret = (req.client_secret or "").strip() or db.get_setting("youtube_client_secret", "")
    try:
        res = YouTubeService.exchange_code_and_save(
            db=db,
            client_id=client_id,
            client_secret=client_secret,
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
        return FileResponse(frontend_dir / "index.html", headers={"Cache-Control": "no-store"})
