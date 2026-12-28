# Структура порта PJX110

`main` хранит манифесты, сборку, патчи внешних проектов и проверки.
Сборка читает шесть веток из этого же клона через `file://`.
Локальные ветки и `origin/*` подходят, если их вершины совпадают с закреплёнными ревизиями.

| Ветка | Каталог в Android | Что менять |
|---|---|---|
| `device-corvette` | `device/oneplus/corvette` | `pjx110.mk`, регистрация продукта, настройки устройства |
| `device-sm8650-common` | `device/oneplus/sm8650-common` | `BoardConfigCommon.mk`, init, свойства, оверлеи, списки файлов донора |
| `hardware-oplus` | `hardware/oplus` | HAL, интерфейсы, политики Oplus |
| `kernel-sm8650` | `kernel/oneplus/sm8650` | ядро, `grapheneos_flags`, `gki_defconfig`, `corvette_va48.config` |
| `kernel-sm8650-devicetrees` | `kernel/oneplus/sm8650-devicetrees` | DTS и настройки термодатчиков |
| `kernel-sm8650-modules` | `kernel/oneplus/sm8650-modules` | внешние модули |

После коммита в ветке обновите SHA в `manifests/corvette.xml` и `tools/sources.py`.
Проверить ревизии без синхронизации: `python3 -B tools/sources.py local /dev/null` в WSL.
При публикации отправляйте связанные ветки вместе с `main`.

## Сборка и проверки

- `scripts/linux.sh` готовит новое дерево. Для перехода со старой версии выберите новый
  `CORVETTE_TOP`: старое дерево содержит локальные правки и другие ревизии.
- `scripts/` содержит команды Bash для Android, ядра и OTA. Порядок запуска указан в [README](../README.md).
- `tools/` содержит обработку донора, ядра, ключей и релиза. `tools/checks/` содержит проверки,
  в том числе те, которые импортируются при подписании. Пример запуска из корня:
  `PYTHONPATH=tools python3 -B -m checks.check_checkout "$CORVETTE_TOP" /tmp/pjx110-checkout.json`.
- `assets/pjx110-framework/` копируется в `vendor/oneplus/pjx110-framework/`.
  Выбранные файлы политик LineageOS читаются из закреплённого коммита `device/lineage/sepolicy`.
- `apps/graphene-camera/` содержит отдельную сборку камеры. В `tests/` находятся
  проверки исходников, программы для устройства и эталонный патч для проверки ядра.

## Патчи внешних проектов

Путь `patches/frameworks/base.patch` соответствует проекту `frameworks/base`.
Первая строка содержит SHA исходного коммита. `tools/compat.py` проверяет ревизии
и содержимое файлов перед применением. Повторный запуск пропускает готовые проекты.
При частично применённом патче или посторонних правках проверка останавливается.

Чтобы обновить патч, подготовьте изменения в отдельной чистой копии проекта.
Пример из корня порта для изменений отслеживаемых текстовых файлов:

```bash
project=frameworks/base
repo="$CORVETTE_TOP/$project"
{
    printf 'Base: %s\n\n' "$(git -C "$repo" rev-parse HEAD)"
    git -C "$repo" diff --full-index --no-ext-diff HEAD
} > "patches/$project.patch"
git add "patches/$project.patch"
```

Для проверки нужен уже подготовленный каталог Android. Тест собирает временные
копии исходных файлов из Git, применяет патчи и сравнивает результат с этим каталогом:

```bash
PYTHONPATH=tools python3 -B tests/check_patches.py "$CORVETTE_TOP"
python3 -B tests/check_iwlan_netd.py "$CORVETTE_TOP"
python3 -B tests/check_iwlan_rules.py "$CORVETTE_TOP"
```

`scripts/build_release.sh` вызывает `tools/compat.py` перед сборкой.
Все файлы `patches/**/*.patch` должны быть в Git. На этапе `prepare`
скрипт `tools/release_user.py` повторно проверяет применённые патчи.
До и после подписи он сверяет SHA-256 `SYSTEM/bin/netd` с проверенной
сборкой. При смене исходников или компилятора проверьте различия и
повторите тесты перед обновлением `NETD_SHA256`.

## Контрольная сборка 2026122803

База GrapheneOS `2026121600`, Android 17, PJX110. SHA-256 OTA:
`af2ba9efcc38bdf5f9a8b0443b2a760c1df534c3092a73f7ddcd77387f8e68de`.
После установки поверх `2026122802` сохранились четыре профиля, FBE,
SELinux Enforcing и verity enforcing.

`patches/system/netd.patch` сохраняет общий запрет пересылки с `wlan0`.
Только для `AID_RADIO` с SID `u:r:vendor_nicmd:s0` отдельный путь AIDL
добавляет правила на два служебных адреса NICM через один из четырёх
OEM-интерфейсов `r_rmnet_data0`–`r_rmnet_data3`. При проверке на телефоне
используйте `tests/probe/check_ims.sh` и `tests/probe/watch_iwlan_routes.sh`.
Проверьте звонок в авиарежиме, возврат на LTE и удаление правил при отключении Wi-Fi.
