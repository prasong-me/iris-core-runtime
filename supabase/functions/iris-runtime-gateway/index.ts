import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "npm:@supabase/supabase-js@2";
import { createRemoteJWKSet, jwtVerify } from "npm:jose@6.3.1";

const admin = createClient(
  Deno.env.get("SUPABASE_URL")!,
  Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!,
  { auth: { persistSession: false, autoRefreshToken: false } },
);
const GENESIS = "0".repeat(64);

function stable(value: unknown): string {
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  if (Array.isArray(value)) return "[" + value.map(stable).join(",") + "]";
  const obj = value as Record<string, unknown>;
  return "{" + Object.keys(obj).sort().map((key) => JSON.stringify(key) + ":" + stable(obj[key])).join(",") + "}";
}
async function sha256(value: string): Promise<string> {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
function json(data: unknown, status = 200) {
  return Response.json(data, { status, headers: { "Cache-Control": "no-store" } });
}
async function verifyLedger(scope: string, limit: number) {
  // One database-owner snapshot: canonical full-chain verification and a
  // bounded recent window, without transferring the whole ledger to Edge.
  const { data, error } = await admin.rpc("iris_read_verified_ledger_window", {
    p_scope_id: scope, p_limit: limit,
  });
  if (error) throw error;
  const verification = data?.verification;
  const rows = data?.entries;
  if (data?.scope_id !== scope || verification?.valid !== true
      || !Number.isSafeInteger(verification.entries) || verification.entries < 0
      || typeof verification.head !== "string" || !/^[0-9a-f]{64}$/.test(verification.head)
      || !Array.isArray(rows) || rows.length !== Math.min(verification.entries, limit)
      || data.returned_count !== rows.length || data.complete !== (verification.entries <= limit)) {
    throw new Error("LEDGER_OWNER_WINDOW_INVALID");
  }
  let previous = null;
  for (const row of rows) {
    if (row?.scope_id !== scope || !Number.isSafeInteger(row.id) || row.id <= 0
        || typeof row.entry_hash !== "string" || !/^[0-9a-f]{64}$/.test(row.entry_hash)
        || typeof row.prev_hash !== "string" || !/^[0-9a-f]{64}$/.test(row.prev_hash)
        || (previous && (row.id <= previous.id || row.prev_hash !== previous.entry_hash))) {
      throw new Error("LEDGER_OWNER_SCOPE_OR_ORDER_INVALID");
    }
    previous = row;
  }
  if ((previous?.entry_hash ?? GENESIS) !== verification.head
      || (data.complete && rows.length && rows[0].prev_hash !== GENESIS)) {
    throw new Error("LEDGER_OWNER_HEAD_MISMATCH");
  }
  return {
    scope_id: scope,
    verification: { valid: true, entries: verification.entries, head: verification.head },
    entries: rows,
    returned_count: rows.length,
    complete: data.complete,
  };
}

// Existing server-only runtime credential is the only caller of this private
// object route. Object bytes never enter the evidence ledger or public state.
const RESULT_BUCKET = "iris-runtime-results";
const RESULT_INTEGRITY = "exact_event_hash_and_previous_link";
// The existing Free project has an inherited 50 MB global maximum. The
// Storage service still enforces its live size, MIME and quota settings.
const RESULT_FREE_PROJECT_FILE_LIMIT = 50 * 1024 * 1024;
class ResultOwnerError extends Error {
  readonly status: number;
  constructor(message: string, status=409) { super(message); this.status=status; }
}
type ResultIdentity = {kind: "dispatch" | "agent", identity: string, request_id?: string};
function resultIdentity(body: any): ResultIdentity {
  if (!body || !["dispatch","agent"].includes(body.kind) ||
      typeof body.identity !== "string" || !body.identity.trim()) throw new ResultOwnerError("RESULT_IDENTITY_REQUIRED",400);
  if (body.kind === "agent") {
    if (!/^openai-run-[0-9a-f]{32}$/.test(body.identity) ||
        typeof body.request_id !== "string" || !body.request_id.trim()) throw new ResultOwnerError("RESULT_AGENT_IDENTITY_INVALID",400);
    return {kind:"agent",identity:body.identity,request_id:body.request_id};
  }
  if (body.request_id !== undefined && body.request_id !== null) throw new ResultOwnerError("RESULT_DISPATCH_IDENTITY_INVALID",400);
  return {kind:"dispatch",identity:body.identity};
}
async function resultEvent(scope: string, evidenceId: string, eventType: string) {
  const {data,error}=await admin.rpc("iris_read_result_event",{p_scope_id:scope,p_evidence_id:evidenceId,p_event_type:eventType});
  if (error || data?.integrity !== RESULT_INTEGRITY || !Object.hasOwn(data,"record")) throw new ResultOwnerError("RESULT_EVENT_UNVERIFIED");
  const row=data.record;
  if (row!==null && (!Number.isSafeInteger(row?.id) || row.id<1 || row.scope_id!==scope ||
      row.event_type!==eventType || row.payload?.evidence_id!==evidenceId ||
      !/^[0-9a-f]{64}$/.test(row.entry_hash??""))) throw new ResultOwnerError("RESULT_EVENT_IDENTITY_CONFLICT");
  return row;
}
async function resultEventPair(scope: string, id: ResultIdentity) {
  const startId=id.kind==="agent"?id.identity+":registered":id.identity;
  const finishId=id.kind==="agent"?id.identity:id.identity+":result";
  const startType=id.kind==="agent"?"openai_agent_run_registered":"DISPATCH_STARTED";
  const finishType=id.kind==="agent"?"openai_agent_run_completed":"DISPATCH_FINISHED";
  const [start,finish]=await Promise.all([resultEvent(scope,startId,startType),resultEvent(scope,finishId,finishType)]);
  if (id.kind==="agent") {
    if ((start && (start.payload.run_evidence_id!==id.identity || start.payload.request_evidence_id!==id.request_id ||
                    start.payload.status!=="attempt_registered")) ||
        (finish && (finish.payload.request_evidence_id!==id.request_id || finish.payload.status!=="model_completed")) ||
        (start && finish && (start.id>=finish.id || start.payload.trace_id!==finish.payload.trace_id || start.payload.model!==finish.payload.model)))
      throw new ResultOwnerError("RESULT_EVENT_IDENTITY_CONFLICT");
  } else if (finish && (!start || start.id>=finish.id || finish.payload.correlation_id!==id.identity ||
      !((finish.payload.success===true && finish.payload.status==="succeeded") ||
        (finish.payload.success===false && finish.payload.status==="recovery_pending")))) throw new ResultOwnerError("RESULT_EVENT_IDENTITY_CONFLICT");
  return {start,finish};
}
function resultProof() { return {valid:true,integrity:RESULT_INTEGRITY,full_chain_verified:false}; }
async function resultObject(scope: string,id: ResultIdentity) {
  return scope+"/"+id.kind+"/"+await sha256(id.identity);
}
async function resultBucketLimit() {
  const {data,error}=await admin.storage.getBucket(RESULT_BUCKET);
  if (error || !data || data.id!==RESULT_BUCKET || data.public!==false)
    throw new ResultOwnerError("RESULT_BUCKET_OWNER_UNBOUND",503);
  const configured=data.file_size_limit ?? RESULT_FREE_PROJECT_FILE_LIMIT;
  if(!Number.isSafeInteger(configured) || configured<=0) throw new ResultOwnerError("RESULT_BUCKET_OWNER_UNBOUND",503);
  return Math.min(configured,RESULT_FREE_PROJECT_FILE_LIMIT);
}
function resultBytes(value: unknown, limit: number) {
  if (typeof value!=="string" || value.length>Math.ceil(limit/3)*4 ||
      value.length%4!==0 || !/^[A-Za-z0-9+/]*={0,2}$/.test(value))
    throw new ResultOwnerError("RESULT_BYTES_INVALID_OR_LIMIT",400);
  let decoded: string;
  try { decoded=atob(value); } catch { throw new ResultOwnerError("RESULT_BYTES_INVALID",400); }
  if (decoded.length>limit || btoa(decoded)!==value) throw new ResultOwnerError("RESULT_BYTES_INVALID_OR_LIMIT",400);
  return Uint8Array.from(decoded,c=>c.charCodeAt(0));
}
async function resultDigest(bytes: Uint8Array) {
  const hashed=await crypto.subtle.digest("SHA-256",bytes);
  return [...new Uint8Array(hashed)].map(b=>b.toString(16).padStart(2,"0")).join("");
}
function encodeResultBytes(data: Uint8Array) {
  let out="";
  for(let offset=0;offset<data.length;offset+=32768) out+=String.fromCharCode(...data.subarray(offset,offset+32768));
  return btoa(out);
}
async function loadResultBytes(name: string, limit: number) {
  const {data,error}=await admin.storage.from(RESULT_BUCKET).download(name);
  if(error || !data) throw new ResultOwnerError("RESULT_BYTES_UNAVAILABLE",503);
  if(data.size>limit) throw new ResultOwnerError("RESULT_BYTES_LIMIT",413);
  return new Uint8Array(await data.arrayBuffer());
}
function resultArtifact(name: string) {return {kind:"scoped_supabase_object",name};}
function completionResultMetadata(id: ResultIdentity,finish: any,name: string) {
  if(!finish) throw new ResultOwnerError("RESULT_COMPLETION_NOT_RECORDED");
  const p=finish.payload;
  let artifact: any, encoding: any, bytes: any, hash: any;
  if (id.kind==="dispatch") {
    if(p.success!==true || p.output_retention?.status!=="RETAINED_REMOTE") throw new ResultOwnerError("RESULT_OUTPUT_NOT_RETAINED");
    ({artifact,encoding,bytes,sha256:hash}=p.output_retention);
  } else {
    if(p.output_retention_status!=="RETAINED_REMOTE") throw new ResultOwnerError("RESULT_OUTPUT_NOT_RETAINED");
    artifact=p.output_artifact; encoding="utf8-text"; bytes=p.output_bytes; hash=p.output_sha256;
  }
  if(stable(artifact)!==stable(resultArtifact(name)) || !["utf8-text","json-value"].includes(encoding) ||
     !Number.isSafeInteger(bytes) || bytes<0 || !/^[0-9a-f]{64}$/.test(hash??""))
    throw new ResultOwnerError("RESULT_OUTPUT_ASSOCIATION_INVALID");
  return {artifact,encoding,bytes,sha256:hash};
}
const REQUEST_ASSOCIATION_INTEGRITY = "exact_request_association_and_candidate_event_hash_links";
async function resolveAgentRequest(scope: string, body: any) {
  if(body.kind!=="agent" || typeof body.request_id!=="string" || !body.request_id.trim()
      || body.identity!==undefined) throw new ResultOwnerError("RESULT_AGENT_REQUEST_IDENTITY_INVALID",400);
  const {data,error}=await admin.rpc("iris_resolve_agent_request",{
    p_scope_id:scope,p_request_id:body.request_id,
  });
  if(error || data?.scope_id!==scope || data.request_id!==body.request_id
      || data.integrity!==REQUEST_ASSOCIATION_INTEGRITY
      || !Number.isSafeInteger(data.run_count) || data.run_count<0
      || !Array.isArray(data.run_ids) || data.run_ids.length!==Math.min(data.run_count,2)
      || new Set(data.run_ids).size!==data.run_ids.length
      || data.run_ids.some((id:unknown)=>typeof id!=="string" || !/^openai-run-[0-9a-f]{32}$/.test(id)))
    throw new ResultOwnerError("AGENT_REQUEST_ASSOCIATION_UNVERIFIED");
  return json({scope_id:scope,kind:"agent",request_id:body.request_id,
    run_ids:data.run_ids,run_count:data.run_count,run_ids_complete:data.run_count===data.run_ids.length,
    verification:{valid:true,integrity:REQUEST_ASSOCIATION_INTEGRITY,full_chain_verified:false}});
}
async function handleResultOwner(req: Request,scope: string) {
  let body: any;
  try {body=await req.json();} catch {throw new ResultOwnerError("RESULT_BODY_REQUIRED",400);}
  if(!body || typeof body!=="object" || Array.isArray(body)) throw new ResultOwnerError("RESULT_BODY_REQUIRED",400);
  if(body.scope_id!==undefined && body.scope_id!==scope) throw new ResultOwnerError("RESULT_SCOPE_MISMATCH",403);
  const operation=body.operation;
  if(operation==="resolve_agent_request") return resolveAgentRequest(scope,body);
  const id=resultIdentity(body);
  if(!["evidence","retain","recover"].includes(operation)) throw new ResultOwnerError("RESULT_OPERATION_INVALID",400);
  const {start,finish}=await resultEventPair(scope,id);
  const owner={scope_id:scope,...id,verification:resultProof()};
  if(operation==="evidence") return json({...owner,records:[start,finish].filter(Boolean)});
  // A stored object is not proof of a completed run. No reads for orphaned
  // bytes, and no writes without the exact pre-execution owner event.
  if(!start) throw new ResultOwnerError("RESULT_START_NOT_RECORDED");
  const name=await resultObject(scope,id);
  const limit=await resultBucketLimit();
  if(operation==="retain") {
    if(!["utf8-text","json-value"].includes(body.encoding) || (id.kind==="agent" && body.encoding!=="utf8-text"))
      throw new ResultOwnerError("RESULT_ENCODING_INVALID",400);
    const bytes=resultBytes(body.content_b64,limit), hash=await resultDigest(bytes);
    try { const text=new TextDecoder("utf-8",{fatal:true}).decode(bytes); if(body.encoding==="json-value") JSON.parse(text); }
    catch { throw new ResultOwnerError("RESULT_ENCODING_INVALID",400); }
    const metadata={artifact:resultArtifact(name),encoding:body.encoding,bytes:bytes.length,sha256:hash};
    if(finish) {
      // A completed owner record cannot be retroactively given another output.
      if(stable(completionResultMetadata(id,finish,name))!==stable(metadata)) throw new ResultOwnerError("RESULT_OUTPUT_CONFLICT");
    } else {
      // Even when upload returns an error (including duplicate or response loss),
      // the only success criterion is an exact read-back of the fixed object.
      try { await admin.storage.from(RESULT_BUCKET).upload(name,new Blob([bytes],{type:"application/octet-stream"}),{upsert:false,contentType:"application/octet-stream"}); }
      catch { /* Exact object read-back below decides retention, never overwrite. */ }
    }
    const retained=await loadResultBytes(name,limit);
    if(retained.length!==bytes.length || retained.some((b,i)=>b!==bytes[i]))
      throw new ResultOwnerError("RESULT_OUTPUT_CONFLICT");
    return json({...owner,status:"RETAINED_REMOTE",...metadata});
  }
  const metadata=completionResultMetadata(id,finish,name);
  if(metadata.bytes>limit) throw new ResultOwnerError("RESULT_BYTES_LIMIT",413);
  const retained=await loadResultBytes(name,limit);
  if(retained.length!==metadata.bytes || await resultDigest(retained)!==metadata.sha256) throw new ResultOwnerError("RESULT_OUTPUT_CONFLICT");
  return json({...owner,status:"RECOVERED_EXISTING_OUTPUT",...metadata,content_b64:encodeResultBytes(retained)});
}

// Separate, short-lived identity for the existing GitHub-hosted compute path.
// No Vault token is shared with Actions. The legacy runtime token policy is unchanged.
const ACTIONS_ISSUER = "https://token.actions.githubusercontent.com";
const ACTIONS_AUDIENCE = "iris-runtime-gateway:github-actions:1492983992";
const ACTIONS_SCOPE = "github-actions-runtime";
const ACTIONS_WORKFLOW = "prasong-me/iris-core-runtime/.github/workflows/autonomous-worker.yml@refs/heads/main";
const actionsKeys = createRemoteJWKSet(new URL(ACTIONS_ISSUER + "/.well-known/jwks"));

function actionsClaimsAllowed(claims: Record<string, any>) {
  return claims.aud === ACTIONS_AUDIENCE &&
    claims.repository === "prasong-me/iris-core-runtime" &&
    claims.repository_id === "1492983992" && claims.repository_owner_id === "331343162" &&
    claims.actor_id === "331343162" && claims.ref === "refs/heads/main" &&
    claims.workflow_ref === ACTIONS_WORKFLOW && claims.runner_environment === "github-hosted" &&
    ["push", "workflow_dispatch"].includes(claims.event_name) &&
    typeof claims.run_id === "string" && /^[1-9][0-9]*$/.test(claims.run_id) &&
    typeof claims.sha === "string" && /^[0-9a-f]{40}$/.test(claims.sha);
}

function actionsRouteAllowed(method: string, resource: string, scope: string) {
  return scope === ACTIONS_SCOPE && (
    (resource === "ledger" && method === "GET") ||
    (resource === "ck-checkpoints" && ["GET", "POST"].includes(method))
  );
}

function actionsCheckpointAllowed(checkpoint: Record<string, any>, runId: string) {
  return checkpoint.scope_id === ACTIONS_SCOPE &&
    checkpoint.work_id === "gha-" + runId &&
    ["iris_state", "resume_reconstruct"].includes(checkpoint.action_result?.tool_name) &&
    checkpoint.target === "iris-tool:" + checkpoint.action_result.tool_name;
}

async function authenticateActions(oidc: string) {
  try {
    const { payload } = await jwtVerify(oidc, actionsKeys, {
      issuer: ACTIONS_ISSUER, audience: ACTIONS_AUDIENCE, algorithms: ["RS256"],
      requiredClaims: ["sub", "exp", "iat", "nbf"],
    });
    return actionsClaimsAllowed(payload) ? payload : null;
  } catch {
    return null;
  }
}

Deno.serve(async (req: Request) => {
  if (req.method !== "GET" && req.method !== "POST") return json({ error: "method_not_allowed" }, 405);
  const token = req.headers.get("x-iris-runtime-token") ?? "";
  const oidc = req.headers.get("x-iris-actions-oidc") ?? "";
  if (token && oidc) return json({ error: "ambiguous_auth" }, 400);
  if (!token && !oidc) return json({ error: "runtime_auth_required" }, 401);
  let actionsIdentity: Record<string, any> | null = null;
  if (oidc) {
    actionsIdentity = await authenticateActions(oidc);
    if (!actionsIdentity) return json({ error: "actions_auth_failed" }, 403);
  } else {
    const { data: authorized, error: authError } = await admin.rpc("iris_validate_runtime_token", { p_token: token });
    if (authError || authorized !== true) return json({ error: "runtime_auth_failed" }, 403);
  }

  const url = new URL(req.url);
  const parts = url.pathname.split("/").filter(Boolean);
  const gatewayIndex = parts.lastIndexOf("iris-runtime-gateway");
  const resource = parts[gatewayIndex + 1] ?? "";
  const scope = decodeURIComponent(parts[gatewayIndex + 2] ?? "");
  if (!scope || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/.test(scope) || scope.includes("..")) {
    return json({ error: "invalid_scope" }, 400);
  }

  if (actionsIdentity && (!actionsRouteAllowed(req.method, resource, scope) || parts.length !== gatewayIndex + 3)) {
    return json({ error: "actions_scope_or_route_denied" }, 403);
  }

  try {
    if (resource === "runtime-results") {
      if(actionsIdentity || !token) return json({error:"result_runtime_credential_required"},403);
      if(req.method!=="POST" || parts.length!==gatewayIndex+3) return json({error:"result_route_not_found"},404);
      return await handleResultOwner(req,scope);
    }
    if (resource === "health" && req.method === "GET") {
      const { error } = await admin.from("iris_evidence_ledger").select("id", { head: true, count: "exact" }).limit(1);
      if (error) throw error;
      return json({ status: "ok", database: "connected", service: "iris-runtime-gateway" });
    }

    if (resource === "ledger" && req.method === "POST") {
      const body = await req.json();
      if (typeof body.event_type !== "string" || !body.event_type || !body.payload || typeof body.payload !== "object" || Array.isArray(body.payload)) {
        return json({ error: "event_type_and_object_payload_required" }, 400);
      }
      const { data, error } = await admin.rpc("iris_append_evidence", {
        p_scope_id: scope, p_event_type: body.event_type, p_payload: body.payload,
      });
      if (error) throw error;
      return json(data);
    }

    if (resource === "ledger" && req.method === "GET") {
      const limit = Math.max(1, Math.min(Math.trunc(Number(url.searchParams.get("limit") ?? 20) || 20), 100));
      return json(await verifyLedger(scope, limit));
    }

    if (resource === "ck-checkpoints" && req.method === "POST") {
      const body = await req.json();
      if (!body.checkpoint || typeof body.checkpoint !== "object" || Array.isArray(body.checkpoint)) {
        return json({ error: "checkpoint_object_required" }, 400);
      }
      if (actionsIdentity) {
        if (!actionsCheckpointAllowed(body.checkpoint, actionsIdentity.run_id)) {
          return json({ error: "actions_checkpoint_identity_denied" }, 403);
        }
        // A retry must reconcile against the owner before attempting an append.
        // The main workflow serializes this scope; no duplicate on sequential retry.
        const { data: prior, error: priorError } = await admin.rpc("ck_verify_checkpoints", { p_scope_id: scope });
        if (priorError || prior?.scope_id !== scope || prior?.verification?.valid !== true || !Array.isArray(prior.records)) {
          throw new Error("CK_CHECKPOINT_VERIFICATION_FAILED");
        }
        const matching = prior.records.filter((row: any) => row.checkpoint?.work_id === body.checkpoint.work_id);
        if (matching.length) {
          if (matching.length === 1 && stable(matching[0].checkpoint) === stable(body.checkpoint)) return json(matching[0]);
          return json({ error: "actions_checkpoint_conflict" }, 409);
        }
      }
      const { data, error } = await admin.rpc("ck_append_checkpoint", {
        p_scope_id: scope, p_checkpoint: body.checkpoint,
      });
      if (error) throw error;
      return json(data);
    }

    if (resource === "ck-checkpoints" && req.method === "GET") {
      const { data, error } = await admin.rpc("ck_verify_checkpoints", { p_scope_id: scope });
      if (error) throw error;
      if (!data || data.scope_id !== scope || data.verification?.valid !== true || !Array.isArray(data.records)) {
        throw new Error("CK_CHECKPOINT_VERIFICATION_FAILED");
      }
      return json(data);
    }

    if (resource === "summary" && req.method === "POST") {
      const body = await req.json();
      if (typeof body.window_id !== "string" || !body.window_id || typeof body.summary_text !== "string" || !body.summary_text) {
        return json({ error: "window_id_and_summary_text_required" }, 400);
      }
      const { data, error } = await admin.from("iris_window_summaries").upsert({
        scope_id: scope, window_id: body.window_id, summary_text: body.summary_text,
        artifact_refs: Array.isArray(body.artifact_refs) ? body.artifact_refs : [],
      }, { onConflict: "scope_id,window_id" }).select("scope_id,window_id,summary_text,artifact_refs,created_at").single();
      if (error) throw error;
      return json(data);
    }

    if (resource === "summary" && req.method === "GET") {
      const limit = Math.max(1, Math.min(Number(url.searchParams.get("limit") ?? 20) || 20, 100));
      const { data, error } = await admin.from("iris_window_summaries")
        .select("scope_id,window_id,summary_text,artifact_refs,created_at")
        .eq("scope_id", scope).order("id", { ascending: false }).limit(limit);
      if (error) throw error;
      return json({ scope_id: scope, summaries: (data ?? []).reverse() });
    }

    return json({ error: "not_found" }, 404);
  } catch (error) {
    if(error instanceof ResultOwnerError) return json({error:error.message},error.status);
    return json({ error: String(error).slice(0, 1200) }, 500);
  }
});
