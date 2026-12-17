#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
TMP=${YOCTO_TMP:-/workdir/gsrd-socfpga/arria10-ebpf-qspi-rootfs/tmp}
NATIVE="$TMP/sysroots-components/x86_64/gcc-cross-arm/usr/bin/arm-poky-linux-gnueabi"
CC="$NATIVE/arm-poky-linux-gnueabi-gcc"
export PATH="$NATIVE:$TMP/sysroots-components/x86_64/binutils-cross-arm/usr/bin/arm-poky-linux-gnueabi:$PATH"
SYSROOT="$TMP/work/arria10_ebpf-poky-linux-gnueabi/libbpf/1.5.0/recipe-sysroot"
BPF="$TMP/sysroots-components/arria10_ebpf/libbpf/usr"
export LD_LIBRARY_PATH="$PWD/toolchain/root/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
CLANG=${CLANG:-$PWD/toolchain/root/usr/bin/clang-14}
mkdir -p bin
"$CLANG" -O2 -g -target bpfel -mcpu=v1 -I/usr/include/x86_64-linux-gnu -I"$BPF/include" -c trace.bpf.c -o bin/trace.bpf.o
FLAGS=(-B"$TMP/sysroots-components/x86_64/binutils-cross-arm/usr/bin/arm-poky-linux-gnueabi/arm-poky-linux-gnueabi-" --sysroot="$SYSROOT" -march=armv7-a -mfpu=neon -mfloat-abi=hard -O2 -g -Wall -Wextra -Wno-misleading-indentation)
"$CC" "${FLAGS[@]}" -I"$BPF/include" collector.c -L"$BPF/lib" -lbpf -lelf -lz -o bin/collector
"$CC" "${FLAGS[@]}" workload.c -pthread -o bin/workload
if [ -f ../control/controller.c ]; then "$CC" "${FLAGS[@]}" ../control/controller.c -lm -o bin/controller; fi
file bin/*
