-- M3, parts 2 and 3: flags Claude proposes, and the Scholar's expert claims.

-- Proposed flags (by the Analyst comparing outliers with flops, or by the Scholar turning a claim into a test)
-- carry their own labeling instructions; flags.py labels videos with them.
alter table public.flags add column if not exists instructions text;   -- how to label one video
alter table public.flags add column if not exists options text[];       -- category flags: the allowed values
alter table public.flags add column if not exists rationale text;       -- why it was proposed
alter table public.flags add column if not exists examples jsonb;       -- the videos or claims behind it
alter table public.flags drop constraint if exists flags_proposed_by_check;
alter table public.flags add constraint flags_proposed_by_check check (proposed_by in ('kevin', 'analyst', 'scholar'));

-- Settled outliers and flops still missing a value for any of these flags. Only creators with both an outlier and
-- a flop count (the Analyst compares within creators), and each creator's outliers and flops take turns, strongest
-- first, so every batch adds comparable pairs.
create or replace function public.videos_needing_flags(p_flag_ids bigint[], p_limit int default 48)
returns setof text
language sql
stable
set search_path = ''
as $fn$
  with pool as (
    select v.id, v.creator, v.outlier_score >= 2 as is_outlier, abs(ln(v.outlier_score)) as strength
      from public.videos v
     where v.transcript is not null and not coalesce(v.no_speech, false) and not v.is_mine
       and v.outlier_score > 0 and v.posted_at <= now() - interval '3 days'
       and (v.outlier_score >= 2 or v.outlier_score < 1)
       and exists (select 1 from unnest(p_flag_ids) f(id)
                    where not exists (select 1 from public.video_flags vf where vf.video_id = v.id and vf.flag_id = f.id))
  ), comparable as (
    select creator from pool group by creator having bool_or(is_outlier) and bool_or(not is_outlier)
  )
  select r.id
    from (select p.id, p.creator, p.is_outlier,
                 row_number() over (partition by p.creator, p.is_outlier order by p.strength desc) as rn
            from pool p join comparable c on c.creator = p.creator) r
   order by r.rn, r.creator, r.is_outlier desc
   limit greatest(p_limit, 0);
$fn$;

-- Scholar ----------------------------------------------------------------------------------------------------

create table if not exists public.scholar_sources (
  id bigint generated always as identity primary key,
  name text not null,
  expert text not null,                         -- kallaway | hormozi | adrian_per | ali_abdaal
  kind text not null check (kind in ('podcast', 'podcast_search', 'rss', 'sitemap')),
  url text not null unique,                     -- feed or sitemap URL; for podcast_search, the search term
  title_filter text,                            -- case-insensitive regex an item's title must match (null = all)
  active boolean not null default true,
  notes text,
  added_at timestamptz not null default now()
);

create table if not exists public.scholar_items (
  id bigint generated always as identity primary key,
  source_id bigint not null references public.scholar_sources (id) on delete cascade,
  expert text not null,
  url text not null unique,                     -- episode or post page
  audio_url text,
  title text,
  published_at timestamptz,
  status text not null default 'new' check (status in ('new', 'done', 'skipped', 'failed')),
  note text,                                    -- why it was skipped or failed
  transcript text,
  words int,
  claims_found int,
  discovered_at timestamptz not null default now(),
  processed_at timestamptz
);
create index if not exists scholar_items_next on public.scholar_items (status, published_at desc);

create table if not exists public.claims (
  id bigint generated always as identity primary key,
  text text not null,                           -- one checkable sentence
  layer text check (layer in ('idea', 'script', 'packaging', 'editing', 'delivery', 'strategy')),
  testable boolean not null default true,       -- false: needs visuals, audio or data Scout doesn't collect
  flag_id bigint references public.flags (id) on delete set null,
  flag_value text,                              -- category flags: the value the claim is about
  direction smallint check (direction in (-1, 1)),  -- +1: more / true / more common in outliers
  status text not null default 'untested'
    check (status in ('untested', 'supported', 'contradicted', 'no_difference', 'not_testable')),
  confidence numeric not null default 0.3,      -- expert claims start low until the data tests them
  evidence text,
  sources_count int not null default 1,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.claim_sources (
  claim_id bigint not null references public.claims (id) on delete cascade,
  item_id bigint not null references public.scholar_items (id) on delete cascade,
  quote text,
  said_at_s numeric,
  primary key (claim_id, item_id)
);

alter table public.scholar_sources enable row level security;
alter table public.scholar_items enable row level security;
alter table public.claims enable row level security;
alter table public.claim_sources enable row level security;

revoke all on public.scholar_sources, public.scholar_items, public.claims, public.claim_sources from anon, authenticated;
grant all on public.scholar_sources, public.scholar_items, public.claims, public.claim_sources to service_role;
grant all on all sequences in schema public to service_role;
revoke execute on function public.videos_needing_flags(bigint[], int) from public, anon, authenticated;
grant execute on function public.videos_needing_flags(bigint[], int) to service_role;

-- Where the Scholar reads. YouTube captions and audio are blocked on GitHub's runners ("Sign in to confirm you're
-- not a bot"; see probe/probe_youtube.py), so it uses podcast audio and newsletters instead.
insert into public.scholar_sources (name, expert, kind, url, title_filter, notes) values
  ('The Game with Alex Hormozi', 'hormozi', 'podcast', 'https://rss2.flightcast.com/zz5nwp81tktx53wb8fw6qq7j.xml',
   '(content|hook|viral|views|audience|social|post|youtube|tiktok|instagram|short|video|brand|attention|creator|follower|market|\bads?\b|\bleads?\b)',
   'Only episodes whose titles are about content, attention or marketing'),
  ('Deep Dive with Ali Abdaal', 'ali_abdaal', 'podcast', 'https://feeds.transistor.fm/deep-dive-with-ali-abdaal',
   '(content|hook|viral|views|audience|social|post|youtube|tiktok|instagram|short|video|brand|attention|creator|follower|market|writ|story)',
   'Only episodes whose titles are about content or creating'),
  ('Ali Abdaal newsletter', 'ali_abdaal', 'rss', 'https://aliabdaal.com/newsletter/feed/',
   '(content|hook|viral|views|audience|social|post|youtube|tiktok|instagram|short|video|brand|attention|creator|follower|market|writ|story)',
   null),
  ('Kallaway as a podcast guest', 'kallaway', 'podcast_search', 'Kallaway', null,
   'Episodes that name him in the title or description; his own YouTube is blocked on GitHub runners'),
  ('Adrian Per newsletter', 'adrian_per', 'sitemap', 'https://omgadrian.beehiiv.com/sitemap.xml', null, null),
  ('Adrian Per as a podcast guest', 'adrian_per', 'podcast_search', 'Adrian Per', null,
   'Episodes that name him in the title or description')
on conflict (url) do nothing;

-- Dispatching any workflow (the Scholar has its own); dispatch_scout stays the Scout shortcut.
create or replace function private.dispatch_workflow(p_workflow text, p_inputs jsonb default '{}'::jsonb,
                                                     p_source text default 'cron')
returns bigint
language plpgsql
set search_path = ''
as $fn$
declare
  v_token text;
  v_id bigint;
begin
  if p_workflow not in ('scout.yml', 'scholar.yml') then
    raise exception 'unknown workflow: %', p_workflow;
  end if;

  select regexp_replace(decrypted_secret, '\s', '', 'g') into v_token
  from vault.decrypted_secrets
  where name = 'github_dispatch_token';

  if coalesce(v_token, '') = '' then
    raise exception 'Vault secret github_dispatch_token is missing';
  end if;

  v_id := net.http_post(
    url := 'https://api.github.com/repos/kevinuduji/idea-mine-agent/actions/workflows/' || p_workflow || '/dispatches',
    body := jsonb_build_object('ref', 'main', 'inputs', coalesce(p_inputs, '{}'::jsonb)),
    headers := jsonb_build_object(
      'Accept', 'application/vnd.github+json',
      'Authorization', 'Bearer ' || v_token,
      'Content-Type', 'application/json',
      'User-Agent', 'idea-mine-scout-cron',
      'X-GitHub-Api-Version', '2022-11-28'
    ),
    timeout_milliseconds := 15000
  );
  insert into private.dispatches (mode, source, request_id)
  values (coalesce(p_inputs ->> 'mode', replace(p_workflow, '.yml', '')), p_source, v_id);
  return v_id;
end;
$fn$;

create or replace function private.dispatch_scout(p_mode text default 'run', p_source text default 'cron')
returns bigint
language plpgsql
set search_path = ''
as $fn$
begin
  if p_mode not in ('run', 'queue', 'dry-run', 'import', 'flags', 'analyze') then
    raise exception 'unknown Scout mode: %', p_mode;
  end if;
  return private.dispatch_workflow('scout.yml', jsonb_build_object('mode', p_mode), p_source);
end;
$fn$;

revoke all on function private.dispatch_workflow(text, jsonb, text) from public, anon, authenticated, service_role;

-- 11:21 UTC: 40 minutes after Scout, every day.
select cron.schedule('scholar-daily', '21 11 * * *', $cmd$select private.dispatch_workflow('scholar.yml', '{}'::jsonb, 'cron')$cmd$);

-- get_claims (Scout MCP)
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
      'not enough data) or not_testable (needs visuals, audio or account data). Confidence starts at 0.3.',
    'counts', (select coalesce(jsonb_object_agg(s.status, s.n), '{}'::jsonb)
                 from (select status, count(*) as n from public.claims group by status) s),
    'claims', coalesce((
      select jsonb_agg(to_jsonb(c) - 'ord' order by c.ord, c.confidence desc, c.sources_count desc)
        from (select cl.id, cl.text, cl.layer, cl.status, cl.confidence, cl.evidence, f.name as flag, cl.flag_value,
                     cl.direction, cl.sources_count,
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

revoke all on function private.mcp_claims(text, text, int) from public, anon, authenticated, service_role;
