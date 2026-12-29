CREATE OR REPLACE FUNCTION public.iris_read_verified_ledger_window(p_scope_id text, p_limit integer)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path = ''
AS $$
DECLARE v_verification jsonb; v_rows jsonb;
BEGIN
  IF coalesce(p_scope_id,'')='' OR p_limit IS NULL OR p_limit < 1 OR p_limit > 100 THEN
    RAISE EXCEPTION 'INVALID_LEDGER_WINDOW';
  END IF;
  v_verification := public.iris_verify_evidence_ledger(p_scope_id);
  SELECT coalesce(jsonb_agg(to_jsonb(r) ORDER BY r.id),'[]'::jsonb)
    INTO v_rows
    FROM (
      SELECT id,scope_id,ts,event_type,prev_hash,entry_hash,payload
      FROM public.iris_evidence_ledger
      WHERE scope_id=p_scope_id
      ORDER BY id DESC LIMIT p_limit
    ) r;
  RETURN jsonb_build_object('scope_id',p_scope_id,'verification',v_verification,'entries',v_rows,
    'returned_count',jsonb_array_length(v_rows),'complete',(v_verification->>'entries')::bigint <= p_limit);
END;
$$;
REVOKE ALL ON FUNCTION public.iris_read_verified_ledger_window(text,integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.iris_read_verified_ledger_window(text,integer) TO service_role;