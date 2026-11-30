-- Keyword seeds go through TikTok search (scrape_queue kind 'search'), and Kevin rates videos through Scout MCP.

alter table public.scrape_queue drop constraint if exists scrape_queue_kind_check;
alter table public.scrape_queue add constraint scrape_queue_kind_check
  check (kind in ('profile', 'hashtag', 'search', 'video'));

create or replace function public.enqueue_watchlist()
returns int language plpgsql set search_path = '' as $$
declare n int;
begin
  insert into public.scrape_queue (url, kind, source)
  select case w.kind
           when 'creator' then 'https://www.tiktok.com/@' || w.value
           when 'hashtag' then 'https://www.tiktok.com/tag/' || w.value
           else 'https://www.tiktok.com/search/video?q=' || replace(w.value, ' ', '%20') end,
         case w.kind when 'creator' then 'profile' when 'hashtag' then 'hashtag' else 'search' end,
         'cron'
    from public.watchlist w
   where w.active
  on conflict do nothing;
  get diagnostics n = row_count;
  return n;
end $$;

-- Keep the scoring helpers off the public API (Scout uses the secret key; the dashboard reads through engine-data).
revoke all on function public.refresh_watchlist_weights() from public, anon, authenticated;
revoke all on public.watchlist_scores from anon, authenticated;
revoke all on public.video_ratings from anon, authenticated;

-- Scout MCP: rate a collected video (+1 like, -1 dislike, 0 clears the rating).
create or replace function private.mcp_rate_video(p_video text, p_rating int, p_note text default null)
returns jsonb language plpgsql set search_path = '' as $fn$
declare
  v_id text := coalesce(substring(p_video from '/(?:video|photo)/([0-9]{8,})'),
                        substring(btrim(coalesce(p_video, '')) from '^([0-9]{8,})$'));
  v_seed public.watchlist;
begin
  if v_id is null then
    raise exception 'Not a TikTok video link or id: %', p_video;
  end if;
  if not exists (select 1 from public.videos v where v.id = v_id) then
    raise exception 'Scout does not have video % yet. Call collect_video first.', v_id;
  end if;
  if p_rating = 0 then
    delete from public.video_ratings where video_id = v_id;
  elsif p_rating in (-1, 1) then
    insert into public.video_ratings (video_id, rating, note)
    values (v_id, p_rating, nullif(btrim(coalesce(p_note, '')), ''))
    on conflict (video_id) do update set rating = excluded.rating, note = coalesce(excluded.note, public.video_ratings.note),
                                         rated_at = now();
  else
    raise exception 'rating must be 1 (like), -1 (dislike) or 0 (clear)';
  end if;
  perform public.refresh_watchlist_weights();
  select w.* into v_seed from public.watchlist w join public.videos v on v.found_via = w.id where v.id = v_id;
  return jsonb_build_object(
    'video_id', v_id, 'rating', p_rating,
    'seed', case when v_seed.id is null then null
                 else jsonb_build_object('kind', v_seed.kind, 'value', v_seed.value, 'weight', v_seed.weight,
                                         'per_run', greatest(1, round(v_seed.max_per_run * v_seed.weight))) end,
    'note', case when v_seed.id is null then 'Rated. This video was not found through a watchlist seed, so no weight changed.'
                 else 'Rated. The seed that found it now has the weight shown.' end);
end $fn$;

revoke all on function private.mcp_rate_video(text, int, text) from public, anon, authenticated, service_role;
