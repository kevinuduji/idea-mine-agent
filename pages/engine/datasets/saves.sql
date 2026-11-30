select v.id, v.url, v.creator, left(v.title, 160) as caption, left(v.breakdown ->> 'hook', 160) as hook,
       array_to_string(s.lists, ',') as lists, s.relevance, s.relevance_reason,
       v.hidden_at is not null as hidden, v.hidden_reason,
       v.collected_at is not null as collected, v.views::bigint as views, left(v.transcript, 4000) as transcript,
       round(v.outlier_score, 1)::float8 as outlier_score, v.is_photo,
       to_char(s.first_seen_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as saved_at,
       private.thumb_data_url(v.thumb_path) as thumb
  from public.my_saves s
  join public.videos v on v.id = s.video_id
 order by s.first_seen_at desc, v.id
 limit 120
