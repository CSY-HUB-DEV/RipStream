"""Remembers what you have downloaded, so the same video can be flagged as a duplicate.

Stored in history.json (git-ignored). An entry only counts as a duplicate while
its file still exists on disk: if you delete the video, downloading it again is fine.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import config


def _key(platform: str, media_id: str) -> str:
    return f"{platform}:{media_id}"


def _load() -> dict:
    try:
        data = json.loads(config.HISTORY_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {}


def find(platform: str, media_id: str) -> Optional[dict]:
    rec = _load().get(_key(platform, media_id))
    if rec and rec.get("path") and Path(rec["path"]).exists():
        return rec
    return None


def record(platform: str, media_id: str, title: str, path: str) -> None:
    """Best effort: a history problem must never fail a download."""
    try:
        data = _load()
        data[_key(platform, media_id)] = {
            "title": title,
            "path": path,
            "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        tmp = config.HISTORY_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, config.HISTORY_FILE)
    except OSError:
        pass