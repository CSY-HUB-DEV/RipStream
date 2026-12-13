from contextlib import asynccontextmanager
from typing import List

from fastapi import FastAPI, HTTPException

from . import config, settings
from .manager import JobManager
from .models import BulkRequest, Job, JobRequest, SettingsUpdate


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.get_download_dir().mkdir(parents=True, exist_ok=True)
    app.state.manager = JobManager()
    yield
    await app.state.manager.close()


app = FastAPI(title="Media Downloader", version="0.1.0", lifespan=lifespan)


def _mgr(app_: FastAPI) -> JobManager:
    return app_.state.manager


@app.get("/api/health")
async def health():
    return {
        "ok": True,
        "download_dir": str(settings.get_download_dir().resolve()),
        "douyin_cookies_found": config.DOUYIN_COOKIES.exists(),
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


@app.post("/api/jobs/{job_id}/accept-watermarked", response_model=Job)
async def accept_watermarked(job_id: str):
    if job_id not in _mgr(app).jobs:
        raise HTTPException(404, "No such job")
    try:
        return _mgr(app).accept_watermarked(job_id)
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.post("/api/jobs/{job_id}/skip", response_model=Job)
async def skip_watermarked(job_id: str):
    if job_id not in _mgr(app).jobs:
        raise HTTPException(404, "No such job")
    try:
        return _mgr(app).skip_watermarked(job_id)
    except ValueError as e:
        raise HTTPException(409, str(e))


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