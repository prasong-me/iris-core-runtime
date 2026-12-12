from __future__ import annotations

import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CATEGORIES = {"stable_fact", "preference", "active_project", "decision", "dislike"}
SENSITIVE_PATTERNS = [
    re.compile(r"(?i)\b(password|passwd|api[_-]?key|access[_-]?token|refresh[_-]?token|secret|private[_-]?key)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"(?i)\b(sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{20,}|Bearer\s+[A-Za-z0-9._~-]{16,})\b"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
]


class ContextStoreError(Exception):
    pass


class ContextStore:
    """Durable user-context store. PostgreSQL is mandatory outside explicit test mode."""

    def __init__(self, database_url: str | None = None, user_id: str | None = None, *, allow_sqlite: bool = False):
        self.database_url = database_url or os.getenv("DATABASE_URL", "")
        self.user_id = user_id or os.getenv("IRIS_CONTEXT_USER_ID", "")
        self.allow_sqlite = allow_sqlite
        if not self.user_id or len(self.user_id) > 128:
            raise ContextStoreError("IRIS_CONTEXT_USER_ID_REQUIRED")
        self.backend = "postgres" if self.database_url.startswith(("postgres://", "postgresql://")) else "sqlite"
        if self.backend == "sqlite" and not allow_sqlite:
            raise ContextStoreError("PERSISTENT_POSTGRES_DATABASE_URL_REQUIRED")
        if self.backend == "sqlite" and not self.database_url:
            raise ContextStoreError("SQLITE_PATH_REQUIRED")

    def _connect(self):
        if self.backend == "postgres":
            try:
                import psycopg
                return psycopg.connect(self.database_url)
            except Exception as exc:
                raise ContextStoreError(f"DATABASE_CONNECTION_FAILED:{type(exc).__name__}") from exc
        path = self.database_url.removeprefix("sqlite:///")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def initialize(self) -> None:
        postgres = self.backend == "postgres"
        id_type = "UUID" if postgres else "TEXT"
        timestamp = "TIMESTAMPTZ" if postgres else "TEXT"
        with self._connect() as conn:
            if postgres:
                conn.execute(f"""
                    CREATE TABLE IF NOT EXISTS context_items (
                        id {id_type} PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        category TEXT NOT NULL CHECK (category IN ('stable_fact','preference','active_project','decision','dislike')),
                        title TEXT NOT NULL,
                        content TEXT NOT NULL,
                        source TEXT NOT NULL,
                        source_evidence TEXT NOT NULL,
                        created_at {timestamp} NOT NULL,
                        updated_at {timestamp} NOT NULL,
                        version INTEGER NOT NULL DEFAULT 1
                    )
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_context_user_category ON context_items(user_id, category)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_context_user_updated ON context_items(user_id, updated_at DESC)")
                conn.execute(f"""
                    CREATE TABLE IF NOT EXISTS context_audit (
                        event_id {id_type} PRIMARY KEY,
                        user_id TEXT NOT NULL,
                        item_id TEXT NOT NULL,
                        action TEXT NOT NULL,
                        source TEXT NOT NULL,
                        occurred_at {timestamp} NOT NULL,
                        details TEXT NOT NULL
                    )
                """)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_context_audit_user_time ON context_audit(user_id, occurred_at DESC)")
            else:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS context_items (
                        id TEXT PRIMARY KEY, user_id TEXT NOT NULL,
                        category TEXT NOT NULL CHECK (category IN ('stable_fact','preference','active_project','decision','dislike')),
                        title TEXT NOT NULL, content TEXT NOT NULL, source TEXT NOT NULL,
                        source_evidence TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                        version INTEGER NOT NULL DEFAULT 1
                    );
                    CREATE INDEX IF NOT EXISTS idx_context_user_category ON context_items(user_id, category);
                    CREATE INDEX IF NOT EXISTS idx_context_user_updated ON context_items(user_id, updated_at DESC);
                    CREATE TABLE IF NOT EXISTS context_audit (
                        event_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, item_id TEXT NOT NULL,
                        action TEXT NOT NULL, source TEXT NOT NULL, occurred_at TEXT NOT NULL, details TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_context_audit_user_time ON context_audit(user_id, occurred_at DESC);
                """)

    @staticmethod
    def _validate_text(value: str, field: str, max_length: int) -> str:
        if not isinstance(value, str) or not value.strip() or len(value) > max_length:
            raise ContextStoreError(f"INVALID_{field.upper()}")
        if any(pattern.search(value) for pattern in SENSITIVE_PATTERNS):
            raise ContextStoreError("SENSITIVE_SECRET_MATERIAL_REJECTED")
        return value.strip()

    def _audit(self, conn, item_id: str, action: str, source: str, details: str) -> None:
        now = datetime.now(timezone.utc)
        event_id = str(uuid.uuid4())
        if self.backend == "postgres":
            conn.execute(
                "INSERT INTO context_audit(event_id,user_id,item_id,action,source,occurred_at,details) VALUES(%s,%s,%s,%s,%s,%s,%s)",
                (event_id, self.user_id, item_id, action, source, now, details),
            )
        else:
            conn.execute(
                "INSERT INTO context_audit VALUES(?,?,?,?,?,?,?)",
                (event_id, self.user_id, item_id, action, source, now.isoformat(), details),
            )

    def upsert(self, *, category: str, title: str, content: str, source: str, source_evidence: str,
               user_confirmed: bool, item_id: str | None = None, sensitive_data: bool = False,
               sensitive_storage_confirmed: bool = False) -> dict[str, Any]:
        if user_confirmed is not True:
            raise ContextStoreError("EXPLICIT_USER_CONFIRMATION_REQUIRED")
        if sensitive_data and sensitive_storage_confirmed is not True:
            raise ContextStoreError("EXPLICIT_SENSITIVE_DATA_CONFIRMATION_REQUIRED")
        if not isinstance(category, str) or category not in CATEGORIES:
            raise ContextStoreError("INVALID_CATEGORY")
        title = self._validate_text(title, "title", 240)
        content = self._validate_text(content, "content", 12000)
        source = self._validate_text(source, "source", 500)
        source_evidence = self._validate_text(source_evidence, "source_evidence", 4000)
        try:
            item_id = str(uuid.UUID(item_id)) if item_id else str(uuid.uuid4())
        except (ValueError, TypeError, AttributeError) as exc:
            raise ContextStoreError("INVALID_ITEM_ID") from exc
        now = datetime.now(timezone.utc)
        with self._connect() as conn:
            if self.backend == "postgres":
                row = conn.execute("SELECT created_at, version FROM context_items WHERE id=%s AND user_id=%s", (item_id, self.user_id)).fetchone()
                if row:
                    conn.execute("""UPDATE context_items SET category=%s,title=%s,content=%s,source=%s,
                        source_evidence=%s,updated_at=%s,version=version+1 WHERE id=%s AND user_id=%s""",
                        (category,title,content,source,source_evidence,now,item_id,self.user_id))
                    action = "updated"
                else:
                    conn.execute("""INSERT INTO context_items(id,user_id,category,title,content,source,source_evidence,created_at,updated_at)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (item_id,self.user_id,category,title,content,source,source_evidence,now,now))
                    action = "created"
            else:
                row = conn.execute("SELECT created_at, version FROM context_items WHERE id=? AND user_id=?", (item_id,self.user_id)).fetchone()
                if row:
                    conn.execute("""UPDATE context_items SET category=?,title=?,content=?,source=?,source_evidence=?,
                        updated_at=?,version=version+1 WHERE id=? AND user_id=?""",
                        (category,title,content,source,source_evidence,now.isoformat(),item_id,self.user_id))
                    action = "updated"
                else:
                    conn.execute("""INSERT INTO context_items(id,user_id,category,title,content,source,source_evidence,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?)""",
                        (item_id,self.user_id,category,title,content,source,source_evidence,now.isoformat(),now.isoformat()))
                    action = "created"
            self._audit(conn,item_id,action,source,category)
            created_at = row[0] if row else (now if self.backend == "postgres" else now.isoformat())
            return {
                "id": item_id, "user_id": self.user_id, "category": category,
                "title": title, "content": content, "source": source,
                "source_evidence": source_evidence,
                "created_at": created_at, "updated_at": now if self.backend == "postgres" else now.isoformat(),
                "version": (int(row[1]) + 1) if row else 1,
            }

    def get(self, item_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            if self.backend == "postgres":
                row = conn.execute("SELECT * FROM context_items WHERE id=%s AND user_id=%s", (item_id,self.user_id)).fetchone()
                if not row: return None
                return dict(zip([d.name for d in conn.execute("SELECT * FROM context_items WHERE id=%s AND user_id=%s", (item_id,self.user_id)).description], row))
            row = conn.execute("SELECT * FROM context_items WHERE id=? AND user_id=?", (item_id,self.user_id)).fetchone()
            return dict(row) if row else None

    def read_context(self, limit: int = 100) -> dict[str, Any]:
        if not 1 <= limit <= 250:
            raise ContextStoreError("INVALID_LIMIT")
        with self._connect() as conn:
            if self.backend == "postgres":
                rows = conn.execute("SELECT * FROM context_items WHERE user_id=%s ORDER BY updated_at DESC LIMIT %s", (self.user_id,limit)).fetchall()
                names = [d.name for d in conn.execute("SELECT * FROM context_items WHERE user_id=%s LIMIT 0", (self.user_id,)).description]
                items = [dict(zip(names,row)) for row in rows]
            else:
                items = [dict(r) for r in conn.execute("SELECT * FROM context_items WHERE user_id=? ORDER BY updated_at DESC LIMIT ?", (self.user_id,limit)).fetchall()]
        grouped = {category: [] for category in sorted(CATEGORIES)}
        for item in items: grouped[item["category"]].append(item)
        return {"user_id": self.user_id, "count": len(items), "categories": grouped}

    def search(self, query: str, category: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        query = self._validate_text(query,"query",500)
        if category is not None and category not in CATEGORIES: raise ContextStoreError("INVALID_CATEGORY")
        if not 1 <= limit <= 100: raise ContextStoreError("INVALID_LIMIT")
        with self._connect() as conn:
            if self.backend == "postgres":
                sql = "SELECT * FROM context_items WHERE user_id=%s AND (title ILIKE %s OR content ILIKE %s OR source_evidence ILIKE %s)"
                args: list[Any] = [self.user_id,f"%{query}%",f"%{query}%",f"%{query}%"]
                if category: sql += " AND category=%s"; args.append(category)
                sql += " ORDER BY updated_at DESC LIMIT %s"; args.append(limit)
                rows = conn.execute(sql,args).fetchall()
                names = [d.name for d in conn.execute("SELECT * FROM context_items WHERE user_id=%s LIMIT 0",(self.user_id,)).description]
                return [dict(zip(names,row)) for row in rows]
            sql = "SELECT * FROM context_items WHERE user_id=? AND (title LIKE ? OR content LIKE ? OR source_evidence LIKE ?)"
            args = [self.user_id,f"%{query}%",f"%{query}%",f"%{query}%"]
            if category: sql += " AND category=?"; args.append(category)
            sql += " ORDER BY updated_at DESC LIMIT ?"; args.append(limit)
            return [dict(r) for r in conn.execute(sql,args).fetchall()]

    def delete(self, item_id: str, *, source: str, explicit_confirmation: bool) -> dict[str, Any]:
        if explicit_confirmation is not True: raise ContextStoreError("EXPLICIT_DELETE_CONFIRMATION_REQUIRED")
        source = self._validate_text(source,"source",500)
        try: item_id = str(uuid.UUID(item_id))
        except Exception as exc: raise ContextStoreError("INVALID_ITEM_ID") from exc
        with self._connect() as conn:
            if self.backend == "postgres":
                row = conn.execute("SELECT id FROM context_items WHERE id=%s AND user_id=%s",(item_id,self.user_id)).fetchone()
                if not row: return {"deleted": False, "reason": "NOT_FOUND"}
                conn.execute("DELETE FROM context_items WHERE id=%s AND user_id=%s",(item_id,self.user_id))
            else:
                row = conn.execute("SELECT id FROM context_items WHERE id=? AND user_id=?",(item_id,self.user_id)).fetchone()
                if not row: return {"deleted": False, "reason": "NOT_FOUND"}
                conn.execute("DELETE FROM context_items WHERE id=? AND user_id=?",(item_id,self.user_id))
            self._audit(conn,item_id,"deleted",source,"USER_CONFIRMED_DELETE")
            return {"deleted": True, "item_id": item_id}
