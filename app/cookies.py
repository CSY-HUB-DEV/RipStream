"""Automatic Douyin cookies.

Douyin refuses many requests that don't carry recent browser cookies. Instead of
exporting cookies.txt by hand, this module opens a real browser (your installed
Google Chrome, with its OWN separate profile, never your everyday one), visits
douyin.com, and saves the cookies in the same cookies.txt format the rest of the
app already reads.

When it runs:
  * before looking up a link, if the cookies are missing or older than
    COOKIE_MAX_AGE_HOURS;
  * once, automatically, when a link fails with a cookie-style error, followed by one retry;
  * on demand, from the buttons on the web page (headless "Refresh", or a visible
    "Sign in" window for solving a slider/captcha).

Needs Playwright (`pip install playwright`). If it is missing, everything keeps
working with a hand-exported cookies/douyin.txt.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Optional

from . import config


class CookieRefreshError(Exception):
    """The browser could not produce fresh cookies."""


def playwright_available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


def write_netscape(cookies: list, path: Path) -> int:
    """Save browser cookies as a Netscape cookies.txt (the format yt-dlp and this app read)."""
    lines = ["# Netscape HTTP Cookie File",
             "# Written automatically by Media Downloader. Never share this file.", ""]
    count = 0
    for c in cookies:
        domain = c.get("domain") or ""
        if not domain or not c.get("name"):
            continue
        expires = c.get("expires") or 0
        lines.append("\t".join([
            domain,
            "TRUE" if domain.startswith(".") else "FALSE",
            c.get("path") or "/",
            "TRUE" if c.get("secure") else "FALSE",
            str(int(expires)) if expires > 0 else "0",
            c["name"],
            c.get("value") or "",
        ]))
        count += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(path)                       # replace only once the new file is complete
    return count


def _refresh_sync(visible: bool, settle_seconds: float, signin_seconds: int) -> list:
    """Run a real browser and return its cookies. Runs in a worker thread."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise CookieRefreshError(
            "Automatic cookie refresh needs Playwright. Run: pip install playwright"
        ) from e

    profile = config.COOKIE_PROFILE_DIR
    profile.mkdir(parents=True, exist_ok=True)
    options = dict(
        user_data_dir=str(profile),
        headless=not visible,
        locale="zh-CN",
        viewport={"width": 1280, "height": 860},
        args=["--disable-blink-features=AutomationControlled"],
    )
    with sync_playwright() as pw:
        context, errors = None, []
        for channel in ("chrome", None):    # your installed Chrome first, then Playwright's own Chromium
            try:
                kwargs = dict(options)
                if channel:
                    kwargs["channel"] = channel
                context = pw.chromium.launch_persistent_context(**kwargs)
                break
            except Exception as e:
                errors.append(f"{channel or 'chromium'}: {str(e).splitlines()[0]}")
        if context is None:
            raise CookieRefreshError(
                "Could not start a browser (" + "; ".join(errors) + "). "
                "Install Google Chrome, or run: playwright install chromium"
            )
        cookies: list = []
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("https://www.douyin.com/", wait_until="domcontentloaded", timeout=45_000)
            if not visible:
                page.wait_for_timeout(int(settle_seconds * 1000))
                cookies = context.cookies()
            else:
                cookies = context.cookies()
                deadline = time.time() + signin_seconds
                try:
                    while time.time() < deadline and context.pages:
                        page.wait_for_timeout(2000)
                        cookies = context.cookies()      # keep the latest while the window is open
                except Exception:
                    pass                                 # the window was closed: use the last cookies
        except CookieRefreshError:
            raise
        except Exception as e:
            if not cookies:
                raise CookieRefreshError(f"The browser step failed: {str(e).splitlines()[0]}") from e
        finally:
            try:
                context.close()
            except Exception:
                pass
        return cookies


class CookieManager:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._generation = 0            # goes up by one every time fresh cookies are saved
        self._last_attempt = 0.0
        self._last_count = 0
        self.last_error: Optional[str] = None

    @property
    def generation(self) -> int:
        return self._generation

    # ---------------------------------------------------------------- status
    @staticmethod
    def age_hours() -> Optional[float]:
        try:
            return (time.time() - config.DOUYIN_COOKIES.stat().st_mtime) / 3600
        except OSError:
            return None

    def status(self) -> dict:
        age = self.age_hours()
        return {
            "found": age is not None,
            "age_hours": None if age is None else round(age, 1),
            "stale": age is None or age > config.COOKIE_MAX_AGE_HOURS,
            "auto_refresh": bool(config.COOKIES_AUTO_REFRESH),
            "browser_support": playwright_available(),
            "last_error": self.last_error,
        }

    def _can_auto(self) -> bool:
        return bool(config.COOKIES_AUTO_REFRESH) and playwright_available()

    def _cooling_down(self) -> bool:
        return time.time() - self._last_attempt < config.COOKIE_RETRY_MINUTES * 60

    # ---------------------------------------------------------------- refreshing
    async def refresh(self, visible: bool = False) -> int:
        """Get fresh cookies from a real browser and save them. Returns how many were saved."""
        seen = self._generation
        async with self._lock:
            if self._generation != seen and not visible:
                return self._last_count             # someone else just refreshed while we waited
            self._last_attempt = time.time()
            try:
                cookies = await asyncio.to_thread(
                    _refresh_sync, visible, config.COOKIE_SETTLE_SECONDS, config.COOKIE_SIGNIN_SECONDS
                )
                if not cookies:
                    raise CookieRefreshError("The browser returned no cookies.")
                count = write_netscape(cookies, config.DOUYIN_COOKIES)
            except CookieRefreshError as e:
                self.last_error = str(e)
                raise
            except Exception as e:
                self.last_error = f"Cookie refresh failed: {e}"
                raise CookieRefreshError(self.last_error) from e
            self.last_error = None
            self._last_count = count
            self._generation += 1
            return count

    async def ensure_fresh(self) -> None:
        """Call before looking up a link: refresh first if the cookies are missing or old."""
        if self._lock.locked():                     # a refresh is already running: just wait for it
            async with self._lock:
                return
        if not self._can_auto() or not self.status()["stale"] or self._cooling_down():
            return
        try:
            await self.refresh()
        except CookieRefreshError:
            pass                                    # keep going with whatever cookies exist

    async def refresh_after_failure(self, seen_generation: int) -> bool:
        """After a cookie-style failure: True if fresh cookies are now in place, so retrying makes sense."""
        if not self._can_auto():
            return False
        if self._lock.locked():
            async with self._lock:
                pass
        if self._generation != seen_generation:
            return True                             # cookies were refreshed after this attempt began
        if self._cooling_down():
            return False                            # we refreshed very recently; don't loop
        try:
            await self.refresh()
            return True
        except CookieRefreshError:
            return False