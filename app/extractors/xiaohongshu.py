"""Xiaohongshu (RedNote) extractor.

A note page carries its data as JSON inside the page (window.__INITIAL_STATE__).
For a video note that data lists the video streams, plus the key of the original
upload. The original and the streams have no watermark; the watermark only appears
on videos saved through the app's own share button.

Share links carry a token and can expire; some notes need your cookies
(cookies/xiaohongshu.txt). If this method fails, yt-dlp is tried as a fallback.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlsplit

import httpx

from ..errors import ExtractionError
from ..gallery import find_clip_url, guess_image_ext
from ..models import MediaInfo, MediaItem
from . import ytdlp_sites
from .common import DESKTOP_UA
from .douyin import _first_working, load_cookies

class LoginRequired(ExtractionError):
    """The site sent us to its login page: only logged-in visitors can see this note."""


NOTE_ID_RE = re.compile(r"/([0-9a-f]{24})(?:[/?#]|$)")
CODEC_RANK = {"h264": 2, "h265": 1, "av1": 0}      # at equal resolution, prefer the most compatible codec


START_RE = re.compile(r"window\.__INITIAL_STATE__\s*=\s*")
# JavaScript allows things JSON does not: undefined, NaN, Infinity and `new Set([...])`.
# Rewrite them as plain JSON, but never touch text inside quoted strings.
_TOKEN = re.compile(
    r'"(?:\\.|[^"\\])*"'                                   # a quoted string: leave alone
    r'|new\s+\w+\s*\('                                     # new Set( / new Map( / new Date( ...
    r'|(?<![\w.])(?:undefined|NaN|-?Infinity)(?![\w.])'    # values JSON cannot hold
)
_COLLECTIONS = ("Set", "Map", "WeakSet", "WeakMap", "Array")


def _matching_paren(text: str, open_index: int) -> int:
    """Index of the ')' that closes the '(' at open_index, skipping quoted strings. -1 if none."""
    depth, i, n = 0, open_index, len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while i < n and text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _sanitize(raw: str) -> str:
    out, pos = [], 0
    while True:
        m = _TOKEN.search(raw, pos)
        if not m:
            out.append(raw[pos:])
            return "".join(out)
        out.append(raw[pos:m.start()])
        token = m.group(0)
        if token.startswith('"'):
            out.append(token)
            pos = m.end()
        elif token.startswith("new"):
            open_index = m.end() - 1
            close = _matching_paren(raw, open_index)
            if close == -1:                                  # malformed: leave it for the JSON error to show
                out.append(token)
                pos = m.end()
                continue
            name = re.match(r"new\s+(\w+)", token).group(1)
            inner = _sanitize(raw[open_index + 1:close]).strip()
            if name in _COLLECTIONS:
                out.append(inner if inner.startswith("[") else "[]")    # new Set([1, 2]) -> [1, 2]
            else:
                out.append("null")                                       # new Date(...) and the like
            pos = close + 1
        else:
            out.append("null")
            pos = m.end()


def parse_initial_state(html: str) -> dict:
    m = START_RE.search(html)
    if not m:
        raise ExtractionError(
            "Xiaohongshu did not return the note (the link may have expired, the note may be "
            "private, or it needs your cookies)."
        )
    end = html.find("</script>", m.end())
    raw = _sanitize(html[m.end(): end if end != -1 else None].strip())
    try:
        data, _ = json.JSONDecoder().raw_decode(raw)       # reads one object and ignores anything after it
    except json.JSONDecodeError as e:
        around = raw[max(0, e.pos - 50): e.pos + 50]
        raise ExtractionError(
            f"Could not read the Xiaohongshu page data: {e.msg} at character {e.pos}, near: {around!r}"
        ) from e
    if not isinstance(data, dict):
        raise ExtractionError("The Xiaohongshu page data was not in the expected shape.")
    return data


def find_note(data, note_id: Optional[str] = None, _depth: int = 0) -> Optional[dict]:
    """Find the note object inside the page data."""
    if _depth > 12:
        return None
    if isinstance(data, dict):
        looks_like_note = "noteId" in data and ("video" in data or "imageList" in data or data.get("type") in ("video", "normal"))
        if looks_like_note and (not note_id or data.get("noteId") == note_id):
            return data
        children = data.values()
    elif isinstance(data, list):
        children = data
    else:
        return None
    for child in children:
        found = find_note(child, note_id, _depth + 1)
        if found:
            return found
    return None


def video_candidates(note: dict) -> List[str]:
    """Addresses to try, best first: the original upload, then streams from highest resolution down."""
    video = note.get("video") or {}
    urls: List[str] = []
    key = (video.get("consumer") or {}).get("originVideoKey")
    if key:
        urls.append(f"https://sns-video-bd.xhscdn.com/{key}")
    streams = ((video.get("media") or {}).get("stream")) or {}
    ranked = []
    for codec, entries in streams.items():
        for item in entries or []:
            ranked.append((item.get("height") or 0, CODEC_RANK.get(codec, -1), item))
    ranked.sort(key=lambda r: (r[0], r[1]), reverse=True)
    for _, _, item in ranked:
        for u in [item.get("masterUrl"), *(item.get("backupUrls") or [])]:
            if u:
                u = u.replace("http://", "https://")
                if u not in urls:
                    urls.append(u)
    return urls


def image_items(note: dict) -> List[MediaItem]:
    """The files of a picture note. A live photo is saved as its video clip only."""
    items: List[MediaItem] = []
    for image in note.get("imageList") or []:
        streams = video_candidates({"video": {"media": {"stream": image.get("stream") or {}}}}) if image.get("stream") else []
        clip = streams[0] if streams else find_clip_url(image)
        if clip:
            items.append(MediaItem(clip.replace("http://", "https://"), ".mp4", "video"))
            continue
        link = (image.get("urlDefault") or image.get("url")
                or next((i.get("url") for i in (image.get("infoList") or []) if i.get("url")), None))
        if link:
            link = link.replace("http://", "https://")
            items.append(MediaItem(link, guess_image_ext(link), "image"))
    return items


async def extract(url: str, cookies_path: Path) -> MediaInfo:
    jar = load_cookies(cookies_path)
    page_headers = {"User-Agent": DESKTOP_UA, "Referer": "https://www.xiaohongshu.com/"}
    async with httpx.AsyncClient(cookies=jar, headers=page_headers, timeout=20, follow_redirects=True) as client:
        try:
            response = await client.get(url)
        except httpx.HTTPError as e:
            raise ExtractionError(f"Could not open the Xiaohongshu link: {e}") from e
        final_url = str(response.url)
        final = urlsplit(final_url)
        if "/login" in final.path:
            have = "The cookies file you added is not accepted (it may have expired, or come from a different site)." \
                if cookies_path.exists() else "No cookies file was found."
            raise LoginRequired(
                f"{final.hostname} asked for a login before showing this note. {have} "
                f"Press 'Sign in to Xiaohongshu' at the top of the page, log in once in the window that opens, "
                f"close it, then press Retry. (Or export your cookies while logged in at {final.hostname} and save "
                f"them as cookies/xiaohongshu.txt, see the README.)"
            )
        try:
            state = parse_initial_state(response.text)
            id_match = NOTE_ID_RE.search(final_url)
            note = find_note(state, id_match.group(1) if id_match else None) or find_note(state)
            if not note:
                raise ExtractionError("No note was found in the Xiaohongshu page.")
            media_headers = {"User-Agent": DESKTOP_UA, "Referer": "https://www.xiaohongshu.com/"}
            if note.get("type") != "video" and not note.get("video"):
                files = image_items(note)
                if not files:
                    raise ExtractionError("This note has no downloadable pictures or video.")
                text = (note.get("desc") or "").strip()
                return MediaInfo("xiaohongshu", str(note.get("noteId") or "unknown"),
                                 (note.get("title") or text[:60] or "xiaohongshu").strip(),
                                 (note.get("user") or {}).get("nickname") or "unknown",
                                 files[0].url, True, media_headers,
                                 kind="gallery", items=files, size_hint=len(files) * 4_000_000)
            candidates = video_candidates(note)
            if not candidates:
                raise ExtractionError("The note has no video streams.")
            good = await _first_working(client, candidates, media_headers)
            if not good:
                raise ExtractionError("Found the video but none of its download addresses responded.")
        except ExtractionError as first:
            if isinstance(first, LoginRequired):
                raise
            try:
                return await ytdlp_sites.extract("xiaohongshu", final_url, cookies_path)
            except ExtractionError as second:
                if "isn't recognised" in str(second) or "unsupported url" in str(second).lower():
                    raise first                      # yt-dlp has nothing for this site; its message adds nothing
                raise ExtractionError(f"{first} The yt-dlp fallback also failed: {second}") from second

        desc = (note.get("desc") or "").strip()
        title = (note.get("title") or desc[:60] or "xiaohongshu").strip()
        author = (note.get("user") or {}).get("nickname") or "unknown"
        return MediaInfo("xiaohongshu", str(note.get("noteId") or "unknown"), title, author, good, True, media_headers)