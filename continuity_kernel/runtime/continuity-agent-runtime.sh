#!/bin/sh
# Observable event coordinator. It does not inspect or control model reasoning.
set -u
CK_HOME=${CK_HOME:-"./.continuity-runtime"}; CK_SESSION=${CK_SESSION:-"default"}
ck_safe(){ printf '%s' "${1:-}" | tr '\t\r\n' '   '; }
ck_id(){ v=$(printf '%s' "${1:-default}" | tr -c 'A-Za-z0-9._-' '_'); [ -n "$v" ] || v=default; printf '%s' "$v"; }
ck_dir(){ printf '%s/sessions/%s' "$CK_HOME" "$(ck_id "$CK_SESSION")"; }
ck_init(){ d=$(ck_dir); mkdir -p "$d" || return 1; [ -f "$d/events.tsv" ] || printf 'utc_time\tsession_id\tsequence\tevent\tstatus\tevent_id\tdetail\n' > "$d/events.tsv"; [ -f "$d/session.state" ] || printf 'session_id=%s\nstatus=ACTIVE\nsequence=0\n' "$(ck_safe "$CK_SESSION")" > "$d/session.state"; }
ck_emit(){
 event=$(ck_safe "${1:-WORK_EVENT}"); status=$(ck_safe "${2:-OBSERVED}"); detail=$(ck_safe "${3:-}"); event_id=$(ck_safe "${4:-}")
 ck_init || return 1; d=$(ck_dir); lock="$d/.event-lock"; tries=0
 until mkdir "$lock" 2>/dev/null; do tries=$((tries+1)); [ "$tries" -lt 100 ] || { echo EVENT_LOCK_TIMEOUT >&2; return 75; }; sleep 0.02; done
 seq=$(sed -n 's/^sequence=//p' "$d/session.state" | sed -n '1p'); case "$seq" in ''|*[!0-9]*) seq=0;; esac; seq=$((seq+1))
 printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$(ck_safe "$CK_SESSION")" "$seq" "$event" "$status" "$event_id" "$detail" >> "$d/events.tsv" || { rmdir "$lock" 2>/dev/null || true; return 1; }
 tmp="$d/session.state.tmp.$$"; printf 'session_id=%s\nstatus=%s\nsequence=%s\nlast_event=%s\nlast_event_id=%s\n' "$(ck_safe "$CK_SESSION")" "$status" "$seq" "$event" "$event_id" > "$tmp" && mv "$tmp" "$d/session.state"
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
case "${1:-help}" in
 init) ck_init;;
 emit) shift; ck_emit "$@";;
 gate) shift; ck_init && ck_gate "$@";;
 status) d=$(ck_dir); cat "$d/session.state" 2>/dev/null || true; tail -n 20 "$d/events.tsv" 2>/dev/null || true;;
 *) printf '%s\n' 'Usage: sh continuity-agent-runtime.sh {init|emit EVENT STATUS DETAIL [EVENT_ID]|gate EVENT DETAIL|status}';;
esac
