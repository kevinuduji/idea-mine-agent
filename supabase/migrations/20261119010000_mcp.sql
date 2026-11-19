-- M2: the SQL behind the Scout MCP server (Edge Function `scout-mcp`).
-- Everything here lives in the `private` schema, which the Data API does not expose. The Edge Function
-- reaches it over SUPABASE_DB_URL. Claude authenticates with a bearer key generated here and kept in
-- Vault as `scout_mcp_key`; it never appears in this repo.

-- Every GitHub dispatch is logged, so scout_status can show what started and how GitHub answered.
create table if not exists private.dispatches (
  id bigint generated always as identity primary key,
  requested_at timestamptz not null default now(),
  mode text not null,
  source text not null,                         -- cron | mcp | sql
  request_id bigint                             -- pg_net id; GitHub's reply sits in net._http_response for 6 hours
);
revoke all on private.dispatches from public, anon, authenticated, service_role;

-- dispatch_scout gains the `queue` mode (work the queue only, no watchlist pass) and a source for the log.
-- The cron job's `select private.dispatch_scout('run')` resolves to this version.
drop function if exists private.dispatch_scout(text);
create or replace function private.dispatch_scout(p_mode text default 'run', p_source text default 'cron')
returns bigint
language plpgsql
set search_path = ''
as $fn$
declare
  v_token text;
  v_id bigint;
begin
  if p_mode not in ('run', 'queue', 'dry-run', 'import', 'flags') then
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

-- The connector key: 64 random hex characters, created once. Kevin copies it from Integrations > Vault.
do $do$
begin
  if not exists (select 1 from vault.secrets where name = 'scout_mcp_key') then
    perform vault.create_secret(
      replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', ''),
      'scout_mcp_key',
      'Scout MCP connector key: Claude sends it as the header  Authorization: Bearer <key>');
  end if;
end;
$do$;

create or replace function private.mcp_key_ok(p_key text)
returns boolean
language sql
stable
set search_path = ''
as $fn$
  select coalesce(length(p_key) >= 32, false) and exists (
    select 1 from vault.decrypted_secrets where name = 'scout_mcp_key' and decrypted_secret = p_key);
$fn$;

-- collect_video / collect_creator / collect_hashtag: queue the target at the top of scrape_queue and start a
-- queue-only Scout run. The queue is the source of truth, so a run GitHub drops still gets picked up later.
-- On-demand runs are capped at 6 an hour; past that the target waits for the next run.
create or replace function private.mcp_collect(p_kind text, p_target text, p_watch boolean default false)
returns jsonb
language plpgsql
set search_path = ''
as $fn$
declare
  v_in text := btrim(coalesce(p_target, ''));
  v_value text;
  v_url text;
  v_queue_kind text;
  v_queued int;
  v_recent int;
  v_started boolean := false;
  v_known jsonb;
begin
  if p_kind = 'video' then
    if v_in !~* '^https?://([a-z0-9-]+\.)*tiktok\.com/' then
      raise exception 'Not a TikTok link: %', v_in;
    end if;
    v_url := split_part(split_part(v_in, '?', 1), '#', 1);
    v_queue_kind := 'video';
    v_value := v_url;
    select jsonb_build_object('id', v.id, 'creator', v.creator, 'views', v.views, 'outlier_score', v.outlier_score,
                              'collected_at', v.collected_at)
      into v_known
      from public.videos v
     where v.id = substring(v_url from '/(?:video|photo)/([0-9]{8,})') and v.collected_at is not null;
  elsif p_kind = 'creator' then
    v_value := lower(coalesce(substring(v_in from '(?i)tiktok\.com/@([A-Za-z0-9._]+)'), ltrim(v_in, '@')));
    if v_value !~ '^[a-z0-9._]{2,24}$' then
      raise exception 'Not a TikTok handle: %', v_in;
    end if;
    v_url := 'https://www.tiktok.com/@' || v_value;
    v_queue_kind := 'profile';
  elsif p_kind = 'hashtag' then
    v_value := lower(coalesce(substring(v_in from '(?i)tiktok\.com/tag/([^/?#]+)'), ltrim(v_in, '#')));
    if v_value !~ '^[[:alnum:]_]{1,100}$' then
      raise exception 'Not a hashtag: %', v_in;
    end if;
    v_url := 'https://www.tiktok.com/tag/' || v_value;
    v_queue_kind := 'hashtag';
  else
    raise exception 'kind must be video, creator or hashtag';
  end if;

  if p_watch and p_kind <> 'video' then
    insert into public.watchlist (kind, value, notes)
    values (p_kind, v_value, 'added from Claude (Scout MCP)')
    on conflict (kind, value) do update set active = true;
  end if;

  v_queued := public.enqueue(array[v_url], v_queue_kind, 'manual', 10, false);

  select count(*) into v_recent
    from private.dispatches
   where source = 'mcp' and requested_at > now() - interval '1 hour';
  if v_recent < 6 then
    perform private.dispatch_scout('queue', 'mcp');
    v_started := true;
  end if;

  return jsonb_strip_nulls(jsonb_build_object(
    'kind', p_kind,
    'target', v_value,
    'queued', v_queued > 0,
    'already_in_queue', v_queued = 0,
    'watching', case when p_kind <> 'video' then p_watch end,
    'already_collected', v_known,
    'run_started', v_started,
    'next', case when v_started
                 then 'A Scout run is starting on GitHub. Results land in about 3 to 10 minutes; scout_status shows progress.'
                 else 'Queued. The limit of 6 on-demand runs an hour is reached, so it goes with the next run.' end));
end;
$fn$;

-- get_new_outliers: recent posts that beat their creator's median the most.
create or replace function private.mcp_outliers(p_days int default 7, p_min_score numeric default 2,
                                                p_limit int default 15, p_creator text default null)
returns jsonb
language sql
stable
set search_path = ''
as $fn$
  select coalesce(jsonb_agg(to_jsonb(t) order by t.outlier_score desc), '[]'::jsonb)
  from (
    select v.id, v.url, v.creator, v.posted_at,
           round(extract(epoch from now() - v.posted_at) / 86400, 1) as age_days,
           v.views, v.outlier_score, v.creator_median_views,
           left(v.title, 200) as caption,
           v.breakdown ->> 'hook' as hook,
           v.breakdown ->> 'first_sentence' as first_sentence,
           v.transcript is not null as has_transcript,
           v.is_photo,
           case when v.thumb_path is not null then
             'https://vqcumbutmfeyealildby.supabase.co/storage/v1/object/public/thumbnails/' || v.thumb_path
           end as thumb_url
      from public.videos v
     where v.outlier_score >= coalesce(p_min_score, 2)
       and v.posted_at >= now() - make_interval(days => greatest(1, least(coalesce(p_days, 7), 365)))
       and (p_creator is null or v.creator = lower(ltrim(btrim(p_creator), '@')))
     order by v.outlier_score desc
     limit greatest(1, least(coalesce(p_limit, 15), 50))
  ) t;
$fn$;

-- get_video: everything Scout knows about one post, by id or link.
create or replace function private.mcp_video(p_ref text)
returns jsonb
language sql
stable
set search_path = ''
as $fn$
  select jsonb_strip_nulls(jsonb_build_object(
           'id', v.id, 'url', v.url, 'creator', v.creator, 'caption', v.title, 'hashtags', v.hashtags,
           'posted_at', v.posted_at, 'duration_s', v.duration_s,
           'views', v.views, 'likes', v.likes, 'comments', v.comments, 'shares', v.shares, 'saves', v.saves,
           'outlier_score', v.outlier_score, 'creator_median_views', v.creator_median_views,
           'creator_followers', v.creator_followers, 'is_mine', v.is_mine, 'is_photo', v.is_photo,
           'sound', v.sound_title, 'original_sound', v.sound_original,
           'transcript_source', v.transcript_source, 'transcript', v.transcript,
           'hook', v.breakdown ->> 'hook', 'first_sentence', v.breakdown ->> 'first_sentence',
           'ending', v.breakdown ->> 'ending', 'words', v.breakdown -> 'words', 'wpm', v.breakdown -> 'wpm',
           'thumb_url', case when v.thumb_path is not null then
             'https://vqcumbutmfeyealildby.supabase.co/storage/v1/object/public/thumbnails/' || v.thumb_path end,
           'collected_at', v.collected_at,
           'flags', (select jsonb_object_agg(f.name, case when vf.value_text is not null then to_jsonb(vf.value_text)
                                                          else to_jsonb(vf.value_num) end)
                       from public.video_flags vf join public.flags f on f.id = vf.flag_id
                      where vf.video_id = v.id),
           'flag_reasons', (select jsonb_object_agg(f.name, vf.evidence)
                              from public.video_flags vf join public.flags f on f.id = vf.flag_id
                             where vf.video_id = v.id and vf.evidence is not null)))
    from public.videos v
   where v.id = coalesce(substring(p_ref from '/(?:video|photo)/([0-9]{8,})'),
                         substring(btrim(p_ref) from '^([0-9]{8,})$'));
$fn$;

-- scout_status: recent runs, the open queue, recent on-demand requests and GitHub's answers.
create or replace function private.mcp_status()
returns jsonb
language sql
stable
set search_path = ''
as $fn$
  select jsonb_build_object(
    'daily_run', '10:41 UTC (4:41am Austin in winter, 5:41am in summer)',
    'recent_runs', (
      select coalesce(jsonb_agg(to_jsonb(r) order by r.started_at desc), '[]'::jsonb)
        from (select id, trigger, status, started_at, finished_at,
                     stats -> 'collected' as collected, stats -> 'failed' as failed, stats -> 'gone' as gone,
                     stats -> 'minutes' as minutes, error
                from public.runs order by started_at desc limit 5) r),
    'open_queue', (
      select coalesce(jsonb_object_agg(q.kind || ' ' || q.status, q.n), '{}'::jsonb)
        from (select kind, status, count(*) as n from public.scrape_queue
               where status in ('pending', 'running') group by kind, status) q),
    'recent_requests', (
      select coalesce(jsonb_agg(to_jsonb(m) order by m.enqueued_at desc), '[]'::jsonb)
        from (select url, kind, status, last_error, enqueued_at, handled_at from public.scrape_queue
               where source = 'manual' order by enqueued_at desc limit 8) m),
    'recent_dispatches', (
      select coalesce(jsonb_agg(to_jsonb(d) order by d.requested_at desc), '[]'::jsonb)
        from (select x.requested_at, x.mode, x.source, r.status_code as github_status
                from private.dispatches x left join net._http_response r on r.id = x.request_id
               order by x.requested_at desc limit 5) d),
    'totals', public.scout_usage());
$fn$;

revoke all on function private.dispatch_scout(text, text), private.mcp_key_ok(text),
  private.mcp_collect(text, text, boolean), private.mcp_outliers(int, numeric, int, text),
  private.mcp_video(text), private.mcp_status()
  from public, anon, authenticated, service_role;
