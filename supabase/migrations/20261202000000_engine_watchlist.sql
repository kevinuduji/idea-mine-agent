-- "Teach Scout what you like" on the Engine's Overview: add a creator, hashtag, keyword or single video, and
-- remove a seed, through app-actions (app key). Creators and hashtags reuse private.mcp_collect (normalizes the
-- handle or tag, adds it to the watchlist, queues it and starts a run); keywords are handled here.

create or replace function private.app_watch(p_kind text, p_value text)
returns jsonb
language plpgsql
set search_path = ''
as $fn$
declare
  v_value text;
  v_url text;
  v_queued int;
  v_recent int;
  v_started boolean := false;
  v_out jsonb;
begin
  if p_kind = 'video' then
    return private.mcp_collect('video', p_value, false);
  elsif p_kind in ('creator', 'hashtag') then
    v_out := private.mcp_collect(p_kind, p_value, true);
    update public.watchlist set notes = 'added from the Engine'
     where kind = p_kind and value = v_out ->> 'target' and notes = 'added from Claude (Scout MCP)'
       and added_at > now() - interval '1 minute';
    return v_out;
  elsif p_kind <> 'keyword' then
    raise exception 'kind must be creator, hashtag, keyword or video';
  end if;

  v_value := lower(regexp_replace(btrim(coalesce(p_value, '')), '\s+', ' ', 'g'));
  if length(v_value) < 2 or length(v_value) > 60 or v_value ~ '[<>"&]' then
    raise exception 'A keyword should be 2 to 60 characters, like "study routine"';
  end if;
  insert into public.watchlist (kind, value, notes)
  values ('keyword', v_value, 'added from the Engine')
  on conflict (kind, value) do update set active = true;

  v_url := 'https://www.tiktok.com/search/video?q=' || replace(v_value, ' ', '%20');
  v_queued := public.enqueue(array[v_url], 'search', 'manual', 10, false);
  select count(*) into v_recent from private.dispatches
   where source = 'mcp' and requested_at > now() - interval '1 hour';
  if v_queued > 0 and v_recent < 6 then
    perform private.dispatch_scout('queue', 'mcp');
    v_started := true;
  end if;
  return jsonb_build_object('kind', 'keyword', 'target', v_value, 'watching', true, 'queued', v_queued > 0,
                            'run_started', v_started);
end;
$fn$;

-- Stop watching a seed (kept, so its weight and history come back if it's added again).
create or replace function private.app_unwatch(p_id bigint)
returns jsonb
language plpgsql
set search_path = ''
as $fn$
begin
  update public.watchlist set active = false where id = p_id;
  if not found then
    raise exception 'No watchlist entry %', p_id;
  end if;
  return jsonb_build_object('id', p_id, 'watching', false);
end;
$fn$;

revoke all on function private.app_watch(text, text), private.app_unwatch(bigint)
  from public, anon, authenticated, service_role;
