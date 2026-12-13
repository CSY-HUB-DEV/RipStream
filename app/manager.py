"""Job manager (step 1): a simple in-memory queue.

Right now: links are resolved immediately, downloads run MAX_CONCURRENT at a
time. Step 2 replaces the single semaphore with the two-lane (small/large)
queue; the Job model and API stay the same.
"""
from __future__ import annotations

import asyncio
import uuid
from typing import Dict

import httpx

from . import config, settings
from .downloader import download_file, safe_filename, unique_path
from .errors import ExtractionError
from .extractors import douyin
from .models import Job, JobStatus, MediaInfo


class JobManager:
    def __init__(self) -> None:
        self.jobs: Dict[str, Job] = {}
        self._media: Dict[str, MediaInfo] = {}
        self._decisions: Dict[str, asyncio.Event] = {}
        self._accept_wm: Dict[str, bool] = {}
        self._sem = asyncio.Semaphore(config.MAX_CONCURRENT)
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=120.0))

    async def close(self) -> None:
        await self._client.aclose()

    # ------------------------------------------------------------ public
    def submit(self, text: str) -> Job:
        job = Job(id=uuid.uuid4().hex[:10], input=text)
        self.jobs[job.id] = job
        self._decisions[job.id] = asyncio.Event()
        asyncio.create_task(self._run(job))
        return job

    def accept_watermarked(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status != JobStatus.NEEDS_DECISION:
            raise ValueError("This job is not waiting for a watermark decision.")
        self._accept_wm[job_id] = True
        self._decisions[job_id].set()
        return job

    def skip_watermarked(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status != JobStatus.NEEDS_DECISION:
            raise ValueError("This job is not waiting for a watermark decision.")
        job.status = JobStatus.FAILED
        job.error = "Skipped: watermark could not be removed."
        self._decisions[job_id].set()
        return job

    # ------------------------------------------------------------ internals
    async def _run(self, job: Job) -> None:
        try:
            job.status = JobStatus.RESOLVING
            media = await douyin.extract(job.input, config.DOUYIN_COOKIES)
            self._media[job.id] = media
            job.platform, job.title, job.author = media.platform, media.title, media.author
            job.watermark_free = media.watermark_free

            suffix = ""
            if not media.watermark_free:
                # Only a watermarked file exists: flag it and WAIT for the user.
                # (Does not hold a download slot, so other jobs keep going.)
                job.status = JobStatus.NEEDS_DECISION
                await self._decisions[job.id].wait()
                if job.status == JobStatus.FAILED:  # user chose to skip
                    return
                suffix = "_watermarked"

            async with self._sem:
                job.status = JobStatus.DOWNLOADING
                name = safe_filename(media.title, media.media_id, suffix)
                dest = unique_path(settings.get_download_dir(), name)
                job.filename = dest.name
                job.path = str(dest.resolve())

                def progress(done: int, total):
                    job.bytes_done, job.bytes_total = done, total

                await download_file(self._client, media.url, dest, media.headers, progress)
            job.status = JobStatus.DONE
        except ExtractionError as e:
            job.status, job.error = JobStatus.FAILED, str(e)
        except Exception as e:  # network drop etc. -> mark failed, user retries manually
            job.status, job.error = JobStatus.FAILED, f"Download failed: {e}"
