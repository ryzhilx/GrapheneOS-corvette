#!/usr/bin/env bash
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
top=$(realpath "$1")
python3 -B "$here/../tools/compat.py" "$top"
bash "$here/partial.sh" "$top" vendor.qti.hardware.display.composer-service \
    vendor.qti.hardware.display.allocator-service vendor.qti.hardware.display.demura-service \
    android.hardware.graphics.mapper@4.0-impl-qti-display framework_compatibility_matrix.device.xml \
    checkvintf assemble_vintf host_init_verifier
cp "$top/.repo/pjx110-partial.log" "$top/.repo/pjx110-display.log"
