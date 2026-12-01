-- Favorites sync: the Idea Mine Chrome extension reads Kevin's TikTok Favorites and Liked videos inside his own
-- logged-in browser and sends just the video ids here (through the app-actions Edge Function, app key auth).
-- Scout collects them like any other video, then a lenient relevance check hides only the obvious misses.
-- Hidden videos drop out of the Engine and Idea Mine; Kevin can hide or restore any video himself.

-- Hide a video everywhere (Engine lists, Idea Mine feed) without deleting its data.
alter table public.videos add column if not exists hidden_at timestamptz;
alter table public.videos add column if not exists hidden_reason text;

create table if not exists public.my_saves (
  video_id text primary key references public.videos(id) on delete cascade,
  lists text[] not null default '{}' check (lists <@ array['favorite', 'liked']),
  first_seen_at timestamptz not null default now(),
  last_seen_at timestamptz not null default now(),
  relevance text not null default 'unchecked' check (relevance in ('unchecked', 'keep', 'unrelated')),
  relevance_reason text,
  checked_at timestamptz
);
create index if not exists my_saves_unchecked on public.my_saves (first_seen_at) where relevance = 'unchecked';
alter table public.my_saves enable row level security;
revoke all on public.my_saves from anon, authenticated;

-- Import one batch from the extension. p_items: [{"id": "...", "author": "handle", "desc": "...", "photo": bool}]
create or replace function private.app_import_saves(p_list text, p_items jsonb)
returns jsonb
language plpgsql
set search_path = ''
as $fn$
declare
  v_rows int;
  v_new int;
  v_queued int := 0;
  v_urls text[];
  v_recent int;
  v_started boolean := false;
begin
  if p_list not in ('favorite', 'liked') then
    raise exception 'list must be favorite or liked';
  end if;
  if jsonb_typeof(p_items) <> 'array' or jsonb_array_length(p_items) > 500 then
    raise exception 'items must be an array of at most 500 videos';
  end if;

  drop table if exists _in;
  create temp table _in on commit drop as
  select distinct on (i->>'id')
         i->>'id' as id,
         lower(nullif(btrim(i->>'author'), '')) as author,
         left(i->>'desc', 2000) as title,
         coalesce((i->>'photo')::boolean, false) as photo
    from jsonb_array_elements(p_items) i
   where (i->>'id') ~ '^[0-9]{8,25}$' and coalesce(i->>'author', '') ~ '^[A-Za-z0-9._]{1,40}$';
  get diagnostics v_rows = row_count;

  -- Stub rows so the save can point at the video before Scout collects it.
  insert into public.videos (id, url, creator, title, is_photo)
  select id, 'https://www.tiktok.com/@' || author || case when photo then '/photo/' else '/video/' end || id,
         author, title, photo
    from _in
  on conflict (id) do nothing;

  select count(*) into v_new from _in where id not in (select video_id from public.my_saves);

  insert into public.my_saves (video_id, lists)
  select id, array[p_list] from _in
  on conflict (video_id) do update
    set lists = (select array_agg(distinct x) from unnest(public.my_saves.lists || excluded.lists) x),
        last_seen_at = now();

  select array_agg(v.url) into v_urls
    from _in join public.videos v on v.id = _in.id
   where v.collected_at is null;
  if v_urls is not null then
    v_queued := public.enqueue(v_urls, 'video', 'save:' || p_list, 7, true);
  end if;

  if v_queued > 0 then
    select count(*) into v_recent from private.dispatches
     where source = 'saves' and requested_at > now() - interval '1 hour';
    if v_recent < 3 then
      perform private.dispatch_scout('queue', 'saves');
      v_started := true;
    end if;
  end if;

  return jsonb_build_object('list', p_list, 'received', v_rows, 'new', v_new, 'queued', v_queued,
                            'run_started', v_started);
end;
$fn$;

-- Hide (or restore) one video everywhere. Used by the Remove buttons in the Engine and Idea Mine.
create or replace function private.app_hide_video(p_video text, p_hidden boolean default true)
returns jsonb
language plpgsql
set search_path = ''
as $fn$
declare
  v_id text := coalesce(substring(p_video from '/(?:video|photo)/([0-9]{8,})'),
                        substring(btrim(coalesce(p_video, '')) from '^([0-9]{8,25})$'));
begin
  if v_id is null then
    raise exception 'Not a TikTok video link or id: %', p_video;
  end if;
  update public.videos
     set hidden_at = case when p_hidden then now() end,
         hidden_reason = case when p_hidden then 'removed by Kevin' end
   where id = v_id;
  if not found then
    raise exception 'No video % in the Engine', v_id;
  end if;
  -- Restoring a video the filter hid counts as Kevin saying it is relevant.
  update public.my_saves set relevance = case when p_hidden then 'unrelated' else 'keep' end,
                             relevance_reason = case when p_hidden then 'removed by Kevin' else 'restored by Kevin' end,
                             checked_at = now()
   where video_id = v_id;
  return jsonb_build_object('video_id', v_id, 'hidden', p_hidden);
end;
$fn$;

revoke all on function private.app_import_saves(text, jsonb), private.app_hide_video(text, boolean)
  from public, anon, authenticated, service_role;
