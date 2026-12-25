#!/usr/bin/env bash
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$1"
[[ $(git -C host/dtc rev-parse HEAD) == c1197f56b8f468effbbf5e79feae353c4280e2ea ]]
[[ $(git -C host/libufdt rev-parse HEAD) == 70c20864187df19f3e7d358ca8436f77d61a3f39 ]]
[[ $(sha256sum "$here/../tools/merge_dtbs.py" | cut -d' ' -f1) == 72f0ae9714e00a98501b5dfd21af056e7bcb69c9541b7e9d61f8b895a6ce69e8 ]]
make -C host/dtc -j2 NO_PYTHON=1 NO_YAML=1 CFLAGS=-Wno-error=sign-compare \
    fdtoverlaymerge fdtoverlay fdtget fdtput
(
    cd host/libufdt
    cc -O2 -Iinclude -Isysdeps/include -I../dtc/libfdt \
        ufdt_*.c sysdeps/libufdt_sysdeps_posix.c tests/src/ufdt_overlay_test_app.c \
        tests/src/util.c ../dtc/libfdt/libfdt.a -o ufdt_apply_overlay
)
export PATH="$PWD/host/dtc:$PWD/host/libufdt:/usr/bin:/bin"
trees=$PWD/out/sm8650/arch/arm64/boot/dts/vendor
stage=$(mktemp -d "$PWD/out/dtb.XXXXXXXX")
mkdir "$stage"/{base,tech,merged}
echo "$stage"
(
    cd "$trees"
    cp */*.dtb */*.dtbo "$stage/base/"
    find . -mindepth 3 -type f \( -name '*.dtbo' -o -name '*.dtb' \) \
        -exec cp --parents '{}' "$stage/tech/" \;
)
python3 "$here/../tools/merge_dtbs.py" --base "$stage/base" --techpack "$stage/tech" --out "$stage/merged" \
    > "$stage/merge.log" 2>&1 || { tail -25 "$stage/merge.log"; exit 1; }
ls -lh "$stage/merged"
for overlay in "$stage"/merged/*corvette*.dtbo; do
    echo "$(basename "$overlay") msm: $(fdtget -tu "$overlay" / qcom,msm-id) hw: $(fdtget -tu "$overlay" / oplus,hw-id)"
done
if [[ -n ${2:-} ]]; then
    PYTHONPATH="$here/../tools" python3 -B -m checks.check_dt "$stage" "$2"
fi
