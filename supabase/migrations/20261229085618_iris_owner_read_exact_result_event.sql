CREATE OR REPLACE FUNCTION public.iris_read_result_event(p_scope_id text,p_evidence_id text,p_event_type text)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path='' AS $$
DECLARE r record; v_prev text; v_hash text;
BEGIN
 IF coalesce(p_scope_id,'')='' OR coalesce(p_evidence_id,'')='' OR p_event_type IS NULL OR p_event_type NOT IN ('DISPATCH_STARTED','DISPATCH_FINISHED','openai_agent_run_registered','openai_agent_run_completed') THEN RAISE EXCEPTION 'INVALID_RESULT_EVENT_IDENTITY'; END IF;
 SELECT id,scope_id,evidence_id,ts,event_type,prev_hash,entry_hash,payload INTO r FROM public.iris_evidence_ledger WHERE scope_id=p_scope_id AND evidence_id=p_evidence_id;
 IF NOT FOUND THEN RETURN jsonb_build_object('integrity','exact_event_hash_and_previous_link','record',NULL); END IF;
 IF r.event_type IS DISTINCT FROM p_event_type OR r.payload->>'evidence_id' IS DISTINCT FROM p_evidence_id THEN RAISE EXCEPTION 'RESULT_EVENT_IDENTITY_CONFLICT'; END IF;
 SELECT entry_hash INTO v_prev FROM public.iris_evidence_ledger WHERE scope_id=p_scope_id AND id<r.id ORDER BY id DESC LIMIT 1;
 v_hash:=encode(extensions.digest(convert_to(public.iris_canonical_json(jsonb_build_object('ts',r.ts,'event_type',r.event_type,'prev_hash',r.prev_hash,'payload',r.payload)),'UTF8'),'sha256'),'hex');
 IF r.prev_hash IS DISTINCT FROM coalesce(v_prev,repeat('0',64)) OR r.entry_hash IS DISTINCT FROM v_hash THEN RAISE EXCEPTION 'RESULT_EVENT_INTEGRITY_INVALID'; END IF;
 RETURN jsonb_build_object('integrity','exact_event_hash_and_previous_link','record',jsonb_build_object('id',r.id,'scope_id',r.scope_id,'event_type',r.event_type,'entry_hash',r.entry_hash,'payload',r.payload));
END; $$;
REVOKE ALL ON FUNCTION public.iris_read_result_event(text,text,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.iris_read_result_event(text,text,text) TO service_role;