from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from pydantic import BaseModel


class JobStatus(str, Enum):
    QUEUED = "queued"
    RESOLVING = "resolving"
    NEEDS_DECISION = "needs_decision"  # watermark could not be removed
    DOWNLOADING = "downloading"
    DONE = "done"
    FAILED = "failed"


@dataclass
class MediaInfo:
    platform: str
    media_id: str
    title: str
    author: str
    url: str                      # direct media URL
    watermark_free: bool          # False => only a watermarked file was found
    headers: dict = field(default_factory=dict)


class Job(BaseModel):
    id: str
    input: str
    status: JobStatus = JobStatus.QUEUED
    platform: Optional[str] = None
    title: Optional[str] = None
    author: Optional[str] = None
    watermark_free: Optional[bool] = None
    filename: Optional[str] = None
    path: Optional[str] = None      # full location of the saved file
    bytes_done: int = 0
    bytes_total: Optional[int] = None
    error: Optional[str] = None


class JobRequest(BaseModel):
    # Accepts a plain link OR the full "share text" Douyin copies to your clipboard.
    url: str


class SettingsUpdate(BaseModel):
    download_dir: str
