-- Recover stale worker leases and preserve retry exhaustion evidence.
create or replace function public.iris_recover_expired_jobs(p_lease_minutes integer default 10)
returns jsonb language plpgsql security definer
set search_path = public, pg_temp
as $$
declare v_jobs integer := 0; v_runs integer := 0;
begin
  update public.iris_autonomous_jobs
  set status=case when attempts < max_attempts then 'recovery_pending' else 'recovery_failed' end,
      locked_by=null, locked_at=null,
      last_error=coalesce(last_error,'WORKER_LEASE_EXPIRED'),
      run_at=now(),
      finished_at=case when attempts >= max_attempts then now() else null end
  where status in ('running','recovering')
    and locked_at < now() - make_interval(mins => greatest(1,least(p_lease_minutes,1440)));
  get diagnostics v_jobs = row_count;
  update public.iris_autonomous_runs
  set status='recovery_pending',finished_at=now(),
      error=coalesce(error,'WORKER_RUN_LEASE_EXPIRED')
  where status='running'
    and started_at < now() - make_interval(mins => greatest(1,least(p_lease_minutes,1440)));
  get diagnostics v_runs = row_count;
  return jsonb_build_object('jobs_recovered',v_jobs,'runs_recovered',v_runs,'lease_minutes',p_lease_minutes);
end;
$$;
revoke all on function public.iris_recover_expired_jobs(integer) from public,anon,authenticated;
grant execute on function public.iris_recover_expired_jobs(integer) to service_role;

create or replace function public.iris_finish_autonomous_job(
  p_job_id bigint,p_worker_id text,p_result jsonb default '{}'::jsonb,p_error text default null,p_duration_ms integer default 0
) returns public.iris_autonomous_jobs language plpgsql security definer
set search_path = public, pg_temp
as $$
declare v_job public.iris_autonomous_jobs;
begin
  update public.iris_autonomous_jobs j
  set result=coalesce(p_result,'{}'::jsonb),duration_ms=greatest(0,coalesce(p_duration_ms,0)),
      locked_by=null,locked_at=null,
      last_error=case when p_error is not null then left(p_error,2000)
        when p_result->>'status'='recovery_pending' then left(coalesce(p_result->'errors'::text,'RECOVERY_REQUIRED'),2000)
        else null end,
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
