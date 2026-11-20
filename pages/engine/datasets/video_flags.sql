select vf.video_id, f.name as flag, f.layer,
       case
         when f.value_type = 'bool' then case when vf.value_num = 1 or vf.value_text = 'true' then 'yes' else 'no' end
         when f.value_type = 'number' and f.name = 'post_weekday_ct' then
           (array['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'])[(vf.value_num::int % 7) + 1]
         when f.value_type = 'number' and f.name = 'post_hour_ct' then
           to_char(make_time(vf.value_num::int % 24, 0, 0), 'FMHH12 AM') || ' Central'
         when f.value_type = 'number' then
           trim_scale(vf.value_num)::text
             || case when f.name like '%\_pct' then '%'
                     when f.name like 'seconds\_%' or f.name = 'duration_s' then 's' else '' end
         else replace(vf.value_text, '_', ' ')
       end as value,
       vf.evidence
  from public.video_flags vf
  join public.flags f on f.id = vf.flag_id
 where vf.video_id = '{{video}}'
 order by case f.layer when 'idea' then 1 when 'script' then 2 when 'packaging' then 3 else 4 end, f.name
