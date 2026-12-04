select q.id, q.url, q.kind, q.status, q.last_error,
       to_char(q.enqueued_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as enqueued_at,
       extract(epoch from (coalesce(q.handled_at, now()) - q.enqueued_at))::int as wait_s,
       extract(epoch from (now() - q.enqueued_at))::int as age_s,
       (select ru.status from public.runs ru where ru.started_at >= q.enqueued_at - interval '10 minutes'
         order by ru.id desc limit 1) as run_status,
       v.id as video_id, v.creator, left(v.title, 120) as caption, v.views::bigint as views, v.is_photo,
       v.collected_at is not null as collected,
       case when v.collected_at is not null then private.thumb_data_url(v.thumb_path) end as thumb
  from public.scrape_queue q
  left join public.videos v on v.id = substring(q.url from '/(?:video|photo)/([0-9]{8,})')
 where q.priority >= 10 and q.enqueued_at > now() - interval '6 hours'
 order by q.enqueued_at desc, q.id desc
 limit 20
