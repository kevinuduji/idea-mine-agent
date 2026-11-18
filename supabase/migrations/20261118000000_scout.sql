-- Scout (M1): watchlist -> scrape_queue -> videos, plus creators, metric snapshots and a run log.
-- RLS is on everywhere with no policies, and anon/authenticated get no grants: only the secret
-- (service_role) key the worker uses can read or write. Idea Mine reads through the Supabase connector.

create table if not exists public.watchlist (
  id bigint generated always as identity primary key,
  kind text not null check (kind in ('creator', 'hashtag')),
  value text not null,                          -- handle without @, or tag without #
  active boolean not null default true,
  max_per_run int not null default 5 check (max_per_run between 0 and 50),
  notes text,
  added_at timestamptz not null default now(),
  last_scouted_at timestamptz,
  unique (kind, value)
);

create table if not exists public.creators (
  handle text primary key,
  platform text not null default 'tiktok',
  sec_uid text,
  nickname text,
  followers bigint,
  hearts bigint,
  video_count int,
  median_views bigint,                          -- outlier denominator, from the latest settled posts
  median_sample int,
  updated_at timestamptz not null default now()
);

create table if not exists public.scrape_queue (
  id bigint generated always as identity primary key,
  url text not null,
  kind text not null check (kind in ('profile', 'hashtag', 'video')),
  status text not null default 'pending' check (status in ('pending', 'running', 'handled', 'failed')),
  retries int not null default 0,
  last_error text,
  source text not null default 'cron',         -- cron | profile | hashtag:<tag> | manual | import
  priority int not null default 0,
  enqueued_at timestamptz not null default now(),
  started_at timestamptz,
  handled_at timestamptz
);
create unique index if not exists scrape_queue_open_url
  on public.scrape_queue (url) where status in ('pending', 'running');
create index if not exists scrape_queue_url on public.scrape_queue (url);
create index if not exists scrape_queue_next on public.scrape_queue (kind, status, priority desc, enqueued_at);

create table if not exists public.videos (
  id text primary key,                          -- TikTok post id
  platform text not null default 'tiktok',
  url text not null,
  creator text,
  title text,
  hashtags text[],
  posted_at timestamptz,
  duration_s numeric,
  views bigint,
  likes bigint,
  comments bigint,
  shares bigint,
  saves bigint,
  creator_followers bigint,
  creator_median_views bigint,
  outlier_score numeric,                        -- views / creator_median_views
  is_photo boolean not null default false,
  sound_title text,
  sound_original boolean,
  transcript text,
  segments jsonb,                               -- [{start, end, text}]
  transcript_source text check (transcript_source in ('tiktok_captions', 'whisper', 'none')),
  no_speech boolean,
  breakdown jsonb,                              -- scriptbreak: hook, first_sentence, ending, words, wpm
  thumb_path text,                              -- object path in the thumbnails bucket
  storage_path text,                            -- MP4 if one is ever kept (normally deleted)
  is_mine boolean not null default false,
  first_seen_at timestamptz not null default now(),
  collected_at timestamptz,                     -- transcript + thumbnail captured
  metrics_at timestamptz,
  raw jsonb                                     -- trimmed TikTok fields for later flags
);
create index if not exists videos_creator_posted on public.videos (creator, posted_at desc);
create index if not exists videos_outlier on public.videos (outlier_score desc nulls last);

create table if not exists public.video_metrics (
  video_id text not null references public.videos (id) on delete cascade,
  captured_at timestamptz not null default now(),
  views bigint,
  likes bigint,
  comments bigint,
  shares bigint,
  saves bigint,
  primary key (video_id, captured_at)
);

create table if not exists public.runs (
  id bigint generated always as identity primary key,
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  trigger text,
  github_run_id text,
  status text not null default 'running' check (status in ('running', 'ok', 'partial', 'failed')),
  stats jsonb,
  error text
);

alter table public.watchlist enable row level security;
alter table public.creators enable row level security;
alter table public.scrape_queue enable row level security;
alter table public.videos enable row level security;
alter table public.video_metrics enable row level security;
alter table public.runs enable row level security;

-- Collected videos with the fields Idea Mine shows on a card.
create or replace view public.video_cards with (security_invoker = true) as
select v.id, v.url, v.creator, v.title, v.posted_at, v.duration_s,
       v.views, v.likes, v.comments, v.shares, v.saves,
       v.outlier_score, v.creator_median_views, v.transcript_source, v.no_speech, v.is_photo,
       v.breakdown ->> 'hook' as hook,
       (v.breakdown ->> 'words')::int as words,
       (v.breakdown ->> 'wpm')::int as wpm,
       case when v.thumb_path is not null then
         'https://vqcumbutmfeyealildby.supabase.co/storage/v1/object/public/thumbnails/' || v.thumb_path
       end as thumb_url,
       v.collected_at
  from public.videos v
 where v.collected_at is not null;

-- Queue helpers ------------------------------------------------------------

-- p_skip_failed: listings pass true so a post that already failed for good (deleted, private) is not
-- retried every day; manual adds pass false so Kevin can always force a retry.
create or replace function public.enqueue(p_urls text[], p_kind text default 'video',
                                          p_source text default 'manual', p_priority int default 0,
                                          p_skip_failed boolean default false)
returns int language plpgsql set search_path = '' as $$
declare n int;
begin
  insert into public.scrape_queue (url, kind, source, priority)
  select distinct u, p_kind, p_source, p_priority
    from unnest(p_urls) as u
   where u is not null and u <> ''
     and not (p_skip_failed and exists (
           select 1 from public.scrape_queue f where f.url = u and f.status = 'failed'))
  on conflict do nothing;                       -- already pending or running
  get diagnostics n = row_count;
  return n;
end $$;

create or replace function public.enqueue_watchlist()
returns int language plpgsql set search_path = '' as $$
declare n int;
begin
  insert into public.scrape_queue (url, kind, source)
  select case w.kind when 'creator' then 'https://www.tiktok.com/@' || w.value
                     else 'https://www.tiktok.com/tag/' || w.value end,
         case w.kind when 'creator' then 'profile' else 'hashtag' end,
         'cron'
    from public.watchlist w
   where w.active
  on conflict do nothing;
  get diagnostics n = row_count;
  return n;
end $$;

create or replace function public.claim_queue(p_kind text, p_limit int)
returns setof public.scrape_queue language sql set search_path = '' as $$
  update public.scrape_queue q
     set status = 'running', started_at = now()
   where q.id in (select s.id from public.scrape_queue s
                   where s.status = 'pending' and s.kind = p_kind
                   order by s.priority desc, s.enqueued_at
                   limit p_limit
                   for update skip locked)
  returning q.*;
$$;

create or replace function public.requeue_stale()
returns int language sql set search_path = '' as $$
  with u as (
    update public.scrape_queue
       set status = 'pending', retries = retries + 1
     where status = 'running' and started_at < now() - interval '2 hours'
    returning 1)
  select count(*)::int from u;
$$;

create or replace function public.refresh_outliers()
returns int language sql set search_path = '' as $$
  with calc as (
    select v.id, c.median_views as med,
           case when c.median_views > 0 and v.views is not null
                then round(v.views::numeric / c.median_views, 3) end as score
      from public.videos v
      join public.creators c on c.handle = v.creator),
  u as (
    update public.videos v
       set creator_median_views = calc.med, outlier_score = calc.score
      from calc
     where calc.id = v.id
       and (v.creator_median_views is distinct from calc.med or v.outlier_score is distinct from calc.score)
    returning 1)
  select count(*)::int from u;
$$;

-- Free-tier watch: the worker stops collecting near 450 MB database / 900 MB storage.
create or replace function public.scout_usage()
returns jsonb language sql security definer set search_path = '' as $$
  select jsonb_build_object(
    'db_bytes', pg_database_size(current_database()),
    'storage_bytes', coalesce((select sum((o.metadata ->> 'size')::bigint) from storage.objects o), 0),
    'videos', (select count(*) from public.videos),
    'collected', (select count(*) from public.videos where collected_at is not null),
    'queue_pending', (select count(*) from public.scrape_queue where status = 'pending'));
$$;

-- Privileges ---------------------------------------------------------------

revoke all on all tables in schema public from anon, authenticated;
revoke execute on all functions in schema public from public, anon, authenticated;
grant usage on schema public to service_role;
grant all on all tables in schema public to service_role;
grant all on all sequences in schema public to service_role;
grant execute on all functions in schema public to service_role;

-- Thumbnails: one ~10 KB WebP per video. Public read so Idea Mine can show them; uploads need the secret key.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('thumbnails', 'thumbnails', true, 524288, array['image/webp', 'image/jpeg', 'image/png'])
on conflict (id) do nothing;

-- Watchlist seed: the creators tracked in Idea Mine (starred ones get more per run).
insert into public.watchlist (kind, value, max_per_run, notes) values
  ('creator', '6ixncxrlo', 5, 'starred in Idea Mine'),
  ('creator', 'hannahlpalomino', 5, 'starred in Idea Mine'),
  ('creator', 'jun_yuh', 5, 'starred in Idea Mine'),
  ('creator', 'neilcousins', 5, 'starred in Idea Mine'),
  ('creator', 'olivia.unplugged', 5, 'starred in Idea Mine'),
  ('creator', 'yngjune', 5, 'starred in Idea Mine'),
  ('creator', 'bonsanemera', 3, null),
  ('creator', 'callumcarver', 3, null),
  ('creator', 'dgrindstaff', 3, null),
  ('creator', 'essynotes', 3, null),
  ('creator', 'higherupwellness', 3, null),
  ('creator', 'joshczuba', 3, null),
  ('creator', 'katstudying', 3, null),
  ('creator', 'maverickgpt', 3, null),
  ('creator', '_meganohara__', 3, null),
  ('creator', 'messagetodaniel', 3, null),
  ('creator', 'nanadelbiz', 3, null),
  ('creator', 'purposeoverpixels', 3, null),
  ('creator', 'rockyjune00', 3, 'slideshows'),
  ('creator', 'thewerklife', 3, 'slideshows')
on conflict (kind, value) do nothing;
