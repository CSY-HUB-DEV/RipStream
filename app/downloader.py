"""Streaming, resumable file download.

Design for huge files (5GB+):
- Data is streamed in 1 MiB chunks straight to disk; memory use stays tiny.
- Bytes go to `<name>.part` and the file is renamed only when complete, so a
  crash never leaves a half-file that looks finished.
- If a `.part` file exists, we ask the server to continue from that byte
  (HTTP Range). Step 3 builds pause/cancel on top of this.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Iterable, Optional

import httpx

CHUNK = 1024 * 1024  # 1 MiB
_BAD_CHARS = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def safe_filename(title: str, media_id: str, suffix: str = "", ext: str = ".mp4") -> str:
    stem = _BAD_CHARS.sub("_", title).strip(" ._")[:60] or "media"
    return f"{stem}_{media_id}{suffix}{ext}"


def unique_path(folder: Path, name: str, taken: Iterable[str] = ()) -> Path:
    """Never overwrite: add (1), (2)... if the name exists or is being downloaded right now.

    `taken` holds names other jobs are currently writing, so two jobs for the same
    video can't write into the same file at the same time.
    """
    taken = set(taken)
    path = folder / name
    n = 1
    while path.exists() or path.name in taken:
        path = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    return path


async def probe_size(client: httpx.AsyncClient, url: str, headers: dict) -> Optional[int]:
    """Ask the server how big the file is, without downloading it. None if unknown."""
    try:
        async with client.stream(
            "GET", url, headers={**headers, "Range": "bytes=0-0"}, follow_redirects=True
        ) as r:
            cr = r.headers.get("content-range")  # "bytes 0-0/12345"
            if cr and "/" in cr and cr.rsplit("/", 1)[1].isdigit():
                return int(cr.rsplit("/", 1)[1])
            cl = r.headers.get("content-length", "")
            if r.status_code == 200 and cl.isdigit():
                return int(cl)
    except httpx.HTTPError:
        pass
    return None


async def download_file(
    client: httpx.AsyncClient,
    url: str,
    dest: Path,
    headers: dict,
    on_progress: Optional[Callable[[int, Optional[int]], None]] = None,
) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    existing = part.stat().st_size if part.exists() else 0

    req_headers = dict(headers)
    if existing:
        req_headers["Range"] = f"bytes={existing}-"

    async with client.stream("GET", url, headers=req_headers, follow_redirects=True) as r:
        if r.status_code == 416 and existing:  # already have everything
            part.rename(dest)
            return dest
        if r.status_code not in (200, 206):
            raise RuntimeError(f"Server answered HTTP {r.status_code}")

        if r.status_code == 200 and existing:  # server ignored Range: start over
            existing = 0
            mode = "wb"
        else:
            mode = "ab" if existing else "wb"

        total: Optional[int] = None
        cr = r.headers.get("content-range")  # "bytes 100-999/1000"
        if cr and "/" in cr and cr.rsplit("/", 1)[1].isdigit():
            total = int(cr.rsplit("/", 1)[1])
        elif r.headers.get("content-length", "").isdigit():
            total = existing + int(r.headers["content-length"])

        done = existing
        with open(part, mode) as f:
            async for chunk in r.aiter_bytes(CHUNK):
                f.write(chunk)
                done += len(chunk)
                if on_progress:
                    on_progress(done, total)

    part.rename(dest)
    return dest