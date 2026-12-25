#!/usr/bin/env bash
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
top=$(realpath "$1")
report=$(realpath "$2")
bash "$here/partial_images.sh" "$top" pjx110_generated_system_dlkm_image pjx110_generated_vendor_dlkm_image
cp "$top/.repo/pjx110-partial.log" "$top/.repo/pjx110-dlkm.log"
PYTHONPATH="$here/../tools" python3 -B -m checks.check_dlkm "$top" "$top/out-pjx110-module" "$report"
