# 🎬 ClipForge Studio — AI Video Clipping & YouTube Shorts Platform

A complete, end-to-end, production-ready **AI Video Clipping & YouTube Shorts Platform**.
User-controlled media sources, deep stream VOD intelligence, smart 9:16 vertical formatting, animated captions, and reliable 1-click publishing via the official YouTube Data API v3.

Designed from the ground up to **run locally on Windows with zero required ongoing subscription costs**.

---

## 🌟 Key Highlights & Features

| Capability | Details |
|---|---|
| 🎬 **3 Content Generation Modes** | **Mode A (Streamer Clips)**: Download, reframe 9:16 with blur-fill, extract highlights, burn captions.<br>**Mode B (Copyright-Cleared Parkour/Facts)**: CC0 background footage + facts/story narration + ducked music.<br>**Mode C (Reddit Stories)**: Sanitized viral Reddit or fictional stories converted into compelling Shorts. |
| 🗣️ **Free High-Quality AI Voiceover** | Built-in support for **Edge-TTS** (100% free, natural neural voices, no API keys or credits needed).<br>Full support for **ElevenLabs API** when premium ultra-realistic narration is desired. |
| ✨ **Animated Word-by-Word Subtitles** | High-energy TikTok/Shorts captioning with active word highlighting (e.g. MrBeast yellow/white style, Cyberpunk neon cyan, Bold White outline, Boxed). Automatically stays within YouTube Shorts UI safe zones. |
| 🎵 **Audio Mastering & Ducking** | Automatic volume normalization (EBU R128 `loudnorm`) and dynamic ducking of ambient background tracks beneath the narration voice. |
| 🧠 **AI Title, Description & Tags** | Generates click-worthy titles, concise descriptions, hashtags, and YouTube tags using Gemini, OpenAI, or a rich local offline fallback engine. |
| 🚀 **Official YouTube Data API v3** | Seamless Google OAuth 2.0 flow, resumable chunked video upload, safe default to `private` status, daily quota protection, and duplicate upload prevention. |
| 🧪 **No Heavy Dependencies** | **No Docker, no Redis, no Celery, no Kubernetes**. Lightweight SQLite database with WAL mode and native Python async task runner. |

---

## 💻 Tech Stack & Architecture

- **Backend**: Python 3.8+ with [FastAPI](https://fastapi.tiangolo.com/) and [Uvicorn](https://www.uvicorn.org/)
- **Video Engine**: FFmpeg (bundled directly in `bin/ffmpeg.exe`, no manual installation required)
- **Voiceover**: Microsoft Edge TTS (Free) + ElevenLabs REST API
- **Subtitles**: Advanced SubStation Alpha (`.ass`) with karaoke word tags (`{\k...}`) rendered via libass
- **Database**: SQLite3 with Write-Ahead Logging (`data/shorts_factory.db`)
- **Frontend**: Vanilla HTML5, CSS3 with modern CSS variables, responsive desktop layout, live vertical video preview player

---

## 📦 Installation & Setup (Windows)

### 1. Prerequisites
- **Windows 10 / 11**
- **Python 3.8 or newer** (compatible with 3.8, 3.9, 3.10, 3.11, 3.12)
- An internet connection for downloading packages and TTS voices

### 2. Install Python Dependencies
Open PowerShell or Command Prompt, navigate to the project directory, and run:

```powershell
git clone https://github.com/roninwdg/clipforge-studio.git
cd clipforge-studio
pip install -r requirements.txt
```

> **Note on FFmpeg**: Place a standalone `ffmpeg.exe` (with `libass` and `libx264` support) in `bin/`, or install FFmpeg on your system `PATH`. If `bin/ffmpeg.exe` is absent, the application automatically searches your system `PATH` and the `imageio_ffmpeg` fallback package.

---

## 🚀 Running the Application

Start the web server by running:

```powershell
python run.py
```

Now open your web browser and navigate to:
👉 **[http://localhost:8000](http://localhost:8000)**

---

## 🎮 How to Use the 3 Content Modes

### 1. Mode A: Streamer Clips & Video Highlights
1. Click the **Streamer Clips** tab.
2. Paste a YouTube URL or livestream link.
3. Check the confirmation checkbox stating that you own the rights or have explicit permission to repurpose the content.
4. (Optional) Provide manual start and end timestamps (e.g. `1:20` to `2:10`), or leave blank for automatic highlight detection.
5. Choose your caption style and voiceover intro preference.
6. Click **Generate Short**.

### 2. Mode B: Copyright-Cleared Parkour & Facts
1. Click the **Parkour / Facts** tab.
2. Select a topic tag (e.g., `#InterestingFacts`, `#Motivation`, `#History`, `#Science`).
3. Select an AI Voice (e.g. Christopher, Guy, Sonia, Jenny).
4. Choose background music (e.g. Chill Ambient, Upbeat Pulse).
5. Click **Generate Short**.
6. The system combines royalty-free background footage, generates a script, speaks it with natural TTS, highlights the words, and renders an MP4 in seconds.

### 3. Mode C: Reddit Stories
1. Click the **Reddit Stories** tab.
2. Pick a subreddit/category (e.g. `r/AskReddit`, `r/Showerthoughts`, `r/TIFU`) or fictional story prompt.
3. The engine fetches/creates a sanitized narrative, strips identifying handles, generates voiceover, ducks background music, and creates a finished Short.

---

## 🔒 YouTube Publishing & OAuth Setup

ClipForge integrates directly with the official Google YouTube Data API v3.

### Setup Instructions:
1. Open the **Google Cloud Console** ([console.cloud.google.com](https://console.cloud.google.com/)).
2. Create a project named `ClipForge`.
3. Go to **APIs & Services > Library**, search for **YouTube Data API v3**, and click **Enable**.
4. Go to **APIs & Services > OAuth consent screen**:
   - User Type: **External**
   - Fill in an App name and support email.
   - Add scopes: `https://www.googleapis.com/auth/youtube.upload` and `https://www.googleapis.com/auth/youtube.readonly`.
   - Add your Google account to **Test Users**.
5. Go to **APIs & Services > Credentials > Create Credentials > OAuth client ID**:
   - Application type: **Web application**
   - Authorized redirect URIs: `http://localhost:8000/`
6. Copy your **Client ID** and **Client Secret**.
7. In the ClipForge dashboard, click **Settings (⚙️)** in the top navigation:
   - Paste your **Client ID** and **Client Secret**.
   - Click **Save Settings**.
   - Click **Authorize / Reconnect** to complete authorization.
   - Click **Test Connection** to verify channel connectivity and refresh tokens.
8. By default, all uploads are set to **Private** to protect your channel until you review the final output.

---

## 💰 Cost Breakdown & Free Alternatives

| Component | Free Default (Recommended) | Paid Alternative (Optional) |
|---|---|---|
| **Text-to-Speech** | **Microsoft Edge TTS** (100% free, unlimited, natural neural voices) | **ElevenLabs API** (~$5–$22/mo for clone/ultra-expressive voices) |
| **Video Processing** | **Local FFmpeg** (100% free, hardware/CPU accelerated) | Cloud rendering services |
| **Scripts & Metadata** | **Built-in Curated Templates / Offline AI** (100% free) | **Gemini 1.5 Flash** (Free tier available) or **OpenAI GPT-4o-mini** |
| **YouTube Uploads** | **YouTube Data API v3** (Free tier: 10,000 units/day ≈ 6 uploads/day) | None needed |

---

## 🧪 Running the Automated Test Suite

A comprehensive test suite is included in `tests/run_tests.py` verifying:
- SQLite database transactions & upload count tracking
- Subtitle generator (ASS time formatting & word highlighting)
- AI metadata & script generation fallbacks
- Full video assembly & FFmpeg rendering
- YouTube duplicate upload prevention & daily quota limit validation

To run all tests:

```powershell
python tests\run_tests.py
```

---

## ⚖️ Legal & Copyright Best Practices

- **Fair Use & Licensing**: Always verify licensing when clipping third-party streamers or creators. ClipForge records license notes and attribution in the internal job metadata.
- **Background Footage**: The included background videos in `data/assets/backgrounds/` are generated algorithmically or sourced from CC0 public domain assets.
- **Default Privacy**: Always test with `Privacy: Private` first to inspect resolution and caption alignment on the YouTube mobile app before switching to `Public`.

---

## 📄 License

MIT License. Designed and engineered for high-reliability creator automation.
