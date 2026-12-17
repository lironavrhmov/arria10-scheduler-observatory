#!/bin/bash
set -euo pipefail
BASE=$(cd "$(dirname "$0")" && pwd)
TMP=${YOCTO_TMP:-/workdir/gsrd-socfpga/arria10-ebpf-qspi-rootfs/tmp}
NATIVE="$TMP/work/arria10_ebpf-poky-linux-gnueabi/linux-socfpga-lts/6.12.33-lts+git/recipe-sysroot-native"
export PATH="$NATIVE/usr/bin/arm-poky-linux-gnueabi:$NATIVE/usr/bin:$NATIVE/bin:$TMP/sysroots-components/x86_64/gcc-cross-arm/usr/bin/arm-poky-linux-gnueabi:$PATH"
make -C "$BASE/source" O="$BASE/build" ARCH=arm CROSS_COMPILE=arm-poky-linux-gnueabi- olddefconfig
make -C "$BASE/source" O="$BASE/build" ARCH=arm CROSS_COMPILE=arm-poky-linux-gnueabi- -j8 zImage dtbs
