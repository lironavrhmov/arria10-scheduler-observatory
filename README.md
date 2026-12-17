# Scheduler Observatory for Intel Arria 10

An experimental Linux scheduler and live observability application for the **Intel Arria 10 SoC, ARM Cortex-A9 (ARMv7)**. A small model running locally on the board chooses a queue preference and time slice; the kernel makes the actual scheduling decisions. The PC dashboard shows both decisions and execution on the board's monotonic clock.

**Research outcome:** the complete Round 2 experiment comprised 54 accepted final trials. No adaptive model consistently improved UDP wake-to-run p99 while retaining at least 95% of matched EEVDF compute throughput across every tested workload. The implementation provides a working platform for studying that trade-off; it is not a claim that AI scheduling universally beats EEVDF.

This repository contains project source, trained C model headers, kernel patches/configuration, workload profiles, tests, and documentation. Raw experiment recordings, build products, FPGA/boot images, toolchains, and local credentials are excluded. Historical results below summarize recorded board experiments; the underlying raw datasets are not distributed here.

## Architecture

```mermaid
flowchart LR
    Load[CPU workers + UDP receiver\noptional periodic and memory tasks] --> Kernel[Linux kernel\ntwo Round Robin queues]
    Kernel --> Trace[eBPF measurements\nactual switches and choices]
    Trace --> Model[Local controller on CPU 0\nfixed / linear / DT / GBT]
    Model -->|generation, queue, slice, TTL, origin| Kernel
    Trace --> Relay[Experiment runner and telemetry relay]
    Model --> Relay
    Relay --> UI[PC dashboard\nlive timeline and saved runs]
```

The baseline board ran `6.12.33-altera-g3234b1ed8956` with eBPF and BPF JIT enabled. The tested Altera ARM32 tree lacked the architecture support required for practical `sched_ext` deployment. Therefore, this project implements the policy in kernel C and uses eBPF for measurement. The experimental kernel identifies as `6.12.33-adaptive-v2+`.

### Scheduling policy

- An opt-in scheduling class manages experiment tasks in CPU and I/O queues, with Round Robin within each queue.
- A runnable task that exhausts its quantum returns to its queue's tail; blocked tasks re-enter on wakeup.
- Six model actions combine CPU/I/O preference with **250 µs, 1 ms, or 4 ms** slices.
- An independent **20 ms age guard** limits starvation. A periodic fair-class service reserve preserves service for ordinary tasks.
- Decisions carry a generation, TTL, and source. Stale or missing decisions use the kernel default; invalid controller metrics use the configured fixed backup.
- The optional fifth decision word identifies fixed, original model, retrained linear, decision tree, GBT, or invalid-metrics backup origins.

A model proposal, kernel acknowledgement, committed selection, and actual context switch are separate events. A committed selection can keep the same task running. Retained quanta preserve the generation that allocated them. See [the telemetry contract](round2/common/CONTRACT.md) and [trace layout](round2/kernel/trace-layout.json).

### Models and measurement

The original linear model is preserved for comparison. Round 2 additionally trains a linear model, decision trees, and gradient-boosted trees against the same six actions, using causal queue/wait/wakeup and recent performance features. Models predict latency, compute retention, processing time, and periodic misses with masks for unavailable targets. Fit, selection, and final workloads are kept separate; phase identifiers are not model inputs.

The collector measures actual scheduler choices, `sched_switch`, and UDP wake-to-first-CPU delay. Compact lossless choice records are decoded by the runner. Sequence gaps, perf-buffer losses, stale decisions, missing wake samples, and disconnected streams remain explicit.

### PC application

The dependency-free Python server and browser dashboard display:

- Connection, run ID, policy, phase and load.
- The actual thread execution timeline on CPU 1.
- Waiting/runnable queues and proposed queue/slice versus actual selections.
- UDP wake p50/p99 and sample count, packet processing, compute throughput, model CPU cost, periodic deadlines, and logical memory scan rate.
- Run recording, saved timeline review, and matched comparisons.

## Recorded Round 2 results

Preparation included 8 capture stress trials, 18 instrumentation-overhead trials, and 171 fit/selection trials. Final testing used six policies × three workload mixtures × three independent repetitions: **54 accepted trials and 486 phase/cycle results**. Connection-interrupted attempts were retained locally and retried under a documented link-event rule. Validation checked all 54 accepted summary hashes and 71 frozen inputs without mismatches.

All experiment tasks were pinned to **CPU 1**, with controller/collection on **CPU 0**. Mixtures were cumulative:

| Mixture | Tasks |
|---|---|
| Base | Two xorshift CPU workers plus blocking UDP receiver |
| Periodic | Base plus a 10 ms periodic task with a 3 ms deadline |
| Memory | Periodic mixture plus a 32 MiB array scanner |

Each final run repeated three cycles of burst, continuous, and sparse traffic, with 8 seconds per phase. The fixed reference selected CPU preference with a 1 ms slice. See [the final workload profile](round2/profiles/final_unseen_8s.json).

The following cells count phase results that **both reduced UDP p99 and retained ≥95% of matched EEVDF compute throughput**. Only comparisons with at least 20 UDP wake samples in each run enter the denominator.

| Policy | Base | Periodic | Memory | Compute-floor failures out of 81 phase results |
|---|---:|---:|---:|---:|
| Fixed CPU-first, 1 ms | 0/9 | 0/9 | 0/9 | 0 |
| Original model | 17/18 | 18/18 | 18/18 | 27 |
| Retrained linear | 0/10 | 0/17 | 0/11 | 12 |
| Decision tree | 10/16 | 0/9 | 0/9 | 3 |
| GBT | 3/18 | 0/14 | 0/15 | 13 |

The decision tree showed a useful base-workload trade-off, but no architecture met the objective consistently across all mixtures. Phases within one run are not independent repetitions. Independent p99 values were not averaged or pooled, and these observations do not establish statistical significance. A continuously runnable UDP receiver can produce zero wake events: its wake latency is unavailable, not zero.

Measured Cortex-A9 inference cost, including the benchmark loop overhead, was approximately:

| Model | CPU time per call |
|---|---:|
| Original model | 0.55 µs |
| Retrained linear | 3.12 µs |
| Decision tree | 2.22 µs |
| GBT | 16.48 µs |

Full instrumentation reduced median compute throughput by 1.53%–5.40%, depending on workload/phase. All final policies used matched instrumentation.

In guarded final windows there were **24,915 model updates**, **one controller backup update**, and **2,592,151 model applications while both queues had waiting tasks**. There were 287,815 model-driven queue changes versus the same-state fixed reference. Applications are selection occurrences, not unique updates or context switches; the reference is a one-step comparison rather than an alternative execution history.

## Repository map

| Path | Purpose |
|---|---|
| `round2/meta-adaptive-v2/` | Aggregate Yocto kernel patch and configuration |
| `round2/kernel/` | Kernel build helpers, runtime probe and trace format checker |
| `round2/measurement/` | CPU/UDP/periodic/memory workload, BPF collector and packet sender |
| `round2/control/` | Board controller, feature extraction, training/export and analysis |
| `round2/models/` | Trained C headers, including the preserved original model |
| `round2/scripts/` | Experiment runner, lossless decoder, provenance and comparison tools |
| `round2/profiles/` | Workload profiles for calibration and held-out final experiments |
| `round2/tests/` | Offline analysis, protocol, workload and provenance tests |
| `pc/` | Live server, frontend and frontend/backend tests |
| `common/`, `control/`, `measurement/`, `scripts/`, `meta-adaptive/` | Round 1 implementation and shared dependencies retained for compatibility |

Start with [build and run instructions](docs/BUILD-AND-RUN.md). The complete vendor kernel is not vendored: apply the aggregate patch to the documented Altera revision. Use either the Round 1 layer or the Round 2 layer, never both.

## Validation and scope

The ARM kernel and application binaries were built and tested on the board. The Round 2 runtime probe passed 53 checks, and the live trace format matched 46 fields. Patch reapplication and Yocto recipe parsing were checked; a fresh complete BitBake image build was not performed.

Board experiments used temporary RAM boot. Reboot/power loss returns to the persistent image. Hardware boot assets and raw recorded runs must be supplied separately to reproduce board execution or historical analysis. The source repository supports rebuilding the implementation and collecting new data; it cannot independently regenerate the historical training dataset from the published files.

See [licensing and third-party notices](NOTICE.md). Kernel changes retain their Linux licensing obligations. No independent license grant for the remaining project code is selected in this publication.

Offline regression checks are defined in [the GitHub Actions workflow](.github/workflows/source-checks.yml). Hardware acceptance still requires the Arria 10 board and cannot be inferred from CI alone.
