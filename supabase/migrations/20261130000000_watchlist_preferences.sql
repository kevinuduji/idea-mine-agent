-- Watchlist preferences: keyword seeds, a learned weight per seed, and Kevin's 👍/👎 on collected videos.
-- A seed's take per run = round(max_per_run * weight), at least 1. Each like on a video it found adds 0.25 to its
-- weight and each dislike takes 0.25 off (kept between 0.25 and 3), so seeds that bring in videos Kevin likes
-- get collected more. Scout calls refresh_watchlist_weights() at the start of every watchlist run.

-- 1. Watchlist: allow keyword seeds + a learned weight
alter table public.watchlist drop constraint if exists watchlist_kind_check;
alter table public.watchlist add constraint watchlist_kind_check
  check (kind = any (array['creator','hashtag','keyword']));
alter table public.watchlist add column if not exists weight numeric not null default 1.0
  check (weight >= 0.25 and weight <= 3);
create unique index if not exists watchlist_kind_value_format_uniq
  on public.watchlist (kind, lower(value), format);

-- 2. Videos: remember which watchlist entry found each video
alter table public.videos add column if not exists found_via bigint
  references public.watchlist(id) on delete set null;
create index if not exists videos_found_via_idx on public.videos(found_via);

-- 3. Kevin's ratings on collected videos
create table if not exists public.video_ratings (
  video_id text primary key references public.videos(id) on delete cascade,
  rating smallint not null check (rating in (-1, 1)),
  note text,
  rated_at timestamptz not null default now()
);
alter table public.video_ratings enable row level security;

-- 4. Per-seed scoreboard
create or replace view public.watchlist_scores with (security_invoker = on) as
select w.id, w.kind, w.value, w.format, w.weight, w.max_per_run,
       count(v.id) as videos_found,
       count(*) filter (where r.rating = 1)  as liked,
       count(*) filter (where r.rating = -1) as disliked,
       greatest(0, round(w.max_per_run * w.weight))::int as effective_per_run
from public.watchlist w
left join public.videos v on v.found_via = w.id
left join public.video_ratings r on r.video_id = v.id
group by w.id;

-- 5. Recompute weights from ratings
create or replace function public.refresh_watchlist_weights()
returns void language sql security invoker set search_path = public as $$
  update public.watchlist w
  set weight = least(3, greatest(0.25, 1 + 0.25 * (s.liked - s.disliked)))
  from public.watchlist_scores s
  where s.id = w.id;
$$;
