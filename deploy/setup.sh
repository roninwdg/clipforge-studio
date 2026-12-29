#!/bin/bash
# ============================================================
#  Shorts Studio — Oracle Cloud Ubuntu Setup Script
#  Run this ONCE on a fresh Oracle Cloud Ubuntu 22.04 VM:
#    curl -sSL https://raw.githubusercontent.com/YOUR_REPO/main/deploy/setup.sh | bash
#  OR upload this file and run:  bash setup.sh
# ============================================================
set -e

APP_DIR="/opt/shortsstudio"
SERVICE_USER="ubuntu"
PORT=8000

echo "============================================================"
echo "  Shorts Studio — Oracle Cloud Installer"
echo "============================================================"
echo ""

# --- 1. System update & dependencies ---
echo "[1/7] Installing system packages..."
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends \
    python3.11 python3.11-venv python3.11-dev python3-pip \
    ffmpeg git curl wget unzip nginx ufw

# --- 2. yt-dlp ---
echo "[2/7] Installing yt-dlp..."
sudo curl -L https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp \
    -o /usr/local/bin/yt-dlp
sudo chmod a+rx /usr/local/bin/yt-dlp

# --- 3. cloudflared (tunnel binary) ---
echo "[3/7] Installing cloudflared..."
ARCH=$(uname -m)
if [ "$ARCH" = "aarch64" ]; then
    CF_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64"
else
    CF_URL="https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64"
fi
sudo curl -L "$CF_URL" -o /usr/local/bin/cloudflared
sudo chmod +x /usr/local/bin/cloudflared

# --- 4. Upload / clone app code ---
echo "[4/7] Setting up application directory at $APP_DIR..."
sudo mkdir -p "$APP_DIR"
sudo chown "$SERVICE_USER":"$SERVICE_USER" "$APP_DIR"

# If you're running this after uploading a zip:
if [ -f "/home/$SERVICE_USER/shortsstudio.zip" ]; then
    echo "  Found shortsstudio.zip — extracting..."
    unzip -q "/home/$SERVICE_USER/shortsstudio.zip" -d "$APP_DIR"
fi

# --- 5. Python virtual environment & dependencies ---
echo "[5/7] Installing Python dependencies..."
cd "$APP_DIR"
python3.11 -m venv venv
source venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements.txt -q

# Create required data directories
mkdir -p data/downloads data/clips data/temp data/previews \
    data/assets/backgrounds data/assets/music data/assets/stickers data/assets/sfx \
    data/uploads/videos data/uploads/audio data/uploads/stickers data/uploads/sfx \
    data/temp/tts_cache bin

# Symlink system ffmpeg into bin/ so the app finds it
ln -sf "$(which ffmpeg)" bin/ffmpeg
ln -sf "$(which ffprobe)" bin/ffprobe
ln -sf /usr/local/bin/yt-dlp bin/yt-dlp
ln -sf /usr/local/bin/cloudflared bin/cloudflared

deactivate

# --- 6. Systemd service (auto-start on boot) ---
echo "[6/7] Creating systemd service..."
sudo tee /etc/systemd/system/shortsstudio.service > /dev/null <<EOF
[Unit]
Description=Shorts Studio AI Video Platform
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$SERVICE_USER
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/python -m uvicorn backend.main:app --host 0.0.0.0 --port $PORT
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable shortsstudio
sudo systemctl start shortsstudio

# --- 7. Firewall: open port 8000 & 80 ---
echo "[7/7] Configuring firewall..."
sudo ufw allow ssh
sudo ufw allow 8000/tcp
sudo ufw allow 80/tcp
sudo ufw --force enable

PUBLIC_IP=$(curl -s ifconfig.me 2>/dev/null || echo "YOUR_SERVER_IP")

echo ""
echo "============================================================"
echo "  DONE! Shorts Studio is running."
echo "============================================================"
echo ""
echo "  Access your site at:  http://$PUBLIC_IP:8000"
echo ""
echo "  Useful commands:"
echo "    sudo systemctl status shortsstudio   # check status"
echo "    sudo systemctl restart shortsstudio  # restart"
echo "    sudo journalctl -u shortsstudio -f   # view logs"
echo ""
echo "  To enable Cloudflare Tunnel (free public HTTPS URL):"
echo "    cd $APP_DIR && source venv/bin/activate"
echo "    python tunnel.py"
echo "============================================================"
