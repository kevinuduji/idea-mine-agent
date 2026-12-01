// Every video: a list to go through and a viewer for the one picked.
// Wide: the list and the viewer sit side by side, each scrolling on its own.
// Narrow: one at a time; picking a video opens the viewer, and "All videos" goes back.
// The list's creator, sort and search choices stay on the page. Picking a video sets
// the "video" filter, which loads that one video's details, cover and flags.

// Supabase's execute_sql answers with the rows as JSON inside a short note about untrusted data.
// Each loader reads that JSON out; it changes no values.
dash.loader('videos', { description: 'Reads the rows out of the Supabase answer.', fn: ({ answer }) => {
  const text = typeof answer === 'string' ? answer : JSON.stringify(answer);
  const m = text.match(/<untrusted-data-([\w-]+)>\s*(\[[\s\S]*\]|\{[\s\S]*\})\s*<\/untrusted-data-\1>/);
  if (!m) throw new Error(text.slice(0, 300));
  const rows = JSON.parse(m[2]);
  return { columns: Object.keys(rows[0] || {}), rows };
} });
dash.loader('video', { description: 'Reads the rows out of the Supabase answer.', fn: ({ answer }) => {
  const text = typeof answer === 'string' ? answer : JSON.stringify(answer);
  const m = text.match(/<untrusted-data-([\w-]+)>\s*(\[[\s\S]*\]|\{[\s\S]*\})\s*<\/untrusted-data-\1>/);
  if (!m) throw new Error(text.slice(0, 300));
  const rows = JSON.parse(m[2]);
  return { columns: Object.keys(rows[0] || {}), rows };
} });
dash.loader('video_flags', { description: 'Reads the rows out of the Supabase answer.', fn: ({ answer }) => {
  const text = typeof answer === 'string' ? answer : JSON.stringify(answer);
  const m = text.match(/<untrusted-data-([\w-]+)>\s*(\[[\s\S]*\]|\{[\s\S]*\})\s*<\/untrusted-data-\1>/);
  if (!m) throw new Error(text.slice(0, 300));
  const rows = JSON.parse(m[2]);
  return { columns: Object.keys(rows[0] || {}), rows };
} });

dash.calc('videos_total', {
  inputs: ['videos'],
  title: 'Videos in the list',
  description: 'How many collected videos the list holds.',
  fn: (videos) => videos.length,
});

window.imeVid = (() => {
  const stars = new Map(); // id -> starred, so a click shows before the next refresh
  const starred = (r) => (stars.has(r.id) ? stars.get(r.id) : !!r.starred);
  const state = { creator: '', format: '', sort: 'score', q: '', pane: null, focusKey: null, follow: false, shown: null, started: false };
  const current = () => String(dash.params().video || '');
  // the list as the reader has it: their creator, search and sort
  const list = () => {
    const d = dash.data('videos');
    if (d.status !== 'ok') return [];
    const q = state.q.trim().toLowerCase();
    const has = (s) => typeof s === 'string' && s.toLowerCase().includes(q);
    const rows = d.data.filter((r) => (!state.creator || r.creator === state.creator) &&
                                      (!state.format || (state.format === 'slideshow') === !!r.is_photo) &&
                                      (!q || has(r.creator) || has(r.caption) || has(r.hook)));
    const n = (v) => (v == null ? -Infinity : Number(v));
    const by = {
      score: (a, b) => n(b.outlier_score) - n(a.outlier_score),
      star: (a, b) => (starred(b) - starred(a)) || n(b.outlier_score) - n(a.outlier_score),
      views: (a, b) => n(b.views) - n(a.views),
      new: (a, b) => String(b.posted_at || '').localeCompare(String(a.posted_at || '')),
    }[state.sort];
    return by ? rows.slice().sort(by) : rows;
  };
  // list and viewer side by side once the section is 900px wide (the same width as its CSS rule)
  const twoPane = () => {
    let w = 0;
    for (const el of document.querySelectorAll('.ime-rv-wrap')) w = el.clientWidth;
    return w >= 900;
  };
  const showing = () => state.pane || (current() ? 'view' : 'list');
  const sync = () => {
    const view = showing() === 'view';
    for (const r of document.querySelectorAll('#vid-review')) {
      r.classList.toggle('show-view', view);
      r.classList.toggle('show-list', !view);
    }
  };
  const still = () => !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  const toTop = () => {
    for (const r of document.querySelectorAll('#vid-review')) r.scrollIntoView({ behavior: still() ? 'auto' : 'smooth', block: 'start' });
  };
  const rerun = () => { for (const name of ['vid_list', 'vid_shown', 'vid_pos_i', 'vid_pos_n', 'vid_star']) dash.draw(name); };
  // where: 'stay' keeps the page put; 'top' brings the review area into view;
  // anything else does that only when list and viewer are stacked
  const open = (id, where) => {
    if (!id) return;
    const two = twoPane();
    const ae = document.activeElement;
    const fromList = !!(ae && ae.closest && ae.closest('#vid-items'));
    state.pane = 'view';
    state.follow = true;
    // keyboard focus follows the pick: onto it in the list side by side, onto "All videos" when stacked
    if (two && fromList) state.focusKey = String(id);
    sync();
    if (String(id) !== current()) dash.setParams({ video: String(id) });
    if (!two && fromList) for (const b of document.querySelectorAll('#vid-back')) b.focus({ preventScroll: true });
    if (where === 'top' || (!two && where !== 'stay')) toTop();
  };
  const back = () => {
    state.pane = 'list';
    state.follow = true;
    state.focusKey = current() || null;
    sync();
    dash.draw('vid_list');
    toTop();
  };
  const step = (dir, where) => {
    const rows = list();
    if (!rows.length) return;
    const i = rows.findIndex((r) => r.id === current());
    const j = i < 0 ? 0 : Math.min(rows.length - 1, Math.max(0, i + dir));
    if (i >= 0 && i === j) return;
    open(rows[j].id, where);
  };
  // the picked video's row, only once it is the one picked
  const row = () => {
    const d = dash.data('video');
    const id = current();
    return { d, r: d.status === 'ok' ? (d.data.find((x) => x.id === id) || null) : null };
  };
  return { stars, starred, state, current, list, twoPane, showing, sync, rerun, open, back, step, row };
})();

// Controls: they only listen; the drawings below show what they pick.
(() => {
  const V = window.imeVid;
  for (const s of document.querySelectorAll('#vid-sort')) {
    s.value = V.state.sort;
    s.addEventListener('change', () => { V.state.sort = s.value; V.state.follow = true; V.rerun(); });
  }
  for (const f of document.querySelectorAll('#vid-format')) {
    f.value = V.state.format;
    f.addEventListener('change', () => { V.state.format = f.value; V.state.follow = true; V.rerun(); });
  }
  for (const q of document.querySelectorAll('#vid-q')) {
    let t = 0;
    q.addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => { V.state.q = q.value; V.rerun(); }, 150); });
    q.addEventListener('keydown', (ev) => {
      if (ev.key !== 'ArrowDown') return;
      const first = document.querySelector('#vid-items [data-key]');
      if (first) { ev.preventDefault(); first.focus(); }
    });
  }
  for (const b of document.querySelectorAll('[data-vid-step]')) {
    b.addEventListener('click', () => V.step(Number(b.dataset.vidStep), b.dataset.vidWhere || 'stay'));
  }
  for (const b of document.querySelectorAll('#vid-start')) {
    b.addEventListener('click', () => { const rows = V.list(); if (rows.length) V.open(rows[0].id, 'stay'); });
  }
  for (const b of document.querySelectorAll('#vid-back')) b.addEventListener('click', () => V.back());
  // Star: saved in the Engine (videos.starred_at) through app-actions, with the same app key as Log a new post
  const KEY = 'ime.appLogPostKey';
  const ENDPOINT = 'https://vqcumbutmfeyealildby.supabase.co/functions/v1/app-actions';
  for (const b of document.querySelectorAll('#vid-star')) b.addEventListener('click', async () => {
    const id = V.current();
    const row = (dash.data('videos').data || []).find((r) => r.id === id);
    if (!id || !row) return;
    const msg = document.getElementById('vid-star-msg');
    const say = (t) => { if (msg) msg.textContent = t; };
    let k = ''; try { k = localStorage.getItem(KEY) || ''; } catch (e) {}
    if (!k) {
      k = (window.prompt('App key (Supabase Vault: app_log_post_key), saved in this browser only') || '').trim();
      if (!k) return;
      try { localStorage.setItem(KEY, k); } catch (e) {}
    }
    const on = !V.starred(row);
    V.stars.set(id, on); V.rerun(); dash.draw('vid_star'); say('');
    try {
      const r = await fetch(ENDPOINT, { method: 'POST', headers: { 'content-type': 'application/json', 'x-app-key': k },
                                        body: JSON.stringify({ action: 'star', video: id, starred: on }) });
      if (!r.ok) {
        if (r.status === 401) try { localStorage.removeItem(KEY); } catch (e) {}
        const j = await r.json().catch(() => ({}));
        throw new Error(r.status === 401 ? 'App key not accepted' : (j.error || 'HTTP ' + r.status));
      }
    } catch (e) {
      V.stars.set(id, !on); V.rerun(); dash.draw('vid_star'); say('Could not save the star: ' + e.message);
    }
  });
  for (const s of document.querySelectorAll('#videos')) {
    s.addEventListener('keydown', (ev) => {
      if (ev.altKey || ev.ctrlKey || ev.metaKey) return;
      const t = ev.target;
      if (/^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName) || t.isContentEditable) return;
      if (ev.key === 'ArrowRight') { ev.preventDefault(); V.step(1, 'key'); }
      else if (ev.key === 'ArrowLeft') { ev.preventDefault(); V.step(-1, 'key'); }
      else if (ev.key === 'Escape' && !V.twoPane() && V.showing() === 'view') { ev.preventDefault(); V.back(); }
    });
  }
})();

// The viewer shows once a video is picked; until then its marks load nothing.
dash.onData(() => {
  const V = window.imeVid, id = V.current();
  for (const b of document.querySelectorAll('#vid-body')) b.hidden = !id;
  for (const e of document.querySelectorAll('#vid-empty')) e.hidden = !!id;
  V.sync();
  dash.draw('vid_star');
  // side by side, the viewer opens on the top video of the list instead of sitting empty
  if (!id && !V.state.started && V.twoPane()) {
    const rows = V.list();
    if (rows.length) { V.state.started = true; setTimeout(() => { if (!V.current()) V.open(rows[0].id, 'stay'); }, 0); }
  }
});

dash.draw('vid_star', (b) => {
  const V = window.imeVid, id = V.current();
  const row = (dash.data('videos').data || []).find((r) => r.id === id);
  const on = !!row && V.starred(row);
  b.hidden = !row;
  b.setAttribute('aria-pressed', String(on));
  b.textContent = on ? '★ Starred' : '☆ Star';
});

// The list
dash.draw('vid_creator', (sel) => {
  const V = window.imeVid, d = dash.data('videos');
  const rows = d.status === 'ok' ? d.data : [];
  const counts = d3.rollup(rows, (v) => v.length, (r) => r.creator);
  const names = [...counts.keys()].filter(Boolean).sort((a, b) => d3.ascending(a.toLowerCase(), b.toLowerCase()));
  if (V.state.creator && !counts.has(V.state.creator)) V.state.creator = '';
  sel.replaceChildren(new Option('All creators', ''), ...names.map((c) => new Option('@' + c + ' (' + counts.get(c) + ')', c)));
  sel.value = V.state.creator;
  sel.onchange = () => { V.state.creator = sel.value; V.state.follow = true; V.rerun(); };
});

dash.draw('vid_list', (ul) => {
  const N = window.ime, V = window.imeVid;
  const d = dash.data('videos');
  const keep = ul.scrollTop;
  // a redraw keeps keyboard focus on the same video
  const had = ul.contains(document.activeElement) && document.activeElement.dataset ? document.activeElement.dataset.key : null;
  ul.replaceChildren();
  if (d.status !== 'ok') return;
  const id = V.current();
  const rows = V.list();
  let cur = null;
  for (const r of rows) {
    const li = document.createElement('li');
    li.className = 'ime-rv-item';
    li.dataset.key = r.id;
    li.setAttribute('role', 'option');
    li.setAttribute('aria-selected', r.id === id ? 'true' : 'false');
    li.tabIndex = -1;
    const s = r.outlier_score;
    const x = N.mark(N.el('span', 'ime-rv-x' + (s == null ? '' : s >= 2 ? ' is-out' : s < 1 ? ' is-low' : ''),
                          s == null ? '—' : s.toFixed(1) + 'x'), 'videos', 'outlier_score', 'id', r.id);
    const meta = N.el('div', 'ime-rv-meta');
    meta.append(N.mark(N.el('span', null, r.views == null ? '—' : N.int(r.views)), 'videos', 'views', 'id', r.id),
                document.createTextNode(' views · '),
                N.mark(N.el('span', null, r.posted_at ? N.day(new Date(r.posted_at)) : '—'), 'videos', 'posted_at', 'id', r.id));
    if (r.is_photo) meta.append(document.createTextNode(' · slideshow'));
    const who = N.el('div', 'ime-rv-who');
    if (V.starred(r)) who.append(N.el('span', 'ime-rv-starred', '★'));
    who.append(document.createTextNode('@' + r.creator + (r.is_mine ? ' (you)' : '')));
    li.append(who,
              N.el('div', 'ime-rv-cap', r.caption || r.hook || 'No caption'), x, meta);
    if (r.id === id) cur = li;
    ul.append(li);
  }
  if (!rows.length) ul.append(N.el('li', 'ime-rv-none', d.data.length ? 'No video matches. Try another creator or search.' : 'No videos collected yet.'));
  const first = cur || ul.querySelector('[data-key]');
  if (first) first.tabIndex = 0;
  ul.scrollTop = keep;
  // keep the picked video in view inside the list's own scroll box
  if (cur && V.state.follow) {
    V.state.follow = false;
    const b = ul.getBoundingClientRect(), c = cur.getBoundingClientRect();
    if (c.top < b.top) ul.scrollTop -= b.top - c.top;
    else if (c.bottom > b.bottom) ul.scrollTop += c.bottom - b.bottom;
  }
  const want = V.state.focusKey || had;
  if (want) {
    const f = [...ul.querySelectorAll('[data-key]')].find((n) => n.dataset.key === want);
    V.state.focusKey = null;
    if (f) {
      for (const n of ul.querySelectorAll('[data-key]')) n.tabIndex = n === f ? 0 : -1;
      f.focus({ preventScroll: true });
    }
  }
  ul.onclick = (ev) => {
    const li = ev.target.closest('[data-key]');
    if (li) V.open(li.dataset.key);
  };
  // arrow keys move through the list; on a wide screen the viewer follows, on a narrow one Enter opens it
  ul.onkeydown = (ev) => {
    const li = ev.target.closest('[data-key]');
    if (!li) return;
    const all = [...ul.querySelectorAll('[data-key]')];
    const i = all.indexOf(li);
    let to = null;
    if (ev.key === 'ArrowDown') to = all[i + 1];
    else if (ev.key === 'ArrowUp') to = all[i - 1];
    else if (ev.key === 'Home') to = all[0];
    else if (ev.key === 'End') to = all[all.length - 1];
    else if (ev.key === 'Enter' || ev.key === ' ') {
      ev.preventDefault();
      V.open(li.dataset.key);
      return;
    } else return;
    ev.preventDefault();
    if (!to) return;
    li.tabIndex = -1;
    to.tabIndex = 0;
    to.focus();
    if (V.twoPane()) { V.state.focusKey = to.dataset.key; V.open(to.dataset.key, 'stay'); }
  };
});

dash.draw('vid_shown', (el) => {
  const d = dash.data('videos');
  el.textContent = d.status === 'ok' ? window.ime.int(window.imeVid.list().length) : '—';
});
dash.draw('vid_total', (el) => {
  const c = dash.data('videos_total');
  el.textContent = c.status === 'ok' && c.data != null ? window.ime.int(c.data) : '—';
});

// Where the picked video sits in the list, and whether Previous and Next can move
const vidPos = () => {
  const V = window.imeVid, d = dash.data('videos');
  const rows = d.status === 'ok' ? V.list() : [];
  return { rows, i: rows.findIndex((r) => r.id === V.current()) };
};
dash.draw('vid_pos_i', (el) => {
  const { rows, i } = vidPos();
  el.textContent = rows.length && i >= 0 ? window.ime.int(i + 1) : '—';
  for (const b of document.querySelectorAll('[data-vid-step]')) {
    b.disabled = Number(b.dataset.vidStep) < 0 ? i <= 0 : (!rows.length || i === rows.length - 1);
  }
  for (const b of document.querySelectorAll('#vid-start')) b.disabled = !rows.length;
});
dash.draw('vid_pos_n', (el) => {
  const { rows } = vidPos();
  el.textContent = rows.length ? window.ime.int(rows.length) : '—';
});

// The viewer
const vidDate = d3.timeFormat('%b %-d, %Y, %-I:%M %p');
const vidLayers = ['idea', 'script', 'packaging'];
dash.draw('vid_state', () => {
  const V = window.imeVid, { d, r } = V.row();
  const f = dash.data('video_flags');
  const id = V.current();
  const flags = f.status === 'ok' ? f.data.filter((x) => x.video_id === id) : [];
  const show = {
    fresh: !!(r && r.posted_at && Date.now() - Date.parse(r.posted_at) < 3 * 864e5),
    photo: !!(r && r.is_photo),
    nospeech: !!(r && (r.no_speech || !r.transcript)),
    missing: d.status === 'ok' && !d.refreshing && !r && !!id,
    failed: window.ime.bad(d.status),
    noflags: !!(r && f.status === 'ok' && !flags.length && !f.refreshing),
  };
  for (const n of document.querySelectorAll('#vid-body [data-when]')) n.hidden = !show[n.dataset.when];
  for (const g of document.querySelectorAll('#vid-body [data-group]')) {
    const L = g.dataset.group;
    g.classList.toggle('is-empty', !flags.some((x) => (L === 'other' ? !vidLayers.includes(x.layer) : x.layer === L)));
  }
  // a newly picked video starts at its top
  if (r && V.state.shown !== id) {
    V.state.shown = id;
    for (const v of document.querySelectorAll('#vid-viewer, #vid-viewer .ime-rv-transcript')) v.scrollTop = 0;
  }
});

dash.draw('vid_thumb', (box) => {
  const { d, r } = window.imeVid.row();
  box.replaceChildren();
  box.classList.toggle('is-loading', !r && (d.status === 'loading' || !!d.refreshing));
  if (!r) return;
  const a = window.ime.link(r.url, null);
  a.setAttribute('aria-label', 'Watch @' + r.creator + "'s video on TikTok");
  if (typeof r.thumb === 'string' && /^data:image\/(webp|jpeg|png);base64,[A-Za-z0-9+/=]+$/.test(r.thumb)) {
    const img = document.createElement('img');
    img.src = r.thumb;
    img.alt = 'Cover of this video';
    img.decoding = 'async';
    a.append(img);
  }
  a.append(window.ime.el('span', 'ime-rv-play', '▶'));
  box.append(a);
});

dash.draw('vid_who', (el) => {
  const { r } = window.imeVid.row();
  el.textContent = r ? '@' + r.creator + (r.creator_name && r.creator_name !== r.creator ? ' · ' + r.creator_name : '') : '—';
});

dash.draw('vid_date', (el) => {
  const { r } = window.imeVid.row();
  el.textContent = r && r.posted_at ? vidDate(new Date(r.posted_at)) : '—';
});

dash.draw('vid_n', (el) => {
  const { r } = window.imeVid.row();
  const v = r ? r[el.dataset.field] : null;
  const unit = el.dataset.unit;
  el.classList.toggle('is-out', unit === 'x' && v != null && Number(v) >= 2);
  if (v == null || v === '') { el.textContent = '—'; return; }
  el.textContent = unit === 'x' ? Number(v).toFixed(1) + 'x' : window.ime.int(v) + (unit === 's' ? 's' : '');
});

dash.draw('vid_text', (el) => {
  const { r } = window.imeVid.row();
  const v = r ? r[el.dataset.field] : null;
  el.textContent = v == null || String(v).trim() === '' ? '—' : String(v);
});

dash.draw('vid_flags', (tbody) => {
  const N = window.ime, V = window.imeVid;
  const d = dash.data('video_flags');
  tbody.replaceChildren();
  if (d.status !== 'ok') return;
  const id = V.current(), L = tbody.dataset.layer;
  for (const r of d.data) {
    if (r.video_id !== id || (L === 'other' ? vidLayers.includes(r.layer) : r.layer !== L)) continue;
    const tr = document.createElement('tr');
    tr.dataset.key = r.flag;
    tr.append(N.el('td', null, r.flag.replace(/_/g, ' ')), N.el('td', null, r.value == null ? '—' : r.value));
    tbody.append(tr);
    // Claude's reason, when it gave one, reads across the whole row underneath
    if (r.evidence) {
      tr.classList.add('has-why');
      const why = document.createElement('tr');
      const td = N.el('td', 'ime-rv-why', r.evidence);
      td.colSpan = 2;
      why.append(td);
      tbody.append(why);
    }
  }
});
