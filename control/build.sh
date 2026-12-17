#!/bin/bash
set -eu
cd "$(dirname "$0")"
PROJECT=/workdir/gsrd-socfpga/arria10-ebpf-qspi-rootfs/tmp
CC="$PROJECT/sysroots-components/x86_64/gcc-cross-arm/usr/bin/arm-poky-linux-gnueabi/arm-poky-linux-gnueabi-gcc"
SYSROOT="$PROJECT/work/arria10_ebpf-poky-linux-gnueabi/libbpf/1.5.0/recipe-sysroot"
BINUTILS="$PROJECT/sysroots-components/x86_64/binutils-cross-arm/usr/bin/arm-poky-linux-gnueabi"
export PATH="$(dirname "$CC"):$BINUTILS:$PATH"
"$CC" -B"$BINUTILS/arm-poky-linux-gnueabi-" --sysroot="$SYSROOT" -march=armv7-a -mfpu=neon -mfloat-abi=hard -O2 -Wall -Wextra -Werror controller.c -o controller
file controller
