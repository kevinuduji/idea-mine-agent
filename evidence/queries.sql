-- Queries behind the numbers in the final-project slides. Run against the Supabase project
-- (vqcumbutmfeyealildby) on 2026-11-26 ~05:00 UTC; output in results-2026-11-26.json.

-- Q1. Decision 1: posting hour under method 1 (pooled across creators, analysis 1) vs method 2
--     (within each creator) on the same videos (analysis 2) and on the latest night (analysis 12).
select fs.analysis_id, f.name, fs.verdict, round(fs.effect, 2) as eff, round(fs.q_value, 3) as q,
       fs.n_creators, fs.evidence
  from public.flag_scores fs
  join public.flags f on f.id = fs.flag_id
 where f.name = 'post_hour_ct' and fs.analysis_id in (1, 2, 12)
 order by 1;

-- Q2. The nightly analyses: method version and how many videos, outliers and flops each one scored.
select id, to_char(run_at, 'MM-DD HH24:MI') as run_at_utc, method_version, n_videos, n_outliers, n_flops
  from public.analyses order by id;

-- Q3. Latest ranking for the flags on the slides.
select name, verdict, round(effect, 2) as effect, round(q_value, 3) as q, n_creators, evidence
  from public.flag_ranking
 where name in ('post_hour_ct', 'post_weekday_ct', 'hashtag_count');

-- Q4. Decision 2: where collected videos' transcripts came from.
select coalesce(transcript_source, 'none') as source, count(*)
  from public.videos where collected_at is not null group by 1;

-- Q5. Debugging story: Scout runs per day and what started them (push = manual, workflow_dispatch = pg_cron).
select to_char(started_at at time zone 'utc', 'MM-DD') as day, trigger, count(*)
  from public.runs where started_at >= '2026-11-18' group by 1, 2 order by 1, 2;

-- Q6. Limits slide: slideshows (photo posts) vs videos from tracked creators (Kevin's own posts left out).
select coalesce(is_photo, false) as slideshow, count(*) as videos, count(distinct creator) as creators
  from public.videos where not coalesce(is_mine, false) group by 1 order by 1;

-- Q7. Kevin's own posts.
select count(*) from public.videos where is_mine;

-- Q8. Content flags for the slides (run 2026-11-30): promised_payoff mixed across creators
--     (analysis 1, method 1, 84 videos) vs within each creator (analysis 17, method 2, 656 videos),
--     and teaches_repeatable_method on analysis 17. Output in results-2026-11-30.json.
select fs.analysis_id, a.n_videos, a.method_version, f.name, fs.verdict, round(fs.effect, 2) as eff,
       round(fs.q_value, 3) as q, fs.n_creators, fs.evidence
  from public.flag_scores fs
  join public.flags f on f.id = fs.flag_id
  join public.analyses a on a.id = fs.analysis_id
 where f.name in ('promised_payoff', 'teaches_repeatable_method') and fs.analysis_id in (1, 17)
 order by f.name, 1;

-- Q9. Decision 1 (outlier score vs raw views), run 2026-12-01: tracked creators' videos only (Kevin's own left out).
--     outlier_score = views / the creator's median views; outlier >= 2, flop < 1.
with v as (select * from public.videos
            where not coalesce(is_mine, false) and views is not null and outlier_score is not null)
select (select count(*) from v) as n_videos,
       (select count(distinct creator) from v) as n_creators,
       (select count(*) from v where outlier_score >= 2) as outliers_total,
       (select count(*) from v where outlier_score >= 2 and views < 100000) as outliers_under_100k_views,
       (select json_build_object('views', views, 'score', round(outlier_score::numeric, 2), 'median', creator_median_views)
          from v where outlier_score < 1 order by views desc limit 1) as biggest_flop,
       (select json_build_object('views', views, 'score', round(outlier_score::numeric, 2), 'median', creator_median_views)
          from v where outlier_score >= 5 order by views asc limit 1) as smallest_5x_outlier;
