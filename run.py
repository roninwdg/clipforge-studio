#!/usr/bin/env python3
"""ClipForge - AI-Powered YouTube-to-TikTok Clipping Tool
Entry point for the application.
"""

import uvicorn
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

if __name__ == "__main__":
    print("=" * 60)
    print("  ClipForge - AI-Powered YouTube-to-TikTok Clipper")
    print("=" * 60)
    print()
    print("  Starting server at http://localhost:8000")
    print("  Press Ctrl+C to stop")
    print()

    uvicorn.run(
        "backend.main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,
        log_level="info",
    )
