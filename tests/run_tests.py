"""
Standalone test runner using Python's standard library (unittest).
Runs with zero external test dependencies.
"""

import sys
import unittest
import tempfile
import subprocess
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
        self.assertLessEqual(len(meta["title"]), 70)
        self.assertIn("#shorts", meta["description"].lower())
        self.assertIn("Museum Archives", meta["description"])
        self.assertIsInstance(meta["hashtags"], list)
        self.assertGreaterEqual(len(meta["hashtags"]), 3)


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
