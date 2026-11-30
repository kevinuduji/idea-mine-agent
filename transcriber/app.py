"""
Tiny local transcriber UI.

Run:   python app.py
Open:  http://localhost:5050
"""

import hashlib, json, os, threading, uuid
from flask import Flask, jsonify, request, Response, send_from_directory, abort
import scriptbreak as sb

UPLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
MEDIA_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi",
             ".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac"}

app = Flask(__name__)
JOBS = {}                      # job_id -> {stage, pct, partial, result, error}
LOCK = threading.Lock()        # one Whisper job at a time


def row_to_dict(row):
    vid, url, title, uploader, views, duration, source, segs = row
    segs = json.loads(segs)
    return {
        "id": vid, "url": url, "title": title or vid, "uploader": uploader,
        "views": views, "duration": duration, "source": source,
        "text": " ".join(s["text"] for s in segs),
        "segments": [{"t": sb.ts(s["start"]), "text": s["text"]} for s in segs],
    }


def new_job():
    job_id = uuid.uuid4().hex
    JOBS[job_id] = {"stage": "Queued", "pct": None, "partial": "", "result": None, "error": None}
    return job_id


def make_progress(job):
    def progress(stage, pct, partial=None):
        job["stage"], job["pct"] = stage, pct
        if partial is not None:
            job["partial"] = partial
    return progress


def run_job(job_id, url):
    job = JOBS[job_id]
    progress = make_progress(job)

    with LOCK:
        try:
            info, segs, source = sb.fetch(url, progress)
            row = (info["id"], url, info.get("title"), info.get("uploader"),
                   info.get("view_count") or 0, info.get("duration") or 0,
                   source, json.dumps(segs))
            con = sb.db()
            con.execute("INSERT OR REPLACE INTO videos VALUES (?,?,?,?,?,?,?,?)", row)
            con.commit()
            job["result"] = row_to_dict(row)
        except sb.NoSpeech as e:
            job["error"] = str(e)
        except Exception as e:
            job["error"] = f"Couldn't get that video: {str(e)[:200]}"
        job["stage"], job["pct"] = "Done", 100


@app.post("/api/transcribe")
def transcribe():
    url = (request.json or {}).get("url", "").strip()
    if not url:
        return jsonify(error="Paste a link first."), 400
    row = sb.db().execute("SELECT * FROM videos WHERE url=?", (url,)).fetchone()
    if row:
        return jsonify(result=row_to_dict(row))
    job_id = new_job()
    threading.Thread(target=run_job, args=(job_id, url), daemon=True).start()
    return jsonify(job=job_id)


def run_file_job(job_id, path, media_url, name):
    job = JOBS[job_id]
    with LOCK:
        try:
            segs, dur = sb.transcribe_media(path, make_progress(job))
            vid = "file-" + os.path.basename(path).split(".")[0][:12]
            row = (vid, media_url, name, "Uploaded file", 0, dur or 0,
                   "whisper", json.dumps(segs))
            con = sb.db()
            con.execute("INSERT OR REPLACE INTO videos VALUES (?,?,?,?,?,?,?,?)", row)
            con.commit()
            job["result"] = row_to_dict(row)
        except sb.NoSpeech as e:
            job["error"] = str(e)
        except Exception as e:
            job["error"] = f"Couldn't transcribe that file: {str(e)[:200]}"
        job["stage"], job["pct"] = "Done", 100


@app.post("/api/upload")
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(error="Pick a video or audio file."), 400
    name = os.path.basename(f.filename)
    ext = os.path.splitext(name)[1].lower()
    if ext not in MEDIA_EXT:
        return jsonify(error=f"{ext or 'That file type'} isn't supported. Try mp4, mov, m4a, mp3, or wav."), 400

    # save, then name the file by its content hash so re-uploads hit the cache
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    tmp = os.path.join(UPLOAD_DIR, uuid.uuid4().hex + ".part")
    h = hashlib.sha1()
    with open(tmp, "wb") as out:
        while chunk := f.stream.read(1 << 20):
            h.update(chunk)
            out.write(chunk)
    stored = h.hexdigest() + ext
    path = os.path.join(UPLOAD_DIR, stored)
    os.replace(tmp, path)
    media_url = "/media/" + stored

    row = sb.db().execute("SELECT * FROM videos WHERE url=?", (media_url,)).fetchone()
    if row:
        return jsonify(result=row_to_dict(row))
    job_id = new_job()
    threading.Thread(target=run_file_job, args=(job_id, path, media_url, name), daemon=True).start()
    return jsonify(job=job_id)


@app.get("/media/<name>")
def media(name):
    if os.path.splitext(name)[1].lower() not in MEDIA_EXT:
        abort(404)
    return send_from_directory(UPLOAD_DIR, name)


@app.get("/api/job/<job_id>")
def job_status(job_id):
    job = JOBS.get(job_id)
    if not job:
        return jsonify(error="Job not found. Try again."), 404
    return jsonify(job)


@app.get("/api/history")
def history():
    con = sb.db()
    rows = con.execute("SELECT * FROM videos ORDER BY rowid DESC LIMIT 20").fetchall()
    return jsonify([row_to_dict(r) for r in rows])


@app.get("/")
def index():
    return Response(PAGE, mimetype="text/html")


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Transcriber</title>
<style>
  :root { --bg:#fafafa; --card:#fff; --text:#111; --muted:#6b6b6b; --line:#e7e7e7; --btn:#111; --btnText:#fff; }
  @media (prefers-color-scheme: dark) {
    :root { --bg:#0f0f0f; --card:#181818; --text:#f2f2f2; --muted:#9a9a9a; --line:#2a2a2a; --btn:#f2f2f2; --btnText:#111; }
  }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--text);
         font:15px/1.6 -apple-system, BlinkMacSystemFont, "Inter", system-ui, sans-serif; }
  main { max-width:760px; margin:0 auto; padding:56px 16px; }
  h1 { font-size:22px; font-weight:600; margin:0 0 4px; }
  .sub { color:var(--muted); margin:0 0 28px; }
  form { display:flex; gap:8px; }
  input { flex:1; padding:12px 14px; border:1px solid var(--line); border-radius:10px;
          background:var(--card); color:var(--text); font:inherit; outline:none; }
  input:focus { border-color:var(--muted); }
  button { padding:12px 18px; border:0; border-radius:10px; background:var(--btn); color:var(--btnText);
           font:inherit; font-weight:500; cursor:pointer; }
  button:disabled { opacity:.5; cursor:default; }
  .ghost { background:transparent; color:var(--text); border:1px solid var(--line); padding:6px 12px; font-size:13px; }
  .card { margin-top:24px; background:var(--card); border:1px solid var(--line); border-radius:14px; padding:20px; }
  .meta { color:var(--muted); font-size:13px; margin-bottom:14px; }
  .title { font-weight:600; margin-bottom:2px; }
  .title a { color:var(--text); text-decoration:none; }
  .title a:hover { text-decoration:underline; }
  .vlink { display:inline-block; font-size:13px; color:var(--muted); margin-bottom:14px; word-break:break-all; }
  .vlink:hover { color:var(--text); }
  .hrow { display:flex; align-items:center; gap:10px; border-bottom:1px solid var(--line); }
  .hrow a.load { flex:1; border:0; min-width:0; }
  .hrow a.go { flex:none; border:0; font-size:13px; color:var(--muted); padding:8px 0; }
  .hrow a.go:hover { color:var(--text); }
  .bar { display:flex; gap:8px; align-items:center; justify-content:space-between; margin-bottom:14px; flex-wrap:wrap; }
  .toggle { display:flex; gap:6px; }
  .toggle .ghost.on { background:var(--btn); color:var(--btnText); border-color:var(--btn); }
  #text { white-space:pre-wrap; }
  .seg { display:flex; gap:12px; padding:3px 0; }
  .seg span:first-child { color:var(--muted); font-variant-numeric:tabular-nums; min-width:40px; }
  .err { color:#d14343; margin-top:16px; }
  .prog { margin-top:20px; }
  .prog-top { display:flex; justify-content:space-between; font-size:13px; color:var(--muted); margin-bottom:6px; }
  .track { height:6px; background:var(--line); border-radius:99px; overflow:hidden; position:relative; }
  .fill { height:100%; width:0; background:var(--btn); border-radius:99px; transition:width .3s ease; }
  .track.indet .fill { width:30%; position:absolute; animation:slide 1.2s ease-in-out infinite; }
  @keyframes slide { from { left:-30%; } to { left:100%; } }
  .live { margin-top:12px; color:var(--muted); font-size:14px; white-space:pre-wrap; max-height:160px; overflow:auto; }
  .drop { display:block; margin-top:12px; border:1.5px dashed var(--line); border-radius:12px; padding:18px; text-align:center;
          color:var(--muted); font-size:14px; cursor:pointer; transition:border-color .15s, background .15s; }
  .drop:hover, .drop.over { border-color:var(--muted); color:var(--text); }
  .drop.over { background:var(--card); }
  .drop u { text-underline-offset:3px; }
  .hist { margin-top:40px; }
  .hist h2 { font-size:13px; font-weight:500; color:var(--muted); text-transform:uppercase; letter-spacing:.04em; }
  .hist a { display:block; padding:8px 0; border-bottom:1px solid var(--line); color:var(--text);
            text-decoration:none; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
  .hist a:hover { color:var(--muted); }
  .spin { display:inline-block; width:14px; height:14px; border:2px solid currentColor; border-right-color:transparent;
          border-radius:50%; animation:r .7s linear infinite; vertical-align:-2px; margin-right:6px; }
  @keyframes r { to { transform:rotate(360deg); } }
</style>
</head>
<body>
<main>
  <h1>Transcriber</h1>
  <p class="sub">Paste a TikTok, Reel, or Short link, or drop in a video file.</p>

  <form id="f">
    <input id="url" placeholder="https://www.tiktok.com/@creator/video/..." autocomplete="off">
    <button id="go">Transcribe</button>
  </form>
  <label class="drop" id="drop">
    Drop a video or audio file here, or <u>choose a file</u>
    <input type="file" id="file" accept="video/*,audio/*,.mov,.MOV,.mp4,.MP4,.m4v,.webm,.mkv,.avi,.mp3,.m4a,.wav,.aac,.ogg,.flac" hidden>
  </label>
  <div id="err" class="err"></div>

  <div id="prog" class="prog" hidden>
    <div class="prog-top"><span id="stage">Starting</span><span id="pct"></span></div>
    <div class="track" id="track"><div class="fill" id="fill"></div></div>
    <div class="live" id="live"></div>
  </div>

  <div id="out" class="card" hidden>
    <div class="title"><a id="title" target="_blank" rel="noopener"></a></div>
    <div class="meta" id="meta" style="margin-bottom:4px"></div>
    <a class="vlink" id="vlink" target="_blank" rel="noopener"></a>
    <div class="bar">
      <div class="toggle">
        <button class="ghost on" data-v="text">Text</button>
        <button class="ghost" data-v="time">Timestamps</button>
      </div>
      <div class="toggle">
        <button class="ghost" id="copy">Copy</button>
        <button class="ghost" id="dl">Download</button>
      </div>
    </div>
    <div id="text"></div>
  </div>

  <div class="hist" id="hist"></div>
</main>

<script>
const $ = s => document.querySelector(s);
let current = null, view = "text";

function render() {
  if (!current) return;
  $("#out").hidden = false;
  const isFile = current.url.startsWith("/media/");
  $("#title").textContent = current.title + " ↗";
  $("#title").href = current.url;
  $("#vlink").textContent = isFile ? "Play file ↗" : current.url;
  $("#vlink").href = current.url;
  const mins = Math.floor(current.duration / 60), secs = String(Math.round(current.duration % 60)).padStart(2, "0");
  $("#meta").textContent = isFile
    ? `Uploaded file · ${mins}:${secs}`
    : `${current.uploader || ""} · ${Number(current.views).toLocaleString()} views · ${mins}:${secs} · via ${current.source}`;
  const box = $("#text");
  box.innerHTML = "";
  if (view === "text") box.textContent = current.text;
  else current.segments.forEach(s => {
    const d = document.createElement("div"); d.className = "seg";
    d.innerHTML = "<span></span><span></span>";
    d.children[0].textContent = s.t; d.children[1].textContent = s.text;
    box.appendChild(d);
  });
}

function asText() {
  const body = view === "text" ? current.text : current.segments.map(s => `[${s.t}] ${s.text}`).join("\n");
  const link = current.url.startsWith("/") ? location.origin + current.url : current.url;
  return `${current.title}\nVideo: ${link}\n\n${body}`;
}

$("#f").onsubmit = async e => {
  e.preventDefault();
  const url = $("#url").value.trim();
  if (!url) return;
  $("#err").textContent = "";
  const btn = $("#go");
  btn.disabled = true; btn.innerHTML = '<span class="spin"></span>Working';
  $("#out").hidden = true;
  try {
    const r = await fetch("/api/transcribe", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url }) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error);
    current = j.result || await poll(j.job);
    render(); loadHistory();
  } catch (err) { $("#err").textContent = err.message; }
  $("#prog").hidden = true;
  btn.disabled = false; btn.textContent = "Transcribe";
};

function uploadFile(file) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload");
    xhr.upload.onprogress = e => showProgress({ stage: "Uploading", pct: e.lengthComputable ? 100 * e.loaded / e.total : null });
    xhr.onload = () => {
      let j = {};
      try { j = JSON.parse(xhr.responseText); } catch (_) {}
      xhr.status < 300 ? resolve(j) : reject(new Error(j.error || "Upload failed."));
    };
    xhr.onerror = () => reject(new Error("Upload failed. Is the app still running?"));
    const fd = new FormData(); fd.append("file", file);
    xhr.send(fd);
  });
}

async function handleFile(file) {
  if (!file) {
    $("#err").textContent = "Couldn't read that file. If you dragged it from Photos, drag it to your Desktop first (or use \"choose a file\"), then try again.";
    return;
  }
  const btn = $("#go");
  if (btn.disabled) return;
  $("#err").textContent = "";
  btn.disabled = true; btn.innerHTML = '<span class="spin"></span>Working';
  $("#out").hidden = true;
  try {
    const j = await uploadFile(file);
    current = j.result || await poll(j.job);
    $("#url").value = "";
    render(); loadHistory();
  } catch (err) { $("#err").textContent = err.message; }
  $("#prog").hidden = true;
  btn.disabled = false; btn.textContent = "Transcribe";
  $("#file").value = "";
}

$("#file").onchange = e => handleFile(e.target.files[0]);
const drop = $("#drop");
["dragenter", "dragover"].forEach(ev => document.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach(ev => document.addEventListener(ev, e => {
  e.preventDefault();
  if (ev === "drop" || !e.relatedTarget) drop.classList.remove("over");
}));
document.addEventListener("drop", e => {
  const dt = e.dataTransfer;
  let file = dt.files && dt.files[0];
  if (!file && dt.items) {
    const it = [...dt.items].find(i => i.kind === "file");
    file = it && it.getAsFile();
  }
  handleFile(file);
});

function showProgress(job) {
  $("#prog").hidden = false;
  $("#stage").textContent = job.stage;
  const indet = job.pct === null || job.pct === undefined;
  $("#track").classList.toggle("indet", indet);
  $("#fill").style.width = indet ? "" : job.pct.toFixed(0) + "%";
  $("#pct").textContent = indet ? "" : job.pct.toFixed(0) + "%";
  const live = $("#live");
  live.textContent = job.partial || "";
  live.scrollTop = live.scrollHeight;
}

async function poll(id) {
  while (true) {
    const r = await fetch("/api/job/" + id);
    const job = await r.json();
    if (!r.ok) throw new Error(job.error);
    showProgress(job);
    if (job.error) throw new Error(job.error);
    if (job.result) return job.result;
    await new Promise(res => setTimeout(res, 700));
  }
}

document.querySelectorAll("[data-v]").forEach(b => b.onclick = () => {
  view = b.dataset.v;
  document.querySelectorAll("[data-v]").forEach(x => x.classList.toggle("on", x === b));
  render();
});

$("#copy").onclick = async () => {
  await navigator.clipboard.writeText(asText());
  $("#copy").textContent = "Copied"; setTimeout(() => $("#copy").textContent = "Copy", 1200);
};

$("#dl").onclick = () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([asText()], { type: "text/plain" }));
  a.download = (current.title || current.id).slice(0, 60).replace(/[^\w\- ]/g, "") + ".txt";
  a.click();
};

async function loadHistory() {
  const items = await (await fetch("/api/history")).json();
  const h = $("#hist");
  if (!items.length) { h.innerHTML = ""; return; }
  h.innerHTML = "<h2>Recent</h2>";
  items.forEach(it => {
    const row = document.createElement("div"); row.className = "hrow";
    const a = document.createElement("a"); a.href = "#"; a.className = "load";
    a.textContent = `${it.title} · ${it.uploader || ""}`;
    a.onclick = e => { e.preventDefault(); current = it; $("#url").value = it.url.startsWith("/") ? "" : it.url; render(); window.scrollTo(0, 0); };
    const go = document.createElement("a"); go.className = "go";
    go.href = it.url; go.target = "_blank"; go.rel = "noopener";
    go.textContent = it.url.startsWith("/media/") ? "File ↗" : "Video ↗";
    row.append(a, go);
    h.appendChild(row);
  });
}
loadHistory();
</script>
</body>
</html>"""


if __name__ == "__main__":
    print("Open http://localhost:5050")
    app.run(port=5050, debug=False)
