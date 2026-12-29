#!/usr/bin/env python3
"""Shorts Studio - AI-Powered Video Clipping & YouTube Shorts Platform
Entry point for the application.
Configured for multi-device network access across all devices on your local network.
"""

import os
import socket
import sys
import threading

# Ensure UTF-8 output on Windows consoles / redirected logs
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import uvicorn
except ImportError as exc:
    print(f"\n[ERROR] Missing dependency: {exc}")
    print("Run Launch_ShortsStudio.bat or: python -m pip install -r requirements.txt")
    input("\nPress Enter to exit...")
    sys.exit(1)


def get_lan_ip() -> str:
    """Retrieve primary IPv4 address of this machine on the local network."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def start_ipv6_loopback_bridge(port: int) -> None:
    """Forward IPv6 ::1:port connections to IPv4 127.0.0.1:port so http://localhost works on dual-stack Windows."""
    def _pipe(src: socket.socket, dst: socket.socket) -> None:
        try:
            while True:
                data = src.recv(65536)
                if not data:
                    break
                dst.sendall(data)
        except Exception:
            pass
        finally:
            try:
                src.close()
            except Exception:
                pass
            try:
                dst.close()
            except Exception:
                pass

    def _serve() -> None:
        try:
            srv = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("::1", port))
            srv.listen(64)
        except Exception:
            return
        while True:
            try:
                client, _ = srv.accept()
                upstream = socket.create_connection(("127.0.0.1", port), timeout=5)
                upstream.settimeout(None)
                threading.Thread(target=_pipe, args=(client, upstream), daemon=True).start()
                threading.Thread(target=_pipe, args=(upstream, client), daemon=True).start()
            except Exception:
                try:
                    client.close()
                except Exception:
                    pass

    threading.Thread(target=_serve, daemon=True).start()


if __name__ == "__main__":
    lan_ip = get_lan_ip()
    port = 8000
    start_ipv6_loopback_bridge(port)

    print("=" * 64)
    print("  ⚡ Shorts Studio — AI Video Engine")
    print("=" * 64)
    print()
    print(f"  > Local PC Access:          http://localhost:{port}")
    print(f"  > Phone / Multi-Device:     http://{lan_ip}:{port}")
    print("  > Cloudflare DDoS Shield:   Run 'python tunnel.py' or toggle in Web UI")
    print()
    print("  (Open the Multi-Device link on your phone, tablet, or")
    print("   launch Cloudflare Shield for zero-port-forward DDoS defense)")
    print()
    print("  Press Ctrl+C to stop")
    print("=" * 64)

    try:
        uvicorn.run(
            "backend.main:app",
            host="0.0.0.0",
            port=port,
            reload=True,
            log_level="info",
        )
    except Exception as exc:
        print(f"\n[ERROR] Server failed to start: {exc}")
        input("\nPress Enter to exit...")
        sys.exit(1)
