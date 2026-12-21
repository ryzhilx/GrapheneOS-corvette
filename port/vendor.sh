#!/usr/bin/env bash
set -eo pipefail
[[ $# == 2 && -d $1/device/oneplus/corvette && -d $2/odm ]] || exit 2
top=$(realpath "$1")
dump=$(realpath "$2")
cd "$top"
for target in corvette sm8650-common; do
    [[ ! -e vendor/oneplus/$target ]] || { echo "Existing vendor output: $target" >&2; exit 1; }
done
log="$top/vendor-extract.log"
[[ ! -d .repo ]] || log="$top/.repo/pjx110-extract.log"
(
    cd device/oneplus/corvette
    ./extract-files.py --skip-firmware "$dump"
) 2>&1 | tee "$log"
if grep -q 'Some files failed to process' "$log"; then
    echo "Vendor extraction failed" >&2
    exit 1
fi
for target in corvette sm8650-common; do
    for file in "$target-vendor.mk" BoardConfigVendor.mk Android.bp; do
        [[ -s vendor/oneplus/$target/$file ]] || { echo "Missing $target/$file" >&2; exit 1; }
    done
done
