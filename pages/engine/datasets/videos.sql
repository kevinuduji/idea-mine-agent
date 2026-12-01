select v.id, v.creator, left(v.title, 140) as caption, left(v.breakdown ->> 'hook', 160) as hook,
       v.views::bigint as views, round(v.outlier_score, 1)::float8 as outlier_score,
       to_char(v.posted_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as posted_at,
       v.is_mine, v.is_photo, v.starred_at is not null as starred
  from public.videos v
 where v.collected_at is not null and v.hidden_at is null and (v.views >= 100000 or v.is_mine)
 order by v.posted_at desc nulls last, v.id
 limit 1000
