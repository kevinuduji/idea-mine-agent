select p.id, p.video_id, p.url, left(v.title, 140) as caption, p.status, p.note,
       to_char(p.posted_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as posted_at,
       max(c.views) filter (where c.checkpoint = 'start')::bigint as views_start,
       max(c.views) filter (where c.checkpoint = '24h')::bigint as views_24h,
       max(c.views) filter (where c.checkpoint = '72h')::bigint as views_72h,
       (max(c.followers) filter (where c.checkpoint = '72h') - max(c.followers) filter (where c.checkpoint = 'start'))::int
         as followers_gained_72h,
       round((p.report -> '72h' ->> 'vs_your_median')::numeric, 2)::float8 as vs_median_72h,
       round((p.report -> '24h' ->> 'vs_your_median')::numeric, 2)::float8 as vs_median_24h,
       coalesce(p.report -> '72h' ->> 'summary', p.report -> '24h' ->> 'summary') as latest_result,
       to_char(min(c.due_at) filter (where c.taken_at is null) at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as next_check_at,
       (array_agg(c.checkpoint order by c.due_at) filter (where c.taken_at is null))[1] as next_check
  from public.my_posts p
  left join public.videos v on v.id = p.video_id
  left join public.post_checks c on c.post_id = p.id
 group by p.id, v.title
 order by p.logged_at desc
 limit 20
