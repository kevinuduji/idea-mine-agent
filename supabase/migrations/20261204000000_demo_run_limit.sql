-- On-demand Scout runs: raise the cap from 6 to 20 an hour, so adding several videos in a row (a live demo)
-- doesn't leave the later ones waiting for the next weekly run. Each run is a short GitHub Actions job on a
-- public repo, so the extra runs cost nothing. Only the number changes in each function.
do $mig$
declare
  f regprocedure;
  d text;
begin
  foreach f in array array['private.mcp_collect(text,text,boolean)'::regprocedure,
                           'private.app_watch(text,text)'::regprocedure] loop
    d := pg_get_functiondef(f);
    d := replace(replace(d, 'v_recent < 6', 'v_recent < 20'), 'The limit of 6 on-demand runs', 'The limit of 20 on-demand runs');
    execute d;
  end loop;
end
$mig$;
