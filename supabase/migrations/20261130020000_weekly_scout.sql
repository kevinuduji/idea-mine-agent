-- Scout collects once a week (Mondays 10:41 UTC = 4:41am Austin in winter) instead of every day.
-- Scholar (daily) and Post Mortem (hourly) keep their schedules; Scholar's daily writes keep the free project awake.
select cron.unschedule('scout-daily') where exists (select 1 from cron.job where jobname = 'scout-daily');
select cron.schedule('scout-weekly', '41 10 * * 1', $cmd$select private.dispatch_scout('run')$cmd$);

-- scout_status tells Claude when the run happens.
do $do$
declare def text := pg_get_functiondef('private.mcp_status()'::regprocedure);
begin
  def := replace(def, $s$'daily_run', '10:41 UTC (4:41am Austin in winter, 5:41am in summer)'$s$,
                      $s$'weekly_run', 'Mondays 10:41 UTC (4:41am Austin in winter, 5:41am in summer)'$s$);
  execute def;
end $do$;
