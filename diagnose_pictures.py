"""Shows how a picture post is laid out, so live photos (the video clip behind a picture) can be found.

    python diagnose_pictures.py "<link or full share text>"
    python diagnose_pictures.py --web "<Douyin link>"     (also opens Douyin's full web page in the tool's Chrome, about 40 seconds)
    python diagnose_pictures.py --show "<Douyin link>"    (same, but in a VISIBLE window so you can see what the page shows)

Works for Douyin and Xiaohongshu links. Prints field names and shortened web addresses only,
never cookie values, so the output is safe to paste when asking for help.
"""
import asyncio
import sys

import httpx

from app import config
from app.extractors import detect, douyin, douyin_web, xiaohongshu
from app.extractors.common import DESKTOP_UA, resolve_short
from app.gallery import find_clip_url

CLIP_WORDS = ("video", "live", "stream", "clip", "motion")
FLAGS = ("--web", "--show")
SHOW = "--show" in sys.argv
WEB = "--web" in sys.argv or SHOW


def short(value, n=80):
    text = str(value)
    return text if len(text) <= n else text[:n - 1] + "…"


def outline(value, path="", depth=0, lines=None, limit=60):
    """Field names and small samples, flattened to one line each."""
    lines = [] if lines is None else lines
    if len(lines) >= limit or depth > 6:
        return lines
    if isinstance(value, dict):
        for key, child in value.items():
            outline(child, f"{path}.{key}" if path else str(key), depth + 1, lines, limit)
    elif isinstance(value, list):
        lines.append(f"{path}: list of {len(value)}")
        if value:
            outline(value[0], f"{path}[0]", depth + 1, lines, limit)
    else:
        lines.append(f"{path} = {short(value)}")
    return lines


def report(images):
    print(f"\npictures in this post: {len(images)}")
    for index, entry in enumerate(images[:4], 1):
        print(f"\n--- picture {index} ---")
        print("field names:", ", ".join(map(str, entry.keys())))
        print("clip found by the tool:", short(find_clip_url(entry)) if find_clip_url(entry) else "none")
        clipish = {k: v for k, v in entry.items() if any(w in str(k).lower() for w in CLIP_WORDS)}
        if clipish:
            print("fields that sound like a clip:")
            for line in outline(clipish):
                print("   ", line)
        else:
            print("no field names that sound like a video, live photo or stream")
    if len(images) > 4:
        print(f"\n(+{len(images) - 4} more pictures not shown)")


async def main(text):
    found = detect(text)
    if not found or found[0] not in ("douyin", "xiaohongshu"):
        sys.exit("This helper works for Douyin and Xiaohongshu links.")
    platform, url = found
    print("platform:", platform)

    if platform == "douyin":
        jar = douyin.load_cookies(config.cookie_file("douyin"))
        async with httpx.AsyncClient(cookies=jar, timeout=20) as client:
            aweme_id = await douyin._resolve_id(client, url)
            page = await client.get(f"https://www.iesdouyin.com/share/video/{aweme_id}/",
                                    headers={"User-Agent": douyin.MOBILE_UA}, follow_redirects=True)
        item = douyin.parse_share_html(page.text)
        print("post fields:", ", ".join(map(str, item.keys())))
        print("aweme_type:", item.get("aweme_type"), "| has images:", bool(item.get("images")),
              "| has video address:", bool(((item.get("video") or {}).get("play_addr") or {}).get("url_list")))
        report(item.get("images") or [])
        if WEB:
            print("\n=== Douyin's full web page (through the browser) ===")
            detail = None if SHOW else await douyin_web.fetch_detail(aweme_id)
            if not detail:
                print("no post data was read from the web page (details below)")
            else:
                print("post fields:", ", ".join(map(str, detail.keys())))
                print("aweme_type:", detail.get("aweme_type"))
                report(detail.get("images") or [])
                first_web = (detail.get("images") or [None])[0]
                if first_web:
                    print("\n--- everything in picture 1 (web page) ---")
                    for line in outline(first_web, limit=60):
                        print("   ", line)
            print("\n--- what happened when the web page was opened ---")
            for one in await asyncio.to_thread(douyin_web.inspect_sync, aweme_id, not SHOW):
                for key, value in one.items():
                    print(f"  {key}: {value}")
                print()
        first = (item.get("images") or [None])[0]
        if first:
            print("\n--- everything in picture 1 ---")
            for line in outline(first, limit=40):
                print("   ", line)
        for name in ("video", "image_infos", "img_bitrate"):
            print(f"\n--- post field: {name} ---")
            for line in outline(item.get(name), name, limit=45):
                print("   ", line)
    else:
        jar = douyin.load_cookies(config.cookie_file("xiaohongshu"))
        headers = {"User-Agent": DESKTOP_UA, "Referer": "https://www.xiaohongshu.com/"}
        async with httpx.AsyncClient(cookies=jar, headers=headers, timeout=20, follow_redirects=True) as client:
            page = await client.get(await resolve_short(url))
        print("page address:", short(str(page.url), 100))
        state = xiaohongshu.parse_initial_state(page.text)
        match = xiaohongshu.NOTE_ID_RE.search(str(page.url))
        note = xiaohongshu.find_note(state, match.group(1) if match else None) or xiaohongshu.find_note(state)
        if not note:
            sys.exit("No note found in the page (a login may be needed).")
        print("note fields:", ", ".join(map(str, note.keys())))
        print("note type:", note.get("type"))
        report(note.get("imageList") or [])


if __name__ == "__main__":
    if len([a for a in sys.argv[1:] if a not in FLAGS]) < 1:
        sys.exit('usage: python diagnose_pictures.py "<link or share text>"')
    asyncio.run(main(" ".join(a for a in sys.argv[1:] if a not in FLAGS)))