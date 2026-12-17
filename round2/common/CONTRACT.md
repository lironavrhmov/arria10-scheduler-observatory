# Round2 coordination contract (draft v2; freeze field layouts before build)
Access/board ownership remain in root AGENTS.md. All writes stay in container project.
Root owns exclusive board experimentation; agents build/inspect/analyze only until leased.
Preserve round1 evidence/model/archives. New code/artifacts use round2/ or named v2 files.

Envelope: v=2, run_id, source, seq per(source,cpu), kind, ts_ns board CLOCK_MONOTONIC decimal string. Readers retain v1 compatibility. Metadata records mixture/profile/repetition/split/policy/model hash and locked settings hash; no model may use phase identifier unless equivalent is genuinely available in deployment.

New kinds:
- scheduler_choice: emitted at actual core scheduler selection/commit point, not controller acknowledgement. Fields cpu, selection_id, prev_tid, selected_tid, selected_queue, running_tid, running_queue, runnable_cpu/io, waiting_cpu/io (exclude running), effective_slice_ns, remaining_ns, fresh_slice, decision_id, slice_decision_id, decision_received_ns, decision_age_ns, reason, reference_queue/reference_slice_ns, changed_queue/changed_slice, switched. Counterfactual is explicitly same-state one-step policy comparison, not an alternate complete execution history. Root/kernel agent finalizes exact tracepoint layout and reason enums with measurement agent.
- phase: phase_index/cycle_id/phase_name (sparse,burst,continuous), offered rates/bursts/work amount, phase interval and measurement inclusion/guard. Timestamp on board; sender clock never silently substituted for board clock.
- periodic_job: tid,release_id,release_ns,first_run_ns if available from BPF,finish_ns,deadline_ns,missed; preserve wake-to-run separately from release-to-finish.
- sample: existing raw metrics plus packet processing wall/CPU timing + sample counts, UDP received/drops, periodic completions/misses, memory_bytes/elapsed. Explicit valid flag and interval provenance.
Controller proposals, kernel receipt ACK, and scheduler_choice uses stay separate. Source-labelled fixed/learned/invalid-metrics fallback/no-feasible-prediction (latter still model-selected) counts are not conflated.

Kernel control: preserve enroll/4-field decision compatibility. Add optional decision-origin field if needed; reference fixed preference/slice configurable independently for actual same-state comparisons. Shared six actions remain queue{CPU,IO} x slice{250us,1ms,4ms}; no model-specific action advantage.

Experiments: staged mixtures base (2CPU+UDP), periodic (+short periodic deadline task), memory (+large-array scanner). Assign CPU/memory queue0, UDP/periodic queue1, all experiment threads CPU1; control/collector CPU0. Assignment frozen across policies for each mixture. Work amounts/rates first empirically calibrated, then frozen. Phase transitions, warmup/measurement/drain and per-stage cutoffs explicit. Repeated runs >=3/config where compared; deterministic randomized/counterbalanced order. Separate complete runs for fit, selection, final unseen profiles/sequences. Best fixed action locked from calibration before final testing. >=95% matched-phase EEVDF compute throughput is checked on measured outcomes, with all other task tradeoffs reported.

Store full logs + compact summary per run under round2/runs/RUN_ID; immutable raw files. Aggregate by run/phase/mixture; no pooled independent-trial p99 presented as repeatability. Summaries and shared contract are default agent context; failure reads bounded relevant log segments.

## Kernel actual-choice instrumentation (frozen layout v2)

Tracepoint `adaptive:scheduler_choice` is emitted by the final `__schedule`
`picked:` path under the rq lock, before updating rq->curr/context switch. It
includes same-task selections (`switched=0`). It is an actual core selection,
not a pick candidate, model proposal, receipt ACK, or proof of uninterrupted
CPU execution; `sched_switch` remains the actual context-switch timeline.
The snapshot's running task is the precommit physical current/prev task.

Tracefs ARM32 layout: common header8bytes, followed by sixteen contiguous u64
fields at offset8+8*i in this order:
`ts_ns,selection_id,decision_id,slice_decision_id,decision_received_ns,decision_age_ns,effective_slice_ns,remaining_ns,timer_ns,requested_slice_ns,reference_slice_ns,reference_effective_slice_ns,reference_remaining_ns,reference_id,wait_cpu_ns,wait_io_ns`.
Then26contiguous32-bit fields at offset136+4*i:
`cpu,prev_tid,selected_tid,selected_queue,running_tid,running_queue,runnable_cpu,runnable_io,waiting_cpu,waiting_io,fresh_slice,decision_used,origin,slice_origin,reason,reference_queue,reference_selected_tid,reference_fresh_slice,reference_reason,reference_valid,changed_queue,changed_slice,switched,queue_from_decision,slice_from_decision,first_use`.
TID and queue fields are signed s32; others are u32. Total trace entry240bytes.
Nonadaptive task queues are -1. Validate actual board tracefs format before
attaching an explicit-layout BPF reader. JSON encodes u64 clocks/IDs as decimal
strings. `selection_id` is a per-CPU instrumentation sequence, separate from
collector source sequence; gaps in either must not be silently hidden.

Reason bitmask: valid decision consulted1, expiredTTL2, no decision ever4,
age override8, requested queue empty16, ordinary-fair reserve32, higher class64,
no adaptive tasks128, other selection path256, retained quantum512,
same task selected1024. Reference reason uses applicable same bits; its
configured fixed action has no model/TTL semantics. These flags may combine.
`decision_id` and origin identify the exact coherent decision consulted by the
winning adaptive selection; expired decisions may remain identified but
`decision_used=0`. For selections outside that class, decision context is not
claimed as use. `queue_from_decision` means valid preference survived overrides
and nonempty checks. `slice_from_decision` means a fresh quantum was allocated
from that valid decision. `decision_used` is their OR. `first_use` marks the
first observed applied use of a generation on this CPU in the instrumented
stream; do not infer unseen uses during disabled instrumentation. Analyze
whole enabled epochs for receipt-to-first-use and distinguish both-runnable
versus both-waiting eligibility from the explicit counts.

`effective_slice_ns` is the selected task's full allocated quantum;
`remaining_ns` is its residual, `timer_ns` is the current timer arm bounded by
fair reserve. Preserved quantums keep `slice_decision_id` and `slice_origin`;
latest queue decision does not silently relabel an older quantum. Counts
`runnable_cpu/io` include a queued current task; `waiting_cpu/io` exclude the
precommit running task only if it is still on that adaptive queue. Top-level
legacy state q_cpu/q_io remain inclusive-running for frozen model compatibility.

Reference is a same-state one-step re-evaluation of configurable fixed queue
preference/slice with identical queue emptiness, age protection, RR head,
preserved quantum and reserve rules. It never mutates queues, time, or history.
`reference_valid` must be true before using change flags. `reference_slice_ns`
is configured requested fixed slice; effective/residual reference fields honor
already allocated quantums. changed_queue compares actual selected queue with
that reference; changed_slice compares full effective quantums. This is not a
counterfactual complete-run latency or throughput estimate.

Debugfs under `/sys/kernel/debug/adaptive`: existing enroll/state and four-field
decision remain compatible. Decision optionally accepts fifth numeric origin
0..5 (0fixed/legacy,1frozenv1linear,2retrainedlinear,3DT,4GBT,5invalid-metrics
fallback; no-feasible model prediction retains its model origin). State echoes
origin. `reference` accepts `QUEUE SLICE_NS` with queue0/1 and slice250us..4ms;
reference generation increments per accepted write. `instrument` accepts `0`
or `1` and optional CPU (default1when available), initially disabled. All control
writes are root/CAP_SYS_NICE only. State exposes snapshot_ns, gate/CPU/reference
and per-target cumulative selection/use/change counters. Instrumentation
metadata and reference computation are gated; policy semantics remain the v1
TTL, age, reserve and RR behavior whether logging is enabled or disabled.

Kernel clarification: reference_selected_tid is meaningful only if
reference_queue>=0; otherwise0 is unspecified, not an asserted idle choice.
Gate/reference counters describe enabled observed selections. Minimal gate
checks and retained-quantum provenance still exist when the gate is off; paired
on/off runs isolate the gated logging/reference path, not all v2-v1 differences.

## Measurement payloads (frozen v2)

The authoritative task registry is run_start.registry: `{tid,name,queue}` with
cpu0/cpu1/memory queue0 and udp/periodic queue1. Task names describe roles;
all these experiment TIDs run on CPU1, control/collector on CPU0.
`task_wait` has the same `{tid,wait_ns,cpu}` payload as `udp_wait`, for registered
non-UDP tasks. It records successful wake-to-first-sched_switch, not runnable
preemption or the periodic timer's requested release-to-finish response.

CPU1 UDP/periodic producers capture fixed binary records into bounded SPSC rings
with lock-free32-bit acquire/release heads. CPU0 drains and formats JSON; target
threads never wait for a telemetry pipe, stdio lock or formatter. Capture overflow
increments user_event_lost, emits a gap and invalidates affected metrics windows.
`udp_processing`: tid,packet_seq,packet_phase_index,packet_cycle_id,
offered_phase_at_processing,start_ns,finish_ns,wall_ns,cpu_ns,work_iterations,
sample_every. Wall/CPU clocks surround the configured work after recvmsg returns;
these exclude network transit and earlier socket residence. Raw timings are
sampled1/N; retain count and measured instrumentation overhead. Packet origin
phase can differ from the currently offered phase because of backlog.
`periodic_job`: tid,release_id,release_ns,first_user_ns,first_run_ns(null in the
user producer),finish_ns,deadline_ns,missed,work_iterations. BPF task_wait supplies
the independent actual wake-to-CPU event; offline release-to-first-CPU joining
uses each compatible wake once and never substitutes first_user for first CPU.

`phase` is stamped by CPU0 when UDP9001 receives and acknowledges the offered-load
marker: phase_index,cycle_id,phase_name,offered_rate_pps,offered_burst_packets,
work_iterations,phase_duration_ns,guard_ns. Packet9000 headers are five network-u32
words: magic0xa10e0002,sequence,phase_index,cycle_id,work_iterations. Sender
monotonic clocks are never treated as board clocks; marker RTT is retained.
Next acknowledged marker closes a phase; drain closes the last offered phase.
Analysis trims guard_ns at both phase edges. Phase IDs/offered workload settings
are offline metadata only, NEVER controller features.

Atomic `/tmp/a10-v2/workload.json` contains cumulative compute_total,udp_packets,
udp_drops(sequence gaps),udp_socket_drops(SO_RXQ_OVFL),udp_reordered,
periodic_completed,periodic_misses,memory_bytes(logical sequential read bytes),
timing_sample_count, three cumulative32-bin log2 histograms, registry,ts_ns,
start_ns,running,user_event_lost. Memory traffic is not claimed as physical DDR
bandwidth. Histograms feed online features only; offline phase p99s use raw
samples. Hist upper bounds and missing targets must not look like exact values.

Atomic `/tmp/a10-v2/stats.json` and collector sample events are phase-free:
ts_ns,elapsed_ns,workload_ts_ns,workload_elapsed_ns,window_valid,
compute_units,compute_units_per_s,udp_wait_p50_ns,udp_wait_p99_ns,udp_wait_count,
wakeups_delta(UDP observed wakes),udp_packets,udp_packets_delta,udp_packets_per_s,
udp_drops,udp_drops_delta,udp_socket_drops,udp_process_wall_p99_ns,
udp_process_cpu_p99_ns,timing_sample_count,timing_sample_every,
timing_quantile_method(log2_upper_bound),periodic_completed_delta,
periodic_misses_delta,periodic_response_p99_ns,memory_bytes_delta,
memory_bytes_per_s,lost_events,sequence_missing,window_overflow,bpf_enabled.
Empty observed-wake/timing targets are null, not zero. A continuous phase with
few wakes can still train compute, processing and deadline targets. Producer
counter intervals use workload_ts_ns/workload_elapsed_ns; UDP wait windows use
ts_ns/elapsed_ns. Both intervals must fit the phase/action guard when training.

Exact packet-origin delivery counters are also retained in the final workload
snapshot: packet_phase_counts entries `[phase_index,received,processed]`,
last_received_sequence,last_processed_sequence,packet_phase_counter_overflow.
The runner archives workload-final.json; the summary joins these exact origin
counts with sender per-phase sent counts and reports final-status board time and
actual post-offer drain duration. This is distinct from guarded current-phase
producer rates and sampled packet timing attribution. A sent-minus-received
final deficit includes trailing packets that sequence-gap counters can miss;
it is not asserted to be entirely network loss (unread socket backlog/in-flight
packets can also contribute). These phase counters never enter controller stats.

Calibration-only `explore` policy uses seeded balanced permutations of the six
constant actions in3s blocks, kernel origin0 (fixed block) and controller
`decision_source="exploration"`. Origin5 remains invalid-metrics fallback.
Exploration is never a final comparison arm. Exact applied source is recovered
by joining scheduler_choice.decision_id/slice_decision_id to controller proposals;
origin0 alone must not silently relabel exploration as a fixed comparison run.
The phase analyzer reports separate queue/new-slice/retained-slice source counts.

### Backlogged periodic release diagnostics
The periodic producer uses a fixed absolute release sequence and does not silently
skip overdue jobs. Under a poor scheduling policy, old releases can complete in
later offered phases. Existing `periodic_raw_jobs` / release-to-finish quantiles
still require both release and finish inside the same guarded phase and remain
the whole-job phase target. Separate diagnostics report finishes in the guard,
carry-in finishes released before the guard, and their explicitly completion-
attributed response p99. Release cohorts report nominal releases in the guard,
observed cohort completions/misses by end of run and unfinished cohort releases.
Unfinished releases are not silently treated as zero-latency successful jobs;
cohort quantiles over observed completions can be censored and must retain counts.
These retrospective diagnostics never enter causal controller features or training
labels. Choice summaries now include `decision_used_when_both_waiting` and exact
proposal-joined `applied_when_both_waiting_source_*`; origin alone is insufficient.
