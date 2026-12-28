#!/usr/bin/env bash
set -eo pipefail
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
cpus=$(nproc)
export GOMAXPROCS="${GOMAXPROCS:-$cpus}"
export NINJA_HIGHMEM_NUM_JOBS="${NINJA_HIGHMEM_NUM_JOBS:-1}"
export SISO_LIMITS="${SISO_LIMITS:-step=64,preproc=32}"
export GOMEMLIMIT="${GOMEMLIMIT:-5GiB}"
unset OFFICIAL_BUILD
here=$(cd "$(dirname "$0")" && pwd)
cd "$1"
shift
[[ -s .repo/pjx110-vendor.json && -s device/oneplus/corvette/pjx110.mk ]]
[[ -s vendor/corvette/release-keys/avb_vbmeta.pem ]] || {
    echo 'Stage the release AVB keys in vendor/corvette/release-keys first'; exit 2;
}
[[ -s vendor/oneplus/pjx110-kernel/Image ]] || {
    echo 'Missing VA48 kernel inputs in vendor/oneplus/pjx110-kernel'; exit 2;
}
grep -aq 'corvette-va48' vendor/oneplus/pjx110-kernel/Image || {
    echo 'VA48 kernel inputs required; VA39 kernel must not be used'; exit 2;
}
grep -aq 'grapheneos_flags' vendor/oneplus/pjx110-kernel/Image || {
    echo 'Kernel is missing grapheneos_flags patch'; exit 2;
}
python3 -B build/make/tools/extract_kernel.py --input vendor/oneplus/pjx110-kernel/Image \
    --output-configs /dev/stdout | python3 -B "$here/../tools/release_user.py" verify-console
# Refresh generated ODM configuration even when reusing an existing checkout.
python3 -B "$here/../tools/compat.py" "$PWD"
source build/envsetup.sh
lunch pjx110-cur-user > .repo/pjx110-release-user-lunch.log 2>&1 || {
    tail -60 .repo/pjx110-release-user-lunch.log
    exit 1
}
tail -30 .repo/pjx110-release-user-lunch.log
for goal in "$@"; do
    log=".repo/pjx110-release-user-${goal}.log"
    m -j"${BUILD_JOBS:-$cpus}" "$goal" > "$log" 2>&1 || { tail -80 "$log"; exit 1; }
    tail -12 "$log"
done
