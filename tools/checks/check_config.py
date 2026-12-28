import json
from pathlib import Path
import sys


def verify(top, out="out"):
    variables = json.loads((top / out / "soong/soong.pjx110.variables").read_text())
    packages = variables["PartitionVarsForSoongMigrationOnlyDoNotUse"]["ProductPackagesSet"]["all"]
    names = {name.split(":")[0] for group in packages.values() for name in (group or [])}
    blocked = {"gmscore", "phonesky", "googleservicesframework", "gsfproxy", "fakestore",
               "playstore", "googleplayservices", "googleplaystore", "qcc", "com.qti.qcc",
               "libqcc", "libqccdme", "libqccfileservice", "opluseuicc", "euiccpolicyoplus", "euiccpolicy",
               "com.google.android.gms", "com.android.vending", "com.google.android.gsf"}
    for name in names:
        if name.lower() in blocked or any(x in name.lower() for x in ("microg", "gmscore", "gapps")):
            raise ValueError(f"Unexpected preinstalled module: {name}")
    if "android.hardware.weaver2-service.nxp" not in names or "android.hardware.weaver-service.nxp" in names:
        raise ValueError("Check generic NXP Weaver v2 selection")
    if "tri-state-key-calibrate" not in names or {"KeyHandler", "KeyHandlerResTarget"} & names:
        raise ValueError("Check alert slider integration")
    if "KmSetDeviceIds" in names or not {"libminkdescriptor", "libqmi_cci", "libqmiservices",
                                        "libPeripheralStateUtils", "fastbootd", "charger.recovery"} <= names:
        raise ValueError("Check recovery and Qualcomm library selection")
    board = (top / "device/oneplus/sm8650-common/BoardConfigCommon.mk").read_text()
    if ("TARGET_USES_HARDWARE_QCOM_WLAN := false\n" not in board or "wpa_supplicant.conf" not in names
            or "FORCE_USE_ANDROIDMK_FOR_WPA_CONF" in board):
        raise ValueError("Check CAF Wi-Fi configuration")
    settings = variables["VendorVars"]
    expected = {
        "qcom_wifi": {"board_wlan_chip": "qcwcn_caf"},
        "wifi": {"board_wlan_device": "qcwcn", "hidl_feature_aware": "true", "mac_privacy_logging": "true",
                 "hidl_feature_dual_interface": "true", "driver_state_ctrl_param": '"/dev/wlan"'},
        "wpa_supplicant_8": {
            "board_wlan_device": "qcwcn",
            "board_hostapd_private_lib": "//hardware/qcom-caf/wlan/qcwcn:lib_driver_cmd_qcwcn",
            "board_wpa_supplicant_private_lib": "//hardware/qcom-caf/wlan/qcwcn:lib_driver_cmd_qcwcn",
        },
        "qti_vibrator": {"effect_lib": "//device/oneplus/corvette:libqtivibratoreffect.oplus.corvette"},
        "qtipower": {"mode_ext_lib": "//hardware/oplus:power-ext-oplus"},
        "qtiaudio": {"legacy_libarpal_namespace": "hardware/qcom-caf/sm8650"},
        "qtidisplay": {"gralloc_handle_has_custom_content_md_reserved_size": "true",
                       "gralloc_handle_has_reserved_size": "true",
                       "gralloc_handle_has_ubwcp_format": "true"},
    }
    for group, values in expected.items():
        for name, value in values.items():
            if settings[group].get(name) != value:
                raise ValueError(f"{group}.{name}: expected {value}")
    entries = variables["PartitionVarsForSoongMigrationOnlyDoNotUse"]["ProductCopyFiles"]
    copies = {}
    for entry in entries:
        src, dst, *_ = entry.split(":")
        if dst.endswith(("/com.qti.qcc.vendor_qcc.xml", "/QCC.apk")):
            raise ValueError(f"Unexpected QCC grant or APK: {dst}")
        if not (top / src).is_file():
            raise ValueError(f"Missing copy source {src}")
        if dst in copies and copies[dst] != src:
            raise ValueError(f"Conflicting copy destination {dst}")
        copies[dst] = src
    common = "device/oneplus/sm8650-common/"
    required = {"vendor_ramdisk/first_stage_ramdisk/fstab.qcom": common + "init/fstab.qcom"}
    for path in ["bt_firmware", "dsp", "firmware_mnt"]:
        required[f"vendor/{path}/.keep"] = common + "pjx110-empty"
    if (top / "vendor/oneplus/pjx110-kernel/Image").exists():
        required["kernel"] = "vendor/oneplus/pjx110-kernel/Image"
    for dst, src in required.items():
        if copies.get(dst) != src:
            raise ValueError(f"Unexpected source for {dst}")
    print("Validated hardware configuration:", len(expected), "groups;", len(copies), "copy destinations")
    print("Product module names checked:", len(names), "GmsCompat:", "GmsCompat" in names)
    return {"settings": expected, "destinations": len(copies), "checked": required, "flashable": False,
            "module_names_checked": len(names), "gmscompat": "GmsCompat" in names,
            "excluded_app_modules": ["QCC", "GmsCore", "Phonesky", "microG"]}


if __name__ == "__main__":
    info = verify(Path(sys.argv[1]).resolve(), *sys.argv[3:])
    Path(sys.argv[2]).write_text(json.dumps(info, indent=2))
