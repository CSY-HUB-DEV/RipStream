"""Works out which platform a pasted link belongs to and hands it to the right extractor.

Douyin has its own extractor (douyin.py). Xiaohongshu has one too (xiaohongshu.py).
Weibo, X and Bilibili are looked up through yt-dlp (ytdlp_sites.py).
"""
from __future__ import annotations

import re
from typing import Optional, Tuple
from urllib.parse import urlsplit

from .. import config
from ..errors import ExtractionError
from ..models import MediaInfo

# Stops at whitespace and at Chinese punctuation or characters, so a link followed
# directly by text ("...BV1xx，太好看了") is cut in the right place.
URL_RE = re.compile(r"https?://[^\s\u3000-\u303f\uff00-\uffef\u4e00-\u9fff\"'<>]+")

HOSTS = {
    "douyin": ("douyin.com", "iesdouyin.com"),
    "xiaohongshu": ("xiaohongshu.com", "xhslink.com", "rednote.com"),
    "weibo": ("weibo.com", "weibo.cn", "t.cn"),
    "x": ("x.com", "twitter.com", "t.co"),
    "bilibili": ("bilibili.com", "b23.tv", "bili2233.cn"),
}
LABELS = {"douyin": "Douyin", "xiaohongshu": "Xiaohongshu", "weibo": "Weibo", "x": "X", "bilibili": "Bilibili"}


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def detect(text: str) -> Optional[Tuple[str, str]]:
    """Return (platform, link) for the first supported link in the text, or None."""
    for match in URL_RE.finditer(text):
        url = match.group(0).rstrip(".,;:!?)]}")
        host = (urlsplit(url).hostname or "").lower()
        for platform, domains in HOSTS.items():
            if any(_host_matches(host, d) for d in domains):
                return platform, url
    return None


async def extract_other(platform: str, url: str) -> MediaInfo:
    """Look up a link from any platform except Douyin (which the job manager handles itself)."""
    cookies = config.cookie_file(platform)
    if platform == "xiaohongshu":
        from . import xiaohongshu
        return await xiaohongshu.extract(url, cookies)
    if platform in ("weibo", "x", "bilibili"):
        from . import galleries, ytdlp_sites
        try:
            return await ytdlp_sites.extract(platform, url, cookies)
        except ExtractionError as video_error:
            # No video there? It may be a post with pictures.
            try:
                return await galleries.extract(platform, url, cookies)
            except ExtractionError as picture_error:
                raise ExtractionError(f"{video_error} (Looking for pictures instead: {picture_error})") from picture_error
    raise ExtractionError(f"No extractor for {platform}.")