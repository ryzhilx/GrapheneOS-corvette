#!/usr/bin/env bash
set -euo pipefail

src=$(cd "$(dirname "$0")" && pwd)
top=${CORVETTE_TOP:-$HOME/pjx110}
sdk=${ANDROID_SDK_ROOT:-$HOME/android-sdk}
jdk=${JAVA17_HOME:-/usr/lib/jvm/java-17-openjdk-amd64}
out_dir=${CORVETTE_OUT:-$HOME/out}
mkdir -p "$out_dir"
clone=${GRAPHENE_CAMERA_SRC:-$HOME/graphene-camera-95}
key=${CORVETTE_CAMERA_KEY:-$HOME/.corvette-camtest.p12}
key_alias=${CORVETTE_CAMERA_ALIAS:-camtest}
store_pass=${CORVETTE_CAMERA_STORE_PASS:-android}
key_pass=${CORVETTE_CAMERA_KEY_PASS:-$store_pass}
apk_name=Corvette-Camera-Graphene-v99

if [[ ! -d "$clone/.git" ]]; then
    git clone --quiet --depth 1 --branch 95 https://github.com/GrapheneOS/Camera.git "$clone"
fi

work=$(mktemp -d "$HOME/graphene-camera-build.XXXXXX")
trap 'rm -rf "$work"' EXIT

git -C "$clone" archive HEAD | tar -x -C "$work"
patch -p1 --no-backup-if-mismatch -d "$work" < "$src/camera.patch"
cp "$src/PhotoPicker.kt" "$work/app/src/main/java/app/grapheneos/camera/ui/activities/"
cp "$src/Enhance.kt" "$src/MultiFrameCapturer.kt" \
    "$work/app/src/main/java/app/grapheneos/camera/capturer/"

umask 077
if [[ ! -e "$key" ]]; then
    keytool -genkeypair -keystore "$key" -alias "$key_alias" -storepass "$store_pass" \
        -keypass "$key_pass" -keyalg RSA -keysize 3072 -validity 3650 \
        -dname "CN=Corvette Camera Test"
fi
cat > "$work/keystore.properties" <<EOF
storeFile=$key
storePassword=$store_pass
keyAlias=$key_alias
keyPassword=$key_pass
uploadKeyAlias=$key_alias
uploadKeyPassword=$key_pass
EOF
printf 'sdk.dir=%s\n' "$sdk" > "$work/local.properties"

export ANDROID_HOME="$sdk" JAVA_HOME="$jdk"
cd "$work"
./gradlew --no-daemon assembleCorvette assembleRelease

test_apk="$work/app/build/outputs/apk/corvette/app-corvette.apk"
release_apk="$work/app/build/outputs/apk/release/app-release.apk"
test_apk_out="$out_dir/$apk_name-test.apk"
release_apk_out="$out_dir/$apk_name-release.apk"
cp "$test_apk" "$test_apk_out"
cp "$release_apk" "$release_apk_out"
apksigner_bin="$sdk/build-tools/37.0.0/apksigner"
"$apksigner_bin" verify --print-certs "$release_apk_out" | head -6
sha256sum "$test_apk_out" "$release_apk_out"

if [[ ${1:-} == --install-prebuilt ]]; then
    prebuilt="$top/external/Camera/prebuilt"
    cp "$release_apk" "$prebuilt/app-release.apk"
    if [[ -f "$release_apk.idsig" ]]; then
        cp "$release_apk.idsig" "$prebuilt/app-release.apk.idsig"
    else
        rm -f "$prebuilt/app-release.apk.idsig"
    fi
    sha256sum "$prebuilt/app-release.apk"
fi
