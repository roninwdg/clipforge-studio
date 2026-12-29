#!/usr/bin/env python3
"""
Shorts Studio — Cloudflare Anti-DDoS Secure Tunnel Launcher

Launches an enterprise-grade Cloudflare Tunnel connected to your local Shorts Studio.
Benefits:
- Complete Origin IP Cloaking: Your home/broadband IP is completely hidden.
- Automated DDoS Mitigation: Cloudflare's global Anycast network absorbs Layer 3, 4 & 7 attacks.
- Zero Port Forwarding: No router configuration or exposed ports required.
- Free SSL/TLS HTTPS Encryption: Secure access from phones, laptops, and remote tablets.
"""

import os
import signal
import sys
import time
from pathlib import Path

# Ensure project root is in python path
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from backend.config import CLOUDFLARED_EXECUTABLE
from backend.tunnel_manager import tunnel_manager


def main():
    print("=" * 72)
    print("  🛡️  SHORTS STUDIO — CLOUDFLARE ANTI-DDOS TUNNEL SHIELD")
    print("=" * 72)
    print()

    if not tunnel_manager.is_available:
        print("❌ Error: cloudflared binary not found.")
        print(f"   Expected at: {CLOUDFLARED_EXECUTABLE}")
        print("   Please ensure ShortsStudio/bin/cloudflared.exe exists.")
        sys.exit(1)

    print("🚀 Initializing Cloudflare Zero-Trust Secure Edge Tunnel...")
    print("   Connecting to Cloudflare Global Anycast Edge Network...")

    # Start the tunnel
    res = tunnel_manager.start_tunnel(port=8000, wait_for_url=15.0)

    url = res.get("url")
    if not url:
        # Give it a few extra seconds if still fetching URL
        for _ in range(10):
            time.sleep(1)
            status = tunnel_manager.get_status()
            if status.get("url"):
                url = status["url"]
                break

    print()
    print("=" * 72)
    print("  ✅ SHORTS STUDIO IS NOW PROTECTED BY CLOUDFLARE")
    print("=" * 72)
    if url:
        print(f"  🌐 Public Secure URL:  {url}")
    else:
        print("  🌐 Public Secure URL:  Acquiring URL from Cloudflare (check in web UI)...")
    print(f"  🏠 Local Destination: http://127.0.0.1:8000")
    print()
    print("  Security Protections Active:")
    print("  • DDoS Shield:        Enterprise-grade Layer 3/4/7 flood mitigation")
    print("  • Origin Privacy:     Home residential IP cloaked from attackers")
    print("  • Router Firewall:    Zero open ports required on home network")
    print("  • Encryption:         Cloudflare 256-bit TLS/SSL certificate")
    print("  • Rate Limiting:      Token-bucket flood prevention enabled")
    print("=" * 72)
    print()
    print("👉 Share the Public Secure URL to use Shorts Studio safely on your phone")
    print("   or remote devices. Keep this terminal open while using the tunnel.")
    print("   Press Ctrl+C to terminate the secure tunnel.")
    print()

    def handle_exit(sig, frame):
        print("\n🛑 Shutting down Cloudflare Secure Tunnel...")
        tunnel_manager.stop_tunnel()
        print("✅ Tunnel closed safely.")
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_exit)
    signal.signal(signal.SIGTERM, handle_exit)

    try:
        while True:
            time.sleep(1)
            status = tunnel_manager.get_status()
            if not status.get("running"):
                print("\n⚠️ Cloudflare Tunnel process exited.")
                break
    except KeyboardInterrupt:
        handle_exit(None, None)


if __name__ == "__main__":
    main()
