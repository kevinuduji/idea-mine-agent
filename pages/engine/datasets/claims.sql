select c.id, c.text as claim, c.layer, c.status,
       round(coalesce(c.market_confidence, c.confidence), 2)::float8 as market_confidence,
       round(c.confidence, 2)::float8 as confidence,
       c.mine_verdict as for_you_verdict, c.mine_evidence as for_you, c.evidence as market_evidence,
       f.name as flag, c.flag_value, c.sources_count::int as sources,
       (select string_agg(distinct case i.expert when 'hormozi' then 'Alex Hormozi' when 'ali_abdaal' then 'Ali Abdaal'
                                                 when 'adrian_per' then 'Adrian Per' when 'kallaway' then 'Kallaway'
                                                 else i.expert end, ', ')
          from public.claim_sources cs join public.scholar_items i on i.id = cs.item_id where cs.claim_id = c.id) as experts,
       (select cs.quote from public.claim_sources cs where cs.claim_id = c.id order by cs.item_id limit 1) as quote,
       (select i.title from public.claim_sources cs join public.scholar_items i on i.id = cs.item_id
         where cs.claim_id = c.id order by cs.item_id limit 1) as source_title,
       (select i.url from public.claim_sources cs join public.scholar_items i on i.id = cs.item_id
         where cs.claim_id = c.id order by cs.item_id limit 1) as source_url
  from public.claims c
  left join public.flags f on f.id = c.flag_id
 order by case c.status when 'supported' then 0 when 'contradicted' then 1 when 'no_difference' then 2
                        when 'untested' then 3 else 4 end,
          c.confidence desc, c.id
