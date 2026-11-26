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
