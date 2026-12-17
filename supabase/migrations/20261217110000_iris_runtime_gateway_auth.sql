create or replace function public.iris_validate_runtime_token(p_token text)
returns boolean
language sql
stable
security definer
set search_path = public, vault, pg_temp
as $$
  select coalesce(
    exists (
      select 1 from vault.decrypted_secrets
      where name = 'iris_runtime_gateway_token' and decrypted_secret = p_token
    ), false
  );
$$;
revoke all on function public.iris_validate_runtime_token(text) from public, anon, authenticated;
grant execute on function public.iris_validate_runtime_token(text) to service_role;
