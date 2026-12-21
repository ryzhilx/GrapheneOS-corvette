#!/bin/bash
set -euo pipefail
src=$(realpath "$(dirname "$0")")
export JAVA_HOME=${JAVA17_HOME:-/usr/lib/jvm/java-17-openjdk-amd64}
sdk=${ANDROID_SDK_ROOT:-$HOME/android-sdk}
top=${CORVETTE_TOP:-$HOME/pjx110}
out_dir=${CORVETTE_OUT:-$HOME/out}
mkdir -p "$out_dir"
bt="$sdk/build-tools/37.0.0"
jar="$sdk/platforms/android-37.0/android.jar"
libc="$top/out/target/product/corvette/apex/com.android.runtime/lib64/bionic/libc.so"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
mkdir -p lib/arm64-v8a
clang-18 --target=aarch64-linux-android35 -fuse-ld=lld-18 -fPIC -shared -nostdlib \
    -Wl,-z,defs,-soname,libcheck.so "$src/check.c" "$libc" -o lib/arm64-v8a/libcheck.so
"$JAVA_HOME/bin/javac" --release 11 -cp "$jar" -d . "$src/Check.java"
"$bt/d8" --lib "$jar" --min-api 35 --output . dev/corvette/va48check/*.class
"$bt/aapt2" link -I "$jar" --manifest "$src/AndroidManifest.xml" -o check.apk
"$JAVA_HOME/bin/jar" uf check.apk classes.dex lib
"$JAVA_HOME/bin/keytool" -genkeypair -keystore tmp.p12 -alias check -storepass android -keyalg RSA -validity 1 -dname CN=VA48Check
"$bt/apksigner" sign --ks tmp.p12 --ks-pass pass:android --out "$out_dir/VA48Check.apk" check.apk
