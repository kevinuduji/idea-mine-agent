#!/usr/bin/env python3
"""Builds the standalone Metronome Idea Mine site (web/idea-mine) from the Claude page and an export.

Usage: python3 scripts/build_idea_mine.py path/to/idea-mine-export.zip

The export comes from the page's "Export for web" button (data.json plus blob/<id> for every image and video).
This writes:
  - web/idea-mine/index.html  pages/idea-mine/index.html with claude-shim.js loaded first
  - web/idea-mine/data.json   every collection, as exported
  - web/idea-mine/_blob/<id>  the images and videos, at the same paths the page uses on Claude
  - web/idea-mine/vercel.json the content type of each blob (they have no file extension)
Without a zip it only rebuilds index.html.
"""
import json
import pathlib
import shutil
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / 'pages' / 'idea-mine' / 'index.html'
WEB = ROOT / 'web' / 'idea-mine'


def build_page():
    page = SRC.read_text()
    tag = '<script src="claude-shim.js"></script>\n'
    head = page.find('<head>')
    if head == -1:
        raise SystemExit('no <head> in the page')
    page = page[:head + len('<head>')] + '\n' + tag + page[head + len('<head>'):]
    (WEB / 'index.html').write_text(page)


def unpack(zpath):
    blobs = WEB / '_blob'
    if blobs.exists():
        shutil.rmtree(blobs)
    blobs.mkdir(parents=True)
    with zipfile.ZipFile(zpath) as z:
        data = json.loads(z.read('data.json'))
        for name in z.namelist():
            if name.startswith('blob/'):
                bid = name.split('/', 1)[1]
                if not bid.isalnum():
                    raise SystemExit(f'unexpected file in export: {name}')
                (blobs / bid).write_bytes(z.read(name))
    (WEB / 'data.json').write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')))
    headers = [{'source': f'/_blob/{bid}', 'headers': [{'key': 'Content-Type', 'value': ctype}]}
               for bid, ctype in sorted(data.get('blobs', {}).items())]
    headers.append({'source': '/_blob/(.*)', 'headers': [{'key': 'Cache-Control', 'value': 'public, max-age=31536000, immutable'}]})
    headers.append({'source': '/data.json', 'headers': [{'key': 'Cache-Control', 'value': 'no-cache'}]})
    (WEB / 'vercel.json').write_text(json.dumps({'headers': headers}, indent=1) + '\n')
    counts = {c: len(v) for c, v in data['cols'].items()}
    print(f"export {data.get('exportedAt')}: {sum(counts.values())} docs {counts}, {len(data.get('blobs', {}))} blobs")


if __name__ == '__main__':
    WEB.mkdir(parents=True, exist_ok=True)
    build_page()
    if len(sys.argv) > 1:
        unpack(sys.argv[1])
    print('web/idea-mine built')
