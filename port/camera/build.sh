#!/bin/bash
set -euo pipefail
src=$(cd "$(dirname "$0")" && pwd)
top=${CORVETTE_TOP:-$HOME/pjx110}
out_dir=${CORVETTE_OUT:-$HOME/out}
mkdir -p "$out_dir"
cd "$top"
export PATH="$PWD/prebuilts/jdk/jdk21/linux-x86/bin:$PWD/out/host/linux-x86/bin:$PATH"
jar="$PWD/prebuilts/sdk/36/public/android.jar"
work=$(mktemp -d .repo/camtest.XXXXXX)
trap 'rm -rf "$work"' EXIT
umask 077
key="$HOME/.corvette-camtest.p12"
if [[ ! -e "$key" ]]; then
    keytool -genkeypair -keystore "$key" -alias camtest -storepass android -keyalg RSA \
        -keysize 3072 -validity 3650 -dname "CN=Corvette Camera Test"
fi
javac -encoding UTF-8 --release 11 -classpath "$jar" -d "$work" "$src"/*.java
d8 --lib "$jar" --min-api 31 --output "$work" "$work"/dev/corvette/camtest/*.class
aapt2 link -I "$jar" --manifest "$src/AndroidManifest.xml" -o "$work/base.apk"
jar uf "$work/base.apk" -C "$work" classes.dex
zipalign -f 4 "$work/base.apk" "$work/aligned.apk"
apksigner sign --ks "$key" --ks-pass pass:android --out "$work/cam.apk" "$work/aligned.apk"
apksigner verify --print-certs "$work/cam.apk"
dest="$out_dir/Corvette-Camera-Test-v3.apk"
cp "$work/cam.apk" "$dest"
sha256sum "$dest"
