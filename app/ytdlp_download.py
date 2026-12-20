"""Downloads handled by yt-dlp (Bilibili, X, Weibo).

yt-dlp downloads the pieces, joins picture and sound with ffmpeg, and continues
from a partial file if one exists. It runs in a worker thread; pausing or cancelling
sets a flag that stops it at its next progress report.
"""
from __future__ import annotations

import asyncio
import threading
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from .extractors.common import clean_error, private_cookiefile
from .models import MediaInfo

# Best quality, preferring pieces that join into a normal .mp4.
FORMAT = "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b"


class DownloadCancelled(Exception):
    """Raised inside the worker thread when you pause or cancel."""


class ProgressTotals:
    """Adds up progress across the separate files yt-dlp downloads (video, audio, ...)."""

    def __init__(self) -> None:
        self._files: Dict[str, Tuple[int, Optional[int]]] = {}

    def update(self, report: dict) -> Tuple[int, Optional[int]]:
        name = report.get("filename") or report.get("tmpfilename") or "file"
        done = int(report.get("downloaded_bytes") or 0)
        total = report.get("total_bytes") or report.get("total_bytes_estimate")
        self._files[name] = (done, int(total) if total else None)
        total_done = sum(v[0] for v in self._files.values())
        totals = [v[1] for v in self._files.values()]
        return total_done, (sum(totals) if all(totals) else None)


def _download_sync(media: MediaInfo, dest: Path, on_progress: Callable, cancel: threading.Event) -> Path:
    import yt_dlp

    totals = ProgressTotals()

    def hook(report: dict) -> None:
        if cancel.is_set():
            raise DownloadCancelled()
        if report.get("status") in ("downloading", "finished"):
            done, total = totals.update(report)
            on_progress(done, media.size_hint or total)

    stem = str(dest.with_suffix("")).replace("%", "%%")      # '%' means something in yt-dlp templates
    with private_cookiefile(Path(media.cookies) if media.cookies else None) as cookiefile:
        opts = {
            "format": FORMAT,
            "merge_output_format": "mp4",
            "outtmpl": {"default": stem + ".%(ext)s"},
            "noplaylist": True, "playlist_items": "1",
            "quiet": True, "no_warnings": True, "noprogress": True,
            "continuedl": True, "retries": 3, "fragment_retries": 3,
            "concurrent_fragment_downloads": 4, "socket_timeout": 30,
            "progress_hooks": [hook],
        }
        if cookiefile:
            opts["cookiefile"] = cookiefile
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(media.page_url, download=True)
        except DownloadCancelled:
            raise
        except Exception as e:
            if cancel.is_set():
                raise DownloadCancelled() from e
            message = clean_error(e)
            if "ffmpeg" in message.lower():
                raise RuntimeError(
                    "ffmpeg is needed to join this video's picture and sound. "
                    "Install ffmpeg (see the README) and press Retry."
                ) from e
            raise RuntimeError(message) from e

    entry = info
    if info and info.get("entries"):
        entry = next((e for e in info["entries"] if e), info)
    path = ((entry or {}).get("requested_downloads") or [{}])[0].get("filepath")
    return Path(path) if path else dest


async def download_with_ytdlp(media: MediaInfo, dest: Path, on_progress: Callable) -> Path:
    """Download through yt-dlp. Returns the finished file (its extension may differ from `dest`)."""
    cancel = threading.Event()
    try:
        return await asyncio.to_thread(_download_sync, media, dest, on_progress, cancel)
    except asyncio.CancelledError:
        cancel.set()                                  # stop the worker thread too
        raise