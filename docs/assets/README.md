# README visual assets

These illustrations explain the implemented system. Architecture and queue diagrams are conceptual; they do not fabricate measured execution traces.

| Asset | Source and meaning |
|---|---|
| `project-overview.svg` | Project identity, goal and recorded final-trial count |
| `system-architecture.svg` | Board/PC boundaries, control loop and telemetry |
| `two-queue-policy.svg` | Round Robin queues, actions and independent guards |
| `experiment-design.svg` | Calibration/freeze/final separation and final workload phases |
| `inference-cost.svg` | Rounded, measured Cortex-A9 gross CPU time per call, 64,000 calls/model |
| `dashboard-recorded-run.png` | Actual application screenshot using completed final-run telemetry; not live activity |

The screenshot was captured from the local dashboard in its normal completed-run view, at 1480 × 1050. It displays the final five-second measurement window from `c3_final_memory_final_unseen_8s_r01_legacy_retry01`. No fake data were injected. Full-run historical comparison results are summarized separately in `../RESULTS.md`. Recordings themselves are not distributed in this repository.

Regenerate the SVG diagrams with the Python standard library:

```bash
python3 docs/tools/render_diagrams.py
```

Regenerate the inference chart with Matplotlib:

```bash
python3 -m pip install matplotlib
python3 docs/tools/plot_inference.py
```

The chart uses documented rounded measurements, not newly collected performance data. Regenerating visual assets does not rerun the board experiment.
