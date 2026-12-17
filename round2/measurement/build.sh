#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python3 ../scripts/artifact_manifest.py begin --group measurement
ROOT=$(cd ../.. && pwd)
TMP=${YOCTO_TMP:-/workdir/gsrd-socfpga/arria10-ebpf-qspi-rootfs/tmp}
NATIVE="$TMP/sysroots-components/x86_64/gcc-cross-arm/usr/bin/arm-poky-linux-gnueabi"
CC="$NATIVE/arm-poky-linux-gnueabi-gcc"
export PATH="$NATIVE:$TMP/sysroots-components/x86_64/binutils-cross-arm/usr/bin/arm-poky-linux-gnueabi:$PATH"
SYSROOT="$TMP/work/arria10_ebpf-poky-linux-gnueabi/libbpf/1.5.0/recipe-sysroot"
BPF="$TMP/sysroots-components/arria10_ebpf/libbpf/usr"
FLAGS=(-B"$TMP/sysroots-components/x86_64/binutils-cross-arm/usr/bin/arm-poky-linux-gnueabi/arm-poky-linux-gnueabi-" --sysroot="$SYSROOT" -march=armv7-a -mfpu=neon -mfloat-abi=hard -O2 -g -Wall -Wextra -Wno-misleading-indentation)
mkdir -p bin
"$CC" "${FLAGS[@]}" workload.c -pthread -o bin/workload-v2
if [ "${1:-}" = --workload-only ]; then rm -f build-manifest.json build-inputs.pending.json; file bin/workload-v2;exit;fi
export LD_LIBRARY_PATH="$ROOT/measurement/toolchain/root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
CLANG=${CLANG:-$ROOT/measurement/toolchain/root/usr/bin/clang-14}
"$CLANG" -O2 -g -target bpfel -mcpu=v1 -I/usr/include/x86_64-linux-gnu -I"$BPF/include" -c trace.bpf.c -o bin/trace-v2.bpf.o
"$CC" "${FLAGS[@]}" -I"$BPF/include" collector.c -L"$BPF/lib" -lbpf -lelf -lz -o bin/collector-v2
file bin/*

python3 ../scripts/artifact_manifest.py finish --group measurement
