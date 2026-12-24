#!/usr/bin/env bash
set -eo pipefail
export PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export GIT_TERMINAL_PROMPT=0
here=$(cd "$(dirname "$0")" && pwd)
tag=2026121600
manifest=b8bb8e751c76ff8cf8b99a8b5162a323df32327c
fail() { echo "$*" >&2; exit 1; }
[[ $(uname -sm) == 'Linux x86_64' && $EUID -ne 0 ]] || fail 'Need non-root Linux x86_64'
[[ $# == 2 ]] || fail 'bash linux.sh NEW_LINUX_DIRECTORY PATH_TO_DONOR_DIRECTORY'
donor=$(realpath "$2")
[[ -s $donor/pjx110.tar && -s $donor/pjx110.json ]] || fail 'Missing donor archive or file list'
for cmd in repo git python3 ssh-keygen curl tar sha256sum java; do
    command -v "$cmd" >/dev/null || fail "Missing: $cmd"
done
mkdir -p "$1"
cd "$1"
[[ $PWD != *' '* && $PWD != /mnt/?/* ]] || fail 'Use a native Linux filesystem and a path without spaces'
if [[ ! -e .corvette-work ]]; then
    [[ -z $(ls -A) ]] || fail 'Refusing to reuse a non-empty directory'
    echo "$manifest" > .corvette-work
fi
[[ $(cat .corvette-work) == "$manifest" && ! -e .CORVETTE-WORK ]] || fail 'Wrong tree or case-insensitive filesystem'
[[ ! -e vendor/oneplus/corvette && ! -e vendor/oneplus/sm8650-common ]] || fail 'Existing vendor output: inspect before retrying'
top=$PWD
expected=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["tar_sha256"])' "$donor/pjx110.json")
[[ $expected == dff927a4eb11ad334c1faedfed5e6b3cf29b6ae622e8e1d772630010d612f053 ]] || fail 'Unexpected donor version'
printf '%s  %s\n' "$expected" "$donor/pjx110.tar" | sha256sum -c -
repo init -u https://github.com/GrapheneOS/platform_manifest.git -b "refs/tags/$tag" --depth=1 --no-clone-bundle
[[ $(git -C .repo/manifests rev-parse HEAD) == "$manifest" ]] || fail 'Wrong GrapheneOS revision'
curl -fsSL https://grapheneos.org/allowed_signers -o .repo/corvette_signers
git -C .repo/manifests -c gpg.ssh.allowedSignersFile="$top/.repo/corvette_signers" verify-tag "$tag"
[[ $(git -C .repo/manifests rev-parse "$tag^{commit}") == "$manifest" ]] || fail 'Tag mismatch'
mkdir -p .repo/local_manifests
python3 -B "$here/sources.py" local .repo/local_manifests/corvette.xml
repo sync -c -j"${SYNC_JOBS:-4}" --no-tags --no-clone-bundle --fail-fast --retry-fetches=3
python3 -B "$here/check_checkout.py" "$top" "$top/.repo/pjx110-checkout.json"
python3 -B "$here/prepare.py" "$top"
python3 -B "$here/corvette_dts.py" "$top" --thermal-trial
dump=$(mktemp -d "$top/.repo/pjx110.XXXXXXXX")
tar --no-same-owner -xf "$donor/pjx110.tar" -C "$dump"
bash "$here/vendor.sh" "$top" "$dump"
python3 -B "$here/check_vendor.py" "$top" "$donor/pjx110.json" "$top/.repo/pjx110-vendor.json"
python3 -B "$here/compat.py" "$top"
bash "$here/kernel.sh" "$top" config
bash "$here/kernel.sh" "$top" headers
python3 -B "$here/uapi.py" "$top" "$top"
bash "$here/build.sh" "$top" nothing OPlusFrameworksResTarget
