"""Pictures from Weibo, X and Bilibili posts, looked up with gallery-dl.

yt-dlp only knows videos. When a link has no video, this asks gallery-dl for the list
of picture addresses (it only lists them, it does not download). The files themselves
are then saved by the app's own downloader, like every other download.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import List

from ..errors import ExtractionError
from ..gallery import guess_image_ext
from ..models import MediaInfo, MediaItem
from .common import clean_error, private_cookiefile, resolve_short

REFERERS = {"weibo": "https://weibo.com/", "x": "https://x.com/", "bilibili": "https://www.bilibili.com/"}
KINDS = {".jpg": "image", ".png": "image", ".webp": "image", ".gif": "image", ".heic": "image", ".avif": "image", ".mp4": "video"}
ESTIMATED_BYTES_PER_FILE = 4_000_000


def _name(value) -> str:
    if isinstance(value, dict):
        return str(value.get("nick") or value.get("name") or value.get("screen_name") or "unknown")
    return str(value) if value else "unknown"


def parse_dump(platform: str, url: str, data: list) -> MediaInfo:
    """Turn gallery-dl's `--dump-json` list into a MediaInfo. Entries are [3, address, details]."""
    items: List[MediaItem] = []
    seen, first = set(), None
    headers = {"Referer": REFERERS.get(platform, url)}
    for entry in data:
        if not isinstance(entry, list) or len(entry) < 3 or entry[0] != 3:
            continue
        link, meta = entry[1], entry[2] if isinstance(entry[2], dict) else {}
        if not isinstance(link, str) or not link.startswith("http") or link in seen:
            continue
        ext = "." + str(meta.get("extension") or "").lower().lstrip(".")
        if ext == ".":
            ext = guess_image_ext(link)
        if ext == ".jpeg":
            ext = ".jpg"
        kind = KINDS.get(ext)
        if not kind:
            continue                                   # playlists, streams and other things we can't save
        seen.add(link)
        first = first or meta
        items.append(MediaItem(link, ext, kind))
    if not items:
        raise ExtractionError("gallery-dl found no pictures at that link.")
    meta = first or {}
    media_id = str(meta.get("tweet_id") or meta.get("id") or meta.get("status_id") or meta.get("mid")
                   or hashlib.md5(url.encode()).hexdigest()[:12])
    title = str(meta.get("content") or meta.get("text") or meta.get("title") or meta.get("description") or platform).strip()
    author = _name(meta.get("author") or meta.get("user") or meta.get("uploader"))
    return MediaInfo(platform, media_id, title, author, items[0].url, True, headers,
                     kind="gallery", items=items, size_hint=len(items) * ESTIMATED_BYTES_PER_FILE)


async def extract(platform: str, url: str, cookies_path: Path) -> MediaInfo:
    if importlib.util.find_spec("gallery_dl") is None:
        raise ExtractionError("gallery-dl is not installed (run: pip install gallery-dl).")
    url = await resolve_short(url)
    with private_cookiefile(cookies_path) as cookiefile:
        command = [sys.executable, "-m", "gallery_dl", "--dump-json"]
        if cookiefile:
            command += ["--cookies", cookiefile]
        command.append(url)
        try:
            result = await asyncio.to_thread(subprocess.run, command, capture_output=True, timeout=90)
        except subprocess.TimeoutExpired as e:
            raise ExtractionError("gallery-dl took too long to answer.") from e
        except OSError as e:
            raise ExtractionError(f"Could not run gallery-dl: {e}") from e
    stdout = result.stdout.decode("utf-8", "replace").strip()
    if not stdout:
        lines = [ln for ln in clean_error(Exception(result.stderr.decode("utf-8", "replace"))).splitlines() if ln.strip()]
        raise ExtractionError(lines[-1].strip() if lines else "gallery-dl found nothing at that link.")
    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as e:
        raise ExtractionError("gallery-dl returned something unexpected.") from e
    return parse_dump(platform, url, data)