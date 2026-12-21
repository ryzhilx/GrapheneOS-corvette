#!/usr/bin/env bash
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
top=$(realpath "$1")
shift
if [[ $# == 0 ]]; then
    set -- OPlusFrameworksResTarget OPlusSettingsProviderResTarget \
        OPlusSettingsResTarget OPlusSystemUIResTarget OPlusWifiResTarget \
        OPlusFrameworksResPhoneCommon DeviceAsWebcamResTarget FrameworksResTargetCommon \
        OPlusFrameworksResCommon OPlusSettingsResCommon OPlusSystemUIResCommon WifiResTarget \
        FrameworksResTargetPhone NfcResCommon_Sys SecureElementResTarget_Vendor NcmTetheringOverlay \
        FrameworksResGeneric SettingsProviderResGeneric CarrierConfigResCommon FrameworksResCommon \
        OPlusWifiResCommon SystemUIResCommon TelephonyResCommon WifiResCommon \
        libqtivibratoreffect.oplus.corvette libvndfwk_detect_jni.qti_vendor libstdc++_vendor
fi
export OUT_DIR=out-pjx110-module SOONG_ONLY=true
SOONG_PARTIAL_ANALYSIS=$(IFS=,; echo "$*")
export SOONG_PARTIAL_ANALYSIS
bash "$here/build.sh" "$top" "$@"
