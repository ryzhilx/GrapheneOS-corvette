# PJX110 и GrapheneOS на Pixel: проверка 26.12.2026

Проверен подключённый OnePlus Ace 3 Pro (`corvette`), Android 17, `2026121900:user/release-keys`,
ядро `6.1.182-corvette-va48-g69aa36d38a99-dirty`. Отпечаток сборки совпал с метаданными
локального OTA; по нему нельзя установить побайтовое совпадение образов. Репозиторий:
`main` на `0c1120027`, база по README — GrapheneOS `2026121600`. Сравнение со стороны
Pixel выполнено по исходникам Android и конфигурациям `vendor/adevtool` в WSL, прежде
всего Pixel 8 (`shiba`, `zuma`). Физического Pixel в тесте не было.

Таблица описывает **установленную сборку**. Изменения в исходниках и дополнительные
проверки приведены в конце документа. Новые образы на телефон не устанавливались.

## Подтверждённые различия

| Функция | Наблюдение и последствия | Основание |
|---|---|---|
| Проверенная загрузка и Auditor | На этом телефоне загрузчик открыт (`unlocked`, `orange`). Проверка целостности разделов работает (`veritymode=enforcing`), но загрузчик не обеспечивает привязку к доверенному ключу ОС, как на заблокированном Pixel. Auditor установлен; подтвердить состояние официального заблокированного Pixel такой аппарат не может. | `ro.boot.vbmeta.device_state`, `ro.boot.verifiedbootstate`, `ro.boot.veritymode`. Поддержка пользовательского корня доверия загрузчиком PJX110 не установлена. |
| Защита USB-C при блокировке | `config_usbPortSecuritySupported=false`: недоступны режимы GrapheneOS, включая автоматическое ограничение передачи данных при блокировке. Все шесть проверенных платформ Pixel задают `true`. | `UsbPortSecurityPrefController.java`, `UsbPortSecurityHooks.java`. В `vendor/adevtool/config/mk/google_devices/platform/zuma/conf/init.zuma.grapheneos.rc:15–35` есть обработчики `sys.port_security_mode`; в проверенных `.rc` веток OnePlus их нет. Одного включения ресурса недостаточно. |
| Обновления ОС | Нет штатного Updater и канала доставки системных обновлений. `SYSTEM_UPDATE_SETTINGS` не разрешается. Служба `update_engine` работает, подписанный A/B OTA собирается. | `device-corvette:pjx110.mk:4–6`, `build/make/target/product/media_system.mk:44–46`. Обновления приложений через Apps — отдельный механизм. |
| Обновления компонентов устройства | Заявлены разные уровни исправлений: Android `2026-12-05`, vendor `2026-04-01`. OTA не содержит отдельных образов модема и загрузчика. По дате Android нельзя судить об их актуальности. | `device-sm8650-common:BoardConfigCommon.mk`, `AB_OTA_PARTITIONS`, `BOOT_SECURITY_PATCH`, `VENDOR_SECURITY_PATCH`. Даты не устанавливают перечень исправленных ошибок. |
| Аппаратная маркировка памяти MTE | В `Features` нет `mte`; среда выполнения не предоставляет приложениям аппаратную маркировку, доступную на Pixel 8 и новее. PAC и BTI в списке есть. | `/proc/cpuinfo`; для сравнения `init.zuma.grapheneos.rc:1–13`. Причина на уровне SoC, прошивки или ядра не установлена. |
| Вспомогательные данные GNSS (PSDS) | `config_gnssPsdsType` пуст. Настройка выбора сервера скрыта, Android пишет `PSDS type is not specified, disabling PSDS`. Работает отдельный `xtra-daemon` Qualcomm. Его сетевое поведение не проверялось. | `GnssPsdsPrefController.java:17–36`, `GnssConfiguration.java:548–558`. На `zuma` тип `broadcom`. Это не доказывает сбой GPS, SUPL или сетевого определения местоположения. |
| Ограничение заряда до 80% | Пункт скрыт, а `isChargeLimitEnabled()` возвращает `false` для OnePlus независимо от значения настройки. | `frameworks/base/core/java/android/ext/power/BatteryChargeLimit.java:21–30`, `BatteryChargingOptimizationPrefController.java`. Нужна реализация управления зарядкой для OnePlus. |
| Linux Terminal | APK установлен, но `vm info` сообщает `Only protected VMs are supported`. Проверка доступности в Settings требует `CAPABILITY_NON_PROTECTED_VM`. | `packages/apps/Settings/src/com/android/settings/development/linuxterminal/LinuxTerminalPreferenceUtils.kt:33–55`. Это ограничение конкретного режима AVF. |
| eSIM | Нет `android.hardware.telephony.euicc` и системного пакета управления eSIM. На `shiba` заявлены eUICC и MEP. | `pm list features`, `pm list packages -s`, `vendor/adevtool/vendor-skels/google_devices/shiba/sysconfig/product/permissions/`. Поддержка UICC в NFC не подтверждает наличие eSIM. |
| Особый доступ приложений Google к ускорителям | Переключатель скрыт: `config_Google_apps_can_have_special_access_to_accelerators=false`; у `zuma` — `true`. | `GoogleSpecialAcceleratorAccessPrefController.java:16–22`, `zuma/gos-overlays/GosOverlay/res/values/values.xml`. Это платформенное различие; работоспособность камеры и Google Play отдельно не проверялась. |

## Заглушки в ветке `hardware-oplus`

`device-sm8650-common:common.mk:270–274` явно подключает три имитации служб.
Все три зарегистрированы на телефоне. Это интерфейсы совместимости для компонентов Oplus.

* `aidl/commondcs/CommonDcsAidlHalService.cpp:18` — фиксированный результат `0`.
* `aidl/osense-client/OsenseAidlHalReporter.cpp:18–43` — фиксированный ответ `1` и методы с `ok()` без выполнения запроса.
* `aidl/performance/Performance.cpp:17–50` — например, `addTaskTrackPid` записывает параметры в журнал и возвращает `0`. На устройстве отдельно запущен Qualcomm `perf2-hal-service`.

## Где выводов пока недостаточно

* В журнале при загрузке были отказы Qualcomm Perf до окончания инициализации, `Restore UICC params failed` у NXP NFC и ошибка запуска AON-камеры для сенсора 1. CameraService перечисляет три обычные камеры. Нужна проверка после загрузки под нагрузкой, с NFC и съёмкой. Общий отказ этих подсистем не подтверждён.
* SELinux — `Enforcing`, шифрование — `file` / `encrypted`, доступен `/proc/self/attr/grapheneos_flags`, активен Vanadium WebView. Зарегистрированы KeyMint TEE, NXP StrongBox и Weaver; это не подтверждает успешную выдачу ключей, аттестацию или аппаратное ограничение попыток ввода PIN.
* Обнаружены GmsCompat, Network Location, Seedvault, Camera, Apps, PDF Viewer и Auditor. Функциональные сценарии этих приложений, Storage Scopes, Contact Scopes, запретов сети и датчиков, автоматической перезагрузки и PIN принуждения не выполнялись. Устройство не перепрошивалось, его настройки не менялись.

## Как повторить основные проверки

Выполнить из `adb shell` после загрузки. Команды читают состояние устройства.

```sh
getprop ro.build.fingerprint
getprop ro.boot.vbmeta.device_state
getprop ro.boot.verifiedbootstate
getprop ro.boot.veritymode
getprop ro.build.version.security_patch
getprop ro.vendor.build.security_patch
cmd overlay lookup --user 0 android android:bool/config_usbPortSecuritySupported
cmd overlay lookup --user 0 android android:string/config_gnssPsdsType
cmd overlay lookup --user 0 android android:bool/config_Google_apps_can_have_special_access_to_accelerators
cmd package resolve-activity --brief -a android.settings.SYSTEM_UPDATE_SETTINGS
service check android.os.UpdateEngineService
grep -m1 Features /proc/cpuinfo
/apex/com.android.virt/bin/vm info
logcat -d -s GnssConfiguration:E
```

## Дополнительная проверка AVB и аппаратной аттестации

* `avbtool calculate_vbmeta_digest` для локального подписанного `IMAGES/vbmeta.img`
  дал тот же SHA-256, что и `ro.boot.vbmeta.digest`. Это сравнение метаданных с
  локальным релизом. Поддержка пользовательского корня доверия в загрузчике не
  подтверждена. Блокировать загрузчик на основании этого результата нельзя.
* До первой разблокировки владельца `IRemoteProvisioning` недоступен
  (`directBootAware=false`). После разблокировки `cmd remote_provisioning certify strongbox`
  вернул четыре сертификата. `DeviceProbe attest` создал отдельный ключ с запросом
  аттестации и получил цепочку из пяти сертификатов. Проверены публичный ключ,
  наличие расширения аттестации и подписи соседних сертификатов. Доверие к корню
  и содержимое полей аттестации этот тест не проверяет.
* Для `default` (Qualcomm TEE) и `certify`, и локальная команда `csr` завершились
  ошибкой создания CSR v2. В журнале `KeyMasterHalDevice` возвращает `-18`.
  При запросе аттестации EC-ключа через Android Keystore последовал возврат `-49`
  (`SECURE_HW_COMMUNICATION_FAILED`). Это воспроизводится до отправки CSR на сервер.
  Причина внутри закрытого компонента не установлена.
* `DeviceProbe keystore` успешно зашифровал тестовый блок AES-GCM с двумя отдельными
  ключами: TEE (`level=1`) и StrongBox (`level=2`). Тестовые ключи удалены.

## Изменения в исходниках порта

* **USB-C.** Оверлей PJX110 включает штатные настройки GrapheneOS. USB HAL Qualcomm
  применяет `sys.port_security_mode` через `a600000.ssusb/dynamic_disable`.
  В режиме защиты при блокировке прерываются и уже открытые соединения, включая ADB.
  Состояние `ports_enabled` разрешает передачу данных. Полное выключение порта
  скрыто: управление линиями CC, питанием и всеми альтернативными режимами здесь
  не реализовано. Независимой защиты ядра `deny_new_usb2` нет.
  Пока драйвер обрабатывает запрос или запись завершилась ошибкой, HAL сообщает
  `UNKNOWN`. После записи он повторно проверяет режим. При ошибке повторяет
  попытку через секунду. Узел доступен только на запись: даже успешная запись
  не подтверждает физическое восстановление связи после разблокировки.
* **GNSS.** В `vendor/etc/izat.conf` и `odm/etc/izat.conf` отключён автоматический
  запуск `xtra-daemon`. Для PJX110 пункт PSDS предлагает «Выключено» по умолчанию
  и «Серверы Qualcomm». Согласие хранится отдельно (`corvette_xtra=1`).
  При включённом GNSS и согласии пользователя Android запрашивает запуск службы
  `vendor.corvette-xtra` через `sys.xtra.enabled`. При выключении GNSS или отзыве
  согласия Android запрашивает остановку. Совместимый сервер GrapheneOS для XTRA
  не подтверждён. Настройка не охватывает все сетевые обращения модема.
* **Зарядка.** Опциональный предел 80% в Settings, возобновление при 78%.
  `BatteryService` использует данные Health HAL и проверяет состояние
  `mmi_charging_enable` после записи. Отдельные тепловые ограничения остаются в силе.
  Обработчик работает в `BackgroundThread`. Свойство `sys.corvette.charge_paused`
  сохраняет отметку о запросе паузы при перезапуске `system_server` до перезагрузки
  телефона. Если запрет уже действовал без этой отметки, служба его не снимает.
  Драйвер использует общий голос MMI: одновременные запросы двух компонентов
  отличить нельзя. Запись свойства и обращение к драйверу не атомарны.
  Контроль действует при работающем Android, без обещания лимита при выключенном телефоне.
* **Oplus.** Из `Performance` убран вывод аргументов в журнал. Osense передаёт
  в Power HAL запрос `INTERACTION` на 1 секунду для выбранных действий съёмки
  от UID `cameraserver` и `OSENSE_ACTION_UNLOCK_BOOST` от UID `system`.
  Частота ограничена одним запросом в секунду на службу. UID `system` общий
  для нескольких служб. Полный протокол ColorOS не реализован; прочие вызовы
  остаются заглушками. Эффект на скорость и расход энергии пока не измерен.
* **Weaver.** На `2026121900` все четыре активных идентификатора защиты LSKF
  совпали с именами файлов `.weaver`. Скрипт выводит только число совпадений.
  Задержки после ошибочного PIN не проверялись.
* **NFC.** В `phNxpNciHal_restore_uicc_params()` исправлены два случая:
  отсутствие сохранённых параметров больше не считается ошибкой, а успешная
  запись следующего набора не затирает ошибку предыдущего. Провалившиеся записи
  по-прежнему сохраняются для повтора. По исходному сообщению `Restore UICC params
  failed` нельзя определить, какой случай произошёл на телефоне.

Проверки из корня порта в WSL на подготовленном дереве:

```bash
PYTHONPATH=tools python3 -B tests/check_patches.py "$CORVETTE_TOP"
PYTHONPATH=tools python3 -B tests/check_corvette_policy.py "$CORVETTE_TOP"
```

После установки можно выполнить `adb shell sh < tests/probe/check_port.sh` из Bash
или cmd.exe. Скрипт проверяет ресурсы USB, текущее состояние передачи данных,
обе конфигурации XTRA и SELinux. При отключении USB связь с ADB по кабелю пропадёт.

Для проверки после установки нужны физические тесты: соединение с ПК и OTG
до первой разблокировки, при блокировке и после разблокировки, переключение USB
в настройках, зарядка 78→80% и снятие лимита, холодный старт GNSS. Проверить
отсутствие `xtra-daemon` при активном GNSS без согласия, запуск после выбора
серверов Qualcomm и остановку при отзыве согласия. Проверить ошибки записи
в sysfs и отказы SELinux в `logcat`.

## Уточнения от 27.12.2026 для сборки 2026121900

* **KeyMint.** Повторный локальный CSR с одним случайным 32-байтовым запросом
  для обеих служб прошёл на StrongBox. Qualcomm вернул `rsp_header->status: -18`
  из `IKMHal_sendCmd`. В `ErrorCode.aidl` это `INCOMPATIBLE_KEY_FORMAT`, но
  соответствие внутреннего статуса Qualcomm этому перечислению не доказано.
  Проверенные бинарные файлы Qualcomm совпадают с донором. Версии защищённой
  прошивки телефона с донором не сверялись.
* **AON.** Устройство сообщает `557`, `MTP`, `ro.boot.dtbo_idx=1`. Они согласуются
  с `qsh_camera_s5k3p9_3.json` и выбранным оверлеем. В обоих DTBO фронтальный
  `cam-sensor3` имеет `cell-index=3`, `csiphy-sd-index=4`, `aon-camera-id=0`.
  Android показывает фронтальную камеру с публичным ID 1. По номеру из старого
  сообщения об ошибке нельзя определить физический слот. Обе службы AON
  зарегистрированы; запуск потока AON не проверен.
  В порте сохраняем интерфейсы AON без добавления функций отслеживания взгляда.
  В `vendor.qti.camera.provider-service_64.rc` интерфейсы Qualcomm AON и
  основного провайдера камер объявлены у одной службы `vendor.camera-provider`.
  Отключение всей службы затронет обычные камеры. На `2026121900` команда
  `dumpsys attention` показывает `AttentionServicePackageName=null` и
  `binding=false`. Скрипт `check_hal_runtime.sh` проверяет отсутствие назначенного
  пакета Android AttentionService. Это не исключает обращений к AON из vendor-кода.
  Для приёмки порта успешный запуск потока AON не требуется.
* **Performance.** Обработчик `getKernelVersion()` теперь вычисляет
  `major * 100 + minor` по `uname`, как ожидает интерфейс Oplus (601 для 6.1).
  На устройстве отсутствуют узлы `task_sched_info/version`, `cpu_jank_info/version`,
  `sched_assist/ux_task` и `walt/frame_rate`. Их обработчики остаются заглушками.

Проверка локальных подписанных образов в WSL (последний аргумент — `ro.boot.dtbo_idx`):

```bash
python3 -B tests/check_hal_inputs.py ~/pjx110 /mnt/d/CorvetteOS/donor 1
```

### Проверка совместимости KeyMint и локального CSR

`tests/check_hal_inputs.py` проверяет SHA-256 донорского `vendor.img`, извлекает
из него `libkeymaster_messages.so` во временный каталог и сравнивает экспорт
с подписанной сборкой. Совпали имена и типы всех 12 символов, используемых
`libqtikeymint.so`, и размеры импортируемых объектов. Среди них пять символов
CSR v2: `InitKeysToSign`, `SetKeyToSign`, `SetChallenge` и две таблицы виртуальных
функций. Такая проверка не гарантирует совпадения раскладки объектов C++ или
содержимого запроса. В `libqtikeymint.so` команда `keymint_generate_csr_v2`
вызывает `KeymasterSerialize::serializeGenerateCsrV2`, затем `sendCmd`.
Сериализатор использует QCBOR. Хеши `libqtikeymint.so` и `libqcbor.so` совпали
с донором. Оснований подменять `libkeymaster_messages.so` пока нет.

После первой разблокировки владельца из Bash:

```bash
adb shell sh -s -- csr-range < tests/probe/check_hal_runtime.sh
```

`cmd remote_provisioning csr` передаёт пустой список ключей, как в Android VTS
`CertificateRequestV2Test.EmptyRequest`. Проверены три длины из диапазона 0–64:
0, 32 и 64 байта. На каждой длине `default` вернул `-18` в журнале Qualcomm,
а `strongbox` вернул непустой результат в Base64. Скрипт не выводит CSR,
не проверяет подпись или содержимое CBOR и не обращается к серверу. Код выхода
1 означает, что хотя бы одна проверка не прошла. Аргумент `csr` ограничивает
проверку длиной 32 байта. Без аргументов проверяются регистрация служб,
перечисление камер и доступные сообщения об ошибках AON текущего процесса
провайдера. В сохранившейся части журнала ошибок AON не найдено. Старые
сообщения могут быть вытеснены или относиться к другому PID.

В `system/security/keystore2/src/remote_provisioning.rs` отсутствие свойства
`remote_provisioning.tee.rkp_only` означает `false`. Поэтому при недоступности
ключа из RKPD Keystore может перейти к локальной аттестации. Ошибка `-49`
из теста через Keystore и статус `-18` из локального CSR относятся к разным
операциям. При повторном запуске `DeviceProbe attest` в рамках одной попытки
RKPD запросил 12 ключей, дошёл до `batchProvision` и получил `-18` при создании
CSR. Этот метод отвергает пустые списки до вызова `generateCsr`. Затем Keystore
перешёл к `generateKey` без предоставленного ключа аттестации и получил `-49`
(`security_level.rs:801`, публичный код `ERROR_KEYMINT_FAILURE=10`).
StrongBox вернул пять сертификатов. Общая причина ошибок Qualcomm не установлена.
В исходники `DeviceProbe` добавлен режим `ec` для независимой проверки создания
ключа, уровня защиты и подписи без запроса аттестации. На `2026122700` он прошёл
для TEE (уровень 1) и StrongBox (уровень 2).

### PJX110, 2026122700: локальная диагностика KeyMint и AVB

`DeviceProbe local-attest` создаёт временный ключ `PURPOSE_ATTEST_KEY` приложения
и запрашивает сертификаты с `setAttestKeyAlias` без свойств и со всеми пятью
свойствами. `local-fields` использует внутренние API Android 17 из `app_process`
для проверки по одному штатному полю по образцу `AttestKeyTest.cpp` в VTS.
Значения берутся из параметров Android без замены. IMEI и серийный номер не
запрашиваются. В обоих режимах проверяются подпись сертификата, наличие расширения
аттестации, уровень защиты и подпись данных ключом. Доверие к заводской цепочке
этими тестами не проверяется. Временные ключи удаляются в `finally`.

| Тест с локальным ключом приложения | Qualcomm TEE | NXP StrongBox |
|---|---|---|
| Без свойств | Успех | Успех |
| Все пять полей | `-66` | Успех |
| По одному: brand, device, product, manufacturer, model | `-66` во всех пяти случаях | Пять успешных проверок |

Шесть ответов `KeymasterUtils` со статусом `-66` совпали по времени с
`CANNOT_ATTEST_IDS` для UID теста и публичным `ERROR_ID_ATTESTATION_FAILURE=8`.
Это отдельный случай от отказа Keystore2 при отсутствии разрешения
`READ_PRIVILEGED_PHONE_STATE` у клиента. Режимы не требуют RKP или заводского
ключа выдачи сертификатов. Ошибки CSR `-18` и локальной заводской аттестации
`-49` остаются самостоятельными наблюдениями.

Фактические теги Android совпали с `/etc/23814/build.default.prop` в заводском
`odm.img`: `OnePlus`, `OP5D06L1`, `PJX110`, `OnePlus`, `PJX110`. На телефоне
`ro.boot.prjname=23814`. Проверка `tests/check_hal_inputs.py` сопоставляет
свойства подписанного комплекта с этим профилем. Состояние записей внутри TEE,
влияние разблокировки и состояние RPMB из этих результатов определить нельзя.
Не включать `KmSetDeviceIds` при загрузке: `KMHal.cpp` возвращает ошибки
разбора строкой, которую `main.cpp` может принять за отсутствие данных и
перейти к записи. Ошибка чтения не доказывает отсутствие записей.

В `ODM/etc/selinux/precompiled_sepolicy` донора и порта у `tee` совпадают
проверенные права `open/read/write/ioctl` на символьные устройства
`vendor_bsg_device`, `vendor_ufs_lun4_bsg_device`, `vendor_rpmb_device`.
В обеих политиках нет разрешений на наблюдавшиеся `open` для GPT, чтение
XBL и boot, чтение/запись общего типа `device`. В порте дополнительно разрешено
`read` для GPT. Причин расширять эти разрешения по загрузочным отказам нет.

Дайджест vbmeta активного слота B совпал с подписанным релизом
(`4dfae0c09fb8b8ab72608278bcdac406e93074c812d3e8eaa76dc09d9c83bfef`).
Верхний `vbmeta` имеет `Flags=0`, `Rollback Index=0`; проверка `init_boot`
и `vendor_boot` задана хешами в нём. Значения счётчиков отката в устройстве
неизвестны. `avb_custom_key` на Pixel — виртуальный раздел (`external/avb/README.md`).
Его отсутствие среди Linux-устройств не доказывает отсутствие поддержки.
Для PJX110 доверие загрузчика к ключу порта не подтверждено. Не блокировать.

#### Что видят два модуля KeyMint

`bash tests/probe/build_device_probe.sh /путь/к/временному/каталогу` собирает
отдельный `DeviceProbe.jar` для `app_process`. Нужны SDK 37 и библиотека
Bouncy Castle из рабочего дерева сборки. Режим `local-boot` проверяет подписи,
случайный challenge, оба уровня безопасности и аппаратную часть расширения
KeyMint. Он не запрашивает идентификаторы, не отправляет CSR, не печатает
сертификаты или ключи и не требует установки APK.

Два запуска на `2026122700` дали одинаковый результат для TEE и StrongBox:
`locked=false`, `bootState=unverified`, хеш загрузки 32 байта совпал с
`ro.boot.vbmeta.digest`. Версия системы — `170000`, уровень исправлений Android —
`202612` (в сертификате точность до месяца), vendor и boot — `20260401`.
Даты согласуются с подписанными образами. Это проверка согласованности с
локальным ключом приложения. Она не устанавливает доверие производителя,
не доказывает доступность заводских ключей и не показывает содержимое RPMB.

В Android 17 `IKeyMintDevice.getHardwareInfo()` и
`IRemotelyProvisionedComponent.getHardwareInfo()` возвращают характеристики
реализации. Отдельного запроса для чтения сохранённых в TEE полей модели нет.
`generateCertificateRequestV2` возвращает CSR целиком, на этом устройстве
завершается ошибкой до выдачи данных. Исходя из `-66`, нельзя различить
отсутствие записей, отказ в их использовании и несовпадение значений.
Проверка подписанного комплекта охватывает 29 файлов донора, включая
`qseecomd`, службу QSEECom и правила запуска. Также она ищет прямые вызовы
`KmSetDeviceIds` и `KmInstallKeybox` в проверяемых init-скриптах.

#### Заводская диагностика PJX110

В `system_ext.img` донора `PJX110_16.0.5.701(CN01)` есть
`OplusCommercialEngineerMode.apk` (`com.oplus.engineermode` 16.0.0).
В ресурсах приложения есть названия `RKP default`, `Attestation key`,
`StrongBox key` и `AVB KEY TYPE`, а также элементы интерфейса записи ключей.
По ресурсам нельзя установить, доступны ли эти проверки на конкретном телефоне
и гарантируют ли они режим только для чтения. Приложение не запускалось.
В заводском VINTF расширение `vendor.oplus.hardware.keymint.IKeymintExt`
объявлено для `strongbox`. Подтверждения аналогичного интерфейса для TEE нет.

В заводском `/odm/build.prop` есть `ro.vendor.oplus.provision.pki=11`.
Строка имени свойства найдена в DEX инженерного приложения. Поиск буквального
имени по файлам `bin` и `lib64` в заводских образах ODM и vendor совпадений
не дал. Смысл значения `11` и зависимость CSR от него не установлены.
В проверенных файлах настроек RKP совпадают адрес сервера, включение RKPD
и `strongbox.rkp_only=true`. В порт свойство PKI не добавлялось.

`tests/check_hal_inputs.py` проверяет также 29 импортов двух клиентов в четырёх
библиотеках AIDL (KeyMint, RKP, SecureClock, SharedSecret). На `2026122700`
имена и проверяемые характеристики совпали. Проверка не гарантирует идентичность
поведения библиотек. У [поддержки OnePlus в Китае](https://service.oneplus.com/cn)
можно уточнить доступность диагностики без записи в защищённое хранилище.

### Конфиденциальность: срез 2026122700

Проверки без установки APK, очистки журналов и принудительного опроса сети:

```sh
python3 -B tests/check_privacy_policy.py ~/pjx110
adb shell sh < tests/probe/check_privacy.sh
```

* В подписанной политике нет permissive-доменов. На телефоне SELinux Enforcing,
  `ro.control_privapp_permissions=enforce`. `AutoReboot` записал тайм-аут
  64800 секунд (18 часов); фактическое срабатывание не проверялось.
  Активен `app.vanadium.webview` 159.0.8154.112.0. В 64-битной libc присутствует
  hardened_malloc, исходники Bionic выбирают его по умолчанию с исключениями
  (включая SurfaceFlinger). Выбор аллокатора каждого процесса не проверен.
  Для Storage Scopes и Contact Scopes проверено наличие обработчиков в исходниках;
  нужны отдельные функциональные тесты.
* В буфере main/system были шесть строк уровня E с `Down:` или `Up:` и группой
  чисел у `OplusTouchDaemon`. Значение полей не установлено. Проверка выводит
  только счётчики. Число сообщений AF, DOL и зарядки зависит от заполнения буфера.
  Известные сообщения, связанные с фиксом отпечатка, здесь не оцениваются.
* Обе службы сенсорного экрана стартуют от root. `init.touchDaemon.rc` содержит
  6 команд `chmod 0777`, `vendor-oplus-hardware-touch-V2-service.rc` — 22,
  плюс `mkdir /data/vendor/touchconfig 0777`. Фактически подтверждён режим
  `0777 system:system` у `/dev/tcm_hbp0`. Состояние файлов под `/data/vendor`
  из shell недоступно. Для типа этого устройства SELinux разрешает open/read/write
  только `oplus_touchdaemon` и `hal_oplus_touch_aidl`. Для файлов с типом
  `vendor_persist_oplus_touch_file` дополнительно разрешены init и vendor_init.
  Приоритет: ограничить журналирование, затем проверить более узкие права
  устройства и конфигурации с тестами касаний, жестов и разблокировки.
* QCC APK исключён, `qcc-vendor` и `qccsyshal@1.2-service` работают.
  У обоих доменов QCC, двух служб касаний, CommonDcs, Osense, Performance и
  CommCenter нет разрешений create/connect для собственных TCP/UDP-сокетов.
  Это не исключает передачу через IPC. У `vendor_qms`, `vendor_qwesd`,
  `vendor_cnd`, `vendor_dpmd_vndr` такие разрешения есть. XTRA не наблюдался.
* В снимке BPF есть трафик общих UID system и radio. У GPS и пяти проверенных
  групп UID пакетов Qualcomm записей не было. Строк истории с началом интервала
  после загрузки ещё не было. Для выбранных UID в момент проверки видны только
  UDP6-сокеты system и radio без установленного соединения. UDP допускает отправку
  без connect. По этим данным нельзя установить адресатов, доказать отсутствие
  телеметрии или приписать трафик конкретной службе общего UID.

#### Ограничения применимости сторонних инструкций

* [LineageOS 514678](https://review.lineageos.org/c/LineageOS/android_device_oneplus_sm8850-common/+/514678/)
  подключает утилиту для SM8850. В [общем дереве SM8650](https://github.com/LineageOS/android_device_oneplus_sm8650-common/blob/lineage-23.2/common.mk)
  такого подключения при проверке не было. В [отчёте №38](https://github.com/eltavine/Duck-ToolBox/issues/38)
  указаны `PKG110/OP5D2BL1`, отличающиеся от `PJX110/OP5D06L1`.
* [AOSP](https://source.android.com/docs/security/features/verifiedboot/device-state)
  описывает пользовательский корень доверия как необязательный и требует
  очистки данных при смене состояния загрузчика. [Список avbroot](https://github.com/chenxiaolong/avbroot/issues/299)
  предупреждает о несовместимости новых OnePlus; [случай №290](https://github.com/chenxiaolong/avbroot/issues/290)
  относится к OnePlus 11. Для PJX110 это предупреждение о риске, а не проверка
  конкретного ABL. В двух локальных комплектах `2026121900` и `2026122700`
  индексы отката совпадают: `0` у vbmeta и `1796428800` у пяти связанных образов.
  По ним нельзя сделать вывод о сохранённых аппаратных счётчиках или о возможности
  загрузки после блокировки.

### Образы прошивки и Oplus Performance

```bash
PYTHONPATH=tools python3 -B tests/check_firmware_packages.py /mnt/d/CorvetteOS
PYTHONPATH=tools python3 -B tests/check_corvette_policy.py ~/pjx110 PolicyTests.test_performance_access
```

Для всех 25 образов из `proprietary-firmware.txt`, включая `tz` и `keymaster`,
размеры и SHA-256 локальных файлов OnePlus совпали с метаданными пакета
восстановления crDroid 12.13. Архив проверен по закреплённому SHA-256.
Оба слота телефона закрыты для чтения `tz` и `keymaster` из ADB shell.
В `ro.product.ab_ota_partitions` эти разделы отсутствуют. Версии на устройстве
по локальным пакетам определить нельзя.

В исходниках Performance пять методов читают `/proc/devinfo/{ddr,ufs,ufs_version,ufsplus_status}`.
Два флага в последнем файле формирует `create_devinfo_ufs()` в `ufs-qcom.c`.
Они отражают разрешение функций при инициализации, а не текущую производительность.
При отсутствии данных возвращаются прежние пустые строки или нули.
Правила SELinux дают доступ только на чтение к новому типу файлов, `ddr_type`
размечен отдельно из-за сопоставления по префиксу в ядре 6.1. Убраны прежние
разрешения службы на запись в `vendor_proc_oplus_ctp` и `vendor_proc_oplus_scheduler`.
Проверка текстов исходников не подтверждает работоспособность собранной политики.

### MTE и Linux Terminal

В конфигурации ядра подписанной сборки включены `CONFIG_ARM64_MTE`,
`CONFIG_ARM64_TAGGED_ADDR_ABI`, `CONFIG_KVM` и `CONFIG_GUNYAH`. У всех восьми
ядер в `/proc/cpuinfo` отсутствует `mte`. В доступной командной строке ядра
нет `arm64.nomte` и `id_aa64pfr1.mte=0`. Этого недостаточно, чтобы установить,
почему MTE недоступна на работающем устройстве.

На телефоне есть `/dev/gunyah` и `/dev/qgunyah`, но отсутствует `/dev/kvm`.
`androidboot.hypervisor.protected_vm.supported=true` задан в `BoardConfigCommon.mk`.
Это декларация поддержки защищённых ВМ, запуск ВМ не проверялся. `vm info`
не сообщает о поддержке незащищённых ВМ, которую требует `LinuxTerminalPreferenceUtils`.
APK `com.android.virtualization.terminal` установлен. Подменять флаг возможностей
виртуализации без работающей поддержки со стороны гипервизора нельзя.
