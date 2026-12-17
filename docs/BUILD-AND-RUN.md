# Build, run, and collect a new experiment

Commands run in a Linux build environment with Python 3.10+, GCC, an ARMv7 hard-float cross compiler/sysroot, Clang with the BPF backend, and libbpf/libelf/zlib for the target. The dashboard uses the Python standard library. Model training additionally needs the versions in `round2/control/requirements.txt` and `dependencies.lock.txt`.

## Tested build environment

The original Yocto project supplied ARM tools and sysroots under:

```
/workdir/gsrd-socfpga/arria10-ebpf-qspi-rootfs/tmp
```

Set `YOCTO_TMP` to the equivalent prepared Yocto `tmp` directory. The tested layout uses GCC 14.3.0, libbpf 1.5.0 and Clang 14. The build scripts document the exact target and native sysroot subpaths. A different Yocto release may require adapting those paths.

```
export YOCTO_TMP=/path/to/prepared/yocto/tmp
export CLANG=/path/to/clang-with-bpf
./round2/measurement/build.sh
./round2/control/build.sh
./round2/kernel/build-runtime-probe.sh
```

Pretrained headers are already present; rebuilding the controller does not require fitting new models. Binaries and manifests generated during a build are ignored by Git.

## Kernel and Yocto

Use untouched Altera Linux revision:

```
3234b1ed89566a5e8b6c22c68bdfd36347174267
```

Find the vendor source through the `linux-socfpga-lts` recipe for your board. Copy the source tree into `round2/kernel/source`, then apply the aggregate patch once:

```
(cd round2/kernel/source && patch -p1 < ../../meta-adaptive-v2/recipes-kernel/linux/files/0001-sched-adaptive-v2-choice-trace.patch)
mkdir -p round2/kernel/build
cp round2/kernel/artifacts/kernel.config round2/kernel/build/.config
./round2/kernel/build-kernel.sh
```

Alternatively add `round2/meta-adaptive-v2` to your Yocto build's `BBLAYERS`, then build the matching `linux-socfpga-lts` recipe. Do not enable `meta-adaptive` v1 concurrently: v2 is an aggregate patch against the original source.

Use the correct board DTB and root filesystem from your own board distribution. They are not included. The tested U-Boot required a legacy wrapped ramdisk and TFTP port 69. Temporary test addresses were kernel `0x02000000`, DTB `0x04000000`, initrd `0x08000000`; validate the memory map and reserved regions for your hardware before use. The corresponding command was:

```
bootz 0x02000000 0x08000000 0x04000000
```

The project experiments did not flash storage or save a persistent U-Boot environment.

After boot, verify the kernel release, mount debugfs/tracefs as needed, run `runtime_probe_v2` as root with empty experiment queues, and capture the actual trace format:

```
cat /sys/kernel/tracing/events/adaptive/scheduler_choice/format > scheduler_choice.format
python3 round2/kernel/check_trace_format.py scheduler_choice.format
```

## Dashboard and board connection

The runner uses root SSH/SCP to the board. Configure trusted SSH host keys and network access first. The original experiment used a dedicated Ethernet link, board `192.168.100.51`, and PC `192.168.100.50`; adapt the scripts' board/network defaults for another setup. Only one experiment controller should own the board at a time.

Start the PC server from the repository root:

```
python3 pc/server.py --port 8765 --tcp-bind 127.0.0.1 --tcp-port 8766 \
  --runs evidence/runs --round2-runs round2/runs
```

Open http://127.0.0.1:8765/. The runner streams decoded board telemetry to the local receiver. If running the server inside a container, provide a suitable network configuration; host networking was used in the original experiments.

## New matched trials

Use fresh run IDs. For example, after the test kernel and measurement tools are ready:

```
python3 round2/scripts/run_experiment.py eevdf --run-id example_base_eevdf \
  --profile round2/profiles/final_unseen_8s.json --mixture base --split pilot \
  --action 2 --reference-action 2 --instrumentation full
python3 round2/scripts/run_experiment.py fixed --run-id example_base_fixed \
  --profile round2/profiles/final_unseen_8s.json --mixture base --split pilot \
  --action 2 --reference-action 2 --instrumentation full \
  --baseline-run-id example_base_eevdf
```

Policies `legacy`, `linear`, `dt`, `gbt`, and calibration-only `explore` are also available. The legacy model requires a positive `--legacy-floor` in compute units per second; calibrate it from matched EEVDF measurements. Fixed action 2 means CPU-first/1 ms; action 3 means I/O-first/1 ms. Keep workload, affinity, instrumentation and settings identical for matched comparisons. Review `--help` and the shared contract before running.

Each run creates `round2/runs/<run_id>/` with `settings.json`, `artifacts.json`, `profile.json`, complete source logs, decoded `events.jsonl`, and `summary.json`. Read the summary first. Preserve failed trials and investigate the relevant log segment rather than suppressing gaps.

## Training and analysis

Training must use new, real board recordings with whole runs separated into `fit` and `selection`; final evaluation data must remain untouched. Workload phase IDs are offline labels, not controller features. The generic pipeline is:

```
python3 round2/control/select_fixed.py --manifest YOUR_CORPUS.json --out YOUR_FIXED_LOCK.json
python3 round2/control/prepare_dataset.py --manifest YOUR_CORPUS.json --out YOUR_DATASET.jsonl
python3 round2/control/train_models.py --dataset YOUR_DATASET.jsonl --board-evidence YOUR_UNAME.txt --out YOUR_MODELS
python3 round2/control/verify_exports.py --models YOUR_MODELS --dataset YOUR_DATASET.jsonl --out YOUR_PARITY.json
```

Inspect each command's `--help`. A run manifest is generated by `round2/scripts/make_plan.py` from a workload config. The dataset assembler requires per-run summaries and event logs. The raw historical corpus is intentionally excluded from this source-only repository.

Offline analysis of your own collected trials:

```
python3 round2/scripts/analyze_run.py round2/runs/YOUR_RUN
python3 round2/scripts/analyze_comparison.py --manifest YOUR_RUN_MANIFEST.json \
  --output YOUR_COMPARISON
```

Do not replace absent wake samples with zero. Keep individual repetition p99 values and sample counts; three cycles inside one run do not create three independent trials.

## Offline tests

Tests do not require board access unless explicitly stated. Selected portable checks:

```
python3 -m unittest discover -s pc -p 'test_v2_server.py'
python3 -m unittest discover -s round2/tests -p 'test_choice_wire.py'
python3 -m unittest discover -s round2/control -p 'test_models.py'
```

Some archival regression cases expect locally recorded evidence and will skip or need their original fixtures. No CI result substitutes for actual ARM board validation.

Frontend regressions emit JavaScript; execute them with Node.js:

```
set -o pipefail
python3 pc/test_frontend.py | node
python3 pc/test_v2_frontend.py | node
```

The GitHub workflow runs these offline checks. Its first execution must be reviewed after publication; local verification of ARM builds is recorded separately from CI.
