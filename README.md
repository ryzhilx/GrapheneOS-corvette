# GrapheneOS-corvette

Неофициальный порт [GrapheneOS](https://github.com/GrapheneOS/platform_manifest/tree/2026121600) на Android 17 для OnePlus Ace 3 Pro (`PJX110`, `corvette`).

Ядро Linux 6.1.182 с VA48 и `grapheneos_flags`. На устройстве проверены `hardened_malloc`, файловое шифрование и SELinux в режиме Enforcing.

## Требования

WSL2 Ubuntu 24.04 (`x86-64`, не root, Bash), сеть, 350-400 ГиБ свободного места, желательно 32 ГиБ ОЗУ. `$CORVETTE_TOP` должен быть на нативной ФС Linux (`~`), не в `/mnt/*`.

## Окружение

```bash
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  git git-lfs gnupg openssh-client curl ca-certificates \
  python3 python3-venv python3-protobuf python3-pyelftools \
  openjdk-21-jre-headless openjdk-17-jdk-headless \
  build-essential file gawk bc bison flex gperf pkg-config patch \
  libssl-dev libelf-dev libncurses-dev libxml2-utils zlib1g-dev \
  libc6-i386 lib32gcc-s1 lib32stdc++6 liblz4-tool lz4 lzop \
  libfreetype6 fontconfig fonts-dejavu-core libdw-dev libgmp-dev libmpc-dev libmpfr-dev \
  clang-18 llvm-18 lld-18 device-tree-compiler dwarves \
  rsync zip unzip xz-utils zstd cpio kmod procps liblz4-dev

mkdir -p "$HOME/.local/bin"
curl -fsSL https://storage.googleapis.com/git-repo-downloads/repo \
  -o "$HOME/.local/bin/repo"
chmod a+x "$HOME/.local/bin/repo"
git config --global user.name "Your Name"
git config --global user.email "you@example.com"
```

Android SDK: скачайте [command line tools](https://developer.android.com/studio#command-line-tools-only), распакуйте в `$ANDROID_SDK_ROOT/cmdline-tools/latest`, затем:

```bash
export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$HOME/android-sdk}"
yes | "$ANDROID_SDK_ROOT/cmdline-tools/latest/bin/sdkmanager" \
  --sdk_root="$ANDROID_SDK_ROOT" --licenses
"$ANDROID_SDK_ROOT/cmdline-tools/latest/bin/sdkmanager" \
  --sdk_root="$ANDROID_SDK_ROOT" \
  "platforms;android-37.0" "build-tools;37.0.0" "platform-tools"
```

## Донорский архив (Windows)

В `D:\CorvetteOS` (в WSL: `/mnt/d/CorvetteOS`):

```text
donor\payload.bin            # ColorOS PJX110_16.0.5.701(CN01)
donor\images\*.img           # 37 образов из payload.bin
sources\device\oneplus\corvette\
sources\device\oneplus\sm8650-common\
```

`payload.bin`: SHA-256 `2cae45177877ba385c511c7aba6f0f3ccfb05587ec33f122094dd700500cf661`. Разделы через [payload-dumper-go](https://github.com/ssut/payload-dumper-go):

```powershell
payload-dumper-go -o D:\CorvetteOS\donor\images D:\CorvetteOS\donor\payload.bin
```

EROFS: возьмите `extract.erofs.exe` из [erofs-tools v1.9.4-261112](https://github.com/sekaiacg/erofs-tools/releases/tag/v1.9.4-261112), `erofs-tools-v1.9.4-gf36cadb5-261112-Cygwin_x86_64.zip` (`6df4e2c29a1ad1dc681c4bb02c0f4ae3986a5090638b5e2ad246fbf59c272504`), распакуйте с `cygwin1.dll`. SHA-256 `extract.erofs.exe`: `18b88825e869d9cdc38c19299e9eb25a5b854c600f11a0d761440915a11bc76d`.

Деревья устройств (из WSL):

```bash
mkdir -p /mnt/d/CorvetteOS/sources/device/oneplus
git clone -b device-corvette https://github.com/ryzhilx/GrapheneOS-corvette.git \
  /mnt/d/CorvetteOS/sources/device/oneplus/corvette
git -C /mnt/d/CorvetteOS/sources/device/oneplus/corvette \
  checkout e9a9645c36699960ed49636129733846d0df993a
git clone -b device-sm8650-common https://github.com/ryzhilx/GrapheneOS-corvette.git \
  /mnt/d/CorvetteOS/sources/device/oneplus/sm8650-common
git -C /mnt/d/CorvetteOS/sources/device/oneplus/sm8650-common \
  checkout f20b1c07da0987c5e275bb469e2cdf220cffb8d6
```

Сборка архива (Windows, Python 3.11+, из корня репозитория):

```powershell
cd C:\firmware
python port\donor.py D:\CorvetteOS C:\tools\erofs-tools\extract.erofs.exe
```

Результат: `donor\pjx110.tar` (SHA-256 `dff927a4eb11ad334c1faedfed5e6b3cf29b6ae622e8e1d772630010d612f053`) и `donor\pjx110.json`.

## Переменные WSL

Склонируйте репозиторий в Windows со всеми ветками:
`git clone https://github.com/ryzhilx/GrapheneOS-corvette.git C:\firmware` (без `--depth` и `--single-branch`). Затем в WSL:

```bash
cd /mnt/c/firmware
export CORVETTE_WORK=/mnt/d/CorvetteOS
export CORVETTE_TOP="$HOME/pjx110"
export CORVETTE_RELEASE_KEYS="$HOME/corvette-release-keys"
export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$HOME/android-sdk}"
```

## Сборка

### 1. Дерево Android

```bash
bash port/linux.sh "$CORVETTE_TOP" "$CORVETTE_WORK/donor"
```

### 2. Ключи

```bash
python3 -B port/gen_release_keys.py --out "$CORVETTE_RELEASE_KEYS" \
  --apex-list port/apex-list.txt \
  --avbtool "$CORVETTE_TOP/external/avb/avbtool.py"

install -d -m 700 "$CORVETTE_TOP/vendor/corvette/release-keys"
install -m 600 "$CORVETTE_RELEASE_KEYS"/avb_*.pem \
  "$CORVETTE_TOP/vendor/corvette/release-keys/"
```

Если ключи уже есть, пропустите `gen_release_keys.py`.

### 3. Ядро и DTBO

```bash
BUILD=$(mktemp -d "$HOME/kernel-build.XXXXXXXX")
python3 -B port/hardened_kernel.py build "$CORVETTE_TOP" "$BUILD"
python3 -B port/stage_modules.py "$BUILD" "$BUILD/reports/kernel"
python3 -B port/kernel_inputs.py "$CORVETTE_TOP" "$BUILD" "$BUILD/reports"
```

### 4. Камера

```bash
export CORVETTE_CAMERA_KEY="$CORVETTE_RELEASE_KEYS/camera-release.p12"
export CORVETTE_CAMERA_ALIAS=corvette-camera
export CORVETTE_CAMERA_STORE_PASS="$(cat "$CORVETTE_RELEASE_KEYS/camera-release.pass")"
export CORVETTE_CAMERA_KEY_PASS="$CORVETTE_CAMERA_STORE_PASS"
bash port/graphene-camera/build.sh --install-prebuilt
```

### 5. OTA

Из корня репозитория в том же shell:

```bash
set -e
p="$PWD/port"
bash "$p/build_release.sh" "$CORVETTE_TOP" otapackage
cd "$CORVETTE_TOP"
export PATH="$PWD/out/host/linux-x86/bin:$PWD/prebuilts/jdk/jdk21/linux-x86/bin:$PATH"
backup=$(mktemp -d .repo/previous-release.XXXXXXXX)
for f in .repo/pjx110-release-user{,-input.zip,-signed,-signed.zip}; do
    if [[ -e "$f" ]]; then mv "$f" "$backup/"; fi
done
python3 -B "$p/release_user.py" prepare
python3 -B "$p/apex_apps.py"
for stage in sign verify package; do
    python3 -B "$p/release_user.py" "$stage"
done
```

Итог: ZIP и `android-ota-release-va48.json` в `$CORVETTE_WORK/out-release/`.

## Лицензии

- Оригинальный код порта, [NcmTetheringOverlay](https://github.com/LineageOS/android_vendor_lineage/tree/bfb09cb1a181a1ad928a7cd529886a3b70838861/overlay/rro_packages/NcmTetheringOverlay) (The Android Open Source Project), лицензия [Apache-2.0](LICENSE).
- Изменённая [GrapheneOS Camera 95](https://github.com/GrapheneOS/Camera/tree/95), © 2021-2025 GrapheneOS, лицензия [MIT](licenses/MIT-GrapheneOS-Camera.txt).
- Патч `grapheneos_flags` из [GrapheneOS/kernel_common-6.1](https://github.com/GrapheneOS/kernel_common-6.1/tree/683243df516a57a4fe61c60c2d2adfa712a2088d), Dmitry Muhomor и Daniel Micay, лицензия [GPL-2.0](licenses/GPL-2.0.txt).
- `port/merge_dtbs.py`: The Linux Foundation / Qualcomm Innovation Center, BSD-3-Clause (текст в заголовке файла).
