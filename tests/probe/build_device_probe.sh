#!/bin/bash
set -euo pipefail
src=$(realpath "$(dirname "$0")")
top=${CORVETTE_TOP:-$HOME/pjx110}
export JAVA_HOME=${JAVA_HOME:-$top/prebuilts/jdk/jdk21/linux-x86}
sdk=${ANDROID_SDK_ROOT:-$HOME/android-sdk}
jar="$sdk/platforms/android-37.0/android.jar"
# Use the platform ASN.1 parser from the boot class path; don't ship a copy.
bc="$top/out/soong/.intermediates/external/bouncycastle/bouncycastle/android_common_apex31/combined/bouncycastle.jar"
out=$(realpath "${1:?Specify an output directory}")
mkdir -p "$out"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$JAVA_HOME/bin/javac" --release 17 -cp "$jar:$bc" -d "$work" \
    "$src/DeviceProbe.java" "$src/BootEvidence.java"
"$sdk/build-tools/37.0.0/d8" --lib "$jar" --lib "$bc" --min-api 35 \
    --output "$out/DeviceProbe.jar" "$work"/*.class
sha256sum "$out/DeviceProbe.jar"
