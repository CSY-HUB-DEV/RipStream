"""Automatic Douyin cookies. A fake browser stands in for Chrome; no real browser is ever started."""
import asyncio
import os
import time
from http.cookiejar import MozillaCookieJar

import pytest

from app import config, cookies, manager
from app.errors import ExtractionError
from app.models import JobStatus as S
from app.models import MediaInfo

SAMPLE = [
    {"name": "ttwid", "value": "abc", "domain": ".douyin.com", "path": "/", "expires": 2000000000, "secure": True},
    {"name": "s_v_web_id", "value": "verify_1", "domain": "www.douyin.com", "path": "/", "expires": -1, "secure": False},
]


@pytest.fixture
def fake_browser(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DOUYIN_COOKIES", tmp_path / "douyin.txt")
    monkeypatch.setattr(config, "COOKIES_AUTO_REFRESH", True)
    monkeypatch.setattr(config, "COOKIE_MAX_AGE_HOURS", 12)
    monkeypatch.setattr(config, "COOKIE_RETRY_MINUTES", 10)
    monkeypatch.setattr(cookies, "playwright_available", lambda: True)
    calls = {"n": 0}

    def fake_sync(visible, settle, signin, platform="douyin"):
        calls["n"] += 1
        return SAMPLE

    monkeypatch.setattr(cookies, "_refresh_sync", fake_sync)
    return calls


def test_cookie_file_can_be_read_back(tmp_path):
    f = tmp_path / "c.txt"
    assert cookies.write_netscape(SAMPLE, f) == 2
    jar = MozillaCookieJar(str(f))
    jar.load(ignore_discard=True, ignore_expires=True)
    assert {c.name: c.value for c in jar} == {"ttwid": "abc", "s_v_web_id": "verify_1"}


def test_status_missing_fresh_stale(fake_browser):
    cm = cookies.CookieManager()
    s = cm.status()
    assert s["found"] is False and s["stale"] is True
    config.DOUYIN_COOKIES.write_text("x")
    s = cm.status()
    assert s["found"] is True and s["stale"] is False
    old = time.time() - 13 * 3600
    os.utime(config.DOUYIN_COOKIES, (old, old))
    assert cm.status()["stale"] is True


def test_ensure_fresh_refreshes_only_when_needed(fake_browser):
    async def go():
        cm = cookies.CookieManager()
        await cm.ensure_fresh()      # file missing: refresh
        await cm.ensure_fresh()      # now fresh: nothing to do

    asyncio.run(go())
    assert fake_browser["n"] == 1
    assert config.DOUYIN_COOKIES.exists()


def test_many_lookups_share_one_refresh(fake_browser):
    async def go():
        cm = cookies.CookieManager()
        await asyncio.gather(*[cm.ensure_fresh() for _ in range(6)])

    asyncio.run(go())
    assert fake_browser["n"] == 1


def test_after_failure_refreshes_once_then_cools_down(fake_browser):
    async def go():
        cm = cookies.CookieManager()
        first = await cm.refresh_after_failure(cm.generation)
        second = await cm.refresh_after_failure(cm.generation)
        return first, second

    first, second = asyncio.run(go())
    assert first is True and second is False        # no endless refresh loops
    assert fake_browser["n"] == 1


def test_nothing_happens_when_auto_refresh_is_off(fake_browser, monkeypatch):
    monkeypatch.setattr(config, "COOKIES_AUTO_REFRESH", False)

    async def go():
        cm = cookies.CookieManager()
        await cm.ensure_fresh()
        return await cm.refresh_after_failure(cm.generation)

    assert asyncio.run(go()) is False
    assert fake_browser["n"] == 0


def test_a_failed_refresh_keeps_the_old_file(fake_browser, monkeypatch):
    config.DOUYIN_COOKIES.write_text("old cookies")
    old = time.time() - 20 * 3600
    os.utime(config.DOUYIN_COOKIES, (old, old))

    def broken(visible, settle, signin, platform="douyin"):
        raise cookies.CookieRefreshError("Could not start a browser")

    monkeypatch.setattr(cookies, "_refresh_sync", broken)

    async def go():
        cm = cookies.CookieManager()
        await cm.ensure_fresh()                 # must not raise
        return cm

    cm = asyncio.run(go())
    assert config.DOUYIN_COOKIES.read_text() == "old cookies"
    assert "Could not start a browser" in cm.status()["last_error"]


def test_manager_refreshes_cookies_then_retries_the_link(fake_browser, monkeypatch, tmp_path):
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))
    config.DOUYIN_COOKIES.write_text("# fresh enough, so nothing is refreshed before the first try")
    attempts = {"n": 0}

    async def fake_extract(text, cookies_path):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise ExtractionError("Fresh cookies (not necessarily logged in) are needed")
        return MediaInfo("douyin", "v1", "t", "a", text, True, {})

    async def fake_probe(client, url, headers):
        return 10

    async def fake_download(client, url, dest, headers, on_progress=None):
        dest.write_bytes(b"x")
        return dest

    monkeypatch.setattr(manager.douyin, "extract", fake_extract)
    monkeypatch.setattr(manager, "probe_size", fake_probe)
    monkeypatch.setattr(manager, "download_file", fake_download)

    async def go():
        mgr = manager.JobManager()
        job = mgr.submit("http://x/v1")
        for _ in range(300):
            if job.status in (S.DONE, S.FAILED):
                break
            await asyncio.sleep(0.01)
        await mgr.close()
        return job

    job = asyncio.run(go())
    assert job.status == S.DONE
    assert attempts["n"] == 2                  # failed once, retried once with fresh cookies
    assert fake_browser["n"] == 1


def test_xiaohongshu_cookies_are_kept_separately(fake_browser, monkeypatch, tmp_path):
    monkeypatch.setenv("XIAOHONGSHU_COOKIES", str(tmp_path / "xhs.txt"))

    async def go():
        cm = cookies.CookieManager()
        await cm.refresh(visible=True, platform="xiaohongshu")
        return cm

    cm = asyncio.run(go())
    assert (tmp_path / "xhs.txt").exists() and not config.DOUYIN_COOKIES.exists()
    assert cm.generation == 0 and cm.generation_of("xiaohongshu") == 1      # Douyin untouched
    assert cm.status("xiaohongshu")["found"] is True and cm.status("douyin")["found"] is False


def test_each_site_has_its_own_browser_profile(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "COOKIE_PROFILE_DIR", tmp_path / "browser-profile")
    assert config.profile_dir("douyin") == tmp_path / "browser-profile"
    assert config.profile_dir("xiaohongshu") == tmp_path / "browser-profile-xiaohongshu"


def test_manager_renews_xiaohongshu_login_from_the_saved_profile(fake_browser, monkeypatch, tmp_path):
    from app.extractors.xiaohongshu import LoginRequired

    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setenv("XIAOHONGSHU_COOKIES", str(tmp_path / "xhs.txt"))
    attempts = {"n": 0}

    async def fake_other(platform, url):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise LoginRequired("asked for a login")
        return MediaInfo("xiaohongshu", "n1", "t", "a", url, True, {})

    async def fake_probe(client, url, headers):
        return 10

    async def fake_download(client, url, dest, headers, on_progress=None):
        dest.write_bytes(b"x")
        return dest

    monkeypatch.setattr(manager.extractors, "extract_other", fake_other)
    monkeypatch.setattr(manager, "probe_size", fake_probe)
    monkeypatch.setattr(manager, "download_file", fake_download)

    async def go():
        mgr = manager.JobManager()
        job = mgr.submit("http://xhslink.com/a/AbC123")
        for _ in range(300):
            if job.status in (S.DONE, S.FAILED):
                break
            await asyncio.sleep(0.01)
        await mgr.close()
        return job

    job = asyncio.run(go())
    assert job.status == S.DONE
    assert attempts["n"] == 2                 # login wall once, then success with renewed cookies
    assert fake_browser["n"] == 1


def test_cookie_api_knows_the_sites(fake_browser):
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        assert c.get("/api/cookies?platform=nope").status_code == 400
        assert c.get("/api/cookies?platform=xiaohongshu").json()["platform"] == "xiaohongshu"
        assert c.get("/api/cookies").json()["platform"] == "douyin"