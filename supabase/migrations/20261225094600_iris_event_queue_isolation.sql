-- Candidate migration only. Do not apply without authorized deployment and live acceptance.
-- Existing Edge worker supports only news_collect and ledger_verify. Keep event jobs
-- in the existing queue, but let the Python event worker claim them, not the Edge worker.
create or replace function public.iris_claim_autonomous_job(p_scope_id text,p_worker_id text)
returns setof public.iris_autonomous_jobs language plpgsql security definer
set search_path = public, pg_temp
as $$
begin
  -- iris_event_queue_isolation_v1
  return query
  with candidate as (
    select id,status from public.iris_autonomous_jobs
    where scope_id=p_scope_id and job_type in ('news_collect','ledger_verify')
      and status in ('queued','recovery_pending') and run_at<=now()
    order by run_at,id for update skip locked limit 1
  )
  update public.iris_autonomous_jobs j
  set status=case when c.status='recovery_pending' then 'recovering' else 'running' end,
      attempts=j.attempts+1,locked_by=p_worker_id,locked_at=now(),last_run_at=now()
  from candidate c where j.id=c.id returning j.*;
end;
$$;
revoke all on function public.iris_claim_autonomous_job(text,text) from public,anon,authenticated;
grant execute on function public.iris_claim_autonomous_job(text,text) to service_role;
