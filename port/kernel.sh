#!/usr/bin/env bash
set -eo pipefail
[[ $# == 2 && -d $1/kernel/oneplus/sm8650 ]] || exit 2
top=$(realpath "$1")
src=$top/kernel/oneplus/sm8650
out=$top/out/sm8650
mkdir -p "$out"
export ARCH=arm64 LLVM="${LLVM:--18}" CROSS_COMPILE=aarch64-linux-gnu-
export KBUILD_BUILD_USER=builder KBUILD_BUILD_HOST=corvette
export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
args=(-C "$src" O="$out" CONFIG_OPLUS_DEVICE_DTBS=y CONFIG_CORVETTE_DTB=y)
test -r "$src/arch/arm64/boot/dts/vendor/oplus/corvette-23814-pineapple-overlay.dts"
case "$2" in
    config)
        make "${args[@]}" gki_defconfig vendor/pineapple_GKI.config vendor/oplus/pineapple_GKI.config \
            > "$out/config.log" 2>&1 || { tail -40 "$out/config.log"; exit 1; }
        grep -E '^CONFIG_(ARCH_PINEAPPLE|OPLUS_CHARGER|CFI_CLANG|ARM64_4K_PAGES|LTO_CLANG_THIN|CC_VERSION_TEXT)=' "$out/.config"
        grep -qx 'CONFIG_ARCH_PINEAPPLE=y' "$out/.config"
        grep -qx 'CONFIG_OPLUS_CHARGER=y' "$out/.config"
        ;;
    dtbs|Image|modules|headers)
        test -s "$out/.config"
        make "${args[@]}" -j"${KERNEL_JOBS:-$(nproc)}" "$2" > "$out/$2.log" 2>&1 || {
            grep -Ei 'error:|fatal:|no rule to make|undefined symbol' "$out/$2.log" | head -15 || true
            tail -15 "$out/$2.log"
            exit 1
        }
        tail -10 "$out/$2.log"
        if [[ $2 == Image ]]; then
            file "$out/arch/arm64/boot/Image"
            sha256sum "$out/arch/arm64/boot/Image"
        fi
        ;;
    *) exit 2 ;;
esac
