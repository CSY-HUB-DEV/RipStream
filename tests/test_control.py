"""Pause / resume / cancel / retry behaviour, using fake downloads (no network)."""
import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, manager
from app.errors import ExtractionError
from app.main import app
from app.models import JobStatus as S
from app.models import MediaInfo


@pytest.fixture
def ctl(monkeypatch, tmp_path):
    """Fake network. Links containing /slow/ stall on their FIRST download attempt;
    links containing 'flaky' fail to resolve on their FIRST attempt."""
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(config, "MAX_SMALL_CONCURRENT", 2)
    monkeypatch.setattr(config, "MAX_LARGE_CONCURRENT", 1)
    monkeypatch.setattr(config, "LARGE_FILE_MB", 100)
    st = {"extract": {}, "download": {}, "dests": []}

    async def fake_extract(text, cookies):
        n = st["extract"][text] = st["extract"].get(text, 0) + 1
        if "flaky" in text and n == 1:
            raise ExtractionError("temporary problem")
        return MediaInfo("douyin", text.rsplit("/", 1)[-1], "title", "author", text, True, {})

    async def fake_probe(client, url, headers):
        return 1_000_000

    async def fake_download(client, url, dest, headers, on_progress=None):
        n = st["download"][url] = st["download"].get(url, 0) + 1
        st["dests"].append(dest)
        part = dest.with_name(dest.name + ".part")
        if "/slow/" in url and n == 1:
            part.write_bytes(b"x" * 10)
            await asyncio.sleep(30)           # stalls until paused / cancelled
        part.write_bytes(b"complete")
        part.rename(dest)
        return dest

    monkeypatch.setattr(manager.douyin, "extract", fake_extract)
    monkeypatch.setattr(manager, "probe_size", fake_probe)
    monkeypatch.setattr(manager, "download_file", fake_download)
    return st


async def wait_until(cond, timeout=3.0):
    for _ in range(int(timeout / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached in time")


def test_pause_frees_slot_and_resume_continues_same_file(ctl, monkeypatch):
    monkeypatch.setattr(config, "MAX_SMALL_CONCURRENT", 1)

    async def go():
        mgr = manager.JobManager()
        a = mgr.submit("http://x/slow/a")
        b = mgr.submit("http://x/fast/b")
        await wait_until(lambda: a.status == S.DOWNLOADING)
        mgr.pause(a.id)
        assert a.status == S.PAUSED
        await wait_until(lambda: b.status == S.DONE)         # a's slot was released
        assert Path(a.path + ".part").exists()               # partial file kept
        mgr.resume(a.id)
        await wait_until(lambda: a.status == S.DONE)
        await mgr.close()
        return a

    a = asyncio.run(go())
    assert Path(a.path).exists()
    assert ctl["dests"][0] == ctl["dests"][2]                # resumed into the SAME file


def test_cancel_deletes_partial_file_and_frees_slot(ctl, monkeypatch):
    monkeypatch.setattr(config, "MAX_SMALL_CONCURRENT", 1)

    async def go():
        mgr = manager.JobManager()
        a = mgr.submit("http://x/slow/a")
        b = mgr.submit("http://x/fast/b")
        await wait_until(lambda: a.status == S.DOWNLOADING)
        part = Path(a.path + ".part")
        assert part.exists()
        mgr.cancel(a.id)
        assert a.status == S.CANCELLED
        await wait_until(lambda: not part.exists())          # partial file removed
        await wait_until(lambda: b.status == S.DONE)         # slot released
        await mgr.close()
        return a

    a = asyncio.run(go())
    assert a.status == S.CANCELLED and not Path(a.path).exists()


def test_cancel_a_waiting_job_never_downloads(ctl, monkeypatch):
    monkeypatch.setattr(config, "MAX_SMALL_CONCURRENT", 1)

    async def go():
        mgr = manager.JobManager()
        a = mgr.submit("http://x/slow/a")
        b = mgr.submit("http://x/fast/b")
        await wait_until(lambda: b.status == S.WAITING)
        mgr.cancel(b.id)
        await asyncio.sleep(0.05)
        await mgr.close()
        return b

    b = asyncio.run(go())
    assert b.status == S.CANCELLED
    assert "http://x/fast/b" not in ctl["download"]


def test_retry_does_not_wait_for_other_downloads(ctl):
    """A failed link can be retried while another video is still downloading."""
    async def go():
        mgr = manager.JobManager()
        slow = mgr.submit("http://x/slow/a")               # keeps downloading for a long time
        flaky = mgr.submit("http://x/flaky/f")
        await wait_until(lambda: flaky.status == S.FAILED)
        assert slow.status == S.DOWNLOADING
        mgr.retry(flaky.id)
        await wait_until(lambda: flaky.status == S.DONE)   # finished while 'slow' still runs
        assert slow.status == S.DOWNLOADING                # undisturbed
        await mgr.close()
        return flaky

    flaky = asyncio.run(go())
    assert flaky.error is None


def test_retry_failed_requeues_all_failed_only(ctl):
    async def go():
        mgr = manager.JobManager()
        f1, f2, ok = mgr.submit_many(["http://x/flaky/1", "http://x/flaky/2", "http://x/fast/3"])
        await wait_until(lambda: f1.status == f2.status == S.FAILED and ok.status == S.DONE)
        retried = mgr.retry_failed()
        assert {j.id for j in retried} == {f1.id, f2.id}
        await wait_until(lambda: f1.status == f2.status == S.DONE)
        await mgr.close()
        return ok

    ok = asyncio.run(go())
    assert ctl["download"]["http://x/fast/3"] == 1          # the finished one was NOT downloaded again


def test_invalid_actions_are_rejected(ctl):
    async def go():
        mgr = manager.JobManager()
        j = mgr.submit("http://x/fast/1")
        await wait_until(lambda: j.status == S.DONE)
        for action in (mgr.pause, mgr.resume, mgr.cancel, mgr.retry):
            with pytest.raises(ValueError):
                action(j.id)
        await mgr.close()

    asyncio.run(go())


def test_control_api(ctl):
    import time
    with TestClient(app) as c:
        job = c.post("/api/jobs", json={"url": "http://x/fast/1"}).json()
        for _ in range(100):
            if c.get(f"/api/jobs/{job['id']}").json()["status"] == "done":
                break
            time.sleep(0.02)
        for action in ("pause", "resume", "cancel", "retry"):
            assert c.post(f"/api/jobs/{job['id']}/{action}").status_code == 409
            assert c.post(f"/api/jobs/nope/{action}").status_code == 404
        assert c.post("/api/jobs/retry-failed").json() == []