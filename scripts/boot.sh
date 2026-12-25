#!/usr/bin/env bash
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
top=$(realpath "$1")
report=$(realpath "$2")
cd "$top"
bash "$here/partial_images.sh" "$top" pjx110_generated_boot_image pjx110_generated_dtbo_image \
    pjx110_generated_init_boot_image pjx110_generated_vendor_boot_image \
    init_first_stage modprobe_ramdisk snapuserd_ramdisk ramdisk-build.prop toolbox_ramdisk \
    vendor_ramdisk-device_oneplus_sm8650-common_init-vendor_ramdisk_first_stage_ramdisk-0
cp .repo/pjx110-partial.log .repo/pjx110-boot.log
PYTHONPATH="$here/../tools" python3 -B -m checks.check_boot "$top" out-pjx110-module "$report"
