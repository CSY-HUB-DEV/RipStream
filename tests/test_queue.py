import asyncio

import pytest
from fastapi.testclient import TestClient

from app import config, manager
from app.errors import ExtractionError
from app.main import app
from app.models import JobStatus, MediaInfo


@pytest.fixture
def fakes(monkeypatch, tmp_path):
    """Replace the network with fakes. A link's text IS its fake download URL."""
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(config, "MAX_SMALL_CONCURRENT", 3)
    monkeypatch.setattr(config, "MAX_LARGE_CONCURRENT", 1)
    monkeypatch.setattr(config, "LARGE_FILE_MB", 100)

    state = {"running": {"small": 0, "large": 0}, "peak": {"small": 0, "large": 0}, "dests": []}

    async def fake_extract(text, cookies):
        if "bad" in text:
            raise ExtractionError("boom")
        return MediaInfo("douyin", text.split("//x/", 1)[-1].replace("/", "-"), "title", "author", text, "/wm/" not in text, {})

    async def fake_probe(client, url, headers):
        return 1_000_000 if "/small/" in url or "/wm/" in url else 600_000_000

    async def fake_download(client, url, dest, headers, on_progress=None):
        lane = "small" if "/small/" in url or "/wm/" in url else "large"
        state["running"][lane] += 1
        state["peak"][lane] = max(state["peak"][lane], state["running"][lane])
        state["dests"].append(dest.name)
        await asyncio.sleep(0.05)
        state["running"][lane] -= 1
        dest.write_bytes(b"video")             # like a real download, the file now exists
        return dest

    monkeypatch.setattr(manager.douyin, "extract", fake_extract)
    monkeypatch.setattr(manager, "probe_size", fake_probe)
    monkeypatch.setattr(manager, "download_file", fake_download)
    return state


async def wait_until(cond, timeout=3.0):
    for _ in range(int(timeout / 0.01)):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached in time")


def test_lane_limits_are_respected(fakes):
    async def go():
        mgr = manager.JobManager()
        links = [f"http://x/small/{i}" for i in range(8)] + [f"http://x/large/{i}" for i in range(3)]
        jobs = mgr.submit_many(links)
        await asyncio.gather(*mgr._tasks)
        await mgr.close()
        return jobs

    jobs = asyncio.run(go())
    assert all(j.status == JobStatus.DONE for j in jobs)
    assert fakes["peak"]["small"] == 3      # small files ran in parallel, up to the limit
    assert fakes["peak"]["large"] == 1      # big files strictly one at a time
    assert {j.lane for j in jobs[:8]} == {"small"}
    assert {j.lane for j in jobs[8:]} == {"large"}


def test_unknown_size_goes_to_large_lane():
    assert manager.choose_lane(None) == "large"
    assert manager.choose_lane(10) == "small"
    assert manager.choose_lane(config.LARGE_FILE_MB * 1024 * 1024) == "large"


def test_one_failure_does_not_stop_others(fakes):
    async def go():
        mgr = manager.JobManager()
        jobs = mgr.submit_many(["http://x/small/1", "http://x/bad/2", "http://x/small/3"])
        await asyncio.gather(*mgr._tasks)
        await mgr.close()
        return jobs

    a, b, c = asyncio.run(go())
    assert a.status == JobStatus.DONE and c.status == JobStatus.DONE
    assert b.status == JobStatus.FAILED and "boom" in b.error


def test_watermark_decision_blocks_nothing(fakes):
    async def go():
        mgr = manager.JobManager()
        wm, s1, s2 = mgr.submit_many(["http://x/wm/1", "http://x/small/2", "http://x/small/3"])
        await wait_until(lambda: s1.status == s2.status == JobStatus.DONE)
        assert wm.status == JobStatus.NEEDS_DECISION     # still waiting; others finished
        mgr.accept_watermarked(wm.id)
        await wait_until(lambda: wm.status == JobStatus.DONE)
        await mgr.close()
        return wm

    wm = asyncio.run(go())
    assert "_watermarked" in wm.filename


def test_same_video_twice_asks_before_downloading_again(fakes):
    async def go():
        mgr = manager.JobManager()
        a = mgr.submit("http://x/small/same")
        await wait_until(lambda: a.status == JobStatus.DONE)
        b = mgr.submit("http://x/small/same")
        await wait_until(lambda: b.status == JobStatus.DUPLICATE)   # flagged, nothing downloaded yet
        assert b.duplicate_of == a.path
        mgr.download_again(b.id)
        await wait_until(lambda: b.status == JobStatus.DONE)
        await mgr.close()
        return a, b

    a, b = asyncio.run(go())
    assert a.path != b.path                    # the second copy got its own file name
    assert len(set(fakes["dests"])) == 2


def test_bulk_api(fakes):
    with TestClient(app) as c:
        body = {"urls": ["http://x/small/1", "  ", "http://x/small/1", "http://x/small/2"]}
        r = c.post("/api/jobs/bulk", json=body)
        assert r.status_code == 200
        assert len(r.json()) == 2                     # blank and duplicate dropped
        assert c.post("/api/jobs/bulk", json={"urls": ["   "]}).status_code == 400
        too_many = {"urls": [f"http://x/small/{i}" for i in range(config.MAX_BULK_LINKS + 1)]}
        assert c.post("/api/jobs/bulk", json=too_many).status_code == 400
        q = c.get("/api/queue").json()
        assert q["lanes"]["small"]["max_parallel"] == 3