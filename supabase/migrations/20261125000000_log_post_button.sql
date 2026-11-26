-- Log-a-post button: the web app logs Kevin's new posts itself, without going through Claude.
-- The page calls the log-post Edge Function with its own key (Vault secret app_log_post_key), separate from the
-- Claude connector's scout_mcp_key, so the key a browser holds can only log posts, not run every Scout tool.
-- The key is generated here and never printed: Kevin copies it from Supabase > Project Settings > Vault.

do $do$
begin
  if not exists (select 1 from vault.secrets where name = 'app_log_post_key') then
    perform vault.create_secret(encode(extensions.gen_random_bytes(32), 'hex'), 'app_log_post_key',
                                'Key the Idea Mine web app sends to the log-post Edge Function');
  end if;
end;
$do$;

create or replace function private.app_key_ok(p_key text)
returns boolean
language sql
stable
set search_path = ''
as $fn$
  select coalesce(length(p_key) >= 32, false) and exists (
    select 1 from vault.decrypted_secrets where name = 'app_log_post_key' and decrypted_secret = p_key);
$fn$;

revoke all on function private.app_key_ok(text) from public, anon, authenticated, service_role;
