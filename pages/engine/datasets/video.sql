select v.id, v.url, v.creator, c.nickname as creator_name,
       coalesce(v.creator_followers, c.followers)::bigint as followers,
       v.title as caption,
       coalesce((select string_agg('#' || ltrim(h, '#'), ' ') from unnest(v.hashtags) h), '') as hashtags,
       case when v.sound_original then 'Original sound' else v.sound_title end as sound,
       to_char(v.posted_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as posted_at,
       round(v.duration_s)::int as duration_s, v.is_photo, v.is_mine,
       v.views::bigint as views, v.likes::bigint as likes, v.comments::bigint as comments,
       v.shares::bigint as shares, v.saves::bigint as saves,
       round(v.outlier_score, 1)::float8 as outlier_score, v.creator_median_views::bigint as creator_median,
       v.breakdown ->> 'hook' as hook, (v.breakdown ->> 'hook_seconds')::float8 as hook_seconds,
       v.breakdown ->> 'ending' as ending,
       round((v.breakdown ->> 'words')::numeric)::int as words, round((v.breakdown ->> 'wpm')::numeric)::int as wpm,
       v.transcript, coalesce(v.no_speech, false) as no_speech,
       private.thumb_data_url(v.thumb_path) as thumb
  from public.videos v
  left join public.creators c on c.handle = v.creator
 where v.id = '{{video}}'
