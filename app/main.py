import shutil
from contextlib import asynccontextmanager
from typing import List

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config, settings
from .cookies import CookieRefreshError
from .extractors import LABELS as PLATFORM_LABELS
from .manager import JobManager
from .models import BulkRequest, Job, JobRequest, SettingsUpdate


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.get_download_dir().mkdir(parents=True, exist_ok=True)
    app.state.manager = JobManager()
    yield
    await app.state.manager.close()


app = FastAPI(title="Media Downloader", version="0.4.0", lifespan=lifespan)

STATIC_DIR = Path(__file__).resolve().parent / "static"


class NoCacheStatic(StaticFiles):
    """Always re-check files, so an updated page shows up after you replace it."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", NoCacheStatic(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


def _mgr(app_: FastAPI) -> JobManager:
    return app_.state.manager


@app.get("/api/health")
async def health():
    return {
        "ok": True,
        "download_dir": str(settings.get_download_dir().resolve()),
        "douyin_cookies_found": config.DOUYIN_COOKIES.exists(),
        "max_bulk_links": config.MAX_BULK_LINKS,
        "platforms": list(PLATFORM_LABELS.values()),
        "ffmpeg_found": shutil.which("ffmpeg") is not None,
    }


@app.post("/api/jobs", response_model=Job)
async def create_job(req: JobRequest):
    """Start a download. `url` may be a link or the whole Douyin share text."""
    return _mgr(app).submit(req.url)


@app.post("/api/jobs/bulk", response_model=List[Job])
async def create_jobs_bulk(req: BulkRequest):
    """Start many downloads at once. Each entry is a link or a full share text."""
    if len(req.urls) > config.MAX_BULK_LINKS:
        raise HTTPException(
            400, f"Too many links in one request (max {config.MAX_BULK_LINKS}). Send them in batches."
        )
    jobs = _mgr(app).submit_many(req.urls)
    if not jobs:
        raise HTTPException(400, "No links found in the request.")
    return jobs


def _cookie_platform(platform: str) -> str:
    if platform not in config.COOKIE_SITE_URLS:
        raise HTTPException(400, "Browser sign-in is available for: " + ", ".join(config.COOKIE_SITE_URLS) + ".")
    return platform


@app.get("/api/cookies")
async def cookie_status(platform: str = "douyin"):
    """How fresh the saved cookies are, and whether browser refresh / sign-in is available."""
    return _mgr(app).cookies.status(_cookie_platform(platform))


@app.post("/api/cookies/refresh")
async def refresh_cookies(visible: bool = False, platform: str = "douyin"):
    """Get cookies with a real browser. visible=true opens a window so you can log in or solve a
    check; close the window when done."""
    platform = _cookie_platform(platform)
    try:
        count = await _mgr(app).cookies.refresh(visible=visible, platform=platform)
    except CookieRefreshError as e:
        raise HTTPException(500, str(e))
    return {**_mgr(app).cookies.status(platform), "cookie_count": count}


@app.get("/api/queue")
async def queue_summary():
    """How many jobs are in each state, and the queue limits in use."""
    return _mgr(app).summary()


@app.get("/api/jobs", response_model=List[Job])
async def list_jobs():
    return list(_mgr(app).jobs.values())


@app.get("/api/jobs/{job_id}", response_model=Job)
async def get_job(job_id: str):
    job = _mgr(app).jobs.get(job_id)
    if not job:
        raise HTTPException(404, "No such job")
    return job


def _act(job_id: str, action):
    """Run a manager action on a job: 404 if unknown, 409 if not allowed in its current state."""
    if job_id not in _mgr(app).jobs:
        raise HTTPException(404, "No such job")
    try:
        return action(job_id)
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/api/jobs/retry-failed", response_model=List[Job])
async def retry_failed():
    """Put every failed job back in the queue. Running downloads are not affected."""
    return _mgr(app).retry_failed()


@app.post("/api/jobs/{job_id}/accept-watermarked", response_model=Job)
async def accept_watermarked(job_id: str):
    return _act(job_id, _mgr(app).accept_watermarked)


@app.post("/api/jobs/{job_id}/skip", response_model=Job)
async def skip_watermarked(job_id: str):
    return _act(job_id, _mgr(app).skip_watermarked)


@app.post("/api/jobs/clear-finished")
async def clear_finished():
    """Remove done, skipped and cancelled jobs from the list. Files stay on disk."""
    return {"removed": _mgr(app).clear_finished()}


@app.post("/api/jobs/{job_id}/download-again", response_model=Job)
async def download_again(job_id: str):
    """For a duplicate: download it anyway (saved under a new name)."""
    return _act(job_id, _mgr(app).download_again)


@app.post("/api/jobs/{job_id}/skip-duplicate", response_model=Job)
async def skip_duplicate(job_id: str):
    """For a duplicate: don't download it."""
    return _act(job_id, _mgr(app).skip_duplicate)


@app.delete("/api/jobs/{job_id}")
async def remove_job(job_id: str):
    """Take a finished, failed or cancelled job off the list. Downloaded files stay on disk."""
    _act(job_id, _mgr(app).remove)
    return {"removed": job_id}


@app.post("/api/jobs/{job_id}/pause", response_model=Job)
async def pause_job(job_id: str):
    """Stop this download but keep what is already saved, so it can be resumed."""
    return _act(job_id, _mgr(app).pause)


@app.post("/api/jobs/{job_id}/resume", response_model=Job)
async def resume_job(job_id: str):
    """Continue a paused download from where it stopped."""
    return _act(job_id, _mgr(app).resume)


@app.post("/api/jobs/{job_id}/cancel", response_model=Job)
async def cancel_job(job_id: str):
    """Stop this download for good and delete the partly downloaded file."""
    return _act(job_id, _mgr(app).cancel)


@app.post("/api/jobs/{job_id}/retry", response_model=Job)
async def retry_job(job_id: str):
    """Re-queue a failed or cancelled job immediately (same job, no re-pasting)."""
    return _act(job_id, _mgr(app).retry)


def _settings_view() -> dict:
    return {
        "download_dir": str(settings.get_download_dir().resolve()),
        "source": settings.download_dir_source(),
    }


@app.get("/api/settings")
async def get_settings():
    return _settings_view()


@app.put("/api/settings")
async def update_settings(body: SettingsUpdate):
    """Change where files are saved. Saved to settings.json, so it persists."""
    try:
        settings.set_download_dir(body.download_dir)
    except PermissionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _settings_view()


@app.delete("/api/settings/download-dir")
async def reset_download_dir():
    """Go back to the default ./downloads folder."""
    settings.reset_download_dir()
    return _settings_view()