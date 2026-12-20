"""Link detection for every platform, the Xiaohongshu page reader, and mixed-platform batches.
A fake network stands in for the real sites."""
import asyncio
import json

import pytest

from app import config, manager
from app.errors import ExtractionError
from app.extractors import detect, xiaohongshu
from app.models import JobStatus as S
from app.models import MediaInfo
from app.ytdlp_download import ProgressTotals


@pytest.mark.parametrize("text,platform", [
    ("https://v.douyin.com/AbC123/", "douyin"),
    ("3.05 复制打开抖音，看看【作品】 https://v.douyin.com/AbC123/ 09/12 a@b.cn", "douyin"),
    ("http://xhslink.com/a/XyZ123 复制本条信息，打开【小红书】App查看精彩内容！", "xiaohongshu"),
    ("https://www.xiaohongshu.com/explore/64a1b2c3d4e5f6a7b8c9d0e1?xsec_token=abc", "xiaohongshu"),
    ("https://www.rednote.com/discovery/item/6b167e44000000000d006258?xsec_token=abc", "xiaohongshu"),
    ("https://weibo.com/tv/show/1034:4800000000", "weibo"),
    ("https://m.weibo.cn/status/N1a2B3c4D", "weibo"),
    ("http://t.cn/A6abcdEf", "weibo"),
    ("https://x.com/someone/status/1790000000000000000", "x"),
    ("https://twitter.com/someone/status/1790000000000000000", "x"),
    ("https://t.co/AbCdEfGh", "x"),
    ("https://www.bilibili.com/video/BV1xx411c7mD", "bilibili"),
    ("https://m.bilibili.com/video/BV1xx411c7mD", "bilibili"),
    ("https://b23.tv/AbCdEf", "bilibili"),
    ("看这个：https://www.bilibili.com/video/BV1xx411c7mD，太好看了", "bilibili"),   # text right after the link
])
def test_detect_platform(text, platform):
    assert detect(text)[0] == platform


def test_detect_cuts_the_link_before_chinese_text():
    assert detect("https://www.bilibili.com/video/BV1xx411c7mD，太好看了")[1] == "https://www.bilibili.com/video/BV1xx411c7mD"


@pytest.mark.parametrize("text", [
    "hello, no link here",
    "https://www.youtube.com/watch?v=abc",
    "https://notx.com/post/1",                     # only the real x.com counts
    "https://example.com/redirect?to=bilibili.com",   # the site name must be the host, not just appear in the text
])
def test_detect_ignores_unsupported_links(text):
    assert detect(text) is None


def test_mixed_text_uses_the_first_supported_link():
    text = "https://example.com/a  then https://b23.tv/AbCdEf and https://x.com/u/status/1"
    assert detect(text)[0] == "bilibili"


def test_cookie_file_per_platform(monkeypatch, tmp_path):
    monkeypatch.delenv("BILIBILI_COOKIES", raising=False)
    assert config.cookie_file("bilibili").name == "bilibili.txt"
    assert config.cookie_file("douyin") == config.DOUYIN_COOKIES
    monkeypatch.setenv("WEIBO_COOKIES", str(tmp_path / "mine.txt"))
    assert config.cookie_file("weibo") == tmp_path / "mine.txt"


# ---------------------------------------------------------------- Xiaohongshu page reader
NOTE_ID = "64a1b2c3d4e5f6a7b8c9d0e1"
NOTE = {
    "noteId": NOTE_ID, "type": "video", "title": "Title", "desc": "Longer description",
    "user": {"nickname": "Nick"},
    "video": {
        "consumer": {"originVideoKey": "pre/abc"},
        "media": {"stream": {
            "h264": [{"masterUrl": "https://v.example/h264_720.mp4", "height": 720,
                      "backupUrls": ["http://b.example/h264_720.mp4"]}],
            "h265": [{"masterUrl": "https://v.example/h265_1080.mp4", "height": 1080, "backupUrls": []}],
        }},
    },
}
STATE = {"note": {"noteDetailMap": {NOTE_ID: {"note": NOTE}}}}


def page(state):
    raw = json.dumps(state)[:-1] + ',"extra":undefined}'           # the real page contains bare `undefined`
    return f"<html><script>window.__INITIAL_STATE__={raw}</script></html>"


def test_reads_note_and_ranks_video_addresses():
    state = xiaohongshu.parse_initial_state(page(STATE))
    note = xiaohongshu.find_note(state, NOTE_ID)
    assert note["title"] == "Title"
    urls = xiaohongshu.video_candidates(note)
    assert urls[0] == "https://sns-video-bd.xhscdn.com/pre/abc"       # the original upload comes first
    assert urls[1] == "https://v.example/h265_1080.mp4"               # then the highest resolution
    assert "https://b.example/h264_720.mp4" in urls                   # backups are kept, upgraded to https


def test_javascript_only_values_become_null_but_text_is_untouched():
    raw = '{"a": undefined, "b": NaN, "c": -Infinity, "d": "undefined stays", "e": [1, undefined]}'
    data = xiaohongshu.parse_initial_state(f"<script>window.__INITIAL_STATE__={raw};</script>")
    assert data == {"a": None, "b": None, "c": None, "d": "undefined stays", "e": [1, None]}


def test_new_set_and_other_javascript_objects_are_unwrapped():
    raw = ('{"a": new Set([]), "b": new Set([1, undefined]), "c": new Date(5), '
           '"d": new Map([["k", 1]]), "e": "new Set([])", "f": new Set()}')
    data = xiaohongshu.parse_initial_state(f"<script>window.__INITIAL_STATE__={raw}</script>")
    assert data == {"a": [], "b": [1, None], "c": None, "d": [["k", 1]], "e": "new Set([])", "f": []}


def test_unreadable_page_data_shows_where_it_broke():
    with pytest.raises(ExtractionError) as e:
        xiaohongshu.parse_initial_state("<script>window.__INITIAL_STATE__={\"a\": ,}</script>")
    assert "near:" in str(e.value)


def test_page_without_data_gives_a_clear_error():
    with pytest.raises(ExtractionError) as e:
        xiaohongshu.parse_initial_state("<html>blocked</html>")
    assert "cookies" in str(e.value)


def test_find_note_ignores_other_notes():
    other = {"noteId": "ffffffffffffffffffffffff", "type": "video", "video": {}}
    state = {"a": other, "b": {"note": NOTE}}
    assert xiaohongshu.find_note(state, NOTE_ID)["noteId"] == NOTE_ID


# ---------------------------------------------------------------- yt-dlp progress and cleanup
def test_progress_adds_up_separate_video_and_audio_files():
    t = ProgressTotals()
    assert t.update({"filename": "v.mp4", "downloaded_bytes": 50, "total_bytes": 100}) == (50, 100)
    assert t.update({"filename": "a.m4a", "downloaded_bytes": 10, "total_bytes_estimate": 20}) == (60, 120)
    assert t.update({"filename": "a.m4a", "downloaded_bytes": 20}) == (70, None)   # audio size not known yet


def test_leftover_files_never_include_finished_files(tmp_path):
    final = tmp_path / "a_1.mp4"
    names = ["a_1.mp4", "a_1.mp4.part", "a_1.f100.mp4", "a_1.f30.m4a.part", "a_1.ytdl",
             "a_1 (1).mp4", "b_2.mp4.part"]
    for n in names:
        (tmp_path / n).write_bytes(b"x")
    left = sorted(p.name for p in manager.leftover_files(final))
    assert left == ["a_1.f100.mp4", "a_1.f30.m4a.part", "a_1.mp4.part", "a_1.ytdl"]


# ---------------------------------------------------------------- mixed batch
@pytest.fixture
def mixed(monkeypatch, tmp_path):
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))
    calls = {"direct": 0, "ytdlp": 0, "other_platforms": []}

    async def fake_douyin(text, cookies):
        return MediaInfo("douyin", "d1", "douyin video", "a", "http://cdn/d1.mp4", True, {})

    async def fake_other(platform, url):
        calls["other_platforms"].append(platform)
        return MediaInfo(platform, f"{platform}-1", f"{platform} video", "a", url, True, {},
                         kind="ytdlp", page_url=url, size_hint=5_000_000)

    async def fake_probe(client, url, headers):
        return 1_000

    async def fake_direct(client, url, dest, headers, on_progress=None):
        calls["direct"] += 1
        dest.write_bytes(b"x")
        return dest

    async def fake_ytdlp(media, dest, on_progress):
        calls["ytdlp"] += 1
        on_progress(5, 10)
        dest.write_bytes(b"x")
        return dest

    monkeypatch.setattr(manager.douyin, "extract", fake_douyin)
    monkeypatch.setattr(manager.extractors, "extract_other", fake_other)
    monkeypatch.setattr(manager, "probe_size", fake_probe)
    monkeypatch.setattr(manager, "download_file", fake_direct)
    monkeypatch.setattr(manager, "download_with_ytdlp", fake_ytdlp)
    return calls


def test_mixed_batch_goes_to_the_right_places(mixed):
    links = [
        "https://v.douyin.com/AbC123/",
        "https://www.bilibili.com/video/BV1xx411c7mD",
        "https://weibo.com/tv/show/1034:4800000000",
        "https://x.com/someone/status/1790000000000000000",
        "看看这个 http://xhslink.com/a/XyZ123 复制本条信息，打开【小红书】",
    ]

    async def go():
        mgr = manager.JobManager()
        jobs = mgr.submit_many(links)
        for _ in range(500):
            if all(j.status in (S.DONE, S.FAILED) for j in jobs):
                break
            await asyncio.sleep(0.01)
        await mgr.close()
        return jobs

    jobs = asyncio.run(go())
    assert [j.status for j in jobs] == [S.DONE] * 5
    assert [j.platform for j in jobs] == ["douyin", "bilibili", "weibo", "x", "xiaohongshu"]
    assert mixed["direct"] == 1 and mixed["ytdlp"] == 4
    assert sorted(mixed["other_platforms"]) == ["bilibili", "weibo", "x", "xiaohongshu"]


def test_ytdlp_download_that_ends_with_another_extension_updates_the_job(mixed, monkeypatch):
    async def fake_ytdlp(media, dest, on_progress):
        finished = dest.with_suffix(".mkv")
        finished.write_bytes(b"x")
        return finished

    monkeypatch.setattr(manager, "download_with_ytdlp", fake_ytdlp)

    async def go():
        mgr = manager.JobManager()
        job = mgr.submit("https://www.bilibili.com/video/BV1xx411c7mD")
        for _ in range(300):
            if job.status in (S.DONE, S.FAILED):
                break
            await asyncio.sleep(0.01)
        await mgr.close()
        return job

    job = asyncio.run(go())
    assert job.status == S.DONE and job.filename.endswith(".mkv") and job.path.endswith(".mkv")