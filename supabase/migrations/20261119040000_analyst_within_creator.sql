-- Analyst method 2: outliers are compared with flops inside each creator. Method 1 pooled every creator together and
-- mostly picked up creator habits (its first "signal" was morning posts, which came from five creators who always post
-- in the morning). Status history only counts nights scored with the same method.

alter table public.analyses add column if not exists method_version int not null default 1;
alter table public.analyses alter column method_version set default 2;
alter table public.flag_scores add column if not exists n_creators int;   -- creators where the flag could be compared

create or replace view public.flag_ranking with (security_invoker = true) as
select a.id as analysis_id, a.run_at, f.name, f.layer, f.method, f.status, s.verdict, s.effect, s.q_value,
       s.n, s.n_outliers, s.n_flops, s.outlier_value, s.flop_value, s.evidence, s.detail, f.definition,
       f.status_reason, f.status_changed_at, s.n_creators, a.method_version
  from public.flag_scores s
  join public.flags f on f.id = s.flag_id
  join public.analyses a on a.id = s.analysis_id
 where s.analysis_id = (select max(id) from public.analyses);

create or replace function private.mcp_flag_ranking(p_all boolean default false)
returns jsonb
language sql
stable
set search_path = ''
as $fn$
  select jsonb_build_object(
    'analysis', (select jsonb_build_object('run_at', a.run_at, 'videos', a.n_videos, 'outliers', a.n_outliers,
                                           'flops', a.n_flops, 'method_version', a.method_version, 'summary', a.summary)
                   from public.analyses a order by a.id desc limit 1),
    'how_to_read',
      'Outliers got 2x or more their creator''s median views; flops got less than the median. Each creator''s outliers '
      'are compared with that same creator''s flops, so creator habits can''t pass as signals. effect runs from -1 to 1: '
      'positive means higher or more common in outliers. q is the p-value corrected for testing many flags. '
      'signal = q < 0.10, |effect| >= 0.20 and 4+ creators. A flag becomes core after a signal on 3 of the last 5 '
      'nights, and retired after showing no difference on 3 of 5.',
    'flags', coalesce((
      select jsonb_agg(jsonb_strip_nulls(jsonb_build_object(
               'flag', r.name, 'layer', r.layer, 'method', r.method, 'status', r.status, 'verdict', r.verdict,
               'effect', round(r.effect, 2), 'q', round(r.q_value, 3), 'outliers', r.n_outliers, 'flops', r.n_flops,
               'creators', r.n_creators, 'evidence', r.evidence, 'status_reason', r.status_reason))
             order by case r.verdict when 'signal' then 0 when 'weak' then 1 when 'noise' then 2 else 3 end,
                      abs(r.effect) desc nulls last)
        from public.flag_ranking r
       where p_all or r.verdict <> 'too_few'), '[]'::jsonb));
$fn$;

revoke all on function private.mcp_flag_ranking(boolean) from public, anon, authenticated, service_role;
