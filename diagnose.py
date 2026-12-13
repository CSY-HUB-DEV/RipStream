"""Debug helper:  python diagnose.py "<Douyin link or full share text>"

Prints what each stage of the Douyin extractor sees, so we can tell WHY a
link fails. Paste the whole output back when asking for help (it contains no
cookie values).
"""
import asyncio
import json
import sys

import httpx

from app import config
from app.extractors import douyin


async def main(text: str) -> None:
    print("== 1. link ==")
    url = douyin.extract_url(text)
    print("link found:", url)

    print("\n== 2. cookies ==")
    jar = douyin.load_cookies(config.DOUYIN_COOKIES)
    if jar is None:
        print(f"NO cookies file at {config.DOUYIN_COOKIES}")
    else:
        names = sorted({c.name for c in jar if "douyin" in c.domain})
        print(f"{len(list(jar))} cookies loaded; douyin cookie names: {names[:15]}")

    async with httpx.AsyncClient(cookies=jar, timeout=20) as client:
        print("\n== 3. video id ==")
        aweme_id = await douyin._resolve_id(client, url)
        print("id:", aweme_id)

        print("\n== 4. share page ==")
        page = f"https://www.iesdouyin.com/share/video/{aweme_id}/"
        r = await client.get(page, headers={"User-Agent": douyin.MOBILE_UA}, follow_redirects=True)
        print("HTTP", r.status_code, "| final URL:", r.url, "| bytes:", len(r.text))
        m = douyin.ROUTER_DATA_RE.search(r.text)
        print("has _ROUTER_DATA:", bool(m))
        if m:
            data = json.loads(m.group(1))
            item = douyin.find_item(data)
            print("video item found:", bool(item))
            if not item:
                print("reason:", douyin.describe_empty_page(data))
            else:
                clean, wm = douyin.candidate_urls(item)
                print(f"clean URLs: {len(clean)} | watermarked URLs: {len(wm)}")
        else:
            print("first 300 chars of page:", r.text[:300].replace("\n", " "))

    print("\n== 5. full extractor ==")
    try:
        info = await douyin.extract(text, config.DOUYIN_COOKIES)
        print("OK:", info.title, "| watermark_free:", info.watermark_free)
    except Exception as e:
        print("FAILED:", e)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit('usage: python diagnose.py "<link or share text>"')
    asyncio.run(main(" ".join(sys.argv[1:])))
