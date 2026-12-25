# GrapheneOS для OnePlus Ace 3 Pro

Неофициальный порт [GrapheneOS 2026121600](https://github.com/GrapheneOS/platform_manifest/tree/2026121600) (Android 17) для `PJX110`, кодовое имя `corvette`. Ядро Linux 6.1.182 с VA48 и `grapheneos_flags`.

## Первая настройка

Windows с Git и Python 3.11+, WSL2 с Ubuntu 24.04 x86-64, 350-400 ГиБ свободного места. Рекомендуется 32 ГиБ ОЗУ.

Для сборки нужны все [ветки порта](docs/layout.md).

```powershell
git clone https://github.com/ryzhilx/GrapheneOS-corvette.git C:\firmware
```

<details>
<summary>Донорская прошивка и контрольные суммы (Windows)</summary>

Сохраните `payload.bin` из ColorOS `PJX110_16.0.5.701(CN01)` в `D:\CorvetteOS\donor`. Понадобятся [payload-dumper-go](https://github.com/ssut/payload-dumper-go) и [erofs-tools v1.9.4-261112](https://github.com/sekaiacg/erofs-tools/releases/tag/v1.9.4-261112). Распакуйте `extract.erofs.exe` и `cygwin1.dll` в `C:\tools\erofs-tools`.

```powershell
cd C:\firmware
payload-dumper-go -o D:\CorvetteOS\donor\images D:\CorvetteOS\donor\payload.bin
python tools\donor.py D:\CorvetteOS C:\tools\erofs-tools\extract.erofs.exe
```

Скрипт проверит 37 образов и создаст `donor\pjx110.tar` и `donor\pjx110.json`. Сохраните `images\dtbo.img` для сборки ядра.

SHA-256:

```text
2cae45177877ba385c511c7aba6f0f3ccfb05587ec33f122094dd700500cf661  payload.bin
6df4e2c29a1ad1dc681c4bb02c0f4ae3986a5090638b5e2ad246fbf59c272504  erofs-tools-v1.9.4-gf36cadb5-261112-Cygwin_x86_64.zip
18b88825e869d9cdc38c19299e9eb25a5b854c600f11a0d761440915a11bc76d  extract.erofs.exe
dff927a4eb11ad334c1faedfed5e6b3cf29b6ae622e8e1d772630010d612f053  pjx110.tar
```

</details>

<details>
<summary>Пакеты Ubuntu, repo и Android SDK</summary>

Выполните в WSL под обычным пользователем. Для Git укажите своё имя и почту.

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

Распакуйте [Android SDK Command-line Tools для Linux](https://developer.android.com/studio#command-line-tools-only) в `~/android-sdk/cmdline-tools/latest` и установите SDK:

```bash
export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$HOME/android-sdk}"
yes | "$ANDROID_SDK_ROOT/cmdline-tools/latest/bin/sdkmanager" \
  --sdk_root="$ANDROID_SDK_ROOT" --licenses
"$ANDROID_SDK_ROOT/cmdline-tools/latest/bin/sdkmanager" \
  --sdk_root="$ANDROID_SDK_ROOT" \
  "platforms;android-37.0" "build-tools;37.0.0" "platform-tools"
```

</details>

## Переменные WSL

Выполняйте команды в одной сессии Bash. Для `CORVETTE_TOP` выберите путь без пробелов на файловой системе Linux, вне `/mnt`.

```bash
cd /mnt/c/firmware
export CORVETTE_WORK=/mnt/d/CorvetteOS
export CORVETTE_TOP="$HOME/pjx110"
export CORVETTE_RELEASE_KEYS="$HOME/corvette-release-keys"
export ANDROID_SDK_ROOT="${ANDROID_SDK_ROOT:-$HOME/android-sdk}"
python3 -B tools/sources.py local /dev/null
```

## Первая сборка

`linux.sh` скачает исходники и подготовит `vendor`. Для первого запуска укажите пустой или новый каталог.

```bash
bash scripts/linux.sh "$CORVETTE_TOP" "$CORVETTE_WORK/donor"
```

Создайте ключи один раз и сохраните резервную копию. Для обновлений нужны те же ключи. Если они уже есть, пропустите `gen_release_keys.py` и скопируйте ключи AVB в новое дерево.

```bash
python3 -B tools/gen_release_keys.py --out "$CORVETTE_RELEASE_KEYS" \
  --apex-list manifests/apex-list.txt \
  --avbtool "$CORVETTE_TOP/external/avb/avbtool.py"

install -d -m 700 "$CORVETTE_TOP/vendor/corvette/release-keys"
install -m 600 "$CORVETTE_RELEASE_KEYS"/avb_*.pem \
  "$CORVETTE_TOP/vendor/corvette/release-keys/"
```

## Повторная сборка

Задайте [переменные WSL](#переменные-wsl). Повторно запускать `linux.sh` и создавать ключи не нужно.

Если меняли только Android, переходите к [сборке OTA](#сборка-ota). После правок ядра, модулей или DTS пересоберите ядро.

При нехватке памяти ограничьте параллелизм:

```bash
export BUILD_JOBS=6 GOMAXPROCS=6
```

## Ядро, модули и DTBO

Предыдущее ядро сохранится в `$BUILD/previous-kernel`.

```bash
set -eo pipefail
BUILD=$(mktemp -d "$HOME/kernel-build.XXXXXXXX")
python3 -B tools/hardened_kernel.py build "$CORVETTE_TOP" "$BUILD"
python3 -B tools/stage_modules.py "$BUILD" "$BUILD/reports/kernel"
python3 -B "$CORVETTE_TOP/build/make/tools/extract_kernel.py" \
  --input "$BUILD/reports/kernel/Image" --output-configs /dev/stdout |
  python3 -B tools/release_user.py verify-console

inputs=vendor/oneplus/pjx110-kernel
mkdir -p "$BUILD/stage/vendor/oneplus"
python3 -B tools/kernel_inputs.py "$BUILD/stage" "$BUILD" "$BUILD/reports"
if [[ -d "$CORVETTE_TOP/$inputs" ]]; then
    mv "$CORVETTE_TOP/$inputs" "$BUILD/previous-kernel"
fi
mv "$BUILD/stage/$inputs" "$CORVETTE_TOP/$inputs"
```

## Камера

```bash
(
set -e
export CORVETTE_CAMERA_KEY="$CORVETTE_RELEASE_KEYS/camera-release.p12"
test -s "$CORVETTE_CAMERA_KEY"
export CORVETTE_CAMERA_ALIAS=corvette-camera
CORVETTE_CAMERA_STORE_PASS=$(cat "$CORVETTE_RELEASE_KEYS/camera-release.pass")
export CORVETTE_CAMERA_STORE_PASS
export CORVETTE_CAMERA_KEY_PASS="$CORVETTE_CAMERA_STORE_PASS"
bash apps/graphene-camera/build.sh --install-prebuilt
)
```

## Сборка OTA

Из корня порта запустите сборку `pjx110-cur-user`, подпись и проверку пакета:

```bash
(
set -e
p="$PWD/tools"
bash "$PWD/scripts/build_release.sh" "$CORVETTE_TOP" otapackage
cd "$CORVETTE_TOP"
export PATH="$PWD/out/host/linux-x86/bin:$PWD/prebuilts/jdk/jdk21/linux-x86/bin:$PATH"
backup=$(mktemp -d .repo/previous-release.XXXXXXXX)
for f in .repo/pjx110-release-user{,-input.zip,-signed,-signed.zip,-ota-va48.*}; do
    if [[ -e "$f" ]]; then mv "$f" "$backup/"; fi
done
python3 -B "$p/release_user.py" prepare
python3 -B "$p/apex_apps.py"
for stage in sign verify package; do
    python3 -B "$p/release_user.py" "$stage"
done
)
```

Подписанный ZIP и отчёт `android-ota-release-va48.json` лежат в `D:\CorvetteOS\out-release`. В отчёте указаны имя файла и SHA-256. Промежуточный `out/target/product/corvette/pjx110-ota.zip` подписан тестовым ключом.

## Лицензии

- Оригинальный код порта, [NcmTetheringOverlay](https://github.com/LineageOS/android_vendor_lineage/tree/bfb09cb1a181a1ad928a7cd529886a3b70838861/overlay/rro_packages/NcmTetheringOverlay) (The Android Open Source Project), лицензия [Apache-2.0](LICENSE).
- Изменённая [GrapheneOS Camera 95](https://github.com/GrapheneOS/Camera/tree/95), © 2021-2025 GrapheneOS, лицензия [MIT](licenses/MIT-GrapheneOS-Camera.txt).
- Патч `grapheneos_flags` из [GrapheneOS/kernel_common-6.1](https://github.com/GrapheneOS/kernel_common-6.1/tree/683243df516a57a4fe61c60c2d2adfa712a2088d), Dmitry Muhomor и Daniel Micay, лицензия [GPL-2.0](licenses/GPL-2.0.txt).
- `tools/merge_dtbs.py`: The Linux Foundation / Qualcomm Innovation Center, BSD-3-Clause (текст в заголовке файла).
