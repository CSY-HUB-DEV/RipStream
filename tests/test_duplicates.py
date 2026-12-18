"""Duplicate detection and tidying the list (remove / clear finished). Fake network only."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app import manager
from app.errors import ExtractionError
from app.main import app
from app.models import JobStatus as S
from app.models import MediaInfo


@pytest.fixture
def net(monkeypatch, tmp_path):
    """Fake network; every 'download' writes a tiny real file into the download folder."""
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))

    async def fake_extract(text, cookies):
        if "bad" in text:
            raise ExtractionError("boom")
        return MediaInfo("douyin", text.rsplit("/", 1)[-1], "title", "author", text, True, {})

    async def fake_probe(client, url, headers):
        return 1_000

    async def fake_download(client, url, dest, headers, on_progress=None):
        dest.write_bytes(b"video")
        return dest

    monkeypatch.setattr(manager.douyin, "extract", fake_extract)
    monkeypatch.setattr(manager, "probe_size", fake_probe)
    monkeypatch.setattr(manager, "download_file", fake_download)
    return tmp_path


async def wait_until(cond, timeout=3.0):
    for _ in range(int(timeout / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached in time")


def test_skip_duplicate_downloads_nothing(net):
    async def go():
        mgr = manager.JobManager()
        a = mgr.submit("http://x/v/1")
        await wait_until(lambda: a.status == S.DONE)
        b = mgr.submit("http://x/v/1")
        await wait_until(lambda: b.status == S.DUPLICATE)
        mgr.skip_duplicate(b.id)
        await asyncio.sleep(0.05)
        await mgr.close()
        return b

    b = asyncio.run(go())
    assert b.status == S.SKIPPED
    assert len(list(net.glob("*.mp4"))) == 1


def test_history_is_remembered_between_sessions(net):
    async def first():
        mgr = manager.JobManager()
        a = mgr.submit("http://x/v/2")
        await wait_until(lambda: a.status == S.DONE)
        await mgr.close()
        return a

    async def second():
        mgr = manager.JobManager()        # a brand-new session with an empty list
        b = mgr.submit("http://x/v/2")
        await wait_until(lambda: b.status == S.DUPLICATE)
        await mgr.close()
        return b

    a = asyncio.run(first())
    b = asyncio.run(second())
    assert b.duplicate_of == a.path


def test_deleted_file_is_not_a_duplicate(net):
    async def first():
        mgr = manager.JobManager()
        a = mgr.submit("http://x/v/3")
        await wait_until(lambda: a.status == S.DONE)
        await mgr.close()
        return a

    async def second():
        mgr = manager.JobManager()
        b = mgr.submit("http://x/v/3")
        await wait_until(lambda: b.status == S.DONE)   # no prompt: the old file is gone
        await mgr.close()
        return b

    a = asyncio.run(first())
    from pathlib import Path
    Path(a.path).unlink()
    b = asyncio.run(second())
    assert b.status == S.DONE


def test_remove_and_clear_finished_keep_files_and_failed_jobs(net):
    async def go():
        mgr = manager.JobManager()
        d1, d2, bad = mgr.submit_many(["http://x/v/4", "http://x/v/5", "http://x/bad/6"])
        await wait_until(lambda: d1.status == d2.status == S.DONE and bad.status == S.FAILED)
        mgr.remove(d1.id)
        assert d1.id not in mgr.jobs
        removed = mgr.clear_finished()
        await mgr.close()
        return mgr, d2, bad, removed

    mgr, d2, bad, removed = asyncio.run(go())
    assert removed == 1                          # only d2 was left to clear
    assert d2.id not in mgr.jobs and bad.id in mgr.jobs     # failed jobs stay so you can retry
    assert len(list(net.glob("*.mp4"))) == 2     # files are never deleted


def test_cannot_remove_or_decide_on_the_wrong_state(net):
    async def go():
        mgr = manager.JobManager()
        a = mgr.submit("http://x/v/7")
        await wait_until(lambda: a.status == S.DONE)
        for action in (mgr.download_again, mgr.skip_duplicate):
            with pytest.raises(ValueError):
                action(a.id)
        await mgr.close()

    asyncio.run(go())


def test_page_and_tidy_api(net):
    with TestClient(app) as c:
        assert c.get("/").status_code == 200                       # the web page
        assert c.get("/static/app.js").status_code == 200
        assert "max_bulk_links" in c.get("/api/health").json()
        job = c.post("/api/jobs", json={"url": "http://x/v/8"}).json()
        for _ in range(100):
            if c.get(f"/api/jobs/{job['id']}").json()["status"] == "done":
                break
            time.sleep(0.02)
        assert c.post(f"/api/jobs/{job['id']}/download-again").status_code == 409
        assert c.delete(f"/api/jobs/{job['id']}").status_code == 200
        assert c.get(f"/api/jobs/{job['id']}").status_code == 404
        assert c.post("/api/jobs/clear-finished").json() == {"removed": 0}