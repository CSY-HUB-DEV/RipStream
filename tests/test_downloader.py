import asyncio

import httpx

from app.downloader import download_file, safe_filename, unique_path

PAYLOAD = bytes(range(256)) * 4000  # ~1 MB


def handler(request: httpx.Request) -> httpx.Response:
    rng = request.headers.get("range")
    if rng:
        start = int(rng.split("=")[1].split("-")[0])
        body = PAYLOAD[start:]
        return httpx.Response(
            206, content=body,
            headers={"content-range": f"bytes {start}-{len(PAYLOAD)-1}/{len(PAYLOAD)}"},
        )
    return httpx.Response(200, content=PAYLOAD, headers={"content-length": str(len(PAYLOAD))})


def run(coro):
    return asyncio.run(coro)


def test_full_download(tmp_path):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            seen = []
            dest = tmp_path / "a.mp4"
            await download_file(c, "http://t/x", dest, {}, lambda d, t: seen.append((d, t)))
            return dest, seen
    dest, seen = run(go())
    assert dest.read_bytes() == PAYLOAD
    assert not (tmp_path / "a.mp4.part").exists()
    assert seen[-1] == (len(PAYLOAD), len(PAYLOAD))


def test_resume_from_part_file(tmp_path):
    (tmp_path / "b.mp4.part").write_bytes(PAYLOAD[:300_000])

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await download_file(c, "http://t/x", tmp_path / "b.mp4", {})
    run(go())
    assert (tmp_path / "b.mp4").read_bytes() == PAYLOAD


def test_filenames(tmp_path):
    assert safe_filename('a/b:c*?"', "123") == "a_b_c_123.mp4"
    assert safe_filename("", "123", "_watermarked") == "media_123_watermarked.mp4"
    (tmp_path / "x.mp4").write_bytes(b"1")
    assert unique_path(tmp_path, "x.mp4").name == "x (1).mp4"
