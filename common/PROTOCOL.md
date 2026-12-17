# Adaptive scheduler interface v1
All board event clocks are CLOCK_MONOTONIC, ns represented as JSON decimal strings.
Events: v=1, run_id, source, seq (per source and cpu), kind, ts_ns.
A model_decision is a proposal, never evidence of actual task execution. Only sched_switch identifies actual dispatch. Missing sequences/perf loss and disconnects are explicit gaps.
Policies: eevdf, fixed, adaptive; calibration is marked calibrate and excluded from acceptance.
Kernel debugfs /sys/kernel/debug/adaptive:
- enroll: write `tid queue` where 0=compute,1=IO,-1=restore SCHED_OTHER.
- decision: write `generation preferred_queue slice_ns ttl_ms`.
- state: JSON q_cpu,q_io,wait_cpu_ns,wait_io_ns,wakeups,generation,preferred_queue,slice_ns,stale,overrides; per-CPU detail allowed.
Kernel validates inputs, stamps arrival itself, limits slice to250us..4ms and TTL<=1000ms; default alternate nonempty queues at1ms after expiry. Independent20ms queue age override and bounded service for ordinary fair tasks. Per-task RR service depends on queue size; no absolute task bound is claimed.
Fixed comparison: prefer IO,1ms, same fairness/expiry protections as adaptive.
Success: measured UDP wake->first-run p99 decreases, compute throughput >=95% measured EEVDF. Same affinity/load/measurement all three modes; report every result, including regressions.
Model must be fit from board data with training/held-out run IDs and hash. Untrained fixtures cannot run adaptive acceptance.

Run evidence: canonical evidence/runs/RUN_ID/{events.jsonl,source stdout/stderr,settings.json,summary.json}. Read summary first. Calibration can have valid telemetry while excluded from acceptance. Full raw streams are immutable evidence; use existing analyzer for cutoff/producer timing and raw-event quantiles. Queue counts include the running enrolled task.
