"""Job manager (step 4): two-lane queue, per-item controls, duplicate detection.

Life of a job:
  queued -> resolving -> (duplicate) -> (needs_decision) -> waiting -> downloading -> done
                  any active state -> paused / cancelled / failed
  paused -> (resume) -> queued ...   failed / cancelled -> (retry) -> queued ...
  duplicate -> (download again) continues, or (skip) -> skipped

* Looking up links is limited (MAX_RESOLVE_CONCURRENT) so a big paste doesn't
  hammer the platform.
* After lookup we ask the server for the file size and pick a lane:
    - small lane: files under LARGE_FILE_MB, MAX_SMALL_CONCURRENT at once
    - large lane: big or unknown-size files, MAX_LARGE_CONCURRENT (default 1) at once
* Pause stops the download and keeps the partial `.part` file; resume continues
  from that byte. Cancel stops it and deletes the partial file.
* Retry re-queues the SAME job straight away. It only waits for a free slot in
  its lane, never for the other videos to finish.
* A video you already downloaded (remembered in history.json, or earlier in this
  list) is flagged `duplicate` and waits for your choice. Jobs waiting for a
  decision hold no download slot.
* Each job is its own task: one failure never affects the others.
"""
from __future__ import annotations

import asyncio
import glob
import re
import uuid
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Set

import httpx

from . import config, history, settings
from .downloader import download_file, probe_size, safe_filename, unique_path
from .cookies import CookieManager
from .errors import ExtractionError
from . import extractors
from .extractors import douyin
from .extractors.xiaohongshu import LoginRequired
from .gallery import plan_names, sniff_extension
from .ytdlp_download import download_with_ytdlp
from .models import Job, JobStatus, MediaInfo

S = JobStatus
PAUSABLE = {S.QUEUED, S.RESOLVING, S.WAITING, S.DOWNLOADING}
CANCELLABLE = {S.QUEUED, S.RESOLVING, S.NEEDS_DECISION, S.DUPLICATE, S.WAITING, S.DOWNLOADING, S.PAUSED}
RETRYABLE = {S.FAILED, S.CANCELLED}
REMOVABLE = {S.DONE, S.SKIPPED, S.CANCELLED, S.FAILED}
CLEARABLE = {S.DONE, S.SKIPPED, S.CANCELLED}           # "Clear finished" (failed ones stay for retry)
# Earlier jobs in this list in these states make a later identical video a duplicate.
EARLIER_COPY_STATES = {S.WAITING, S.DOWNLOADING, S.PAUSED, S.NEEDS_DECISION, S.DUPLICATE, S.DONE}


def choose_lane(size: int | None) -> str:
    """Unknown size is treated as large: the safe choice."""
    if size is not None and size < config.LARGE_FILE_MB * 1024 * 1024:
        return "small"
    return "large"


def leftover_files(final: Path) -> List[Path]:
    """Unfinished pieces of a download: .part files and yt-dlp's separate video/audio files.
    Never includes the finished file itself."""
    found: List[Path] = []
    try:
        for f in final.parent.glob(glob.escape(final.with_suffix("").name) + ".*"):
            name = f.name
            if f != final and (name.endswith((".part", ".ytdl")) or ".part-" in name
                               or re.search(r"\.f[\w-]+\.\w+$", name)):
                found.append(f)
    except OSError:
        pass
    return found


def looks_like_cookie_problem(error: Exception) -> bool:
    """Douyin's usual way of saying 'your cookies are missing or stale'."""
    text = str(error).lower()
    return any(word in text for word in ("cookie", "share page", "403", "captcha"))


class JobManager:
    def __init__(self) -> None:
        self.jobs: Dict[str, Job] = {}
        self._seq = 0
        self._media: Dict[str, MediaInfo] = {}
        self._decisions: Dict[str, asyncio.Event] = {}       # watermark choice
        self._dup_decisions: Dict[str, asyncio.Event] = {}   # duplicate choice
        self._accepted_wm: Set[str] = set()
        self._accepted_dup: Set[str] = set()
        self._intent: Dict[str, str] = {}         # "pause" / "cancel" requested for a job
        self._job_tasks: Dict[str, asyncio.Task] = {}
        self._reserved: Set[str] = set()          # file names being written right now
        self._tasks: Set[asyncio.Task] = set()    # keep references so tasks aren't garbage-collected
        self._resolve_sem = asyncio.Semaphore(config.MAX_RESOLVE_CONCURRENT)
        self.cookies = CookieManager()
        self._lane_sem = {
            "small": asyncio.Semaphore(config.MAX_SMALL_CONCURRENT),
            "large": asyncio.Semaphore(config.MAX_LARGE_CONCURRENT),
        }
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=120.0))

    async def close(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        await self._client.aclose()

    # ------------------------------------------------------------ starting jobs
    def _start(self, job: Job) -> None:
        """(Re)start a job's background task. Waits for any previous task of the same job to unwind first."""
        previous = self._job_tasks.get(job.id)
        self._decisions[job.id] = asyncio.Event()
        self._dup_decisions[job.id] = asyncio.Event()
        self._intent.pop(job.id, None)
        job.duplicate_of = None
        task = asyncio.create_task(self._run(job, previous))
        self._job_tasks[job.id] = task
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def submit(self, text: str) -> Job:
        self._seq += 1
        job = Job(id=uuid.uuid4().hex[:10], seq=self._seq, input=text)
        self.jobs[job.id] = job
        self._start(job)
        return job

    def submit_many(self, texts: List[str]) -> List[Job]:
        seen: Set[str] = set()
        jobs = []
        for text in texts:
            text = text.strip()
            if not text or text in seen:
                continue
            seen.add(text)
            jobs.append(self.submit(text))
        return jobs

    # ------------------------------------------------------------ watermark / duplicate decisions
    def accept_watermarked(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status != S.NEEDS_DECISION:
            raise ValueError("This job is not waiting for a watermark decision.")
        self._accepted_wm.add(job_id)
        self._decisions[job_id].set()
        return job

    def skip_watermarked(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status != S.NEEDS_DECISION:
            raise ValueError("This job is not waiting for a watermark decision.")
        job.status = S.FAILED
        job.error = "Skipped: watermark could not be removed."
        self._decisions[job_id].set()
        return job

    def download_again(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status != S.DUPLICATE:
            raise ValueError("This job is not waiting for a duplicate decision.")
        self._accepted_dup.add(job_id)
        job.duplicate_of = None
        self._dup_decisions[job_id].set()
        return job

    def skip_duplicate(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status != S.DUPLICATE:
            raise ValueError("This job is not waiting for a duplicate decision.")
        job.status = S.SKIPPED
        self._dup_decisions[job_id].set()
        return job

    # ------------------------------------------------------------ pause / resume / cancel / retry
    def _stop_task(self, job: Job, intent: str) -> bool:
        """Ask the job's task to stop. Returns True if a live task was cancelled."""
        self._intent[job.id] = intent
        task = self._job_tasks.get(job.id)
        if task and not task.done():
            task.cancel()
            return True
        return False

    def pause(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status not in PAUSABLE:
            raise ValueError(f"A job that is '{job.status.value}' cannot be paused.")
        job.status = S.PAUSED
        self._stop_task(job, "pause")      # frees its download slot straight away
        return job

    def resume(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status != S.PAUSED:
            raise ValueError("Only a paused job can be resumed.")
        job.status = S.QUEUED
        job.error = None
        self._start(job)                   # continues from the partial file
        return job

    def cancel(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status not in CANCELLABLE:
            raise ValueError(f"A job that is '{job.status.value}' cannot be cancelled.")
        job.status = S.CANCELLED
        job.error = None
        job.duplicate_of = None
        if not self._stop_task(job, "cancel"):
            self._cleanup_part(job)        # nothing running, so delete the partial file now
        return job

    def retry(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status not in RETRYABLE:
            raise ValueError("Only a failed or cancelled job can be retried.")
        job.status = S.QUEUED
        job.error = None
        self._start(job)
        return job

    def retry_failed(self) -> List[Job]:
        """Retry every failed job at once. Running downloads are not touched."""
        return [self.retry(j.id) for j in list(self.jobs.values()) if j.status == S.FAILED]

    # ------------------------------------------------------------ tidying the list
    def _forget(self, job_id: str) -> None:
        for table in (self.jobs, self._media, self._decisions, self._dup_decisions,
                      self._intent, self._job_tasks):
            table.pop(job_id, None)
        self._accepted_wm.discard(job_id)
        self._accepted_dup.discard(job_id)

    def remove(self, job_id: str) -> None:
        """Take one finished/failed/cancelled job off the list. Downloaded files are never touched."""
        job = self.jobs[job_id]
        if job.status not in REMOVABLE:
            raise ValueError(f"A job that is '{job.status.value}' cannot be removed. Cancel it first.")
        if job.status in (S.FAILED, S.CANCELLED):
            self._cleanup_part(job)        # you gave up on it, so drop the partial file too
        self._forget(job_id)

    def clear_finished(self) -> int:
        """Remove done, skipped and cancelled jobs from the list (failed ones stay so you can retry)."""
        ids = [j.id for j in self.jobs.values() if j.status in CLEARABLE]
        for job_id in ids:
            self._forget(job_id)
        return len(ids)

    def summary(self) -> dict:
        counts = Counter(j.status.value for j in self.jobs.values())
        return {
            "jobs_by_status": dict(counts),
            "lanes": {
                "small": {"max_parallel": config.MAX_SMALL_CONCURRENT},
                "large": {"max_parallel": config.MAX_LARGE_CONCURRENT},
            },
            "large_file_threshold_mb": config.LARGE_FILE_MB,
        }

    # ------------------------------------------------------------ internals
    @staticmethod
    def _part_of(job: Job) -> Optional[Path]:
        return Path(job.path + ".part") if job.path else None

    def _cleanup_part(self, job: Job) -> None:
        bases = [Path(f) for f in job.files] or ([Path(job.path)] if job.path else [])
        for base in bases:                       # a gallery has several files; finished ones are kept
            for piece in leftover_files(base):
                try:
                    piece.unlink()
                except OSError:
                    pass  # best effort; a leftover piece is harmless
        job.bytes_done = 0

    def _pick_destination(self, job: Job, media: MediaInfo, suffix: str) -> Path:
        # Continue an earlier partial download into the same file if there is one.
        if job.path:
            previous = Path(job.path)
            part = Path(job.path + ".part")
            if part.exists() and not previous.exists() and previous.name not in self._reserved:
                return previous
        name = safe_filename(media.title, media.media_id, suffix, media.ext)
        return unique_path(settings.get_download_dir(), name, self._reserved)

    def _find_duplicate(self, job: Job, media: MediaInfo) -> Optional[str]:
        """Where an earlier copy of this video is, or None. Earlier means: on disk, or added earlier in this list."""
        rec = history.find(media.platform, media.media_id)
        if rec:
            return rec["path"]
        for other in self.jobs.values():
            if (other.id != job.id and other.seq < job.seq
                    and other.platform == media.platform and other.media_id == media.media_id
                    and other.status in EARLIER_COPY_STATES):
                return other.path or "an earlier link in this list"
        return None

    async def _extract_other(self, platform: str, url: str) -> MediaInfo:
        """Look up a non-Douyin link. If the site wants a login and you signed in through the browser
        window earlier, renew the cookies from that saved login once and try again."""
        generation = self.cookies.generation_of(platform)
        try:
            return await extractors.extract_other(platform, url)
        except LoginRequired:
            if platform in config.COOKIE_SITE_URLS and await self.cookies.refresh_after_failure(generation, platform):
                return await extractors.extract_other(platform, url)
            raise

    async def _extract(self, text: str) -> MediaInfo:
        """Look up a link. Links from other platforms go to their own extractor. For Douyin, keeps the
        cookies fresh: before the lookup if they are old, and once more (with one retry) if the lookup
        fails the way stale cookies usually fail."""
        found = extractors.detect(text)
        if found and found[0] != "douyin":
            return await self._extract_other(found[0], found[1])
        # Douyin links, and anything unrecognised (Douyin's error message lists what is supported)
        await self.cookies.ensure_fresh()
        generation = self.cookies.generation
        try:
            return await douyin.extract(text, config.DOUYIN_COOKIES)
        except ExtractionError as e:
            if looks_like_cookie_problem(e) and await self.cookies.refresh_after_failure(generation):
                return await douyin.extract(text, config.DOUYIN_COOKIES)
            raise

    async def _download_gallery(self, job: Job, media: MediaInfo, suffix: str) -> None:
        """Save every picture (and live-photo clip) of a post, one after another.
        Files that are already finished are skipped, so pause, retry and resume continue where they stopped."""
        if media.items and len(job.files) == len(media.items):
            dests = [Path(f) for f in job.files]
        else:
            dests = plan_names(settings.get_download_dir(), media.title, media.media_id, suffix, media.items, self._reserved)
        names = [d.name for d in dests]
        self._reserved.update(names)
        try:
            job.files = [str(d.resolve()) for d in dests]
            job.path, job.filename = job.files[0], dests[0].name
            job.items_total = len(dests)
            job.items_done = sum(1 for d in dests if d.exists())
            finished_bytes = sum(d.stat().st_size for d in dests if d.exists())
            job.bytes_done = finished_bytes
            for i, item in enumerate(media.items):
                dest = dests[i]
                if dest.exists():
                    continue                                   # finished earlier
                headers = {**media.headers, **item.headers}

                def progress(done: int, total, base=finished_bytes):
                    job.bytes_done = base + done

                await download_file(self._client, item.url, dest, headers, progress)
                if item.kind == "image":                       # the address can lie about the type: look at the file
                    real = sniff_extension(dest)
                    if real and real != dest.suffix.lower():
                        fixed = dest.with_suffix(real)
                        if not fixed.exists():
                            dest.rename(fixed)
                            dest = fixed
                dests[i] = dest
                job.files[i] = str(dest.resolve())
                if i == 0:
                    job.path, job.filename = job.files[0], dest.name
                finished_bytes += dest.stat().st_size
                job.items_done += 1
        finally:
            self._reserved.difference_update(names)

    async def _run(self, job: Job, previous: Optional[asyncio.Task] = None) -> None:
        reserved_name = None
        try:
            if previous is not None and not previous.done():
                await asyncio.wait([previous])   # let the old run finish unwinding first

            # 1) look up the link and the file size (limited parallelism)
            async with self._resolve_sem:
                job.status = S.RESOLVING
                media = await self._extract(job.input)
                size = media.size_hint if media.kind in ("ytdlp", "gallery") else await probe_size(self._client, media.url, media.headers)
            self._media[job.id] = media
            job.platform, job.title, job.author = media.platform, media.title, media.author
            job.media_id = media.media_id
            job.watermark_free = media.watermark_free
            job.bytes_total = None if media.kind == "gallery" else size      # a gallery's size is only an estimate
            job.kind = "gallery" if media.kind == "gallery" else "video"
            job.items_total = len(media.items)
            job.lane = choose_lane(size)

            # 2) already downloaded? ask once (holds no download slot)
            if job.id not in self._accepted_dup:
                where = self._find_duplicate(job, media)
                if where:
                    job.duplicate_of = where
                    job.status = S.DUPLICATE
                    await self._dup_decisions[job.id].wait()
                    if job.status == S.SKIPPED:
                        return

            # 3) watermark decision (holds no download slot; asked only once per job)
            suffix = "" if media.watermark_free else "_watermarked"
            if not media.watermark_free and job.id not in self._accepted_wm:
                job.status = S.NEEDS_DECISION
                await self._decisions[job.id].wait()
                if job.status == S.FAILED:  # user chose to skip
                    return

            # 4) wait for a free slot in this job's lane, then download
            job.status = S.WAITING
            async with self._lane_sem[job.lane]:
                job.status = S.DOWNLOADING
                if media.kind == "gallery":
                    await self._download_gallery(job, media, suffix)
                else:
                    dest = self._pick_destination(job, media, suffix)
                    reserved_name = dest.name
                    self._reserved.add(reserved_name)
                    job.filename = dest.name
                    job.path = str(dest.resolve())
                    part = dest.with_name(dest.name + ".part")
                    job.bytes_done = part.stat().st_size if part.exists() else 0

                    def progress(done: int, total):
                        job.bytes_done = done
                        if total:
                            job.bytes_total = total

                    if media.kind == "ytdlp":
                        finished = await download_with_ytdlp(media, dest, progress)
                        if finished != dest:                 # yt-dlp may end up with another extension
                            job.filename, job.path = finished.name, str(finished.resolve())
                    else:
                        await download_file(self._client, media.url, dest, media.headers, progress)
            history.record(media.platform, media.media_id, media.title, job.path)
            job.status = S.DONE
        except asyncio.CancelledError:
            intent = self._intent.get(job.id)
            if intent == "cancel":
                job.status = S.CANCELLED
                self._cleanup_part(job)
                return
            if intent == "pause":
                job.status = S.PAUSED
                return
            raise                              # real shutdown
        except ExtractionError as e:
            job.status, job.error = S.FAILED, str(e)
        except Exception as e:  # network drop etc. -> mark failed, user retries
            job.status, job.error = S.FAILED, f"Download failed: {e}"
        finally:
            if reserved_name:
                self._reserved.discard(reserved_name)