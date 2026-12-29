CREATE OR REPLACE FUNCTION public.iris_verify_evidence_ledger(p_scope_id text)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path = ''
AS $$
DECLARE v_entries bigint; v_invalid bigint; v_duplicates bigint; v_head text; v_genesis constant text := repeat('0',64);
BEGIN
  IF coalesce(p_scope_id,'')='' THEN RAISE EXCEPTION 'INVALID_LEDGER_SCOPE'; END IF;
  WITH ordered AS (
    SELECT row_number() OVER (ORDER BY id) AS rn, ts, event_type, prev_hash, entry_hash, payload,
           lag(entry_hash,1,v_genesis) OVER (ORDER BY id) AS expected_prev
    FROM public.iris_evidence_ledger WHERE scope_id=p_scope_id
  )
  SELECT count(*), min(rn) FILTER (WHERE prev_hash IS DISTINCT FROM expected_prev OR entry_hash IS DISTINCT FROM encode(extensions.digest(convert_to(public.iris_canonical_json(jsonb_build_object('ts',ts,'event_type',event_type,'prev_hash',prev_hash,'payload',payload)), 'UTF8'),'sha256'),'hex')),
    count(*) FILTER (WHERE jsonb_typeof(payload->'evidence_id')='string') - count(DISTINCT payload->>'evidence_id') FILTER (WHERE jsonb_typeof(payload->'evidence_id')='string'),
    coalesce((SELECT entry_hash FROM public.iris_evidence_ledger WHERE scope_id=p_scope_id ORDER BY id DESC LIMIT 1),v_genesis)
  INTO v_entries,v_invalid,v_duplicates,v_head FROM ordered;
  IF v_invalid IS NOT NULL THEN RAISE EXCEPTION 'LEDGER_CHAIN_INVALID_ROW_%',v_invalid; END IF;
  IF v_duplicates>0 THEN RAISE EXCEPTION 'LEDGER_DUPLICATE_EVIDENCE_ID'; END IF;
  RETURN jsonb_build_object('valid',true,'entries',v_entries,'head',v_head);
END;
$$;
REVOKE ALL ON FUNCTION public.iris_verify_evidence_ledger(text) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.iris_verify_evidence_ledger(text) TO service_role;