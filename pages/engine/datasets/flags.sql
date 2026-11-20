select r.name as flag, r.layer, r.method, f.proposed_by, r.status, r.verdict,
       round(r.effect, 2)::float8 as effect, round(r.q_value, 3)::float8 as q,
       r.n_outliers::int as outliers, r.n_flops::int as flops, r.n_creators::int as creators,
       r.evidence, f.mine_verdict as for_you_verdict, f.mine_evidence as for_you, r.definition
  from public.flag_ranking r
  join public.flags f on f.name = r.name
 order by case r.verdict when 'signal' then 0 when 'weak' then 1 when 'noise' then 2 else 3 end,
          abs(r.effect) desc nulls last, r.name
