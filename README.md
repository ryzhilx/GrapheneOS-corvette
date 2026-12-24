# GrapheneOS-corvette

Неофициальный порт [GrapheneOS](https://github.com/GrapheneOS/platform_manifest/tree/2026121600) на Android 17 для OnePlus Ace 3 Pro (`PJX110`, `corvette`).

Ядро Linux 6.1.182 с VA48 и `grapheneos_flags`. На устройстве проверены `hardened_malloc`, файловое шифрование и SELinux в режиме Enforcing.

## Сборка

Нужны Linux x86-64, файлы ColorOS `PJX110_16.0.5.701(CN01)` и собственные ключи подписи. Укажите рабочий каталог, например `export CORVETTE_WORK="$HOME/corvette-work"`.

Для сборки нужны `donor/pjx110.tar` и `donor/pjx110.json` в рабочем каталоге. Их создаёт [donor.py](port/donor.py) в Windows из `donor/payload.bin`, образов `donor/images/` и деревьев устройств в `sources/`. В архив уже входит `liboemcrypto.so`.

1. Клонировать репозиторий со всеми ветками (`git clone` без `--depth` и `--single-branch`). Из корня ветки `main` выполнить `bash port/linux.sh ~/pjx110 "$CORVETTE_WORK/donor"`. Скрипт возьмёт исходники устройства и ядра из шести веток по [манифесту](port/corvette.xml).
2. [Собрать ядро VA48 и thermal DTBO](port/hardened_kernel.py), [подготовить модули](port/stage_modules.py) и [добавить их в дерево Android](port/kernel_inputs.py).
3. [Собрать камеру](port/graphene-camera/build.sh) с релизным ключом и разместить ключи AVB в `~/pjx110/vendor/corvette/release-keys`.

<details>
<summary>Повторная сборка подписанного OTA</summary>

Запускайте из корня репозитория в Bash. Команды используют готовое ядро VA48 с thermal DTBO и ключи из `~/corvette-release-keys`.

```bash
set -e
export CORVETTE_WORK="${CORVETTE_WORK:-$HOME/corvette-work}"
export CORVETTE_TOP="$HOME/pjx110"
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

Готовый ZIP и отчёт `android-ota-release-va48.json` появятся в `$CORVETTE_WORK/out-release/`. Рабочие файлы предыдущего релиза сохранятся в `$backup`.

</details>

## Лицензии

- Оригинальный код порта и [NcmTetheringOverlay](https://github.com/LineageOS/android_vendor_lineage/tree/bfb09cb1a181a1ad928a7cd529886a3b70838861/overlay/rro_packages/NcmTetheringOverlay) (The Android Open Source Project) — [Apache-2.0](LICENSE).
- Изменённая [GrapheneOS Camera 95](https://github.com/GrapheneOS/Camera/tree/95), © 2021–2025 GrapheneOS — [MIT](licenses/MIT-GrapheneOS-Camera.txt).
- Патч `grapheneos_flags` из [GrapheneOS/kernel_common-6.1](https://github.com/GrapheneOS/kernel_common-6.1/tree/683243df516a57a4fe61c60c2d2adfa712a2088d), Dmitry Muhomor и Daniel Micay — [GPL-2.0](licenses/GPL-2.0.txt).
