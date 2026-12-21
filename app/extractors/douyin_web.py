"""Douyin's full web page, read through the tool's own browser.

The mobile share page leaves out the video clips of live photos (the only video address in
it is the background music). The full web page may carry them, but it signs its own
requests, so they cannot be called directly. Instead the tool opens that page in the same
separate Chrome profile it uses for cookies, and reads the post data from the page itself:
either the answer to the page's own request, or data embedded in the page.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import List, Optional
from urllib.parse import unquote, urlsplit

from .. import config
from ..cookies import BROWSER_LOCK
from ..gallery import find_clip_url

RENDER_RE = re.compile(r'<script id="RENDER_DATA" type="application/json">(.*?)</script>', re.DOTALL)
MARKERS = ("RENDER_DATA", "__pace_f", "aweme_detail", "captcha", "verify", "验证码", "登录")


def _find_post(data, aweme_id: str, depth: int = 0) -> Optional[dict]:
    """Find the post (the dictionary that has this aweme_id and its pictures or video) inside embedded page data."""
    if depth > 12:
        return None
    if isinstance(data, dict):
        if str(data.get("aweme_id") or data.get("awemeId") or "") == str(aweme_id) and ("images" in data or "video" in data):
            return data
        children = data.values()
    elif isinstance(data, list):
        children = data
    else:
        return None
    for child in children:
        found = _find_post(child, aweme_id, depth + 1)
        if found:
            return found
    return None


def detail_from_html(html: str, aweme_id: str) -> Optional[dict]:
    """The post data embedded in the page, if the page carries it (RENDER_DATA)."""
    m = RENDER_RE.search(html)
    if not m:
        return None
    try:
        data = json.loads(unquote(m.group(1)))
    except ValueError:
        return None
    return _find_post(data, aweme_id)


def _launch(pw, headless: bool):
    options = dict(
        user_data_dir=str(config.profile_dir("douyin")), headless=headless, locale="zh-CN",
        viewport={"width": 1280, "height": 860},
        args=["--disable-blink-features=AutomationControlled"],
    )
    config.profile_dir("douyin").mkdir(parents=True, exist_ok=True)
    for channel in ("chrome", None):             # your installed Chrome first, then Playwright's own Chromium
        try:
            kwargs = dict(options)
            if channel:
                kwargs["channel"] = channel
            return pw.chromium.launch_persistent_context(**kwargs)
        except Exception:
            continue
    return None


def fetch_detail_sync(aweme_id: str, wait_seconds: float = 25.0) -> Optional[dict]:
    """Open douyin.com/note/<id> and return the post data. None if none was found. Runs in a worker thread."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return None
    captured: dict = {}

    def on_response(response) -> None:
        try:
            if "/aweme/detail" not in response.url:
                return
            detail = (response.json() or {}).get("aweme_detail")
            if isinstance(detail, dict) and str(detail.get("aweme_id")) == str(aweme_id):
                captured["detail"] = detail
        except Exception:
            pass                                 # not JSON, or the page moved on: ignore

    with BROWSER_LOCK, sync_playwright() as pw:
        context = _launch(pw, headless=True)
        if context is None:
            return None
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.on("response", on_response)
            page.goto(f"https://www.douyin.com/note/{aweme_id}", wait_until="domcontentloaded", timeout=45_000)
            deadline = time.time() + wait_seconds
            while "detail" not in captured and time.time() < deadline:
                page.wait_for_timeout(400)
            if "detail" not in captured:
                embedded = detail_from_html(page.content(), aweme_id)
                if embedded:
                    captured["detail"] = embedded
        except Exception:
            pass
        finally:
            try:
                context.close()
            except Exception:
                pass
    return captured.get("detail")


def inspect_sync(aweme_id: str, headless: bool = True, wait_seconds: float = 20.0) -> List[dict]:
    """For diagnostics: what happens when the web page is opened. One report per address tried."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return [{"error": "Playwright is not installed"}]
    reports: List[dict] = []
    with BROWSER_LOCK, sync_playwright() as pw:
        context = _launch(pw, headless)
        if context is None:
            return [{"error": "could not start a browser"}]
        try:
            page = context.pages[0] if context.pages else context.new_page()
            for kind in ("note", "video"):
                seen: list = []

                def on_response(response, bucket=seen) -> None:
                    parts = urlsplit(response.url)
                    bucket.append(f"{response.status} {parts.netloc}{parts.path}")

                page.on("response", on_response)
                report = {"opened": f"https://www.douyin.com/{kind}/{aweme_id}"}
                try:
                    page.goto(report["opened"], wait_until="domcontentloaded", timeout=45_000)
                    page.wait_for_timeout(int(wait_seconds * 1000))
                    html = page.content()
                    report["ended_up_at"] = urlsplit(page.url).netloc + urlsplit(page.url).path
                    report["page_title"] = page.title()
                    report["page_size"] = len(html)
                    report["found_in_page"] = [m for m in MARKERS if m in html]
                    embedded = detail_from_html(html, aweme_id)
                    report["post_data_embedded"] = bool(embedded)
                    if embedded:
                        images = embedded.get("images") or []
                        report["embedded_pictures"] = len(images)
                        report["embedded_live_clips"] = sum(1 for i in images if isinstance(i, dict) and find_clip_url(i))
                except Exception as e:
                    report["error"] = str(e).splitlines()[0]
                try:
                    page.remove_listener("response", on_response)
                except Exception:
                    pass
                report["responses_seen"] = len(seen)
                report["requests_with_aweme_in_the_address"] = sorted({s for s in seen if "aweme" in s})[:25]
                reports.append(report)
        finally:
            try:
                context.close()
            except Exception:
                pass
    return reports


async def fetch_detail(aweme_id: str) -> Optional[dict]:
    return await asyncio.to_thread(fetch_detail_sync, aweme_id)