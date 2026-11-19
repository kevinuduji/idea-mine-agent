-- log_my_post: when Scout already has the post (it usually does, from Kevin's profile listing), schedule the 24h
-- and 72h checks from when it went up right away and say those times, instead of "about 24 hours from now".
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
  v_posted timestamptz;
  v_when jsonb;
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
  -- When Scout already has the post, the 24h and 72h checks are scheduled from when it went up right away.
  select v.posted_at into v_posted from public.videos v where v.id = v_id;
  insert into public.post_checks (post_id, checkpoint, due_at)
  values (v_post.id, 'start', now()), (v_post.id, '24h', v_posted + interval '24 hours'),
         (v_post.id, '72h', v_posted + interval '72 hours');
  if v_posted is not null then
    update public.my_posts set posted_at = v_posted where id = v_post.id;
  end if;
  select jsonb_object_agg(x.cp, case
           when x.due is null then 'about ' || to_char((now() + x.h) at time zone 'America/Chicago', 'Dy FMHH12:MI AM') ||
                                   ' Central (' || x.cp || ' after it went up)'
           when x.due <= now() then 'now, in this run (the post is already more than ' || x.cp || ' old)'
           else to_char(x.due at time zone 'America/Chicago', 'Dy FMHH12:MI AM') || ' Central (' || x.cp ||
                ' after it went up)' end)
    into v_when
    from (values ('24h', v_posted + interval '24 hours', interval '24 hours'),
                 ('72h', v_posted + interval '72 hours', interval '72 hours')) as x(cp, due, h);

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
      '24h', v_when ->> '24h',
      '72h', (v_when ->> '72h') || '; this one updates claim and flag confidence'),
    'run_started', v_started,
    'next', case when v_started
                 then 'Scout is collecting it now (transcript and flags, about 3 to 10 minutes). get_my_posts shows the checks and reports.'
                 else 'Queued; the limit of 6 on-demand runs an hour is reached, so it goes with the next run.' end);
end;
$fn$;

revoke all on function private.mcp_log_post(text, text) from public, anon, authenticated, service_role;
