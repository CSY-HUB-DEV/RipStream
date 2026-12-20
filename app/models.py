from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel


class JobStatus(str, Enum):
    QUEUED = "queued"                  # waiting to be looked up
    RESOLVING = "resolving"            # finding the real video address and size
    NEEDS_DECISION = "needs_decision"  # watermark could not be removed
    DUPLICATE = "duplicate"            # already downloaded; waiting for your choice
    WAITING = "waiting"                # ready, waiting for a free download slot
    DOWNLOADING = "downloading"
    PAUSED = "paused"                  # stopped by you; the partial file is kept
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"            # stopped by you; the partial file is deleted
    SKIPPED = "skipped"                # you chose not to download a duplicate


@dataclass
class MediaInfo:
    platform: str
    media_id: str
    title: str
    author: str
    url: str                      # direct media URL
    watermark_free: bool          # False => only a watermarked file was found
    headers: dict = field(default_factory=dict)
    kind: str = "direct"          # "direct": one file URL.  "ytdlp": yt-dlp downloads it (e.g. separate video + audio)
    page_url: Optional[str] = None    # the page address yt-dlp is given when kind == "ytdlp"
    ext: str = ".mp4"
    cookies: Optional[str] = None     # cookies file used for the lookup (reused for the download)
    size_hint: Optional[int] = None   # file size in bytes when the platform tells us up front


class Job(BaseModel):
    id: str
    seq: int = 0                    # order the link was added (1, 2, 3...)
    input: str
    status: JobStatus = JobStatus.QUEUED
    platform: Optional[str] = None
    media_id: Optional[str] = None
    duplicate_of: Optional[str] = None   # where the earlier copy is, when status is "duplicate"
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