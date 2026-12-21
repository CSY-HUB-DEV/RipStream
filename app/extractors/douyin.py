"""Douyin extractor.

Strategy (in order):
1. Read Douyin's public *share page* (mobile user-agent). It embeds the video
   metadata as JSON. The video URLs there contain "playwm" (watermarked); the
   same URL with "play" is the clean original. We also look for higher
   quality variants and always prefer the best one that actually responds.
2. If that fails, fall back to yt-dlp (which can use your cookies.txt).

Douyin changes things often. When it breaks, the error message says which
stage failed so you can tell "extractor is outdated" from "bug in the tool".
"""
from __future__ import annotations

import asyncio
import json
import re
from http.cookiejar import MozillaCookieJar
from pathlib import Path
from typing import Any, Optional

import httpx

from .. import config
from .. import cookies as _cookies
from ..errors import ExtractionError
from ..gallery import find_clip_url, guess_image_ext
from ..models import MediaInfo, MediaItem

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1"
)
DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

URL_RE = re.compile(r"https?://[^\s\u3000\"'<>]+")
ID_IN_PATH_RE = re.compile(r"/(?:video|note|slides)/(\d{10,25})")
ID_IN_QUERY_RE = re.compile(r"modal_id=(\d{10,25})")
ROUTER_DATA_RE = re.compile(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", re.DOTALL)
DOUYIN_HOSTS = ("douyin.com", "iesdouyin.com")


# ---------------------------------------------------------------- helpers
def extract_url(text: str) -> str:
    """Pull the first Douyin link out of pasted share text."""
    for m in URL_RE.finditer(text):
        candidate = m.group(0).rstrip(".,;)】」）")
        if any(h in candidate for h in DOUYIN_HOSTS):
            return candidate
    raise ExtractionError(
        "No supported link found in the text you pasted. "
        "Supported: Douyin, Xiaohongshu, Weibo, X and Bilibili."
    )


def id_from_url(url: str) -> Optional[str]:
    m = ID_IN_PATH_RE.search(url) or ID_IN_QUERY_RE.search(url)
    return m.group(1) if m else None


def find_item(data: Any) -> Optional[dict]:
    """Recursively find the first non-empty `item_list` and return its first item."""
    if isinstance(data, dict):
        items = data.get("item_list")
        if isinstance(items, list) and items:
            return items[0]
        for v in data.values():
            found = find_item(v)
            if found:
                return found
    elif isinstance(data, list):
        for v in data:
            found = find_item(v)
            if found:
                return found
    return None


def parse_share_html(html: str) -> dict:
    m = ROUTER_DATA_RE.search(html)
    if not m:
        raise ExtractionError(
            "Share page did not contain video data (Douyin may have changed its "
            "page, or it asked for a captcha/login)."
        )
    try:
        data = json.loads(m.group(1))
    except json.JSONDecodeError as e:
        raise ExtractionError(f"Could not parse share page data: {e}") from e
    item = find_item(data)
    if not item:
        raise ExtractionError(
            "Video not found in share page data. " + describe_empty_page(data)
        )
    return item


def find_key(data: Any, key: str) -> Any:
    """Recursively find the first non-empty value stored under `key`."""
    if isinstance(data, dict):
        if data.get(key) not in (None, [], {}):
            return data[key]
        for v in data.values():
            found = find_key(v, key)
            if found not in (None, [], {}):
                return found
    elif isinstance(data, list):
        for v in data:
            found = find_key(v, key)
            if found not in (None, [], {}):
                return found
    return None


def describe_empty_page(data: Any) -> str:
    """Explain WHY the page had no video, to make failures diagnosable."""
    bits = []
    filt = find_key(data, "filter_list")
    if filt:
        first = filt[0] if isinstance(filt, list) else filt
        if isinstance(first, dict):
            reason = first.get("filter_reason") or first.get("detail_msg") or first.get("notice")
            bits.append(f"Douyin says: {reason or first}.")
    loader = data.get("loaderData") if isinstance(data, dict) else None
    if isinstance(loader, dict):
        bits.append("Page sections: " + ", ".join(list(loader)[:6]) + ".")
    if not filt:
        bits.append("The page loaded but held no video item (often an anti-bot "
                    "check that needs fresh cookies, or the video is private/deleted).")
    return " ".join(bits)


def candidate_urls(item: dict) -> tuple[list[str], list[str]]:
    """Return (clean_urls, watermarked_urls), best quality first."""
    video = item.get("video") or {}
    raw: list[str] = []

    gears = []
    for br in video.get("bit_rate") or []:
        urls = (br.get("play_addr") or {}).get("url_list") or []
        if urls:
            gears.append((br.get("bit_rate") or 0, urls[0]))
    gears.sort(key=lambda g: g[0], reverse=True)
    raw += [u for _, u in gears]
    raw += (video.get("play_addr") or {}).get("url_list") or []

    clean: list[str] = []
    for u in raw:
        u = u.replace("http://", "https://")
        c = u.replace("playwm", "play")
        variants = [re.sub(r"ratio=\w+", "ratio=1080p", c)] if "ratio=" in c else []
        variants.append(c)
        for v in variants:
            if v not in clean:
                clean.append(v)
    watermarked = [u.replace("http://", "https://") for u in raw if "playwm" in u]
    return clean, watermarked


def gallery_items(item: dict) -> list:
    """The files of a picture post. A live photo is saved as its video clip only."""
    items = []
    for image in item.get("images") or []:
        clip = find_clip_url(image)
        if clip:
            items.append(MediaItem(clip.replace("http://", "https://").replace("playwm", "play"), ".mp4", "video"))
            continue
        urls = image.get("url_list") or []
        if urls:
            link = urls[0].replace("http://", "https://")
            items.append(MediaItem(link, guess_image_ext(link), "image"))
    return items


async def _with_live_clips(aweme_id: str, files: list) -> list:
    """The mobile share page leaves out the video clips of live photos. Ask the full web page (through
    the tool's own browser) and use its picture list if it has clips. On any problem, keep the plain pictures."""
    if not config.DOUYIN_LIVE_LOOKUP or not _cookies.playwright_available():
        return files
    try:
        from . import douyin_web
        detail = await douyin_web.fetch_detail(aweme_id)
    except Exception:
        return files
    better = gallery_items(detail) if detail else []
    return better if any(f.kind == "video" for f in better) else files


def load_cookies(path: Path) -> Optional[MozillaCookieJar]:
    if not path.exists():
        return None
    jar = MozillaCookieJar(str(path))
    try:
        jar.load(ignore_discard=True, ignore_expires=True)
    except Exception as e:  # malformed file
        raise ExtractionError(f"Your cookies file could not be read: {e}") from e
    return jar


# ---------------------------------------------------------------- probing
async def _works(client: httpx.AsyncClient, url: str, headers: dict) -> bool:
    """Ask for 1 byte to check the URL really serves a video."""
    try:
        async with client.stream(
            "GET", url, headers={**headers, "Range": "bytes=0-0"}, follow_redirects=True
        ) as r:
            if r.status_code not in (200, 206):
                return False
            ctype = r.headers.get("content-type", "")
            return ctype.startswith(("video/", "application/octet-stream")) or "content-range" in r.headers
    except httpx.HTTPError:
        return False


async def _first_working(client, urls, headers) -> Optional[str]:
    for u in urls:
        if await _works(client, u, headers):
            return u
    return None


# ---------------------------------------------------------------- stages
async def _resolve_id(client: httpx.AsyncClient, url: str) -> str:
    direct = id_from_url(url)
    if direct:
        return direct
    try:
        r = await client.get(url, headers={"User-Agent": MOBILE_UA}, follow_redirects=True)
    except httpx.HTTPError as e:
        raise ExtractionError(f"Could not open the link: {e}") from e
    for resp in [*r.history, r]:
        found = id_from_url(str(resp.url))
        if found:
            return found
    raise ExtractionError("Could not find a video ID in that link.")


async def _via_share_page(client: httpx.AsyncClient, aweme_id: str) -> MediaInfo:
    page = f"https://www.iesdouyin.com/share/video/{aweme_id}/"
    try:
        r = await client.get(page, headers={"User-Agent": MOBILE_UA}, follow_redirects=True)
    except httpx.HTTPError as e:
        raise ExtractionError(f"Share page request failed: {e}") from e
    try:
        item = parse_share_html(r.text)
    except ExtractionError as e:
        raise ExtractionError(
            f"{e} [share page: HTTP {r.status_code}, {len(r.text)} bytes, host {r.url.host}]"
        ) from e

    media_headers = {"User-Agent": MOBILE_UA, "Referer": "https://www.douyin.com/"}
    title = (item.get("desc") or "").strip() or "douyin"
    author = ((item.get("author") or {}).get("nickname")) or "unknown"

    if item.get("images"):
        files = gallery_items(item)
        if not files:
            raise ExtractionError("This picture post has no downloadable pictures.")
        if not any(f.kind == "video" for f in files):
            files = await _with_live_clips(aweme_id, files)
        return MediaInfo("douyin", aweme_id, title, author, files[0].url, True, media_headers,
                         kind="gallery", items=files, size_hint=len(files) * 4_000_000)

    clean, watermarked = candidate_urls(item)

    good = await _first_working(client, clean, media_headers)
    if good:
        return MediaInfo("douyin", aweme_id, title, author, good, True, media_headers)

    wm = await _first_working(client, watermarked, media_headers)
    if wm:
        return MediaInfo("douyin", aweme_id, title, author, wm, False, media_headers)

    raise ExtractionError("Found the video but none of its download URLs responded.")


def _ytdlp_sync(url: str, cookies: Path) -> MediaInfo:
    import yt_dlp

    opts = {"quiet": True, "skip_download": True, "noplaylist": True}
    if cookies.exists():
        opts["cookiefile"] = str(cookies)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    direct = info.get("url")
    if not direct and info.get("formats"):
        direct = info["formats"][-1].get("url")
    if not direct:
        raise ExtractionError("yt-dlp found the video but no direct URL.")
    return MediaInfo(
        "douyin",
        str(info.get("id", "unknown")),
        (info.get("title") or info.get("description") or "douyin").strip(),
        info.get("uploader") or "unknown",
        direct,
        "playwm" not in direct,
        dict(info.get("http_headers") or {}),
    )


async def extract(text: str, cookies_path: Path) -> MediaInfo:
    """Turn pasted text/link into a MediaInfo, or raise ExtractionError."""
    url = extract_url(text)
    jar = load_cookies(cookies_path)
    timeout = httpx.Timeout(20.0)
    async with httpx.AsyncClient(cookies=jar, timeout=timeout) as client:
        aweme_id = await _resolve_id(client, url)
        try:
            return await _via_share_page(client, aweme_id)
        except ExtractionError as first_error:
            if "image post" in str(first_error):
                raise
            try:
                canonical = f"https://www.douyin.com/video/{aweme_id}"
                return await asyncio.to_thread(_ytdlp_sync, canonical, cookies_path)
            except Exception as second_error:
                raise ExtractionError(
                    f"Share-page method failed ({first_error}). "
                    f"yt-dlp fallback also failed ({second_error}). "
                    "Try adding cookies (see README) or updating yt-dlp."
                ) from second_error