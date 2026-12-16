"""Allowlisted RSS news collection with source provenance and ledger persistence."""
from __future__ import annotations

import hashlib
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from .errors import RuntimeGuardError
from .storage import get_ledger


NEWS_FEEDS = {
    "Cloudflare Blog": "https://blog.cloudflare.com/rss/",
    "The Register Data Centre": "https://www.theregister.com/data_centre/headlines.atom",
    "arXiv Data Networks": "https://export.arxiv.org/rss/cs.NI",
    "arXiv Distributed Systems": "https://export.arxiv.org/rss/cs.DC",
    "arXiv Software Engineering": "https://export.arxiv.org/rss/cs.SE",
}


def _text(node: ET.Element, names: tuple[str, ...]) -> str:
    for name in names:
        child = node.find(name)
        if child is not None and child.text:
            return re.sub(r"\s+", " ", child.text).strip()
    return ""


def collection_recovery_state(
    errors: list[dict[str, str]], collected: list[dict[str, Any]]
) -> dict[str, Any]:
    if not errors:
        return {"status": "collected", "partial_success": False, "recovery": None}
    return {
        "status": "recovery_pending",
        "partial_success": bool(collected),
        "recovery": {
            "status": "recovery_pending",
            "retryable": True,
            "failed_sources": [item["source"] for item in errors],
            "next_action": "Retry only the failed allowlisted feeds; preserve already collected evidence.",
        },
    }


def collect_news(workspace: Any, scope_id: str, max_items_per_feed: int = 15, timeout: int = 12) -> dict[str, Any]:
    ledger = get_ledger(workspace, scope_id)
    collected: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    feed_counts: dict[str, int] = {}
    for source, url in NEWS_FEEDS.items():
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "IRIS-News-Collector/1.0"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if response.status != 200:
                    raise RuntimeGuardError("NEWS_FEED_HTTP_" + str(response.status))
                raw = response.read(2_000_000)
            root = ET.fromstring(raw)
            nodes = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
            count = 0
            for node in nodes[:max(1, min(max_items_per_feed, 30))]:
                title = _text(node, ("title", "{http://www.w3.org/2005/Atom}title"))
                link = _text(node, ("link",))
                if not link:
                    atom_link = node.find("{http://www.w3.org/2005/Atom}link")
                    if atom_link is not None:
                        link = atom_link.attrib.get("href", "")
                published = _text(node, ("pubDate", "published", "updated", "{http://www.w3.org/2005/Atom}published"))
                summary = _text(node, ("description", "summary", "{http://www.w3.org/2005/Atom}summary"))
                if not title or not link:
                    continue
                item = {
                    "source": source,
                    "feed_url": url,
                    "title": title[:500],
                    "url": link[:2000],
                    "published": published[:100],
                    "summary": re.sub(r"<[^>]+>", " ", summary)[:3000],
                    "collected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
                fingerprint = hashlib.sha256((source + "|" + link).encode("utf-8")).hexdigest()
                item["evidence_id"] = "news-" + fingerprint
                try:
                    record = ledger.append("news_item_collected", item)
                    item["entry_hash"] = record["entry_hash"]
                    collected.append(item)
                    count += 1
                except Exception as exc:
                    if "DUPLICATE_EVIDENCE_ID" not in str(exc):
                        raise
            feed_counts[source] = count
        except Exception as exc:
            errors.append({"source": source, "error": type(exc).__name__ + ": " + str(exc)[:300]})
            feed_counts[source] = 0
    return {
        **collection_recovery_state(errors, collected),
        "source_count": len(NEWS_FEEDS),
        "feeds": feed_counts,
        "new_items": len(collected),
        "items": collected,
        "errors": errors,
        "storage": "append-only evidence ledger",
    }


def read_news(workspace: Any, scope_id: str, limit: int = 50) -> dict[str, Any]:
    ledger = get_ledger(workspace, scope_id)
    verification = ledger.verify()
    entries = ledger.read_recent(max(1, min(limit, 100)))
    items = [e.get("payload", {}) for e in entries if e.get("event_type") == "news_item_collected"]
    return {
        "scope_id": scope_id,
        "ledger_verification": verification,
        "count_in_window": len(items),
        "items": items,
        "coverage": "recent ledger window only; complete history remains in append-only ledger",
    }
