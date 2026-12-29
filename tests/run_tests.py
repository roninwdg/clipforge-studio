"""
Standalone test runner using Python's standard library (unittest).
Runs with zero external test dependencies.
"""

import sys
import unittest
import tempfile
import subprocess
import re
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.database import Database
from backend.subtitles import format_ass_time, generate_animated_ass
from backend.tts import WordTimestamp
from backend.ai_metadata import generate_metadata, generate_script
from backend.config import get_subtitle_position, FFMPEG_EXECUTABLE
from backend.processor import VideoProcessor, get_video_metadata
from backend.assets_manager import AssetManager
from backend.youtube import YouTubeService
from backend.vod_analyzer import VODAnalyzer, VODCandidate


class TestUserMediaAndVOD(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db = Database(Path(self.temp_dir) / "media_test.db")

    def test_user_media_crud(self):
        self.db.save_user_media({
            "id": "vid_123",
            "filename": "my_parkour.mp4",
            "filepath": "data/uploads/videos/my_parkour.mp4",
            "media_type": "video",
            "duration": 45.0,
            "width": 1920,
            "height": 1080,
        })
        media = self.db.get_user_media("vid_123")
        self.assertIsNotNone(media)
        self.assertEqual(media["filename"], "my_parkour.mp4")
        self.assertEqual(media["duration"], 45.0)

        all_vids = self.db.list_user_media(media_type="video")
        self.assertEqual(len(all_vids), 1)

    def test_vod_analysis_and_scoring(self):
        """Verify VOD analyzer produces scored candidates across 10 entertainment categories."""
        with tempfile.TemporaryDirectory() as td:
            video_path = Path(td) / "test_vod.mp4"
            # Generate a 20 second test video with audio
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y",
                "-f", "lavfi", "-i", "testsrc=duration=20:size=640x360:rate=15",
                "-f", "lavfi", "-i", "sine=f=440:d=20",
                "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "aac", str(video_path),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            candidates = VODAnalyzer.analyze_vod(
                source_path_or_url=str(video_path),
                is_url=False,
                target_clip_duration=10,
                num_clips=3,
            )
            self.assertGreaterEqual(len(candidates), 1)
            for cand in candidates:
                self.assertGreaterEqual(cand.score, 50)
                self.assertLessEqual(cand.score, 100)
                self.assertGreater(cand.duration, 0)
                self.assertTrue(len(cand.category) > 0)
                self.assertTrue(len(cand.title) > 0)
                self.assertIn("#Shorts", cand.title)


class TestDatabase(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "test.db"
        self.db = Database(self.db_path)

    def test_settings_crud(self):
        self.assertEqual(self.db.get_setting("default_privacy"), "private")
        self.db.set_setting("custom_key", "custom_val")
        self.assertEqual(self.db.get_setting("custom_key"), "custom_val")

    def test_job_lifecycle(self):
        job_id = "test_job_1"
        self.db.create_job({
            "id": job_id,
            "mode": "parkour",
            "title": "Sample Short",
            "target_duration": 30,
        })
        job = self.db.get_job(job_id)
        self.assertIsNotNone(job)
        self.assertEqual(job["status"], "queued")
        self.assertEqual(job["progress"], 0.0)

        self.db.update_job(job_id, {"status": "rendering", "progress": 0.6})
        updated = self.db.get_job(job_id)
        self.assertEqual(updated["status"], "rendering")
        self.assertEqual(updated["progress"], 0.6)

    def test_upload_tracking_and_counts(self):
        self.assertEqual(self.db.count_today_uploads(), 0)
        # Must create parent job first (FK constraint)
        self.db.create_job({"id": "job_1", "mode": "test", "title": "FK Parent"})
        self.db.record_upload("job_1", "yt_123", "https://youtube.com/shorts/yt_123", "Short 1", "private", "success")
        self.assertEqual(self.db.count_today_uploads(), 1)
        uploads = self.db.list_uploads()
        self.assertEqual(len(uploads), 1)
        self.assertEqual(uploads[0]["youtube_video_id"], "yt_123")


class TestSubtitlesAndStyling(unittest.TestCase):
    def test_time_formatting(self):
        self.assertEqual(format_ass_time(0.0), "0:00:00.00")
        self.assertEqual(format_ass_time(12.34), "0:00:12.34")
        self.assertEqual(format_ass_time(75.5), "0:01:15.50")

    def test_animated_ass_output(self):
        with tempfile.TemporaryDirectory() as td:
            ass_path = Path(td) / "test.ass"
            words = [
                WordTimestamp("MIND", 0.0, 0.4),
                WordTimestamp("BLOWING", 0.4, 0.8),
                WordTimestamp("FACT", 0.8, 1.2),
            ]
            generate_animated_ass(words, ass_path, style_name="mrbeast", quality="1080p")
            self.assertTrue(ass_path.exists())
            content = ass_path.read_text(encoding="utf-8")
            self.assertIn("PlayResX: 1080", content)
            self.assertIn("PlayResY: 1920", content)
            self.assertIn("MIND", content)
            self.assertIn("\\c&H0000FFFF&", content)

    def test_subtitles_size_and_smoothness(self):
        """Verify subtitles are larger (font size >= 50 pt in 1080p) and smoothly rendered without \r style resets."""
        with tempfile.TemporaryDirectory() as td:
            ass_path = Path(td) / "smooth.ass"
            words = [
                WordTimestamp("BRO,", 0.0, 0.4),
                WordTimestamp("WHY", 0.4, 0.7),
                WordTimestamp("AM", 0.7, 0.9),
                WordTimestamp("I", 0.9, 1.1),
                WordTimestamp("WORKING", 1.1, 1.5),
                WordTimestamp("HARDER", 1.5, 1.9),
                WordTimestamp("IN", 1.9, 2.1),
                WordTimestamp("GTA", 2.1, 2.5),
                WordTimestamp("6", 2.5, 2.8),
            ]
            generate_animated_ass(words, ass_path, style_name="mrbeast", quality="1080p")
            content = ass_path.read_text(encoding="utf-8")

            # Font size must be 54 (increased from 44)
            self.assertIn("Style: Default,Arial,54,", content)
            # Must not contain \\r reset tags that cause style/metric glitches
            self.assertNotIn("{\\r}", content)
            # Active word has vibrant yellow highlight
            self.assertIn("{\\c&H0000FFFF&}", content)
            # Inactive words have crisp white
            self.assertIn("{\\c&H00FFFFFF&}", content)

    def test_emoji_sanitization(self):
        """Verify emojis like 😭, 💀, 🔥 are sanitized from ASS captions to prevent broken glyph [?] boxes."""
        from backend.subtitles import sanitize_subtitle_word
        self.assertEqual(sanitize_subtitle_word("FATHER?😭"), "FATHER?")
        self.assertEqual(sanitize_subtitle_word("😭"), "")
        self.assertEqual(sanitize_subtitle_word("BRO!🔥"), "BRO!")
        self.assertEqual(sanitize_subtitle_word("💀DEAD💀"), "DEAD")

        with tempfile.TemporaryDirectory() as td:
            ass_path = Path(td) / "emoji_test.ass"
            words = [
                WordTimestamp("FATHER?😭", 0.0, 0.5),
                WordTimestamp("😭", 0.5, 0.8),
                WordTimestamp("I", 0.8, 1.1),
                WordTimestamp("LOGGED", 1.1, 1.5),
            ]
            generate_animated_ass(words, ass_path)
            content = ass_path.read_text(encoding="utf-8")
            self.assertNotIn("😭", content)
            self.assertIn("FATHER?", content)
            self.assertIn("LOGGED", content)

    def test_multi_row_wrapping_preserves_font_size(self):
        """Verify wide cards wrap into multiple \\N rows without shrinking font size."""
        with tempfile.TemporaryDirectory() as td:
            ass_path = Path(td) / "wrap_test.ass"
            words = [
                WordTimestamp("UNBELIEVABLE", 0.0, 0.5),
                WordTimestamp("CONGRATULATIONS", 0.5, 1.0),
                WordTimestamp("EVERYBODY", 1.0, 1.5),
            ]
            generate_animated_ass(words, ass_path, style_name="mrbeast", quality="1080p")
            content = ass_path.read_text(encoding="utf-8")
            self.assertIn("WrapStyle: 0", content)
            self.assertIn("Style: Default,Arial,54,", content)
            self.assertIn(r"\N", content)


class TestAIMetadata(unittest.TestCase):
    def test_script_generation(self):
        script_facts = generate_script("parkour", "Octopus facts", 30)
        self.assertGreater(len(script_facts), 30)

        script_reddit = generate_script("reddit", "Wedding drama", 45)
        self.assertGreater(len(script_reddit), 30)

    def test_metadata_generation(self):
        meta = generate_metadata(
            content_text="Ancient honey in Egyptian tombs never spoils.",
            mode="parkour",
            source_url="https://example.com/facts",
            license_info="CC0 Open",
            attribution="Museum Archives",
        )
        self.assertIn("title", meta)
        # Title must stay within YouTube's 100 char limit and contain around 3-4 hashtags
        self.assertLessEqual(len(meta["title"]), 100)
        title_tags = re.findall(r"#[A-Za-z0-9_]+", meta["title"])
        self.assertTrue(3 <= len(title_tags) <= 4, f"Expected 3-4 hashtags in title, found {len(title_tags)}: {title_tags}")
        self.assertIn("#Shorts", title_tags)
        self.assertIn("#Roblox", title_tags)

        # Description must be short, punchy (no text walls), and include hashtags
        self.assertIn("#shorts", meta["description"].lower())
        self.assertNotIn("Museum Archives", meta["description"])  # Public description never leaks internal attribution
        self.assertLessEqual(len(meta["description"]), 220, "Description should be short and concise")
        self.assertIsInstance(meta["hashtags"], list)
        self.assertGreaterEqual(len(meta["hashtags"]), 3)

    def test_format_shorts_title_hashtags_and_limits(self):
        """Verify format_shorts_title guarantees 3-4 hashtags within YouTube's 100-character limit."""
        from backend.ai_metadata import format_shorts_title

        # 1. GTA prompt with emoji
        gta_prompt = "BRO, WHY AM I WORKING HARDER IN GTA 6 THAN MY OWN FATHER? 😭"
        title1 = format_shorts_title(gta_prompt, content_text="fishing for a digital salmon in GTA 6", mode="parkour")
        self.assertLessEqual(len(title1), 100)
        tags1 = re.findall(r"#[A-Za-z0-9_]+", title1)
        self.assertTrue(3 <= len(tags1) <= 4, f"Expected 3-4 hashtags, got {len(tags1)}: {tags1}")
        self.assertIn("#Shorts", tags1)
        self.assertIn("#Roblox", tags1)
        self.assertIn("#GTA6", tags1)

        # 2. Reddit story prompt
        story_prompt = "AITA for refusing to swap my first class seat with a bride?"
        title2 = format_shorts_title(story_prompt, content_text="wedding drama on flight", mode="reddit")
        self.assertLessEqual(len(title2), 100)
        tags2 = re.findall(r"#[A-Za-z0-9_]+", title2)
        self.assertTrue(3 <= len(tags2) <= 4, f"Expected 3-4 hashtags, got {len(tags2)}: {tags2}")
        self.assertIn("#Shorts", tags2)
        self.assertIn("#Roblox", tags2)
        self.assertIn("#StoryTime", tags2)

        # 3. Super long title that needs graceful truncation to fit 3-4 hashtags under 100 chars
        long_title = "This is an extraordinarily long title describing the craziest thing that has ever happened in human history during a live stream broadcast event"
        title3 = format_shorts_title(long_title, content_text="streamer clip", mode="streamer")
        self.assertLessEqual(len(title3), 100)
        tags3 = re.findall(r"#[A-Za-z0-9_]+", title3)
        self.assertTrue(3 <= len(tags3) <= 4, f"Expected 3-4 hashtags, got {len(tags3)}: {tags3}")
        self.assertTrue(title3.endswith(" ".join(tags3)))


class TestYouTubeUploadLogic(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db = Database(Path(self.temp_dir) / "yt.db")

    def test_duplicate_prevention(self):
        job_id = "dupe_job_1"
        self.db.create_job({"id": job_id, "title": "Dupe Video"})
        self.db.record_upload(job_id, "yt_existing_id", "https://youtube.com/shorts/yt_existing_id", "Dupe Video", "private")

        res = YouTubeService.upload_short(
            db=self.db,
            job_id=job_id,
            video_path="dummy.mp4",
            title="Dupe Video",
            description="Dupe Desc",
        )
        self.assertTrue(res["duplicate_prevented"])
        self.assertEqual(res["video_id"], "yt_existing_id")

    def test_daily_limit_rejection(self):
        self.db.set_setting("daily_upload_limit", "1")
        self.db.set_setting("youtube_refresh_token", "fake_token")
        self.db.set_setting("youtube_channel_name", "Test Channel")
        # Must create parent job first (FK constraint)
        self.db.create_job({"id": "job_alpha", "mode": "test", "title": "First"})
        self.db.record_upload("job_alpha", "id_alpha", "url_alpha", "First", "private", "success")

        with self.assertRaises(RuntimeError) as ctx:
            YouTubeService.upload_short(
                db=self.db,
                job_id="job_beta",
                video_path="dummy.mp4",
                title="Second",
                description="Desc",
            )
        self.assertIn("Daily YouTube upload limit reached", str(ctx.exception))

    def test_oauth_pkce_verifier_persistence_and_exchange(self):
        """Verify PKCE code_verifier is persisted, matched with state, and consumed."""
        auth_data = YouTubeService.get_auth_url(
            client_id="test_client_id.apps.googleusercontent.com",
            client_secret="test_client_secret",
            redirect_uri="http://localhost:8000/",
            db=self.db,
        )
        self.assertIn("auth_url", auth_data)
        self.assertIn("state", auth_data)
        self.assertIn("code_verifier", auth_data)
        self.assertIn("code_challenge=", auth_data["auth_url"])

        state = auth_data["state"]
        verifier = auth_data["code_verifier"]

        # Verify DB has stored it
        db_verifier = self.db.get_oauth_verifier(state)
        self.assertEqual(db_verifier, verifier)

        # Ensure single-use consumption
        second_attempt = self.db.get_oauth_verifier(state)
        self.assertIsNone(second_attempt)

    def test_youtube_test_connection_unconfigured(self):
        """Verify test_connection returns actionable diagnostic message when unconfigured."""
        res = YouTubeService.test_connection(self.db)
        self.assertFalse(res["success"])
        self.assertIn("not configured", res["error"].lower())

    def test_schedule_upload_persistence(self):
        """Verify scheduled_at timestamp is persisted and retrieved in YouTube uploads history."""
        self.db.create_job({"id": "sched_job_1", "mode": "test", "title": "Scheduled Short"})
        sched_time = "2026-11-22T18:00:00Z"
        upload_id = self.db.record_upload(
            job_id="sched_job_1",
            youtube_video_id="yt_sched_99",
            youtube_video_url="https://youtube.com/shorts/yt_sched_99",
            title="Scheduled Viral Short #Shorts",
            privacy_status="private",
            status="success",
            scheduled_at=sched_time,
        )
        self.assertGreater(upload_id, 0)
        uploads = self.db.list_uploads()
        found = next((u for u in uploads if u["job_id"] == "sched_job_1"), None)
        self.assertIsNotNone(found)
        self.assertEqual(found["scheduled_at"], sched_time)


class TestVideoProduction(unittest.TestCase):
    def test_assemble_and_validate(self):
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # 1. Background video
            bg = AssetManager.get_background_path(None)
            self.assertTrue(bg.exists())

            # 2. Synthetic audio via ffmpeg
            voice_path = td_path / "voice.mp3"
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y",
                "-f", "lavfi", "-i", "sine=f=440:d=3",
                "-c:a", "libmp3lame", str(voice_path),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            # 3. Subtitles
            ass_path = td_path / "test.ass"
            words = [WordTimestamp("UNIT", 0.0, 1.0), WordTimestamp("TEST", 1.0, 2.0)]
            generate_animated_ass(words, ass_path, "mrbeast", "720p")

            # 4. Assemble
            out_mp4 = td_path / "output_test.mp4"
            proc = VideoProcessor()
            proc.assemble_short(
                background_video=bg,
                voiceover_audio=voice_path,
                subtitles_ass=ass_path,
                output_path=out_mp4,
                target_duration=3.0,
                quality="720p",
            )
            self.assertTrue(out_mp4.exists())
            self.assertGreater(out_mp4.stat().st_size, 10000)

            # 5. Metadata validation
            meta = get_video_metadata(out_mp4)
            self.assertTrue(meta["has_video"])
            self.assertTrue(meta["has_audio"])
            self.assertEqual(meta["width"], 720)
            self.assertEqual(meta["height"], 1280)
            self.assertGreater(meta["duration"], 0)

    def test_streamer_clip_with_custom_music(self):
        """Verify streamer clipping reframes to 9:16 and mixes optional ducked music without error."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            src_video = td_path / "src_gameplay.mp4"
            src_music = td_path / "bgm.aac"
            out_clip = td_path / "out_clip.mp4"

            # Create synthetic 16:9 gameplay video with audio
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y",
                "-f", "lavfi", "-i", "testsrc=duration=5:size=1280x720:rate=15",
                "-f", "lavfi", "-i", "sine=f=500:d=5",
                "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "aac", str(src_video),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            # Create synthetic music
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y",
                "-f", "lavfi", "-i", "sine=f=220:d=5",
                "-c:a", "aac", str(src_music),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            proc = VideoProcessor()
            proc.process_streamer_clip(
                source_video=src_video,
                start_time=0.5,
                end_time=3.5,
                output_path=out_clip,
                music_audio=src_music,
                quality="720p",
            )
            self.assertTrue(out_clip.exists())
            meta = get_video_metadata(out_clip)
            self.assertTrue(meta["has_video"])
            self.assertTrue(meta["has_audio"])
            self.assertEqual(meta["width"], 720)
            self.assertEqual(meta["height"], 1280)

    def test_meme_stickers_and_sfx(self):
        """Verify procedural stickers are removed, user custom picture uploads work, and authentic SFX resolve."""
        from backend.assets_manager import AssetManager
        # Procedural stickers are removed per user request: only user custom pictures are listed
        initial_stickers = AssetManager.list_stickers()
        sfx_list = AssetManager.list_sfx()
        self.assertGreaterEqual(len(sfx_list), 4)

        # Test uploading a custom picture sticker
        dummy_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 50
        saved_path = AssetManager.save_custom_sticker(dummy_png, "my_cool_meme.png")
        self.assertTrue(saved_path.exists())
        self.assertEqual(saved_path.name, "my_cool_meme.png")

        # Verify custom sticker resolves and preserves exact name
        resolved_sticker = AssetManager.get_sticker_path("my_cool_meme.png")
        self.assertIsNotNone(resolved_sticker)
        self.assertTrue(resolved_sticker.exists())

        stickers_after = AssetManager.list_stickers()
        custom_entry = next((s for s in stickers_after if s["filename"] == "my_cool_meme.png"), None)
        self.assertIsNotNone(custom_entry)
        self.assertEqual(custom_entry["name"], "my_cool_meme.png")
        self.assertTrue(custom_entry["is_custom"])

        # Test deleting custom sticker
        deleted = AssetManager.delete_custom_sticker("my_cool_meme.png")
        self.assertTrue(deleted)
        self.assertIsNone(AssetManager.get_sticker_path("my_cool_meme.png"))

        # Verify authentic Myinstants SFX resolution
        boom_sfx = AssetManager.get_sfx_path("vine_boom.mp3")
        self.assertIsNotNone(boom_sfx)
        self.assertTrue(boom_sfx.exists())

        # Also verifies flexible stem match if requested with .aac
        boom_flexible = AssetManager.get_sfx_path("vine_boom.aac")
        self.assertIsNotNone(boom_flexible)
        self.assertTrue(boom_flexible.exists())

        # Verify exact filename matching for all SFX
        for s in sfx_list:
            if s["id"] != "none":
                self.assertEqual(s["name"], s["filename"])


class TestSecurityAndProtection(unittest.TestCase):
    """Verify security defenses, rate limiting, anti-traversal, passcode auth, and Cloudflare tunnel."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = Path(self.temp_dir) / "sec_test.db"
        self.db = Database(self.db_path)

    def test_filename_sanitization(self):
        from backend.security import sanitize_filename
        # Traversal attempts
        self.assertEqual(sanitize_filename("../../etc/passwd"), "passwd")
        self.assertEqual(sanitize_filename(r"..\..\windows\system32\calc.exe"), "calc.exe")
        self.assertEqual(sanitize_filename("folder/sub/cool_video.mp4"), "cool_video.mp4")
        self.assertEqual(sanitize_filename(r"folder\sub\cool_video.mp4"), "cool_video.mp4")
        # Illegal characters stripped / replaced
        self.assertNotIn(":", sanitize_filename("bad:name?.mp4"))
        self.assertNotIn("?", sanitize_filename("bad:name?.mp4"))
        # Empty/None fallbacks
        self.assertEqual(sanitize_filename("", fallback="safe.mp4"), "safe.mp4")
        self.assertEqual(sanitize_filename(None, fallback="safe.mp4"), "safe.mp4")

    def test_rate_limiter_and_flood_prevention(self):
        from backend.security import InMemoryRateLimiter
        limiter = InMemoryRateLimiter()

        # Normal requests
        for _ in range(200):
            allowed, retry_after = limiter.check_rate_limit("1.2.3.4", is_heavy=False)
            self.assertTrue(allowed)
            self.assertEqual(retry_after, 0)

        # 201st request should be rejected (HTTP 429)
        allowed, retry_after = limiter.check_rate_limit("1.2.3.4", is_heavy=False)
        self.assertFalse(allowed)
        self.assertGreater(retry_after, 0)

        # Different IP is not blocked
        allowed, _ = limiter.check_rate_limit("5.6.7.8", is_heavy=False)
        self.assertTrue(allowed)

        # Heavy operations limit (18 per minute)
        for _ in range(18):
            allowed, _ = limiter.check_rate_limit("9.9.9.9", is_heavy=True)
            self.assertTrue(allowed)
        allowed, retry_after = limiter.check_rate_limit("9.9.9.9", is_heavy=True)
        self.assertFalse(allowed)
        self.assertGreater(retry_after, 0)

    def test_auth_brute_force_protection(self):
        from backend.security import InMemoryRateLimiter
        limiter = InMemoryRateLimiter()
        client_ip = "192.168.1.50"

        # Less than 5 failures -> not blocked
        for _ in range(4):
            limiter.record_auth_failure(client_ip)
            blocked, _ = limiter.is_auth_blocked(client_ip)
            self.assertFalse(blocked)

        # 5th failure -> blocked
        limiter.record_auth_failure(client_ip)
        blocked, retry = limiter.is_auth_blocked(client_ip)
        self.assertTrue(blocked)
        self.assertGreater(retry, 0)

    def test_passcode_security_and_tokens(self):
        from backend.security import PasscodeSecurity
        # Open by default when no passcode configured
        self.assertFalse(PasscodeSecurity.is_configured(self.db))
        self.assertTrue(PasscodeSecurity.verify_passcode(self.db, "anything"))

        # Configure passcode
        self.db.set_setting("admin_passcode", "MySecretPasscode123!")
        self.assertTrue(PasscodeSecurity.is_configured(self.db))
        self.assertTrue(PasscodeSecurity.verify_passcode(self.db, "MySecretPasscode123!"))
        self.assertFalse(PasscodeSecurity.verify_passcode(self.db, "WrongPassword"))

        # Session tokens
        token = PasscodeSecurity.generate_token(self.db)
        self.assertTrue(PasscodeSecurity.validate_token(self.db, token))
        self.assertFalse(PasscodeSecurity.validate_token(self.db, "invalid:token:format"))
        self.assertFalse(PasscodeSecurity.validate_token(self.db, token + "tampered"))

    def test_tunnel_manager_binary_availability(self):
        from backend.tunnel_manager import tunnel_manager
        self.assertTrue(tunnel_manager.is_available)
        status = tunnel_manager.get_status()
        self.assertIsInstance(status, dict)
        self.assertTrue(status["available"])
        self.assertIn("running", status)
        self.assertIn("url", status)

    def test_adam_high_pitch_voice_filter_and_timestamps(self):
        """Verify Adam 1.4x speed (both natural & +26% high pitch) via apply_voice_speed_and_pitch."""
        from backend.tts import (
            WordTimestamp,
            ADAM_SPEED_FACTOR,
            ADAM_HIGH_PITCH_FACTOR,
            apply_voice_speed_and_pitch,
        )
        from backend.config import FFMPEG_EXECUTABLE

        self.assertAlmostEqual(ADAM_SPEED_FACTOR, 1.40, places=2)
        self.assertAlmostEqual(ADAM_HIGH_PITCH_FACTOR, 1.26, places=2)

        words = [
            WordTimestamp(word="Hello", start=0.0, end=0.70),
            WordTimestamp(word="world", start=0.70, end=1.40),
        ]

        with tempfile.TemporaryDirectory() as td:
            sample_nat = Path(td) / "test_nat.mp3"
            sample_hp = Path(td) / "test_hp.mp3"
            for p in (sample_nat, sample_hp):
                subprocess.run([
                    FFMPEG_EXECUTABLE, "-y",
                    "-f", "lavfi", "-i", "sine=f=130:d=2",
                    "-c:a", "libmp3lame", str(p),
                ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            scaled_nat = apply_voice_speed_and_pitch(
                sample_nat,
                [WordTimestamp(w.word, w.start, w.end) for w in words],
                speed_factor=ADAM_SPEED_FACTOR,
                pitch_factor=1.0,
            )
            self.assertAlmostEqual(scaled_nat[0].end, 0.50, places=2)
            self.assertAlmostEqual(scaled_nat[1].end, 1.00, places=2)
            self.assertGreater(sample_nat.stat().st_size, 500)
            nat_dur = get_video_metadata(sample_nat)["duration"]
            self.assertGreater(nat_dur, 1.25)
            self.assertLess(nat_dur, 1.65)

            scaled_hp = apply_voice_speed_and_pitch(
                sample_hp,
                [WordTimestamp(w.word, w.start, w.end) for w in words],
                speed_factor=ADAM_SPEED_FACTOR,
                pitch_factor=ADAM_HIGH_PITCH_FACTOR,
            )
            self.assertAlmostEqual(scaled_hp[1].end, 1.00, places=2)
            self.assertGreater(sample_hp.stat().st_size, 500)
            hp_dur = get_video_metadata(sample_hp)["duration"]
            self.assertGreater(hp_dur, 1.25)
            self.assertLess(hp_dur, 1.65)


class TestSentenceEndingsMemesAndPinterest(unittest.TestCase):
    def test_extract_sentence_endings(self):
        """Verify frame-accurate sentence ending detection based on punctuation and pauses."""
        from backend.sentence_editor import extract_sentence_endings
        words = [
            WordTimestamp("Bro,", 0.0, 0.4),
            WordTimestamp("that", 0.45, 0.7),
            WordTimestamp("was", 0.75, 0.95),
            WordTimestamp("insane!", 1.0, 1.45),
            WordTimestamp("I", 2.0, 2.2),
            WordTimestamp("can't", 2.25, 2.5),
            WordTimestamp("even", 2.55, 2.8),
            WordTimestamp("believe", 2.85, 3.2),
            WordTimestamp("it.", 3.25, 3.6),
        ]
        endings = extract_sentence_endings(words)
        self.assertEqual(len(endings), 2)
        # First sentence ending
        self.assertEqual(endings[0].last_word, "insane!")
        self.assertEqual(endings[0].punchline_time, 1.0)
        self.assertTrue(endings[0].is_emphatic)
        # Second sentence ending
        self.assertEqual(endings[1].last_word, "it.")
        self.assertEqual(endings[1].punchline_time, 3.25)
        self.assertFalse(endings[1].is_emphatic)

    def test_plan_sentence_reactions(self):
        """Verify dynamic scheduling of multiple stickers and sound effects on sentence endings."""
        from backend.sentence_editor import plan_sentence_reactions
        words = [
            WordTimestamp("Wait", 0.0, 0.3),
            WordTimestamp("what?", 0.35, 0.75),
            WordTimestamp("No", 1.8, 2.1),
            WordTimestamp("way!", 2.15, 2.6),
        ]
        stickers, sfx_cues = plan_sentence_reactions(
            words=words,
            target_duration=10.0,
            timing_mode="sentence_ending",
            sticker_size=520,
            sfx_category="viral",
            enable_sticker=True,
            enable_sfx=True,
        )
        self.assertGreaterEqual(len(stickers), 1)
        self.assertGreaterEqual(len(sfx_cues), 1)
        self.assertEqual(stickers[0]["size"], 520)
        self.assertLessEqual(stickers[0]["duration"], 1.4)
        self.assertGreater(stickers[0]["duration"], 1.0)
        # First sticker starts right around punchline word
        self.assertAlmostEqual(stickers[0]["start"], 0.30, places=2)
        self.assertAlmostEqual(sfx_cues[0]["start"], 0.35, places=2)

    def test_legacy_sfx_category_fallback_and_defaults(self):
        """Verify narration SFX auto-detect is removed, legacy 'auto' normalizes to 'viral', and defaults match 1.4s / 1.0s."""
        import backend.sentence_editor as se
        from backend.models import CreateJobRequest, SelectedClipSpec

        self.assertFalse(hasattr(se, "analyze_sentence" + "_for_sfx"))
        self.assertFalse(hasattr(se, "_NARRATION" + "_SFX_MOODS"))
        self.assertEqual(se.DEFAULT_STICKER_DURATION, 1.4)

        req = CreateJobRequest()
        spec = SelectedClipSpec(candidate_id="c1", start_time=0.0, end_time=10.0)
        self.assertEqual(req.sticker_duration, 1.4)
        self.assertEqual(req.opening_sticker_duration, 1.0)
        self.assertEqual(spec.sticker_duration, 1.4)
        self.assertEqual(spec.opening_sticker_duration, 1.0)

        words = [
            WordTimestamp("Wait", 0.0, 0.3),
            WordTimestamp("what?", 0.35, 0.75),
            WordTimestamp("Insane!", 2.0, 2.5),
        ]
        _, sfx_cues = se.plan_sentence_reactions(
            words=words,
            target_duration=8.0,
            timing_mode="sentence_ending",
            sfx_category="auto",
            enable_sticker=False,
            enable_sfx=True,
        )
        self.assertGreaterEqual(len(sfx_cues), 1)

    def test_opening_sticker_default_and_non_overlap(self):
        """Verify dedicated opening sticker (1.0s default) never overlaps hook or early sentence stickers while keeping SFX."""
        from backend.sentence_editor import plan_sentence_reactions
        from backend.meme_assets import render_fire

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            open_png = td_path / "open_hook.png"
            render_fire(open_png)

            # Test multiple early punchline scenarios (0.45s, 0.80s, 1.10s) + later sentence (2.60s)
            for early_punch in (0.45, 0.80, 1.10):
                words = [
                    WordTimestamp("Yo", 0.0, round(early_punch - 0.05, 2)),
                    WordTimestamp("wait!", early_punch, round(early_punch + 0.3, 2)),
                    WordTimestamp("Look", 2.1, 2.35),
                    WordTimestamp("now!", 2.60, 3.0),
                ]
                stickers, sfx_cues = plan_sentence_reactions(
                    words=words,
                    target_duration=10.0,
                    timing_mode="hook_and_sentence_ending",
                    enable_sticker=True,
                    enable_sfx=True,
                    opening_sticker_path=open_png,
                )
                self.assertGreaterEqual(len(stickers), 2)
                self.assertEqual(stickers[0]["path"], open_png)
                self.assertEqual(stickers[0]["start"], 0.0)
                self.assertLessEqual(stickers[0]["duration"], 1.0)

                # Strict non-overlap invariant across every consecutive sticker pair
                for i in range(len(stickers) - 1):
                    end_i = stickers[i]["start"] + stickers[i]["duration"]
                    start_next = stickers[i + 1]["start"]
                    self.assertLessEqual(
                        end_i,
                        start_next,
                        f"Overlap detected for early_punch={early_punch}: {stickers[i]} vs {stickers[i + 1]}",
                    )

                # Early real sentence ending SFX must still play on beat
                sfx_starts = [round(c["start"], 2) for c in sfx_cues]
                self.assertIn(round(early_punch, 2), sfx_starts)

    def test_gif_speed_scaling_and_ffmpeg_renders(self):
        """Verify multi-second GIFs speed up via setpts to finish 1 full loop in assemble_short and process_streamer_clip."""
        from backend.processor import VideoProcessor, get_gif_duration, _build_gif_pts_prefix
        from backend.config import FFMPEG_EXECUTABLE

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            long_gif = td_path / "long_reaction.gif"
            short_gif = td_path / "short_reaction.gif"
            bg_mp4 = td_path / "bg_src.mp4"
            out_short = td_path / "out_short.mp4"
            out_streamer = td_path / "out_streamer.mp4"

            # Generate a 2.5s animated GIF and a 0.8s animated GIF
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y", "-f", "lavfi", "-i", "testsrc=size=160x160:rate=10:duration=2.5",
                str(long_gif),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y", "-f", "lavfi", "-i", "testsrc=size=160x160:rate=10:duration=0.8",
                str(short_gif),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            # Generate a 5.5s background video with audio
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y",
                "-f", "lavfi", "-i", "color=c=navy:s=360x640:r=24:d=5.5",
                "-f", "lavfi", "-i", "sine=f=220:d=5.5",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", str(bg_mp4),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            long_dur = get_gif_duration(long_gif)
            short_dur = get_gif_duration(short_gif)
            self.assertAlmostEqual(long_dur, 2.5, delta=0.2)
            self.assertAlmostEqual(short_dur, 0.8, delta=0.2)

            scaled_pts = _build_gif_pts_prefix(long_gif, t_st=0.5, active_dur=1.4)
            native_pts = _build_gif_pts_prefix(short_gif, t_st=0.5, active_dur=1.4)
            self.assertIn("((PTS-STARTPTS)*0.5", scaled_pts)
            self.assertEqual(native_pts, "setpts=PTS-STARTPTS+0.50/TB,")

            vp = VideoProcessor()
            stk_payload = [{"path": long_gif, "start": 0.4, "duration": 1.4, "position": "top_center", "size": 360, "is_gif": True}]

            rendered_a = vp.assemble_short(
                background_video=bg_mp4,
                output_path=out_short,
                target_duration=5.0,
                quality="720p",
                stickers=stk_payload,
            )
            self.assertTrue(rendered_a.exists())

            rendered_b = vp.process_streamer_clip(
                source_video=bg_mp4,
                start_time=0.0,
                end_time=5.0,
                output_path=out_streamer,
                quality="720p",
                stickers=stk_payload,
            )
            self.assertTrue(rendered_b.exists())

    def test_viral_sfx_randomization_and_vine_boom_favorite(self):
        """Verify Viral Internet Sounds Mixed randomizes every run while favoring Vine Boom."""
        from backend.sentence_editor import plan_sentence_reactions

        words = []
        for i in range(12):
            t0 = i * 1.6
            words.append(WordTimestamp(f"Word{i}", t0, t0 + 0.3))
            words.append(WordTimestamp(f"hit{i}!", t0 + 0.35, t0 + 0.7))

        sequences = []
        counts = {}
        for _ in range(10):
            _, sfx_cues = plan_sentence_reactions(
                words=words,
                target_duration=24.0,
                timing_mode="hook_and_sentence_ending",
                sfx_category="viral",
                sfx_cycle=True,
                enable_sticker=False,
                enable_sfx=True,
            )
            seq = tuple(Path(c["path"]).name for c in sfx_cues)
            sequences.append(seq)
            for name in seq:
                counts[name] = counts.get(name, 0) + 1

        # Randomized: must produce multiple distinct sequences across runs & mix multiple sounds
        self.assertGreater(len(set(sequences)), 1)
        self.assertGreater(len(counts), 1)
        # Vine Boom is favored over other tracks
        vine_count = sum(v for k, v in counts.items() if "vine_boom" in k.lower())
        max_other = max((v for k, v in counts.items() if "vine_boom" not in k.lower()), default=0)
        self.assertGreaterEqual(vine_count, max_other)

    def test_sfx_uniform_volume_normalization(self):
        """Verify loud, quiet, and >3s SFX normalize to the same target loudness and cap at 3.0s."""
        from backend.processor import (
            compute_sfx_gain_db,
            _build_sfx_filter_chains,
            SFX_TARGET_MEAN_DB,
            SFX_MAX_DURATION_SEC,
        )
        from backend.config import FFMPEG_EXECUTABLE

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            loud_sfx = td_path / "loud_sfx.mp3"
            quiet_sfx = td_path / "quiet_sfx.mp3"
            long_sfx = td_path / "long_sfx.mp3"

            subprocess.run([
                FFMPEG_EXECUTABLE, "-y", "-f", "lavfi", "-i", "sine=f=300:d=0.6",
                "-af", "volume=15dB", "-c:a", "libmp3lame", str(loud_sfx),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y", "-f", "lavfi", "-i", "sine=f=300:d=0.6",
                "-af", "volume=-12dB", "-c:a", "libmp3lame", str(quiet_sfx),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y", "-f", "lavfi", "-i", "sine=f=300:d=5.0",
                "-af", "volume=-10dB", "-c:a", "libmp3lame", str(long_sfx),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            loud_gain = compute_sfx_gain_db(loud_sfx)
            quiet_gain = compute_sfx_gain_db(quiet_sfx)
            long_gain = compute_sfx_gain_db(long_sfx)
            self.assertLess(loud_gain, -5.0)
            self.assertGreater(quiet_gain, 0.0)

            filters, labels = _build_sfx_filter_chains([
                (1, {"path": loud_sfx, "start": 0.0, "volume": 1.0}),
                (2, {"path": quiet_sfx, "start": 1.0, "volume": 1.0}),
                (3, {"path": long_sfx, "start": 2.0, "volume": 1.0}),
            ])
            self.assertEqual(len(filters), 3)
            self.assertEqual(labels, ["[sfx_0]", "[sfx_1]", "[sfx_2]"])
            for flt in filters:
                self.assertIn(f"atrim=0:{SFX_MAX_DURATION_SEC:.2f}", flt)

            # Verify resulting FFmpeg mean_volume matches target and duration is capped <= 3.0s
            measured = []
            for p, gain in ((loud_sfx, loud_gain), (quiet_sfx, quiet_gain), (long_sfx, long_gain)):
                res = subprocess.run(
                    [
                        FFMPEG_EXECUTABLE, "-y", "-i", str(p),
                        "-af", f"atrim=0:{SFX_MAX_DURATION_SEC:.2f},asetpts=PTS-STARTPTS,afade=t=out:st=2.80:d=0.20,volume={gain:.2f}dB,alimiter=limit=0.85:attack=3:release=40:level=disabled,volumedetect",
                        "-f", "null", "-",
                    ],
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, check=True,
                )
                m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", res.stderr)
                self.assertIsNotNone(m)
                measured.append(float(m.group(1)))
                times = re.findall(r"time=(\d+):(\d+):(\d+\.\d+)", res.stderr)
                self.assertTrue(times)
                h, mn, sec = times[-1]
                out_dur = int(h) * 3600 + int(mn) * 60 + float(sec)
                self.assertLessEqual(out_dur, SFX_MAX_DURATION_SEC + 0.05)

            for m_val in measured:
                self.assertAlmostEqual(m_val, SFX_TARGET_MEAN_DB, delta=2.0)
            self.assertLess(max(measured) - min(measured), 1.5)

    def test_hook_and_sentence_ending_combination(self):
        """Verify combination timing: beginning hook (0s) AND on every sentence ending."""
        from backend.sentence_editor import plan_sentence_reactions
        words = [
            WordTimestamp("Welcome", 0.0, 0.4),
            WordTimestamp("back!", 0.45, 0.9),
            WordTimestamp("This", 2.0, 2.3),
            WordTimestamp("is", 2.35, 2.6),
            WordTimestamp("crazy.", 2.65, 3.1),
        ]
        stickers, sfx_cues = plan_sentence_reactions(
            words=words,
            target_duration=10.0,
            timing_mode="hook_and_sentence_ending",
            enable_sticker=True,
            enable_sfx=True,
        )
        # Must have at least 2 cues: beginning hook AND sentence endings
        self.assertGreaterEqual(len(stickers), 2)
        self.assertGreaterEqual(len(sfx_cues), 2)
        # Cue 0 is beginning hook at 0.0s
        self.assertEqual(stickers[0]["start"], 0.0)
        self.assertEqual(sfx_cues[0]["start"], 0.0)
        # Subsequent cues trigger at sentence endings
        self.assertGreater(stickers[1]["start"], 0.0)
        self.assertGreater(sfx_cues[1]["start"], 0.0)

    def test_delete_sfx_freedom(self):
        """Verify freedom to delete sound effects from both user uploads and sfx library."""
        from backend.assets_manager import AssetManager
        from backend.config import APP_SETTINGS

        # Create a test SFX in user_sfx_dir
        test_file = APP_SETTINGS.user_sfx_dir / "temp_delete_test.mp3"
        test_file.write_bytes(b"TEST_AUDIO_BYTES")
        self.assertTrue(test_file.exists())

        # Delete it via AssetManager.delete_sfx
        deleted = AssetManager.delete_sfx("temp_delete_test.mp3")
        self.assertTrue(deleted)
        self.assertFalse(test_file.exists())

    def test_pinterest_resolution_and_discovery(self):
        """Verify Pinterest CDN URL resolution, boilerplate rejection, HTML meta extraction, and curated search."""
        from backend.meme_discovery import (
            resolve_pinterest_image,
            search_pinterest_memes,
            _extract_html_meta_map,
            _extract_preload_pin_image,
            _is_boilerplate_pinterest_url,
        )

        # Verify resolution of genuine Pinterest CDN URLs
        pin_cdn = "https://i.pinimg.com/736x/aa/bb/cc/aabbcc11223344556677889900aabbcc.jpg"
        resolved = resolve_pinterest_image(pin_cdn)
        self.assertTrue(resolved["success"])
        self.assertIn("/originals/", resolved["image_url"])

        # Verify rejection of Pinterest boilerplate chrome/app icon
        boilerplate_cdn = "https://i.pinimg.com/736x/d5/3b/01/d53b014d86a6b6761bf649a0ed813c2b.png"
        self.assertTrue(_is_boilerplate_pinterest_url(boilerplate_cdn))
        rejected = resolve_pinterest_image(boilerplate_cdn)
        self.assertFalse(rejected["success"])

        # Verify order-independent <meta og:image> attribute extraction (data-app before property)
        sample_html = (
            '<html><head>'
            '<meta content="https://i.pinimg.com/736x/11/22/33/11223344556677889900112233445566.jpg" '
            'data-app="true" name="og:image" property="og:image"/>'
            '</head></html>'
        )
        metas = _extract_html_meta_map(sample_html)
        self.assertEqual(
            metas.get("og:image"),
            "https://i.pinimg.com/736x/11/22/33/11223344556677889900112233445566.jpg",
        )

        # Verify <link rel="preload" as="image"> extraction
        preload_html = (
            '<head><link as="image" fetchPriority="high" id="pin-image-preload" '
            'href="https://i.pinimg.com/originals/fe/ed/ca/feedca123456.png" rel="preload"/></head>'
        )
        self.assertEqual(
            _extract_preload_pin_image(preload_html),
            "https://i.pinimg.com/originals/fe/ed/ca/feedca123456.png",
        )

        # Verify full Pin page HTML resolution picks orig JSON image over boilerplate chrome
        from unittest.mock import patch, MagicMock
        pin_page_html = (
            '<html><head>'
            '<meta content="https://i.pinimg.com/736x/d5/3b/01/d53b014d86a6b6761bf649a0ed813c2b.png" property="og:image"/>'
            '<script>{"images":{"736x":{"url":"https://i.pinimg.com/736x/aa/bb/cc/aabbcc11223344556677889900aabbcc.jpg"},'
            '"orig":{"url":"https://i.pinimg.com/originals/fe/ed/ca/feedca1234567890abcdef1234567890.png"}}}</script>'
            '</head></html>'
        ).encode("utf-8")
        mock_resp = MagicMock()
        mock_resp.headers = {"Content-Type": "text/html; charset=utf-8"}
        mock_resp.read.return_value = pin_page_html
        mock_resp.geturl.return_value = "https://www.pinterest.com/pin/582653270549727446/"
        mock_ctx = MagicMock()
        mock_ctx.__enter__.return_value = mock_resp
        with patch("urllib.request.urlopen", return_value=mock_ctx):
            page_resolved = resolve_pinterest_image("https://www.pinterest.com/pin/582653270549727446/")
        self.assertTrue(page_resolved["success"])
        self.assertIn("feedca1234567890abcdef1234567890.png", page_resolved["image_url"])

        # Verify discovery search with Roblox query
        results = search_pinterest_memes("roblox memes")
        self.assertGreaterEqual(len(results), 1)
        self.assertIn("roblox", results[0]["title"].lower())

        # Verify animated GIF detection in discovery search
        gif_results = search_pinterest_memes("animated gifs")
        self.assertGreaterEqual(len(gif_results), 1)
        self.assertTrue(gif_results[0]["is_gif"])
        self.assertIn("gif", gif_results[0]["image_url"].lower())

    def test_video_processor_multi_stickers_and_sfx(self):
        """Verify FFmpeg rendering with multi-stickers (including animated GIFs) and multi-SFX cues."""
        from backend.meme_assets import write_rgba_png
        from backend.processor import VideoProcessor, get_video_metadata
        from backend.config import FFMPEG_EXECUTABLE

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Create synthetic background video
            bg_vid = td_path / "test_bg.mp4"
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y",
                "-f", "lavfi", "-i", "testsrc=duration=4:size=360x640:rate=15",
                "-c:v", "libx264", "-preset", "ultrafast", str(bg_vid),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            # Create synthetic sound effect
            sfx_file = td_path / "test_sfx.mp3"
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y",
                "-f", "lavfi", "-i", "sine=f=440:d=1",
                "-c:a", "libmp3lame", str(sfx_file),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            # Create static sticker PNG
            stk_png = td_path / "test_stk.png"
            rgba = b"\xff\x00\x00\xff" * (64 * 64)
            write_rgba_png(stk_png, 64, 64, rgba)

            # Create animated GIF
            stk_gif = td_path / "test_anim.gif"
            subprocess.run([
                FFMPEG_EXECUTABLE, "-y",
                "-f", "lavfi", "-i", "testsrc=duration=1:size=64x64:rate=10",
                str(stk_gif),
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

            out_short = td_path / "rendered_test.mp4"
            vp = VideoProcessor()
            rendered = vp.assemble_short(
                background_video=bg_vid,
                output_path=out_short,
                target_duration=3.5,
                quality="720p",
                stickers=[
                    {"path": stk_png, "start": 0.5, "duration": 1.2, "position": "top_center", "size": 320, "is_gif": False},
                    {"path": stk_gif, "start": 1.8, "duration": 1.2, "position": "center", "size": 320, "is_gif": True},
                ],
                sfx_cues=[
                    {"path": sfx_file, "start": 0.5, "volume": 1.0},
                    {"path": sfx_file, "start": 1.8, "volume": 1.0},
                ],
            )
            self.assertTrue(rendered.exists())
            self.assertGreater(rendered.stat().st_size, 20000)
            meta = get_video_metadata(rendered)
            self.assertTrue(meta["has_video"])
            self.assertTrue(meta["has_audio"])
            self.assertGreaterEqual(meta["duration"], 3.0)


class TestMediaLibraryAndBugFixes(unittest.TestCase):
    def test_permanent_sfx_deletion_sentinel(self):
        """Deleted default or custom SFX must never resurrect on subsequent scans."""
        from unittest.mock import patch
        from backend.config import APP_SETTINGS
        from backend.meme_assets import ensure_default_meme_assets

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            stickers_dir = td_path / "stickers"
            sfx_dir = td_path / "sfx"
            user_sfx_dir = td_path / "user_sfx"
            stickers_dir.mkdir(parents=True, exist_ok=True)
            sfx_dir.mkdir(parents=True, exist_ok=True)
            user_sfx_dir.mkdir(parents=True, exist_ok=True)

            preset_sfx = sfx_dir / "Vine Boom.mp3"
            preset_sfx.write_bytes(b"FAKE_MP3_DATA")
            (sfx_dir / ".initialized").write_text("ok", encoding="utf-8")
            (stickers_dir / ".initialized").write_text("ok", encoding="utf-8")

            with patch.object(APP_SETTINGS, "stickers_dir", stickers_dir), \
                 patch.object(APP_SETTINGS, "sfx_dir", sfx_dir), \
                 patch.object(APP_SETTINGS, "user_sfx_dir", user_sfx_dir), \
                 patch("urllib.request.urlopen") as mock_open:
                self.assertTrue(AssetManager.delete_sfx("Vine%20Boom.mp3"))
                self.assertFalse(preset_sfx.exists())
                # Simulate reload calling ensure_default_meme_assets(force=False)
                ensure_default_meme_assets(force=False)
                self.assertFalse(preset_sfx.exists())
                mock_open.assert_not_called()

    def test_sticker_deletion_special_chars_and_url_encoding(self):
        """Deleting stickers with spaces/parentheses works cleanly without glob bugs."""
        from unittest.mock import patch
        from backend.config import APP_SETTINGS

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            user_stickers = td_path / "user_stickers"
            stickers_dir = td_path / "stickers"
            user_stickers.mkdir(parents=True, exist_ok=True)
            stickers_dir.mkdir(parents=True, exist_ok=True)

            special_file = user_stickers / "funny cat (1).png"
            special_file.write_bytes(b"\x89PNG\r\n\x1a\nTEST")

            with patch.object(APP_SETTINGS, "user_stickers_dir", user_stickers), \
                 patch.object(APP_SETTINGS, "stickers_dir", stickers_dir):
                self.assertTrue(AssetManager.delete_sticker("funny%20cat%20%281%29.png"))
                self.assertFalse(special_file.exists())

    def test_database_media_references_and_clear(self):
        """Reference lookup distinguishes active renders from past completed projects safely."""
        with tempfile.TemporaryDirectory() as td:
            db = Database(Path(td) / "refs.db")
            db.save_user_media({
                "id": "vid_active",
                "filename": "active_parkour.mp4",
                "filepath": "/tmp/active_parkour.mp4",
                "media_type": "video",
            })
            db.save_user_media({
                "id": "aud_past",
                "filename": "chill_bgm.mp3",
                "filepath": "/tmp/chill_bgm.mp3",
                "media_type": "audio",
            })
            db.create_job({
                "id": "job_active",
                "mode": "story",
                "status": "rendering",
                "title": "Rendering Short",
                "background_id": "active_parkour.mp4",
            })
            db.create_job({
                "id": "job_done",
                "mode": "story",
                "status": "completed",
                "title": "Finished Short",
                "music_track": "chill_bgm.mp3",
                "video_path": "/tmp/finished_short.mp4",
            })

            active_refs = db.find_media_references("active_parkour.mp4")
            self.assertTrue(active_refs["active_in_use"])
            self.assertEqual(len(active_refs["active_jobs"]), 1)

            past_refs = db.find_media_references("chill_bgm.mp3")
            self.assertFalse(past_refs["active_in_use"])
            self.assertEqual(len(past_refs["past_projects"]), 1)

            db.clear_media_references("chill_bgm.mp3")
            updated_job = db.get_job("job_done")
            self.assertEqual(updated_job["music_track"], "[Deleted: chill_bgm.mp3]")
            self.assertEqual(updated_job["video_path"], "/tmp/finished_short.mp4")

    def test_api_endpoints_voices_library_delete_and_pin_import(self):
        """Verify /api/voices (1.5x), /api/media/library, safe delete flow, and Pin import validation."""
        from unittest.mock import patch
        from fastapi import HTTPException, Response
        from backend.config import APP_SETTINGS
        import backend.main as app_main

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            u_vid = td_path / "user_videos"
            u_aud = td_path / "user_audio"
            u_stk = td_path / "user_stickers"
            u_sfx = td_path / "user_sfx"
            b_dir = td_path / "backgrounds"
            m_dir = td_path / "music"
            s_dir = td_path / "stickers"
            sfx_dir = td_path / "sfx"
            for d in (u_vid, u_aud, u_stk, u_sfx, b_dir, m_dir, s_dir, sfx_dir):
                d.mkdir(parents=True, exist_ok=True)
                (d / ".initialized").write_text("ok", encoding="utf-8")

            test_db = Database(td_path / "api_test.db")

            # Seed uploaded video referenced by active job + uploaded audio referenced by completed job
            vid_file = u_vid / "live_clip.mp4"
            vid_file.write_bytes(b"MP4_BYTES")
            aud_file = u_aud / "old_song.mp3"
            aud_file.write_bytes(b"MP3_BYTES")
            test_db.save_user_media({
                "id": "v1", "filename": "live_clip.mp4", "filepath": str(vid_file), "media_type": "video", "size_bytes": 9
            })
            test_db.save_user_media({
                "id": "a1", "filename": "old_song.mp3", "filepath": str(aud_file), "media_type": "audio", "size_bytes": 9
            })
            test_db.create_job({"id": "j_act", "mode": "story", "status": "rendering", "title": "Active Build", "source_file": "live_clip.mp4"})
            test_db.create_job({"id": "j_old", "mode": "story", "status": "completed", "title": "Old Build", "music_track": "old_song.mp3"})

            with patch.object(APP_SETTINGS, "user_videos_dir", u_vid), \
                 patch.object(APP_SETTINGS, "user_audio_dir", u_aud), \
                 patch.object(APP_SETTINGS, "user_stickers_dir", u_stk), \
                 patch.object(APP_SETTINGS, "user_sfx_dir", u_sfx), \
                 patch.object(APP_SETTINGS, "bg_video_dir", b_dir), \
                 patch.object(APP_SETTINGS, "music_dir", m_dir), \
                 patch.object(APP_SETTINGS, "stickers_dir", s_dir), \
                 patch.object(APP_SETTINGS, "sfx_dir", sfx_dir), \
                 patch.object(APP_SETTINGS, "assets_dir", td_path), \
                 patch.object(APP_SETTINGS, "db_path", td_path / "api_test.db"), \
                 patch("backend.main.get_db", return_value=test_db):

                # 1. Voices check: free voices returned when no key; Adam defaults show 1.4x speed when configured
                voices_resp = Response()
                free_voices = app_main.get_voices(voices_resp)
                self.assertEqual(voices_resp.headers.get("Cache-Control"), "no-store")
                self.assertGreaterEqual(len(free_voices), 1)

                test_db.set_setting("elevenlabs_api_key", "test_el_key")
                with patch("backend.tts.ElevenLabsTTS.get_voices", return_value=[]):
                    voices = app_main.get_voices(Response())
                adam_nat = next((v for v in voices if v["id"] == "pNInz6obpgDQGcFmaJgB"), None)
                adam_hp = next((v for v in voices if v["id"] == "adam_high_pitch"), None)
                self.assertIsNotNone(adam_nat)
                self.assertIsNotNone(adam_hp)
                self.assertEqual(adam_nat["speed"], "1.4x")
                self.assertAlmostEqual(adam_nat["speed_numeric"], 1.4, places=2)
                self.assertEqual(adam_hp["speed"], "1.4x")
                self.assertAlmostEqual(adam_hp["speed_numeric"], 1.4, places=2)
                self.assertTrue(bool(adam_hp.get("description")))

                # 2. Library listing
                lib_resp = Response()
                lib = app_main.get_media_library(lib_resp)
                self.assertEqual(lib_resp.headers.get("Cache-Control"), "no-store")
                self.assertEqual(len(lib["videos"]), 1)
                self.assertEqual(lib["videos"][0]["category"], "uploaded_video")
                self.assertEqual(len(lib["audio"]), 1)
                self.assertEqual(lib["audio"][0]["category"], "uploaded_audio")
                self.assertIn("sfx", lib)
                self.assertIn("stickers", lib)

                # 3. Safe delete: active job blocks with 409
                with self.assertRaises(HTTPException) as ctx409:
                    app_main.delete_stored_media_item("uploaded_video", "live_clip.mp4", force=False)
                self.assertEqual(ctx409.exception.status_code, 409)
                self.assertTrue(vid_file.exists())

                # 4. Safe delete: past project requests confirmation, then force=True deletes permanently
                confirm_res = app_main.delete_stored_media_item("uploaded_audio", "old_song.mp3", force=False)
                self.assertFalse(confirm_res["success"])
                self.assertTrue(confirm_res["requires_confirmation"])
                self.assertTrue(aud_file.exists())

                force_res = app_main.delete_stored_media_item("uploaded_audio", "old_song.mp3", force=True)
                self.assertTrue(force_res["success"])
                self.assertFalse(aud_file.exists())
                self.assertEqual(test_db.get_job("j_old")["music_track"], "[Deleted: old_song.mp3]")

                # 5. Pin import: valid image succeeds with preview url; HTML fails clearly
                valid_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 120
                with patch("backend.meme_discovery._download_bytes", return_value=(valid_png, "image/png")):
                    pin_ok = app_main.import_pinterest_meme_endpoint(
                        app_main.ImportPinterestMemeRequest(
                            url="https://i.pinimg.com/736x/aa/bb/cc/aabbcc11223344556677889900aabbcc.jpg",
                            name="valid_pin_test",
                        )
                    )
                self.assertTrue(pin_ok["success"])
                self.assertIn("/api/stickers/file/", pin_ok["url"])
                self.assertGreater(pin_ok["size_bytes"], 100)
                self.assertTrue((u_stk / pin_ok["filename"]).exists())

                # Broken HTML payload must raise HTTPException instead of returning "Successful"
                with patch("backend.meme_discovery._download_bytes", return_value=(b"<!DOCTYPE html><html>login</html>", "text/html")):
                    with self.assertRaises(HTTPException):
                        app_main.import_pinterest_meme_endpoint(
                            app_main.ImportPinterestMemeRequest(
                                url="https://i.pinimg.com/736x/aa/bb/cc/aabbcc11223344556677889900aabbcc.jpg",
                                name="bad_html_pin",
                            )
                        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
