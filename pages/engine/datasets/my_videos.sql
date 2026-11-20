select v.id, v.url, left(v.title, 90) as caption,
       to_char(v.posted_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as posted_at,
       v.views::bigint as views, round(v.outlier_score, 2)::float8 as vs_median,
       (v.posted_at <= now() - interval '3 days') as settled,
       exists (select 1 from public.my_posts p where p.video_id = v.id) as tracked
  from public.videos v
 where v.is_mine
 order by v.posted_at
