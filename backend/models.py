"""
ClipForge API Request & Response Models.

Defines schemas for:
- Video generation requests across all three content modes
- Settings configuration and credential management
- YouTube publishing and authorization
- WebSocket real-time progress events
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class CreateJobRequest(BaseModel):
    """Payload to trigger video generation in the Shorts automation pipeline."""

    mode: str = Field(
        default="parkour",
        description="One of: 'streamer', 'parkour', 'reddit', 'test'.",
    )
    # Media sources (User controlled)
    source_url: Optional[str] = Field(default="", description="YouTube URL to clip or source.")
    source_file: Optional[str] = Field(default="", description="Path or filename of user-uploaded source video.")
    license_confirmed: bool = Field(
        default=False,
        description="User affirmation of copyright permission or fair use.",
    )
    manual_start: Optional[float] = Field(default=None, ge=0.0)
    manual_end: Optional[float] = Field(default=None, ge=0.0)

    # Mode B & C
    topic: Optional[str] = Field(default="", description="Topic, theme, or story hook.")
    subreddit: Optional[str] = Field(default="AskReddit", description="Target subreddit for story generation.")

    # Shared parameters
    target_duration: int = Field(default=30, description="Video duration in seconds (15-60).")
    voice_id: str = Field(default="en-US-ChristopherNeural", description="AI voice identifier.")
    caption_style: str = Field(default="mrbeast", description="Caption preset: mrbeast, bold_white, cyberpunk, boxed.")
    reframe_style: str = Field(default="crop_fill", description="16:9 to 9:16 reframing: 'crop_fill' (Edge-to-edge 9:16) or 'smart_blur' (Cinematic Backdrop)")
    background_id: Optional[str] = Field(default=None, description="Background video filename or user upload path.")
    music_track: Optional[str] = Field(default="none", description="Background music filename, user upload, or 'none'.")
    music_volume: float = Field(default=0.60, description="Background audio volume (0.0 to 1.0).")
    privacy_status: str = Field(default="private", description="YouTube upload privacy: private, unlisted, public.")
    auto_publish: bool = Field(default=False, description="Automatically upload to YouTube once rendered.")
    publish_at: Optional[str] = Field(default=None, description="ISO 8601 UTC timestamp for scheduled YouTube release.")

    # Meme Stickers & Sound Effects (Reactions)
    enable_sticker: bool = Field(default=False, description="Enable meme sticker overlay.")
    sticker_id: Optional[str] = Field(default=None, description="Meme sticker identifier or custom picture filename.")
    sticker_timing: str = Field(default="hook_and_sentence_ending", description="One of: 'hook_and_sentence_ending', 'sentence_ending', 'hook_and_sentence_ending_alt', 'sentence_ending_alt', 'punchlines_only', 'beginning', 'first_5s', 'custom'.")
    sticker_cycle: bool = Field(default=True, description="Cycle through different meme stickers throughout video.")
    sticker_start: float = Field(default=0.0, description="Start time in seconds for sticker.")
    sticker_duration: float = Field(default=1.4, description="Display duration in seconds for sticker.")
    sticker_position: str = Field(default="top_center", description="'top_center', 'center', 'top_right', 'bottom_right', 'top_left'.")
    sticker_size: int = Field(default=480, description="Sticker display size in pixels (360-560).")
    enable_opening_sticker: bool = Field(default=False, description="Enable dedicated opening sticker at 0.0s.")
    opening_sticker_id: Optional[str] = Field(default=None, description="Opening sticker filename or one-time temp filename.")
    opening_sticker_one_time: bool = Field(default=False, description="Delete opening sticker after this job finishes.")
    opening_sticker_duration: float = Field(default=1.0, description="Display duration in seconds for opening sticker.")
    opening_sticker_position: str = Field(default="top_center", description="Opening sticker screen placement.")
    enable_sfx: bool = Field(default=True, description="Enable sound effect cues.")
    sfx_id: Optional[str] = Field(default="vine_boom.mp3", description="Accompanying sound effect or 'none'.")
    sfx_category: str = Field(default="viral", description="SFX category: 'comedic', 'dramatic', 'cartoon', 'reactions', 'viral', 'all'.")
    sfx_cycle: bool = Field(default=True, description="Cycle through different SFX cues at sentence endings.")
    sfx_volume: float = Field(default=1.0, description="Sound effect volume level.")

    @field_validator("mode")
    @classmethod
    def validate_mode(cls, v: str) -> str:
        valid_modes = {"streamer", "parkour", "reddit", "test"}
        if v not in valid_modes:
            raise ValueError(f"Mode must be one of {valid_modes}, got '{v}'")
        return v

    @field_validator("privacy_status")
    @classmethod
    def validate_privacy(cls, v: str) -> str:
        valid_privacy = {"private", "unlisted", "public"}
        if v not in valid_privacy:
            raise ValueError(f"privacy_status must be one of {valid_privacy}, got '{v}'")
        return v


class InspectUrlRequest(BaseModel):
    """Inspect YouTube or media URL for metadata and validity."""
    url: str


class AnalyzeVODRequest(BaseModel):
    """Request to analyze full VOD for entertaining clips."""
    source_type: str = Field(default="upload", description="'upload' or 'url'")
    source: str = Field(..., description="File path/filename or YouTube URL")
    target_clip_duration: int = Field(default=30, ge=15, le=60)
    num_clips: int = Field(default=6, ge=1, le=15)
    license_confirmed: bool = Field(default=True)


class SelectedClipSpec(BaseModel):
    """Specification for a selected candidate clip to produce."""
    candidate_id: str
    start_time: float
    end_time: float
    title: Optional[str] = None
    caption_style: str = "mrbeast"
    reframe_style: str = "crop_fill"
    music_track: Optional[str] = "none"
    music_volume: float = 0.60
    auto_publish: bool = False
    publish_at: Optional[str] = None
    privacy_status: str = "private"
    enable_sticker: bool = False
    sticker_id: Optional[str] = None
    sticker_timing: str = "hook_and_sentence_ending"
    sticker_cycle: bool = True
    sticker_start: float = 0.0
    sticker_duration: float = 1.4
    sticker_position: str = "top_center"
    sticker_size: int = 480
    enable_opening_sticker: bool = False
    opening_sticker_id: Optional[str] = None
    opening_sticker_one_time: bool = False
    opening_sticker_duration: float = 1.0
    opening_sticker_position: str = "top_center"
    enable_sfx: bool = True
    sfx_id: Optional[str] = "vine_boom.mp3"
    sfx_category: str = "viral"
    sfx_cycle: bool = True
    sfx_volume: float = 1.0


class ImportPinterestMemeRequest(BaseModel):
    """Payload to resolve and import a Pinterest meme image or animated GIF into the library."""
    url: str
    name: Optional[str] = None
    fallback_url: Optional[str] = None


class GenerateVODClipsRequest(BaseModel):
    """Request to batch produce selected candidate clips."""
    analysis_id: str
    selected_clips: List[SelectedClipSpec]


class PublishJobRequest(BaseModel):
    """Payload to approve and publish a finished Short to YouTube."""

    title: Optional[str] = None
    description: Optional[str] = None
    tags: Optional[str] = None
    privacy_status: Optional[str] = "private"
    publish_at: Optional[str] = None


class SettingsUpdateRequest(BaseModel):
    """Payload to update persistent configuration and API credentials."""

    elevenlabs_api_key: Optional[str] = None
    elevenlabs_voice_id: Optional[str] = None
    llm_provider: Optional[str] = None
    llm_api_key: Optional[str] = None
    youtube_client_id: Optional[str] = None
    youtube_client_secret: Optional[str] = None
    default_voice: Optional[str] = None
    default_duration: Optional[str] = None
    default_caption_style: Optional[str] = None
    default_privacy: Optional[str] = None
    auto_publish_enabled: Optional[str] = None
    daily_upload_limit: Optional[str] = None


class YouTubeAuthRequest(BaseModel):
    """Request to generate OAuth consent URL."""

    client_id: Optional[str] = ""
    client_secret: Optional[str] = ""
    redirect_uri: str


class YouTubeCallbackRequest(BaseModel):
    """OAuth callback authorization code exchange."""

    client_id: Optional[str] = ""
    client_secret: Optional[str] = ""
    redirect_uri: str
    code: str
    state: Optional[str] = None
    code_verifier: Optional[str] = None


# Legacy compatibility models
class ProcessSettings(BaseModel):
    clip_duration: int = 30
    num_clips: int = 5
    subtitle_style: str = "bold"
    quality: str = "1080p"
    auto_reframe: bool = True


class ProcessRequest(BaseModel):
    url: str
    settings: ProcessSettings = Field(default_factory=ProcessSettings)


class TrimRequest(BaseModel):
    start: float
    end: float


class WordInfo(BaseModel):
    word: str
    start: float
    end: float
    probability: float = 0.0


class TranscriptSegment(BaseModel):
    start: float
    end: float
    text: str
    words: List[WordInfo] = Field(default_factory=list)


class TranscriptionResult(BaseModel):
    full_text: str
    segments: List[TranscriptSegment] = Field(default_factory=list)
    language: str = "en"
    language_probability: float = 0.0


class ClipCandidate(BaseModel):
    start_time: float
    end_time: float
    score: float = 80.0
    title: str = ""
    description: str = ""
    keywords: List[str] = Field(default_factory=list)


class CropParams(BaseModel):
    x: int
    y: int
    width: int
    height: int


class ClipInfo(BaseModel):
    clip_id: str
    title: str
    description: str
    start_time: float
    end_time: float
    duration: float
    score: float = 85.0
    preview_url: str
    download_url: str
    keywords: List[str] = Field(default_factory=list)
