-- Outliers first: the daily run queues uncollected posts that beat their creator's median (listed, so they have
-- views and an outlier score, but no transcript or flags yet) ahead of the newest posts. Highest score first.
-- A post that's already pending keeps its row and gets the higher priority. Posts that failed for good
-- (deleted, private) are skipped.
create or replace function public.enqueue_outliers(p_min_score numeric default 2, p_limit int default 25,
                                                   p_priority int default 5)
returns int
language plpgsql
set search_path = ''
as $fn$
declare
  n int;
begin
  insert into public.scrape_queue (url, kind, source, priority)
  select p.url, 'video', 'outlier', p_priority
    from (select v.url
            from public.videos v
           where v.collected_at is null
             and v.outlier_score >= p_min_score
             and not exists (select 1 from public.scrape_queue f where f.url = v.url and f.status = 'failed')
           order by v.outlier_score desc
           limit greatest(p_limit, 0)) p
  on conflict (url) where status in ('pending', 'running')
  do update set priority = greatest(public.scrape_queue.priority, excluded.priority);
  get diagnostics n = row_count;
  return n;
end;
$fn$;

revoke execute on function public.enqueue_outliers(numeric, int, int) from public, anon, authenticated;
grant execute on function public.enqueue_outliers(numeric, int, int) to service_role;
