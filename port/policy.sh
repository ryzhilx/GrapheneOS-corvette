#!/usr/bin/env bash
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
top=$(realpath "$1")
python3 -B "$here/compat.py" "$top"
bash "$here/partial.sh" "$top" precompiled_sepolicy sepolicy_neverallows sepolicy.recovery \
    vendor_file_contexts_test vendor_property_contexts_test vendor_service_contexts_test \
    vendor_hwservice_contexts_test
cp "$top/.repo/pjx110-partial.log" "$top/.repo/pjx110-policy.log"
python3 -B "$here/check_policy.py" "$top/out-pjx110-module" "${2:-$top/.repo/pjx110-policy.json}"
