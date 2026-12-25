import json
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

from checks.check_hal import elf


RADIO = {
    "data": ("IRadioData", 2),
    "messaging": ("IRadioMessaging", 2),
    "modem": ("IRadioModem", 2),
    "network": ("IRadioNetwork", 2),
    "sap": ("ISap", 1),
    "sim": ("IRadioSim", 2),
    "voice": ("IRadioVoice", 2),
}
DAEMON = "vendor/bin/hw/qcrilNrd"
DATA = "vendor/lib64/libqcrilDataModule.so"
RC = "vendor/etc/init/qcrilNrd.rc"
DB = "vendor/etc/qcril_database/qcrilNr.db"
CONFIG = "vendor/etc/vintf/manifest/android.hardware.radio.config.xml"
LLNDK = {
    "libc": "bionic/libc",
    "libdl": "bionic/libdl",
    "libm": "bionic/libm",
    "libbinder_ndk": "frameworks/native/libs/binder/ndk",
    "liblog": "system/logging/liblog",
    "libvndksupport": "system/core/libvndksupport",
}


def check_init(text):
    for service, args in (("vendor.qcrild", ""), ("vendor.qcrild2", " -c 2")):
        header = f"service {service} /{DAEMON}{args}"
        sections = [s for s in re.split(r"\n(?=\S)", text) if s.startswith(header + "\n")]
        if len(sections) != 1 or not {"user radio", "disabled"} <= set(map(str.strip, sections[0].splitlines())):
            raise ValueError(f"Check radio init service: {service}")
    for baseband in ("msm", "mdm"):
        trigger = f"on property:persist.radio.multisim.config=dsds && property:ro.baseband={baseband}"
        blocks = [b for b in re.split(r"\n(?=on |service )", text) if b.startswith(trigger)]
        if len(blocks) != 1 or re.findall(r"^\s*start (vendor\.qcrild\d*)\s*$", blocks[0], re.M) != [
                "vendor.qcrild", "vendor.qcrild2"]:
            raise ValueError(f"Check DSDS start sequence: {baseband}")


def check_aidl(network, config, binaries):
    entries = {}
    for kind, (interface, version) in RADIO.items():
        name = "android.hardware.radio." + kind
        hal, = [h for h in network.findall("hal[@format='aidl']") if h.findtext("name") == name]
        iface, = hal.findall("interface")
        if (hal.findtext("version") != str(version) or iface.findtext("name") != interface
                or sorted(x.text for x in iface.findall("instance")) != ["slot1", "slot2"]):
            raise ValueError(f"Check DSDS VINTF: {name}")
        lib = "libqcrilDataModule.so" if kind == "data" else "qcrilNr_aidl_IRadio" + kind.title() + ".so"
        entries[name] = (lib, version)
    name = "android.hardware.radio.config"
    hal, = config.findall("hal[@format='aidl']")
    if (hal.findtext("name"), hal.findtext("version"), hal.findtext("fqname")) != (
            name, "2", "IRadioConfig/default"):
        raise ValueError("Check IRadioConfig declaration")
    entries[name] = ("qcrilNr_aidl_IRadioConfig.so", 2)
    for name, (lib, version) in entries.items():
        if f"{name}-V{version}-ndk.so" not in binaries[lib]["needed"]:
            raise ValueError(f"{lib}: missing binding for {name} v{version}")
    return {name: v for name, (_, v) in entries.items()}


def inspect(top):
    common = top / "device/oneplus/sm8650-common"
    src = top / "vendor/oneplus/sm8650-common/proprietary"
    out = top / "out-pjx110-module"
    variables = json.loads((top / "out/soong/soong.pjx110.variables").read_text())
    product = variables["PartitionVarsForSoongMigrationOnlyDoNotUse"]
    packages = set(product["ProductPackagesSet"]["all"]["ProductPackages"])
    for path in (RC, DB):
        if f"{src.relative_to(top)}/{path}:{path}" not in product["ProductCopyFiles"]:
            raise ValueError(f"Missing product copy: {path}")
    if Path(CONFIG).name not in packages or (src / DB).read_bytes()[:16] != b"SQLite format 3\0":
        raise ValueError("Missing radio config or invalid prebuilt database header")
    props = (common / "properties/vendor.prop").read_text().splitlines()
    if [p for p in props if p.startswith("persist.radio.multisim.config=")] != ["persist.radio.multisim.config=dsds"]:
        raise ValueError("Expected DSDS radio configuration")
    check_init((src / RC).read_text())
    for rc in (src / RC, common / "init/init.qcom.rc"):
        subprocess.run([out / "host/linux-x86/bin/host_init_verifier", rc], check=True)
    contexts = out / "soong/.intermediates/system/sepolicy/contexts/vendor_file_contexts"
    labels = (contexts / "android_common/corvette/vendor_file_contexts").read_text()
    if not re.search(r"^/vendor/bin/hw/qcrilNrd\s+u:object_r:rild_exec:s0$", labels, re.M):
        raise ValueError("Check qcrilNrd SELinux label")

    if b"libqcrilDataModule.so\0" not in (src / "vendor/lib64/qcrild_libqcrilnr.so").read_bytes():
        raise ValueError("Review radio data module loading")
    pending = [src / DAEMON, src / DATA]
    binaries, external = {}, set()
    while pending:
        path = pending.pop()
        if path.name in binaries:
            continue
        if path.name.removesuffix(".so") not in packages:
            raise ValueError(f"Radio dependency absent from product list: {path.name}")
        record = elf(path)
        binaries[path.name] = dict(record, path=str(path.relative_to(src)))
        for dep in record["needed"]:
            if Path(dep).name != dep:
                raise ValueError(f"Unexpected DT_NEEDED: {dep}")
            matches = [p for part in ("vendor", "odm") if (p := src / part / "lib64" / dep).is_file()]
            if matches:
                provider, = matches
                pending.append(provider)
            else:
                external.add(dep)
    versions = check_aidl(ET.parse(common / "vintf/network_manifest.xml"), ET.parse(src / CONFIG), binaries)
    candidates = {n: [] for n in external}
    expected = {b["path"] for b in binaries.values()} | {CONFIG}
    prefix = "LOCAL_SOONG_INSTALLED_MODULE := out/target/product/corvette/"
    with (top / "out/soong/Android-pjx110.mk").open() as stream:
        for line in stream:
            if line.startswith(prefix):
                path = line[len(prefix):].strip()
                expected.discard(path)
                name = path.rsplit("/", 1)[-1]
                if name in candidates and path in (f"vendor/lib64/{name}", f"odm/lib64/{name}"):
                    candidates[name].append(path)
    if expected:
        raise ValueError(f"Missing donor targets in Soong: {sorted(expected)}")
    llndk = {}
    for lib, directory in LLNDK.items():
        name = lib + ".so"
        if candidates.pop(name):
            raise ValueError(f"Unexpected vendor copy of {name}")
        source = (top / directory / "Android.bp").read_text()
        symbols = lib + ".map.txt"
        if not (top / directory / symbols).is_file() or not re.search(
                r'llndk:\s*\{\s*symbol_file:\s*"' + re.escape(symbols) + '"', source):
            raise ValueError(f"Check LLNDK symbol map: {name}")
        llndk[name] = directory + "/" + symbols
    unresolved = sorted(n for n, paths in candidates.items() if len(paths) != 1)
    if unresolved:
        raise ValueError(f"Check missing or ambiguous radio dependencies: {unresolved}")
    print("Radio: DSDS, 2 init scripts, rild_exec,", len(versions), "AIDL versions,",
          len(binaries), "donor ELF files,", len(candidates), "vendor/odm candidates,", len(llndk), "LLNDK maps")
    return {"source_only": True, "flashable": False, "runtime_tested": False, "mode": "dsds",
            "aidl": versions, "binaries": binaries, "external_candidates": candidates,
            "llndk": llndk}


if __name__ == "__main__":
    result = inspect(Path(sys.argv[1]).resolve())
    Path(sys.argv[2]).write_text(json.dumps(result, indent=2, sort_keys=True))
