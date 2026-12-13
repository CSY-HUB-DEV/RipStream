"""Persistent user settings (currently: where downloads are saved).

Priority:  DOWNLOAD_DIR environment variable  >  settings.json  >  ./downloads
Changes made through the API are written to settings.json, so they survive restarts.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import config


def _read() -> dict:
    try:
        return json.loads(config.SETTINGS_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _write(data: dict) -> None:
    config.SETTINGS_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def download_dir_source() -> str:
    if os.getenv("DOWNLOAD_DIR"):
        return "environment"
    if _read().get("download_dir"):
        return "settings.json"
    return "default"


def get_download_dir() -> Path:
    env = os.getenv("DOWNLOAD_DIR")
    if env:
        return Path(env).expanduser()
    saved = _read().get("download_dir")
    if saved:
        return Path(saved).expanduser()
    return config.DEFAULT_DOWNLOAD_DIR


def set_download_dir(raw: str) -> Path:
    """Validate, create and save a new download folder."""
    if os.getenv("DOWNLOAD_DIR"):
        raise PermissionError(
            "The DOWNLOAD_DIR environment variable is set and overrides this setting. "
            "Unset it first."
        )
    path = Path(raw.strip().strip('"').strip("'")).expanduser()
    if not path.is_absolute():
        raise ValueError(
            "Please give a full path, e.g. C:\\Users\\You\\Downloads\\media or /home/you/media"
        )
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_test"
        probe.write_text("ok")
        probe.unlink()
    except OSError as e:
        raise ValueError(f"Cannot write to that folder: {e}") from e
    data = _read()
    data["download_dir"] = str(path)
    _write(data)
    return path


def reset_download_dir() -> Path:
    data = _read()
    data.pop("download_dir", None)
    _write(data)
    return get_download_dir()
