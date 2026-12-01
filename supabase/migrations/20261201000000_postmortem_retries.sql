-- Post Mortem checks get about a day of hourly tries (24) instead of 5. Five tries ran out in five hours when
-- TikTok's detail page wouldn't serve a slideshow, and the checks silently stopped. scout/postmortem.py now also
-- falls back to the profile-listing snapshot (video_metrics) when the detail page fails.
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
   where c.taken_at is null and c.due_at <= now() and c.attempts < 24 and p.status in ('waiting', 'tracking');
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
revoke all on function private.postmortem_tick() from public, anon, authenticated, service_role;
