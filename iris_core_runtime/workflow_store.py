from __future__ import annotations

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class WorkflowError(Exception):
    pass


DECLARED_ARCHITECTURE = {
    "models": [
        {
            "id": "central-ai-network-five-layer",
            "status": "DECLARED",
            "layers": [
                "Central Control",
                "AI Processing",
                "Data Network",
                "AI–Network Boundary",
                "Independent Node Execution",
            ],
            "source": "User-authored conversation, 2026-11-27 09:30–09:36 UTC",
            "evidence": "Central control is shared and ID-linked; AI requires tools/interfaces; Data Network requires fixed structure; an independent checker and locked adapter/control are required.",
        },
        {
            "id": "iris-blueprint-v3-five-layer",
            "status": "DECLARED_NOT_VERIFIED",
            "layers": [
                "Locked Core / Controller / Database / Audit",
                "Data Network / Identity / Gates / L0-L5 Sweep",
                "Step1 Queue / Workers",
                "Connectors / Tools / CLI / HTTP",
                "Lifecycle Envelope / Non-Core Parallel Lanes",
            ],
            "source": "User-provided IRIS Full Real Architectural Blueprint v3, conversation 2026-11-29",
            "evidence": "Blueprint v3 architecture declaration; runtime/source implementation was not verified in the retrieved history.",
        },
    ],
    "components_eight": {
        "status": "DECLARED_NOT_VERIFIED",
        "protective": ["Locked Core", "IRIS Call Layer", "Lifecycle Envelope"],
        "operational": ["Execution", "Data Network", "Queue", "Connector", "Parallel Lane"],
        "source": "User-authored conversation, 2026-11-29",
        "note": "These are 8 architecture components, not evidence of an ordered 8-step workflow.",
    },
    "workflow_eight_steps": {
        "status": "DECLARED_NOT_VERIFIED",
        "expected_count": 8,
        "workflow_id": "IRIS-FLOW-2-GLOBAL-CONTROLLER",
        "source": "IRIS Component & Adapter Register.md, review date 2026-11-30, Section 3, lines 152 and 210-217",
        "note": "FLOW_2 contains eight global-controller dispatch/state-synchronization steps. This is a document-level mapping, not proof of live execution.",
    },
    "general_user_workflow_eight_steps": {
        "status": "UNKNOWN_BLOCKED",
        "expected_count": 8,
        "steps": [],
        "source": "Accessible conversation history and Library search through 2026-12-13",
        "note": "No universal eight-step workflow for all user tasks was established; do not conflate FLOW_2 with the general work cycle.",
    },
    "lifecycle_taxonomy": {
        "status": "RECOVERED_DECLARED",
        "source": "Lifecycle & Contract Register.md, review date 2026-11-30, Section 1-2",
        "distinct_models": [
            "IRIS fixed Work Cycle: 10 steps",
            "IRIS Development / Assembly Cycle: 3 steps",
            "IRIS Controller v0.6.5 execution contract: 5 steps, each Check-Do-Verify",
            "IRIS integrated workflow v0.1: 4 stages; v0.2: 5 stages",
            "IRIS Step 1 plugin workflow: 7 stages",
            "SMPE/IRIS Phase 3 FLOW_1: 49 steps; FLOW_2: 8 steps",
            "Level 2: 7 fixed cycles; Levels 3-7: parameterized cycles"
        ],
        "note": "These taxonomies remain separate and are not collapsed into one universal workflow."
    },
}


FLOW2_STEPS = json.loads("[{\"name\":\"Dispatch Level 1 boundary and routing\",\"goal\":\"Activate Level 1 boundary and routing directives.\",\"scope\":\"SMPE_IRIS_L1_CTRL_01; Adapter ADAPTER_02; sequence 1.1.\",\"prerequisites\":[\"Enforce level boundaries so levels do not cross-contaminate data or mutate prior levels.\"],\"expected_output\":\"Level 1 boundary and routing directives active in SMPE_IRIS_L1_CTRL_01.\",\"decision_gate\":\"Level-boundary enforcement; isolate failure at its originating level.\",\"next_step\":2,\"adapter_id\":\"ADAPTER_02\",\"sequence\":\"1.1\",\"failure_path\":\"Isolate failure at originating level; do not affect levels that already passed.\"},{\"name\":\"Dispatch Level 2 Locked Core boundary\",\"goal\":\"Activate Level 2 Locked Core 01 boundary and orchestration directives.\",\"scope\":\"SMPE_IRIS_L2_CTRL_01; Adapter ADAPTER_03; sequence 1.2.\",\"prerequisites\":[\"Enforce level boundaries so levels do not cross-contaminate data or mutate prior levels.\"],\"expected_output\":\"Level 2 Locked Core 01 boundary and orchestration directives active in SMPE_IRIS_L2_CTRL_01.\",\"decision_gate\":\"Level-boundary enforcement; isolate failure at its originating level.\",\"next_step\":3,\"adapter_id\":\"ADAPTER_03\",\"sequence\":\"1.2\",\"failure_path\":\"Isolate failure at originating level; do not affect levels that already passed.\"},{\"name\":\"Dispatch Level 3 boundary and orchestration\",\"goal\":\"Activate Level 3 boundary and orchestration directives.\",\"scope\":\"SMPE_IRIS_L3_CTRL_01; Adapter ADAPTER_04; sequence 1.3.\",\"prerequisites\":[\"Enforce level boundaries so levels do not cross-contaminate data or mutate prior levels.\"],\"expected_output\":\"Level 3 boundary and orchestration directives active in SMPE_IRIS_L3_CTRL_01.\",\"decision_gate\":\"Level-boundary enforcement; isolate failure at its originating level.\",\"next_step\":4,\"adapter_id\":\"ADAPTER_04\",\"sequence\":\"1.3\",\"failure_path\":\"Isolate failure at originating level; do not affect levels that already passed.\"},{\"name\":\"Dispatch Level 4 boundary and orchestration\",\"goal\":\"Activate Level 4 boundary and orchestration directives.\",\"scope\":\"SMPE_IRIS_L4_CTRL_01; Adapter ADAPTER_05; sequence 1.4.\",\"prerequisites\":[\"Enforce level boundaries so levels do not cross-contaminate data or mutate prior levels.\"],\"expected_output\":\"Level 4 boundary and orchestration directives active in SMPE_IRIS_L4_CTRL_01.\",\"decision_gate\":\"Level-boundary enforcement; isolate failure at its originating level.\",\"next_step\":5,\"adapter_id\":\"ADAPTER_05\",\"sequence\":\"1.4\",\"failure_path\":\"Isolate failure at originating level; do not affect levels that already passed.\"},{\"name\":\"Dispatch Level 5 boundary and orchestration\",\"goal\":\"Activate Level 5 boundary and orchestration directives.\",\"scope\":\"SMPE_IRIS_L5_CTRL_01; Adapter ADAPTER_06; sequence 1.5.\",\"prerequisites\":[\"Enforce level boundaries so levels do not cross-contaminate data or mutate prior levels.\"],\"expected_output\":\"Level 5 boundary and orchestration directives active in SMPE_IRIS_L5_CTRL_01.\",\"decision_gate\":\"Level-boundary enforcement; isolate failure at its originating level.\",\"next_step\":6,\"adapter_id\":\"ADAPTER_06\",\"sequence\":\"1.5\",\"failure_path\":\"Isolate failure at originating level; do not affect levels that already passed.\"},{\"name\":\"Dispatch Level 6 boundary and orchestration\",\"goal\":\"Activate Level 6 boundary and orchestration directives.\",\"scope\":\"SMPE_IRIS_L6_CTRL_01; Adapter ADAPTER_07; sequence 1.6.\",\"prerequisites\":[\"Enforce level boundaries so levels do not cross-contaminate data or mutate prior levels.\"],\"expected_output\":\"Level 6 boundary and orchestration directives active in SMPE_IRIS_L6_CTRL_01.\",\"decision_gate\":\"Level-boundary enforcement; isolate failure at its originating level.\",\"next_step\":7,\"adapter_id\":\"ADAPTER_07\",\"sequence\":\"1.6\",\"failure_path\":\"Isolate failure at originating level; do not affect levels that already passed.\"},{\"name\":\"Dispatch Level 7 boundary and final consolidation\",\"goal\":\"Activate Level 7 boundary and final consolidation directives.\",\"scope\":\"SMPE_IRIS_L7_CTRL_01; Adapter ADAPTER_08; sequence 1.7.\",\"prerequisites\":[\"Enforce level boundaries so levels do not cross-contaminate data or mutate prior levels.\"],\"expected_output\":\"Level 7 boundary and final consolidation directives active in SMPE_IRIS_L7_CTRL_01.\",\"decision_gate\":\"Level-boundary enforcement; isolate failure at its originating level.\",\"next_step\":8,\"adapter_id\":\"ADAPTER_08\",\"sequence\":\"1.7\",\"failure_path\":\"Isolate failure at originating level; do not affect levels that already passed.\"},{\"name\":\"Synchronize global cross-level project state\",\"goal\":\"Synchronize global cross-level project state.\",\"scope\":\"SMPE_IRIS_SYS_DB_01; Adapter ADAPTER_09; sequence 1.8.\",\"prerequisites\":[\"Enforce level boundaries so levels do not cross-contaminate data or mutate prior levels.\"],\"expected_output\":\"Global cross-level project state synchronized in SMPE_IRIS_SYS_DB_01.\",\"decision_gate\":\"Level-boundary enforcement; isolate failure at its originating level.\",\"next_step\":\"complete\",\"adapter_id\":\"ADAPTER_09\",\"sequence\":\"1.8\",\"failure_path\":\"Isolate failure at originating level; do not affect levels that already passed.\"}]")

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkflowStore:
    """Versioned workflow definitions and strictly sequential, persistent runs."""

    def __init__(self, database_url: str | None = None, user_id: str | None = None, *, allow_sqlite: bool = False):
        self.database_url = database_url or os.getenv("DATABASE_URL", "")
        self.user_id = user_id or os.getenv("IRIS_CONTEXT_USER_ID", "")
        self.allow_sqlite = allow_sqlite
        if not self.user_id or len(self.user_id) > 128:
            raise WorkflowError("IRIS_CONTEXT_USER_ID_REQUIRED")
        self.backend = "postgres" if self.database_url.startswith(("postgres://", "postgresql://")) else "sqlite"
        if self.backend == "sqlite" and not allow_sqlite:
            raise WorkflowError("PERSISTENT_POSTGRES_DATABASE_URL_REQUIRED")
        if self.backend == "sqlite" and not self.database_url:
            raise WorkflowError("SQLITE_PATH_REQUIRED")

    def _connect(self):
        if self.backend == "postgres":
            try:
                import psycopg
                return psycopg.connect(self.database_url)
            except Exception as exc:
                raise WorkflowError(f"DATABASE_CONNECTION_FAILED:{type(exc).__name__}") from exc
        path = self.database_url.removeprefix("sqlite:///")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=15)
        conn.row_factory = sqlite3.Row
        return conn

    def initialize(self) -> None:
        uuid_type = "UUID" if self.backend == "postgres" else "TEXT"
        ts_type = "TIMESTAMPTZ" if self.backend == "postgres" else "TEXT"
        with self._connect() as conn:
            statements = [
                f"""CREATE TABLE IF NOT EXISTS workflow_definitions (
                    workflow_id TEXT NOT NULL, user_id TEXT NOT NULL, version INTEGER NOT NULL,
                    title TEXT NOT NULL, status TEXT NOT NULL, architecture_json TEXT NOT NULL,
                    expected_steps INTEGER NOT NULL, source TEXT NOT NULL, source_evidence TEXT NOT NULL,
                    created_at {ts_type} NOT NULL, PRIMARY KEY(workflow_id,user_id,version))""",
                f"""CREATE TABLE IF NOT EXISTS workflow_steps (
                    workflow_id TEXT NOT NULL, user_id TEXT NOT NULL, version INTEGER NOT NULL,
                    step_no INTEGER NOT NULL, step_json TEXT NOT NULL,
                    PRIMARY KEY(workflow_id,user_id,version,step_no),
                    FOREIGN KEY(workflow_id,user_id,version) REFERENCES workflow_definitions(workflow_id,user_id,version))""",
                f"""CREATE TABLE IF NOT EXISTS workflow_runs (
                    run_id {uuid_type} PRIMARY KEY, workflow_id TEXT NOT NULL, user_id TEXT NOT NULL,
                    version INTEGER NOT NULL, status TEXT NOT NULL, current_step INTEGER NOT NULL,
                    state_json TEXT NOT NULL, created_at {ts_type} NOT NULL, updated_at {ts_type} NOT NULL)""",
                f"""CREATE TABLE IF NOT EXISTS workflow_events (
                    event_id {uuid_type} PRIMARY KEY, run_id TEXT NOT NULL, user_id TEXT NOT NULL,
                    event_type TEXT NOT NULL, step_no INTEGER, source TEXT NOT NULL,
                    details TEXT NOT NULL, occurred_at {ts_type} NOT NULL)""",
                "CREATE INDEX IF NOT EXISTS idx_workflow_user ON workflow_definitions(user_id,workflow_id,version DESC)",
                "CREATE INDEX IF NOT EXISTS idx_workflow_runs_user ON workflow_runs(user_id,created_at DESC)",
                "CREATE INDEX IF NOT EXISTS idx_workflow_events_run ON workflow_events(user_id,run_id,occurred_at)",
            ]
            if self.backend == "postgres":
                for statement in statements:
                    conn.execute(statement)
            else:
                for statement in statements:
                    conn.execute(statement)
            existing = conn.execute(self._q("SELECT 1 FROM workflow_definitions WHERE workflow_id=? AND user_id=? LIMIT 1"),
                                    ("IRIS-USER-WORKFLOW", self.user_id)).fetchone()
            flow2_exists = conn.execute(self._q("SELECT 1 FROM workflow_definitions WHERE workflow_id=? AND user_id=? LIMIT 1"),
                                         ("IRIS-FLOW-2-GLOBAL-CONTROLLER", self.user_id)).fetchone()
            if not flow2_exists:
                conn.execute(self._q("""INSERT INTO workflow_definitions(
                    workflow_id,user_id,version,title,status,architecture_json,expected_steps,source,source_evidence,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)"""), (
                    "IRIS-FLOW-2-GLOBAL-CONTROLLER", self.user_id, 1,
                    "SMPE/IRIS Phase 3 — Global Controller Dispatch & State Synchronization",
                    "declared_unverified", json.dumps(DECLARED_ARCHITECTURE, ensure_ascii=False), 8,
                    "IRIS Component & Adapter Register.md, review date 2026-11-30, Section 3",
                    "Source lines 152 and 210-217 define FLOW_2 as 8 steps for global-controller dispatch/state synchronization, using ADAPTER_02 through ADAPTER_09. Each step has the same incoming level-boundary condition and failure isolation at the originating level. The document states this is a document-level mapping, not proof of live runtime execution. Nine Phase 3 architect decisions remain open (Section 4).",
                    _now()
                ))
                for step_no, step in enumerate(FLOW2_STEPS, 1):
                    conn.execute(self._q("INSERT INTO workflow_steps(workflow_id,user_id,version,step_no,step_json) VALUES(?,?,?,?,?)"),
                                 ("IRIS-FLOW-2-GLOBAL-CONTROLLER", self.user_id, 1, step_no,
                                  json.dumps(step, ensure_ascii=False)))
            if not existing:
                conn.execute(self._q("""INSERT INTO workflow_definitions(
                    workflow_id,user_id,version,title,status,architecture_json,expected_steps,source,source_evidence,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)"""), (
                    "IRIS-USER-WORKFLOW", self.user_id, 0, "IRIS User Workflow",
                    "blocked_missing_source", json.dumps(DECLARED_ARCHITECTURE, ensure_ascii=False), 8,
                    "personal_context + accessible conversation history search",
                    "Five-layer architecture variants were found in user-authored history dated 2026-11-27 and 2026-11-29. Eight architecture components were also found on 2026-11-29, but no direct user-authored ordered eight-step workflow definition was retrieved. The 8 components and L0-L5 sweep are not substituted for eight steps.",
                    _now()
                ))

    def _q(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.backend == "postgres" else sql

    def _rows(self, rows):
        return [dict(row) if self.backend == "sqlite" else row for row in rows]

    def _event(self, conn, run_id: str, event_type: str, step_no: int | None, source: str, details: dict[str, Any]):
        event_id = uuid.uuid4() if self.backend == "postgres" else str(uuid.uuid4())
        run_key = str(run_id)
        now = _now()
        conn.execute(self._q("INSERT INTO workflow_events(event_id,run_id,user_id,event_type,step_no,source,details,occurred_at) VALUES(?,?,?,?,?,?,?,?)"),
                     (event_id, run_key, self.user_id, event_type, step_no, source, json.dumps(details, ensure_ascii=False), now))
        return event_id

    def read(self, workflow_id: str = "IRIS-USER-WORKFLOW") -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(self._q("SELECT * FROM workflow_definitions WHERE workflow_id=? AND user_id=? ORDER BY version DESC LIMIT 1"), (workflow_id,self.user_id)).fetchone()
            if not row:
                return {"workflow_id": workflow_id, "status": "NOT_FOUND", "architecture": DECLARED_ARCHITECTURE, "steps": []}
            data = dict(row) if self.backend == "sqlite" else dict(zip([d.name for d in conn.execute(self._q("SELECT * FROM workflow_definitions WHERE workflow_id=? AND user_id=? ORDER BY version DESC LIMIT 1"), (workflow_id,self.user_id)).description], row))
            rows = conn.execute(self._q("SELECT step_no,step_json FROM workflow_steps WHERE workflow_id=? AND user_id=? AND version=? ORDER BY step_no"), (workflow_id,self.user_id,data["version"])).fetchall()
            steps = [{"step_no": r[0], **json.loads(r[1])} for r in rows]
            return {**data, "architecture": json.loads(data["architecture_json"]), "steps": steps}

    def upsert(self, *, workflow_id: str, title: str, steps: list[dict[str, Any]], source: str,
               source_evidence: str, user_confirmed: bool) -> dict[str, Any]:
        if user_confirmed is not True:
            raise WorkflowError("EXPLICIT_USER_CONFIRMATION_REQUIRED")
        if not workflow_id or len(workflow_id) > 120 or not title or len(title) > 240:
            raise WorkflowError("INVALID_WORKFLOW_ID_OR_TITLE")
        if not source.strip() or not source_evidence.strip():
            raise WorkflowError("SOURCE_AND_EVIDENCE_REQUIRED")
        if not isinstance(steps, list) or len(steps) != 8:
            raise WorkflowError("EXACTLY_EIGHT_SOURCE_BACKED_STEPS_REQUIRED")
        required = {"name", "goal", "scope", "prerequisites", "expected_output", "decision_gate", "next_step"}
        normalized = []
        for index, step in enumerate(steps, 1):
            if not isinstance(step, dict) or not required.issubset(step):
                raise WorkflowError(f"STEP_{index}_FIELDS_INCOMPLETE")
            if any(not step[key] for key in required):
                raise WorkflowError(f"STEP_{index}_FIELDS_EMPTY")
            if index < 8 and step["next_step"] != index + 1:
                raise WorkflowError(f"STEP_{index}_NEXT_STEP_MUST_BE_{index+1}")
            if index == 8 and step["next_step"] not in (None, "complete"):
                raise WorkflowError("STEP_8_MUST_TERMINATE")
            normalized.append(step)
        now = _now()
        with self._connect() as conn:
            row = conn.execute(self._q("SELECT COALESCE(MAX(version),0) FROM workflow_definitions WHERE workflow_id=? AND user_id=?"), (workflow_id,self.user_id)).fetchone()
            version = int(row[0]) + 1
            architecture = json.dumps(DECLARED_ARCHITECTURE, ensure_ascii=False)
            conn.execute(self._q("INSERT INTO workflow_definitions(workflow_id,user_id,version,title,status,architecture_json,expected_steps,source,source_evidence,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)"),
                         (workflow_id,self.user_id,version,title,"draft",architecture,8,source,source_evidence,now))
            for index, step in enumerate(normalized, 1):
                conn.execute(self._q("INSERT INTO workflow_steps(workflow_id,user_id,version,step_no,step_json) VALUES(?,?,?,?,?)"),
                             (workflow_id,self.user_id,version,index,json.dumps(step,ensure_ascii=False)))
            return {"workflow_id":workflow_id,"version":version,"status":"draft","step_count":8,"created_at":now}

    def activate(self, workflow_id: str, version: int, *, source: str, explicit_confirmation: bool) -> dict[str, Any]:
        if explicit_confirmation is not True:
            raise WorkflowError("EXPLICIT_ACTIVATION_CONFIRMATION_REQUIRED")
        with self._connect() as conn:
            rows = conn.execute(self._q("SELECT step_no,step_json FROM workflow_steps WHERE workflow_id=? AND user_id=? AND version=? ORDER BY step_no"), (workflow_id,self.user_id,version)).fetchall()
            if len(rows) != 8 or [int(r[0]) for r in rows] != list(range(1,9)):
                raise WorkflowError("WORKFLOW_REQUIRES_EIGHT_ORDERED_STEPS")
            for index, row in enumerate(rows,1):
                step=json.loads(row[1])
                if not all(step.get(k) for k in ("name","goal","scope","prerequisites","expected_output","decision_gate")):
                    raise WorkflowError(f"STEP_{index}_INCOMPLETE")
            conn.execute(self._q("UPDATE workflow_definitions SET status='active' WHERE workflow_id=? AND user_id=? AND version=?"),(workflow_id,self.user_id,version))
            return {"workflow_id":workflow_id,"version":version,"status":"active"}

    def start(self, workflow_id: str = "IRIS-USER-WORKFLOW", *, source: str = "user-command") -> dict[str, Any]:
        definition = self.read(workflow_id)
        if definition.get("status") != "active":
            raise WorkflowError("WORKFLOW_NOT_ACTIVE_OR_SOURCE_BACKED")
        if len(definition["steps"]) != 8:
            raise WorkflowError("WORKFLOW_REQUIRES_EIGHT_ORDERED_STEPS")
        run_id = uuid.uuid4() if self.backend == "postgres" else str(uuid.uuid4())
        run_key = str(run_id)
        now = _now()
        with self._connect() as conn:
            conn.execute(self._q("INSERT INTO workflow_runs(run_id,workflow_id,user_id,version,status,current_step,state_json,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)"),
                         (run_id,workflow_id,self.user_id,definition["version"],"running",1,"{}",now,now))
            self._event(conn,run_key,"run_started",1,source,{"workflow_version":definition["version"]})
        return {"run_id":run_key,"workflow_id":workflow_id,"version":definition["version"],"status":"running","current_step":1}

    def advance(self, run_id: str, step_no: int, result: dict[str, Any], *, source: str,
                prerequisites_met: bool, explicit_skip: bool = False, skip_reason: str | None = None) -> dict[str, Any]:
        if explicit_skip:
            if not skip_reason or len(skip_reason.strip()) < 8:
                raise WorkflowError("SKIP_REQUIRES_EXPLICIT_REASON")
        if prerequisites_met is not True:
            raise WorkflowError("STEP_PREREQUISITES_NOT_MET")
        if not isinstance(result, dict):
            raise WorkflowError("STEP_RESULT_MUST_BE_OBJECT")
        if not explicit_skip:
            if not result.get("output") or not result.get("evidence") or result.get("gate_passed") is not True:
                raise WorkflowError("STEP_OUTPUT_EVIDENCE_AND_GATE_RESULT_REQUIRED")
        with self._connect() as conn:
            run_key = uuid.UUID(run_id) if self.backend == "postgres" else run_id
            row = conn.execute(self._q("SELECT workflow_id,version,status,current_step FROM workflow_runs WHERE run_id=? AND user_id=?"), (run_key,self.user_id)).fetchone()
            if not row:
                raise WorkflowError("RUN_NOT_FOUND")
            workflow_id,version,status,current = row
            if status != "running":
                raise WorkflowError("RUN_NOT_ACTIVE")
            if int(step_no) != int(current):
                raise WorkflowError("OUT_OF_ORDER_STEP")
            step_row = conn.execute(self._q("SELECT step_json FROM workflow_steps WHERE workflow_id=? AND user_id=? AND version=? AND step_no=?"), (workflow_id,self.user_id,version,step_no)).fetchone()
            if not step_row:
                raise WorkflowError("STEP_NOT_DEFINED")
            now = _now()
            steps_total = conn.execute(self._q("SELECT COUNT(*) FROM workflow_steps WHERE workflow_id=? AND user_id=? AND version=?"), (workflow_id,self.user_id,version)).fetchone()[0]
            next_step = int(current) + 1
            final = next_step > int(steps_total)
            next_status = "completed" if final else "running"
            conn.execute(self._q("UPDATE workflow_runs SET status=?,current_step=?,updated_at=? WHERE run_id=? AND user_id=?"),
                         (next_status,next_step,now,run_id,self.user_id))
            self._event(conn,run_id,"step_skipped" if explicit_skip else "step_completed",int(step_no),source,{"result":result,"explicit_skip":explicit_skip,"skip_reason":skip_reason})
            return {"run_id":run_id,"status":next_status,"completed_step":int(step_no),"next_step":None if final else next_step}

    def run_events(self, run_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            run_key = uuid.UUID(run_id) if self.backend == "postgres" else run_id
            rows=conn.execute(self._q("SELECT event_id,event_type,step_no,source,details,occurred_at FROM workflow_events WHERE run_id=? AND user_id=? ORDER BY occurred_at,event_id"),(run_key,self.user_id)).fetchall()
            names=["event_id","event_type","step_no","source","details","occurred_at"]
            return [dict(zip(names,row)) for row in rows]
