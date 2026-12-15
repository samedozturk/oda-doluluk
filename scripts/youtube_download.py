#!/usr/bin/env python3
"""Download an authorized YouTube video for local computer-vision testing."""

from __future__ import annotations

import argparse
from pathlib import Path

import yt_dlp


def main() -> None:
    parser = argparse.ArgumentParser(description="İzinli YouTube videolarını MP4 olarak indirir")
    parser.add_argument("url", help="YouTube video URL'si")
    parser.add_argument("-o", "--output", type=Path, default=Path("test_videos"), help="Çıktı klasörü")
    parser.add_argument("--height", type=int, default=1080, help="Maksimum video yüksekliği")
    parser.add_argument("--playlist", action="store_true", help="URL bir oynatma listesi ise tamamını indir")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    options = {
        "format": f"bestvideo[height<={args.height}][ext=mp4]+bestaudio[ext=m4a]/best[height<={args.height}][ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": str(args.output / "%(title).180s.%(ext)s"),
        "noplaylist": not args.playlist,
        "restrictfilenames": True,
        "windowsfilenames": True,
    }
    with yt_dlp.YoutubeDL(options) as downloader:
        downloader.download([args.url])


if __name__ == "__main__":
    main()
