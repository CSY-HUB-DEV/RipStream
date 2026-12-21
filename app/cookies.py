"""Browser-made cookies for Douyin and Xiaohongshu.

Some sites refuse requests that don't carry cookies from a real browser. Instead of
exporting cookies.txt by hand, this module opens a real browser (your installed
Google Chrome, with its OWN separate profile per site, never your everyday one),
visits the site, and saves the cookies in the same cookies.txt format the rest of
the app already reads.

  * Douyin: guest cookies are enough. They are refreshed automatically when missing
    or old, and once more when a link fails the way stale cookies fail.
  * Xiaohongshu / RedNote: the site wants you logged in. Press "Sign in to Xiaohongshu"
    once, log in in the window, and close it. The window's profile remembers the login,
    so a later headless refresh can renew the cookies file without asking again.

Needs Playwright (`pip install playwright`). Without it, everything keeps working with
hand-exported cookie files.
"""
from __future__ import annotations

import asyncio
import threading
import time
from pathlib import Path
from typing import Dict, Optional

from . import config


# Only one thing may use a browser profile at a time (cookie refresh, sign-in, live-photo lookups).
BROWSER_LOCK = threading.Lock()


class CookieRefreshError(Exception):
    """The browser could not produce cookies."""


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


def _refresh_sync(visible: bool, settle_seconds: float, signin_seconds: int, platform: str = "douyin") -> list:
    """Run a real browser on the platform's site and return its cookies. Runs in a worker thread."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise CookieRefreshError(
            "Signing in and refreshing cookies need Playwright. Run: pip install playwright"
        ) from e

    site_url = config.COOKIE_SITE_URLS.get(platform)
    if not site_url:
        raise CookieRefreshError(f"Browser sign-in is not set up for {platform}.")
    profile = config.profile_dir(platform)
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
            page.goto(site_url, wait_until="domcontentloaded", timeout=45_000)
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


def _locked_refresh(*args):
    with BROWSER_LOCK:
        return _refresh_sync(*args)


class _Site:
    """Bookkeeping for one platform."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.generation = 0            # goes up by one every time fresh cookies are saved
        self.last_attempt = 0.0
        self.last_count = 0
        self.last_error: Optional[str] = None


class CookieManager:
    def __init__(self) -> None:
        self._sites: Dict[str, _Site] = {}

    def _site(self, platform: str) -> _Site:
        return self._sites.setdefault(platform, _Site())

    @property
    def generation(self) -> int:
        """Douyin's generation (kept for the Douyin code path)."""
        return self._site("douyin").generation

    def generation_of(self, platform: str) -> int:
        return self._site(platform).generation

    # ---------------------------------------------------------------- status
    @staticmethod
    def age_hours(platform: str = "douyin") -> Optional[float]:
        try:
            return (time.time() - config.cookie_file(platform).stat().st_mtime) / 3600
        except OSError:
            return None

    def status(self, platform: str = "douyin") -> dict:
        age = self.age_hours(platform)
        return {
            "platform": platform,
            "found": age is not None,
            "age_hours": None if age is None else round(age, 1),
            "stale": age is None or age > config.COOKIE_MAX_AGE_HOURS,
            "auto_refresh": bool(config.COOKIES_AUTO_REFRESH),
            "browser_support": playwright_available(),
            "last_error": self._site(platform).last_error,
        }

    @staticmethod
    def _can_auto() -> bool:
        return bool(config.COOKIES_AUTO_REFRESH) and playwright_available()

    @staticmethod
    def _cooling_down(site: _Site) -> bool:
        return time.time() - site.last_attempt < config.COOKIE_RETRY_MINUTES * 60

    # ---------------------------------------------------------------- refreshing
    async def refresh(self, visible: bool = False, platform: str = "douyin") -> int:
        """Get cookies from a real browser and save them. Returns how many were saved."""
        site = self._site(platform)
        seen = site.generation
        async with site.lock:
            if site.generation != seen and not visible:
                return site.last_count              # someone else just refreshed while we waited
            site.last_attempt = time.time()
            try:
                cookies = await asyncio.to_thread(
                    _locked_refresh, visible, config.COOKIE_SETTLE_SECONDS, config.COOKIE_SIGNIN_SECONDS, platform
                )
                if not cookies:
                    raise CookieRefreshError("The browser returned no cookies.")
                count = write_netscape(cookies, config.cookie_file(platform))
            except CookieRefreshError as e:
                site.last_error = str(e)
                raise
            except Exception as e:
                site.last_error = f"Cookie refresh failed: {e}"
                raise CookieRefreshError(site.last_error) from e
            site.last_error = None
            site.last_count = count
            site.generation += 1
            return count

    async def ensure_fresh(self, platform: str = "douyin") -> None:
        """Call before looking up a link: refresh first if the cookies are missing or old."""
        site = self._site(platform)
        if site.lock.locked():                      # a refresh is already running: just wait for it
            async with site.lock:
                return
        if not self._can_auto() or not self.status(platform)["stale"] or self._cooling_down(site):
            return
        try:
            await self.refresh(platform=platform)
        except CookieRefreshError:
            pass                                    # keep going with whatever cookies exist

    async def refresh_after_failure(self, seen_generation: int, platform: str = "douyin") -> bool:
        """After a cookie-style failure: True if fresh cookies are now in place, so retrying makes sense."""
        if not self._can_auto():
            return False
        site = self._site(platform)
        if site.lock.locked():
            async with site.lock:
                pass
        if site.generation != seen_generation:
            return True                             # cookies were refreshed after this attempt began
        if self._cooling_down(site):
            return False                            # we refreshed very recently; don't loop
        try:
            await self.refresh(platform=platform)
            return True
        except CookieRefreshError:
            return False