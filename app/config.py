"""Central settings. Override any of these with environment variables."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Everything downloads into ONE flat folder (by design, for now).
# The folder in use is decided by app/settings.py:
#   DOWNLOAD_DIR env var  >  settings.json (saved via the API)  >  this default.
DEFAULT_DOWNLOAD_DIR = BASE_DIR / "downloads"
SETTINGS_FILE = Path(os.getenv("SETTINGS_FILE", BASE_DIR / "settings.json"))
# Remembers what you have downloaded (used to warn about duplicates).
HISTORY_FILE = Path(os.getenv("HISTORY_FILE", BASE_DIR / "history.json"))

# Optional Netscape-format cookies.txt exported from your browser.
DOUYIN_COOKIES = Path(os.getenv("DOUYIN_COOKIES", BASE_DIR / "cookies" / "douyin.txt"))

# SAFETY: keep 127.0.0.1 (this computer only). The tool has NO login.
# Only change HOST after you have added authentication.
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8003"))

# ---- Queue (step 2) -------------------------------------------------------
# Two lanes: files smaller than LARGE_FILE_MB use the "small" lane (several at
# once); bigger files, or files whose size is unknown, use the "large" lane
# (one at a time by default).
LARGE_FILE_MB = int(os.getenv("LARGE_FILE_MB", "500"))
MAX_SMALL_CONCURRENT = int(os.getenv("MAX_SMALL_CONCURRENT", "4"))
MAX_LARGE_CONCURRENT = int(os.getenv("MAX_LARGE_CONCURRENT", "1"))
# How many links are "looked up" at the same time (kept low to avoid being rate-limited).
MAX_RESOLVE_CONCURRENT = int(os.getenv("MAX_RESOLVE_CONCURRENT", "3"))
# Most links accepted in one bulk request.
MAX_BULK_LINKS = int(os.getenv("MAX_BULK_LINKS", "100"))

# ---- Automatic Douyin cookies ------------------------------------------------
# The tool can fetch fresh Douyin cookies itself with a hidden browser (needs Playwright).
COOKIES_AUTO_REFRESH = os.getenv("COOKIES_AUTO_REFRESH", "1").lower() not in ("0", "false", "no")
COOKIE_MAX_AGE_HOURS = float(os.getenv("COOKIE_MAX_AGE_HOURS", "12"))    # older than this counts as stale
COOKIE_RETRY_MINUTES = float(os.getenv("COOKIE_RETRY_MINUTES", "10"))    # minimum gap between automatic attempts
COOKIE_SETTLE_SECONDS = float(os.getenv("COOKIE_SETTLE_SECONDS", "8"))   # how long the hidden browser waits on douyin.com
COOKIE_SIGNIN_SECONDS = int(os.getenv("COOKIE_SIGNIN_SECONDS", "600"))   # longest the visible window may stay open
COOKIE_PROFILE_DIR = Path(os.getenv("COOKIE_PROFILE_DIR", BASE_DIR / "cookies" / "browser-profile"))
# Douyin picture posts: also open the full web page in the browser to find live-photo video clips (adds ~15 s per post).
DOUYIN_LIVE_LOOKUP = os.getenv("DOUYIN_LIVE_LOOKUP", "1").lower() not in ("0", "false", "no")

# Sites where you can sign in through a browser window opened by the tool.
COOKIE_SITE_URLS = {
    "douyin": "https://www.douyin.com/",
    # RedNote is the international name. In mainland China use https://www.xiaohongshu.com/
    "xiaohongshu": os.getenv("XIAOHONGSHU_SIGNIN_URL", "https://www.rednote.com/"),
}


def profile_dir(platform: str) -> Path:
    """Each site gets its own separate browser profile, so logins never mix."""
    if platform == "douyin":
        return COOKIE_PROFILE_DIR
    return COOKIE_PROFILE_DIR.parent / f"browser-profile-{platform}"


def cookie_file(platform: str) -> Path:
    """Where this platform's optional cookies.txt lives (e.g. cookies/bilibili.txt)."""
    if platform == "douyin":
        return DOUYIN_COOKIES
    return Path(os.getenv(f"{platform.upper()}_COOKIES", BASE_DIR / "cookies" / f"{platform}.txt"))