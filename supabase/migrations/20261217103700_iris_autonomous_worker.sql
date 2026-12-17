-- IRIS Autonomous Worker foundation
-- Applied to IRIS-Continuity-Store on 2026-12-17 and read-back verified.
create extension if not exists pg_cron;
create extension if not exists pg_net with schema extensions;

alter table public.iris_autonomous_jobs
  add column if not exists result jsonb not null default '{}'::jsonb,
  add column if not exists last_run_at timestamptz,
  add column if not exists duration_ms integer;

create table if not exists public.iris_autonomous_runs (
  run_id uuid primary key default gen_random_uuid(),
  worker_id text not null,
  scope_id text not null,
  status text not null check (status in ('running','succeeded','recovery_pending','recovery_failed')),
  scheduled_at timestamptz not null default now(),
  started_at timestamptz not null default now(),
  finished_at timestamptz,
  processed integer not null default 0,
  details jsonb not null default '{}'::jsonb,
  error text
);
alter table public.iris_autonomous_runs enable row level security;

create or replace function public.iris_canonical_json(p_value jsonb)
returns text language plpgsql immutable strict
set search_path = public, pg_temp
as $$
declare v_type text := jsonb_typeof(p_value); v_result text;
begin
  if v_type = 'object' then
    select '{' || coalesce(string_agg(to_json(k)::text || ':' || public.iris_canonical_json(v), ',' order by k collate "C"), '') || '}'
      into v_result from jsonb_each(p_value) as e(k,v);
    return v_result;
  elsif v_type = 'array' then
    select '[' || coalesce(string_agg(public.iris_canonical_json(value), ',' order by ord), '') || ']'
      into v_result from jsonb_array_elements(p_value) with ordinality as a(value,ord);
    return v_result;
  elsif v_type = 'string' then
    return to_json(p_value #>> '{}')::text;
  else
    return p_value::text;
  end if;
end;
$$;

create or replace function public.iris_append_evidence(p_scope_id text,p_event_type text,p_payload jsonb)
returns jsonb language plpgsql security definer
set search_path = public, extensions, pg_temp
as $$
declare v_prev text; v_ts text; v_core jsonb; v_hash text; v_id text;
begin
  if coalesce(p_scope_id,'')='' or coalesce(p_event_type,'')='' or jsonb_typeof(p_payload)<>'object' then
    raise exception 'INVALID_EVIDENCE_INPUT';
  end if;
  v_id := p_payload->>'evidence_id';
  if coalesce(v_id,'')='' then raise exception 'EVIDENCE_ID_REQUIRED'; end if;
  perform pg_advisory_xact_lock(hashtext(p_scope_id));
  if exists(select 1 from public.iris_evidence_ledger where scope_id=p_scope_id and evidence_id=v_id) then
    return jsonb_build_object('duplicate',true,'evidence_id',v_id);
  end if;
  select entry_hash into v_prev from public.iris_evidence_ledger where scope_id=p_scope_id order by id desc limit 1;
  v_prev := coalesce(v_prev,repeat('0',64));
  v_ts := to_char(clock_timestamp() at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS"Z"');
  v_core := jsonb_build_object('ts',v_ts,'event_type',p_event_type,'prev_hash',v_prev,'payload',p_payload);
  v_hash := encode(digest(convert_to(public.iris_canonical_json(v_core),'UTF8'),'sha256'),'hex');
  insert into public.iris_evidence_ledger(scope_id,evidence_id,ts,event_type,prev_hash,entry_hash,payload)
  values(p_scope_id,v_id,v_ts,p_event_type,v_prev,v_hash,p_payload);
  return jsonb_build_object('duplicate',false,'ts',v_ts,'event_type',p_event_type,'prev_hash',v_prev,'payload',p_payload,'entry_hash',v_hash);
end;
$$;

create or replace function public.iris_claim_autonomous_job(p_scope_id text,p_worker_id text)
returns setof public.iris_autonomous_jobs language plpgsql security definer
set search_path = public, pg_temp
as $$
begin
  return query
  with candidate as (
    select id,status from public.iris_autonomous_jobs
    where scope_id=p_scope_id and status in ('queued','recovery_pending') and run_at<=now()
    order by run_at,id for update skip locked limit 1
  )
  update public.iris_autonomous_jobs j
  set status=case when c.status='recovery_pending' then 'recovering' else 'running' end,
      attempts=j.attempts+1,locked_by=p_worker_id,locked_at=now(),last_run_at=now()
  from candidate c where j.id=c.id returning j.*;
end;
$$;

create or replace function public.iris_finish_autonomous_job(
  p_job_id bigint,p_worker_id text,p_result jsonb default '{}'::jsonb,p_error text default null,p_duration_ms integer default 0
) returns public.iris_autonomous_jobs language plpgsql security definer
set search_path = public, pg_temp
as $$
declare v_job public.iris_autonomous_jobs;
begin
  update public.iris_autonomous_jobs j
  set result=coalesce(p_result,'{}'::jsonb),duration_ms=greatest(0,coalesce(p_duration_ms,0)),
      locked_by=null,locked_at=null,last_error=case when p_error is null then null else left(p_error,2000) end,
      status=case
        when p_error is null and coalesce(p_result->>'status','')<>'recovery_pending' then 'succeeded'
        when j.attempts<j.max_attempts then 'recovery_pending' else 'recovery_failed' end,
      run_at=case when (p_error is not null or p_result->>'status'='recovery_pending') and j.attempts<j.max_attempts
                  then now()+(least(j.attempts,5)*interval '30 seconds') else j.run_at end,
      finished_at=case when (p_error is null and coalesce(p_result->>'status','')<>'recovery_pending') or j.attempts>=j.max_attempts
                       then now() else null end
  where j.id=p_job_id and j.locked_by=p_worker_id returning j.* into v_job;
  if v_job.id is null then raise exception 'JOB_LEASE_LOST'; end if;
  return v_job;
end;
$$;

create or replace function public.iris_validate_worker_token(p_token text)
returns boolean language sql stable security definer
set search_path = vault, public, pg_temp
as $$
  select coalesce(exists(select 1 from vault.decrypted_secrets where name='iris_worker_token' and decrypted_secret=p_token),false);
$$;

revoke all on function public.iris_validate_worker_token(text) from public,anon,authenticated;
grant execute on function public.iris_validate_worker_token(text) to service_role;
revoke all on function public.iris_claim_autonomous_job(text,text) from public,anon,authenticated;
grant execute on function public.iris_claim_autonomous_job(text,text) to service_role;
revoke all on function public.iris_finish_autonomous_job(bigint,text,jsonb,text,integer) from public,anon,authenticated;
grant execute on function public.iris_finish_autonomous_job(bigint,text,jsonb,text,integer) to service_role;
revoke all on function public.iris_append_evidence(text,text,jsonb) from public,anon,authenticated;
grant execute on function public.iris_append_evidence(text,text,jsonb) to service_role;
grant select,insert,update on public.iris_autonomous_runs to service_role;
grant select,insert,update on public.iris_autonomous_jobs to service_role;
grant select,insert on public.iris_evidence_ledger to service_role;

select vault.create_secret(encode(gen_random_bytes(32),'hex'),'iris_worker_token','IRIS autonomous worker shared authentication token')
where not exists(select 1 from vault.secrets where name='iris_worker_token');
