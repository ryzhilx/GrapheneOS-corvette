# GrapheneOS для OnePlus Ace 3 Pro

Неофициальный порт [GrapheneOS 2026121600](https://github.com/GrapheneOS/platform_manifest/tree/2026121600) (Android 17) для `PJX110`, кодовое имя `corvette`.

Начните с [настройки окружения и подготовки донора](#первая-настройка). В WSL [задайте переменные](#переменные-wsl) и [подготовьте исходники и ключи](#сборка). Затем [соберите ядро и модули](#ядро-модули-и-dtbo), [камеру](#камера) и [подписанный пакет OTA](#сборка-ota).

Готовое ядро скачивать не нужно. Скрипт `tools/kernel196.py` соберёт Linux 6.1.196 с VA48 из исходников, подпишет модули и проверит четыре файла DTB.

## Первая настройка

Понадобятся Windows с Git и Python 3.11+ и WSL2 с Ubuntu 24.04 x86-64. Рекомендуется 32 ГиБ ОЗУ. Для исходников и сборки предусмотрите несколько сотен ГиБ на диске WSL. Отдельно оставьте место под донора, подписанные образы и резервные копии предыдущих сборок.

Клонируйте репозиторий целиком. Скрипты используют [шесть дополнительных веток](docs/layout.md) с исходниками устройства, ядра и драйверов. Архив ZIP с GitHub и клон с `--single-branch` для этого не подходят.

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
  git git-lfs gnupg openssh-client openssl curl ca-certificates util-linux \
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

При нехватке памяти ограничьте параллелизм до запуска сборки:

```bash
export BUILD_JOBS=4 GOMAXPROCS=4 NINJA_HIGHMEM_NUM_JOBS=1 GOMEMLIMIT=4GiB KERNEL_JOBS=10
```

## Сборка

`linux.sh` скачает исходники, подготовит `vendor`, применит патчи Android из `patches/` и запустит предварительную сборку `userdebug`. Для первого запуска укажите пустой или новый каталог в `CORVETTE_TOP`.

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

## Ядро, модули и DTBO

Скрипт `tools/kernel196.py` берёт исходники ядра и модулей из дерева Android, которое подготовил `linux.sh`. Проверьте, что в `$CORVETTE_WORK/donor/` остались оба файла: `images/dtbo.img` из заводской ColorOS и `pjx110.json`, созданный при подготовке донора.

После сборки вы найдёте ядро, подписанные модули и четыре файла DTB в `$BUILD/verified/pjx110-kernel/`. Остальные команды в блоке ниже перенесут весь комплект в `$CORVETTE_TOP/vendor/oneplus/pjx110-kernel/`.

Собирайте ядро отдельно от Android. В `assets/kernel-6.1.196` лежат обновление до 6.1.196 с исправлением RichTap, патч `PAGE_SANITIZE_VERIFY`, список TRIM и таблицы GKI. Скрипт также применяет патчи TDLS и RANDSTRUCT из `tests/kernel/`. Поддержка `grapheneos_flags` уже есть в ветке ядра. Вручную накладывать патчи не нужно.

Проверка конфигурации рассчитана на Ubuntu Clang 18.1.3 (1ubuntu1). При изменении компилятора проверьте отличия конфигурации перед обновлением эталона.

Новая сборка создаёт свой секретный RANDSTRUCT seed. Переносите весь комплект целиком, даже если совпадает `kernel.release`. Храните `$BUILD` локально. Скрипт проверяет 530 собранных модулей, 522 подписанных модуля в исходном комплекте и 514 после фильтрации для Android. Тесты DTB охватывают восемь сочетаний платы и оверлея.

```bash
set -eo pipefail
BUILD=$(mktemp -d "$HOME/kernel-build.XXXXXXXX")
umask 077
python3 -B tools/kernel196.py build "$CORVETTE_TOP" "$BUILD"

inputs=vendor/oneplus/pjx110-kernel
test -s "$BUILD/verified/pjx110-kernel/Image"
test ! -L "$CORVETTE_TOP/$inputs"
test ! -e "$BUILD/previous-kernel"
mkdir -p "$CORVETTE_TOP/vendor/oneplus"
if [[ -d "$CORVETTE_TOP/$inputs" ]]; then
    mv "$CORVETTE_TOP/$inputs" "$BUILD/previous-kernel"
fi
if ! mv -T "$BUILD/verified/pjx110-kernel" "$CORVETTE_TOP/$inputs"; then
    if [[ -d "$BUILD/previous-kernel" ]]; then
        mv -T "$BUILD/previous-kernel" "$CORVETTE_TOP/$inputs"
    fi
    exit 1
fi
cache="$CORVETTE_TOP/out/target/product/corvette/dtb.img"
if [[ -f "$cache" ]]; then mv "$cache" "$BUILD/previous-dtb.img"; fi
```

## Камера

Скрипт скачает GrapheneOS Camera 95, применит `camera.patch`, добавит исходники из `apps/graphene-camera/` и установит подписанный APK версии `99-corvette` в дерево Android. Если каталог `~/graphene-camera-95` уже существует, проверьте, что его `HEAD` соответствует тегу `95`: скрипт использует локальную копию.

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

Из корня порта запустите сборку `pjx110-cur-user`, подпись и проверку пакета. Сначала задайте свободный десятизначный `BUILD_NUMBER` в формате `ГГГГММДДNN`, например `export BUILD_NUMBER="$(date +%Y%m%d)00"` для первой сборки за день. Для следующих сборок увеличивайте последние две цифры. Время сборки должно быть позже предыдущей OTA.

```bash
(
set -e
export BUILD_NUMBER="${BUILD_NUMBER:?Укажите новый номер сборки}"
export CORVETTE_DTB_PROFILE=pineapple-dt-exp01
export BUILD_DATETIME=$(date +%s)
mkdir -p "$CORVETTE_TOP/out"
bash scripts/control_release.sh
)
```

После успешной проверки возьмите подписанный ZIP из `$CORVETTE_WORK/out-release/control-$BUILD_NUMBER`. Его имя и SHA-256 указаны в `android-ota-release-va48.json` в том же каталоге. Для установки используйте только этот ZIP. Файл `$CORVETTE_TOP/out/target/product/corvette/pjx110-ota.zip` промежуточный.

Чтобы проверить целостность ZIP перед установкой, выполните в той же сессии WSL:

```bash
python3 -B - "$CORVETTE_WORK/out-release/control-$BUILD_NUMBER" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

folder = Path(sys.argv[1])
report = json.loads((folder / "android-ota-release-va48.json").read_text())
package = folder / Path(report["file"]).name
with package.open("rb") as stream:
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
if digest != report["sha256"]:
    raise SystemExit("SHA-256 не совпадает. Не устанавливайте этот ZIP.")
print("SHA-256 совпадает:", package.name)
PY
```

Эта проверка помогает обнаружить повреждение файла. При установке оставьте проверку подписи в Recovery включённой.

## Лицензии

- `assets/kernel-6.1.196`: изменения Linux и таблицы символов на основе Android Common Kernel (`d9343ad6` → `f7576cf5`) и ядра OnePlus, патч [PAGE_SANITIZE_VERIFY](https://github.com/GrapheneOS/kernel_common-6.1/commit/f0ba9cdb4b184d4be28cc85544500767d6a371b3) из GrapheneOS, [GPL-2.0](licenses/GPL-2.0.txt). В отдельных файлах ядра действуют указанные в них условия лицензирования.

- Оригинальный код порта, [NcmTetheringOverlay](https://github.com/LineageOS/android_vendor_lineage/tree/bfb09cb1a181a1ad928a7cd529886a3b70838861/overlay/rro_packages/NcmTetheringOverlay) (The Android Open Source Project), лицензия [Apache-2.0](LICENSE).
- Изменённая [GrapheneOS Camera 95](https://github.com/GrapheneOS/Camera/tree/95), © 2021-2025 GrapheneOS, лицензия [MIT](licenses/MIT-GrapheneOS-Camera.txt).
- Патч `grapheneos_flags` из [GrapheneOS/kernel_common-6.1](https://github.com/GrapheneOS/kernel_common-6.1/tree/683243df516a57a4fe61c60c2d2adfa712a2088d), Dmitry Muhomor и Daniel Micay, лицензия [GPL-2.0](licenses/GPL-2.0.txt).
- `tools/merge_dtbs.py`: The Linux Foundation / Qualcomm Innovation Center, BSD-3-Clause (текст в заголовке файла).
