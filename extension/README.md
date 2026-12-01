# Idea Mine: TikTok Favorites Sync (Chrome extension)

Sends the TikToks you **Favorite** or **Like** to the Idea Mine Engine, so you never paste links. It runs inside
your own logged-in Chrome: it reads the Favorites and Liked lists TikTok's site already loads for you, and only
video ids, handles and captions leave the browser. Your TikTok login never does, and your lists stay private.

## Install (once)
1. Chrome > `chrome://extensions` > turn on **Developer mode** > **Load unpacked** > pick this `extension/` folder.
2. Click the extension icon, enter your TikTok handle and the app key (Supabase > Project Settings > Vault >
   `app_log_post_key`, the same key as the Engine's Log a post button), then **Save**.
3. Click **Sync now** for the first sync. After that it syncs on its own once a day, the first time you open TikTok.

## What happens next
- Each new video is queued in the Engine (priority just under your own posts) and a short Scout run starts.
- After collection, a lenient relevance check hides only obvious misses (accidental saves, memes with nothing to
  learn). Restore any of them, or remove anything else, with the Remove/Restore buttons in the Engine or Idea Mine.
- Browsing your own Favorites or Liked tab also syncs whatever loads. Other people's profiles are never imported.

## Limits
- TikTok can change its site; if a sync says it couldn't find the tabs, tell Claude.
- The first sync scrolls each list 12 times (a few hundred videos). Collection works through them over a few runs.
