# idea-mine-agent

The engine behind Idea Mine: agents that collect short-form videos, learn what works, and test it against real posts.

| Agent | Status |
|---|---|
| Scout (M1): daily TikTok collection into Supabase | in progress |
| Analyst (M3) | planned |
| Post Mortem (M4) | planned |

## Layout

- `probe/` checks whether TikTok blocks GitHub-hosted runners (results land on the `probe-results` branch)
- `.github/workflows/` scheduled jobs
