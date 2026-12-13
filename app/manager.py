"""Job manager (step 2): parallel queue with a small-file lane and a large-file lane.

Life of a job:
  queued -> resolving -> (needs_decision) -> waiting -> downloading -> done / failed

* Looking up links is limited (MAX_RESOLVE_CONCURRENT) so a big paste doesn't
  hammer the platform.
* After lookup we ask the server for the file size and pick a lane:
    - small lane: files under LARGE_FILE_MB, MAX_SMALL_CONCURRENT at once
    - large lane: big or unknown-size files, MAX_LARGE_CONCURRENT (default 1) at once
  The lanes are independent, so a 5 GB download never blocks small files, and two
  huge files never compete for disk and bandwidth.
* A job waiting for your watermark decision holds no slot.
* Each job is its own task: one failure never affects the others.
"""
from __future__ import annotations

import asyncio
import uuid
from collections import Counter
from typing import Dict, List, Set

import httpx

from . import config, settings
from .downloader import download_file, probe_size, safe_filename, unique_path
from .errors import ExtractionError
from .extractors import douyin
from .models import Job, JobStatus, MediaInfo


def choose_lane(size: int | None) -> str:
    """Unknown size is treated as large: the safe choice."""
    if size is not None and size < config.LARGE_FILE_MB * 1024 * 1024:
        return "small"
    return "large"


class JobManager:
    def __init__(self) -> None:
        self.jobs: Dict[str, Job] = {}
        self._media: Dict[str, MediaInfo] = {}
        self._decisions: Dict[str, asyncio.Event] = {}
        self._reserved: Set[str] = set()          # file names being written right now
        self._tasks: Set[asyncio.Task] = set()    # keep references so tasks aren't garbage-collected
        self._resolve_sem = asyncio.Semaphore(config.MAX_RESOLVE_CONCURRENT)
        self._lane_sem = {
            "small": asyncio.Semaphore(config.MAX_SMALL_CONCURRENT),
            "large": asyncio.Semaphore(config.MAX_LARGE_CONCURRENT),
        }
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=120.0))

    async def close(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        await self._client.aclose()

    # ------------------------------------------------------------ public
    def submit(self, text: str) -> Job:
        job = Job(id=uuid.uuid4().hex[:10], input=text)
        self.jobs[job.id] = job
        self._decisions[job.id] = asyncio.Event()
        task = asyncio.create_task(self._run(job))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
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

    def accept_watermarked(self, job_id: str) -> Job:
        job = self.jobs[job_id]
        if job.status != JobStatus.NEEDS_DECISION:
            raise ValueError("This job is not waiting for a watermark decision.")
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
    async def _run(self, job: Job) -> None:
        reserved_name = None
        try:
            # 1) look up the link and the file size (limited parallelism)
            async with self._resolve_sem:
                job.status = JobStatus.RESOLVING
                media = await douyin.extract(job.input, config.DOUYIN_COOKIES)
                size = await probe_size(self._client, media.url, media.headers)
            self._media[job.id] = media
            job.platform, job.title, job.author = media.platform, media.title, media.author
            job.watermark_free = media.watermark_free
            job.bytes_total = size
            job.lane = choose_lane(size)

            # 2) watermark decision (holds no download slot)
            suffix = ""
            if not media.watermark_free:
                job.status = JobStatus.NEEDS_DECISION
                await self._decisions[job.id].wait()
                if job.status == JobStatus.FAILED:  # user chose to skip
                    return
                suffix = "_watermarked"

            # 3) wait for a free slot in this job's lane, then download
            job.status = JobStatus.WAITING
            async with self._lane_sem[job.lane]:
                job.status = JobStatus.DOWNLOADING
                name = safe_filename(media.title, media.media_id, suffix)
                dest = unique_path(settings.get_download_dir(), name, self._reserved)
                reserved_name = dest.name
                self._reserved.add(reserved_name)
                job.filename = dest.name
                job.path = str(dest.resolve())

                def progress(done: int, total):
                    job.bytes_done = done
                    if total:
                        job.bytes_total = total

                await download_file(self._client, media.url, dest, media.headers, progress)
            job.status = JobStatus.DONE
        except asyncio.CancelledError:
            raise
        except ExtractionError as e:
            job.status, job.error = JobStatus.FAILED, str(e)
        except Exception as e:  # network drop etc. -> mark failed, user retries manually
            job.status, job.error = JobStatus.FAILED, f"Download failed: {e}"
        finally:
            if reserved_name:
                self._reserved.discard(reserved_name)