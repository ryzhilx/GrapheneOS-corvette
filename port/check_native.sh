#!/usr/bin/env bash
set -euo pipefail
cd "$1"
clang=prebuilts/clang/host/linux-x86/clang-r596125/bin/clang++
pkg=vendor/qcom/opensource/core-utils-vendor/fwk-detect
out=$(mktemp -d .repo/pjx110-native.XXXXXXXX)
args=(--target=aarch64-linux-android36 -fPIC -std=gnu++20 -nostdinc++ -nostdlibinc
      -Isystem/logging/liblog/include -isystem bionic/libc/include
      -isystem bionic/libc/kernel/uapi -isystem bionic/libc/kernel/uapi/asm-arm64
      -isystem bionic/libc/kernel/android/uapi)
"$clang" "${args[@]}" -I"$pkg" -Ilibnativehelper/include_jni -Isystem/core/libutils/include \
    -Isystem/core/libcutils/include -Isystem/core/libutils/binder/include -Isystem/libbase/include \
    -isystem external/libcxx/include -c "$pkg/jni/com_qualcomm_qti_VndFwkDetect.cpp" -o "$out/fwkd.o"
readelf -Ws "$out/fwkd.o" | grep -E 'GLOBAL +DEFAULT +[0-9]+ JNI_OnLoad$'
for src in __cxa_guard __cxa_pure_virtual new; do
    "$clang" "${args[@]}" -Ibionic/libc -Ibionic/libstdc++/include -Ibionic/libc/async_safe/include \
        -c "bionic/libc/bionic/$src.cpp" -o "$out/$src.o"
done
for obj in "$out"/*.o; do
    file "$obj" | grep 'ELF 64-bit .*relocatable, ARM aarch64'
done
