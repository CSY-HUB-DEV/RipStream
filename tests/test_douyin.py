import json

import pytest

from app.errors import ExtractionError
from app.extractors import douyin

SHARE_TEXT = (
    "3.05 复制打开抖音，看看【小明的作品】好看的风景 "
    "https://v.douyin.com/AbCdEf1/ 09/12 a@b.cn :/"
)


def make_html(item):
    data = {"loaderData": {"video_(id)/page": {"videoInfoRes": {"item_list": [item]}}}}
    return f"<html><script>window._ROUTER_DATA = {json.dumps(data)}</script></html>"


def test_extract_url_from_share_text():
    assert douyin.extract_url(SHARE_TEXT) == "https://v.douyin.com/AbCdEf1/"


def test_extract_url_rejects_other_sites():
    with pytest.raises(ExtractionError):
        douyin.extract_url("look at https://example.com/x")


def test_id_from_url():
    assert douyin.id_from_url("https://www.douyin.com/video/7300000000000000000") == "7300000000000000000"
    assert douyin.id_from_url("https://www.douyin.com/jingxuan?modal_id=7300000000000000001") == "7300000000000000001"
    assert douyin.id_from_url("https://v.douyin.com/AbCdEf1/") is None


def test_parse_share_html_and_candidates():
    item = {
        "desc": "风景",
        "author": {"nickname": "小明"},
        "video": {
            "play_addr": {"url_list": ["http://aweme.snssdk.com/aweme/v1/playwm/?video_id=v1&ratio=720p&line=0"]},
            "bit_rate": [
                {"bit_rate": 1000, "play_addr": {"url_list": ["http://x/play/?video_id=low&ratio=540p"]}},
                {"bit_rate": 5000, "play_addr": {"url_list": ["http://x/play/?video_id=high&ratio=1080p"]}},
            ],
        },
    }
    parsed = douyin.parse_share_html(make_html(item))
    assert parsed["desc"] == "风景"
    clean, wm = douyin.candidate_urls(parsed)
    assert "video_id=high" in clean[0]            # best bitrate first
    assert all("playwm" not in u for u in clean)  # watermark stripped
    assert all(u.startswith("https://") for u in clean)
    assert wm and "playwm" in wm[0]


def test_parse_share_html_missing_data():
    with pytest.raises(ExtractionError):
        douyin.parse_share_html("<html>captcha</html>")


def test_empty_page_explains_reason():
    data = {"loaderData": {"video_(id)/page": {"videoInfoRes": {
        "item_list": [], "filter_list": [{"filter_reason": "作品已被删除"}]}}}}
    html = f"<script>window._ROUTER_DATA = {json.dumps(data, ensure_ascii=False)}</script>"
    with pytest.raises(ExtractionError) as e:
        douyin.parse_share_html(html)
    assert "作品已被删除" in str(e.value)
