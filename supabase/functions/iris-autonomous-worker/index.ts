import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "npm:@supabase/supabase-js@2";

const SUPABASE_URL = Deno.env.get("SUPABASE_URL")!;
const SERVICE_ROLE_KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const admin = createClient(SUPABASE_URL, SERVICE_ROLE_KEY, {
  auth: { persistSession: false, autoRefreshToken: false },
});
const FEEDS = [
  ["Cloudflare Blog", "https://blog.cloudflare.com/rss/"],
  ["The Register On-Prem", "https://api.theregister.com/api/v1/article?query=tag:%22on_prem%22&orderBy=published&site_id=2&remapper=rss&limit=25"],
  ["arXiv Data Networks", "https://rss.arxiv.org/rss/cs.NI"],
  ["arXiv Distributed Systems", "https://rss.arxiv.org/rss/cs.DC"],
  ["arXiv Software Engineering", "https://rss.arxiv.org/rss/cs.SE"],
] as const;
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
function xmlDecode(value: string): string {
  return value.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replace(/<[^>]*>/g, " ")
    .replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'")
    .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(Number(n)))
    .replace(/&#x([0-9a-f]+);/gi, (_, n) => String.fromCodePoint(parseInt(n, 16)))
    .replace(/\s+/g, " ").trim();
}
function tagValue(block: string, tag: string): string {
  const match = block.match(new RegExp("<(?:[\\w.-]+:)?" + tag + "\\b[^>]*>([\\s\\S]*?)<\\/(?:[\\w.-]+:)?" + tag + "\\s*>", "i"));
  return match ? xmlDecode(match[1]) : "";
}
function parseFeed(raw: string, maxItems: number) {
  const blocks = [...raw.matchAll(/<(item|entry)\b[^>]*>([\s\S]*?)<\/\1\s*>/gi)].slice(0, maxItems);
  return blocks.map((match) => {
    const block = match[2];
    const title = tagValue(block, "title");
    const linkText = tagValue(block, "link");
    const linkTag = block.match(/<(?:[\w.-]+:)?link\b([^>]*)\/?\s*>/i);
    const href = linkTag?.[1]?.match(/\bhref\s*=\s*["']([^"']+)["']/i)?.[1] ?? "";
    const link = linkText || xmlDecode(href);
    const published = tagValue(block, "pubDate") || tagValue(block, "published") || tagValue(block, "updated");
    const summary = (tagValue(block, "description") || tagValue(block, "summary") || tagValue(block, "content")).slice(0, 3000);
    return { title, link, published, summary };
  }).filter((item) => item.title && item.link);
}
async function appendEvidence(scope: string, eventType: string, payload: Record<string, unknown>) {
  const { data, error } = await admin.rpc("iris_append_evidence", {
    p_scope_id: scope, p_event_type: eventType, p_payload: payload,
  });
  if (error) throw error;
  return data;
}
async function verifyLedger(scope: string) {
  const rows: Record<string, unknown>[] = [];
  for (let start = 0; ; start += 1000) {
    const { data, error } = await admin.from("iris_evidence_ledger")
      .select("id,ts,event_type,prev_hash,entry_hash,payload")
      .eq("scope_id", scope).order("id", { ascending: true }).range(start, start + 999);
    if (error) throw error;
    rows.push(...(data ?? []));
    if (!data || data.length < 1000) break;
    if (rows.length >= 10000) throw new Error("LEDGER_VERIFY_LIMIT_EXCEEDED");
  }
  let previous = GENESIS;
  const seen = new Set<string>();
  for (let index = 0; index < rows.length; index++) {
    const row = rows[index];
    const core = { ts: row.ts, event_type: row.event_type, prev_hash: row.prev_hash, payload: row.payload };
    if (row.prev_hash !== previous || await sha256(stable(core)) !== row.entry_hash) {
      throw new Error("LEDGER_CHAIN_INVALID_ROW_" + (index + 1));
    }
    const evidenceId = (row.payload as Record<string, unknown> | null)?.evidence_id;
    if (typeof evidenceId === "string") {
      if (seen.has(evidenceId)) throw new Error("LEDGER_DUPLICATE_EVIDENCE_ID:" + evidenceId);
      seen.add(evidenceId);
    }
    previous = String(row.entry_hash);
  }
  return { valid: true, entries: rows.length, head: previous };
}
async function collectNews(scope: string, maxItems = 10) {
  const collected: Record<string, unknown>[] = [];
  const errors: Record<string, string>[] = [];
  const counts: Record<string, number> = {};
  for (const [source, url] of FEEDS) {
    try {
      const response = await fetch(url, {
        headers: { "User-Agent": "IRIS-News-Collector/1.1 (+https://iris-core-runtime.onrender.com)", "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*" },
        signal: AbortSignal.timeout(12000),
      });
      if (!response.ok) throw new Error("NEWS_FEED_HTTP_" + response.status);
      const raw = (await response.text()).slice(0, 2_000_000);
      const items = parseFeed(raw, Math.max(1, Math.min(maxItems, 30)));
      if (!items.length) throw new Error("NEWS_FEED_NO_VALID_ITEMS");
      let count = 0;
      for (const item of items) {
        const fingerprint = await sha256(source + "|" + item.link);
        const payload = {
          evidence_id: "news-" + fingerprint,
          source, feed_url: url, title: item.title.slice(0, 500), url: item.link.slice(0, 2000),
          published: item.published.slice(0, 100), summary: item.summary,
          collected_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
        };
        const saved = await appendEvidence(scope, "news_item_collected", payload);
        if (!saved?.duplicate) { collected.push(payload); count++; }
      }
      counts[source] = count;
    } catch (error) {
      errors.push({ source, error: String(error).slice(0, 300) });
      counts[source] = 0;
    }
  }
  return {
    status: errors.length ? "recovery_pending" : "collected",
    partial_success: collected.length > 0,
    source_count: FEEDS.length, feeds: counts, new_items: collected.length,
    items: collected, errors,
    recovery: errors.length ? { retryable: true, failed_sources: errors.map((e) => e.source) } : null,
    storage: "Supabase append-only evidence ledger",
  };
}

Deno.serve(async (req: Request) => {
  if (req.method !== "POST") return Response.json({ error: "method_not_allowed" }, { status: 405 });
  const token = req.headers.get("x-iris-worker-token") ?? "";
  if (!token) return Response.json({ error: "worker_auth_required" }, { status: 401 });
  const { data: authorized, error: authError } = await admin.rpc("iris_validate_worker_token", { p_token: token });
  if (authError || authorized !== true) return Response.json({ error: "worker_auth_failed" }, { status: 403 });

  const scope = "default";
  const workerId = "supabase-edge:" + (Deno.env.get("SB_EXECUTION_ID") ?? crypto.randomUUID());
  const started = Date.now();
  const { data: leaseRecovery, error: leaseRecoveryError } = await admin.rpc("iris_recover_expired_jobs", { p_lease_minutes: 10 });
  if (leaseRecoveryError) return Response.json({ error: "lease_recovery_failed", detail: leaseRecoveryError.message }, { status: 500 });
  const { data: run, error: runError } = await admin.from("iris_autonomous_runs")
    .insert({ worker_id: workerId, scope_id: scope, status: "running", details: { source: "supabase_cron", lease_recovery: leaseRecovery } })
    .select("run_id").single();
  if (runError) return Response.json({ error: "run_record_create_failed", detail: runError.message }, { status: 500 });

  const bucket = new Date();
  bucket.setUTCMinutes(Math.floor(bucket.getUTCMinutes() / 5) * 5, 0, 0);
  const bucketKey = bucket.toISOString();
  const scheduled = [
    { job_key: "news_collect:" + scope + ":" + bucketKey, job_type: "news_collect", scope_id: scope, payload: { max_items_per_feed: 10 }, status: "queued", run_at: new Date().toISOString() },
    { job_key: "ledger_verify:" + scope + ":" + bucketKey, job_type: "ledger_verify", scope_id: scope, payload: {}, status: "queued", run_at: new Date().toISOString() },
  ];
  const { error: scheduleError } = await admin.from("iris_autonomous_jobs")
    .upsert(scheduled, { onConflict: "job_key", ignoreDuplicates: true });
  if (scheduleError) {
    await admin.from("iris_autonomous_runs").update({ status: "recovery_pending", finished_at: new Date().toISOString(), error: scheduleError.message }).eq("run_id", run.run_id);
    return Response.json({ status: "recovery_pending", run_id: run.run_id, error: scheduleError.message }, { status: 500 });
  }

  const jobs: Record<string, unknown>[] = [];
  for (let i = 0; i < 5; i++) {
    const { data, error } = await admin.rpc("iris_claim_autonomous_job", { p_scope_id: scope, p_worker_id: workerId });
    if (error) { jobs.push({ status: "recovery_pending", error: error.message }); break; }
    const job = Array.isArray(data) ? data[0] : data;
    if (!job) break;
    const jobStarted = Date.now();
    try {
      let result: Record<string, unknown>;
      if (job.job_type === "news_collect") {
        result = await collectNews(job.scope_id, Number(job.payload?.max_items_per_feed ?? 10));
      } else if (job.job_type === "ledger_verify") {
        result = { status: "verified", verification: await verifyLedger(job.scope_id) };
      } else {
        throw new Error("UNKNOWN_AUTONOMOUS_JOB_TYPE:" + job.job_type);
      }
      await appendEvidence(job.scope_id, "autonomous_job_result", {
        evidence_id: "worker-job-" + job.id + "-attempt-" + job.attempts,
        job_id: job.id, job_key: job.job_key, job_type: job.job_type,
        status: result.status, result_summary: result.status === "collected"
          ? { new_items: result.new_items, feeds: result.feeds }
          : result,
        worker_id: workerId,
      });
      const { data: finished, error: finishError } = await admin.rpc("iris_finish_autonomous_job", {
        p_job_id: job.id, p_worker_id: workerId, p_result: result, p_error: null,
        p_duration_ms: Date.now() - jobStarted,
      });
      if (finishError) throw finishError;
      jobs.push({ job_id: job.id, job_type: job.job_type, status: finished?.status, result });
    } catch (error) {
      const message = String(error).slice(0, 1800);
      const { data: finished, error: finishError } = await admin.rpc("iris_finish_autonomous_job", {
        p_job_id: job.id, p_worker_id: workerId, p_result: { status: "recovery_pending" },
        p_error: message, p_duration_ms: Date.now() - jobStarted,
      });
      jobs.push({ job_id: job.id, job_type: job.job_type, status: finished?.status ?? "recovery_pending", error: message, finish_error: finishError?.message });
    }
  }
  const hasRecovery = jobs.some((j) => ["recovery_pending", "recovery_failed"].includes(String(j.status)));
  const summary = {
    status: hasRecovery ? "recovery_pending" : jobs.length ? "processed" : "idle",
    run_id: run.run_id, worker_id: workerId, scheduled: scheduled.length,
    lease_recovery: leaseRecovery, processed: jobs.length, jobs, duration_ms: Date.now() - started,
  };
  await admin.from("iris_autonomous_runs").update({
    status: summary.status === "processed" || summary.status === "idle" ? "succeeded" : summary.status,
    finished_at: new Date().toISOString(), processed: jobs.length, details: summary,
  }).eq("run_id", run.run_id);
  return Response.json(summary, { status: hasRecovery ? 207 : 200 });
});
