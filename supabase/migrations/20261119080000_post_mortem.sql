-- Post Mortem (M4): Kevin's own posts, checked when he logs them and 24 and 72 hours after they go up, and
-- whether each flag and expert claim holds for him (the spec's "Verify on Kevin").
--
--   log_my_post (Scout MCP)  my_posts row + three checks (start, 24h, 72h); Scout collects the post and refreshes
--                            Kevin's profile right away
--   postmortem-tick          hourly pg_cron job: starts a Scout run in `postmortem` mode when a check is due
--   Scout (scout/postmortem.py)  takes each check: views, likes, comments, shares, saves and his follower count;
--                            writes a report at 24h and 72h, and at 72h the post counts toward the "for you"
--                            results that move claim confidence (scout/personal.py)

-- Kevin's accounts. Scout's MY_HANDLES env var marks his posts is_mine; this table lets the database check links.
create table if not exists public.my_accounts (
  handle text primary key,
  platform text not null default 'tiktok',
  added_at timestamptz not null default now()
);
insert into public.my_accounts (handle) values ('kevin.metronome') on conflict do nothing;

create table if not exists public.my_posts (
  id bigint generated always as identity primary key,
  url text not null unique,
  video_id text unique,                          -- known from the link, or once Scout resolves a short link
  note text,                                     -- what Kevin said about it (the idea, what he's testing)
  logged_at timestamptz not null default now(),
  posted_at timestamptz,
  status text not null default 'waiting'
    check (status in ('waiting', 'tracking', 'done', 'not_mine', 'failed')),
  status_note text,
  report jsonb not null default '{}'::jsonb,     -- {"24h": {...}, "72h": {...}}
  updated_at timestamptz not null default now()
);

create table if not exists public.post_checks (
  post_id bigint not null references public.my_posts (id) on delete cascade,
  checkpoint text not null check (checkpoint in ('start', '24h', '72h')),
  due_at timestamptz,                            -- start: when logged; 24h and 72h: from the post time once known
  taken_at timestamptz,
  views bigint,
  likes bigint,
  comments bigint,
  shares bigint,
  saves bigint,
  followers bigint,                              -- Kevin's followers when the check ran
  attempts int not null default 0,
  last_error text,
  reported_at timestamptz,
  primary key (post_id, checkpoint)
);
create index if not exists post_checks_due on public.post_checks (due_at) where taken_at is null;

-- The spec's evidence table: what each of Kevin's posts said about each claim, written at 72h.
create table if not exists public.evidence (
  id bigint generated always as identity primary key,
  video_id text not null references public.videos (id) on delete cascade,
  claim_id bigint not null references public.claims (id) on delete cascade,
  flag_id bigint references public.flags (id) on delete set null,
  checkpoint text not null default '72h',
  followed boolean,                              -- the post did what the claim recommends
  ratio numeric,                                 -- the post's views / Kevin's median views
  confidence_before numeric,                     -- the claim's confidence without this post
  confidence_after numeric,                      -- and with it
  weight numeric,                                -- share of the claim's confidence from Kevin's posts, with this one
  created_at timestamptz not null default now(),
  unique (video_id, claim_id, checkpoint)
);

-- "For you" results (scout/personal.py). confidence becomes the blend of the market result and Kevin's posts.
alter table public.claims add column if not exists market_confidence numeric;
alter table public.claims add column if not exists mine_verdict text
  check (mine_verdict in ('works', 'backfires', 'no_difference', 'too_few'));
alter table public.claims add column if not exists mine_follow int;       -- Kevin's settled posts that follow the claim
alter table public.claims add column if not exists mine_against int;      -- and that don't
alter table public.claims add column if not exists mine_effect numeric;   -- their median views ratio, followers / others
alter table public.claims add column if not exists mine_weight numeric;   -- share of confidence from Kevin's posts
alter table public.claims add column if not exists mine_evidence text;

alter table public.flags add column if not exists mine_verdict text
  check (mine_verdict in ('helps', 'hurts', 'no_difference', 'too_few'));
alter table public.flags add column if not exists mine_effect numeric;
alter table public.flags add column if not exists mine_n int;
alter table public.flags add column if not exists mine_evidence text;
alter table public.flags add column if not exists mine_updated_at timestamptz;

alter table public.my_accounts enable row level security;
alter table public.my_posts enable row level security;
alter table public.post_checks enable row level security;
alter table public.evidence enable row level security;
revoke all on public.my_accounts, public.my_posts, public.post_checks, public.evidence from anon, authenticated;
grant all on public.my_accounts, public.my_posts, public.post_checks, public.evidence to service_role;
grant usage, select on all sequences in schema public to service_role;

-- A request for something already waiting in the queue now moves it up instead of leaving it at its old
-- priority (an on-demand collect_video of a post queued at -1 used to wait behind everything else).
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
  on conflict (url) where status in ('pending', 'running')
  do update set priority = excluded.priority
   where public.scrape_queue.priority < excluded.priority;
  get diagnostics n = row_count;
  return n;
end $$;

create or replace function private.dispatch_scout(p_mode text default 'run', p_source text default 'cron')
returns bigint
language plpgsql
set search_path = ''
as $fn$
begin
  if p_mode not in ('run', 'queue', 'dry-run', 'import', 'flags', 'analyze', 'postmortem') then
    raise exception 'unknown Scout mode: %', p_mode;
  end if;
  return private.dispatch_workflow('scout.yml', jsonb_build_object('mode', p_mode), p_source);
end;
$fn$;

-- Hourly: start a postmortem run when a check is due and no run has started since it came due.
create or replace function private.postmortem_tick()
returns text
language plpgsql
set search_path = ''
as $fn$
declare
  v_first timestamptz;
begin
  select min(c.due_at) into v_first
    from public.post_checks c
    join public.my_posts p on p.id = c.post_id
   where c.taken_at is null and c.due_at <= now() and c.attempts < 5 and p.status in ('waiting', 'tracking');
  if v_first is null then
    return 'nothing due';
  end if;
  if exists (select 1 from private.dispatches d
              where d.mode in ('run', 'queue', 'postmortem')
                and d.requested_at >= v_first - interval '5 minutes'
                and d.requested_at > now() - interval '50 minutes') then
    return 'a run already started for it';
  end if;
  perform private.dispatch_scout('postmortem', 'cron');
  return 'started a postmortem run';
end;
$fn$;

select cron.schedule('postmortem-tick', '7 * * * *', $cmd$select private.postmortem_tick()$cmd$);

-- log_my_post: Kevin just posted. Queue the post and his profile at the top, schedule the checks, start a run.
create or replace function private.mcp_log_post(p_url text, p_note text default null)
returns jsonb
language plpgsql
set search_path = ''
as $fn$
declare
  v_in text := btrim(coalesce(p_url, ''));
  v_url text;
  v_id text;
  v_handle text;
  v_mine text;
  v_post public.my_posts;
  v_recent int;
  v_started boolean := false;
begin
  if v_in !~* '^https?://([a-z0-9-]+\.)*tiktok\.com/' then
    raise exception 'Not a TikTok link: %', v_in;
  end if;
  v_url := split_part(split_part(v_in, '?', 1), '#', 1);
  v_id := substring(v_url from '/(?:video|photo)/([0-9]{8,})');
  v_handle := lower(substring(v_url from '(?i)tiktok\.com/@([A-Za-z0-9._]+)'));
  select handle into v_mine from public.my_accounts order by added_at limit 1;
  if v_mine is null then
    raise exception 'No account in my_accounts yet';
  end if;
  if v_handle is not null and not exists (select 1 from public.my_accounts a where a.handle = v_handle) then
    raise exception 'That post is by @%, not your account @%. Post Mortem is for your own posts; use collect_video for others.',
      v_handle, v_mine;
  end if;

  select * into v_post from public.my_posts p
   where p.url = v_url or (v_id is not null and p.video_id = v_id)
   limit 1;
  if found then
    return jsonb_build_object('already_logged', true, 'logged_at', v_post.logged_at, 'status', v_post.status,
                              'next', 'This post is already being tracked; get_my_posts shows its checks.');
  end if;

  insert into public.my_posts (url, video_id, note) values (v_url, v_id, nullif(btrim(coalesce(p_note, '')), ''))
  returning * into v_post;
  insert into public.post_checks (post_id, checkpoint, due_at)
  values (v_post.id, 'start', now()), (v_post.id, '24h', null), (v_post.id, '72h', null);

  perform public.enqueue(array[v_url], 'video', 'manual', 10, false);
  perform public.enqueue(array['https://www.tiktok.com/@' || v_mine], 'profile', 'manual', 10, false);

  select count(*) into v_recent
    from private.dispatches
   where source = 'mcp' and requested_at > now() - interval '1 hour';
  if v_recent < 6 then
    perform private.dispatch_scout('queue', 'mcp');
    v_started := true;
  end if;

  return jsonb_build_object(
    'logged', true,
    'post', v_url,
    'checks', jsonb_build_object(
      'start', 'now: views, likes, shares, saves and your follower count as a starting point',
      '24h', 'about ' || to_char((now() + interval '24 hours') at time zone 'America/Chicago', 'Dy FMHH12:MI AM') ||
             ' Central (24 hours after it went up)',
      '72h', 'about ' || to_char((now() + interval '72 hours') at time zone 'America/Chicago', 'Dy FMHH12:MI AM') ||
             ' Central; this one updates claim and flag confidence'),
    'run_started', v_started,
    'next', case when v_started
                 then 'Scout is collecting it now (transcript and flags, about 3 to 10 minutes). get_my_posts shows the checks and reports.'
                 else 'Queued; the limit of 6 on-demand runs an hour is reached, so it goes with the next run.' end);
end;
$fn$;

-- get_my_posts: Kevin's logged posts, their checks and reports, his baseline and the claims his posts moved most.
create or replace function private.mcp_my_posts(p_limit int default 10)
returns jsonb
language sql
stable
set search_path = ''
as $fn$
  select jsonb_build_object(
    'how_to_read',
      'Post Mortem: each post Kevin logs with log_my_post is checked when he logs it, then 24 and 72 hours after it '
      'went up. vs_your_median = views divided by his median views (his latest posts that are 3+ days old). '
      'followers_per_1k_views = followers gained since the first check per 1,000 views (approximate when posts '
      'overlap). At 72h the post counts toward the "for you" results: for each claim, his posts that follow it are '
      'compared with the ones that don''t, and confidence blends the market result with his own posts. His posts count '
      'for m / (m + 4) of it, where m is the smaller side, so their share grows as he posts more.',
    'you', (select jsonb_build_object('handle', c.handle, 'followers', c.followers, 'median_views', c.median_views,
                                     'posts_in_median', c.median_sample, 'updated_at', c.updated_at,
                                     'settled_posts', (select count(*) from public.videos v
                                                        where v.is_mine and v.posted_at <= now() - interval '3 days'))
              from public.my_accounts a join public.creators c on c.handle = a.handle
             order by a.added_at limit 1),
    'posts', coalesce((
      select jsonb_agg(x.j order by x.logged_at desc)
        from (select p.logged_at, jsonb_strip_nulls(jsonb_build_object(
                       'url', p.url, 'video_id', p.video_id, 'note', p.note, 'caption', left(v.title, 150),
                       'posted_at', p.posted_at, 'logged_at', p.logged_at, 'status', p.status,
                       'status_note', p.status_note, 'views_now', v.views, 'vs_your_median_now', v.outlier_score,
                       'checks', (select jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
                                           'checkpoint', c.checkpoint, 'due_at', c.due_at, 'taken_at', c.taken_at,
                                           'views', c.views, 'likes', c.likes, 'comments', c.comments,
                                           'shares', c.shares, 'saves', c.saves, 'followers', c.followers,
                                           'error', case when c.taken_at is null then c.last_error end))
                                         order by case c.checkpoint when 'start' then 0 when '24h' then 1 else 2 end)
                                    from public.post_checks c where c.post_id = p.id),
                       'report', nullif(p.report, '{}'::jsonb))) as j
                from public.my_posts p
                left join public.videos v on v.id = p.video_id
               order by p.logged_at desc
               limit greatest(1, least(coalesce(p_limit, 10), 50))) x), '[]'::jsonb),
    'claims_your_posts_moved', coalesce((
      select jsonb_agg(jsonb_build_object('id', cl.id, 'claim', cl.text, 'market', cl.market_confidence,
                                          'with_your_posts', cl.confidence, 'for_you', cl.mine_evidence)
                       order by abs(cl.confidence - cl.market_confidence) desc)
        from (select * from public.claims
               where coalesce(mine_weight, 0) > 0 and market_confidence is not null
               order by abs(confidence - market_confidence) desc limit 10) cl), '[]'::jsonb));
$fn$;

-- get_claims now shows the market result and what Kevin's posts say next to the blended confidence.
create or replace function private.mcp_claims(p_status text default null, p_expert text default null,
                                              p_limit int default 30)
returns jsonb
language sql
stable
set search_path = ''
as $fn$
  select jsonb_build_object(
    'how_to_read',
      'Claims come from Kallaway, Alex Hormozi, Adrian Per and Ali Abdaal (podcasts and newsletters). Each is tied '
      'to a flag when one can measure it, and the nightly Analyst tests it within creators: supported (a clear gap '
      'in the claimed direction), contradicted (a clear gap the other way), no_difference, untested (no flag yet or '
      'not enough data) or not_testable (needs visuals, audio or account data). market_confidence comes from that '
      'test (0.3 to start). confidence blends it with Kevin''s own posts (for_you): his posts that follow the claim '
      'against the ones that don''t, counting for more as he posts more.',
    'counts', (select coalesce(jsonb_object_agg(s.status, s.n), '{}'::jsonb)
                 from (select status, count(*) as n from public.claims group by status) s),
    'claims', coalesce((
      select jsonb_agg(jsonb_strip_nulls(to_jsonb(c) - 'ord') order by c.ord, c.confidence desc, c.sources_count desc)
        from (select cl.id, cl.text, cl.layer, cl.status, cl.confidence, cl.market_confidence, cl.evidence,
                     cl.mine_evidence as for_you, f.name as flag, cl.flag_value, cl.direction, cl.sources_count,
                     case cl.status when 'supported' then 0 when 'contradicted' then 1 when 'no_difference' then 2
                                    when 'untested' then 3 else 4 end as ord,
                     (select jsonb_agg(jsonb_build_object('expert', i.expert, 'title', i.title, 'url', i.url,
                                                          'quote', cs.quote, 'at_s', cs.said_at_s))
                        from public.claim_sources cs join public.scholar_items i on i.id = cs.item_id
                       where cs.claim_id = cl.id) as sources
                from public.claims cl
                left join public.flags f on f.id = cl.flag_id
               where (p_status is null or cl.status = p_status)
                 and (p_expert is null or exists (
                       select 1 from public.claim_sources cs join public.scholar_items i on i.id = cs.item_id
                        where cs.claim_id = cl.id and i.expert = p_expert))
               order by ord, cl.confidence desc, cl.sources_count desc
               limit greatest(1, least(coalesce(p_limit, 30), 100))) c), '[]'::jsonb));
$fn$;

-- get_flag_ranking adds each flag's "for you" result.
create or replace view public.flag_ranking with (security_invoker = true) as
select a.id as analysis_id, a.run_at, f.name, f.layer, f.method, f.status, s.verdict, s.effect, s.q_value,
       s.n, s.n_outliers, s.n_flops, s.outlier_value, s.flop_value, s.evidence, s.detail, f.definition,
       f.status_reason, f.status_changed_at, s.n_creators, a.method_version, f.mine_verdict, f.mine_evidence
  from public.flag_scores s
  join public.flags f on f.id = s.flag_id
  join public.analyses a on a.id = s.analysis_id
 where s.analysis_id = (select max(id) from public.analyses);

create or replace function private.mcp_flag_ranking(p_all boolean default false)
returns jsonb
language sql
stable
set search_path = ''
as $fn$
  select jsonb_build_object(
    'analysis', (select jsonb_build_object('run_at', a.run_at, 'videos', a.n_videos, 'outliers', a.n_outliers,
                                           'flops', a.n_flops, 'method_version', a.method_version, 'summary', a.summary)
                   from public.analyses a order by a.id desc limit 1),
    'how_to_read',
      'Outliers got 2x or more their creator''s median views; flops got less than the median. Each creator''s outliers '
      'are compared with that same creator''s flops, so creator habits can''t pass as signals. effect runs from -1 to 1: '
      'positive means higher or more common in outliers. q is the p-value corrected for testing many flags. '
      'signal = q < 0.10, |effect| >= 0.20 and 4+ creators. A flag becomes core after a signal on 3 of the last 5 '
      'nights, and retired after showing no difference on 3 of 5. for_you compares Kevin''s own posts with and '
      'without the flag (views relative to his median).',
    'flags', coalesce((
      select jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
               'flag', r.name, 'layer', r.layer, 'method', r.method, 'status', r.status, 'verdict', r.verdict,
               'effect', round(r.effect, 2), 'q', round(r.q_value, 3), 'outliers', r.n_outliers, 'flops', r.n_flops,
               'creators', r.n_creators, 'evidence', r.evidence, 'status_reason', r.status_reason,
               'for_you', r.mine_evidence))
             order by case r.verdict when 'signal' then 0 when 'weak' then 1 when 'noise' then 2 else 3 end,
                      abs(r.effect) desc nulls last)
        from public.flag_ranking r
       where p_all or r.verdict <> 'too_few'), '[]'::jsonb));
$fn$;

revoke all on function private.postmortem_tick(), private.mcp_log_post(text, text), private.mcp_my_posts(int),
  private.mcp_claims(text, text, int), private.mcp_flag_ranking(boolean), private.dispatch_scout(text, text)
  from public, anon, authenticated, service_role;
