-- Analyst (M3), part 1: the nightly flag ranking. scout/analyst.py compares outliers (2x+ the creator's median)
-- with flops (below it) for every flag, stores one row per flag per night in flag_scores, and moves flags between
-- candidate, core and retired when the same verdict holds on 3 of the last 5 nights.

create table if not exists public.analyses (
  id bigint generated always as identity primary key,
  run_at timestamptz not null default now(),
  trigger text,
  n_videos int,
  n_outliers int,
  n_flops int,
  n_typical int,
  settings jsonb,                               -- thresholds used that night
  summary text
);

create table if not exists public.flag_scores (
  analysis_id bigint not null references public.analyses (id) on delete cascade,
  flag_id bigint not null references public.flags (id) on delete cascade,
  n int,                                        -- settled videos with this flag
  n_outliers int,
  n_flops int,
  effect numeric,                               -- rank-biserial, -1 to 1; > 0 = higher or more common in outliers
  p_value numeric,
  q_value numeric,                              -- Benjamini-Hochberg, across every flag tested that night
  outlier_value text,                           -- median or share in outliers, formatted
  flop_value text,
  evidence text,                                -- e.g. "true in 72% of outliers vs 31% of flops"
  verdict text not null check (verdict in ('signal', 'weak', 'noise', 'too_few')),
  detail jsonb,                                 -- category flags: share, effect, p and q per value
  primary key (analysis_id, flag_id)
);
create index if not exists flag_scores_flag on public.flag_scores (flag_id, analysis_id desc);

alter table public.flags add column if not exists status_reason text;
alter table public.flags add column if not exists status_changed_at timestamptz;

alter table public.analyses enable row level security;
alter table public.flag_scores enable row level security;

-- What the Analyst reads: one row per flag value on a settled post (3+ days old), Kevin's own posts left out.
create or replace view public.analyst_rows with (security_invoker = true) as
select v.id as video_id, v.creator, v.outlier_score, f.id as flag_id, f.name, f.value_type, vf.value_num, vf.value_text
  from public.video_flags vf
  join public.flags f on f.id = vf.flag_id
  join public.videos v on v.id = vf.video_id
 where not v.is_mine
   and v.outlier_score is not null
   and v.posted_at <= now() - interval '3 days';

-- The latest night's ranking: signals first, then by effect size.
create or replace view public.flag_ranking with (security_invoker = true) as
select a.id as analysis_id, a.run_at, f.name, f.layer, f.method, f.status, s.verdict, s.effect, s.q_value,
       s.n, s.n_outliers, s.n_flops, s.outlier_value, s.flop_value, s.evidence, s.detail, f.definition,
       f.status_reason, f.status_changed_at
  from public.flag_scores s
  join public.flags f on f.id = s.flag_id
  join public.analyses a on a.id = s.analysis_id
 where s.analysis_id = (select max(id) from public.analyses);

revoke all on public.analyses, public.flag_scores, public.analyst_rows, public.flag_ranking from anon, authenticated;
grant all on public.analyses, public.flag_scores, public.analyst_rows, public.flag_ranking to service_role;
grant all on all sequences in schema public to service_role;

-- get_flag_ranking (Scout MCP): the latest ranking, signals first.
create or replace function private.mcp_flag_ranking(p_all boolean default false)
returns jsonb
language sql
stable
set search_path = ''
as $fn$
  select jsonb_build_object(
    'analysis', (select jsonb_build_object('run_at', a.run_at, 'videos', a.n_videos, 'outliers', a.n_outliers,
                                           'flops', a.n_flops, 'summary', a.summary)
                   from public.analyses a order by a.id desc limit 1),
    'how_to_read',
      'Outliers got 2x or more their creator''s median views; flops got less than the median. effect runs from -1 to 1: '
      'positive means higher or more common in outliers. q is the p-value corrected for testing many flags. '
      'signal = q < 0.10 and |effect| >= 0.20. A flag becomes core after a signal on 3 of the last 5 nights, '
      'and retired after showing no difference on 3 of 5.',
    'flags', coalesce((
      select jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
               'flag', r.name, 'layer', r.layer, 'method', r.method, 'status', r.status, 'verdict', r.verdict,
               'effect', round(r.effect, 2), 'q', round(r.q_value, 3), 'outliers', r.n_outliers, 'flops', r.n_flops,
               'evidence', r.evidence, 'status_reason', r.status_reason))
             order by case r.verdict when 'signal' then 0 when 'weak' then 1 when 'noise' then 2 else 3 end,
                      abs(r.effect) desc nulls last)
        from public.flag_ranking r
       where p_all or r.verdict <> 'too_few'), '[]'::jsonb));
$fn$;

revoke all on function private.mcp_flag_ranking(boolean) from public, anon, authenticated, service_role;

-- dispatch_scout also accepts the new `analyze` mode (only the Analyst runs).
create or replace function private.dispatch_scout(p_mode text default 'run', p_source text default 'cron')
returns bigint
language plpgsql
set search_path = ''
as $fn$
declare
  v_token text;
  v_id bigint;
begin
  if p_mode not in ('run', 'queue', 'dry-run', 'import', 'flags', 'analyze') then
    raise exception 'unknown Scout mode: %', p_mode;
  end if;

  select regexp_replace(decrypted_secret, '\s', '', 'g') into v_token
  from vault.decrypted_secrets
  where name = 'github_dispatch_token';

  if coalesce(v_token, '') = '' then
    raise exception 'Vault secret github_dispatch_token is missing';
  end if;

  v_id := net.http_post(
    url := 'https://api.github.com/repos/kevinuduji/idea-mine-agent/actions/workflows/scout.yml/dispatches',
    body := jsonb_build_object('ref', 'main', 'inputs', jsonb_build_object('mode', p_mode)),
    headers := jsonb_build_object(
      'Accept', 'application/vnd.github+json',
      'Authorization', 'Bearer ' || v_token,
      'Content-Type', 'application/json',
      'User-Agent', 'idea-mine-scout-cron',
      'X-GitHub-Api-Version', '2022-11-28'
    ),
    timeout_milliseconds := 15000
  );
  insert into private.dispatches (mode, source, request_id) values (p_mode, p_source, v_id);
  return v_id;
end;
$fn$;
