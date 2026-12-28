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
async function verifyLedger(scope: string) {
  // Anchor the traversal to one scoped owner head and exact count. A short
  // PostgREST page is not EOF; advance by the last actual id, not page size.
  const { data: anchorRows, count, error: anchorError } = await admin.from("iris_evidence_ledger")
    .select("id,scope_id,entry_hash", { count: "exact" })
    .eq("scope_id", scope).order("id", { ascending: false }).limit(1);
  if (anchorError) throw anchorError;
  if (!Number.isSafeInteger(count) || count! < 0 || !Array.isArray(anchorRows)
      || anchorRows.length !== (count === 0 ? 0 : 1)) throw new Error("LEDGER_OWNER_COUNT_UNAVAILABLE");
  if (count! > 10000) throw new Error("LEDGER_VERIFY_LIMIT_EXCEEDED");
  const anchor = anchorRows[0];
  if (anchor && (anchor.scope_id !== scope || !Number.isSafeInteger(anchor.id)
      || anchor.id <= 0 || !/^[0-9a-f]{64}$/.test(anchor.entry_hash))) {
    throw new Error("LEDGER_OWNER_HEAD_INVALID");
  }
  const rows: Record<string, any>[] = [];
  let lastId = 0;
  while (rows.length < count!) {
    const { data, error } = await admin.from("iris_evidence_ledger")
      .select("id,scope_id,ts,event_type,prev_hash,entry_hash,payload")
      .eq("scope_id", scope).gt("id", lastId).lte("id", anchor.id)
      .order("id", { ascending: true }).limit(1000);
    if (error) throw error;
    if (!Array.isArray(data) || !data.length) throw new Error("LEDGER_OWNER_COVERAGE_INCOMPLETE");
    for (const row of data) {
      if (row.scope_id !== scope || !Number.isSafeInteger(row.id)
          || row.id <= lastId || row.id > anchor.id) throw new Error("LEDGER_OWNER_SCOPE_OR_ORDER_INVALID");
      lastId = row.id;
      rows.push(row);
    }
    if (rows.length > count!) throw new Error("LEDGER_OWNER_COUNT_MISMATCH");
  }
  if (anchor && (lastId !== anchor.id || rows[rows.length - 1]?.entry_hash !== anchor.entry_hash)) {
    throw new Error("LEDGER_OWNER_HEAD_MISMATCH");
  }
  let previous = GENESIS;
  const seen = new Set<string>();
  for (let index = 0; index < rows.length; index++) {
    const row = rows[index];
    const core = { ts: row.ts, event_type: row.event_type, prev_hash: row.prev_hash, payload: row.payload };
    if (row.prev_hash !== previous || await sha256(stable(core)) !== row.entry_hash) {
      throw new Error("LEDGER_CHAIN_INVALID_ROW_" + (index + 1));
    }
    const evidenceId = row.payload?.evidence_id;
    if (typeof evidenceId === "string") {
      if (seen.has(evidenceId)) throw new Error("LEDGER_DUPLICATE_EVIDENCE_ID:" + evidenceId);
      seen.add(evidenceId);
    }
    previous = String(row.entry_hash);
  }
  return { valid: true, entries: rows.length, head: previous, rows };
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
      const verification = await verifyLedger(scope);
      const limit = Math.max(1, Math.min(Number(url.searchParams.get("limit") ?? 20) || 20, 100));
      return json({
        scope_id: scope,
        verification: { valid: true, entries: verification.entries, head: verification.head },
        entries: verification.rows.slice(-limit),
        returned_count: Math.min(limit, verification.entries),
        complete: verification.entries <= limit,
      });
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
    return json({ error: String(error).slice(0, 1200) }, 500);
  }
});
