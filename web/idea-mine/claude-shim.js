// Stand-in for the Claude artifact runtime, so Metronome Idea Mine runs as a normal web page.
// The page asks window.claude.use('db') for its database; here that loads data.json (the export from the
// Claude page), seeds the page's own browser storage with it, and answers null, so the page runs in its
// "Saving in this browser only" mode. Images and videos are served from /_blob/<id> like on Claude.
// Other capabilities (uploads, asking Claude, downloads) answer null, which the page already handles.
(() => {
  const SNAP = 'im-web-snapshot';
  let seeded = null;
  const seed = () => seeded || (seeded = fetch('data.json', { cache: 'no-cache' })
    .then((r) => (r.ok ? r.json() : null))
    .then((d) => {
      if (!d) return;
      try {
        // a newer export replaces whatever this browser had; edits made here stay until then
        if (localStorage.getItem(SNAP) !== d.exportedAt || !localStorage.getItem('im-data')) {
          localStorage.setItem('im-data', JSON.stringify(d.cols));
          localStorage.setItem(SNAP, d.exportedAt);
        }
      } catch (e) { console.error('could not store the data', e); }
    })
    .catch((e) => console.error('could not load data.json', e)));
  window.claude = {
    use(name) {
      if (name === 'db') return seed().then(() => null);
      return Promise.resolve(null);
    },
  };
})();
