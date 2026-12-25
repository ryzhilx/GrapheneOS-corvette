import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

from checks.check_hal import elf


WIFI = {
    "android.hardware.wifi-service": ("hardware/interfaces/wifi/aidl/default",
        "android.hardware.wifi-service.rc", "android.hardware.wifi-service.xml", "android.hardware.wifi", "IWifi", "4"),
    "hostapd": ("external/wpa_supplicant_8/hostapd", "hostapd.android.rc",
        "android.hardware.wifi.hostapd.xml", "android.hardware.wifi.hostapd", "IHostapd", "4"),
    "wpa_supplicant": ("external/wpa_supplicant_8/wpa_supplicant/aidl", "android.hardware.wifi.supplicant-service.rc",
        "android.hardware.wifi.supplicant.xml", "android.hardware.wifi.supplicant", "ISupplicant", "6"),
}
AUDIO = "android.hardware.audio.service"
LIBS = ["libwifi-hal.so", "libwifi-hal-qcom.so", "hw/audio.primary.pineapple.so", "hw/android.hardware.audio@7.1-impl.so",
        "hw/android.hardware.audio.effect@7.0-impl.so", "hw/sound_trigger.primary.pineapple.so",
        "libagm.so", "libar-pal.so"]


def symbols(path, mode):
    rows = subprocess.check_output(["nm", "-D", "-P", mode, path], text=True)
    return {row.split()[0].split("@")[0] for row in rows.splitlines()
            if row and row.split()[1] not in ("w", "v")}


def verify(top, output, report):
    root = output / "target/product/corvette/vendor"
    services = {}

    def service(name, rc):
        if not re.search(r"^service\s+\S+\s+/vendor/bin/hw/" + re.escape(name) + r"(?:\s|$)", rc.read_text(), re.M):
            raise ValueError(f"{name}: wrong init service path")
        services[name] = elf(root / "bin/hw" / name)

    for name, (directory, rc, manifest, interface, instance, version) in WIFI.items():
        src = top / directory
        service(name, src / rc)
        if not any(h.findtext("name") == interface and h.findtext("version") == version
                   and h.findtext("fqname") == instance + "/default"
                   for h in ET.parse(src / manifest).findall("hal[@format='aidl']")):
            raise ValueError(f"{name}: unexpected Wi-Fi interface")
    service(AUDIO, top / "hardware/interfaces/audio/common/all-versions/default/service/android.hardware.audio.service.rc")
    hals = ET.parse(top / "device/oneplus/sm8650-common/vintf/manifest_pineapple.xml").findall("hal[@format='hidl']")
    for interface, instance, version in (("android.hardware.audio", "IDevicesFactory", "7.1"),
                                         ("android.hardware.audio.effect", "IEffectsFactory", "7.0")):
        if not any(h.findtext("name") == interface and h.findtext("version") == version
                   and h.findtext("interface/name") == instance and h.findtext("interface/instance") == "default"
                   for h in hals):
            raise ValueError(f"{interface}: check audio manifest")
    libraries = {lib: elf(root / "lib64" / lib) for lib in LIBS}
    if "libwifi-hal.so" not in services["android.hardware.wifi-service"]["needed"]:
        raise ValueError("Check Wi-Fi HAL linkage")
    for lib in ("libwifi-hal.so", "libwifi-hal-qcom.so"):
        if not {"libcld80211.so", "libpasn.so"} <= set(libraries[lib]["needed"]):
            raise ValueError(f"{lib}: check Qualcomm CAF dependencies")
        masked = (root / "lib64" / lib).read_bytes().count(b"%02x:%02x:%02x:**:**:%02x")
        if not masked:
            raise ValueError(f"{lib}: missing Qualcomm MAC log masking")
        libraries[lib]["masked_mac_formats"] = masked
    if "libar-pal.so" not in libraries["hw/audio.primary.pineapple.so"]["needed"]:
        raise ValueError("Check audio PAL linkage")
    donor = top / "vendor/oneplus/sm8650-common/proprietary/vendor/lib64"
    for lib, record in libraries.items():
        if (donor / lib).is_file():
            record["matches_donor"] = record["sha256"] == elf(donor / lib)["sha256"]
    audio = ("hw/audio.primary.pineapple.so", "libar-pal.so", "libagm.so")
    if len({libraries[lib]["matches_donor"] for lib in audio}) != 1:
        raise ValueError("Mixed ColorOS and CAF primary audio stack")
    original = symbols(donor / "libar-pal.so", "--defined-only")
    current = symbols(root / "lib64/libar-pal.so", "--defined-only")
    consumers = {}
    for name in ("libqtigefar.so", "vendor.qti.hardware.pal@1.0-impl.so", "hw/audio.primary.pineapple.so"):
        used = symbols(donor / name, "--undefined-only") & original
        consumers[name] = {"imports": len(used), "missing": sorted(used - current)}
        if not used or (used - current and (name != audio[0] or libraries[name]["matches_donor"])):
            raise ValueError(f"Check donor PAL consumers: {name}")
    report.write_text(json.dumps({"partial": True, "flashable": False, "services": services,
                                  "libraries": libraries, "donor_pal_consumers": consumers}, indent=2))
    print("Wi-Fi and audio: 4 ARM64 services, 8 libraries, source init and VINTF checked")
    print("Donor byte matches:", {k: v["matches_donor"] for k, v in libraries.items() if "matches_donor" in v})
    print("Donor primary audio imports missing in selected PAL:", len(consumers[audio[0]]["missing"]))


if __name__ == "__main__":
    verify(*(Path(p).resolve() for p in sys.argv[1:]))
