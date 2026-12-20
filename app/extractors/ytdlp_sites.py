"""Weibo, X and Bilibili, looked up through yt-dlp.

Only the lookup happens here. The download itself is done by app/ytdlp_download.py,
because Bilibili delivers picture and sound as separate streams that must be joined.
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Optional

from ..errors import ExtractionError
from ..models import MediaInfo
from ..ytdlp_download import FORMAT
from .common import clean_error, private_cookiefile, resolve_short


def _normalize(platform: str, url: str) -> str:
    """Best-effort: turn Weibo mobile links into the form yt-dlp recognises."""
    if platform == "weibo":
        m = re.match(r"https?://m\.weibo\.cn/(?:status|detail)/(\w+)", url)
        if m:
            return f"https://weibo.com/0/{m.group(1)}"
    return url


def _hint(platform: str, message: str) -> str:
    low = message.lower()
    if any(w in low for w in ("login", "log in", "sign in", "cookies", "private", "protected", "authoriz")):
        return f"{message} Try adding your cookies for this site as cookies/{platform}.txt (see the README)."
    if "unsupported url" in low:
        return f"{message} (This kind of {platform} link isn't recognised.)"
    return message


def _total_size(info: dict) -> Optional[int]:
    parts = info.get("requested_formats") or [info]
    sizes = [p.get("filesize") or p.get("filesize_approx") for p in parts]
    return int(sum(sizes)) if sizes and all(sizes) else None


def _extract_sync(platform: str, url: str, cookies_path: Path) -> MediaInfo:
    import yt_dlp

    with private_cookiefile(cookies_path) as cookiefile:
        opts = {
            "quiet": True, "no_warnings": True, "skip_download": True,
            "noplaylist": True, "playlist_items": "1",
            "format": FORMAT, "socket_timeout": 30,
        }
        if cookiefile:
            opts["cookiefile"] = cookiefile
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as e:
            raise ExtractionError(_hint(platform, clean_error(e))) from e

    if info and info.get("entries"):
        info = next((e for e in info["entries"] if e), None)
    if not info:
        raise ExtractionError("Nothing was found at that link.")

    title = (info.get("title") or info.get("description") or platform).strip()
    return MediaInfo(
        platform=platform,
        media_id=str(info.get("id") or "unknown"),
        title=title,
        author=info.get("uploader") or info.get("channel") or "unknown",
        url=url,
        watermark_free=True,
        kind="ytdlp",
        page_url=url,
        cookies=str(cookies_path) if cookies_path.exists() else None,
        size_hint=_total_size(info),
    )


async def extract(platform: str, url: str, cookies_path: Path) -> MediaInfo:
    url = _normalize(platform, await resolve_short(url))
    return await asyncio.to_thread(_extract_sync, platform, url, cookies_path)