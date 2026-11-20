select i.id, case i.expert when 'hormozi' then 'Alex Hormozi' when 'ali_abdaal' then 'Ali Abdaal'
                           when 'adrian_per' then 'Adrian Per' when 'kallaway' then 'Kallaway' else i.expert end as expert,
       left(i.title, 120) as title, i.url, i.status, i.words::int as words, i.claims_found::int as claims_found,
       to_char(i.processed_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as read_at
  from public.scholar_items i
 where i.status in ('done', 'failed')
 order by i.processed_at desc
 limit 12
