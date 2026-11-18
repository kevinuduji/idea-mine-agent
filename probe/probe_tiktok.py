#!/usr/bin/env python3
"""Probe whether TikTok blocks GitHub-hosted runners.

Runs read-only checks against a few public TikTok URLs (the same kinds of
requests Scout will make) and writes a JSON report plus a markdown summary.
Each check is isolated, so one failure never hides the others. Always exits 0.

  python probe/probe_tiktok.py --label a --out probe-out/a
"""
import argparse
import io
import json
import os
import platform
import re
import time
import traceback
from pathlib import Path

import requests

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
# Same format string as scriptbreak.py: TikTok's audio-only track is often just the song.
MEDIA_FORMAT = ("b[acodec!=none][vcodec!=none][height<=720]/"
                "b[acodec!=none][vcodec!=none]/ba/b")
TARGETS = json.loads((Path(__file__).parent / "targets.json").read_text())


# ---------- helpers ----------

def run(results, name, fn, *args, **kwargs):
    """Time one check and record ok/data/error without raising."""
    t0 = time.time()
    entry = {"name": name}
    try:
        entry["data"] = fn(*args, **kwargs)
        entry["ok"] = True
    except Exception as e:  # noqa: BLE001 - a probe must never crash
        entry["ok"] = False
        entry["error"] = f"{type(e).__name__}: {str(e)[:400]}"
        entry["trace"] = traceback.format_exc()[-800:]
    entry["seconds"] = round(time.time() - t0, 2)
    results.append(entry)
    status = "ok" if entry["ok"] else "FAIL " + entry.get("error", "")[:160]
    print(f"[{entry['seconds']:>6}s] {name}: {status}", flush=True)
    return entry


def rehydration(html):
    m = re.search(r'<script[^>]+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html, re.S)
    return json.loads(m.group(1)) if m else None


def item_summary(item):
    stats = item.get("stats") or {}
    stats2 = item.get("statsV2") or {}
    video = item.get("video") or {}
    music = item.get("music") or {}
    author = item.get("author") or {}
    return {
        "id": item.get("id"),
        "createTime": item.get("createTime"),
        "author": author.get("uniqueId"),
        "author_followers": (item.get("authorStats") or {}).get("followerCount"),
        "plays": stats.get("playCount") or stats2.get("playCount"),
        "likes": stats.get("diggCount") or stats2.get("diggCount"),
        "comments": stats.get("commentCount") or stats2.get("commentCount"),
        "shares": stats.get("shareCount") or stats2.get("shareCount"),
        "saves": stats.get("collectCount") or stats2.get("collectCount"),
        "duration": video.get("duration"),
        "has_cover": bool(video.get("cover") or video.get("originCover")),
        "has_playAddr": bool(video.get("playAddr")),
        "subtitle_langs": [s.get("LanguageCodeName") for s in video.get("subtitleInfos") or []],
        "music_original": music.get("original"),
        "is_photo": bool(item.get("imagePost")),
        "desc_chars": len(item.get("desc") or ""),
    }


def video_page_check(resp):
    html = resp.text
    out = {"status": resp.status_code, "final_url": resp.url, "html_bytes": len(html)}
    data = rehydration(html)
    out["has_rehydration"] = data is not None
    if data:
        vd = (data.get("__DEFAULT_SCOPE__") or {}).get("webapp.video-detail") or {}
        out["statusCode"] = vd.get("statusCode")
        out["statusMsg"] = vd.get("statusMsg")
        item = (vd.get("itemInfo") or {}).get("itemStruct")
        out["has_item"] = bool(item)
        if item:
            out["item"] = item_summary(item)
    if not out.get("has_item"):
        raise RuntimeError(f"no itemStruct (status {resp.status_code}, rehydration={out['has_rehydration']}, "
                           f"statusCode={out.get('statusCode')}, {len(html)} bytes)")
    return out


# ---------- checks ----------

def egress_ip():
    r = requests.get("https://ipinfo.io/json", timeout=15)
    j = r.json()
    return {k: j.get(k) for k in ("ip", "org", "city", "region", "country")}


def oembed(url):
    r = requests.get("https://www.tiktok.com/oembed", params={"url": url}, headers=HEADERS, timeout=30)
    r.raise_for_status()
    j = r.json()
    return {"status": r.status_code, "author": j.get("author_unique_id"),
            "has_thumbnail": bool(j.get("thumbnail_url")), "title_chars": len(j.get("title") or "")}


def page_requests(url):
    return video_page_check(requests.get(url, headers=HEADERS, timeout=30))


def page_curl_cffi(url):
    from curl_cffi import requests as creq
    return video_page_check(creq.get(url, impersonate="chrome", timeout=30))


def short_link(url):
    r = requests.get(url, headers=HEADERS, timeout=30, allow_redirects=True)
    final = r.url
    if "/video/" not in final and "/photo/" not in final:
        raise RuntimeError(f"short link did not resolve to a video (status {r.status_code}, final {final[:120]})")
    return {"status": r.status_code, "final_url": final.split("?")[0]}


def ytdlp_info(url):
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as ydl:
        info = ydl.extract_info(url, download=False)
    thumbs = info.get("thumbnails") or []
    subs = info.get("subtitles") or {}
    return {
        "id": info.get("id"), "uploader": info.get("uploader"), "duration": info.get("duration"),
        "views": info.get("view_count"), "likes": info.get("like_count"), "comments": info.get("comment_count"),
        "reposts": info.get("repost_count"), "saves": info.get("save_count"), "timestamp": info.get("timestamp"),
        "thumbnail": info.get("thumbnail"), "thumbnail_count": len(thumbs),
        "subtitle_langs": list(subs), "subtitle_url": next(
            (fmt.get("url") for lang, fmts in subs.items() if lang.startswith("en") for fmt in fmts if fmt.get("url")), None),
        "format_count": len(info.get("formats") or []),
    }


def ytdlp_download(url, outdir):
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "format": MEDIA_FORMAT,
            "outtmpl": f"{outdir}/%(id)s.%(ext)s"}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    files = [p for p in Path(outdir).glob(f"{info['id']}.*") if not p.name.endswith(".part")]
    if not files:
        raise RuntimeError("download finished but no file found")
    f = files[0]
    return {"bytes": f.stat().st_size, "ext": f.suffix, "format_id": info.get("format_id"),
            "height": info.get("height"), "path": str(f), "duration": info.get("duration")}


def thumbnail(url):
    if not url:
        raise RuntimeError("no thumbnail url from metadata")
    r = requests.get(url, headers={"User-Agent": UA, "Referer": "https://www.tiktok.com/"}, timeout=30)
    r.raise_for_status()
    from PIL import Image
    im = Image.open(io.BytesIO(r.content)).convert("RGB")
    w, h = im.size
    im.thumbnail((360, 640))
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=70)
    return {"status": r.status_code, "content_type": r.headers.get("content-type"), "bytes": len(r.content),
            "size": [w, h], "webp_360_bytes": len(buf.getvalue()),
            "expires_param": bool(re.search(r"x-expires=|expires=", url))}


def captions(sub_url):
    if not sub_url:
        return {"available": False}
    r = requests.get(sub_url, headers={"User-Agent": UA, "Referer": "https://www.tiktok.com/"}, timeout=30)
    r.raise_for_status()
    cues = r.text.count("-->")
    return {"available": True, "status": r.status_code, "bytes": len(r.content), "cues": cues}


def ytdlp_profile(handle, limit=10):
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "extract_flat": "in_playlist", "playlistend": limit}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://www.tiktok.com/@{handle}", download=False)
    entries = list(info.get("entries") or [])
    if not entries:
        raise RuntimeError("profile returned 0 entries")
    return {"entries": len(entries), "first_ids": [e.get("id") for e in entries[:3]],
            "has_views": sum(1 for e in entries if e.get("view_count") is not None)}


def profile_page(handle):
    r = requests.get(f"https://www.tiktok.com/@{handle}", headers=HEADERS, timeout=30)
    data = rehydration(r.text)
    if not data:
        raise RuntimeError(f"no rehydration JSON (status {r.status_code}, {len(r.text)} bytes)")
    ud = (data.get("__DEFAULT_SCOPE__") or {}).get("webapp.user-detail") or {}
    ui = ud.get("userInfo") or {}
    stats = ui.get("stats") or {}
    if not ui.get("user"):
        raise RuntimeError(f"no userInfo (statusCode {ud.get('statusCode')})")
    return {"status": r.status_code, "statusCode": ud.get("statusCode"),
            "followers": stats.get("followerCount"), "videos": stats.get("videoCount"),
            "has_secUid": bool((ui.get("user") or {}).get("secUid"))}


def playwright_page(url, api_substr, scrolls=2):
    from playwright.sync_api import sync_playwright
    out = {"api_hits": 0, "api_items": 0, "api_status_codes": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--disable-blink-features=AutomationControlled"])
        ctx = browser.new_context(user_agent=UA, locale="en-US", viewport={"width": 1280, "height": 900})
        page = ctx.new_page()

        def on_response(resp):
            if api_substr and api_substr in resp.url:
                out["api_hits"] += 1
                try:
                    j = resp.json()
                    out["api_items"] += len(j.get("itemList") or [])
                    out["api_status_codes"].append(j.get("statusCode"))
                except Exception as e:  # noqa: BLE001
                    out["api_status_codes"].append(f"unparsable:{str(e)[:60]}")

        page.on("response", on_response)
        resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        out["status"] = resp.status if resp else None
        page.wait_for_timeout(7000)
        for _ in range(scrolls):
            page.mouse.wheel(0, 4000)
            page.wait_for_timeout(3000)
        out["title"] = page.title()[:120]
        out["final_url"] = page.url.split("?")[0]
        out["captcha_visible"] = page.locator(
            "text=/Drag the (slider|puzzle)|Verify to continue|Select 2 objects/i").count() > 0
        out["video_links"] = page.eval_on_selector_all(
            'a[href*="/video/"]', "els => new Set(els.map(e => e.href.split('?')[0])).size")
        html = page.content()
        data = rehydration(html)
        out["has_rehydration"] = data is not None
        if data and "/video/" in url:
            vd = (data.get("__DEFAULT_SCOPE__") or {}).get("webapp.video-detail") or {}
            out["has_item"] = bool((vd.get("itemInfo") or {}).get("itemStruct"))
        browser.close()
    if api_substr and out["api_items"] == 0 and out["video_links"] == 0:
        raise RuntimeError(f"page loaded but no videos (captcha={out['captcha_visible']}, title={out['title']!r}, "
                           f"api_hits={out['api_hits']}, codes={out['api_status_codes'][:3]})")
    if "/video/" in url and not out.get("has_item"):
        raise RuntimeError(f"video page loaded without item JSON (captcha={out['captcha_visible']})")
    return out


def decode_audio(path, sr=16000):
    """16 kHz mono float32 via PyAV, without the metadata_errors kwarg newer PyAV dropped."""
    import av
    import numpy as np
    chunks = []
    with av.open(path) as container:
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="s16", layout="mono", rate=sr)
        for frame in container.decode(stream):
            chunks.extend(f.to_ndarray() for f in resampler.resample(frame))
        chunks.extend(f.to_ndarray() for f in resampler.resample(None))
    return np.concatenate(chunks, axis=1).flatten().astype(np.float32) / 32768.0


def whisper_bench(path, model_name):
    from faster_whisper import WhisperModel
    t0 = time.time()
    model = WhisperModel(model_name, compute_type="int8", cpu_threads=os.cpu_count() or 2)
    load_s = time.time() - t0
    t1 = time.time()
    audio = decode_audio(path)
    segments, info = model.transcribe(audio, vad_filter=True, condition_on_previous_text=False)
    segs = list(segments)
    tr_s = time.time() - t1
    text = " ".join(s.text.strip() for s in segs)
    return {"model": model_name, "load_s": round(load_s, 1), "transcribe_s": round(tr_s, 1),
            "audio_s": round(info.duration, 1), "realtime_factor": round(tr_s / max(info.duration, 1), 2),
            "words": len(text.split()), "sample": text[:140], "text": text}


def page_captions(url):
    """TikTok's own captions (subtitleInfos in the page JSON); yt-dlp does not surface these."""
    r = requests.get(url, headers=HEADERS, timeout=30)
    data = rehydration(r.text) or {}
    item = (((data.get("__DEFAULT_SCOPE__") or {}).get("webapp.video-detail") or {})
            .get("itemInfo") or {}).get("itemStruct") or {}
    infos = (item.get("video") or {}).get("subtitleInfos") or []
    eng = [s for s in infos if str(s.get("LanguageCodeName", "")).lower().startswith("en")]
    if not eng:
        return {"available": False, "langs": [s.get("LanguageCodeName") for s in infos]}
    sub = eng[0]
    v = requests.get(sub["Url"], headers={"User-Agent": UA, "Referer": "https://www.tiktok.com/"}, timeout=30)
    v.raise_for_status()
    lines = [ln for ln in v.text.splitlines() if ln.strip() and "-->" not in ln
             and not ln.startswith("WEBVTT") and not ln.strip().isdigit()]
    text = " ".join(lines)
    return {"available": True, "lang": sub.get("LanguageCodeName"), "source": sub.get("Source"),
            "format": sub.get("Format"), "status": v.status_code, "cues": v.text.count("-->"),
            "words": len(text.split()), "sample": text[:140], "text": text}


def similarity(a, b):
    import difflib
    wa = re.findall(r"[a-z0-9']+", (a or "").lower())
    wb = re.findall(r"[a-z0-9']+", (b or "").lower())
    return round(difflib.SequenceMatcher(None, wa, wb).ratio(), 3)


def asr_main(args):
    """Second pass: TikTok captions vs Whisper speed/quality on the runner."""
    media_dir = Path("/tmp/probe-media")
    media_dir.mkdir(parents=True, exist_ok=True)
    results = []
    caps = {}
    for i, url in enumerate(TARGETS["videos"]):
        e = run(results, f"page_captions:v{i + 1}", page_captions, url)
        caps[url] = (e.get("data") or {}).get("text")
        time.sleep(2)
    # smallest muxed file is plenty for speech
    global MEDIA_FORMAT
    MEDIA_FORMAT = "w[acodec!=none][vcodec!=none]/ba/b"
    url = TARGETS["download"][-1]
    d = run(results, "ytdlp_download:worst", ytdlp_download, url, str(media_dir))
    if d["ok"]:
        for m in [m for m in args.whisper_models.split(",") if m]:
            w = run(results, f"whisper:{m}", whisper_bench, d["data"]["path"], m)
            if w["ok"] and caps.get(url):
                w["data"]["similarity_to_tiktok_captions"] = similarity(w["data"]["text"], caps[url])
    for r in results:  # keep reports small
        if r.get("data"):
            r["data"].pop("text", None)
    return results


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="local")
    ap.add_argument("--out", default="probe-out/local")
    ap.add_argument("--whisper-models", default="small,base")
    ap.add_argument("--mode", default="full", choices=["full", "asr"])
    args = ap.parse_args()
    if args.mode == "asr":
        Path(args.out).mkdir(parents=True, exist_ok=True)
        results = asr_main(args)
        report = {"env": {"label": args.label, "cpus": os.cpu_count(), "mode": "asr",
                          "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                  "results": results}
        (Path(args.out) / f"{args.label}-asr.json").write_text(json.dumps(report, indent=2, default=str))
        for r in results:
            print(r["name"], json.dumps(r.get("data") or r.get("error"), default=str)[:400])
        return
    out_dir = Path(args.out)
    media_dir = Path("/tmp/probe-media")
    out_dir.mkdir(parents=True, exist_ok=True)
    media_dir.mkdir(parents=True, exist_ok=True)

    import yt_dlp
    env = {
        "label": args.label, "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "python": platform.python_version(), "yt_dlp": yt_dlp.version.__version__,
        "cpus": os.cpu_count(), "runner_os": os.environ.get("ImageOS"),
        "runner_name": os.environ.get("RUNNER_NAME"), "github_run_id": os.environ.get("GITHUB_RUN_ID"),
    }
    results = []
    ip = run(results, "egress_ip", egress_ip)
    env["egress"] = ip.get("data")

    videos = TARGETS["videos"]
    for i, url in enumerate(videos):
        tag = f"v{i + 1}"
        run(results, f"oembed:{tag}", oembed, url)
        run(results, f"page_requests:{tag}", page_requests, url)
        run(results, f"page_curl_cffi:{tag}", page_curl_cffi, url)
        info = run(results, f"ytdlp_info:{tag}", ytdlp_info, url)
        meta = info.get("data") or {}
        run(results, f"thumbnail:{tag}", thumbnail, meta.get("thumbnail"))
        run(results, f"captions:{tag}", captions, meta.get("subtitle_url"))
        time.sleep(2)

    downloads = []
    for i, url in enumerate(TARGETS["download"]):
        d = run(results, f"ytdlp_download:d{i + 1}", ytdlp_download, url, str(media_dir))
        if d["ok"]:
            downloads.append(d["data"])
        time.sleep(2)

    for url in TARGETS["short_links"]:
        run(results, "short_link", short_link, url)

    for handle in TARGETS["profiles"]:
        run(results, f"ytdlp_profile:@{handle}", ytdlp_profile, handle)
        run(results, f"profile_page:@{handle}", profile_page, handle)
        time.sleep(2)

    run(results, f"playwright_profile:@{TARGETS['profiles'][0]}", playwright_page,
        f"https://www.tiktok.com/@{TARGETS['profiles'][0]}", "/api/post/item_list")
    for tag in TARGETS["hashtags"]:
        run(results, f"playwright_hashtag:#{tag}", playwright_page,
            f"https://www.tiktok.com/tag/{tag}", "/api/challenge/item_list")
    run(results, "playwright_video:v1", playwright_page, videos[0], None, 0)

    # Rate check: hit the first video again after everything else.
    run(results, "page_requests:v1_repeat", page_requests, videos[0])

    longest = max(downloads, key=lambda d: d.get("duration") or 0, default=None)
    if longest:
        for m in [m for m in args.whisper_models.split(",") if m]:
            run(results, f"whisper:{m}", whisper_bench, longest["path"], m)

    report = {"env": env, "results": results, "verdict": verdict(results)}
    (out_dir / f"{args.label}.json").write_text(json.dumps(report, indent=2, default=str))
    (out_dir / f"{args.label}.md").write_text(markdown(report))
    print(json.dumps(report["verdict"], indent=2))


def verdict(results):
    def rate(prefix):
        rs = [r for r in results if r["name"].startswith(prefix)]
        return f"{sum(r['ok'] for r in rs)}/{len(rs)}" if rs else "n/a"

    groups = ["oembed", "page_requests", "page_curl_cffi", "ytdlp_info", "thumbnail", "captions",
              "ytdlp_download", "short_link", "ytdlp_profile", "profile_page",
              "playwright_profile", "playwright_hashtag", "playwright_video", "whisper"]
    v = {g: rate(g + ":") if g != "short_link" else rate(g) for g in groups}
    caps = [r for r in results if r["name"].startswith("captions:")]
    v["captions"] = f"{sum(1 for r in caps if (r.get('data') or {}).get('available'))}/{len(caps)} available"
    def ok(g):
        s = v[g]
        return s != "n/a" and s.split("/")[0] == s.split("/")[1]
    v["metadata_ok"] = ok("ytdlp_info") or ok("page_requests") or ok("page_curl_cffi")
    v["media_ok"] = ok("ytdlp_download")
    v["listing_ok"] = ok("ytdlp_profile") or ok("playwright_profile")
    v["blocked"] = not (v["metadata_ok"] and v["media_ok"])
    return v


def markdown(report):
    env, v = report["env"], report["verdict"]
    eg = env.get("egress") or {}
    lines = [f"# Probe {env['label']} ({env['started_utc']})", "",
             f"- Egress: {eg.get('ip')} {eg.get('org')} {eg.get('city')}, {eg.get('country')}",
             f"- yt-dlp {env['yt_dlp']}, Python {env['python']}, {env['cpus']} CPUs, image {env['runner_os']}",
             f"- Blocked: {v['blocked']} | metadata {v['metadata_ok']} | media {v['media_ok']} | listing {v['listing_ok']}",
             "", "| check | ok | sec | note |", "|---|---|---|---|"]
    for r in report["results"]:
        if r["ok"]:
            note = json.dumps(r["data"], default=str)[:150]
        else:
            note = r.get("error", "")[:150]
        note = note.replace("|", "/")
        lines.append(f"| {r['name']} | {'yes' if r['ok'] else 'NO'} | {r['seconds']} | {note} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
