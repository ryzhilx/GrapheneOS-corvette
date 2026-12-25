#!/usr/bin/env bash
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
top=$(realpath "$1")
bash "$here/partial.sh" "$top" android.hardware.wifi-service hostapd wpa_supplicant \
    libwifi-hal-qcom libwifi-hal wpa_supplicant.conf
cp "$top/.repo/pjx110-partial.log" "$top/.repo/pjx110-wifi.log"
bash "$here/partial.sh" "$top" android.hardware.audio.service android.hardware.audio@7.1-impl \
    android.hardware.audio.effect@7.0-impl audio.primary.pineapple libar-pal libagm \
    sound_trigger.primary.pineapple libpalclient
cp "$top/.repo/pjx110-partial.log" "$top/.repo/pjx110-audio.log"
PYTHONPATH="$here/../tools" python3 -B -m checks.check_connectivity "$top" "$top/out-pjx110-module" "$2"
