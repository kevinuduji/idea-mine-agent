# Pages

The two claude.ai pages that sit on top of the engine. They work together: Idea Mine Engine shows what the agents collected and learned in Supabase, and Metronome Idea Mine is the library Kevin builds by hand. Their code lives here next to the agents, so changes to either are tracked in git.

| Folder | Page | What it is |
|---|---|---|
| `engine/` | [Idea Mine Engine](https://claude.ai/artifact/2rj4BhmXvby3mNQMCV8Xvm) | Private Data dashboard. Live Supabase queries through Kevin's Supabase connector: totals, top outliers, every video with a viewer, flag ranking, claims, Scholar reading, his posts and Post Mortems. Has a button that opens Metronome Idea Mine. |
| `idea-mine/` | [Metronome Idea Mine](https://claude.ai/artifact/VF3L9YwikxF5PBH7aRS9w8) | Public hand-built page with its own database: videos added through the idea-mine-add-videos skill, with thumbnails, transcripts, bricks and notes. |

## What's in each folder

`engine/` mirrors the dashboard's store, one file per document:

- `index.html` is `files/index.html`, the page itself.
- `vidreview.js` is `files/vidreview.js`, the Every video list and viewer.
- `datasets/<id>.json` is `datasets/<id>`, each live query exactly as stored. `datasets/<id>.sql` is a copy of just its query so changes read as SQL diffs; the `.json` is the one to restore from.
- `dash/meta.json` and `dash/params.json` are the title and the filter defaults.

`idea-mine/index.html` is the whole page (one file). Its videos, notes and bricks live in the page's own database and in uploaded images, which stay in claude.ai and aren't copied here.

Nothing here holds a secret: the pages reach Supabase through the person's own connector, and the project id in the queries is not a credential.

## Keeping it in sync

Every change Claude makes to either page is made in this folder too and committed in the same session, with the page and the repo kept identical. An edit made by hand on the page (the pencil) gets pulled back in on the next sync: ask Claude to "sync the pages to GitHub".

To restore an older version, check out the files from git and ask Claude to write them back to the page (the dashboard's documents by path, or the Idea Mine page as a new version).
