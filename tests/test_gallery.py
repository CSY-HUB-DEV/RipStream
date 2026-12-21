"""Picture posts and live photos: names, file types, lookups and the download itself (fake network)."""
import asyncio

import pytest

from app import config, cookies, manager
from app.errors import ExtractionError
from app.extractors import douyin, douyin_web, galleries, xiaohongshu
from app.gallery import find_clip_url, guess_image_ext, plan_names, sniff_extension
from app.models import JobStatus as S
from app.models import MediaInfo, MediaItem

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 12
MP4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 8


@pytest.mark.parametrize("url,ext", [
    ("https://p3.douyinpic.com/a~tplv-dy-aweme-images:q75.webp?x=1", ".webp"),
    ("https://example.com/a.jpeg", ".jpg"),
    ("https://pbs.twimg.com/media/A.png?name=orig", ".png"),
    ("https://sns-webpic.xhscdn.com/abc!nd_dft_wlteh_webp_3", ".webp"),
    ("https://sns-webpic.xhscdn.com/abc", ".jpg"),
])
def test_guess_image_ext(url, ext):
    assert guess_image_ext(url) == ext


@pytest.mark.parametrize("data,ext", [
    (JPEG, ".jpg"),
    (b"\x89PNG\r\n\x1a\n" + b"\x00" * 8, ".png"),
    (b"RIFF\x00\x00\x00\x00WEBPVP8 ", ".webp"),
    (b"GIF89a" + b"\x00" * 10, ".gif"),
    (b"\x00\x00\x00\x18ftypheic" + b"\x00" * 4, ".heic"),
    (MP4, ".mp4"),
    (b"not a picture at all", None),
])
def test_sniff_extension(tmp_path, data, ext):
    f = tmp_path / "x.bin"
    f.write_bytes(data)
    assert sniff_extension(f) == ext
    assert sniff_extension(tmp_path / "missing") is None


def test_plan_names_numbers_files_and_avoids_clashes(tmp_path):
    items = [MediaItem("u1", ".jpg"), MediaItem("u2", ".webp"), MediaItem("u3", ".mp4", "video")]
    first = plan_names(tmp_path, "T", "m1", "", items)
    assert [p.name for p in first] == ["T_m1_01.jpg", "T_m1_02.webp", "T_m1_03.mp4"]
    (tmp_path / "T_m1_01.jpg").write_bytes(b"x")                       # an earlier copy exists
    second = plan_names(tmp_path, "T", "m1", "", items)
    assert second[0].name == "T_m1 (1)_01.jpg"
    third = plan_names(tmp_path, "T", "m1", "", items, taken={"T_m1 (1)_01.jpg"})   # another job is writing it
    assert third[0].name == "T_m1 (2)_01.jpg"


def test_find_clip_url_under_different_names():
    douyin_shape = {"url_list": ["https://p.example/a.webp"],
                    "video": {"play_addr": {"url_list": ["https://v.example/aweme/v1/play/?video_id=1"]}}}
    other_shape = {"urlDefault": "https://p.example/a.webp", "live_photo": {"play_url": "https://v.example/a.mp4"}}
    prefers_mp4 = {"video": {"urls": ["https://v.example/play/?x=1", "https://v.example/b.mp4"]}}
    plain = {"url_list": ["https://p.example/a.webp"], "clip_type": 2}
    assert find_clip_url(douyin_shape) == "https://v.example/aweme/v1/play/?video_id=1"
    assert find_clip_url(other_shape) == "https://v.example/a.mp4"
    assert find_clip_url(prefers_mp4) == "https://v.example/b.mp4"
    assert find_clip_url(plain) is None                               # a still picture: no clip


def test_douyin_picture_post_and_live_photo():
    item = {"images": [
        {"url_list": ["http://p.example/a.webp"]},
        {"url_list": ["http://p.example/b.webp"], "video": {"play_addr": {"url_list": ["http://v.example/playwm/?id=1"]}}},
    ]}
    files = douyin.gallery_items(item)
    assert [(f.kind, f.ext) for f in files] == [("image", ".webp"), ("video", ".mp4")]
    assert files[0].url == "https://p.example/a.webp"
    assert files[1].url == "https://v.example/play/?id=1"          # the live photo is its clip only, without watermark


def test_xiaohongshu_picture_note_and_live_photo():
    note = {"imageList": [
        {"urlDefault": "http://sns.example/pic1!nd_dft_wlteh_webp_3"},
        {"livePhoto": True, "urlDefault": "http://sns.example/still",
         "stream": {"h264": [{"masterUrl": "http://v.example/live.mp4", "height": 720}]}},
    ]}
    files = xiaohongshu.image_items(note)
    assert [(f.kind, f.ext) for f in files] == [("image", ".webp"), ("video", ".mp4")]
    assert files[1].url == "https://v.example/live.mp4"


def test_gallery_dl_list_becomes_a_picture_post():
    data = [
        [2, {"category": "twitter"}],
        [3, "https://pbs.twimg.com/media/A?format=jpg&name=orig",
         {"tweet_id": 111, "extension": "jpg", "content": "hello", "author": {"name": "someone"}}],
        [3, "https://video.twimg.com/v.mp4", {"tweet_id": 111, "extension": "mp4"}],
        [3, "ytdl:https://x.com/i/status/111", {"extension": "mp4"}],                 # not a plain file: skipped
        [3, "https://pbs.twimg.com/media/A?format=jpg&name=orig", {"extension": "jpg"}],   # repeated: skipped
        [6, "https://elsewhere.example", {}],
    ]
    media = galleries.parse_dump("x", "https://x.com/someone/status/111", data)
    assert media.kind == "gallery" and media.media_id == "111"
    assert media.title == "hello" and media.author == "someone"
    assert [i.kind for i in media.items] == ["image", "video"]
    with pytest.raises(ExtractionError):
        galleries.parse_dump("x", "https://x.com/a/status/1", [[2, {}]])


# ---------------------------------------------------------------- downloading a picture post
@pytest.fixture
def post(monkeypatch, tmp_path):
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))
    items = [MediaItem("https://img.example/1.jpg", ".jpg"),
             MediaItem("https://img.example/2.webp", ".webp"),          # the server really sends a JPEG
             MediaItem("https://vid.example/3.mp4", ".mp4", "video")]
    state = {"calls": [], "fail_on": None}

    async def fake_extract(text, cookies):
        return MediaInfo("douyin", "g1", "Post", "a", items[0].url, True, {}, kind="gallery", items=items,
                         size_hint=12_000_000)

    async def fake_download(client, url, dest, headers, on_progress=None):
        state["calls"].append(url)
        if state["fail_on"] == url:
            raise RuntimeError("network dropped")
        dest.write_bytes(MP4 if url.endswith(".mp4") else JPEG)
        return dest

    monkeypatch.setattr(manager.douyin, "extract", fake_extract)
    monkeypatch.setattr(manager, "download_file", fake_download)
    return state


async def settle(job):
    for _ in range(300):
        if job.status in (S.DONE, S.FAILED):
            return
        await asyncio.sleep(0.01)


def test_picture_post_is_saved_as_numbered_files_with_the_right_extensions(post, tmp_path):
    async def go():
        mgr = manager.JobManager()
        job = mgr.submit("https://v.douyin.com/AbC123/")
        await settle(job)
        await mgr.close()
        return job

    job = asyncio.run(go())
    assert job.status == S.DONE and job.kind == "gallery"
    assert (job.items_total, job.items_done) == (3, 3)
    assert sorted(p.name for p in tmp_path.glob("Post_g1_*")) == ["Post_g1_01.jpg", "Post_g1_02.jpg", "Post_g1_03.mp4"]
    assert job.path.endswith("Post_g1_01.jpg") and len(job.files) == 3
    assert job.files[1].endswith("Post_g1_02.jpg")                    # .webp was really a JPEG, so renamed
    assert job.lane == "small" and job.bytes_total is None


def test_retry_continues_with_the_files_still_missing(post, tmp_path):
    post["fail_on"] = "https://vid.example/3.mp4"

    async def go():
        mgr = manager.JobManager()
        job = mgr.submit("https://v.douyin.com/AbC123/")
        await settle(job)
        assert job.status == S.FAILED and job.items_done == 2
        post["fail_on"] = None
        mgr.retry(job.id)
        await settle(job)
        await mgr.close()
        return job

    job = asyncio.run(go())
    assert job.status == S.DONE and job.items_done == 3
    assert post["calls"] == ["https://img.example/1.jpg", "https://img.example/2.webp",
                             "https://vid.example/3.mp4", "https://vid.example/3.mp4"]   # finished files were not fetched again
    assert len(list(tmp_path.glob("Post_g1_*"))) == 3


# ---------------------------------------------------------------- Douyin live photos via the full web page
@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(config, "DOUYIN_LIVE_LOOKUP", True)
    monkeypatch.setattr(cookies, "playwright_available", lambda: True)
    return {"calls": 0}


STILLS = [MediaItem("https://p.example/a.webp", ".webp")]
WITH_CLIP = {"images": [{"url_list": ["https://p.example/a.webp"],
                         "video": {"play_addr": {"url_list": ["https://v.example/aweme/v1/play/?video_id=1"]}}}]}


def test_live_clips_come_from_the_full_web_page(web, monkeypatch):
    async def fake_fetch(aweme_id):
        web["calls"] += 1
        return WITH_CLIP

    monkeypatch.setattr(douyin_web, "fetch_detail", fake_fetch)
    files = asyncio.run(douyin._with_live_clips("123", STILLS))
    assert [f.kind for f in files] == ["video"] and web["calls"] == 1


@pytest.mark.parametrize("answer", [None, {"images": [{"url_list": ["https://p.example/a.webp"]}]}])
def test_plain_pictures_stay_when_the_web_page_has_no_clips(web, monkeypatch, answer):
    async def fake_fetch(aweme_id):
        return answer

    monkeypatch.setattr(douyin_web, "fetch_detail", fake_fetch)
    assert asyncio.run(douyin._with_live_clips("123", STILLS)) == STILLS


def test_a_browser_problem_never_breaks_the_download(web, monkeypatch):
    async def broken(aweme_id):
        raise RuntimeError("browser crashed")

    monkeypatch.setattr(douyin_web, "fetch_detail", broken)
    assert asyncio.run(douyin._with_live_clips("123", STILLS)) == STILLS


def test_the_lookup_can_be_switched_off(web, monkeypatch):
    monkeypatch.setattr(config, "DOUYIN_LIVE_LOOKUP", False)

    async def fake_fetch(aweme_id):
        web["calls"] += 1
        return WITH_CLIP

    monkeypatch.setattr(douyin_web, "fetch_detail", fake_fetch)
    assert asyncio.run(douyin._with_live_clips("123", STILLS)) == STILLS and web["calls"] == 0