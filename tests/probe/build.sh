#!/bin/bash
set -euo pipefail
src=$(realpath "$(dirname "$0")")
export JAVA_HOME=${JAVA17_HOME:-/usr/lib/jvm/java-17-openjdk-amd64}
sdk=${ANDROID_SDK_ROOT:-$HOME/android-sdk}
jar="$sdk/platforms/android-37.0/android.jar"
bt="$sdk/build-tools/37.0.0"
out_dir=${CORVETTE_OUT:-$HOME/out}
mkdir -p "$out_dir"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
"$JAVA_HOME/bin/javac" --release 11 -cp "$jar" -d . "$src/Probe.java"
"$bt/d8" --lib "$jar" --min-api 35 --output . dev/corvette/probe/*.class
"$bt/aapt2" link -I "$jar" --manifest "$src/AndroidManifest.xml" -o probe.apk
"$JAVA_HOME/bin/jar" uf probe.apk classes.dex
"$JAVA_HOME/bin/keytool" -genkeypair -keystore tmp.p12 -alias probe -storepass android -keyalg RSA -validity 1 -dname CN=Probe
"$bt/apksigner" sign --ks tmp.p12 --ks-pass pass:android --out "$out_dir/Probe.apk" probe.apk
