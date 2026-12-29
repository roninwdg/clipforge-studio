# ---- Shorts Studio — Docker Image ----
# Runs on Oracle Cloud ARM (aarch64) or any x86_64 Linux server
FROM python:3.11-slim

# Install system dependencies: FFmpeg, git, curl
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    git \
    curl \
    wget \
    && rm -rf /var/lib/apt/lists/*

# Install yt-dlp as system binary
RUN curl -L https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp \
    && chmod a+rx /usr/local/bin/yt-dlp

# Install cloudflared (ARM64)
RUN curl -L https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64 \
    -o /usr/local/bin/cloudflared \
    && chmod +x /usr/local/bin/cloudflared

# Set working directory
WORKDIR /app

# Install Python dependencies first (layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source
COPY backend/ ./backend/
COPY frontend/ ./frontend/
COPY run.py tunnel.py ./

# Create data directories
RUN mkdir -p data/downloads data/clips data/temp data/previews \
    data/assets/backgrounds data/assets/music data/assets/stickers data/assets/sfx \
    data/uploads/videos data/uploads/audio data/uploads/stickers data/uploads/sfx \
    data/temp/tts_cache

# Expose port
EXPOSE 8000

# Start the server bound to all interfaces
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
