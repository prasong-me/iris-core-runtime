-- Prerequisites: create Vault secrets named iris_project_url,
-- iris_publishable_key, and iris_worker_token. Never store the worker token in Git.
-- This schedule is the production trigger; GitHub Actions no longer polls the queue.
select cron.schedule(
  'iris-autonomous-worker-every-five-minutes',
  '*/5 * * * *',
  $job$
    select net.http_post(
      url := (select decrypted_secret from vault.decrypted_secrets where name='iris_project_url') || '/functions/v1/iris-autonomous-worker',
      headers := jsonb_build_object(
        'Content-Type','application/json',
        'apikey',(select decrypted_secret from vault.decrypted_secrets where name='iris_publishable_key'),
        'x-iris-worker-token',(select decrypted_secret from vault.decrypted_secrets where name='iris_worker_token')
      ),
      body := jsonb_build_object('trigger','supabase_cron','requested_at',now()),
      timeout_milliseconds := 120000
    ) as request_id;
  $job$
);
