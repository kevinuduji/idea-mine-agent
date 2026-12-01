-- Kevin's stars on videos in the Engine (Library viewer), so he can sort starred videos first.
alter table public.videos add column if not exists starred_at timestamptz;

create or replace function private.app_star_video(p_video text, p_starred boolean default true)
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
  update public.videos set starred_at = case when p_starred then coalesce(starred_at, now()) end where id = v_id;
  if not found then
    raise exception 'No video % in the Engine', v_id;
  end if;
  return jsonb_build_object('video_id', v_id, 'starred', p_starred);
end;
$fn$;
revoke all on function private.app_star_video(text, boolean) from public, anon, authenticated, service_role;
