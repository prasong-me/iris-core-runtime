-- Compatibility correction: keep job result JSON in result; keep error text in last_error.
create or replace function public.iris_finish_autonomous_job(
  p_job_id bigint,p_worker_id text,p_result jsonb default '{}'::jsonb,p_error text default null,p_duration_ms integer default 0
) returns public.iris_autonomous_jobs
language plpgsql security definer
set search_path = public, pg_temp
as $$
declare v_job public.iris_autonomous_jobs;
begin
  update public.iris_autonomous_jobs j
  set result=coalesce(p_result,'{}'::jsonb),
      duration_ms=greatest(0,coalesce(p_duration_ms,0)),
      locked_by=null,locked_at=null,
      last_error=case when p_error is null then null else left(p_error,2000) end,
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
