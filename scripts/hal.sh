#!/usr/bin/env bash
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
top=$(realpath "$1")
python3 -B "$here/../tools/compat.py" "$top"
bash "$here/partial.sh" "$top" \
    android.hardware.power-service-qti android.hardware.thermal-service.qti \
    android.hardware.health-service.qti android.hardware.boot-service.qti \
    vendor.qti.hardware.vibrator.service vendor.lineage.touch-service.oplus \
    android.hardware.nfc-service.nxp android.hardware.usb-service.qti android.hardware.usb.gadget-service.qti \
    android.hardware.sensors-service.multihal vendor.lineage.livedisplay-service.oplus \
    vendor.qti.hardware.memtrack-service android.hardware.security.keymint3-service.strongbox.nxp \
    android.hardware.weaver2-service.nxp \
    android.hardware.boot-service.qti.recovery android.hardware.health-service.qti_recovery
