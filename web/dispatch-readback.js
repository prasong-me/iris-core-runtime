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
  // GitHub artifact is a delivery copy: local checks establish shape only,
  // not current owner authority or verification. Resume still resolves owner.
  function importActionsReceipt(text) {
    const fail = () => { throw new Error("IRIS_ACTIONS_RECEIPT_INVALID"); };
    if (typeof text !== "string" || text.length > 16384) fail();
    let x;
    try { x = JSON.parse(text); } catch { fail(); }
    const keys = (obj, expected) => obj && typeof obj === "object" &&
      !Array.isArray(obj) && Object.keys(obj).length === expected.length &&
      expected.every(k => Object.hasOwn(obj,k));
    const hex = (v,n) => typeof v === "string" && v.length === n && /^[a-f0-9]+$/.test(v);
    const fields = ["receipt","action_sha256","workflow_status","action_status","independent_verifier",
      "valid","count","head","execution","run_url","commit","job"];
    if (!keys(x,fields) || !keys(x.receipt,["scope_id","work_id","sequence","entry_hash"])) fail();
    const r=x.receipt;
    if (r.scope_id !== "github-actions-runtime" || typeof r.work_id !== "string" ||
        !/^gha-[1-9][0-9]{0,19}$/.test(r.work_id) || !Number.isSafeInteger(r.sequence) ||
        r.sequence < 1 || !hex(r.entry_hash,64) || !hex(x.action_sha256,64) ||
        !Number.isSafeInteger(x.count) || x.count < r.sequence || !hex(x.head,64) ||
        (r.sequence === x.count && r.entry_hash !== x.head) || !hex(x.commit,40) ||
        x.valid !== true || x.action_status !== "SUCCESS" || x.job !== "owner-readback" ||
        x.execution !== "RESUMED_OWNER_RECORD_NO_REEXECUTION" ||
        !["EXECUTED_UNVERIFIED","COMPLETED_VERIFIED"].includes(x.workflow_status) ||
        typeof x.independent_verifier !== "string" || !/^[A-Z][A-Z0-9_]{0,63}$/.test(x.independent_verifier) ||
        typeof x.run_url !== "string" ||
        !/^https:\/\/github\.com\/prasong-me\/iris-core-runtime\/actions\/runs\/[1-9][0-9]{0,19}$/.test(x.run_url)) fail();
    return x;
  }
  root.IRISDispatchReadback = Object.freeze({project, importActionsReceipt});
})(globalThis);
