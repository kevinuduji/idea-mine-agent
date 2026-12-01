select v.id, v.url, v.creator, left(v.title, 160) as caption, v.views::bigint as views,
       round(v.outlier_score, 1)::float8 as outlier_score, v.creator_median_views::bigint as creator_median,
       to_char(v.posted_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as posted_at,
       left(v.breakdown ->> 'hook', 160) as hook,
       (select vf.value_text from public.video_flags vf join public.flags f on f.id = vf.flag_id
         where vf.video_id = v.id and f.name = 'hook_type') as hook_type,
       private.thumb_data_url(v.thumb_path) as thumb
  from public.videos v
 where v.collected_at is not null and v.hidden_at is null and not v.is_mine and v.outlier_score >= 2 and v.views >= 100000
   and v.posted_at >= now() - interval '60 days'
 order by v.outlier_score desc
 limit 24
