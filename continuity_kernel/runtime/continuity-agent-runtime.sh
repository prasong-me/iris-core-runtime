#!/bin/sh
# Observable event coordinator and bounded command runner.
# It records external execution boundaries; it never inspects or controls model reasoning.
set -u
umask 077
CK_HOME=${CK_HOME:-"./.continuity-runtime"}
CK_SESSION=${CK_SESSION:-"default"}
script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

ck_safe(){ printf '%s' "${1:-}" | tr '\t\r\n' '   '; }
ck_id(){ v=$(printf '%s' "${1:-default}" | tr -c 'A-Za-z0-9._-' '_'); [ -n "$v" ] || v=default; printf '%s' "$v"; }
ck_dir(){ printf '%s/sessions/%s' "$CK_HOME" "$(ck_id "$CK_SESSION")"; }
ck_init(){
 d=$(ck_dir); mkdir -p "$d" || return 1
 [ -f "$d/events.tsv" ] || printf 'utc_time\tsession_id\tsequence\tevent\tstatus\tevent_id\tdetail\n' > "$d/events.tsv"
 [ -f "$d/session.state" ] || printf 'session_id=%s\nstatus=ACTIVE\nsequence=0\n' "$(ck_safe "$CK_SESSION")" > "$d/session.state"
}
ck_emit(){
 event=$(ck_safe "${1:-WORK_EVENT}"); status=$(ck_safe "${2:-OBSERVED}"); detail=$(ck_safe "${3:-}"); event_id=$(ck_safe "${4:-}")
 ck_init || return 1; d=$(ck_dir); lock="$d/.event-lock"; tries=0
 until mkdir "$lock" 2>/dev/null; do tries=$((tries+1)); [ "$tries" -lt 100 ] || { echo EVENT_LOCK_TIMEOUT >&2; return 75; }; sleep 0.02; done
 seq=$(sed -n 's/^sequence=//p' "$d/session.state" | sed -n '1p'); case "$seq" in ''|*[!0-9]*) seq=0;; esac; seq=$((seq+1))
 printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$(ck_safe "$CK_SESSION")" "$seq" "$event" "$status" "$event_id" "$detail" >> "$d/events.tsv" || { rmdir "$lock" 2>/dev/null || true; return 1; }
 tmp="$d/session.state.tmp.$$"
 printf 'session_id=%s\nstatus=%s\nsequence=%s\nlast_event=%s\nlast_event_id=%s\n' "$(ck_safe "$CK_SESSION")" "$status" "$seq" "$event" "$event_id" > "$tmp" && mv "$tmp" "$d/session.state"
 rc=$?; rmdir "$lock" 2>/dev/null || true; [ "$rc" -eq 0 ] || return "$rc"
 printf 'RECORDED session=%s sequence=%s event=%s\n' "$(ck_safe "$CK_SESSION")" "$seq" "$event"
}
ck_gate(){
 event=${1:-HUMAN_REVIEW}; detail=${2:-Review this completed work unit}
 printf '\n[HUMAN REVIEW] %s\n%s\nเลือก [c] ไปต่อ [r] ทบทวน [s] หยุด: ' "$event" "$detail"
 IFS= read -r answer || answer=s
 case "$answer" in
  c|C|continue) ck_emit "$event" ACCEPTED_TO_CONTINUE "$detail" "gate-$(date -u '+%s')";;
  r|R|revise) ck_emit "$event" REVISION_REQUIRED "$detail" "gate-$(date -u '+%s')"; return 2;;
  s|S|stop) ck_emit "$event" STOPPED_BY_HUMAN "$detail" "gate-$(date -u '+%s')"; return 3;;
  *) ck_emit "$event" INVALID_GATE_RESPONSE "$detail" "gate-$(date -u '+%s')"; return 3;;
 esac
}
ck_commands(){
 cat <<'LIST'
Allowed command IDs (fixed argv, no shell interpolation):
  tests          python -m pytest -q tests
  compile        python -m compileall -q iris_core_runtime continuity_kernel
  git-status     git status --short --branch
  git-diff-check git diff --check
  backend-start   start the loopback-only existing IRIS/CK API on persistent Drive
  backend-status  read CK status and checkpoint-chain integrity
  backend-checkpoints read scoped CK checkpoints
  backend-ping    execute the read-only iris_ping capability through CK MCP
  backend-read-state read the scoped IRIS evidence state through CK MCP
  backend-live    probe public Render/Vercel backend health and public tool catalog
LIST
}
ck_run(){
 command_id=${1:-}; run_id=$(ck_id "${2:-run-$(date -u '+%Y%m%dT%H%M%SZ')-$$}")
 case "$command_id" in
  tests|compile|git-status|git-diff-check|backend-start|backend-status|backend-checkpoints|backend-ping|backend-read-state|backend-live) ;;
  *) ck_emit command_blocked BLOCKED "unknown_command_id=$(ck_safe "$command_id")" "$run_id" || true; echo "BLOCKED_COMMAND: $command_id" >&2; return 64;;
 esac
 workspace=${CK_WORKSPACE:-"$(pwd)"}
 case "$workspace" in /*) ;; *) echo CK_WORKSPACE_MUST_BE_ABSOLUTE >&2; return 64;; esac
 [ -d "$workspace" ] || { echo CK_WORKSPACE_NOT_FOUND >&2; return 66; }
 d=$(ck_dir); mkdir -p "$d/runs" || return 1
 output="$d/runs/$run_id.log"
 [ ! -e "$output" ] || { echo CK_RUN_ID_ALREADY_EXISTS >&2; return 73; }
 ck_emit command_started RUNNING "command_id=$command_id workspace=$workspace output=$output" "$run_id" || return 1
 case "$command_id" in
  tests) (cd "$workspace" && python -m pytest -q tests) > "$output" 2>&1 ;;
  compile) (cd "$workspace" && python -m compileall -q iris_core_runtime continuity_kernel) > "$output" 2>&1 ;;
  git-status) (cd "$workspace" && git status --short --branch) > "$output" 2>&1 ;;
  git-diff-check) (cd "$workspace" && git diff --check) > "$output" 2>&1 ;;
  backend-start) (cd "$workspace" && python3 "$script_dir/backend_bridge.py" start) > "$output" 2>&1 ;;
  backend-status) (cd "$workspace" && python3 "$script_dir/backend_bridge.py" status --scope "${CK_BACKEND_SCOPE:-default}") > "$output" 2>&1 ;;
  backend-checkpoints) (cd "$workspace" && python3 "$script_dir/backend_bridge.py" checkpoints --scope "${CK_BACKEND_SCOPE:-default}") > "$output" 2>&1 ;;
  backend-ping) (cd "$workspace" && python3 "$script_dir/backend_bridge.py" ping --scope "${CK_BACKEND_SCOPE:-default}") > "$output" 2>&1 ;;
  backend-read-state) (cd "$workspace" && python3 "$script_dir/backend_bridge.py" read-state --scope "${CK_BACKEND_SCOPE:-default}") > "$output" 2>&1 ;;
  backend-live) (cd "$workspace" && python3 "$script_dir/backend_bridge.py" live) > "$output" 2>&1 ;;
 esac
 rc=$?
 if [ "$rc" -eq 0 ]; then status=EXIT_0; else status="EXIT_$rc"; fi
 ck_emit command_completed "$status" "command_id=$command_id exit_code=$rc output=$output" "$run_id" || return 1
 printf 'RUN_ID=%s\nCOMMAND_ID=%s\nEXIT_CODE=%s\nOUTPUT_FILE=%s\n' "$run_id" "$command_id" "$rc" "$output"
 cat "$output"
 return "$rc"
}
case "${1:-help}" in
 init) ck_init;;
 emit) shift; ck_emit "$@";;
 gate) shift; ck_init && ck_gate "$@";;
 run) shift; ck_run "$@";;
 commands) ck_commands;;
 status) d=$(ck_dir); cat "$d/session.state" 2>/dev/null || true; tail -n 20 "$d/events.tsv" 2>/dev/null || true;;
 *) printf '%s\n' 'Usage: sh continuity-agent-runtime.sh {init|emit EVENT STATUS DETAIL [EVENT_ID]|gate EVENT DETAIL|run COMMAND_ID [RUN_ID]|commands|status}';;
esac
