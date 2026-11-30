"""TikTok access for Scout.

- Video metadata, captions and creator stats come from the JSON TikTok embeds in its pages.
- Profile listings and media downloads go through yt-dlp.
- Hashtag pages need a real browser, so they use Playwright (only installed when a hashtag is watched).

All requests are read-only and paced by the caller.
"""
import io
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import config
from .transcribe import MEDIA_FORMAT, parse_vtt

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
CDN_HEADERS = {"User-Agent": UA, "Referer": "https://www.tiktok.com/"}
_session = requests.Session()
_session.headers.update(HEADERS)

# TikTok statusCodes that mean the video is gone for good (removed, private, unavailable).
GONE_CODES = {10204, 10216, 10222, 10231}
# Profile statusCodes for an account that does not exist (renamed or deleted).
MISSING_ACCOUNT_CODES = {10202, 10221}


class TikTokError(RuntimeError):
    pass


class TikTokGone(TikTokError):
    """Deleted or private: retrying will not help."""


def _num(x):
    try:
        return int(x) if x not in (None, "") else None
    except (TypeError, ValueError):
        return None


def iso(ts):
    ts = _num(ts)
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat() if ts else None


def video_id(url):
    m = re.search(r"/(?:video|photo)/(\d{8,})", url or "")
    return m.group(1) if m else None


def canonical_url(handle, vid, is_photo=False):
    return f"https://www.tiktok.com/@{handle}/{'photo' if is_photo else 'video'}/{vid}"


def with_backoff(fn, tries=3, base=20):
    """scriptbreak.py's retry, with shorter waits for CI."""
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # yt-dlp raises DownloadError; network errors vary
            if i == tries - 1:
                raise
            wait = base * (2 ** i)
            print(f"   ! {str(e)[:100]} (retrying in {wait}s)", flush=True)
            time.sleep(wait)


# ---------- page JSON ----------

def _rehydration(html):
    import json
    m = re.search(r'<script[^>]+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html or "", re.S)
    return json.loads(m.group(1)).get("__DEFAULT_SCOPE__", {}) if m else None


def _page(url):
    """Fetch a TikTok page and return (final_url, embedded JSON scope). Falls back to a browser TLS fingerprint."""
    last = None
    for attempt in range(3):
        try:
            if attempt == 0:
                r = _session.get(url, timeout=30)
            else:
                from curl_cffi import requests as creq
                r = creq.get(url, impersonate="chrome", timeout=30, headers={"Accept-Language": "en-US,en;q=0.9"})
            scope = _rehydration(r.text)
            if scope is not None:
                return str(r.url), scope
            last = f"HTTP {r.status_code}, no page data"
        except Exception as e:  # noqa: BLE001
            last = f"{type(e).__name__}: {str(e)[:120]}"
        time.sleep(3 * (attempt + 1))
    raise TikTokError(f"{url}: {last}")


def page_url(url):
    """TikTok's /photo/ page carries no video-detail data, but the same id's /video/ page does."""
    return re.sub(r"/photo/(\d{8,})", r"/video/\1", url or "")


def fetch_video(url):
    """Return (itemStruct, final_url) for a video or photo post URL (short links resolve too)."""
    final_url, scope = _page(page_url(url))
    vd = scope.get("webapp.video-detail") or {}
    item = (vd.get("itemInfo") or {}).get("itemStruct")
    if not item:
        code = vd.get("statusCode")
        msg = f"video unavailable (statusCode {code} {vd.get('statusMsg') or ''})".strip()
        raise (TikTokGone if code in GONE_CODES else TikTokError)(msg)
    return item, final_url


def _trim_raw(item):
    """Fields worth keeping for later flags, without TikTok's signed URLs and bulk."""
    video = item.get("video") or {}
    music = item.get("music") or {}
    image_post = item.get("imagePost") or {}
    return {
        "desc": item.get("desc"),
        "createTime": item.get("createTime"),
        "stats": item.get("stats"),
        "statsV2": item.get("statsV2"),
        "authorStats": item.get("authorStats"),
        "music": {k: music.get(k) for k in ("id", "title", "authorName", "original", "duration")},
        "video": {k: video.get(k) for k in ("duration", "width", "height", "ratio", "definition", "VQScore")},
        "challenges": [c.get("title") for c in item.get("challenges") or []],
        "textExtra": [{k: t.get(k) for k in ("hashtagName", "userUniqueId", "type")}
                      for t in item.get("textExtra") or []],
        "photo_count": len(image_post.get("images") or []) or None,
        "diversificationLabels": item.get("diversificationLabels"),
        "suggestedWords": item.get("suggestedWords"),
        "isAd": item.get("isAd"),
        "locationCreated": item.get("locationCreated"),
        "textLanguage": item.get("textLanguage"),
        "subtitleLangs": [s.get("LanguageCodeName") for s in video.get("subtitleInfos") or []],
    }


def parse_item(item):
    """itemStruct -> (videos row, cover url, subtitleInfos)."""
    author = item.get("author") or {}
    stats, stats2 = item.get("stats") or {}, item.get("statsV2") or {}
    video, music = item.get("video") or {}, item.get("music") or {}
    image_post = item.get("imagePost") or {}
    is_photo = bool(image_post)
    vid = str(item.get("id"))
    handle = author.get("uniqueId")

    def stat(key):  # statsV2 holds exact counts as strings; stats may be rounded
        v = _num(stats2.get(key))
        return v if v is not None else _num(stats.get(key))

    tags = {(c.get("title") or "").lower() for c in item.get("challenges") or []}
    tags |= {(t.get("hashtagName") or "").lower() for t in item.get("textExtra") or []}
    cover = video.get("originCover") or video.get("cover")
    if not cover and is_photo:
        cover = next(iter(((image_post.get("cover") or {}).get("imageURL") or {}).get("urlList") or []), None)

    row = {
        "id": vid,
        "platform": "tiktok",
        "url": canonical_url(handle, vid, is_photo),
        "creator": handle,
        "title": item.get("desc") or "",
        "hashtags": sorted(t for t in tags if t),
        "posted_at": iso(item.get("createTime")),
        "duration_s": _num(video.get("duration")) or None,
        "views": stat("playCount"),
        "likes": stat("diggCount"),
        "comments": stat("commentCount"),
        "shares": stat("shareCount"),
        "saves": stat("collectCount"),
        "creator_followers": _num((item.get("authorStats") or {}).get("followerCount")),
        "is_photo": is_photo,
        "is_mine": (handle or "").lower() in config.MY_HANDLES,
        "sound_title": music.get("title"),
        "sound_original": music.get("original"),
        "raw": _trim_raw(item),
    }
    return row, cover, video.get("subtitleInfos") or []


def fetch_captions(subtitle_infos):
    """TikTok's own English captions -> ([{start, end, text}], source).

    Speech-recognition (ASR) or creator tracks only; machine-translated (MT) tracks can drift from
    what is said, so those fall back to Whisper.
    """
    for s in subtitle_infos or []:
        lang = str(s.get("LanguageCodeName") or "").lower()
        fmt = str(s.get("Format") or "webvtt").lower()
        if not lang.startswith("en") or fmt != "webvtt" or not s.get("Url") or s.get("Source") == "MT":
            continue
        try:
            r = _session.get(s["Url"], headers=CDN_HEADERS, timeout=30)
            if r.ok:
                segs = parse_vtt(r.text)
                if segs:
                    return segs, s.get("Source") or "unknown"
        except requests.RequestException:
            continue
    return None, None


# ---------- creators ----------

def profile_stats(handle):
    _, scope = _page(f"https://www.tiktok.com/@{handle}")
    ud = scope.get("webapp.user-detail") or {}
    info = ud.get("userInfo") or {}
    user, st, st2 = info.get("user") or {}, info.get("stats") or {}, info.get("statsV2") or {}
    if not user:
        code = ud.get("statusCode")
        if code in MISSING_ACCOUNT_CODES:
            raise TikTokGone(f"@{handle}: account not found (renamed or deleted, statusCode {code})")
        raise TikTokError(f"@{handle}: profile unavailable (statusCode {code})")

    def stat(key):
        v = _num(st2.get(key))
        return v if v is not None else _num(st.get(key))

    return {"handle": handle, "sec_uid": user.get("secUid"), "nickname": user.get("nickname"),
            "followers": stat("followerCount"), "hearts": stat("heartCount") or stat("heart"),
            "video_count": stat("videoCount")}


def list_profile(handle, limit, sec_uid=None):
    """Latest posts for a creator with their current counts (no downloads).

    If yt-dlp cannot read the profile page, the secUid from profile_stats() lets it go
    straight to the listing API ("tiktokuser:<secUid>").
    """
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "playlistend": limit}

    def go(target):
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(target, download=False)

    try:
        info = with_backoff(lambda: go(f"https://www.tiktok.com/@{handle}"), tries=2)
    except Exception:
        if not sec_uid:
            raise
        info = with_backoff(lambda: go(f"tiktokuser:{sec_uid}"), tries=2)
    out = []
    for e in info.get("entries") or []:
        vid = str(e.get("id") or "")
        if not vid.isdigit():
            continue
        out.append({
            "id": vid, "url": canonical_url(handle, vid), "creator": handle,
            "title": e.get("description") or e.get("title") or "",
            "posted_at": iso(e.get("timestamp")), "duration_s": e.get("duration"),
            "views": e.get("view_count"), "likes": e.get("like_count"), "comments": e.get("comment_count"),
            "shares": e.get("repost_count"), "saves": e.get("save_count"),
            # a flat listing marks photo posts only by their URL; None means it can't tell
            "is_photo": True if "/photo/" in (e.get("url") or e.get("webpage_url") or "") else None,
        })
    if not out:
        raise TikTokError(f"@{handle}: no posts listed")
    return out


def list_hashtag(tag, limit):
    """Top posts on a hashtag page as itemStructs. Needs Playwright + Chromium."""
    from playwright.sync_api import sync_playwright
    items = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        page = browser.new_context(user_agent=UA, locale="en-US", viewport={"width": 1280, "height": 900}).new_page()

        def on_response(resp):
            if "/api/challenge/item_list" in resp.url:
                try:
                    items.extend(resp.json().get("itemList") or [])
                except Exception:  # noqa: BLE001
                    pass

        page.on("response", on_response)
        page.goto(f"https://www.tiktok.com/tag/{tag}", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(7000)
        for _ in range(4):
            if len(items) >= limit:
                break
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(3000)
        browser.close()
    seen, out = set(), []
    for it in items:
        if it.get("id") and it["id"] not in seen:
            seen.add(it["id"])
            out.append(it)
    if not out:
        raise TikTokError(f"#{tag}: no posts loaded")
    return out[:limit]


def list_search(query, limit):
    """Top video results for a keyword search as itemStructs. Needs Playwright + Chromium.
    TikTok sometimes gates search for logged-out visitors; an empty page raises TikTokError."""
    from urllib.parse import quote
    from playwright.sync_api import sync_playwright
    items = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        page = browser.new_context(user_agent=UA, locale="en-US", viewport={"width": 1280, "height": 900}).new_page()

        def on_response(resp):
            if "/api/search/item/full" in resp.url or "/api/search/general/full" in resp.url:
                try:
                    data = resp.json()
                    items.extend(data.get("item_list") or [])
                    items.extend(d["item"] for d in data.get("data") or [] if isinstance(d, dict) and d.get("item"))
                except Exception:  # noqa: BLE001
                    pass

        page.on("response", on_response)
        page.goto(f"https://www.tiktok.com/search/video?q={quote(query)}", wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(7000)
        for _ in range(4):
            if len(items) >= limit:
                break
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(3000)
        browser.close()
    seen, out = set(), []
    for it in items:
        if it.get("id") and it["id"] not in seen:
            seen.add(it["id"])
            out.append(it)
    if not out:
        raise TikTokError(f"search '{query}': no posts loaded")
    return out[:limit]


# ---------- media ----------

def download_media(url, dest_dir):
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "format": MEDIA_FORMAT,
            "outtmpl": f"{dest_dir}/%(id)s.%(ext)s", "retries": 3}

    def go():
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=True)

    info = with_backoff(go)
    files = [p for p in Path(dest_dir).glob(f"{info['id']}.*") if p.suffix not in (".part", ".ytdl", ".vtt")]
    if not files:
        raise TikTokError("download finished but no file was written")
    return files[0]


def to_webp(image):
    from PIL import Image
    im = image if isinstance(image, Image.Image) else Image.open(io.BytesIO(image))
    im = im.convert("RGB")
    im.thumbnail(config.THUMB_BOX)
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=config.THUMB_QUALITY, method=6)
    return buf.getvalue()


def thumbnail_from_url(cover_url):
    r = _session.get(cover_url, headers=CDN_HEADERS, timeout=30)
    r.raise_for_status()
    return to_webp(r.content)


def thumbnail_from_media(path):
    """First decodable frame (the spec's ffmpeg fallback, done with PyAV)."""
    import av
    with av.open(str(path)) as container:
        for frame in container.decode(video=0):
            return to_webp(frame.to_image())
    raise TikTokError("no video frame to use as a thumbnail")
