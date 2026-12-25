import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET


SERVICES = {
    "android.hardware.power-service-qti": ("vendor/qcom/opensource/power", "power.xml",
                                           "android.hardware.power", "IPower"),
    "android.hardware.thermal-service.qti": ("hardware/qcom-caf/thermal", "android.hardware.thermal-service.qti.xml",
                                              "android.hardware.thermal", "IThermal"),
    "android.hardware.health-service.qti": ("vendor/qcom/opensource/healthd-ext/aidl",
                                             "android.hardware.health-service.qti.xml",
                                             "android.hardware.health", "IHealth"),
    "android.hardware.boot-service.qti": ("hardware/qcom-caf/bootctrl/aidl", "boot-service.qti.xml",
                                           "android.hardware.boot", "IBootControl"),
    "vendor.qti.hardware.vibrator.service": ("vendor/qcom/opensource/vibrator/aidl",
                                              "vendor.qti.hardware.vibrator.service.xml",
                                              "android.hardware.vibrator", "IVibrator"),
    "vendor.lineage.touch-service.oplus": ("hardware/oplus/aidl/touch",
                                            "vendor.lineage.touch-service.oplus-tg.xml",
                                            "vendor.lineage.touch", "ITouchscreenGesture"),
    "android.hardware.nfc-service.nxp": ("hardware/nxp/nfc/snxxx/aidl/1.0", "nfc-service-nxp.xml",
                                         "android.hardware.nfc", "INfc"),
    "android.hardware.usb-service.qti": ("vendor/qcom/opensource/usb/hal", "android.hardware.usb-service.qti.xml",
                                         "android.hardware.usb", "IUsb"),
    "android.hardware.usb.gadget-service.qti": ("vendor/qcom/opensource/usb/hal",
                                                 "android.hardware.usb.gadget-service.qti.xml",
                                                 "android.hardware.usb.gadget", "IUsbGadget"),
    "android.hardware.sensors-service.multihal": ("hardware/interfaces/sensors/aidl/multihal",
                                                   "android.hardware.sensors-multihal.xml",
                                                   "android.hardware.sensors", "ISensors"),
    "vendor.lineage.livedisplay-service.oplus": ("hardware/oplus/aidl/livedisplay",
                                                  "vendor.lineage.livedisplay-service.oplus-pa.xml",
                                                  "vendor.lineage.livedisplay", "IPictureAdjustment"),
    "vendor.qti.hardware.memtrack-service": ("hardware/qcom-caf/common/memtrack", "memtrack_qti.xml",
                                              "android.hardware.memtrack", "IMemtrack"),
    "android.hardware.weaver2-service.nxp": ("hardware/nxp/weaver/generic/aidl_impl",
                                             "android.hardware.weaver2-service.nxp.xml",
                                             "android.hardware.weaver", "IWeaver"),
    "android.hardware.security.keymint3-service.strongbox.nxp": (
        "hardware/nxp/keymint/generic/HAL", "android.hardware.security.keymint3-service.strongbox.nxp.xml",
        "android.hardware.security.keymint", "IKeyMintDevice"),
    "vendor.qti.hardware.display.composer-service": (
        "hardware/qcom-caf/sm8650/display/composer", "vendor.qti.hardware.display.composer-service.xml",
        "android.hardware.graphics.composer3", "IComposer"),
    "vendor.qti.hardware.display.allocator-service": (
        "hardware/qcom-caf/sm8650/display/gralloc", "vendor.qti.hardware.display.allocator-service.xml",
        "android.hardware.graphics.allocator", "IAllocator"),
    "vendor.qti.hardware.display.demura-service": (
        "hardware/qcom-caf/sm8650/display/oem_services", "vendor.qti.hardware.display.demura-service.xml",
        "vendor.qti.hardware.display.demura", "IDemuraFileFinder"),
}
RC = {"android.hardware.sensors-service.multihal": "android.hardware.sensors-service-multihal.rc",
      "vendor.qti.hardware.memtrack-service": "memtrack_qti.rc",
      "android.hardware.nfc-service.nxp": "nfc-service-nxp.rc"}
RECOVERY = {"android.hardware.boot-service.qti": ".recovery", "android.hardware.health-service.qti": "_recovery"}
LIBS = ["libqtivibratoreffect.oplus.corvette.so", "libstdc++_vendor.so",
        "libvndfwk_detect_jni.qti_vendor.so", "vendor.qti.hardware.vibratorOL.impl.so",
        "hw/android.hardware.graphics.mapper@4.0-impl-qti-display.so"]


def elf(path):
    data = path.read_bytes()
    if data[:6] != b"\x7fELF\x02\x01" or data[16:20] != b"\x03\x00\xb7\x00":
        raise ValueError(f"{path}: expected little-endian AArch64 ET_DYN")
    dynamic = subprocess.check_output(["readelf", "-d", path], text=True)
    if path.suffix == ".so" and f"Library soname: [{path.name}]" not in dynamic:
        raise ValueError(f"{path}: SONAME mismatch")
    return {"sha256": hashlib.sha256(data).hexdigest(),
            "needed": re.findall(r"Shared library: \[([^\]]+)\]", dynamic)}


def verify(top, output, report):
    root = output / "target/product/corvette"
    services = {}
    for name, (directory, manifest, interface, instance) in SERVICES.items():
        src = top / directory
        hals = ET.parse(src / manifest).findall("hal[@format='aidl']")
        suffix = "strongbox" if interface == "android.hardware.security.keymint" else "default"
        fqname = instance + "/" + suffix
        version = {"android.hardware.weaver": "2", "android.hardware.security.keymint": "3",
                   "android.hardware.nfc": "1"}.get(interface)
        if not any(h.findtext("name") == interface and (not version or h.findtext("version") == version)
                   and (fqname in [n.text for n in h.findall("fqname")] or
                        any(i.findtext("name") == instance and i.findtext("instance") == suffix
                            for i in h.findall("interface"))) for h in hals):
            raise ValueError(f"{name}: check source AIDL declaration")
        for recovery in ([False, True] if name in RECOVERY else [False]):
            service = name + (RECOVERY[name] if recovery else "")
            area = "system" if recovery else "vendor"
            base = root / "recovery/root" if recovery else root
            binary = f"{area}/bin/hw/{service}"
            rc = (src / RC.get(service, service + ".rc")).read_text()
            if not re.search(r"^service\s+\S+\s+/" + re.escape(binary) + r"(?:\s|$)", rc, re.M):
                raise ValueError(f"{service}: check source init path")
            info = elf(base / binary)
            if "libbinder_ndk.so" not in info["needed"]:
                raise ValueError(f"{service}: missing binder")
            if recovery and any(not (base / area / "lib64" / dep).is_file() for dep in info["needed"]):
                raise ValueError(f"{service}: missing direct recovery dependency")
            services[service] = dict(info, source_aidl=interface + "." + fqname)
    libs = {name: elf(root / "vendor/lib64" / name) for name in LIBS}
    if LIBS[0] not in libs["vendor.qti.hardware.vibratorOL.impl.so"]["needed"]:
        raise ValueError("Missing corvette vibrator effects library")
    matrix = ET.parse(root / "system/etc/vintf/compatibility_matrix.device.xml").getroot()
    if matrix.get("type") != "framework" or not matrix.findall("hal"):
        raise ValueError("Missing device-specific framework matrix")
    report.write_text(json.dumps({"services": services, "libraries": libs, "partial": True,
                                  "framework_matrix_entries": len(matrix.findall("hal")),
                                  "flashable": False}, indent=2))
    print("ARM64 services:", len(services), "including recovery:", len(RECOVERY),
          "libraries:", len(libs), "source init paths and AIDL names verified")


if __name__ == "__main__":
    verify(*(Path(p).resolve() for p in sys.argv[1:]))
