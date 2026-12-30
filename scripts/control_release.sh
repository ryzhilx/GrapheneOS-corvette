#!/usr/bin/env bash
# Serialise with any in-progress Soong run. Keep the last signed release.
set -eo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
: "${CORVETTE_TOP:?}" "${CORVETTE_WORK:?}" "${CORVETTE_RELEASE_KEYS:?}" "${BUILD_NUMBER:?}"
[[ "$BUILD_NUMBER" =~ ^[0-9]{10}$ ]]
export CORVETTE_OUT_RELEASE="$CORVETTE_WORK/out-release/control-$BUILD_NUMBER"
cd "$CORVETTE_TOP"
test -s "$CORVETTE_RELEASE_KEYS/avb_vbmeta.pem"
flock -x out/.lock true
mkdir -p "$CORVETTE_OUT_RELEASE"
test ! -e "$CORVETTE_OUT_RELEASE/android-ota-release-va48.json"
export BUILD_DATETIME="${BUILD_DATETIME:-$(date +%s)}"
echo "Control build $BUILD_NUMBER at $BUILD_DATETIME"
bash "$here/scripts/build_release.sh" "$PWD" otapackage
export PATH="$PWD/out/host/linux-x86/bin:$PWD/prebuilts/jdk/jdk21/linux-x86/bin:$PATH"
python3 -B "$here/tools/checks/check_config.py" "$PWD" "$CORVETTE_OUT_RELEASE/config.json"
python3 -B "$here/tests/check_privacy_policy.py" "$PWD" "$PWD/out/target/product/corvette/odm/etc/selinux/precompiled_sepolicy"
grep -Fx "ro.build.version.incremental=$BUILD_NUMBER" out/target/product/corvette/obj/PACKAGING/target_files_intermediates/pjx110-target_files/SYSTEM/build.prop
backup=$(mktemp -d .repo/previous-release.XXXXXXXX)
echo "Previous release: $backup"
for f in .repo/pjx110-release-user{,-input.zip,-signed,-signed.zip,-ota-va48.*}; do
    if [[ -e "$f" ]]; then mv "$f" "$backup/"; fi
done
python3 -B "$here/tools/release_user.py" prepare
python3 -B "$here/tools/apex_apps.py"
for stage in sign verify package; do
    python3 -B "$here/tools/release_user.py" "$stage"
    if [[ "$stage" == verify ]]; then
        python3 -B "$here/tests/check_privacy_policy.py" "$PWD" \
            "$PWD/.repo/pjx110-release-user-signed/ODM/etc/selinux/precompiled_sepolicy"
        python3 -B "$here/tests/check_vendor_privacy.py" "$PWD"
    fi
done
sha256sum "$CORVETTE_OUT_RELEASE"/*.zip
