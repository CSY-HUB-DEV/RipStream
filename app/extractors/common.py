"""Small helpers shared by the platform extractors."""
from __future__ import annotations

import contextlib
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Iterator, Optional
from urllib.parse import urlsplit

import httpx

from ..errors import ExtractionError

DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
SHORT_HOSTS = ("b23.tv", "bili2233.cn", "t.co", "t.cn", "xhslink.com")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


async def resolve_short(url: str, timeout: float = 15.0) -> str:
    """Follow a short link (b23.tv, t.co, t.cn...) to the real address. Other links are returned as they are."""
    host = (urlsplit(url).hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in SHORT_HOSTS):
        return url
    # t.co only redirects plainly for non-browser clients
    agent = "curl/8.4.0" if host == "t.co" or host.endswith(".t.co") else DESKTOP_UA
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=timeout, headers={"User-Agent": agent}) as client:
            response = await client.get(url)
        return str(response.url)
    except httpx.HTTPError as e:
        raise ExtractionError(f"Could not open the short link: {e}") from e


@contextlib.contextmanager
def private_cookiefile(path: Optional[Path]) -> Iterator[Optional[str]]:
    """yt-dlp rewrites its cookie file when it finishes. Give every run its own copy so
    parallel runs can never corrupt yours."""
    if not path or not Path(path).exists():
        yield None
        return
    fd, tmp = tempfile.mkstemp(prefix="cookies-", suffix=".txt")
    os.close(fd)
    try:
        shutil.copyfile(path, tmp)
        yield tmp
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def clean_error(error: Exception) -> str:
    """yt-dlp errors without the colour codes and the leading 'ERROR:'."""
    text = _ANSI.sub("", str(error)).strip()
    return re.sub(r"^ERROR:\s*", "", text)