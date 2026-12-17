# Scheduler Observatory

### Adaptive Linux scheduling you can observe on real hardware

![Scheduler Observatory: local AI decisions, kernel scheduling, visible execution](docs/assets/project-overview.svg)

[![Source checks](https://github.com/lironavrhmov/arria10-scheduler-observatory/actions/workflows/source-checks.yml/badge.svg)](https://github.com/lironavrhmov/arria10-scheduler-observatory/actions/workflows/source-checks.yml)
![Platform: Intel Arria 10](https://img.shields.io/badge/Platform-Intel%20Arria%2010-1777B8)
![CPU: ARM Cortex-A9](https://img.shields.io/badge/CPU-ARM%20Cortex--A9-1D8995)
![Kernel: Linux 6.12](https://img.shields.io/badge/Kernel-Linux%206.12-DA9E35)

**Can a small model running on an embedded board reduce the time a UDP thread waits for CPU, while preserving compute throughput?**

We built an experimental kernel scheduler, a local model controller, measurable workloads, and a PC dashboard to answer that question on the **Intel Arria 10 SoC / ARM Cortex-A9**. The model chooses a queue preference and time slice. The kernel controls task scheduling. The dashboard makes their behavior visible on one board-clock timeline.

**Explore:** [The problem](#1-the-problem) · [Our approach](#2-our-approach) · [Dashboard](#3-see-what-actually-ran) · [Experiment](#4-how-we-tested-it) · [Results](#5-what-we-learned) · [Get started](#6-build-and-explore)

> **Research result:** all 54 final trials completed, but no adaptive model consistently reduced UDP p99 while retaining ≥95% of matched EEVDF compute throughput across every workload. We report both improvements and regressions.

## 1. The problem

A CPU-heavy task and a packet receiver can compete for the same processor. Favoring the receiver may improve responsiveness but take CPU time from computation. Favoring computation may preserve throughput while increasing packet-thread waiting time.

Our goal was to **measure and control that trade-off**, using EEVDF as the baseline.

| Question | What we measure |
|---|---|
| Does UDP receive CPU soon after waking? | Wake-to-first-CPU p50, p99 and sample count |
| How much compute work is preserved? | Work units/second against matched EEVDF; ≥95% required |
| Did the model actually influence scheduling? | Proposed decision → kernel receipt → committed selection |
| What did we pay for adaptation? | Model CPU cost, instrumentation cost and other task performance |

## 2. Our approach

![System architecture: experiment core, local controller, eBPF telemetry and PC dashboard](docs/assets/system-architecture.svg)

*Figure 1 — The control loop runs on the board. Ethernet transports measurements to the PC; the PC is not the scheduling controller.*

The implementation has three parts:

1. **Kernel scheduler:** controls queue entry, next-task selection and task quanta.
2. **Local controller:** uses recent queue/wait/wakeup and performance measurements to select an action.
3. **Observability pipeline:** records what the model requested, what the kernel accepted, and which thread actually ran.

The tested Altera ARM32 tree lacked the architecture support required for practical `sched_ext` deployment. We implemented the policy in **kernel C**, packaged it as a **Yocto layer patch**, and used **eBPF for measurement**. The experimental kernel was `6.12.33-adaptive-v2+`.

### Two queues, six actions

![Two Round Robin queues feed a shared CPU, subject to model preference and independent safeguards](docs/assets/two-queue-policy.svg)

*Figure 2 — Tasks rotate within their own queue. Model preference is subject to kernel state, starvation guards and retained quanta.*

| Model output | Available choices |
|---|---|
| Preferred queue | CPU or I/O |
| Requested time slice | 250 µs, 1 ms or 4 ms |
| Action space | Six queue/slice combinations |

An independent **20 ms age guard**, stale-decision defaults, and a periodic fair-class service reserve provide safeguards. Runnable tasks return to their queue's tail when their slice expires; blocked tasks re-enter after waking.

The original model, retrained linear model, decision tree and GBT share the same action space. [Read the kernel and telemetry details →](docs/ARCHITECTURE.md)

## 3. See what actually ran

![Scheduler Observatory displaying a completed, recorded Arria 10 experiment](docs/assets/dashboard-recorded-run.png)

*Figure 3 — Screenshot of the application displaying real recorded board telemetry from a completed final run. This is a historical view, not a currently running experiment. Its rolling metrics describe the displayed window, not the complete final comparison.*

The dashboard connects scheduling decisions to measured behavior:

| View | What it explains |
|---|---|
| Thread timeline | Which experiment thread actually occupied CPU 1, and when |
| Queue and decision tracks | Waiting tasks, preferred queue, requested slice and committed choices |
| Latency and throughput | UDP p50/p99/sample count alongside compute work per second |
| Model and task cost | Inference CPU, packet processing, periodic deadlines and memory scan rate |
| Saved runs and gaps | Historical comparisons, missing events and connection state |

**A model proposal is not proof of execution.** Acknowledgements, committed selections and context switches are separate events. A committed selection may keep the same thread running; a retained quantum can belong to an earlier model update.

## 4. How we tested it

![Experiment process: fit and selection, frozen models, then 54 held-out final trials](docs/assets/experiment-design.svg)

*Figure 4 — Models and fixed settings were frozen before final evaluation. Three cycles inside one run are not three independent trials.*

### Workloads on one shared core

All experiment tasks competed on **CPU 1**. The controller and collection ran on **CPU 0**. Workloads were cumulative:

| Mixture | Tasks competing on CPU 1 |
|---|---|
| **Base** | Two xorshift CPU workers + blocking UDP receiver |
| **Periodic** | Base + a 10 ms periodic task with a 3 ms deadline |
| **Memory** | Periodic + a scanner over a 32 MiB array |

The final profile repeated burst, continuous and sparse UDP phases, each lasting 8 seconds, over three cycles. [Inspect the exact workload profile →](round2/profiles/final_unseen_8s.json)

### Comparison and validation

| Preparation | Final evaluation |
|---|---|
| 8 capture stress trials | 6 policies: EEVDF, fixed, original model, linear, DT and GBT |
| 18 instrumentation-overhead trials | 3 workload mixtures |
| 171 fit/selection trials | 3 independent repetitions per policy/mixture |
| Separate fit, selection and held-out workloads | **54 accepted trials · 486 phase/cycle results** |

The same affinity, load and measurement method were used for matched policy comparisons. Interrupted network attempts were retained and retried under a documented link-event rule. Final validation checked 54 summary hashes and 71 frozen inputs without mismatches.

## 5. What we learned

**The scheduling mechanism worked, and models received real opportunities to change task order. The performance benefit depended on workload and policy.**

The table counts phase results that **both improved UDP p99 and retained ≥95% compute throughput**. Denominators contain only comparisons with at least 20 UDP wake samples in both runs.

| Policy | Base | Periodic | Memory | Compute-floor failures¹ |
|---|---:|---:|---:|---:|
| Fixed CPU-first, 1 ms | 0/9 | 0/9 | 0/9 | 0 |
| Original model | 17/18 | 18/18 | 18/18 | 27 |
| Retrained linear | 0/10 | 0/17 | 0/11 | 12 |
| Decision tree | 10/16 | 0/9 | 0/9 | 3 |
| GBT | 3/18 | 0/14 | 0/15 | 13 |

¹ Out of 81 phase/cycle results per policy. These are not 81 independent trials.

- **Fixed scheduling** preserved compute throughput but did not achieve the combined goal.
- **The original model** frequently improved UDP responsiveness but violated the compute floor in 27 phases.
- **The decision tree** showed useful base-workload behavior, with fewer compute violations than the other adaptive models; this did not generalize across all mixtures.
- **Linear and GBT** did not establish a general improvement.

Missing wake samples remain unavailable. A continuously runnable UDP receiver may produce no wake events; that does not mean zero latency. Independent p99 values were not averaged or pooled, and these observations do not establish statistical significance.

### Model cost is small; policy quality still matters

![Measured gross CPU time per inference on Cortex-A9](docs/assets/inference-cost.svg)

*Figure 5 — Recorded Cortex-A9 benchmark, 64,000 calls per model. Values include benchmark-loop overhead. Inference speed alone does not establish better scheduling.*

Full instrumentation reduced median compute throughput by **1.53%–5.40%**, depending on phase/workload. All final policies used matched instrumentation.

### Did the model have a chance to matter?

| Guarded final-window count | Observed |
|---|---:|
| Model updates | **24,915** |
| Controller backup updates | **1** |
| Model applications with waiting tasks in both queues | **2,592,151** |
| Model-driven queue changes versus the same-state fixed reference, with both queues waiting | **287,815** |

Applications are scheduler-selection occurrences, not unique model updates or context switches. The fixed reference evaluates the same current state; it does not simulate an alternative execution history.

[Read the detailed results and interpretation →](docs/RESULTS.md)

## 6. Build and explore

The repository includes **project source, model C headers, kernel patches/configuration, workload profiles, tests, and documentation assets**. Vendor kernel trees, toolchains, boot images, raw run recordings and credentials are excluded.

### Start the PC dashboard

```bash
python3 pc/server.py --port 8765 --tcp-bind 127.0.0.1 --tcp-port 8766 \
  --runs evidence/runs --round2-runs round2/runs
```

Open **http://127.0.0.1:8765/**. An empty checkout waits for telemetry; the dashboard screenshot above was captured using recordings retained in the original experiment environment.

### Choose your next step

| Goal | Guide or source |
|---|---|
| Build the ARM tools and kernel | [Build and run guide](docs/BUILD-AND-RUN.md) |
| Understand the control interface | [Telemetry contract](round2/common/CONTRACT.md) |
| Inspect the scheduler changes | [Aggregate Yocto patch](round2/meta-adaptive-v2/recipes-kernel/linux/files/0001-sched-adaptive-v2-choice-trace.patch) |
| Train and export models from your own recordings | [Training pipeline](round2/control/train_models.py) |
| Check software behavior offline | [CI workflow](.github/workflows/source-checks.yml) |
| Regenerate the README illustrations | [Asset sources](docs/assets/README.md) |

## 7. Find your way around the source

```text
round2/
├── meta-adaptive-v2/  Kernel patch and Yocto configuration
├── kernel/            Build helpers, runtime probe, trace layout
├── measurement/       Workloads, UDP sender and eBPF collector
├── control/           Controller, training, export and analysis
├── models/            Trained C headers
├── scripts/           Runner, decoder and comparison tools
├── profiles/          Calibration and final workload profiles
└── tests/             Offline regression tests
pc/                    Dashboard server, frontend and tests
docs/                  Build guide, architecture, results and visuals
```

Root-level `common/`, `control/`, `measurement/`, `scripts/` and `meta-adaptive/` retain Round 1/shared dependencies. Use either the v1 or v2 kernel layer, never both.

## 8. Reproducibility and scope

- The ARM kernel and tools were built and tested on the board. The runtime probe passed **53 checks** and the live trace format matched **46 fields**.
- Patch reapplication and Yocto recipe parsing were checked. A fresh complete BitBake image build was not performed.
- Experiments used temporary RAM boot; reboot returns to the persistent image. Boot assets must come from your board distribution.
- Raw historical recordings are not published. This repository supports rebuilding the implementation and collecting new measurements; it cannot recreate the historical training dataset from source alone.
- GitHub Actions checks software behavior. Hardware acceptance requires an actual Arria 10 board.

See [licensing and third-party notices](NOTICE.md). Existing kernel/SPDX licensing obligations are retained; no additional standalone license for the remaining project code has been selected.
