// Runs inside TikTok's page (MAIN world). TikTok's own web app fetches your Favorites and Liked lists while you
// browse your profile; this reads those responses as they arrive and hands the videos to relay.js. It never sends
// requests of its own and never touches your login.
(() => {
  const LISTS = [
    { match: '/api/user/collect/item_list', list: 'favorite' },
    { match: '/api/favorite/item_list', list: 'liked' },
  ];
  const listFor = (url) => (LISTS.find((l) => String(url || '').includes(l.match)) || {}).list;

  const pick = (it) => ({
    id: String(it.id || ''),
    author: (it.author && (it.author.uniqueId || it.author.unique_id)) || it.authorId || '',
    desc: it.desc || '',
    photo: !!it.imagePost,
  });

  const handle = (url, data) => {
    const list = listFor(url);
    if (!list || !data) return;
    const items = (data.itemList || data.item_list || []).map(pick).filter((x) => x.id && x.author);
    if (items.length) window.postMessage({ source: 'idea-mine-hook', list, path: location.pathname, items }, location.origin);
  };

  const origFetch = window.fetch;
  window.fetch = async function (...args) {
    const res = await origFetch.apply(this, args);
    try {
      const url = typeof args[0] === 'string' ? args[0] : args[0] && args[0].url;
      if (listFor(url)) res.clone().json().then((d) => handle(url, d)).catch(() => {});
    } catch (e) { /* never break TikTok */ }
    return res;
  };

  const origOpen = XMLHttpRequest.prototype.open;
  XMLHttpRequest.prototype.open = function (method, url, ...rest) {
    if (listFor(url)) {
      this.addEventListener('load', () => {
        try { handle(url, JSON.parse(this.responseText)); } catch (e) { /* not JSON */ }
      });
    }
    return origOpen.call(this, method, url, ...rest);
  };
})();
