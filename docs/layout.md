# Структура порта PJX110

Ветка `main` содержит манифесты, патчи и инструменты сборки. Исходники
устройства, ядра и драйверов находятся в шести ветках этого же репозитория.
Инструкции по подготовке дерева, сборке и подписи — в [README](../README.md).

## Ветки

| Ветка | Каталог в дереве Android | Содержимое |
|---|---|---|
| `device-corvette` | `device/oneplus/corvette` | Описание продукта и настройки PJX110 |
| `device-sm8650-common` | `device/oneplus/sm8650-common` | Общие настройки платформы, init, оверлеи и списки файлов донора |
| `hardware-oplus` | `hardware/oplus` | HAL, интерфейсы и политики Oplus |
| `kernel-sm8650` | `kernel/oneplus/sm8650` | Исходники и конфигурация ядра |
| `kernel-sm8650-devicetrees` | `kernel/oneplus/sm8650-devicetrees` | Деревья устройств и оборудование платы |
| `kernel-sm8650-modules` | `kernel/oneplus/sm8650-modules` | Внешние модули ядра |

Ревизии веток закреплены в `manifests/corvette.xml` и `tools/sources.py`.
При обновлении ветки укажите новый SHA в обоих файлах.

Для сборки оставайтесь на `main`. Скрипт `tools/sources.py local` ищет
закреплённые ревизии в локальных ветках и в `origin`. Переключаться между
ветками вручную не нужно.

## Как применяются патчи

| Этап | Что происходит | Где проверить результат |
|---|---|---|
| [Подготовка Android](../README.md#сборка) | `scripts/linux.sh` вызывает `tools/compat.py`. Скрипт сверяет ревизии проектов и хеши файлов, затем применяет патчи из `patches/`. | Исходники в `$CORVETTE_TOP` |
| [Ядро и модули](../README.md#ядро-модули-и-dtbo) | `tools/kernel196.py` собирает ядро в отдельном каталоге, подписывает модули и проверяет совместимость DTB с оверлеями. | `$BUILD/verified/pjx110-kernel/` до переноса в дерево Android |
| [Камера](../README.md#камера) | `apps/graphene-camera/build.sh` применяет `camera.patch` к копии исходников Camera 95. С параметром `--install-prebuilt` он копирует подписанный APK в дерево Android. | `$CORVETTE_TOP/external/Camera/prebuilt/app-release.apk` |
| [Выпуск OTA](../README.md#сборка-ota) | `scripts/control_release.sh` запускает сборку, подпись и проверки релиза. `tools/release_user.py` сверяет набор патчей Android, проверяет подписанные файлы и содержимое образов. | `$CORVETTE_WORK/out-release/control-$BUILD_NUMBER/` |

В `tests/kernel/` лежат патчи с разным назначением. При сборке ядра
`tools/hardened_kernel.py` применяет `ack196-tdls.patch` и
`randstruct-modules.patch`. Исправление RichTap уже входит в
`assets/kernel-6.1.196/pjx110-6.1.196-r2.patch`, а `grapheneos_flags`
уже есть в `kernel-sm8650`. Повторно применять эти изменения не нужно.

После изменения патчей Android сверьте их с исходниками и проверьте
повторное применение на временной копии. Из корня порта в WSL выполните:

```bash
PYTHONPATH=tools python3 -B tests/check_patches.py "$CORVETTE_TOP"
```

Проверка сравнивает набор файлов в `patches/` с Git и контрольной суммой
`PATCH_SET_SHA256` в `tools/release_user.py`. Если изменился состав или
содержимое патчей, сначала проверьте изменения, затем обновите контрольную
сумму и повторите тест.

## Каталоги `main`

| Каталог | Назначение |
|---|---|
| `manifests/` | Состав исходников и список APEX для подписи |
| `patches/` | Патчи по путям проектов Android. Их проверяет и применяет `tools/compat.py` |
| `assets/` | Файлы для `vendor/oneplus/pjx110-framework`, патчи Linux 6.1.196, список TRIM и таблицы GKI |
| `apps/` | Исходники и сборка камеры |
| `scripts/` | Подготовка дерева, сборка Android, ядра и OTA |
| `tools/` | Обработка донора, модулей и ключей, выпуск и проверка прошивки |
| `tests/` | Проверки на компьютере и устройстве, патчи для сборки и проверки ядра |
| `licenses/` | Лицензии сторонних компонентов |
