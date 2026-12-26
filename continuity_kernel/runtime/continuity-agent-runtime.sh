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
 printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" "$(ck_safe "$CK_SESSION")" "$seq" "$event" "$status" "$event_id" "$detail" >> "$d/events.t¶»§q«^