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
```
