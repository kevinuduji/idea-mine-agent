-- Engine page video viewer: a dashboard page can only show data: images, so this
-- returns a video's cover from the public thumbnails bucket as a data URL.
create extension if not exists http with schema extensions;

create or replace function private.thumb_data_url(p_path text)
returns text
language plpgsql
volatile
set search_path = ''
as $$
declare
  r extensions.http_response;
  ct text;
begin
  if p_path is null or p_path !~ '^[A-Za-z0-9_./-]{1,200}$' or p_path like '%..%' then
    return null;
  end if;
  perform extensions.http_set_curlopt('CURLOPT_TIMEOUT_MS', '5000');
  r := extensions.http_get('https://vqcumbutmfeyealildby.supabase.co/storage/v1/object/public/thumbnails/' || p_path);
  if r.status <> 200 or r.content is null then
    return null;
  end if;
  ct := lower(split_part(coalesce(r.content_type, ''), ';', 1));
  if ct not in ('image/webp', 'image/jpeg', 'image/png') then
    ct := 'image/webp';
  end if;
  return 'data:' || ct || ';base64,'
      || translate(encode(extensions.text_to_bytea(r.content), 'base64'), E'\n', '');
exception when others then
  return null;
end;
$$;

revoke all on function private.thumb_data_url(text) from public;
