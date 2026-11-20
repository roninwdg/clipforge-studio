"""
ClipForge Automation Pipeline & Job Runner.

Coordinates the end-to-end execution of:
- Mode A: Streamer Clips (Download, Transcribe, Reframe 9:16, Subtitle, Metadata)
- Mode B: Copyright-Cleared Parkour / Gameplay Shorts (Royalty-free footage, TTS, Ducked Music, Sync Subtitles)
- Mode C: Reddit / Original Viral Stories (Sanitize, Rewrite, Narrate, Produce)
- Test Mode: Instant sample Short generation without external network calls
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

import requests

# Python 3.8 compatibility helper for _to_thread
async def _to_thread(func, *args, **kwargs):
    loop = asyncio.get_event_loop()
    import functools
    return await loop.run_in_executor(None, functools.partial(func, *args, **kwargs))

from backend.ai_metadata import generate_metadata, generate_script
from backend.assets_manager import AssetManager
from backend.config import APP_SETTINGS, get_db
from backend.downloader import download_video, validate_url
from backend.processor import VideoProcessor
from backend.subtitles import generate_animated_ass
from backend.tts import WordTimestamp, generate_narration
from backend.youtube import YouTubeService

logger = logging.getLogger(__name__)


class PipelineRunner:
    """Orchestrates job execution across all three content generation modes."""

    def __init__(self) -> None:
        self.processor = VideoProcessor()
        self.db = get_db()
        self._active_tasks: Dict[str, Any] = {}
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Store the primary asyncio event loop."""
        self._loop = loop

    def start_job(self, job_params: Dict[str, Any]) -> str:
        """Create a job in the database and schedule its background execution safely across threads."""
        job_id = str(uuid4())[:8]
        job_params["id"] = job_id
        job_params["status"] = "queued"
        job_params["progress"] = 0.0
        job_params["message"] = "Job queued in automation pipeline"

        self.db.create_job(job_params)

        coro = self._execute_job(job_id, job_params)
        try:
            loop = asyncio.get_running_loop()
            task = loop.create_task(coro)
            self._active_tasks[job_id] = task
        except RuntimeError:
            target_loop = self._loop
            if not target_loop or not target_loop.is_running():
                try:
                    target_loop = asyncio.get_event_loop()
                except RuntimeError:
                    pass

            if target_loop and target_loop.is_running():
                future = asyncio.run_coroutine_threadsafe(coro, target_loop)
                self._active_tasks[job_id] = future
            else:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop
                task = loop.create_task(coro)
                self._active_tasks[job_id] = task

        return job_id

    def cancel_job(self, job_id: str) -> bool:
        """Cancel an in-flight background task if running."""
        task = self._active_tasks.get(job_id)
        if task:
            if hasattr(task, "cancel"):
                task.cancel()
            self.db.update_job(job_id, {
                "status": "failed",
                "message": "Job cancelled by user",
                "error_message": "Cancelled",
            })
            return True
        return False

    async def _execute_job(self, job_id: str, params: Dict[str, Any]) -> None:
        """Top-level pipeline dispatcher."""
        mode = params.get("mode", "parkour")
        auto_publish = bool(params.get("auto_publish", False))

        def update_progress(pct: float, msg: str, status: Optional[str] = None):
            updates = {"progress": round(pct, 2), "message": msg}
            if status:
                updates["status"] = status
            self.db.update_job(job_id, updates)
            logger.info("[%s] %.0f%% - %s", job_id, pct * 100, msg)

        try:
            if mode == "streamer":
                await self._run_streamer_pipeline(job_id, params, update_progress)
            elif mode == "parkour":
                await self._run_parkour_pipeline(job_id, params, update_progress)
            elif mode == "reddit":
                await self._run_reddit_pipeline(job_id, params, update_progress)
            elif mode == "test":
                await self._run_test_pipeline(job_id, params, update_progress)
            else:
                raise ValueError(f"Unknown content mode: {mode}")

            # Check if ready for auto-publishing
            job_data = self.db.get_job(job_id)
            if auto_publish and job_data and job_data.get("video_path"):
                channel_status = YouTubeService.get_channel_status(self.db)
                if channel_status["connected"] and channel_status["can_upload"]:
                    update_progress(0.92, "Auto-publishing video to YouTube...", status="uploading")
                    YouTubeService.upload_short(
                        db=self.db,
                        job_id=job_id,
                        video_path=job_data["video_path"],
                        title=job_data["title"],
                        description=job_data["description"],
                        tags=job_data.get("tags", ""),
                        privacy_status=job_data.get("privacy_status", "private"),
                        progress_callback=lambda p, m: update_progress(0.92 + (p * 0.08), m),
                    )
                else:
                    update_progress(1.0, "Ready for review (Auto-publish skipped: YouTube not connected or limit reached)", status="ready_for_review")
            else:
                update_progress(1.0, "Short ready for preview and publishing!", status="ready_for_review")

        except asyncio.CancelledError:
            logger.info("Job %s was cancelled.", job_id)
            self.db.update_job(job_id, {"status": "failed", "message": "Job cancelled"})
        except Exception as e:
            logger.error("Job %s failed with exception: %s", job_id, e, exc_info=True)
            self.db.update_job(job_id, {
                "status": "failed",
                "message": f"Error: {str(e)[:120]}",
                "error_message": str(e),
            })
        finally:
            self._active_tasks.pop(job_id, None)

    # -----------------------------------------------------------------------
    # Mode A: Streamer Clips & VOD Highlights
    # -----------------------------------------------------------------------

    async def _run_streamer_pipeline(
        self,
        job_id: str,
        params: Dict[str, Any],
        progress: Callable[[float, str, Optional[str]], None],
    ) -> None:
        source_url = params.get("source_url", "").strip()
        source_file = params.get("source_file", "").strip()
        license_ok = params.get("license_confirmed", True)
        if not license_ok:
            raise ValueError("You must confirm permission or valid licensing to reuse the source video.")

        # Determine video path (User upload takes precedence over URL)
        if source_file:
            progress(0.1, "Loading user-uploaded source video...", "processing")
            video_path = Path(source_file)
            if not video_path.exists():
                # Check user_videos_dir
                candidate = APP_SETTINGS.user_videos_dir / source_file
                if candidate.exists():
                    video_path = candidate
                else:
                    raise FileNotFoundError(f"Uploaded source video not found: {source_file}")
            source_title = params.get("title") or video_path.stem.replace("_", " ").title()
            attribution_text = "User Uploaded Source Video"
        elif source_url:
            if not validate_url(source_url):
                raise ValueError(f"Invalid YouTube URL: {source_url}. Please paste a valid link or upload an MP4 directly.")
            progress(0.1, "Downloading source video with yt-dlp...", "downloading")
            dl_info = await _to_thread(download_video, source_url)
            video_path = Path(dl_info["file_path"])
            source_title = dl_info.get("title", "Streamer Highlight")
            attribution_text = f"Source: {source_url}"
        else:
            raise ValueError("No video source provided. Please upload an MP4 or provide an authorized video URL.")

        self.db.update_job(job_id, {
            "source_title": source_title,
            "license_info": "User verified fair use / clip permission",
            "attribution": attribution_text,
        })

        # Clip start & end boundaries
        manual_start = params.get("manual_start")
        manual_end = params.get("manual_end")
        target_duration = int(params.get("target_duration", 30))

        if manual_start is not None and manual_end is not None and manual_end > manual_start:
            start_sec = float(manual_start)
            end_sec = float(manual_end)
        else:
            start_sec = 0.0
            meta = get_video_metadata(video_path)
            vid_dur = meta.get("duration", 0.0)
            end_sec = min(vid_dur if vid_dur > 0 else 30.0, start_sec + target_duration)

        progress(0.4, "Reframing to 1080x1920 vertical format with smart blur...", "rendering")
        out_clip = APP_SETTINGS.clips_dir / f"clip_{job_id}.mp4"

        # Generate Subtitles
        clip_title_words = (params.get("title") or source_title).split()[:12]
        words = [
            WordTimestamp(w, round(start_sec + i * 0.38, 2), round(start_sec + (i + 1) * 0.38, 2))
            for i, w in enumerate(clip_title_words)
        ]
        ass_path = generate_animated_ass(
            words,
            APP_SETTINGS.temp_dir / f"subs_{job_id}.ass",
            style_name=params.get("caption_style", "mrbeast"),
        )

        music_id = params.get("music_track") or params.get("music_file")
        music_path = AssetManager.get_music_path(music_id)

        await _to_thread(
            self.processor.process_streamer_clip,
            source_video=video_path,
            start_time=start_sec,
            end_time=end_sec,
            subtitles_ass=ass_path,
            output_path=out_clip,
            music_audio=music_path,
            quality="1080p",
            progress_callback=lambda p, m: progress(0.4 + (p * 0.35), m),
        )

        progress(0.8, "Generating AI metadata (Title, Description, Hashtags)...", "generating_metadata")
        meta = generate_metadata(
            content_text=params.get("title") or source_title,
            mode="streamer",
            source_url=source_url,
            attribution=attribution_text,
            license_info="Fair use / permission confirmed by uploader",
            provider=self.db.get_setting("llm_provider", "offline"),
            api_key=self.db.get_setting("llm_api_key", ""),
        )

        final_title = params.get("title") or meta["title"]
        self.db.update_job(job_id, {
            "title": final_title,
            "description": meta["description"],
            "tags": meta["tags"],
            "hashtags": " ".join(meta["hashtags"]),
            "video_path": str(out_clip),
            "preview_url": f"/api/clips/{out_clip.name}/preview",
            "download_url": f"/api/clips/{out_clip.name}/download",
            "duration": round(end_sec - start_sec, 2),
        })

    # -----------------------------------------------------------------------
    # Mode B: Copyright-Cleared Parkour / Gameplay Footage
    # -----------------------------------------------------------------------

    async def _run_parkour_pipeline(
        self,
        job_id: str,
        params: Dict[str, Any],
        progress: Callable[[float, str, Optional[str]], None],
    ) -> None:
        topic = params.get("topic", "Mind-Blowing Science Facts")
        target_dur = int(params.get("target_duration", 30))
        voice_id = params.get("voice_id", "en-US-ChristopherNeural")
        caption_style = params.get("caption_style", "mrbeast")
        bg_id = params.get("background_id") or params.get("source_file")
        source_url = params.get("source_url", "").strip()
        music_id = params.get("music_track") or params.get("music_file") or "none"

        # Resolve background footage: URL download, uploaded file, or asset
        if source_url and not bg_id:
            progress(0.1, "Downloading source footage with yt-dlp...", "downloading")
            dl_info = await _to_thread(download_video, source_url)
            bg_path = Path(dl_info["file_path"])
        else:
            bg_path = AssetManager.get_background_path(bg_id)

        # Generate voiceover and script if requested
        if voice_id and voice_id != "none":
            progress(0.2, f"Generating script on topic: '{topic}'...", "generating_script")
            script = generate_script(
                mode="parkour",
                topic=topic,
                target_duration=target_dur,
                provider=self.db.get_setting("llm_provider", "offline"),
                api_key=self.db.get_setting("llm_api_key", ""),
            )

            progress(0.4, "Synthesizing AI narration...", "synthesizing_audio")
            voice_file = APP_SETTINGS.temp_dir / f"voice_{job_id}.mp3"
            elevenlabs_key = self.db.get_setting("elevenlabs_api_key", "")

            voice_path, words = await generate_narration(
                text=script,
                voice_id=voice_id,
                elevenlabs_api_key=elevenlabs_key,
                output_path=voice_file,
            )

            progress(0.55, "Generating synchronized animated captions...", "generating_subtitles")
            ass_path = generate_animated_ass(
                words=words,
                output_ass_path=APP_SETTINGS.temp_dir / f"subs_{job_id}.ass",
                style_name=caption_style,
            )
        else:
            # No narration mode: user wants raw footage + music
            script = topic
            voice_path = None
            ass_path = None

        progress(0.68, "Rendering vertical 1080x1920 Short...", "rendering")
        music_path = AssetManager.get_music_path(music_id)
        out_clip = APP_SETTINGS.clips_dir / f"short_{job_id}.mp4"

        if voice_path:
            await _to_thread(
                self.processor.assemble_short,
                background_video=bg_path,
                voiceover_audio=voice_path,
                subtitles_ass=ass_path,
                output_path=out_clip,
                music_audio=music_path,
                target_duration=target_dur,
                quality="1080p",
                progress_callback=lambda p, m: progress(0.68 + (p * 0.2), m),
            )
        else:
            # Use processor streamer clip logic for background video + music
            await _to_thread(
                self.processor.process_streamer_clip,
                source_video=bg_path,
                start_time=0.0,
                end_time=float(target_dur),
                output_path=out_clip,
                music_audio=music_path,
                quality="1080p",
                progress_callback=lambda p, m: progress(0.68 + (p * 0.2), m),
            )

        progress(0.9, "Generating AI title and description...", "generating_metadata")
        meta = generate_metadata(
            content_text=script or "Parkour Highlight",
            mode="parkour",
            license_info="User Provided / Licensed Media",
            attribution="ClipForge Video Pipeline",
            provider=self.db.get_setting("llm_provider", "offline"),
            api_key=self.db.get_setting("llm_api_key", ""),
        )

        self.db.update_job(job_id, {
            "script": script,
            "title": meta["title"],
            "description": meta["description"],
            "tags": meta["tags"],
            "hashtags": " ".join(meta["hashtags"]),
            "video_path": str(out_clip),
            "preview_url": f"/api/clips/{out_clip.name}/preview",
            "download_url": f"/api/clips/{out_clip.name}/download",
            "license_info": "User Controlled Media Source",
            "attribution": "ClipForge User Asset",
            "duration": target_dur,
        })

    # -----------------------------------------------------------------------
    # Mode C: Reddit Stories
    # -----------------------------------------------------------------------

    async def _run_reddit_pipeline(
        self,
        job_id: str,
        params: Dict[str, Any],
        progress: Callable[[float, str, Optional[str]], None],
    ) -> None:
        subreddit = params.get("subreddit", "AskReddit").strip().replace("r/", "")
        custom_prompt = params.get("topic", "").strip()
        target_dur = int(params.get("target_duration", 45))
        voice_id = params.get("voice_id", "en-US-ChristopherNeural")
        caption_style = params.get("caption_style", "mrbeast")
        bg_id = params.get("background_id") or params.get("source_file")
        music_id = params.get("music_track") or params.get("music_file") or "none"

        progress(0.1, f"Fetching/adapting story from r/{subreddit}...", "fetching_story")
        if custom_prompt and len(custom_prompt) > 80:
            # User provided their own complete story
            raw_story = custom_prompt
        else:
            raw_story = self._fetch_reddit_story(subreddit)
            if custom_prompt:
                raw_story = f"{custom_prompt}. {raw_story}"

        # Sanitize personal details & scrub usernames
        sanitized = re.sub(r"u/[A-Za-z0-9_-]+", "[someone]", raw_story)
        sanitized = re.sub(r"https?://\S+", "", sanitized)

        progress(0.25, "Rewriting into concise spoken Short script...", "rewriting_script")
        script = generate_script(
            mode="reddit",
            topic=sanitized[:250],
            target_duration=target_dur,
            provider=self.db.get_setting("llm_provider", "offline"),
            api_key=self.db.get_setting("llm_api_key", ""),
        )

        progress(0.4, "Synthesizing story voiceover...", "synthesizing_audio")
        voice_file = APP_SETTINGS.temp_dir / f"voice_{job_id}.mp3"
        elevenlabs_key = self.db.get_setting("elevenlabs_api_key", "")

        voice_path, words = await generate_narration(
            text=script,
            voice_id=voice_id,
            elevenlabs_api_key=elevenlabs_key,
            output_path=voice_file,
        )

        progress(0.55, "Generating styled subtitles...", "generating_subtitles")
        ass_path = generate_animated_ass(
            words=words,
            output_ass_path=APP_SETTINGS.temp_dir / f"subs_{job_id}.ass",
            style_name=caption_style,
        )

        progress(0.7, "Rendering 9:16 vertical story Short...", "rendering")
        bg_path = AssetManager.get_background_path(bg_id)
        music_path = AssetManager.get_music_path(music_id)
        out_clip = APP_SETTINGS.clips_dir / f"short_{job_id}.mp4"

        await _to_thread(
            self.processor.assemble_short,
            background_video=bg_path,
            voiceover_audio=voice_path,
            subtitles_ass=ass_path,
            output_path=out_clip,
            music_audio=music_path,
            target_duration=target_dur,
            quality="1080p",
            progress_callback=lambda p, m: progress(0.7 + (p * 0.18), m),
        )

        progress(0.89, "Generating metadata...", "generating_metadata")
        meta = generate_metadata(
            content_text=script,
            mode="reddit",
            source_url=f"https://reddit.com/r/{subreddit}",
            attribution=f"Community inspired from r/{subreddit} (anonymized & adapted)",
            license_info="Original transformative derivative story script",
            provider=self.db.get_setting("llm_provider", "offline"),
            api_key=self.db.get_setting("llm_api_key", ""),
        )

        self.db.update_job(job_id, {
            "script": script,
            "title": meta["title"],
            "description": meta["description"],
            "tags": meta["tags"],
            "hashtags": " ".join(meta["hashtags"]),
            "video_path": str(out_clip),
            "preview_url": f"/api/clips/{out_clip.name}/preview",
            "download_url": f"/api/clips/{out_clip.name}/download",
            "license_info": "Original derivative script with user selected background",
            "attribution": f"Inspired by r/{subreddit}",
            "duration": target_dur,
        })

    def _fetch_reddit_story(self, subreddit: str) -> str:
        """Fetch a popular recent story from Reddit public API, with offline fallback."""
        url = f"https://www.reddit.com/r/{subreddit}/top.json?t=week&limit=5"
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ClipForge/2.0"}
        try:
            resp = requests.get(url, headers=headers, timeout=5)
            if resp.status_code == 200:
                posts = resp.json().get("data", {}).get("children", [])
                for p in posts:
                    data = p.get("data", {})
                    selftext = data.get("selftext", "")
                    title = data.get("title", "")
                    if len(selftext) > 80:
                        return f"{title}. {selftext[:400]}"
        except Exception:
            pass

        # Fallback to curated story if offline
        from backend.ai_metadata import OFFLINE_REDDIT_STORIES
        import random
        return random.choice(OFFLINE_REDDIT_STORIES)

    # -----------------------------------------------------------------------
    # Test Mode Pipeline
    # -----------------------------------------------------------------------

    async def _run_test_pipeline(
        self,
        job_id: str,
        params: Dict[str, Any],
        progress: Callable[[float, str, Optional[str]], None],
    ) -> None:
        """Fast test mode that creates a short 8-second sample video without external network."""
        progress(0.1, "Initializing test sample assets...", "initializing")
        bg_path = AssetManager.get_background_path(None)
        music_path = AssetManager.get_music_path("chill_ambient.aac")

        progress(0.3, "Synthesizing test voiceover...", "synthesizing_audio")
        voice_file = APP_SETTINGS.temp_dir / f"voice_{job_id}.mp3"
        script = "Welcome to ClipForge! Your automated video pipeline is working with animated captions."

        voice_path, words = await generate_narration(
            text=script,
            voice_id="en-US-ChristopherNeural",
            output_path=voice_file,
        )

        progress(0.5, "Generating MrBeast-style animated subtitles...", "generating_subtitles")
        ass_path = generate_animated_ass(
            words=words,
            output_ass_path=APP_SETTINGS.temp_dir / f"subs_{job_id}.ass",
            style_name="mrbeast",
        )

        progress(0.7, "Rendering 1080x1920 test Short...", "rendering")
        out_clip = APP_SETTINGS.clips_dir / f"test_short_{job_id}.mp4"

        await _to_thread(
            self.processor.assemble_short,
            background_video=bg_path,
            voiceover_audio=voice_path,
            subtitles_ass=ass_path,
            output_path=out_clip,
            music_audio=music_path,
            target_duration=8.0,
            quality="1080p",
            progress_callback=lambda p, m: progress(0.7 + (p * 0.2), m),
        )

        meta = generate_metadata(
            content_text=script,
            mode="parkour",
            license_info="Sample Test Media License",
            attribution="Built-in ClipForge Generator",
        )

        self.db.update_job(job_id, {
            "script": script,
            "title": "ClipForge Video Pipeline Test 🚀 #Shorts",
            "description": meta["description"],
            "tags": "clipforge, test, automated video, ai editor",
            "hashtags": "#shorts #clipforge #automation",
            "video_path": str(out_clip),
            "preview_url": f"/api/clips/{out_clip.name}/preview",
            "download_url": f"/api/clips/{out_clip.name}/download",
            "license_info": "Sample Test Media License",
            "attribution": "ClipForge Test Engine",
            "duration": 8.0,
        })


pipeline_runner = PipelineRunner()
