# Media Downloader

A **local-first** tool for downloading media from social platforms, built step by step.
Runs on your own computer and is reachable only from that computer.

> **Status: Step 6 of 7: videos, pictures and live photos from Douyin, Xiaohongshu, Weibo, X and Bilibili, in mixed batches, from a web page.**
> Docker and the final README come in step 7 (see [Roadmap](#roadmap)).

## Features (so far)

- Paste a Douyin link **or the whole share text** Douyin copies to your clipboard
- Fetches the original **un-watermarked** file and the best available quality
- Streams straight to disk in 1 MiB chunks, so multi-GB files don't exhaust memory
- Resumes from a partial `.part` file if a download is interrupted
- If no clean version can be found, the job is **flagged `needs_decision`** and waits: you choose
  *download watermarked anyway* or *skip*. Other jobs keep going meanwhile.
- **Pictures and live photos too:** a picture post is saved as numbered files; a live photo is saved as its MP4 clip
- **Five platforms, mixed freely:** Douyin, Xiaohongshu, Weibo, X and Bilibili links can be pasted together in one batch and are detected automatically
- **A web page** at `http://127.0.0.1:8003`: paste links, see at a glance what is downloading, waiting, failed or done, and act on each link with buttons
- **Duplicate warning:** a video you already downloaded is flagged and waits for your choice (*download again* or *skip*)
- **Bulk downloads:** paste many links at once. Small files download in parallel; big files (over 500 MB by default) take their turn one at a time
- **Pause, resume, cancel and retry** on each individual link; a failed link can be retried instantly without waiting for the other downloads
- One failed link never stops the others
- Failures are marked immediately with a readable reason (no silent retries)
- Everything saves to one flat folder (`downloads/` by default, or any folder you choose and the tool remembers)

## Supported platforms

| Platform | Videos | Images | Live photos | Notes |
|---|---|---|---|---|
| Douyin | ✅ | ✅ | ✅ | clean (no watermark) file when available; cookies refreshed automatically |
| Xiaohongshu | ✅ | ✅ | ✅ | original video without watermark; needs a login (see section 6) |
| Weibo | ✅ | ✅ | n/a | videos through yt-dlp, pictures through gallery-dl; many posts need cookies |
| X (Twitter) | ✅ | ✅ | n/a | videos through yt-dlp, pictures through gallery-dl; first video of a post |
| Bilibili | ✅ | best effort | n/a | through yt-dlp; needs ffmpeg; best quality available |

✅ = built, ⏳ = not built yet. "Built" means written and unit-tested with a simulated network; live behaviour depends on each platform, so report what you find.

## Quick start

Requires Python 3.10+. Bilibili videos (and some others) also need **ffmpeg**; see [Other platforms](#6-other-platforms-xiaohongshu-weibo-x-and-bilibili).

```bash
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Then open **http://127.0.0.1:8003** in your browser. New to the tool? Follow the [User guide](#user-guide) below.

## User guide

This guide covers everything the tool can do today: **setting up, choosing where files are saved,
and downloading Douyin videos**. New sections are added here as more platforms arrive.

The **web page** (`http://127.0.0.1:8003`) is the easiest way to use the tool, and section 3 explains it. The
`/docs` page (`http://127.0.0.1:8003/docs`) offers the same actions as plain forms; the later sections show those too, which is handy
for scripting or when you want to see exactly what the tool does.

### 1. Install (one time)

1. Install **Python 3.10 or newer** from python.org (on Windows, tick *"Add Python to PATH"*).
2. Open a terminal **in the project folder** (the one containing `run.py`).
3. Create an isolated environment and install the dependencies:
   ```bash
   python -m venv .venv
   .venv\Scripts\activate           # Windows PowerShell   (Mac/Linux: source .venv/bin/activate)
   pip install -r requirements.txt
   ```
   You only do this once. Each time you come back, you just re-activate the environment (the `activate` line).

### 2. Start and stop the tool

- **Start:** with the environment activated, run `python run.py`. Leave that terminal window open.
- **Use it:** open **http://127.0.0.1:8003** in your browser (the web page, see section 3). For the advanced
  version, **http://127.0.0.1:8003/docs** lists every action the tool offers: click an action, press **Try it out**,
  fill in the box, then press **Execute**.
- **Stop:** click the terminal and press **Ctrl+C**.

> The job list lives in memory, so it resets when you stop the tool. Files already downloaded are not affected.

### 3. Using the web page

Start the tool (`python run.py`) and open **http://127.0.0.1:8003**.

**Add links.** Paste them into the big box, one link per line (a full Douyin share text on a line works too), then press
**Download** (or Ctrl+Enter). Blank lines and exact repeats are ignored. Very long lists are sent in batches automatically.

**See what is happening.** The coloured bar and the counts under it show the whole queue at a glance. Click a count to jump to
that group. Links are sorted into groups, and a group only appears when it has something in it:

| Group | What is in it | What you can do |
|---|---|---|
| **Needs your decision** | a video you already downloaded, or one that only exists with a watermark | choose to download it anyway, or skip |
| **Downloading** | files being saved right now, with progress, size and speed | pause or cancel |
| **Waiting** | links being looked up, waiting for a free slot, or paused by you | pause, resume or cancel |
| **Failed** | links that went wrong, with the reason in red | **Retry** one, or **Retry all failed** |
| **Done** | finished downloads, newest first, with the file location | copy the path, remove from the list, or **Clear finished** |
| **Skipped and cancelled** | links you skipped or cancelled (closed by default) | retry or remove |

**Retry never gets in the way.** A failed link goes straight back into the queue with one click. It does not wait for the other
videos to finish, it never disturbs downloads that are already running, and you never have to paste the link again.

**Duplicates.** The tool remembers what you have downloaded (in `history.json`). If you add a video you already have, the row
shows where the earlier copy is and asks: **Download again** saves a second copy next to it (`name (1).mp4`), **Skip** does nothing.
If you deleted the earlier file, it is no longer treated as a duplicate.

**Watermarks.** If only a watermarked copy exists, the row says so and waits. **Download with watermark** saves it with a
`_watermarked` suffix. **Skip** moves it to *Failed* with a note, so you can still retry it later.

**Tidying up.** *Remove* and *Clear finished* only take entries off the list. They **never delete your downloaded files**. Cancelling
a download does delete its unfinished part.

**Save folder.** Click *Saving to ...* at the top right to see or change where files go. It is remembered permanently (see section 4).

**Cookies.** The label at the top shows how fresh your Douyin cookies are. Press **Refresh** to renew them now, or **Sign in** to open a
browser window if Douyin shows a check (details in section 5).

If a red *"Can't reach the downloader"* message appears, the terminal running `python run.py` was closed. Start it again.

### 4. Choose where your files are saved (do this once)

By default, files go to the `downloads/` folder inside the project. The easiest way to change it is the **Saving to ...** link at the top
of the web page: type a full folder path and press **Save folder**. Or, on the `/docs` page:

1. On the `/docs` page, open **`PUT /api/settings`** → **Try it out**.
2. Replace the example text with your full folder path and press **Execute**:
   ```json
   { "download_dir": "C:/Users/YourName/Downloads/media" }
   ```
   Mac/Linux example: `"/Users/yourname/Downloads/media"`. On Windows use forward slashes, as above,
   or write every backslash twice (`C:\\Users\\YourName\\...`).
3. A response with `"source": "settings.json"` means it worked. The folder is created if needed and the choice
   is **remembered permanently**, so you never have to set it again when you restart.

**Check the current folder:** open `GET /api/settings` → Try it out → Execute.
**Change it later:** repeat step 2 with a new path. It applies to *new* downloads; files already saved stay where they were.
**Go back to the default:** use `DELETE /api/settings/download-dir`.

If you get *"The DOWNLOAD_DIR environment variable is set..."*, a leftover terminal setting is overriding it.
Close the terminal and open a new one (or run `Remove-Item Env:DOWNLOAD_DIR` in PowerShell / `unset DOWNLOAD_DIR`
on Mac/Linux), then restart the tool. More detail in [Choosing where files are saved](#choosing-where-files-are-saved).

### 5. Douyin cookies: automatic refresh (with a manual backup)

Douyin often refuses requests that don't carry recent browser cookies. The tool can fetch them **by itself**, so you don't
export a file by hand every time you come back to it.

**One-time setup:** run `pip install -r requirements.txt` again (it now includes Playwright). If you have **Google Chrome** installed,
that's all: the tool drives your own Chrome using its **own separate profile** (kept in `cookies/browser-profile`), so your everyday
Chrome profile and logins are never touched. No Chrome? Run `playwright install chromium` once (about 150 MB).

**After that it is automatic:**
- When you add a Douyin link and the cookies are missing or **older than 12 hours**, the tool refreshes them first. It takes about
  15 seconds, and a batch of links shares one refresh.
- If a link still fails with a cookie-style error, the tool refreshes once and **retries that link automatically**. It never
  does this more than once every 10 minutes, so it can't loop.

**The cookie label and buttons (top of the web page):**

| What you see | What it means |
|---|---|
| Green label, "Douyin cookies are fresh" or "...: 3h old" | The cookies are recent. Nothing to do. |
| Amber label, "No Douyin cookies yet" or "...are 20h old" | They will be refreshed automatically the next time you add a Douyin link. |
| **Refresh** button | Fetches fresh cookies **right now** in a hidden browser (about 15 seconds). Use it if you want to refresh before adding links, or after a link failed with a cookie error. A message appears when it's done. |
| **Sign in** button | Opens a **visible** Chrome window on douyin.com. Use it when Douyin shows a slider or captcha to the hidden browser, or when **Refresh** keeps failing. Solve the check (and sign in if you like), then **close the window**. The cookies are saved when you close it, and that profile remembers you next time. The window closes by itself after 10 minutes. |

The two buttons only appear when Playwright is installed. If you hover over an amber label after a failed refresh, the reason is shown.

**Honest limits:** Douyin doesn't publish how long its cookies last, so 12 hours is a cautious guess you can change
(`COOKIE_MAX_AGE_HOURS`). Douyin may sometimes challenge the hidden browser; **Sign in** is the way past that. If a refresh fails,
your existing cookies file is left untouched. To turn the automatic behaviour off, set `COOKIES_AUTO_REFRESH=0`.

#### Manual method (backup)

If you'd rather not use Playwright, or it can't run, export the cookies by hand instead:

Douyin often refuses requests that don't look like they come from a real browser. Giving the tool a cookie file fixes this.
You do **not** need to be logged in; the browser just needs to have visited Douyin recently.

1. In Chrome, Edge or Firefox, open **douyin.com**, let it load, and watch a video or two.
   Solve any slider/captcha if one appears.
2. Install a cookie-export extension such as **"Get cookies.txt LOCALLY"**.
3. While on douyin.com, export cookies in **Netscape `cookies.txt`** format.
4. Save the file as **`cookies/douyin.txt`** inside the project folder.
5. Open `GET /api/health`; it should show `"douyin_cookies_found": true`.

Cookies expire after a while. If downloads start failing with errors about cookies, export a fresh file and replace the old one.
**Never share or commit your cookies file**; it can be used to access your account. (`cookies/` is git-ignored.)

### 6. Other platforms: Xiaohongshu, Weibo, X and Bilibili

Just paste the links. You can mix platforms freely in one batch (for example 3 Douyin, 2 Bilibili and 1 X link). The tool recognises
each link by its address, follows short links (`xhslink.com`, `b23.tv`, `t.co`, `t.cn`), and finds the link inside pasted share text.
Everything else works as before: queue lanes, pause, resume, cancel, retry, duplicate warnings. Each row shows its platform.

| Platform | How it is read | Optional cookies file | Good to know |
|---|---|---|---|
| Xiaohongshu | the tool reads the note page itself (yt-dlp as a backup) | `cookies/xiaohongshu.txt` (use this exact name for rednote.com links too) | gives the **original video without watermark**. The site usually **asks you to log in** (links often open on `rednote.com`), so press **Sign in to Xiaohongshu** at the top of the page once (see below). Share links carry a token that can expire. Picture notes and live photos are saved too. |
| Weibo | yt-dlp | `cookies/weibo.txt` | many videos only play for logged-in visitors, so add cookies if a link fails. Mobile `m.weibo.cn` links are converted on a best-effort basis. |
| X | yt-dlp | `cookies/x.txt` | public posts usually work. Protected or age-restricted posts need cookies. A post with several videos gives you the first one. |
| Bilibili | yt-dlp | `cookies/bilibili.txt` | needs **ffmpeg**. Logged-in cookies unlock the highest qualities. Several parts of one video are separate links (`?p=2`). |

**Signing in to Xiaohongshu (once).** Needs Playwright (section 5, one-time setup).
1. At the top of the web page, press **Sign in to Xiaohongshu**. (The label next to it says "not signed in" until you do.)
2. A Chrome window opens on rednote.com. Log in the way you normally do (QR code or phone number) and wait until you see the feed.
3. **Close the window.** The cookies are saved, and the label turns green ("cookies saved").
4. Press **Retry** on the link that failed.

The login lives in its own separate profile (`cookies/browser-profile-xiaohongshu`), so your everyday Chrome is never touched. Later, if a link hits the
login wall because the saved cookies expired, the tool renews them from that saved login once and retries by itself. If that doesn't work, press **Sign in** again.
In mainland China, set `XIAOHONGSHU_SIGNIN_URL=https://www.xiaohongshu.com/`. Xiaohongshu may show a security check; solve it in the window.

**Cookies for Weibo, X and Bilibili** are optional and manual. Export them exactly like the Douyin ones (section 5, manual method) while on
that site, and save the file under the name in the table. Never share a cookies file.

**ffmpeg** joins a video's picture and sound, which Bilibili (and some X videos) deliver separately. Install it once, then restart the terminal and the tool:
- Windows: open PowerShell and run `winget install ffmpeg`
- Mac: `brew install ffmpeg`
- Linux: `sudo apt install ffmpeg`

Until it is found, the top of the web page shows an amber **ffmpeg not found** label.

**Watermarks:** Douyin and Xiaohongshu give you the clean original. Weibo, X and Bilibili files are saved exactly as the platform serves them; the tool does not try to
remove anything from them.

**Progress and large files:** for these platforms the progress bar covers picture and sound together. The queue picks the lane from the size the platform reports
(unknown size goes to the one-at-a-time lane). Pause and resume continue from the partial download, and cancel deletes the unfinished pieces.

### 7. Pictures and live photos

Paste a picture post exactly like a video link. The tool notices what the post contains.

- **One link, several files.** A post with 9 pictures becomes 9 files in your save folder, numbered in order:
  `Title_id_01.jpg`, `Title_id_02.jpg`, and so on. The row shows how many files there are ("3 of 9 files") and one progress bar for the whole post.
- **Live photos are saved as their MP4 clip only**, not as a still picture plus a clip. A post that mixes pictures and live photos gives you a mix of `.jpg`/`.webp` and `.mp4` files.
- **File types are checked.** Websites often serve a different picture format than the address suggests, so the tool looks inside each file and gives it the right ending (`.jpg`, `.png`, `.webp`, `.gif`, `.heic`, `.avif`).
- **Same controls as videos.** Pause, resume, cancel, retry and the duplicate warning all work. Files that already finished are kept and skipped, so **Retry** or **Resume** only fetches what is missing. Cancel removes unfinished pieces but keeps finished files.
- **Duplicates.** The first file of the post is what the tool remembers. Choosing *Download again* saves a second set with `(1)` in the names.
- **The path** shown on a finished row is the first file. All the files sit together in the same flat folder.

| Platform | Pictures come from | Notes |
|---|---|---|
| Douyin | the post's own data | clean pictures, live photos as MP4 |
| Xiaohongshu | the note's own data | needs your login (section 6); live photos as MP4 |
| Weibo, X, Bilibili | gallery-dl, used when yt-dlp finds no video | cookies may be needed for private or sensitive posts; Bilibili is best effort |

**Install:** run `pip install -r requirements.txt` again. It now includes **gallery-dl**.

**Douyin live photos.** Douyin's mobile share page leaves out the video clip of a live photo, so for every Douyin **picture post** the tool also opens the
full web page in its own Chrome (the same separate profile used for cookies) and uses the clip from there. This needs Playwright (section 5) and adds
roughly 15 seconds to each Douyin picture post. If the browser can't be used, you still get the plain pictures. To turn the lookup off, set `DOUYIN_LIVE_LOOKUP=0`.

**If a live photo comes out as a plain picture instead of an MP4:** the tool did not find the video clip in that post's data. Run

```bash
python diagnose_pictures.py "<the link or share text>"
```

It prints how the post is laid out (the names of the fields in each picture, and where it looks for a clip). It prints no cookie values, so
it is safe to paste when asking for help. This works for Douyin and Xiaohongshu links. For Douyin, add `--web` (`python diagnose_pictures.py --web "<link>"`) to also
show what the full web page returns.

### 8. Download a Douyin video

1. In the Douyin app or website, tap **Share → Copy link**.
2. On `/docs`, open **`POST /api/jobs`** → **Try it out**.
3. Paste what you copied as the `url`. A bare link works, and so does the **whole share text** Douyin copies
   (the tool finds the link inside it):
   ```json
   { "url": "https://v.douyin.com/XXXXXXX/" }
   ```
4. Press **Execute**. The response contains an **`id`**; copy it.
5. Open **`GET /api/jobs/{job_id}`**, paste the `id`, and Execute. Repeat to watch progress:
   - `status` moves from `resolving` to `downloading` to `done`
   - `bytes_done` / `bytes_total` show how much is downloaded
6. When `status` is `done`, the **`path`** field gives the exact location of your video.

**See everything at once:** `GET /api/jobs` lists all jobs from this session.

### 9. Download many links at once

1. On `/docs`, open **`POST /api/jobs/bulk`** → **Try it out**.
2. Put every link (or full share text) in the list, one per line of the list, and press **Execute**:
   ```json
   {
     "urls": [
       "https://v.douyin.com/AAAAAAA/",
       "https://v.douyin.com/BBBBBBB/",
       "https://v.douyin.com/CCCCCCC/"
     ]
   }
   ```
3. You get one job per link back. Blank entries and exact duplicates are ignored. Up to 100 links per request
   (send more in batches).
4. Watch them with `GET /api/jobs` (everything) or `GET /api/queue` (a quick count per status).

**How the queue works:**
- Links are looked up a few at a time (3), so a big paste doesn't get you rate-limited by the platform.
- Each file is then placed in a **lane** by its size:
  - **small lane** (under 500 MB): up to **4 downloads at the same time**
  - **large lane** (500 MB or more, or size unknown): **one at a time**, so a multi-GB video never competes with another one
- The two lanes are independent: a huge video downloading never holds up your small files.
- Jobs waiting for a free slot show `waiting`. Every job has a `lane` field so you can see where it went.
- A video that is waiting for your watermark decision doesn't use up any slot.
- If you send the same video twice, each copy is saved under its own name (`name.mp4`, `name (1).mp4`), never overwriting.

You can still use `POST /api/jobs` for one link at a time; it goes through the same queue.

You can change the numbers (see [Configuration](#configuration)), for example to run 2 large downloads at once.

### 10. Pause, resume, cancel and retry

Every link (job) has its own controls. On `/docs`, open the action, press **Try it out**, paste the job's `id`, and **Execute**.

| I want to... | Use | What happens |
|---|---|---|
| Stop a download for now | `POST /api/jobs/{job_id}/pause` | Stops right away and frees its download slot so the next link can start. What was already downloaded is **kept**. |
| Continue a paused download | `POST /api/jobs/{job_id}/resume` | Carries on **from where it stopped**, into the same file. |
| Abandon a link | `POST /api/jobs/{job_id}/cancel` | Stops it and **deletes** the partly downloaded file. Works on waiting, paused and downloading links. |
| Try a failed link again | `POST /api/jobs/{job_id}/retry` | Puts the **same job** straight back in the queue. No need to paste the link again. |
| Retry every failed link | `POST /api/jobs/retry-failed` | Re-queues all failed jobs at once. |

**Retrying never disturbs the rest of the queue.** A retried link doesn't wait for the other videos to finish; it only waits
for a free slot in its lane (a small file can start as soon as one of the 4 small slots is free). Downloads already running keep going,
and videos that finished are never downloaded again.

A job that was interrupted halfway (for example, the network dropped) keeps its partial file, so **retry continues from that point**
instead of starting over. A cancelled job starts from scratch if you retry it.

Rules: you can't pause a finished job, resume one that isn't paused, or retry one that hasn't failed or been cancelled. The tool
answers with a short message explaining why instead of doing anything.

### 11. Understanding job statuses

| status | meaning | what you do |
|---|---|---|
| `queued` / `resolving` | finding the real video address and file size | wait |
| `waiting` | ready, waiting for a free download slot in its lane | wait |
| `downloading` | saving to disk | wait |
| `paused` | stopped by you; partial file kept | `resume` when ready |
| `done` | finished; see `path` | enjoy |
| `duplicate` | you already downloaded this video | `download-again` or `skip-duplicate` |
| `needs_decision` | only a **watermarked** copy exists | choose below |
| `failed` | something went wrong; read `error` | fix the cause, then `retry` (see troubleshooting) |
| `cancelled` | stopped by you; partial file deleted | `retry` if you change your mind |
| `skipped` | you chose not to download a duplicate | remove it from the list |

**When a video is `needs_decision`:** the tool could not find a clean version and will not download anything until you choose.
- To download it anyway: `POST /api/jobs/{job_id}/accept-watermarked` (saved with a `_watermarked` suffix in the file name).
- To skip it: `POST /api/jobs/{job_id}/skip`.

Other jobs keep downloading while one waits for your decision.

**When a video is a `duplicate`:** `POST /api/jobs/{job_id}/download-again` saves a second copy under a new name;
`POST /api/jobs/{job_id}/skip-duplicate` does nothing. The job's `duplicate_of` field shows where the earlier copy is.

**Tidying the list:** `DELETE /api/jobs/{job_id}` removes one finished, failed, cancelled or skipped job from the list, and
`POST /api/jobs/clear-finished` removes all done, skipped and cancelled ones. Downloaded files are never deleted.

**When a job `failed`:** nothing is retried automatically. Fix the cause (see below), then use `POST /api/jobs/{job_id}/retry`
(or `POST /api/jobs/retry-failed` for all of them). If a large download was interrupted, the retry **continues from where it stopped**.

### 12. Troubleshooting

| What you see | Likely cause and fix |
|---|---|
| `Fresh cookies (not necessarily logged in) are needed` | Press **Refresh** next to the cookie label at the top of the page (section 5). Without Playwright, export a fresh `cookies/douyin.txt` by hand instead, and run `pip install -U yt-dlp`. |
| `Video not found in share page data` | Douyin showed a placeholder page. Refresh your cookies. If the video was deleted or private, it can't be downloaded. |
| `No supported link found` | The pasted text had no link from a supported platform (Douyin, Xiaohongshu, Weibo, X, Bilibili). Copy the link again from the app. |
| `ffmpeg is needed to join this video's picture and sound` | Install ffmpeg (section 6), restart the terminal and the tool, then press **Retry**. |
| `...asked for a login before showing this note` | Press **Sign in to Xiaohongshu** at the top of the page, log in once in the window, close it, then press **Retry** (section 6). Without Playwright, export your cookies by hand instead and save them as `cookies/xiaohongshu.txt`. |
| `Xiaohongshu did not return the note` | The share link may have expired: copy a fresh one from the app. Otherwise add `cookies/xiaohongshu.txt` (section 6). |
| `Try adding your cookies for this site` | Export cookies for that platform and save them as shown in section 6, then press **Retry**. |
| `This picture post has no downloadable pictures` / `This note has no downloadable pictures or video` | The post contains nothing the tool can save. Try the link in your browser to check it still exists. |
| `gallery-dl is not installed` | Run `pip install -r requirements.txt` again (it now includes gallery-dl), then press **Retry**. |
| Job is `done` but you can't find the file | Open `GET /api/health` and look at `download_dir`, or read the job's `path`. |
| Anything else | Run `python diagnose.py "<your link or share text>"` and read the output. It shows what each stage sees and never prints cookie values, so it is safe to share when asking for help. |

Douyin changes its site often, so a link that worked last week may need a fresh cookie file or an updated yt-dlp
(`pip install -U yt-dlp`).

### 13. Good to know

- The tool only listens on your own computer (`127.0.0.1`) and has **no login**. Keep it that way; see [Security](#️-security-there-is-no-login).
- Very large files (several GB) are streamed to disk in small pieces, so they won't exhaust your memory, and they download one at a time.
- All files go into one flat folder, with no sub-folders.
- `history.json` (next to `run.py`, git-ignored) remembers what you downloaded so duplicates can be flagged. Deleting a video file means it is no longer treated as a duplicate.
- Only download content you own or have permission to save (see [Responsible use](#responsible-use)).

## Choosing where files are saved

By default, files go to the `downloads/` folder inside the project. You can pick any folder **once**
and the tool remembers it forever, with no flags to type on each start.

**Set it (first time, or whenever you want to change it):**

1. Start the app (`python run.py`) and open **http://127.0.0.1:8003/docs**.
2. Expand `PUT /api/settings` → *Try it out*.
3. Enter a **full path** and click *Execute*:
   ```json
   { "download_dir": "C:\\Users\\YourName\\Downloads\\media" }
   ```
   (Mac/Linux example: `"/Users/yourname/Downloads/media"`. On Windows, write each backslash twice or use forward slashes: `"C:/Users/YourName/Downloads/media"`.)
4. The folder is created if needed and the choice is saved to `settings.json`, so it **survives restarts**.

**Check it:** `GET /api/settings` shows the current folder and where the setting comes from
(`default`, `settings.json` or `environment`). Each finished job also reports its full file `path`.

**Go back to the default:** `DELETE /api/settings/download-dir`.

**Prefer editing a file?** Create `settings.json` next to `run.py` and restart:
```json
{ "download_dir": "C:/Users/YourName/Downloads/media" }
```

Notes:
- A change applies to **new** downloads. Files already saved stay where they are.
- The `DOWNLOAD_DIR` environment variable, if set, overrides everything (handy for Docker later). The API
  will refuse to change the folder while it is set.
- `settings.json` is git-ignored, so your personal paths are never committed.

## Cookies (optional, but often needed for Douyin)

Some Douyin links only work when you look "logged in". To provide that:

1. Log into douyin.com in your browser.
2. Export cookies in **Netscape `cookies.txt` format** using a browser extension
   (for example "Get cookies.txt LOCALLY" on Chrome/Edge/Firefox).
3. Save the file as `cookies/douyin.txt`.

`GET /api/health` shows `douyin_cookies_found: true` when it's picked up.
The `cookies/` folder is git-ignored. **Never commit or share your cookies file**;
it grants access to your account.

## Troubleshooting a link

```bash
python diagnose.py "<paste the link or full share text>"
```

Prints what each stage sees (cookies loaded, video ID, share-page status, why no video was found).
It never prints cookie values, so it is safe to paste when asking for help.

## Configuration

Environment variables (all optional):

| variable | default | purpose |
|---|---|---|
| `DOWNLOAD_DIR` | *(unset)* | overrides the saved download folder (see above) |
| `DOUYIN_COOKIES` | `./cookies/douyin.txt` | cookies file path |
| `HOST` | `127.0.0.1` | interface to listen on |
| `PORT` | `8003` | port |
| `XIAOHONGSHU_COOKIES`, `WEIBO_COOKIES`, `X_COOKIES`, `BILIBILI_COOKIES` | `./cookies/<platform>.txt` | where each platform's optional cookies file is read from |
| `LARGE_FILE_MB` | `500` | files at or above this size (or of unknown size) use the large lane |
| `MAX_SMALL_CONCURRENT` | `4` | simultaneous downloads in the small lane |
| `MAX_LARGE_CONCURRENT` | `1` | simultaneous downloads in the large lane |
| `MAX_RESOLVE_CONCURRENT` | `3` | links looked up at the same time |
| `MAX_BULK_LINKS` | `100` | most links accepted in one bulk request |
| `HISTORY_FILE` | `./history.json` | where remembered downloads are stored (for duplicate warnings) |
| `COOKIES_AUTO_REFRESH` | `1` | set to `0` to turn automatic Douyin cookie refresh off |
| `COOKIE_MAX_AGE_HOURS` | `12` | cookies older than this are refreshed before the next Douyin lookup |
| `COOKIE_RETRY_MINUTES` | `10` | minimum gap between automatic refresh attempts |
| `COOKIE_SETTLE_SECONDS` | `8` | how long the hidden browser stays on douyin.com |
| `COOKIE_SIGNIN_SECONDS` | `600` | longest a *Sign in* window may stay open |
| `XIAOHONGSHU_SIGNIN_URL` | `https://www.rednote.com/` | the site opened by *Sign in to Xiaohongshu* (use `https://www.xiaohongshu.com/` in mainland China) |
| `COOKIE_PROFILE_DIR` | `./cookies/browser-profile` | the separate browser profile used for refreshing |
| `DOUYIN_LIVE_LOOKUP` | `1` | set to `0` to skip the browser lookup that finds Douyin live-photo clips |

## ⚠️ Security: there is no login

This tool has **no authentication**. It listens on `127.0.0.1` (this computer only) so nobody
else can reach it. **Do not** set `HOST=0.0.0.0`, and do not expose it through a tunnel,
port-forward or public host, until authentication has been added. Otherwise anyone who finds the
address can use your machine and bandwidth as a downloader.

## Tests

```bash
python -m pytest -q
```

## Known limitations

- Douyin changes its pages and signing often. When it breaks, the error says whether the
  share-page method or the yt-dlp fallback failed. Updating yt-dlp (`pip install -U yt-dlp`) often helps.
- A post with several **videos** gives you only the first one (several pictures are fine). Pictures and live photos for Weibo, X and Bilibili depend on gallery-dl.
- Not tested against live traffic from any platform. Please report what happens on your first real links, with the full error text.
- Weibo, X and Bilibili depend on yt-dlp. When one breaks, `pip install -U yt-dlp` is the first thing to try.
- Cookie refresh is automatic for Douyin only. Cookies for the other platforms are exported by hand.

## Roadmap

- [x] **1.** Skeleton, API, resumable streaming download, Douyin single link
- [x] **2.** Queue and concurrency: parallel small files, one-at-a-time large files
- [x] **3.** Pause / resume / cancel per item, plus one-click retry for failed items
- [x] **4.** Web UI: batch paste, live progress, status groups, retry buttons, duplicate prompt, watermark decision buttons
- [x] **5.** More platforms: Weibo, Xiaohongshu, X, Bilibili (mixed batches)
- [x] **6.** Images and live photos (MP4)
- [ ] **7.** Dockerfile and final README

## Responsible use

Only download content you own or have permission to save, and follow each platform's terms and
your local copyright law. Removing a watermark does not change who owns the content.