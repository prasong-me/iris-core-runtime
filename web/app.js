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
async function dispatch() {
  const button = $("dispatch-run");
  button.disabled = true;
  showFeedback("dispatch-feedback", "Validating request and submitting POST /run …");
  try {
    const base = apiBase();
    const token = tokenInput.value.trim();
    if (!token) throw new Error("Enter the Bearer token before dispatch.");
    const payload = JSON.parse($("request-body").value);
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) throw new Error("Request body must be a JSON object.");
    payload.scope_id = (scopeInput && scopeInput.value.trim()) || "default";
    payload.evidence_id = "web-" + (crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2));
    $("request-body").value = JSON.stringify(payload, null, 2);
    const response = await fetch(base + "/run", {
      method: "POST",
      headers: { "Authorization": "Bearer " + token, "Content-Type": "application/json", "Accept": "application/json" },
      body: JSON.stringify(payload)
    });
    const body = await response.json().catch(() => ({ detail: "The API returned a non-JSON response." }));
    showResponse({ http_status: response.status, endpoint: "/run", response: body });
    if (!response.ok) throw new Error("HTTP " + response.status + ": " + (body.detail || response.statusText));
    showFeedback("dispatch-feedback", body.success ? "Dispatch completed successfully. Selected route: " + (body.selected_route || "none") + "." : "Dispatch completed, but no route reported success. Review the response and evidence ledger.", body.success ? "success" : "error");
  } catch (error) {
    showFeedback("dispatch-feedback", error.message, "error");
    if (error instanceof SyntaxError) showResponse({ status: "invalid_json", error: error.message });
    else if (!responseOutput.textContent.includes("http_status")) showResponse({ status: "dispatch_failed", error: error.message });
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
    const scopeId = encodeURIComponent((scopeInput && scopeInput.value.trim()) || "default");
    const response = await fetch(base + "/state/" + scopeId, {
      method: "GET",
      headers: { "Authorization": "Bearer " + token, "Accept": "application/json" }
    });
    const body = await response.json().catch(() => ({ detail: "Non-JSON response." }));
    showResponse({ http_status: response.status, endpoint: "/state/" + scopeId, response: body });
    if (!response.ok) throw new Error("HTTP " + response.status + ": " + (body.detail || response.statusText));
    showFeedback("connection-feedback", "Loaded scope state (" + (body.ledger ? body.ledger.entries : 0) + " entries).", "success");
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
    target.textContent = "https://your-runtime-service.onrender.com/mcp";
    showFeedback("mcp-feedback", "Set the API base URL below to resolve the full endpoint.");
    return;
  }
  target.textContent = raw + "/mcp";
  showFeedback("mcp-feedback", "Clients authorize through OAuth consent at " + raw + "/oauth/authorize.", "success");
}

baseInput.addEventListener("input", syncMcpEndpoint);

loadCatalog();
syncMcpEndpoint();
