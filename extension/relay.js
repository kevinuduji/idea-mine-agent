// Content script (isolated world). Passes videos from hook.js to the background worker, only when you're on your
// own profile (so someone else's public Liked tab never gets imported). When the background worker opens your
// profile for a sync (#idea-mine-sync), it clicks the Favorites and Liked tabs and scrolls each one.
(() => {
  let own = '';
  chrome.storage.local.get('handle', (s) => { own = (s.handle || '').toLowerCase().replace(/^@/, ''); });

  window.addEventListener('message', (e) => {
    const m = e.data;
    if (e.source !== window || !m || m.source !== 'idea-mine-hook') return;
    const onOwnProfile = own && decodeURIComponent(m.path || '').toLowerCase().startsWith('/@' + own);
    if (!onOwnProfile) return;
    chrome.runtime.sendMessage({ type: 'items', list: m.list, items: m.items });
  });

  if (!location.hash.includes('idea-mine-sync')) return;

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const findTab = (e2e, word) =>
    document.querySelector(`[data-e2e="${e2e}"]`) ||
    [...document.querySelectorAll('p, span, div[role="tab"], button')]
      .find((el) => el.children.length === 0 && el.textContent.trim().toLowerCase() === word);

  async function scrollTab(e2e, word, rounds) {
    let tab = null;
    for (let i = 0; i < 20 && !tab; i++) { tab = findTab(e2e, word); if (!tab) await sleep(500); }
    if (!tab) return false;
    tab.click();
    await sleep(3000);
    for (let i = 0; i < rounds; i++) {
      window.scrollTo(0, document.body.scrollHeight);
      await sleep(1800);
    }
    window.scrollTo(0, 0);
    await sleep(800);
    return true;
  }

  window.addEventListener('load', async () => {
    await sleep(3000);
    const fav = await scrollTab('favorites-tab', 'favorites', 12);
    const liked = await scrollTab('liked-tab', 'liked', 12);
    await sleep(2000); // let the last batch reach the background worker
    chrome.runtime.sendMessage({ type: 'sync-done', fav, liked });
  });
})();
