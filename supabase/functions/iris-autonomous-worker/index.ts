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
// Recognize a complete metadata-only arXiv RSS channel, not a particular
// serialization. RSS permits zero items, and optional metadata may change.
type XmlNode = { name: string; attrs: Record<string, string>; text: string; children: XmlNode[] };
function xmlText(value: string): string {
  if (/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]/.test(value) ||
      /&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)/.test(value)) throw new Error("XML_TEXT_INVALID");
  return value.replace(/&(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);/g, (_, entity: string) => {
    const named: Record<string,string> = { amp:"&", lt:"<", gt:">", quot:'"', apos:"'" };
    if (entity in named) return named[entity];
    const cp = entity.startsWith("#x") ? Number.parseInt(entity.slice(2),16) : Number(entity.slice(1));
    if (!(cp === 9 || cp === 10 || cp === 13 || (cp >= 32 && cp <= 0xD7FF) ||
        (cp >= 0xE000 && cp <= 0xFFFD) || (cp >= 0x10000 && cp <= 0x10FFFF))) throw new Error("XML_CODEPOINT_INVALID");
    return String.fromCodePoint(cp);
  });
}
// Small structural parser for RSS metadata; no DOCTYPE, processing instructions,
// arbitrary entities, or item content. Maximum nesting follows RSS metadata
// (rss/channel/image-or-skipDays/field), not an article-count cap.
function emptyRssTree(raw: string): XmlNode | null {
  const stack: XmlNode[] = [], roots: XmlNode[] = [];
  let cursor=0;
  const xmlDecl=/^\uFEFF?<\?xml\s+version=(['"])1\.0\1(?:\s+encoding=(['"])[A-Za-z][\w.-]*\2)?(?:\s+standalone=(['"])(?:yes|no)\3)?\s*\?>/.exec(raw);
  if (xmlDecl) cursor=xmlDecl[0].length; else if(raw.charCodeAt(0)===0xFEFF) cursor=1;
  const token=/<\/[A-Za-z_][\w:.-]*\s*>|<[A-Za-z_][\w:.-]*(?:\s+[A-Za-z_][\w:.-]*\s*=\s*(?:"[^"<]*"|'[^'<]*'))*\s*\/?>|<!--(?:[^-]|-(?!-))*-->|<!\[CDATA\[[\s\S]*?\]\]>|[^<]+/y;
  try {
    while (cursor<raw.length) {
      token.lastIndex=cursor; const match=token.exec(raw); if (!match) return null;
      const part=match[0]; cursor=token.lastIndex;
      const parent=stack.at(-1);
      if (part.startsWith("<!--")) continue;
      if (part.startsWith("<![CDATA[")) {
        if(!parent) return null;
        const cdata=part.slice(9,-3);
        if(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]/.test(cdata)) return null;
        parent.text+=cdata; continue;
      }
      if (part.startsWith("</")) {
        if(!parent || part.slice(2,-1).trim()!==parent.name) return null;
        stack.pop(); continue;
      }
      if (part.startsWith("<")) {
        const name=/^<([A-Za-z_][\w:.-]*)/.exec(part)?.[1];
        if(!name || /(?:^|:)(item|entry|error|fault)$/i.test(name) || stack.length>=4) return null;
        const attrs: Record<string,string>=Object.create(null);
        const attr=/\s+([A-Za-z_][\w:.-]*)\s*=\s*(?:"([^"]*)"|'([^']*)')/g;
        for(const a of part.slice(name.length+1).matchAll(attr)) {
          if(Object.hasOwn(attrs,a[1])) return null;
          attrs[a[1]]=xmlText(a[2]??a[3]);
        }
        const node: XmlNode={name,attrs,text:"",children:[]};
        if(parent) parent.children.push(node); else roots.push(node);
        if(!part.endsWith("/>")) stack.push(node);
        continue;
      }
      if(part.includes("]]>")) return null;
      const value=xmlText(part);
      if(parent) parent.text+=value; else if(value.trim()) return null;
    }
  } catch { return null; }
  return stack.length===0 && roots.length===1 ? roots[0] : null;
}
function confirmedEmptyArxiv(raw: string, url: string, contentType: string) {
  const category=/^https:\/\/rss\.arxiv\.org\/rss\/(cs\.(?:NI|DC|SE))$/.exec(url)?.[1];
  if(!category || !/^application\/rss\+xml(?:\s*;|$)/i.test(contentType)) return null;
  const root=emptyRssTree(raw);
  if(!root || root.name!=="rss" || root.attrs.version!=="2.0" ||
      Object.keys(root.attrs).some(k=>k!=="version" && !/^xmlns:[A-Za-z_][\w.-]*$/.test(k)) ||
      root.text.trim() || root.children.length!==1) return null;
  const channel=root.children[0];
  if(channel.name!=="channel" || channel.text.trim() || Object.keys(channel.attrs).length) return null;
  const validLink=(value:string)=>[url,url.replace(/^https:/,"http:")].includes(value);
  const simple=new Set(["title","link","description","language","copyright","managingEditor","webMaster","pubDate","lastBuildDate","category","generator","docs","ttl","rating"]);
  const counts=new Set<string>(); const fields:Record<string,string>=Object.create(null);
  const simpleNode=(node:XmlNode, attrs:string[]=[])=>node.children.length===0 && Object.keys(node.attrs).every(a=>attrs.includes(a));
  const nestedFields=(node:XmlNode, allowed:string[], required:string[])=>{
    const names=node.children.map(c=>c.name);
    return !node.text.trim() && !Object.keys(node.attrs).length && new Set(names).size===names.length &&
      node.children.every(c=>allowed.includes(c.name)&&simpleNode(c)&&c.text.trim()) && required.every(n=>names.includes(n));
  };
  let selfSeen=false;
  for(const node of channel.children) {
    const prefix=node.name.split(":")[0];
    if(node.name===prefix+":link" && root.attrs["xmlns:"+prefix]==="http://www.w3.org/2005/Atom") {
      if(!simpleNode(node,["href","rel","type","hreflang","title","length"]) || node.text.trim() || !node.attrs.href) return null;
      if(node.attrs.rel==="self") {
        if(selfSeen || !validLink(node.attrs.href)) return null; selfSeen=true;
      }
      continue;
    }
    if(node.name!=="category" && counts.has(node.name)) return null;
    counts.add(node.name);
    if(simple.has(node.name)) {
      if(!simpleNode(node,node.name==="category"?["domain"]:[])) return null;
      fields[node.name]=node.text.trim();
      continue;
    }
    if(node.name==="image" && nestedFields(node,["url","title","link","width","height","description"],["url","title","link"])) continue;
    if(node.name==="textInput" && nestedFields(node,["title","description","name","link"],["title","description","name","link"])) continue;
    if(node.name==="cloud" && simpleNode(node,["domain","port","path","registerProcedure","protocol"]) && !node.text.trim() &&
        ["domain","port","path","registerProcedure","protocol"].every(k=>node.attrs[k])) continue;
    if((node.name==="skipDays" || node.name==="skipHours") && !node.text.trim() && !Object.keys(node.attrs).length &&
        node.children.every(c=>simpleNode(c) && (node.name==="skipDays" ? c.name==="day" &&
          /^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)$/.test(c.text.trim()) :
          c.name==="hour" && /^(?:[0-9]|1[0-9]|2[0-3])$/.test(c.text.trim())))) continue;
    return null; // Unknown extension/error content is not confirmed empty.
  }
  if(!fields.title || !fields.title.includes(category) || !/\barxiv(?:\.org)?\b/i.test(fields.title) ||
      !fields.description || !validLink(fields.link)) return null;
  for(const date of ["lastBuildDate","pubDate"]) if(Object.hasOwn(fields,date) && !Number.isFinite(Date.parse(fields[date]))) return null;
  return { ...(fields.lastBuildDate?{last_build_date:fields.lastBuildDate}:{}), ...(fields.pubDate?{pub_date:fields.pubDate}:{}) };
}
async function appendEvidence(scope: string, eventType: string, payload: Record<string, unknown>) {
  const { data, error } = await admin.rpc("iris_append_evidence", {
    p_scope_id: scope, p_event_type: eventType, p_payload: payload,
  });
  if (error) throw error;
  return data;
}
// The database owns canonical serialization and the scoped ledger snapshot.
// Return only a compact verification receipt; never page an unbounded ledger
// into Edge memory or verify hashes with a different JSON implementation.
async function verifyLedger(scope: string) {
  const { data, error } = await admin.rpc("iris_verify_evidence_ledger", { p_scope_id: scope });
  if (error) throw new Error(error.message ?? "LEDGER_VERIFY_RPC_FAILED");
  if (!data || data.valid !== true || !Number.isSafeInteger(data.entries) ||
      data.entries < 0 || typeof data.head !== "string" || !/^[0-9a-f]{64}$/.test(data.head) ||
      (data.entries === 0 && data.head !== GENESIS))
    throw new Error("LEDGER_VERIFY_INVALID_RESPONSE");
  return { valid: true, entries: data.entries, head: data.head };
}
type NewsItem = Record<string, unknown>;
type NewsJobOrigin = { job_id: string; job_key: string; attempt: number };

function newsItemOrigin(job: any): NewsJobOrigin {
  return { job_id: String(job.id), job_key: job.job_key, attempt: job.attempts };
}

async function readNewsItem(scope: string, payload: NewsItem, origin: NewsJobOrigin, sameAttempt: boolean) {
  const { data: row, error } = await admin.from("iris_evidence_ledger")
    .select("event_type,entry_hash,payload").eq("scope_id", scope)
    .eq("evidence_id", payload.evidence_id).maybeSingle();
  if (error) throw error;
  const stored = row?.payload, previous = stored?.news_job_origin;
  if (row?.event_type !== "news_item_collected" || !/^[0-9a-f]{64}$/.test(row.entry_hash ?? "") ||
      !previous || previous.job_id !== origin.job_id || previous.job_key !== origin.job_key ||
      !Number.isInteger(previous.attempt) || previous.attempt < 1 ||
      stored.evidence_id !== payload.evidence_id || stored.source !== payload.source ||
      stored.feed_url !== payload.feed_url || stored.url !== payload.url) return null;
  if (sameAttempt ? previous.attempt !== origin.attempt || stable(stored) !== stable(payload)
                  : previous.attempt >= origin.attempt) return null;
  return stored;
}

async function collectNews(scope: string, maxItems: number, selectedSources: readonly string[],
                           origin: NewsJobOrigin, recovering: boolean) {
  if (!Array.isArray(selectedSources) || !selectedSources.length ||
      selectedSources.some((name) => !FEEDS.some(([known]) => known === name)) ||
      new Set(selectedSources).size !== selectedSources.length) throw new Error("NEWS_SELECTED_SOURCES_INVALID");
  const collected: NewsItem[] = [], recovered: NewsItem[] = [];
  const errors: Record<string, string>[] = [];
  const confirmedEmpty: Record<string, string>[] = [];
  const counts: Record<string, number> = {};
  for (const source of selectedSources) {
    const url = FEEDS.find(([name]) => name === source)![1];
    try {
      const response = await fetch(url, {
        headers: { "User-Agent": "IRIS-News-Collector/1.1 (+https://iris-core-runtime.onrender.com)", "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*" },
        signal: AbortSignal.timeout(12000),
      });
      if (!response.ok) throw new Error("NEWS_FEED_HTTP_" + response.status);
      const body = await response.text();
      const raw = body.slice(0, 2_000_000);
      const items = parseFeed(raw, Math.max(1, Math.min(maxItems, 30)));
      if (!items.length) {
        const empty = body.length <= 2_000_000
          ? confirmedEmptyArxiv(raw, url, response.headers?.get("content-type") ?? "") : null;
        if (!empty) throw new Error("NEWS_FEED_NO_VALID_ITEMS");
        counts[source] = 0;
        confirmedEmpty.push({ source, feed_url: url, ...empty });
        continue;
      }
      let count = 0;
      for (const item of items) {
        const fingerprint = await sha256(source + "|" + item.link);
        const payload = {
          evidence_id: "news-" + fingerprint,
          source, feed_url: url, title: item.title.slice(0, 500), url: item.link.slice(0, 2000),
          published: item.published.slice(0, 100), summary: item.summary,
          collected_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
          news_job_origin: origin,
        };
        let saved;
        try {
          saved = await appendEvidence(scope, "news_item_collected", payload);
        } catch (writeError) {
          // Commit may have happened before the reply was lost. Only use our
          // own exact persisted payload; never re-append to guess the outcome.
          const exact = await readNewsItem(scope, payload, origin, true);
          if (!exact) throw writeError;
          collected.push(exact); count++;
          continue;
        }
        if (saved?.duplicate === true) {
          if (recovering) {
            // The same ID may be an older, unrelated collection. Attribute only
            // a previous, explicitly identified attempt of THIS scoped job.
            const retained = await readNewsItem(scope, payload, origin, false);
            if (retained) recovered.push(retained);
          }
        } else {
          const acknowledged = saved?.event_type === "news_item_collected" &&
            /^[0-9a-f]{64}$/.test(saved.entry_hash ?? "") && stable(saved.payload) === stable(payload);
          const exact = acknowledged ? payload : await readNewsItem(scope, payload, origin, true);
          if (!exact) throw new Error("NEWS_ITEM_APPEND_UNRESOLVED");
          collected.push(exact); count++;
        }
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
    source_count: selectedSources.length, feeds: counts, new_items: collected.length,
    items: collected, recovered_items: recovered, errors,
    attempt_confirmed_empty_sources: confirmedEmpty,
    recovery: errors.length ? { retryable: true, failed_sources: errors.map((e) => e.source) } : null,
    storage: "Supabase append-only evidence ledger",
  };
}

// Same existing claim/finish owner. Never use caller-supplied feed URLs or
// assume that Python and Edge catalogs (names or endpoints) are interchangeable.
function newsMarker(job: any, maxItems: number, attempt: number) {
  return { job_id: String(job.id), job_key: job.job_key, scope_id: job.scope_id,
    attempt, catalog: Object.fromEntries(FEEDS), max_items_per_feed: maxItems };
}
function priorNewsResult(job: any, maxItems: number) {
  const p = job.result, attempt = job.attempts;
  const catalog: Record<string, string> = Object.fromEntries(FEEDS);
  if (job.status !== "recovering" || !Number.isInteger(attempt) || attempt < 2 ||
      !p || typeof p !== "object" || p.status !== "recovery_pending" ||
      !p.news_attempt || stable(p.news_attempt) !== stable(newsMarker(job, maxItems, attempt - 1))) return null;
  const failed = p.recovery?.failed_sources, errors = p.errors, feeds = p.feeds, items = p.items;
  if (p.recovery?.retryable !== true || p.source_count !== FEEDS.length ||
      !Array.isArray(failed) || !failed.length ||
      failed.some((n) => typeof n !== "string" || !Object.hasOwn(catalog, n)) ||
      new Set(failed).size !== failed.length ||
      !Array.isArray(errors) || errors.some((e) => !e || typeof e !== "object") ||
      stable(errors.map((e) => e.source)) !== stable(failed) ||
      !feeds || typeof feeds !== "object" || Array.isArray(feeds) ||
      stable(Object.keys(feeds).sort()) !== stable(Object.keys(catalog).sort()) ||
      Object.values(feeds).some((n) => !Number.isInteger(n) || Number(n) < 0) ||
      !Array.isArray(items) ||
      items.some((i) => !i || typeof i.evidence_id !== "string" ||
        !Object.hasOwn(catalog, i.source) || i.feed_url !== catalog[i.source]) ||
      new Set(items.map((i) => i.evidence_id)).size !== items.length ||
      p.new_items !== items.length) return null;
  return p;
}
async function collectJobNews(job: any) {
  const maxItems = Math.max(1, Math.min(Number(job.payload?.max_items_per_feed ?? 10), 30));
  const prior = priorNewsResult(job, maxItems);
  const selected: string[] = prior ? prior.recovery.failed_sources : FEEDS.map(([name]) => name);
  const current = await collectNews(job.scope_id, maxItems, selected, newsItemOrigin(job), job.status === "recovering");
  const cumulative = new Map<string, Record<string, unknown>>();
  for (const item of [...(prior?.items ?? []), ...current.recovered_items, ...current.items]) {
    const id = String(item.evidence_id);
    if (!cumulative.has(id)) cumulative.set(id, item);
  }
  const items = [...cumulative.values()];
  const counts: Record<string, number> = Object.fromEntries(FEEDS.map(([name]) => [name, 0]));
  for (const item of items) counts[String(item.source)]++;
  return { ...current, source_count: FEEDS.length, feeds: counts, new_items: items.length, items,
    partial_success: Boolean(current.errors.length && items.length),
    news_attempt: newsMarker(job, maxItems, job.attempts),
    attempted_sources: selected, attempt_feeds: current.feeds, attempt_new_items: current.new_items,
    attempt_recovered_items: current.recovered_items.length,
    reused_prior_attempt: prior ? job.attempts - 1 : null };
}

// Existing scoped job/receipt identity, using the service-role reads already
// available to this worker. No new SQL RPC or database authority.
const successStatus: Record<string, string> = { news_collect: "collected", ledger_verify: "verified" };
function resultEvidence(job: any, workerId: string, result: any) {
  return { evidence_id: "worker-job-" + job.id + "-attempt-" + job.attempts,
    job_id: job.id, job_key: job.job_key, job_type: job.job_type,
    status: result.status, result_summary: result.status === "collected"
      ? { new_items: result.new_items, feeds: result.feeds,
          ...(result.attempt_confirmed_empty_sources?.length ? { attempt_confirmed_empty_sources: result.attempt_confirmed_empty_sources } : {}) } : result,
    worker_id: workerId };
}
function identityMatches(row: any, job: any) {
  return row && String(row.id) === String(job.id) && row.scope_id === job.scope_id &&
    row.job_key === job.job_key && row.job_type === job.job_type && row.attempts === job.attempts;
}
function receiptMatches(row: any, payload: any) {
  return row?.event_type === "autonomous_job_result" && typeof row.entry_hash === "string" &&
    /^[0-9a-f]{64}$/.test(row.entry_hash) && stable(row.payload) === stable(payload);
}
async function readExactReceipt(job: any, payload: any) {
  const { data, error } = await admin.from("iris_evidence_ledger")
    .select("event_type,entry_hash,payload").eq("scope_id", job.scope_id)
    .eq("evidence_id", payload.evidence_id).maybeSingle();
  if (error) throw error;
  return receiptMatches(data, payload);
}
async function assureResultReceipt(job: any, workerId: string, result: any) {
  const payload = resultEvidence(job, workerId, result);
  try {
    const saved = await appendEvidence(job.scope_id, "autonomous_job_result", payload);
    if (receiptMatches(saved, payload)) return true;
  } catch { /* Append response loss does not mean the append failed. */ }
  // An existing append RPC reports duplicates by ID, not content equality.
  // Resolve the exact receipt once, never re-append to guess its outcome.
  try { return await readExactReceipt(job, payload); }
  catch { return false; }
}
function expectedFinish(job: any, result: any, message: string | null) {
  return message === null && result.status !== "recovery_pending" ? "succeeded" :
    job.attempts < job.max_attempts ? "recovery_pending" : "recovery_failed";
}
function finishMatches(row: any, job: any, result: any, message: string | null) {
  return identityMatches(row, job) && row.status === expectedFinish(job, result, message) &&
    row.locked_by === null &&
    (message !== null ? row.last_error === message.slice(0, 2000) :
      row.last_error === null || (result.status === "recovery_pending" && row.last_error === "RECOVERY_REQUIRED")) &&
    stable(row.result) === stable(result);
}
async function finishOnce(job: any, workerId: string, result: any, message: string | null, started: number) {
  const item = { job_id: job.id, job_type: job.job_type };
  try {
    const { data, error } = await admin.rpc("iris_finish_autonomous_job", {
      p_job_id: job.id, p_worker_id: workerId, p_result: result,
      p_error: message, p_duration_ms: Date.now() - started,
    });
    const row = Array.isArray(data) ? data[0] : data;
    if (!error && finishMatches(row, job, result, message))
      return { ...item, status: row.status, completion_source: "owner_finish_response", result };
  } catch { /* Owner may have committed before the response was lost. */ }
  try {
    const { data, error } = await admin.from("iris_autonomous_jobs")
      .select("id,scope_id,job_key,job_type,attempts,status,locked_by,last_error,result")
      .eq("scope_id", job.scope_id).eq("id", job.id).eq("job_key", job.job_key).maybeSingle();
    if (!error && finishMatches(data, job, result, message))
      return { ...item, status: data.status, completion_source: "owner_row_readback", result };
  } catch { /* Unknown completion remains unknown. */ }
  // Never call finish again with a failure after a computed result.
  return { ...item, status: "completion_unknown" };
}
async function historyForRecovery(job: any) {
  if (job.status !== "recovering" || !Number.isInteger(job.attempts) || job.attempts < 2)
    return { job, status: "continue" };
  const previousIds = Array.from({length: job.attempts - 1}, (_, i) => "worker-job-" + job.id + "-attempt-" + (i + 1));
  const currentId = "worker-job-" + job.id + "-attempt-" + job.attempts;
  const ids = [...previousIds, currentId];
  const { data, error } = await admin.from("iris_evidence_ledger")
    .select("evidence_id,event_type,entry_hash,payload").eq("scope_id", job.scope_id).in("evidence_id", ids);
  if (error) throw error;
  let prior = null;
  for (const row of data ?? []) {
    const p = row.payload;
    if (row.event_type !== "autonomous_job_result" || !p ||
        !ids.includes(row.evidence_id) || p.evidence_id !== row.evidence_id ||
        String(p.job_id) !== String(job.id) || p.job_key !== job.job_key || p.job_type !== job.job_type ||
        typeof p.worker_id !== "string" || !p.worker_id ||
        typeof row.entry_hash !== "string" || !/^[0-9a-f]{64}$/.test(row.entry_hash))
      return { job, status: "reconciliation_required" };
    if (row.evidence_id === currentId || p.status === successStatus[job.job_type])
      // Older successful operation receipt != proven completion of this attempt.
      // Legacy news success summary cannot reconstruct raw output.
      return { job, status: "reconciliation_required" };
    if (p.status !== "recovery_pending") return { job, status: "reconciliation_required" };
    if (job.job_type === "news_collect" && row.evidence_id === previousIds[previousIds.length - 1]) {
      // Legacy Edge recovery event already stores the complete partial result.
      // R61 marker validates that result for this exact previous attempt.
      const maxItems = Math.max(1, Math.min(Number(job.payload?.max_items_per_feed ?? 10), 30));
      const candidate = { ...job, result: p.result_summary };
      if (priorNewsResult(candidate, maxItems)) prior = p.result_summary;
    }
  }
  if (prior) {
    const maxItems = Math.max(1, Math.min(Number(job.payload?.max_items_per_feed ?? 10), 30));
    const current = priorNewsResult(job, maxItems);
    if (current && stable(current) !== stable(prior)) return { job, status: "reconciliation_required" };
    if (!current) return { job: { ...job, result: prior }, status: "continue" };
  }
  // Absent history is not proof of no effect; registered recovery behavior is
  // unchanged where no conflicting or completed receipt was observed.
  return { job, status: "continue" };
}
async function processClaimedJob(originalJob: any, workerId: string) {
  const item = { job_id: originalJob.id, job_type: originalJob.job_type };
  let job = originalJob;
  try {
    const history = await historyForRecovery(job);
    if (history.status !== "continue") return { ...item, status: history.status };
    job = history.job;
  } catch { return { ...item, status: "history_unavailable" }; }
  const started = Date.now();
  let result: Record<string, unknown>;
  try {
    if (job.job_type === "news_collect") result = await collectJobNews(job);
    else if (job.job_type === "ledger_verify") result = { status: "verified", verification: await verifyLedger(job.scope_id) };
    else throw new Error("UNKNOWN_AUTONOMOUS_JOB_TYPE:" + job.job_type);
  } catch (error) {
    return await finishOnce(job, workerId, { status: "recovery_pending" }, String(error).slice(0, 1800), started);
  }
  // Operation returned. Keep receipt/finish acknowledgement uncertainty
  // separate from execution failure. The original lease recovery remains.
  if (!await assureResultReceipt(job, workerId, result))
    return { ...item, status: "completion_unknown" };
  return await finishOnce(job, workerId, result, null, started);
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
    jobs.push(await processClaimedJob(job, workerId));
  }
  const hasRecovery = jobs.some((j) => ["recovery_pending", "recovery_failed", "completion_unknown", "reconciliation_required", "history_unavailable"].includes(String(j.status)));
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
