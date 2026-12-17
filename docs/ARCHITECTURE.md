# Scheduler, controller and telemetry

[← Project overview](../README.md)


- An opt-in scheduling class manages experiment tasks in CPU and I/O queues, with Round Robin within each queue.
- A runnable task that exhausts its quantum returns to its queue's tail; blocked tasks re-enter on wakeup.
- Six model actions combine CPU/I/O preference with **250 µs, 1 ms, or 4 ms** slices.
- An independent **20 ms age guard** limits starvation. A periodic fair-class service reserve preserves service for ordinary tasks.
- Decisions carry a generation, TTL, and source. Stale or missing decisions use the kernel default; invalid controller metrics use the configured fixed backup.
- The optional fifth decision word identifies fixed, original model, retrained linear, decision tree, GBT, or invalid-metrics backup origins.

A model proposal, kernel acknowledgement, committed selection, and actual context switch are separate events. A committed selection can keep the same task running. Retained quanta preserve the generation that allocated them. See [the telemetry contract](../round2/common/CONTRACT.md) and [trace layout](../round2/kernel/trace-layout.json).

### Models and measurement

The original linear model is preserved for comparison. Round 2 additionally trains a linear model, decision trees, and gradient-boosted trees against the same six actions, using causal queue/wait/wakeup and recent performance features. Models predict latency, compute retention, processing time, and periodic misses with masks for unavailable targets. Fit, selection, and final workloads are kept separate; phase identifiers are not model inputs.

The collector measures actual scheduler choices, `sched_switch`, and UDP wake-to-first-CPU delay. Compact lossless choice records are decoded by the runner. Sequence gaps, perf-buffer losses, stale decisions, missing wake samples, and disconnected streams remain explicit.


## Linux integration

The original board used `6.12.33-altera-g3234b1ed8956` with eBPF and BPF JIT enabled. The tested Altera ARM32 tree lacked the architecture support required for practical sched_ext deployment. Policy therefore lives in kernel C; eBPF measures behavior. The tested experimental release was `6.12.33-adaptive-v2+`.

The Round 2 Yocto patch is aggregate against the original vendor kernel. Do not combine it with the Round 1 patch. Runtime probes and actual trace-format validation are required before measurements. See [build instructions](BUILD-AND-RUN.md).
