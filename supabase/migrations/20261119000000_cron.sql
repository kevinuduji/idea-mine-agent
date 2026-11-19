-- Daily Scout trigger: Supabase pg_cron calls GitHub's workflow_dispatch API at 10:41 UTC.
-- GitHub's own `schedule:` trigger skipped its first slot (its cron is best effort), so the clock lives here.
-- The GitHub token (fine-grained, idea-mine-agent only, Actions read/write) is the Vault secret
-- `github_dispatch_token`, added by hand in Integrations > Vault. Nothing in this file holds it.

create extension if not exists pg_cron with schema pg_catalog;
grant usage on schema cron to postgres;
grant all privileges on all tables in schema cron to postgres;

create extension if not exists pg_net;

-- Not exposed through the Data API.
create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

-- Starts the Scout workflow. p_mode: run | dry-run | import | flags.
-- Returns the pg_net request id; GitHub's reply (204 = started) sits in net._http_response for 6 hours.
create or replace function private.dispatch_scout(p_mode text default 'run')
returns bigint
language plpgsql
set search_path = ''
as $fn$
declare
  v_token text;
begin
  if p_mode not in ('run', 'dry-run', 'import', 'flags') then
    raise exception 'unknown Scout mode: %', p_mode;
  end if;

  select regexp_replace(decrypted_secret, '\s', '', 'g') into v_token
  from vault.decrypted_secrets
  where name = 'github_dispatch_token';

  if coalesce(v_token, '') = '' then
    raise exception 'Vault secret github_dispatch_token is missing';
  end if;

  return net.http_post(
    url := 'https://api.github.com/repos/kevinuduji/idea-mine-agent/actions/workflows/scout.yml/dispatches',
    body := jsonb_build_object('ref', 'main', 'inputs', jsonb_build_object('mode', p_mode)),
    headers := jsonb_build_object(
      'Accept', 'application/vnd.github+json',
      'Authorization', 'Bearer ' || v_token,
      'Content-Type', 'application/json',
      'User-Agent', 'idea-mine-scout-cron',
      'X-GitHub-Api-Version', '2022-11-28'
    ),
    timeout_milliseconds := 15000
  );
end;
$fn$;

revoke all on function private.dispatch_scout(text) from public, anon, authenticated, service_role;

-- 10:41 UTC = 4:41am in Austin in winter (CST), 5:41am in summer (CDT).
-- Re-running cron.schedule with the same name updates the job instead of adding a second one.
select cron.schedule('scout-daily', '41 10 * * *', $cmd$select private.dispatch_scout('run')$cmd$);
