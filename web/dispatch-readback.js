/* Project one existing owner-snapshot receipt; never execute or read raw output. */
(function(root) {
  "use strict";
  function project(snapshot, scopeId, evidenceId) {
    const result = (status, extra = {}) => ({status, scope_id: scopeId,
      evidence_id: evidenceId, evidence_source: "existing_owner_snapshot", ...extra});
    if (!evidenceId || !snapshot || snapshot.scope_id !== scopeId ||
        snapshot.ledger?.valid !== true || !Array.isArray(snapshot.entries))
      return result("OWNER_SNAPSHOT_UNAVAILABLE");
    const records = snapshot.entries;
    const count = snapshot.ledger.entries;
    const complete = snapshot.complete === true && Number.isInteger(count) &&
      snapshot.returned_count === records.length && count === records.length;
    const starts = records.filter(r => r?.payload?.evidence_id === evidenceId);
    const ends = records.filter(r => r?.payload?.evidence_id === evidenceId + ":result");
    if (starts.length > 1 || ends.length > 1 ||
        (starts.length === 1 && starts[0].event_type !== "DISPATCH_STARTED"))
      return result("EVIDENCE_ID_CONFLICT");
    if (!ends.length) {
      return result(starts.length ? "STARTED_RESULT_UNRESOLVED" :
        complete ? "NOT_RECORDED_IN_OWNER" : "OWNER_WINDOW_INCOMPLETE");
    }
    const end = ends[0], p = end.payload;
    if (end.event_type !== "DISPATCH_FINISHED" || p.correlation_id !== evidenceId ||
        (complete && !starts.length) ||
        (starts.length && records.indexOf(starts[0]) >= records.indexOf(end)) ||
        !((p.success === true && p.status === "succeeded") ||
          (p.success === false && p.status === "recovery_pending")))
      return result("EVIDENCE_ID_CONFLICT");
    // A result metadata record is not a delivery or authorization to retry.
    return result("RECORDED_DISPATCH_RESULT", {
      owner_reported_valid: true, owner_window_complete: complete,
      receipt_entry_hash: end.entry_hash,
      result: p, raw_output_retrieved: false});
  }
  root.IRISDispatchReadback = Object.freeze({project});
})(globalThis);
