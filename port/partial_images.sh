#!/usr/bin/env bash
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
top=$(realpath "$1")
shift
cd "$top"
case "${1:-}" in
    pjx110_generated_boot_image|pjx110_generated_system_dlkm_image) ;;
    *) echo "Expected isolated boot or DLKM images" >&2; exit 2 ;;
esac
tmp=$(mktemp -d .repo/pjx110-uffd.XXXXXXXX)
trap 'rm -rf "$tmp"' EXIT
python3 -B build/make/tools/extract_kernel.py --input vendor/oneplus/pjx110-kernel/Image \
    --output-configs "$tmp/config" --output-release "$tmp/release"
grep -qx 'CONFIG_USERFAULTFD=y' "$tmp/config"
grep -q MREMAP_DONTUNMAP kernel/oneplus/sm8650/mm/mremap.c
PYTHONPATH=build/soong/scripts python3 -B - "$tmp/release" <<'PY'
import sys
from uffd_gc_utils import should_enable_uffd_gc
if not should_enable_uffd_gc(sys.argv[1]):
    raise SystemExit("Check kernel support for UFFD GC")
PY
OVERRIDE_ENABLE_UFFD_GC=true bash "$here/partial.sh" "$top" "$@"
