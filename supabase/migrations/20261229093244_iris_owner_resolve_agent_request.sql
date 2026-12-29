CREATE OR REPLACE FUNCTION public.iris_resolve_agent_request(p_scope_id text,p_request_id text)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path='' AS $$
DECLARE v_count bigint; v_invalid bigint; v_ids text[]; v_run text; v_proof jsonb; v_record jsonb; v_expected boolean; v_registered jsonb;
BEGIN
 IF coalesce(p_scope_id,'')='' OR coalesce(btrim(p_request_id),'')='' THEN RAISE EXCEPTION 'INVALID_AGENT_REQUEST_IDENTITY'; END IF;
 WITH matched AS (
   SELECT event_type,evidence_id,payload,
     CASE WHEN event_type='openai_agent_run_registered' THEN payload->>'run_evidence_id' ELSE payload->>'evidence_id' END AS run_id
   FROM public.iris_evidence_ledger
   WHERE scope_id=p_scope_id AND event_type IN ('openai_agent_run_registered','openai_agent_run_completed')
     AND payload->>'request_evidence_id'=p_request_id
 )
 SELECT count(DISTINCT run_id),count(*) FILTER (
   WHERE jsonb_typeof(payload->'request_evidence_id') IS DISTINCT FROM 'string'
    OR run_id IS NULL OR run_id !~ '^openai-run-[0-9a-f]{32}$'
    OR payload->>'evidence_id' IS DISTINCT FROM evidence_id
    OR (event_type='openai_agent_run_registered' AND (evidence_id IS DISTINCT FROM run_id||':registered'
         OR payload->>'status' IS DISTINCT FROM 'attempt_registered'))
    OR (event_type='openai_agent_run_completed' AND payload->>'status' IS DISTINCT FROM 'model_completed')
 ),ARRAY(SELECT DISTINCT m.run_id FROM matched m WHERE m.run_id IS NOT NULL ORDER BY m.run_id LIMIT 2)
 INTO v_count,v_invalid,v_ids FROM matched;
 IF v_invalid>0 THEN RAISE EXCEPTION 'AGENT_REQUEST_ASSOCIATION_CONFLICT'; END IF;
 FOREACH v_run IN ARRAY v_ids LOOP
   SELECT EXISTS(SELECT 1 FROM public.iris_evidence_ledger WHERE scope_id=p_scope_id
     AND evidence_id=v_run||':registered' AND event_type='openai_agent_run_registered'
     AND payload->>'request_evidence_id'=p_request_id) INTO v_expected;
   v_proof:=public.iris_read_result_event(p_scope_id,v_run||':registered','openai_agent_run_registered');
   v_record:=v_proof->'record';
   IF v_proof->>'integrity' IS DISTINCT FROM 'exact_event_hash_and_previous_link'
     OR (v_proof ? 'record') IS DISTINCT FROM true
     OR (v_expected AND (jsonb_typeof(v_record) IS DISTINCT FROM 'object'
       OR v_record->'payload'->>'request_evidence_id' IS DISTINCT FROM p_request_id))
     OR (NOT v_expected AND v_record IS DISTINCT FROM 'null'::jsonb) THEN
     RAISE EXCEPTION 'AGENT_REQUEST_ASSOCIATION_CONFLICT';
   END IF;
   v_registered:=v_record;
   SELECT EXISTS(SELECT 1 FROM public.iris_evidence_ledger WHERE scope_id=p_scope_id
     AND evidence_id=v_run AND event_type='openai_agent_run_completed'
     AND payload->>'request_evidence_id'=p_request_id) INTO v_expected;
   v_proof:=public.iris_read_result_event(p_scope_id,v_run,'openai_agent_run_completed');
   v_record:=v_proof->'record';
   IF v_proof->>'integrity' IS DISTINCT FROM 'exact_event_hash_and_previous_link'
     OR (v_proof ? 'record') IS DISTINCT FROM true
     OR (v_expected AND (jsonb_typeof(v_record) IS DISTINCT FROM 'object'
       OR v_record->'payload'->>'request_evidence_id' IS DISTINCT FROM p_request_id))
     OR (NOT v_expected AND v_record IS DISTINCT FROM 'null'::jsonb)
     OR (v_registered='null'::jsonb AND v_record='null'::jsonb) THEN
     RAISE EXCEPTION 'AGENT_REQUEST_ASSOCIATION_CONFLICT';
   END IF;
   IF jsonb_typeof(v_registered)='object' AND jsonb_typeof(v_record)='object'
      AND ((v_registered->>'id')::bigint >= (v_record->>'id')::bigint
        OR v_registered->'payload'->>'trace_id' IS DISTINCT FROM v_record->'payload'->>'trace_id'
        OR v_registered->'payload'->>'model' IS DISTINCT FROM v_record->'payload'->>'model') THEN
     RAISE EXCEPTION 'AGENT_REQUEST_ASSOCIATION_CONFLICT';
   END IF;
 END LOOP;
 RETURN jsonb_build_object('scope_id',p_scope_id,'request_id',p_request_id,'run_ids',to_jsonb(v_ids),
   'run_count',v_count,'integrity','exact_request_association_and_candidate_event_hash_links');
END; $$;
REVOKE ALL ON FUNCTION public.iris_resolve_agent_request(text,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.iris_resolve_agent_request(text,text) TO service_role;