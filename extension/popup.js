const $ = (id) => document.getElementById(id);

async function refresh() {
  const { handle = '', key = '', status = '', statusAt = 0 } =
    await chrome.storage.local.get(['handle', 'key', 'status', 'statusAt']);
  $('handle').value = handle;
  $('key').value = key;
  $('status').textContent = status ? `${status} (${new Date(statusAt).toLocaleString()})` : 'Not synced yet.';
}

$('save').onclick = async () => {
  await chrome.storage.local.set({
    handle: $('handle').value.trim().replace(/^@/, '').toLowerCase(),
    key: $('key').value.trim(),
  });
  $('status').textContent = 'Saved.';
};

$('sync').onclick = async () => {
  await $('save').onclick();
  await chrome.runtime.sendMessage({ type: 'sync-now' });
  $('status').textContent = 'Syncing in a background tab (about 1 minute)...';
};

chrome.storage.onChanged.addListener(refresh);
refresh();
