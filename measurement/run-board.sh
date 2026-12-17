#!/bin/sh
# Run ON BOARD. Sender is external and must start after collector run_start.
set -eu
POLICY=${1:?eevdf|fixed|adaptive}; RUN=${2:?run_id}; SECONDS=${3:-60}
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
case "$POLICY" in eevdf) ENROLL=;; fixed|adaptive) ENROLL=--enroll;; *) exit 2;; esac
case "$RUN" in *[!a-zA-Z0-9_-]*|'') echo invalid_run_id >&2;exit 2;; esac
WORK_PID= COLLECT_PID=
cleanup(){ [ -z "$WORK_PID" ] || kill "$WORK_PID" 2>/dev/null || true; [ -z "$COLLECT_PID" ] || kill "$COLLECT_PID" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
rm -f /tmp/adaptive-go /tmp/adaptive-workload.json /tmp/adaptive-stats.json
"$DIR/workload" --workers 2 --cpu 1 --seconds "$SECONDS" --start-file /tmp/adaptive-go $ENROLL >"$DIR/$RUN.workload.log" 2>&1 & WORK_PID=$!
i=0
while [ ! -s /tmp/adaptive-workload.json ]; do
 kill -0 "$WORK_PID" 2>/dev/null || { cat "$DIR/$RUN.workload.log" >&2;exit 2; }
 i=$((i+1));[ "$i" -lt 100 ] || exit 2;sleep 0.1
done
"$DIR/collector" --object "$DIR/trace.bpf.o" --run-id "$RUN" --policy "$POLICY" --seconds "$((SECONDS+2))" >"$DIR/$RUN.jsonl" 2>"$DIR/$RUN.collector.log" & COLLECT_PID=$!
i=0
while ! grep -q '"kind":"run_start"' "$DIR/$RUN.jsonl";do
 kill -0 "$COLLECT_PID" 2>/dev/null || { cat "$DIR/$RUN.collector.log" >&2;exit 2; }
 i=$((i+1));[ "$i" -lt 100 ] || exit 2;sleep 0.1
done
printf '%s\n' 'BPF_ATTACHED_READY_FOR_SENDER' >&2
touch /tmp/adaptive-go
wait "$WORK_PID"; WORK_PID=
wait "$COLLECT_PID"; COLLECT_PID=
