// A small stand-in for the Claude dashboard runtime, so the Engine page runs as a normal web page.
// It supplies the same dash.* calls the page uses (draw, data, calc, params, onData, colors) and gets
// each dataset from the public engine-data Edge Function instead of Claude's Supabase connector.
(() => {
  const ENDPOINT = 'https://vqcumbutmfeyealildby.supabase.co/functions/v1/engine-data';
  const BASE = ['pulse', 'outliers', 'videos', 'flags', 'claims', 'reading', 'my_videos', 'my_posts', 'saves', 'watchlist', 'live_queue'];
  const BY_VIDEO = ['video', 'video_flags'];

  const store = {};
  const draws = new Map();
  const calcs = new Map();
  const listeners = [];
  const params = {};
  for (const [k, v] of new URLSearchParams(location.search)) params[k] = v;
  for (const n of [...BASE, ...BY_VIDEO]) store[n] = { status: 'loading', data: [] };

  let queued = false;
  const redraw = () => {
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      for (const [name, c] of calcs) {
        const ins = c.inputs.map((i) => store[i]);
        store[name] = ins.every((d) => d && d.status === 'ok')
          ? { status: 'ok', data: c.fn(...ins.map((d) => d.data)) }
          : { status: ins.some((d) => d && d.status === 'error') ? 'error' : 'loading', data: null };
      }
      for (const name of draws.keys()) run(name);
      for (const fn of listeners) { try { fn(); } catch (e) { console.error(e); } }
    });
  };
  const run = (name) => {
    const fn = draws.get(name);
    if (!fn) return;
    for (const el of document.querySelectorAll(`[data-draw="${name}"]`)) {
      try { fn(el); } catch (e) { console.error('draw ' + name, e); }
    }
  };

  const load = async (name) => {
    const old = store[name];
    if (old.status === 'ok') old.refreshing = true;
    else store[name] = { status: 'loading', data: [] };
    redraw();
    try {
      const body = { dataset: name };
      if (BY_VIDEO.includes(name)) body.video = String(params.video || '');
      const r = await fetch(ENDPOINT, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status);
      store[name] = { status: 'ok', data: j.rows || [], at: Date.now() };
    } catch (e) {
      console.error('load ' + name, e);
      store[name] = { status: 'error', data: [], error: String(e.message || e) };
    }
    redraw();
  };
  const loadAll = () => {
    for (const n of BASE) load(n);
    if (params.video) for (const n of BY_VIDEO) load(n);
    else for (const n of BY_VIDEO) { store[n] = { status: 'ok', data: [] }; }
  };

  window.dash = {
    colors: ['#4c8dff', '#e0a43a', '#3fb68b', '#d0605e', '#9b7be0', '#5bb3c9'],
    loader() {},
    calc(name, def) { calcs.set(name, def); redraw(); },
    draw(name, fn) {
      if (fn) { draws.set(name, fn); redraw(); } else run(name);
    },
    data(name) { return store[name] || { status: 'missing', data: [] }; },
    params() { return { ...params }; },
    setParams(p) {
      Object.assign(params, p);
      const u = new URL(location.href);
      for (const [k, v] of Object.entries(params)) { if (v) u.searchParams.set(k, v); else u.searchParams.delete(k); }
      history.replaceState(null, '', u);
      for (const n of BY_VIDEO) load(n);
    },
    onData(fn) { listeners.push(fn); redraw(); },
    reload: loadAll,
    refresh: load,   // one dataset, e.g. the live queue while it polls
  };

  document.addEventListener('DOMContentLoaded', () => {
    const re = document.getElementById('ime-refresh');
    if (re) re.addEventListener('click', loadAll);
    loadAll();
  });
})();
