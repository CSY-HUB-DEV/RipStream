"""Central settings. Override any of these with environment variables."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

# Everything downloads into ONE flat folder (by design, for now).
# The folder in use is decided by app/settings.py:
#   DOWNLOAD_DIR env var  >  settings.json (saved via the API)  >  this default.
DEFAULT_DOWNLOAD_DIR = BASE_DIR / "downloads"
SETTINGS_FILE = Path(os.getenv("SETTINGS_FILE", BASE_DIR / "settings.json"))

# Optional Netscape-format cookies.txt exported from your browser.
DOUYIN_COOKIES = Path(os.getenv("DOUYIN_COOKIES", BASE_DIR / "cookies" / "douyin.txt"))

# SAFETY: keep 127.0.0.1 (this computer only). The tool has NO login.
# Only change HOST after you have added authentication.
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8003"))

# How many downloads run at once (step 2 replaces this with the two-lane queue).
MAX_CONCURRENT = int(os.getenv("MAX_CONCURRENT", "1"))
