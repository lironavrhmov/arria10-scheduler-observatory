#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
TMP=${YOCTO_TMP:-/workdir/gsrd-socfpga/arria10-ebpf-qspi-rootfs/tmp}
CC="$TMP/sysroots-components/x86_64/gcc-cross-arm/usr/bin/arm-poky-linux-gnueabi/arm-poky-linux-gnueabi-gcc"
BINUTILS="$TMP/sysroots-components/x86_64/binutils-cross-arm/usr/bin/arm-poky-linux-gnueabi"
SYSROOT="$TMP/work/arria10_ebpf-poky-linux-gnueabi/libbpf/1.5.0/recipe-sysroot"
export PATH="$(dirname "$CC"):$BINUTILS:$PATH"
"$CC" -B"$BINUTILS/arm-poky-linux-gnueabi-" --sysroot="$SYSROOT" -march=armv7-a -mfpu=neon -mfloat-abi=hard -O2 -Wall -Wextra -Werror -Wno-unused-function -Wno-misleading-indentation runtime_probe_v2.c -o runtime_probe_v2
file runtime_probe_v2
