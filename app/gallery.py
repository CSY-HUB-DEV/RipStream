"""Picture posts: file names, file types, and fixing a file's extension after download."""
from __future__ import annotations

import glob
from pathlib import Path
from typing import Any, Iterable, List, Optional
from urllib.parse import urlsplit

from .downloader import safe_filename
from .models import MediaItem

_IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".avif")
_HEIC_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"}
_AVIF_BRANDS = {b"avif", b"avis"}


def guess_image_ext(url: str) -> str:
    """A best guess from the address. The real type is checked after the download."""
    path = urlsplit(url).path.lower()
    for ext in _IMAGE_EXTS:
        if path.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    return ".webp" if "webp" in url.lower() else ".jpg"


def sniff_extension(path: Path) -> Optional[str]:
    """Look at the first bytes of a file to tell what it really is. None if unsure."""
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return None
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG"):
        return ".png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _HEIC_BRANDS:
            return ".heic"
        if brand in _AVIF_BRANDS:
            return ".avif"
        return ".mp4"
    return None


_CLIP_WORDS = ("video", "live", "stream", "clip", "motion")


def _urls_under(value: Any) -> List[str]:
    """Every web address found inside a value (text, list or dictionary), in order."""
    if isinstance(value, str):
        return [value] if value.startswith(("http://", "https://")) else []
    found: List[str] = []
    if isinstance(value, dict):
        for child in value.values():
            found += _urls_under(child)
    elif isinstance(value, list):
        for child in value:
            found += _urls_under(child)
    return found


def find_clip_url(entry: dict) -> Optional[str]:
    """The video clip of a live photo, if this picture entry has one. Sites keep it under different
    names (video, live photo, stream...), so look under every key that sounds like a clip."""
    candidates: List[str] = []
    for key, value in entry.items():
        if any(word in str(key).lower() for word in _CLIP_WORDS):
            candidates += _urls_under(value)
    candidates = [u for u in candidates if not any(h in urlsplit(u).path.lower() for h in _IMAGE_EXTS)]
    for url in candidates:
        if ".mp4" in url.lower():
            return url
    return candidates[0] if candidates else None


def plan_names(folder: Path, title: str, media_id: str, suffix: str,
               items: List[MediaItem], taken: Iterable[str] = ()) -> List[Path]:
    """File names for a post's files: <title>_<id>_01.jpg, _02.jpg ... in the download folder.
    If an earlier copy exists, or another job is writing the same names, uses '<title>_<id> (1)_01.jpg'."""
    taken = set(taken)
    stem = safe_filename(title, media_id, suffix, "")
    width = max(2, len(str(len(items))))
    n = 0
    while True:
        base = stem if n == 0 else f"{stem} ({n})"
        names = [f"{base}_{i:0{width}d}{item.ext}" for i, item in enumerate(items, 1)]
        first = glob.escape(f"{base}_{1:0{width}d}") + ".*"
        if not any(name in taken for name in names) and not any(True for _ in folder.glob(first)):
            return [folder / name for name in names]
        n += 1