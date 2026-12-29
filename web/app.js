const $ = (id) => document.getElementById(id);
const baseInput = $("api-base");
const tokenInput = $("api-token");
const scopeInput = $("scope-id");
if (window.location.protocol === "https:" && !baseInput.value.trim()) {
  baseInput.value = window.location.origin;
}
const healthLabel = $("health-label");
const healthIndicator = $("health-indicator");
const responseOutput = $("response-output");

function apiBase() {
  const raw = baseInput.value.trim().replace(/\/+$/, "");
  if (!raw) throw new Error("Enter the runtime API base URL first.");
  const url = new URL(raw);
  if (url.protocol !== "https:") throw new Error("The runtime API URL must use HTTPS.");
  return raw;
}
function showFeedback(id, message, kind) {
  const node = $(id);
  node.textContent = message;
  node.className = "inline-feedback" + (kind ? " " + kind : "");
}
function showResponse(value) {
  responseOutput.textContent = JSON.stringify(value, null, 2);
}
function setHealth(label, kind) {
  healthLabel.textContent = label;
  healthIndicator.style.background = kind === "success" ? "var(--green)" : kind === "error" ? "var(--red)" : "var(--amber)";
  $("connection-state").textContent = kind === "success" ? "Reachable" : kind === "error" ? "Unavailable" : "Not configured";
}
async function checkHealth() {
  const button = $("check-health");
  button.disabled = true;
  showFeedback("connection-feedback", "Checking GET /health …");
  try {
    const response = await fetch(apiBase() + "/health", { method: "GET", headers: { "Accept": "application/json" } });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error("HTTP " + response.status + ": " + (body.detail || response.statusText));
    setHealth("Online", "success");
    showFeedback("connection-feedback", "API health check passed. Runtime returned status: " + (body.status || "unknown") + ".", "success");
    showResponse({ http_status: response.status, endpoint: "/health", response: body });
  } catch (error) {
    setHealth("Offline", "error");
    showFeedback("connection-feedback", error.message + " Check the URL, service availability, and CORS configuration.", "error");
    showResponse({ status: "health_check_failed", error: error.message });
  } finally {
    button.disabled = false;
  }
}
const dispatchBindings = new Map();
function newEvidenceId() {
  return "web-" + (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2));
}
function describeDispatch(body) {
  if (body.recovery?.cause === "ROUTE_ACKNOWLEDGED_OUTPUT_UNAVAILABLE")
    return ["Route acknowledged; output unavailable. Recover the existing result before retrying.", "warning"];
  if (body.success === true) {
    if (body.prior_effect_unresolved === true)
      return ["Selected route returned successfully, but a prior effect remains unresolved.", "warning"];
    if (body.prior_effect_unresolved !== false)
      return ["Route reported success; prior effects were not reported by this runtime.", "warning"];
    if (body.output_retention?.status !== "RETAINED_LOCAL")
      return ["Route reported success; output retention: " + (body.output_retention?.status || "not reported") + ".", "warning"];
    return ["Route reported success; local output retained. Selected route: " + (body.selected_route || "none") + ".", "success"];
  }
  if (body.status === "recovery_pending" || body.success === false)
    return ["No route reported success. Recover or reconcile existing effects before retrying.", "warning"];
  return ["Runtime returned no recognized dispatch outcome.", "warning"];
}
function showReadback(projection, original) {
  showResponse({original_response: original, readback: projection});
  if (projection.status === "RECORDED_DISPATCH_RESULT") {
    const [description, kind] = describeDispatch(projection.result);
    showFeedback("dispatch-feedback", "Existing owner receipt: " + description + " Evidence ID: " + projection.evidence_id + ". Raw output not retrieved.", kind);
  } else {
    showFeedback("dispatch-feedback", "Owner readback: " + projection.status + ". Evidence ID preserved: " + projection.evidence_id + ". No new work submitted.", "warning");
  }
}
async function recoverOnce(base, token, request, original) {
  try {
    const endpoint = "/state/" + encodeURIComponent(request.scope_id);
    const response = await fetch(base + endpoint + "?limit=100", {
      method: "GET", cache: "no-store",
      headers: {"Authorization": "Bearer " + token, "Accept": "application/json"}
    });
    if (!response.ok) return false;
    const body = await response.json();
    const projected = IRISDispatchReadback.project(body, request.scope_id, request.evidence_id);
    showReadback(projected, original);
    return true;
  } catch {
    // Preserve the original unknown outcome; do not retry the operation or the read.
    return false;
  }
}
async function dispatch() {
  const button = $("dispatch-run");
  if (button.disabled) return;
  button.disabled = true;
  showFeedback("dispatch-feedback", "Validating request and submitting POST /run …");
  let request, submitted = false, httpStatus, base, token;
  try {
    base = apiBase();
    token = tokenInput.value.trim();
    if (!token) throw new Error("Enter the Bearer token before dispatch.");
    const input = JSON.parse($("request-body").value);
    if (!input || typeof input !== "object" || Array.isArray(input)) throw new Error("Request body must be a JSON object.");
    if (Object.keys(input).some(key => !["scope_id", "evidence_id", "payload"].includes(key)))
      throw new Error("The API accepts scope_id, evidence_id and payload; routes are configured on the runtime.");
    if (!input.payload || typeof input.payload !== "object" || Array.isArray(input.payload)) throw new Error("payload must be a JSON object.");
    if (input.evidence_id != null && typeof input.evidence_id !== "string") throw new Error("evidence_id must be a string.");
    request = {scope_id: (scopeInput && scopeInput.value.trim()) || "default",
      evidence_id: input.evidence_id?.trim() || newEvidenceId(), payload: input.payload};
    const binding = JSON.stringify([base,request.scope_id,request.payload]);
    if (dispatchBindings.has(request.evidence_id) && dispatchBindings.get(request.evidence_id) !== binding)
      throw new Error("This evidence ID is associated with different work in this page. Restore the original request or clear evidence_id for new work.");
    dispatchBindings.set(request.evidence_id,binding);
    $("request-body").value = JSON.stringify(request, null, 2);
    submitted = true;
    const response = await fetch(base + "/run", {
      method: "POST",
      headers: { "Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json" },
      body: JSON.stringify(request)
    });
    httpStatus = response.status;
    const body = await response.json();
    showResponse({http_status: httpStatus, endpoint: "/run", scope_id: request.scope_id, evidence_id: request.evidence_id, response: body});
    if (!response.ok) {
      showFeedback("dispatch-feedback", "HTTP " + httpStatus + ". Effect not established by this response; evidence ID preserved.", "warning");
      if (httpStatus >= 500) await recoverOnce(base, token, request, {http_status:httpStatus, response:body});
      return;
    }
    const [description, kind] = describeDispatch(body || {});
    showFeedback("dispatch-feedback", description + " Evidence ID: " + request.evidence_id, kind);
  } catch (error) {
    const status = submitted ? "dispatch_outcome_unknown" : "request_not_submitted";
    const ids = submitted ? {scope_id: request.scope_id, evidence_id: request.evidence_id} : {};
    showResponse({status, ...ids, ...(httpStatus === undefined ? {} : {http_status: httpStatus}), error: error.message});
    showFeedback("dispatch-feedback", submitted ? "Outcome unknown. Read existing scope state; evidence ID preserved: " + request.evidence_id : error.message, submitted ? "warning" : "error");
    if (submitted) await recoverOnce(base, token, request, {status, ...ids, error:error.message});
  } finally {
    button.disabled = false;
  }
}
async function readState() {
  const button = $("read-state");
  button.disabled = true;
  showFeedback("connection-feedback", "Reading GET /state …");
  try {
    const base = apiBase();
    const token = tokenInput.value.trim();
    if (!token) throw new Error("Enter the Bearer token to read scope state.");
    const selectedScope = (scopeInput && scopeInput.value.trim()) || "default";
    const scopeId = encodeURIComponent(selectedScope);
    const response = await fetch(base + "/state/" + scopeId + "?limit=100", {
      method: "GET", cache: "no-store",
      headers: { "Authorization": "Bearer " + token, "Accept": "application/json" }
    });
    const body = await response.json().catch(() => ({ detail: "Non-JSON response." }));
    showResponse({ http_status: response.status, endpoint: "/state/" + scopeId, response: body });
    if (!response.ok) throw new Error("HTTP " + response.status + ": " + (body.detail || response.statusText));
    showFeedback("connection-feedback", "Loaded scope state (" + (body.ledger ? body.ledger.entries : 0) + " entries).", "success");
    let input;
    try { input = JSON.parse($("request-body").value); } catch {}
    const id = typeof input?.evidence_id === "string" ? input.evidence_id.trim() : "";
    if (id && input.scope_id === selectedScope &&
        (!dispatchBindings.has(id) || dispatchBindings.get(id) === JSON.stringify([base,selectedScope,input.payload]))) {
      showReadback(IRISDispatchReadback.project(body, selectedScope, id), {http_status:response.status, response:body});
    }
  } catch (error) {
    showFeedback("connection-feedback", error.message, "error");
  } finally {
    button.disabled = false;
  }
}
$("check-health").addEventListener("click", checkHealth);
$("read-state").addEventListener("click", readState);
$("dispatch-run").addEventListener("click", dispatch);
$("copy-response").addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(responseOutput.textContent);
    $("copy-response").textContent = "Copied ✓";
    setTimeout(() => { $("copy-response").textContent = "Copy JSON ↗"; }, 1400);
  } catch {
    $("copy-response").textContent = "Clipboard unavailable";
  }
});
baseInput.addEventListener("input", () => {
  setHealth(baseInput.value.trim() ? "Not checked" : "Not configured", "pending");
});

/* ---- Tool catalog -------------------------------------------------------
   The console shows the same tool definitions the runtime publishes, so an
   operator can see exactly what an AI client is able to call. No credential
   is needed to render this: it is a static copy of the server catalog. */

const toolGrid = $("tool-grid");
const toolCount = $("tool-count");

function schemaSummary(schema) {
  const required = (schema && schema.required) || [];
  const properties = (schema && schema.properties) || {};
  const names = Object.keys(properties);
  if (!names.length) return "No arguments";
  return names.map((name) => (required.includes(name) ? name : name + "?")).join(", ");
}

function renderTool(tool) {
  const card = document.createElement("article");
  card.className = "tool-card";

  const head = document.createElement("div");
  head.className = "tool-head";
  const name = document.createElement("code");
  name.className = "tool-name";
  name.textContent = tool.name;
  const args = document.createElement("span");
  args.className = "tool-args";
  args.textContent = schemaSummary(tool.inputSchema);
  head.append(name, args);

  const copy = document.createElement("p");
  copy.className = "tool-copy";
  copy.textContent = tool.description;

  const details = document.createElement("details");
  details.className = "tool-schema";
  const summary = document.createElement("summary");
  summary.textContent = "Input schema";
  const pre = document.createElement("pre");
  pre.textContent = JSON.stringify(tool.inputSchema, null, 2);
  details.append(summary, pre);

  card.append(head, copy, details);
  return card;
}

function renderCatalog(catalog) {
  const tools = Array.isArray(catalog.tools) ? catalog.tools : [];
  toolGrid.replaceChildren();
  if (!tools.length) {
    const empty = document.createElement("div");
    empty.className = "tool-empty";
    empty.textContent = "The runtime published no tools.";
    toolGrid.append(empty);
    toolCount.textContent = "0";
    return;
  }
  tools.forEach((tool) => toolGrid.append(renderTool(tool)));
  toolCount.textContent = String(tools.length);
  showFeedback("tools-feedback", "Loaded " + tools.length + " server-owned tools. Each runs with runtime-held credentials.", "success");
}

async function loadCatalog() {
  try {
    const response = await fetch("./tools.json", { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error("HTTP " + response.status);
    renderCatalog(await response.json());
  } catch (error) {
    toolGrid.replaceChildren();
    const empty = document.createElement("div");
    empty.className = "tool-empty";
    empty.textContent = "Tool catalog unavailable: " + error.message;
    toolGrid.append(empty);
    showFeedback("tools-feedback", "Could not load tools.json. Serve the console over HTTP rather than opening the file directly.", "error");
  }
}

/* ---- MCP endpoint panel ------------------------------------------------- */

function syncMcpEndpoint() {
  const raw = baseInput.value.trim().replace(/\/+$/, "");
  const target = $("mcp-endpoint");
  if (!raw) {
    target.textContent = "https://iris-core-runtime.vercel.app/mcp";
    showFeedback("mcp-feedback", "Set the API base URL below to resolve the full endpoint.");
    return;
  }
  target.textContent = raw + "/mcp";
  showFeedback("mcp-feedback", "Clients authorize through OAuth consent at " + raw + "/oauth/authorize.", "success");
}

baseInput.addEventListener("input", syncMcpEndpoint);

loadCatalog();
syncMcpEndpoint();
