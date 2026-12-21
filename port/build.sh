#!/usr/bin/env bash
set -eo pipefail
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cpus=$(nproc)
export GOMAXPROCS="${GOMAXPROCS:-$cpus}"
export NINJA_HIGHMEM_NUM_JOBS="${NINJA_HIGHMEM_NUM_JOBS:-1}"
export SISO_LIMITS="${SISO_LIMITS:-step=64,preproc=32}"
export GOMEMLIMIT="${GOMEMLIMIT:-5GiB}"
unset OFFICIAL_BUILD
cd "$1"
shift
[[ -s .repo/pjx110-vendor.json && -s device/oneplus/corvette/pjx110.mk ]]
source build/envsetup.sh
lunch pjx110-cur-userdebug > .repo/pjx110-lunch.log 2>&1 || {
    tail -45 .repo/pjx110-lunch.log
    exit 1
}
tail -25 .repo/pjx110-lunch.log
if [[ -n ${SOONG_PARTIAL_ANALYSIS:-} ]]; then
    expected=$(IFS=,; echo "$*")
    [[ $expected == "$SOONG_PARTIAL_ANALYSIS" && $SOONG_ONLY == true && $OUT_DIR == out-pjx110-module ]] ||
        { echo 'Partial analysis needs matching targets and isolated output'; exit 2; }
    if [[ ",$expected," == *,pjx110_generated_vendor_dlkm_image,* ]]; then
        SOONG_PARTIAL_ANALYSIS+=,pjx110_generated_device,vendor_dlkm-kernel_oneplus_sm8650-vendor_dlkm_lib_modules-0
    fi
    if [[ ",$expected," == *,pjx110_generated_vendor_boot_image,* ]]; then
        SOONG_PARTIAL_ANALYSIS+=,linker,e2fsck,fsck.f2fs,modprobe.vendor_ramdisk
    fi
    goals=()
    for module in "$@"; do
        case "$module" in
            pjx110_generated_system_dlkm_image|pjx110_generated_vendor_dlkm_image)
                part=${module#pjx110_generated_}
                goals+=("$OUT_DIR/soong/.intermediates/build/soong/fsgen/$module/android_common/${part%_image}.img")
                ;;
            *) goals+=("$module") ;;
        esac
    done
    log=.repo/pjx110-partial.log
    m -j"${BUILD_JOBS:-$cpus}" "${goals[@]}" > "$log" 2>&1 || { tail -60 "$log"; exit 1; }
    tail -10 "$log"
    exit 0
fi
for goal in "$@"; do
    log=".repo/pjx110-${goal}.log"
    m -j"${BUILD_JOBS:-$cpus}" "$goal" > "$log" 2>&1 || { tail -60 "$log"; exit 1; }
    tail -10 "$log"
done
