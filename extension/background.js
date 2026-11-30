// Background worker: dedupes the videos relay.js sees and sends new ones to the Idea Mine Engine.
// Once a day (the first time you open TikTok after 20 hours), it opens your profile in a background tab, lets
// relay.js scroll Favorites and Liked, then closes the tab.
const ENDPOINT = 'https://vqcumbutmfeyealildby.supabase.co/functions/v1/app-actions';
const DAY_MS = 20 * 60 * 60 * 1000;
const SYNC_TIMEOUT_MS = 120 * 1000;

const get = (keys) => chrome.storage.local.get(keys);
const set = (obj) => chrome.storage.local.set(obj);

let pending = { favorite: new Map(), liked: new Map() };
let flushTimer = null;
let syncTab = null;

async function status(text) {
  await set({ status: text, statusAt: Date.now() });
}

async function flush() {
  flushTimer = null;
  const { key, seen = {} } = await get(['key', 'seen']);
  if (!key) { await status('Add your app key in the popup to start syncing.'); return; }
  for (const list of ['favorite', 'liked']) {
    const items = [...pending[list].values()].filter((it) => !seen[`${list}:${it.id}`]);
    pending[list].clear();
    for (let i = 0; i < items.length; i += 200) {
      const batch = items.slice(i, i + 200);
      try {
        const r = await fetch(ENDPOINT, {
          method: 'POST',
          headers: { 'content-type': 'application/json', 'x-app-key': key },
          body: JSON.stringify({ action: 'import_saves', list, items: batch }),
        });
        const out = await r.json().catch(() => ({}));
        if (!r.ok) { await status(`Sync failed: ${out.error || r.status}`); return; }
        batch.forEach((it) => { seen[`${list}:${it.id}`] = 1; });
        await set({ seen });
        await status(`Sent ${out.new ?? batch.length} new ${list === 'favorite' ? 'Favorites' : 'Liked'} ` +
                     `(${out.queued ?? 0} queued for collection).`);
      } catch (e) {
        await status(`Sync failed: ${e.message}`);
        return;
      }
    }
  }
}

function queue(list, items) {
  if (!pending[list]) return;
  items.forEach((it) => pending[list].set(it.id, it));
  clearTimeout(flushTimer);
  flushTimer = setTimeout(flush, 2500);
}

async function startSync(reason) {
  const { handle } = await get('handle');
  if (!handle) { await status('Add your TikTok handle in the popup first.'); return; }
  if (syncTab) return;
  await set({ lastSyncAt: Date.now() });
  await status(`Syncing (${reason})...`);
  const tab = await chrome.tabs.create({
    url: `https://www.tiktok.com/@${handle.replace(/^@/, '')}#idea-mine-sync`, active: false });
  syncTab = tab.id;
  setTimeout(() => finishSync(), SYNC_TIMEOUT_MS);
}

async function finishSync(result) {
  if (syncTab == null) return;
  const id = syncTab;
  syncTab = null;
  await flush();
  try { await chrome.tabs.remove(id); } catch (e) { /* already closed */ }
  if (result && !result.fav && !result.liked) {
    await status('Could not find the Favorites/Liked tabs. Are you logged in to TikTok?');
  }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === 'items') queue(msg.list, msg.items || []);
  else if (msg.type === 'sync-done' && sender.tab && sender.tab.id === syncTab) finishSync(msg);
  else if (msg.type === 'sync-now') startSync('manual').then(() => sendResponse(true));
  return msg.type === 'sync-now';
});

// Daily sync: the first time a TikTok page loads after 20 hours.
chrome.tabs.onUpdated.addListener(async (tabId, info, tab) => {
  if (info.status !== 'complete' || tabId === syncTab || !/^https:\/\/www\.tiktok\.com\//.test(tab.url || '')) return;
  const { lastSyncAt = 0, key, handle } = await get(['lastSyncAt', 'key', 'handle']);
  if (key && handle && Date.now() - lastSyncAt > DAY_MS) startSync('daily');
});
