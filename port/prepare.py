import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from sources import BASE, HERE, ONEPLUS, UPSTREAM_DEVICE, without_legacy_comments

DEVICE = "device/oneplus/corvette"
COMMON = "device/oneplus/sm8650-common"
PINNER_OVERLAY = "overlay/OPlusFrameworksResCommon/res/values/config.xml"
DROP = {"Context hub", "eSIM", "Hotword enrollment", "WiFi Display (vendor)",
        "WiFi Display (system) - from marvel_g A171WEH.20"}
MISSING = {"odm/etc/oem_stx_platform_license.pfm", "odm/lib64/libclstc_fod_color.so",
           "odm/etc/horae/horae_target.conf", "product/app/uimgbaservice/uimgbaservice.apk",
           "product/etc/permissions/UimGba.xml", "product/etc/permissions/UimGbaManager.xml",
           "product/framework/uimgbalibrary.jar", "product/framework/uimgbamanagerlibrary.jar"}
UNSUPPORTED = {"config_hasVoocCharger", "config_oemFastChargerStatusPath",
               "config_deviceHaveWakeUpProximity", "config_dozePulseProximity",
               "config_show_min_refresh_rate_switch", "config_show_peak_refresh_rate_switch",
               "config_show_battery_cycle_count", "udfps_animation_offset", "config_cpuTempDivider",
               "config_currentInfoDivider", "config_fpsInfoSysNode"}


def sources(text):
    return [re.split("[:;|]", line)[0] for line in text.splitlines()
            if line and not line.startswith("#")]


def adapt(text, changes):
    result = []
    section = None
    for line in text.splitlines():
        if line.startswith("##"):
            continue
        if line.startswith("# "):
            section = line[2:]
        if section in DROP or line.split(";")[0] in MISSING:
            if line and not line.startswith("#"):
                changes["omitted"].append(line)
            continue
        if "|" in line:
            raise ValueError("Unexpected externally pinned file: " + line)
        if "charger-V11-service" in line:
            new = line.replace("charger-V11-service", "charger-V10-service")
            changes["replaced"][line] = new
            line = new
        result.append(line)
    return "## PJX110_16.0.5.701(CN01)\n\n" + "\n".join(result).strip() + "\n"


def sections(text, names):
    for name in names:
        text, count = re.subn(r"^# " + re.escape(name) + r"\n.*?(?=^# |\Z)", "",
                              text, flags=re.M | re.S)
        if count != 1:
            raise ValueError(name)
    return text


def arm64_pinner(xml):
    arrays = ET.fromstring(xml).findall("string-array[@name='config_defaultPinnerServiceFiles']")
    if len(arrays) != 1:
        raise ValueError("Check PinnerService resource")
    paths = [item.text.strip('"') for item in arrays[0].findall("item")]
    obsolete = [path for path in paths if path.startswith(("/system/lib/", "/vendor/lib/"))]
    if len(set(obsolete)) != 20 or len(obsolete) != 20:
        raise ValueError("Check 32-bit PinnerService entries")
    for path in obsolete:
        item = f'<item>"{path}"</item>'
        if path.replace("/lib/", "/lib64/", 1) not in paths or xml.count(item) != 1:
            raise ValueError("Check PinnerService pair: " + path)
    removed = {f'<item>"{path}"</item>' for path in obsolete}
    lines = xml.splitlines(keepends=True)
    kept = [line for line in lines if line.strip() not in removed]
    if len(lines) - len(kept) != len(removed):
        raise ValueError("Check PinnerService formatting")
    return "".join(kept)


def surfaceflinger_props(text):
    # Match the PJX110 ColorOS vendor defaults for the graphics comparison.
    for key, old, new in (("debug.sf.disable_client_composition_cache", "1", "0"),
                          ("debug.sf.enable_gl_backpressure", "0", "1")):
        pattern = r"^" + re.escape(key) + r"=(.*)$"
        if re.findall(pattern, text, re.M) != [old]:
            raise ValueError("Check upstream " + key)
        text = re.sub(pattern, f"{key}={new}", text, flags=re.M)
    return text


def prepare(root, dest, *, revisions=ONEPLUS):
    base = UPSTREAM_DEVICE if revisions == UPSTREAM_DEVICE else BASE

    def original(root, repo, file):
        return subprocess.check_output(["git", "-C", root / repo, "show",
                                        base[repo] + ":" + file]).decode()

    edits = {}
    changes = {"omitted": [], "replaced": {}, "framework_resources_removed": []}
    for repo in [DEVICE, COMMON]:
        if subprocess.check_output(["git", "-C", root / repo, "rev-parse", "HEAD"]).decode().strip() != revisions[repo]:
            raise ValueError("Unexpected revision " + repo)
    products = original(root, DEVICE, "AndroidProducts.mk")
    if products.count("lineage_corvette.mk") != 1:
        raise ValueError("Check upstream product list")
    edits[DEVICE, "AndroidProducts.mk"] = products.replace("lineage_corvette.mk", "pjx110.mk")
    edits[DEVICE, "BoardConfig.mk"] = original(root, DEVICE, "BoardConfig.mk") + (
        "\ninclude hardware/qcom-caf/common/BoardConfigQcom.mk\n")
    edits[DEVICE, "pjx110.mk"] = (HERE / "pjx110.mk").read_text()
    edits[COMMON, "properties/vendor.prop"] = surfaceflinger_props(
        original(root, COMMON, "properties/vendor.prop"))
    previous_device = sections(original(root, DEVICE, "device.mk"), ["Face unlock"])
    edits[DEVICE, "device.mk"] = previous_device.replace(
        "effect_lib,libqtivibratoreffect.oplus.corvette",
        "effect_lib,//device/oneplus/corvette:libqtivibratoreffect.oplus.corvette")
    extract = original(root, DEVICE, "extract-files.py")
    edits[DEVICE, "extract-files.py"] = extract.replace("add_firmware_proprietary_file=True",
                                                       "add_firmware_proprietary_file=False")
    mk = sections(original(root, COMMON, "common.mk"),
                  ["Context Hub", "Face unlock", "Hotword enrollment", "IR", "Lineage Health", "Dolby"])
    previous_mk = mk.replace("OPlusFrameworksResPhoneCommon \\\n    OPlusSettingsResPhoneCommon",
                             "OPlusFrameworksResPhoneCommon")
    start = previous_mk.index("PRODUCT_PACKAGES +=", previous_mk.index("# Partitions\n"))
    end = previous_mk.index("PRODUCT_USE_DYNAMIC_PARTITIONS", start)
    mounts = re.findall(r"vendor_(\w+)_mountpoint", previous_mk[start:end])
    if mounts != ["bt_firmware", "dsp", "firmware_mnt"]:
        raise ValueError(mounts)
    edits[COMMON, "pjx110-empty"] = ""
    edits[COMMON, "common.mk"] = previous_mk[:start] + "".join(
        f"PRODUCT_COPY_FILES += {COMMON}/pjx110-empty:$(TARGET_COPY_OUT_VENDOR)/{d}/.keep\n"
        for d in mounts) + "\n" + previous_mk[end:]
    mount_mk = edits[COMMON, "common.mk"]
    edits[COMMON, "common.mk"] = mount_mk.replace("mode_ext_lib,power-ext-oplus",
                                                "mode_ext_lib,//hardware/oplus:power-ext-oplus")
    power_mk = edits[COMMON, "common.mk"]
    init = original(root, COMMON, "init/Android.bp")
    init, count = re.subn(r'^prebuilt_first_stage_ramdisk \{\n    name: "fstab\.qcom\.first_stage_ramdisk",.*?^\}\n\n',
                          "", init, flags=re.M | re.S)
    if count != 1 or power_mk.count("fstab.qcom.first_stage_ramdisk") != 1:
        raise ValueError("Check first-stage fstab")
    edits[COMMON, "init/Android.bp"] = init
    edits[COMMON, "common.mk"] = power_mk.replace("    fstab.qcom.first_stage_ramdisk \\\n", "") + (
        f"\nPRODUCT_COPY_FILES += {COMMON}/init/fstab.qcom:"
        "$(TARGET_COPY_OUT_VENDOR_RAMDISK)/first_stage_ramdisk/fstab.qcom\n")
    init_oplus = original(root, COMMON, "init/init.oplus.rc")
    boot_completed = "on property:sys.boot_completed=1\n    # Widevine"
    if init_oplus.count("chmod 0000 /sys/kernel/oplus_display/hbm") != 1 or \
            init_oplus.count(boot_completed) != 1:
        raise ValueError("Check Oplus HBM boot permission")
    edits[COMMON, "init/init.oplus.rc"] = init_oplus.replace(
        boot_completed,
        "on property:sys.boot_completed=1\n"
        "    chmod 0000 /sys/kernel/oplus_display/hbm\n"
        "    # Widevine")
    board = original(root, COMMON, "BoardConfigCommon.mk")
    board = board.replace("BOOT_SECURITY_PATCH := 2026-10-01", "BOOT_SECURITY_PATCH := 2026-04-01")
    board = board.replace("BOARD_AVB_MAKE_VBMETA_IMAGE_ARGS += --flags 3\n", "")
    if "BOARD_AVB_ENABLE := true" not in board or "--flags" in board:
        raise ValueError("Check upstream AVB configuration")
    edits[COMMON, "BoardConfigCommon.mk"] = board.replace(
        "BOARD_HOSTAPD_PRIVATE_LIB := lib_driver_cmd_$(BOARD_WLAN_DEVICE)",
        "BOARD_HOSTAPD_PRIVATE_LIB := //hardware/qcom-caf/wlan/qcwcn:lib_driver_cmd_$(BOARD_WLAN_DEVICE)")
    wifi_board = edits[COMMON, "BoardConfigCommon.mk"]
    vib_device = edits[DEVICE, "device.mk"]
    edits[DEVICE, "device.mk"] += """
ifneq ($(wildcard vendor/oneplus/pjx110-kernel/Image),)
PRODUCT_COPY_FILES += vendor/oneplus/pjx110-kernel/Image:kernel
endif
"""
    kernel_device = edits[DEVICE, "device.mk"]
    edits[DEVICE, "device.mk"] += """
PRODUCT_SOONG_NAMESPACES += \\
    hardware/qcom-caf/sm8650 \\
    hardware/qcom-caf/bootctrl \\
    vendor/qcom/opensource/commonsys/display \\
    vendor/qcom/opensource/commonsys-intf/display \\
    vendor/qcom/opensource/interfaces/qacs/ambientdatacapture \\
    hardware/qcom-caf/sm8650/data-ipa-cfg-mgr \\
    vendor/qcom/opensource/dataservices \\
    vendor/qcom/opensource/audio-hal/st-hal-ar-legacy \\
    hardware/qcom-caf/thermal \\
    hardware/qcom-caf/wlan \\
    hardware/qcom-caf/wlan/qcwcn
"""
    before_weaver = edits[DEVICE, "device.mk"]
    old_weaver = "android.hardware.weaver-service.nxp"
    new_weaver = "android.hardware.weaver2-service.nxp"
    config = original(root, COMMON, "config.fs")
    if before_weaver.count(old_weaver) != 1 or config.count(old_weaver) != 1:
        raise ValueError("Check NXP Weaver service")
    edits[DEVICE, "device.mk"] = before_weaver.replace(old_weaver, new_weaver)
    before_mac_mask = edits[DEVICE, "device.mk"]
    edits[DEVICE, "device.mk"] += "\n$(call soong_config_set_bool,wifi,mac_privacy_logging,true)\n"
    before_wifi_hal = edits[DEVICE, "device.mk"]
    edits[DEVICE, "device.mk"] += "$(call soong_config_set,qcom_wifi,board_wlan_chip,qcwcn_caf)\n"
    before_slider = edits[DEVICE, "device.mk"]
    for package in ("KeyHandler", "KeyHandlerResTarget"):
        line = f"    {package} \\\n"
        if edits[DEVICE, "device.mk"].count(line) != 1:
            raise ValueError(f"Check slider package: {package}")
        edits[DEVICE, "device.mk"] = edits[DEVICE, "device.mk"].replace(line, "")
    config = config.replace(old_weaver, new_weaver)
    for service in [new_weaver, "android.hardware.security.keymint3-service.strongbox.nxp"]:
        config, count = re.subn(r"(\[vendor/bin/hw/" + re.escape(service) +
                                r"\]\nmode: 0755\nuser: AID_VENDOR_NXP_\w+\ngroup: AID_SYSTEM\ncaps: )"
                                r"SYS_ADMIN SYS_NICE WAKE_ALARM\n", r"\g<1>WAKE_ALARM\n", config)
        if count != 1:
            raise ValueError("Unexpected capabilities: " + service)
    edits[COMMON, "config.fs"] = config
    edits[COMMON, "BoardConfigCommon.mk"] += """
PJX110_KERNEL := vendor/oneplus/pjx110-kernel
ifneq ($(wildcard $(PJX110_KERNEL)/Image),)
BOARD_PREBUILT_DTBIMAGE_DIR := $(PJX110_KERNEL)/dtb
BOARD_PREBUILT_DTBOIMAGE := $(PJX110_KERNEL)/dtbo.bin
BOARD_SYSTEM_KERNEL_MODULES := $(addprefix $(PJX110_KERNEL)/system_dlkm/,$(BOARD_SYSTEM_KERNEL_MODULES_LOAD))
BOARD_VENDOR_KERNEL_MODULES := $(addprefix $(PJX110_KERNEL)/vendor_dlkm/,$(BOARD_VENDOR_KERNEL_MODULES_LOAD))
BOARD_VENDOR_RAMDISK_KERNEL_MODULES := $(addprefix $(PJX110_KERNEL)/vendor_ramdisk/,$(BOARD_VENDOR_RAMDISK_RECOVERY_KERNEL_MODULES_LOAD))
endif
ifneq ($(wildcard vendor/corvette/release-keys/avb_vbmeta.pem),)
BOARD_AVB_KEY_PATH := vendor/corvette/release-keys/avb_vbmeta.pem
BOARD_AVB_BOOT_KEY_PATH := vendor/corvette/release-keys/avb_boot.pem
BOARD_AVB_DTBO_KEY_PATH := vendor/corvette/release-keys/avb_dtbo.pem
BOARD_AVB_RECOVERY_KEY_PATH := vendor/corvette/release-keys/avb_recovery.pem
BOARD_AVB_VBMETA_SYSTEM_KEY_PATH := vendor/corvette/release-keys/avb_vbmeta_system.pem
BOARD_AVB_VBMETA_VENDOR_KEY_PATH := vendor/corvette/release-keys/avb_vbmeta_vendor.pem
endif
"""
    before_wlan_make = edits[COMMON, "BoardConfigCommon.mk"]
    if before_wlan_make.count("BOARD_WLAN_DEVICE := qcwcn\n") != 1:
        raise ValueError("Check Qualcomm Wi-Fi board selection")
    edits[COMMON, "BoardConfigCommon.mk"] = before_wlan_make.replace(
        "BOARD_WLAN_DEVICE := qcwcn\n", "TARGET_USES_HARDWARE_QCOM_WLAN := false\nBOARD_WLAN_DEVICE := qcwcn\n")
    before_full_recovery = edits[COMMON, "BoardConfigCommon.mk"]
    recovery_size = "BOARD_RECOVERYIMAGE_PARTITION_SIZE := 104857600\n"
    if before_full_recovery.count(recovery_size) != 1 or "BOARD_USES_FULL_RECOVERY_IMAGE" in before_full_recovery:
        raise ValueError("Check dedicated recovery layout")
    edits[COMMON, "BoardConfigCommon.mk"] = before_full_recovery.replace(
        recovery_size, recovery_size + "BOARD_USES_FULL_RECOVERY_IMAGE := true\n")
    before_auto_inodes = edits[COMMON, "BoardConfigCommon.mk"]
    for partition in ("SYSTEM", "PRODUCT", "SYSTEM_EXT"):
        override = f"BOARD_{partition}IMAGE_EXTFS_INODE_COUNT := -1\n"
        if before_auto_inodes.count(override) != 1:
            raise ValueError(f"Check {partition} ext4 inode configuration")
        edits[COMMON, "BoardConfigCommon.mk"] = edits[COMMON, "BoardConfigCommon.mk"].replace(override, "")
    for overlay in ["OPlusFrameworksResCommon", "OPlusFrameworksResPhoneCommon",
                    "OPlusSystemUIResCommon", "OPlusSettingsResCommon", "OPlusSystemUIResTarget"]:
        repo = DEVICE if overlay.endswith("Target") else COMMON
        xml = "dimens.xml" if repo == DEVICE else "config.xml"
        file = f"overlay/{overlay}/res/values/{xml}"
        lines = []
        for line in original(root, repo, file).splitlines():
            item = re.search(r'name="([^"]+)"', line)
            if item and item[1] in UNSUPPORTED:
                changes["framework_resources_removed"].append(item[1])
            else:
                lines.append(line)
        edits[repo, file] = "\n".join(lines) + "\n"
    if set(changes["framework_resources_removed"]) != UNSUPPORTED:
        raise ValueError("Unexpected overlay")
    if "/core_64_bit_only.mk)" not in edits[DEVICE, "pjx110.mk"]:
        raise ValueError("Check PJX110 ABI")
    previous_pinner = edits[COMMON, PINNER_OVERLAY]
    edits[COMMON, PINNER_OVERLAY] = arm64_pinner(previous_pinner)
    thresholds = "overlay-lineage/frameworks/base/packages/SettingsLib/res/values/config.xml"
    xml = original(root, COMMON, thresholds)
    for speed, mw in (("Slowly", 5000), ("Fast", 7500)):
        old = f'name="config_charging{speed}Threshold">{mw}</integer>'
        if xml.count(old) != 1:
            raise ValueError("Check SettingsLib charging units")
        xml = xml.replace(old, old.replace(f">{mw}<", f">{mw * 1000}<"))
    edits[COMMON, thresholds] = xml
    for file in ("proprietary-files.txt", "proprietary-files-phone.txt"):
        edits[COMMON, file] = adapt(original(root, COMMON, file), changes)
    if len(changes["replaced"]) != 2:
        raise ValueError("Charger version mismatch")
    before_fastbootd = edits[COMMON, "common.mk"]
    fastboot_hal = "    android.hardware.fastboot-service.example_recovery\n"
    if before_fastbootd.count(fastboot_hal) != 1:
        raise ValueError("Check recovery fastboot HAL selection")
    edits[COMMON, "common.mk"] = before_fastbootd.replace(fastboot_hal, "    fastbootd \\\n" + fastboot_hal)
    before_audio_manifest = edits[COMMON, "common.mk"]
    duplicate = "    $(AUDIO_HAL_DIR)/configs/common/manifest_non_qmaa.xml \\\n"
    if before_audio_manifest.count(duplicate) != 1:
        raise ValueError("Check CAF audio manifest selection")
    edits[COMMON, "common.mk"] = before_audio_manifest.replace(duplicate, "")
    product = edits[DEVICE, "pjx110.mk"]
    before_consumer_ir = product[:product.index("\n# PJX110 Consumer IR")]
    before_strongbox = before_consumer_ir[:before_consumer_ir.index("\n# PJX110 stock ODM")]
    before_attestation = before_consumer_ir[:before_consumer_ir.index(
        "\nPRODUCT_NAME_FOR_ATTESTATION")].replace(
        "Modified for PJX110 on 2026-12-24.", "Modified for PJX110 on 2026-12-21.")
    previous = {(DEVICE, "pjx110.mk"): (before_consumer_ir, before_strongbox, before_attestation),
                (COMMON, "common.mk"): (previous_mk, mount_mk, power_mk, before_fastbootd, before_audio_manifest),
                (DEVICE, "device.mk"): (previous_device, vib_device, kernel_device, before_weaver,
                                        before_mac_mask, before_wifi_hal, before_slider),
                (COMMON, "BoardConfigCommon.mk"): (board, wifi_board, before_wlan_make, before_full_recovery,
                                                  before_auto_inodes)}
    for (repo, file), data in edits.items():
        target = dest / repo / file
        if target.exists() and target.read_text() != data:
            existing = target.read_text()
            normalized = without_legacy_comments(existing)
            if (repo, file) == (COMMON, PINNER_OVERLAY) and normalized == previous_pinner:
                edits[repo, file] = arm64_pinner(existing)
                continue
            if file == "BoardConfigCommon.mk":
                normalized = normalized.replace("endif\n\nifneq ($(wildcard vendor/corvette/",
                                                "endif\nifneq ($(wildcard vendor/corvette/")
            if normalized == data:
                edits[repo, file] = existing
                continue
            if target.read_text() in previous.get((repo, file), ()):
                continue
            if file == "pjx110.mk" or target.read_text() != original(root, repo, file):
                raise ValueError("Local changes in " + str(target))
    for (repo, file), data in edits.items():
        target = dest / repo / file
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or target.read_bytes() != data.encode("utf-8"):
            target.write_text(data, encoding="utf-8", newline="\n")
    print("Adapted", len(edits), "files;", len(changes["omitted"]), "donor entries omitted")
    return changes


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    print(json.dumps(prepare(root, root)["replaced"], indent=2))
