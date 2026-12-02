select w.id, w.kind, w.value, w.format, round(w.weight, 2)::float8 as weight,
       s.effective_per_run::int as per_run, s.videos_found::int as found, s.liked::int as liked,
       s.disliked::int as disliked,
       to_char(w.last_scouted_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as last_scouted_at,
       to_char(w.added_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as added_at
  from public.watchlist w
  join public.watchlist_scores s on s.id = w.id
 where w.active
 order by case w.kind when 'creator' then 0 when 'hashtag' then 1 else 2 end, w.added_at desc
