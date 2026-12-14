from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel


class JobStatus(str, Enum):
    QUEUED = "queued"                  # waiting to be looked up
    RESOLVING = "resolving"            # finding the real video address and size
    NEEDS_DECISION = "needs_decision"  # watermark could not be removed
    WAITING = "waiting"                # ready, waiting for a free download slot
    DOWNLOADING = "downloading"
    PAUSED = "paused"                  # stopped by you; the partial file is kept
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"            # stopped by you; the partial file is deleted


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
    lane: Optional[str] = None      # "small" or "large" (decided from the file size)
    filename: Optional[str] = None
    path: Optional[str] = None      # full location of the saved file
    bytes_done: int = 0
    bytes_total: Optional[int] = None
    error: Optional[str] = None


class JobRequest(BaseModel):
    # Accepts a plain link OR the full "share text" Douyin copies to your clipboard.
    url: str


class BulkRequest(BaseModel):
    # Each entry is a link or a full share text. Duplicates and blanks are ignored.
    urls: List[str]


class SettingsUpdate(BaseModel):
    download_dir: str