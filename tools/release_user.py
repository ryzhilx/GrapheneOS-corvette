import argparse
import concurrent.futures
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

from checks.check_boot import digest, ramdisk
from checks.check_plan import GROUPS, LOCATIONS, OTA
from checks.touch import verify_touch
from checks.uff import UFF, FIXED_SHA256 as UFF_SHA256
from checks.cne import verify_cne
from checks.qualcomm import verify_diagnostics, verify_odm_init, verify_qualcomm, verify_vendor_init
import dlkm
import oemcrypto
import apex_apps

WORK = Path(os.environ.get("CORVETTE_WORK", Path.home() / "corvette-work"))
TOP = Path(os.environ.get("CORVETTE_TOP", Path.home() / "pjx110"))
KEYS = Path(os.environ.get("CORVETTE_RELEASE_KEYS", Path.home() / "corvette-release-keys"))
OUT_RELEASE = Path(os.environ.get("CORVETTE_OUT_RELEASE", WORK / "out-release"))
DONOR_ARCHIVE = Path(os.environ.get("CORVETTE_DONOR_ARCHIVE", WORK / "donor/pjx110.tar"))
TREE = TOP / ".repo/pjx110-release-user"
INPUT_ZIP = TOP / ".repo/pjx110-release-user-input.zip"
SIGNED_ZIP = TOP / ".repo/pjx110-release-user-signed.zip"
SIGNED_TREE = TOP / ".repo/pjx110-release-user-signed"
RELEASE_NAME_PREFIX = "GrapheneOS-corvette-PJX110-17-RELEASE-"
CAMERA_PACKAGE = "app.grapheneos.camera"
CAMERA_VERSION = "99-corvette"
CAMERA_VERSION_CODE = "99"
DTBO_THERMAL = "29eb404fb1f8080135203082285f0c8b9fef592a792e9e35cfbb67ce7d9760d8"
DTBO_BYTES = 1851392
HEALTH_SHA256 = "e74d6756e5cbb281678d7b9b00b74bc85e13550ab22598cf1754b373f8c75233"
BT_JNI_SHA256 = "944e4a0780b603e41af5911dcc1c20299347a3aa487b827c7743989251b50012"
# PJX110 2026122803: NICM host rules on reverse RMNET 0..3.
NETD_SHA256 = "b81eae8948ae742143dcb2de14ba2eb81d026f117c06d4db488ede52f8d1e5b9"
# Reviewed together for 2026122904. Recheck both sides of the BPF attachment ABI.
PATCH_SET_SHA256 = "13fe10483293aad3285f21d08ae8ac034ca0e521b2f6edfcae13449432aa6dd6"
EXCLUDED_MODULES = {
    "qcom_iommu_debug.ko", "qcom-cpufreq-hw-debug.ko", "debugcc-cliffs.ko", "debugcc-volcano.ko",
    "coresight-hwevent.ko", "stm_console.ko", "stm_ftrace.ko", "stm_heartbeat.ko",
}
LOAD_LISTS = {
    "VENDOR_DLKM/lib/modules/modules.load": "11732bd9e3c0f947133208bdf2f90d6c9a77dbc0fbb9262857da4f5ed0ea5dae",
    "VENDOR_BOOT/RAMDISK/lib/modules/modules.load": "3b4278c029cdebe73a3febcd11599878f7c47c857996d902ebc62e6d5375467f",
    "VENDOR_BOOT/RAMDISK/lib/modules/modules.load.recovery": "9360bd06751071be35351cde39fccbcae679568a97e5e225bd55b1ed85424bc8",
}
DTB_SHA256 = {
    "baseline": "d1f96efab00079a61d86193fd5404c62405efa613c234fcad69876e8393760a3",
    "pineapple-dt-exp01": "6ebd312eaacf17f70785e4bca1e33f70d7ed01b1f9ca462cddc9c1da01aa07d3",
}
SYSTEM_FIXES = {
    "bin/netd": NETD_SHA256,
    "etc/bpf/cputimeinstate/timeInState.bpf":
        "cd8b7edeae90c97185c73b829c281f1ac4337cc3eda9979d3f9ce7a92ca393c9",
    "lib64/libtimeinstate.so": "bee22de077e9053062a4c2fe6e74e4dea74fb19ad2ceda2711ac0d4b73a51a6a",
}
SYSTEMUI_OLD = "0952062075133c814dd53b157d0c566cbe14a3e71203d56444a61b791fa93094"
AVB_KEYS = {
    "boot": "avb_boot.pem",
    "dtbo": "avb_dtbo.pem",
    "recovery": "avb_recovery.pem",
    "vbmeta": "avb_vbmeta.pem",
    "vbmeta_system": "avb_vbmeta_system.pem",
    "vbmeta_vendor": "avb_vbmeta_vendor.pem",
}
SYSTEMUI_FILES = [
    "SYSTEM_EXT/priv-app/SystemUI/SystemUI.apk",
    "SYSTEM_EXT/priv-app/SystemUI/oat/arm64/SystemUI.odex",
    "SYSTEM_EXT/priv-app/SystemUI/oat/arm64/SystemUI.vdex",
]
AUDIO_FILES = {
    "hw/audio.primary.pineapple.so": "4433061877f145b663a85ea15dd1e8dc7340283cbc028564c11ec93cc8673261",
    "libar-pal.so": "bb80a0f769d800d9cbbe50b69e9f879c7f7f406af64c739a139b8e8b470c521b",
    "libagm.so": "65fc6d9cc5621920951975e9d4d661f12692116f103897a4bf7db3a304bad208",
}
DSP_FILES = {
    "libsixth_rx_v3_5_21.so": "de2c631441d03adbaa208ab3a0ca7283aaaaf37f79b4f19b2ed247f6f4ea662b",
    "nlc_bgth_v1_5.so": "cf11d9e9d8e48783024c737657a159c49f7ad2298aa7d163795b9ccb74e87540",
    "capi_opve_v2_0.so": "c3b9d323654b125aa5937329071b84c101c6e70d5208b5af7678d1ae41592b8a",
}
PERFD = "VENDOR/lib64/libqti-perfd.so"
PERFD_STOCK = "e89635e8a96dc7ac4615dd1b63bd1c64009a6ef44fbe0cfe9bb7929a4624bdf4"
PERFD_WALT = "ac5e44dabe531c43c3508ed7b5514d48ac3b6fd936e4a0234f8182f3fe166e43"
PERFD_NATIVE = "9a4aeabff5ff53fd2e447ebcdb48fb08b93b7528e4f320cdd3471a29dec1acd7"
PERF_BOOSTS = "VENDOR/etc/perf/perfboostsconfig.xml"
PERF_NO_STORAGE = "f78dbfe900b9896cc6035ab6e6881168192954c3a5505ba63170fdcefc81436f"
PERF_STORAGE = b"0x42C10000, 0x1,"
PERF_LAUNCH = ((1937, PERF_STORAGE + b" "), (5850, PERF_STORAGE + b" "),
               (8346, b" " + PERF_STORAGE), (12650, b" " + PERF_STORAGE),
               (15602, PERF_STORAGE + b" "))
PERF_INPUTS = {
    "ODM/lib64/liboplus-uah-client.so": "70d77e29f764ee93d3e4f3ce85db12646412079d25366aa7568f57bf3855960e",
    "VENDOR/etc/perf/targetresourceconfigs.xml": "4114b85a5b873e7e833dd17bb99fa1b64b8edc343a89368df21f4205b88bb7a5",
    PERF_BOOSTS: "ece0de5309a1c5684e227ae41e93de614cf616c671b7bc3a64a9168b1630e751",
    "VENDOR/etc/perf/commonresourceconfigs.xml": "4feb9491f25d886380fc20fd08e3c938673133e946f06dacc22ca3052d6af0cf",
    "VENDOR/etc/perf/targetconfig.xml": "3f01b82209018139429f2ed336b4d21e010d1ff1f95e99232a7372fecb3c4f1b",
}


def perf_input(path):
    if path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("Invalid performance input: " + path.name)
    return path.read_bytes()


def replace_perf(path, result):
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        staged.write_bytes(result)
        staged.chmod(stat.S_IMODE(path.stat().st_mode))
        os.replace(staged, path)


def configure_perf(tree):
    tree = tree.resolve()
    data = perf_input(tree / PERFD)
    if hashlib.sha256(data).hexdigest() not in (PERFD_STOCK, PERFD_WALT, PERFD_NATIVE):
        raise ValueError("Unexpected perfd version")
    boosts = perf_input(tree / PERF_BOOSTS)
    current = hashlib.sha256(boosts).hexdigest()
    if current not in (PERF_INPUTS[PERF_BOOSTS], PERF_NO_STORAGE):
        raise ValueError("Unexpected launch profiles")
    for name, expected in PERF_INPUTS.items():
        if name != PERF_BOOSTS and hashlib.sha256(perf_input(tree / name)).hexdigest() != expected:
            raise ValueError("Unexpected performance input: " + name)
    props = perf_input(tree / "VENDOR/build.prop").decode().splitlines()
    if not {"ro.product.vendor.device=corvette", "ro.product.vendor.name=pjx110",
            "ro.board.platform=pineapple"}.issubset(props):
        raise ValueError("Expected PJX110 Pineapple vendor")
    result = bytearray(data)
    result[0x2FD78:0x2FD7C] = bytes.fromhex("e9031f2a")
    result[0x30E88:0x30E8C] = bytes.fromhex("201540b9")
    if hashlib.sha256(result).hexdigest() != PERFD_NATIVE:
        raise ValueError("Unexpected perfd routing")
    edited = boosts
    if current != PERF_NO_STORAGE:
        for offset, pair in reversed(PERF_LAUNCH):
            if edited[offset:offset + len(pair)] != pair:
                raise ValueError("Unexpected storage request")
            edited = edited[:offset] + edited[offset + len(pair):]
        if hashlib.sha256(edited).hexdigest() != PERF_NO_STORAGE:
            raise ValueError("Unexpected launch profile edits")
    if edited != boosts:
        replace_perf(tree / PERF_BOOSTS, edited)
    if result != data:
        try:
            replace_perf(tree / PERFD, result)
        except OSError:
            if edited != boosts:
                replace_perf(tree / PERF_BOOSTS, boosts)
            raise


def configure_zram(tree):
    tree = tree.resolve()
    path = tree / "VENDOR/bin/init.kernel.post_boot.sh"
    if path.resolve() != tree / "VENDOR/bin/init.kernel.post_boot.sh" or path.stat().st_nlink != 1:
        raise ValueError("Invalid vendor script path")
    current = path.read_bytes()
    original = current.replace(b"$zRamSizeMB -gt 8192", b"$zRamSizeMB -gt 6144").replace(
        b"let zRamSizeMB=8192", b"let zRamSizeMB=6144")
    if hashlib.sha256(original).hexdigest() != "f3b166d896d8def20f70c119f17f524e605d8bacdf9d8acfef8141895d900154":
        raise ValueError("Unexpected post-boot script")
    trial = original.replace(b"$zRamSizeMB -gt 6144", b"$zRamSizeMB -gt 8192").replace(
        b"let zRamSizeMB=6144", b"let zRamSizeMB=8192")
    if current not in (original, trial) or trial.count(b"8192") != original.count(b"8192") + 2:
        raise ValueError("Unexpected ZRAM limit")
    if current != trial:
        path.write_bytes(trial)


def avbtool(top):
    return [sys.executable, str(top / "external/avb/avbtool.py")]


def run_avb(top, *args):
    subprocess.run(avbtool(top) + [str(a) for a in args], check=True)


def keytool():
    return os.environ.get("KEYTOOL") or shutil.which("keytool") or \
        "/usr/lib/jvm/java-17-openjdk-amd64/bin/keytool"


def apksigner():
    return os.environ.get("APKSIGNER") or shutil.which("apksigner") or str(
        Path(os.environ.get("ANDROID_SDK_ROOT", Path.home() / "android-sdk"))
        / "build-tools/37.0.0/apksigner")


def signer_digests(tool, apk):
    out = subprocess.check_output([tool, "verify", "--print-certs", str(apk)],
                                  text=True, stderr=subprocess.STDOUT)
    return {s.lower() for s in re.findall(
        r"^.*?Signer(?: #\d+)?:?(?: \(minSdkVersion=\d+, maxSdkVersion=\d+\))?"
        r" certificate SHA-256 digest: ([0-9a-f]{64})$", out, re.M | re.I)}


def camera_certificate(keys):
    cert = subprocess.check_output([
        keytool(), "-exportcert", "-keystore", str(keys / "camera-release.p12"),
        "-storetype", "PKCS12", "-alias", "corvette-camera",
        "-storepass:file", str(keys / "camera-release.pass")])
    return hashlib.sha256(cert).hexdigest()


def verify_camera(top, keys, path):
    tools = top / "out/host/linux-x86/bin"
    if not path.is_file():
        raise ValueError("Missing camera APK")
    badging = subprocess.check_output(
        [str(tools / "aapt2"), "dump", "badging", str(path)], text=True)
    m = re.search(r"^package: name='([^']+)' versionCode='([^']+)' versionName='([^']+)'",
                  badging, re.M)
    if not m or m.groups() != (CAMERA_PACKAGE, CAMERA_VERSION_CODE, CAMERA_VERSION):
        raise ValueError("Camera APK is not the corvette release build")
    if signer_digests(apksigner(), path) != {camera_certificate(keys)}:
        raise ValueError("Camera APK is not signed with the release key")


def read_props(text):
    props = {}
    for line in text.splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()
    return props


def verify_chain_release(top, images, keys):
    pubs = {}
    with tempfile.TemporaryDirectory(dir=top / ".repo") as tmp:
        for part, keyname in AVB_KEYS.items():
            if part == "vbmeta":
                continue
            pub = Path(tmp) / (part + ".avbpubkey")
            run_avb(top, "extract_public_key", "--key", keys / keyname, "--output", pub)
            pubs[part] = pub
        args = ["verify_image", "--image", images / "vbmeta.img",
                "--key", keys / "avb_vbmeta.pem"]
        for part, location in LOCATIONS.items():
            args += ["--expected_chain_partition", f"{part}:{location}:{pubs[part]}"]
        run_avb(top, *args)
    expected = {
        "vbmeta": sorted([*LOCATIONS, "init_boot", "vendor_boot"]),
        "vbmeta_system": sorted(GROUPS["system"]),
        "vbmeta_vendor": sorted(GROUPS["vendor"]),
    }
    for name in ("vbmeta", "vbmeta_system", "vbmeta_vendor"):
        info = subprocess.check_output(
            avbtool(top) + ["info_image", "--image", str(images / (name + ".img"))],
            text=True)
        parts = re.findall(r"^\s*Partition Name:\s+(\S+)$", info, re.M)
        if (sorted(parts) != expected[name]
                or not re.search(r"^Algorithm:\s+SHA256_RSA4096$", info, re.M)
                or re.findall(r"^\s*Flags:\s+(\d+)$", info, re.M)[:1] != ["0"]):
            raise ValueError("AVB descriptors: " + name)
    for part in ("boot", "dtbo", "recovery", "vbmeta_system", "vbmeta_vendor"):
        run_avb(top, "verify_image", "--image", images / (part + ".img"),
                "--key", keys / AVB_KEYS[part])


def check_otacerts(archive, name, expected):
    entries = archive.namelist()
    return (len(entries) == 1 and Path(entries[0]).name == name
            and archive.read(entries[0]) == expected)


def verify_recovery_release(top, images, avb_key, cert_name, cert_bytes):
    image = images / "recovery.img"
    with image.open("rb") as stream:
        magic, kernel, size, version = struct.unpack("<8sII24xI", stream.read(44))
    if (magic, kernel, version, image.stat().st_size) != (b"ANDROID!", 0, 4, 104857600) or not size:
        raise ValueError("Recovery header/partition size")
    info = subprocess.check_output(
        avbtool(top) + ["info_image", "--image", str(image)], text=True)
    for field, value in (("Partition Name", "recovery"), ("Algorithm", "SHA256_RSA4096"),
                         ("Rollback Index", "1796428800"), ("Flags", "0")):
        if not re.search(rf"^[ \t]*{field}:\s+{value}$", info, re.M):
            raise ValueError("Recovery AVB: " + field)
    run_avb(top, "verify_image", "--image", image, "--key", avb_key)
    with tempfile.TemporaryDirectory(dir=top / ".repo") as tmp:
        subprocess.run([sys.executable, str(top / "system/tools/mkbootimg/unpack_bootimg.py"),
                        "--boot_img", str(image), "--out", tmp],
                       stdout=subprocess.DEVNULL, check=True)
        files = ramdisk(Path(tmp) / "ramdisk")
    if not stat.S_ISLNK(files["init"][0]) or files["init"][1] != b"/system/bin/init":
        raise ValueError("Recovery init link")
    for binary in ("init", "recovery", "adbd", "update_engine_sideload",
                   "hw/android.hardware.boot-service.qti.recovery",
                   "hw/android.hardware.health-service.qti_recovery",
                   "hw/android.hardware.fastboot-service.example_recovery"):
        mode, data = files["system/bin/" + binary]
        if (not stat.S_ISREG(mode) or not mode & 0o111
                or data[:6] != b"\x7fELF\x02\x01" or data[18:20] != b"\xb7\0"):
            raise ValueError("Recovery binary: " + binary)
    if files["system/etc/recovery.fstab"][1] != (
            top / "device/oneplus/sm8650-common/init/fstab.qcom").read_bytes():
        raise ValueError("Recovery fstab")
    with zipfile.ZipFile(io.BytesIO(files["system/etc/security/otacerts.zip"][1])) as certs:
        if not check_otacerts(certs, cert_name, cert_bytes):
            raise ValueError("Recovery OTA signer")
    missing = {}
    for path, (_, data) in files.items():
        if path.startswith("system/etc/init/") and path.endswith(".rc"):
            for name, exe in re.findall(rb"^service\s+(\S+)\s+(/system/bin/\S+)", data, re.M):
                if exe.decode().lstrip("/") not in files:
                    missing[name.decode()] = exe.decode()
    if missing:
        raise ValueError("Recovery missing services: " + repr(missing))
    return {"sha256": digest(image), "entries": len(files)}


def extract_partition_file(tools, image, rel, fs_type="erofs"):
    with tempfile.TemporaryDirectory(dir=image.parents[1]) as tmp:
        tmp = Path(tmp)
        if fs_type == "erofs":
            subprocess.run([tools / "fsck.erofs", "--extract=" + str(tmp),
                            "--no-preserve", str(image)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return (tmp / rel).read_bytes()
        raw = tmp / "raw.img"
        with image.open("rb") as f:
            sparse = f.read(4) == b"\x3a\xff\x26\xed"
        if sparse:
            subprocess.run([tools / "simg2img", str(image), str(raw)], check=True)
        else:
            raw = image
        out = tmp / "file.bin"
        subprocess.run([tools / "debugfs", "-R", f"dump /{rel} {out}", str(raw)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out.read_bytes()


def same_apk_payload(a, b):
    with zipfile.ZipFile(a) as za, zipfile.ZipFile(b) as zb:
        def entries(z):
            return {n: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()
                    if not n.startswith("META-INF/")}
        if entries(za) != entries(zb):
            return False
    return True


def verify_port_payloads(top, tree, tools, signed=False):
    for rel, h in AUDIO_FILES.items():
        if digest(tree / "VENDOR" / ("lib64/" + rel)) != h:
            raise ValueError("Vendor audio mismatch: " + rel)
    for rel, h in DSP_FILES.items():
        if digest(tree / "ODM/lib/rfsa/adsp" / rel) != h:
            raise ValueError("ODM DSP mismatch: " + rel)
    health = "VENDOR/bin/hw/android.hardware.health-service.qti"
    health_hash = digest(tree / health)
    if not (tree / "VENDOR/bin/hw/android.hardware.health-service.qti").is_file():
        raise ValueError("Missing health service")
    if digest(tree / "ODM/lib64/liboemcrypto.so") != oemcrypto.LIBRARY:
        raise ValueError("OEMCrypto mismatch")
    root = top / "out/target/product/corvette/system_ext"
    for rel in SYSTEMUI_FILES:
        build_rel = rel.removeprefix("SYSTEM_EXT/")
        if rel.endswith(".apk"):
            if signed:
                if not same_apk_payload(tree / rel, root / build_rel):
                    raise ValueError("SystemUI APK payload differs from user build")
            elif digest(tree / rel) != digest(root / build_rel):
                raise ValueError("SystemUI does not match user build: " + rel)
        elif digest(tree / rel) != digest(root / build_rel):
            raise ValueError("SystemUI does not match user build: " + rel)
    imgs = tree / "IMAGES"
    with tempfile.TemporaryDirectory(dir=tree.parent) as tmp:
        subprocess.run([tools / "fsck.erofs", "--extract=" + tmp, "--no-preserve",
                        str(imgs / "vendor.img")], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for rel, h in AUDIO_FILES.items():
            if digest(Path(tmp) / "lib64" / rel) != h:
                raise ValueError("vendor.img audio mismatch: " + rel)
        for rel, h in DSP_FILES.items():
            if digest(Path(tmp) / "lib/rfsa/adsp" / rel) != h:
                raise ValueError("vendor.img DSP mismatch: " + rel)
        if digest(Path(tmp) / "bin/hw/android.hardware.health-service.qti") != health_hash:
            raise ValueError("vendor.img health mismatch")
    for rel in SYSTEMUI_FILES:
        build_rel = rel.removeprefix("SYSTEM_EXT/")
        data = extract_partition_file(tools, imgs / "system_ext.img", build_rel, "ext4")
        if rel.endswith(".apk"):
            if not same_apk_payload(io.BytesIO(data), root / build_rel):
                raise ValueError("system_ext.img SystemUI APK payload mismatch: " + rel)
        elif hashlib.sha256(data).hexdigest() != digest(root / build_rel):
            raise ValueError("system_ext.img SystemUI mismatch: " + rel)
    return health_hash


def console_args(args):
    return [arg for arg in args.split() if arg.split("=", 1)[0] in
            ("console", "earlycon", "earlyprintk", "androidboot.console", "androidboot.serialconsole")]


def verify_console(config):
    lines = [line for line in config.splitlines() if line.startswith("CONFIG_CMDLINE=")]
    match = re.fullmatch(r'CONFIG_CMDLINE="([^"]*)"', lines[0]) if len(lines) == 1 else None
    if not match or console_args(match[1]) != ["console=null"]:
        raise ValueError("Expected only console=null in CONFIG_CMDLINE; rebuild VA48 kernel inputs")


def verify_forced_modules(top, keys, tree):
    from kernel_inputs import verify_signatures
    inputs = top / "vendor/oneplus/pjx110-kernel"
    cert = subprocess.check_output(["openssl", "x509", "-in", keys / "kernel_modules.pem",
                                    "-outform", "DER"])
    image = (tree / "BOOT/kernel").read_bytes()
    if cert not in image or image != (inputs / "Image").read_bytes():
        raise ValueError("Kernel image or trusted module certificate mismatch")
    modules = {}
    for path, expected_hash in LOAD_LISTS.items():
        if digest(tree / path) != expected_hash:
            raise ValueError("Unexpected module load order: " + path)
    for partition, folder, count in (("SYSTEM_DLKM", "system_dlkm", 60),
                                     ("VENDOR_DLKM", "vendor_dlkm", 336),
                                     ("VENDOR_BOOT", "vendor_ramdisk", 365)):
        expected = {p.name: digest(p) for p in (inputs / folder).glob("*.ko")
                    if p.name not in EXCLUDED_MODULES}
        found = set()
        for module in (tree / partition).rglob("*.ko"):
            if digest(module) != expected.get(module.name):
                raise ValueError("Module changed during packaging: " + str(module))
            first = modules.setdefault(module.name, module)
            if first != module and digest(first) != expected[module.name]:
                raise ValueError("Inconsistent module copies: " + module.name)
            found.add(module.name)
        if len(found) != count or found != expected.keys():
            raise ValueError("Incorrect signed module inventory: " + partition)
    if len(modules) != 514:
        raise ValueError("Expected 514 distinct signed modules")
    for path in tree.rglob("*.ko"):
        if path.relative_to(tree).parts[0] not in {"SYSTEM_DLKM", "VENDOR_DLKM", "VENDOR_BOOT"}:
            raise ValueError("Unexpected kernel module: " + str(path))
    verify_signatures(modules.values(), top / "kernel/oneplus/sm8650/scripts/extract-module-sig.pl", cert)


def verify_dtb(tree, image=None):
    profile = os.environ.get("CORVETTE_DTB_PROFILE", "baseline")
    data = (tree / "VENDOR_BOOT/dtb").read_bytes()
    if hashlib.sha256(data).hexdigest() != DTB_SHA256.get(profile):
        raise ValueError("Unexpected DTB for profile " + profile)
    if data != (tree / "RECOVERY/dtb").read_bytes():
        raise ValueError("Recovery and vendor boot DTB inputs differ")
    if image is None:
        return
    with image.open("rb") as stream:
        header = stream.read(4096)
        if header[:8] != b"VNDRBOOT" or struct.unpack_from("<II", header, 8) != (4, 4096):
            raise ValueError("Unexpected vendor boot header")
        ramdisk_size, = struct.unpack_from("<I", header, 24)
        if struct.unpack_from("<II", header, 2096) != (2128, len(data)):
            raise ValueError("Unexpected vendor boot DTB size")
        stream.seek(4096 + ((ramdisk_size + 4095) // 4096) * 4096)
        if stream.read(len(data)) != data:
            raise ValueError("DTB mismatch in vendor_boot.img")


def verify_kernel(tree, top, keys):
    verify_dtb(tree)
    version = (tree / "META/kernel_version.txt").read_text().strip()
    configs = (tree / "META/kernel_configs.txt").read_text()
    verify_console(configs)
    for path in ("BOOT/cmdline", "VENDOR_BOOT/vendor_cmdline"):
        if console_args((tree / path).read_text()):
            raise ValueError("Unexpected console override in " + path)
    bootconfig = (tree / "VENDOR_BOOT/vendor_bootconfig").read_text()
    if console_args(bootconfig) != ["androidboot.serialconsole=0"]:
        raise ValueError("Expected androidboot.serialconsole=0 in vendor bootconfig")
    config = set(configs.splitlines())
    embedded = subprocess.check_output(
        [sys.executable, top / "build/make/tools/extract_kernel.py", "--input", tree / "BOOT/kernel",
         "--output-configs", "-"], text=True)
    if set(embedded.splitlines()) != config:
        raise ValueError("Kernel configuration differs from target-files metadata")
    required = {"CONFIG_ARM64_4K_PAGES=y", "CONFIG_ARM64_VA_BITS=48",
                "CONFIG_PGTABLE_LEVELS=4", "CONFIG_MODULE_SIG_SHA256=y",
                'CONFIG_LOCALVERSION="-corvette-va48"'}
    required.update({
        "CONFIG_MODULE_SIG_FORCE=y", "CONFIG_RANDSTRUCT_FULL=y", "CONFIG_TRIM_UNUSED_KSYMS=y",
        "CONFIG_ARM64_BTI_KERNEL=y", "CONFIG_ARM64_PTR_AUTH_KERNEL=y", "CONFIG_CFI_CLANG=y",
        "CONFIG_SHADOW_CALL_STACK=y", "CONFIG_RANDOMIZE_KSTACK_OFFSET_DEFAULT=y",
        "CONFIG_SECURITY_LOCKDOWN_LSM_EARLY=y", "CONFIG_LOCK_DOWN_KERNEL_FORCE_CONFIDENTIALITY=y",
        "CONFIG_INIT_ON_ALLOC_DEFAULT_ON=y", "CONFIG_INIT_ON_FREE_DEFAULT_ON=y",
        "CONFIG_PAGE_SANITIZE_VERIFY=y", "CONFIG_DEBUG_CREDENTIALS=y", "CONFIG_DEBUG_SG=y",
        "CONFIG_ARCH_MMAP_RND_BITS=33", "CONFIG_ARCH_MMAP_RND_COMPAT_BITS=16",
        "CONFIG_MAGIC_SYSRQ_DEFAULT_ENABLE=0x0",
        "CONFIG_RANDOMIZE_BASE=y", "CONFIG_ARM64_E0PD=y", "CONFIG_UNMAP_KERNEL_AT_EL0=y",
        "CONFIG_ARM64_MTE=y", "CONFIG_KASAN_HW_TAGS=y", "CONFIG_IOMMU_DEFAULT_DMA_STRICT=y",
        "CONFIG_ARM_SMMU_DISABLE_BYPASS_BY_DEFAULT=y", "CONFIG_HARDENED_USERCOPY=y",
        "CONFIG_FORTIFY_SOURCE=y", "CONFIG_STRICT_KERNEL_RWX=y", "CONFIG_STRICT_MODULE_RWX=y",
    })
    if not version.startswith("6.1.196-corvette-va48-") or required - config:
        raise ValueError(f"Unexpected release kernel {version}; missing {sorted(required - config)}")
    if b"grapheneos_flags\0" not in (tree / "BOOT/kernel").read_bytes():
        raise ValueError("Kernel is missing grapheneos_flags")
    verify_forced_modules(top, keys, tree)
    return version


def verify_device_properties(tree):
    vendor = read_props((tree / "VENDOR/build.prop").read_text())
    if (vendor.get("ro.product.name_for_attestation") != "PJX110" or
            vendor.get("ro.product.device_for_attestation") != "OP5D06L1"):
        raise ValueError("Missing or incorrect PJX110 attestation properties in VENDOR/build.prop")
    if (vendor.get("debug.sf.disable_client_composition_cache") != "0" or
            vendor.get("debug.sf.enable_gl_backpressure") != "1"):
        raise ValueError("Incorrect PJX110 SurfaceFlinger properties in VENDOR/build.prop")
    odm = read_props((tree / "ODM/etc/build.prop").read_text())
    if odm.get("remote_provisioning.strongbox.rkp_only") != "true":
        raise ValueError("Missing PJX110 StrongBox RKP Only in ODM/etc/build.prop")


def verify_release_fixes(tree, tools):
    if digest(tree / "ODM" / UFF) != UFF_SHA256:
        raise ValueError("Missing or unexpected UFF Netlink buffer fix")
    for name, expected in SYSTEM_FIXES.items():
        if digest(tree / "SYSTEM" / name) != expected:
            raise ValueError("Unexpected release binary: " + name)
    verify_device_properties(tree)
    verify_touch(tree / "ODM/etc/init")
    verify_cne(tree)
    verify_qualcomm(tree)
    verify_diagnostics(tree)
    with (tree / "IMAGES/dtbo.img").open("rb") as f:
        if hashlib.sha256(f.read(DTBO_BYTES)).hexdigest() != DTBO_THERMAL:
            raise ValueError("DTBO is not the verified thermal build")
    if digest(tree / "VENDOR/bin/hw/android.hardware.health-service.qti") != HEALTH_SHA256:
        raise ValueError("BatteryMonitor current fix is missing")
    with tempfile.TemporaryDirectory(dir=tree.parent) as tmp:
        dest = Path(tmp) / "bt"
        apex_apps.extract(tools, tree / "SYSTEM/apex/com.android.bt.apex", dest)
        if digest(dest / "lib64/libbluetooth_jni.so") != BT_JNI_SHA256:
            raise ValueError("Bluetooth LE Audio fix is missing")
    with zipfile.ZipFile(tree / "SYSTEM/framework/services.jar") as z:
        if not any(b"mProfileReceiverContext" in z.read(n)
                   for n in z.namelist() if n.endswith(".dex")):
            raise ValueError("CameraServiceProxy fix is missing")
    ltpo = subprocess.check_output(
        [str(tools / "aapt2"), "dump", "badging",
         str(tree / "SYSTEM_EXT/priv-app/OplusLtpo/OplusLtpo.apk")], text=True)
    if "versionCode='2'" not in ltpo or "versionName='1.0.1'" not in ltpo:
        raise ValueError("OplusLtpo per-user fix is missing")
    resources = subprocess.check_output(
        [str(tools / "aapt2"), "dump", "resources",
         str(tree / "ODM/overlay/OPlusFrameworksResCommon.apk")], text=True)
    if "/system/lib/" in resources or "/vendor/lib/" in resources:
        raise ValueError("PinnerService 32-bit entries are still present")


def verify_patch_set(root):
    # Include paths so a move to a different Android project also requires review.
    h = hashlib.sha256()
    for p in sorted(root.rglob("*.patch"), key=lambda p: p.as_posix()):
        h.update(p.relative_to(root).as_posix().encode() + b"\0" + hashlib.sha256(p.read_bytes()).digest())
    if h.hexdigest() != PATCH_SET_SHA256:
        raise ValueError("Review release patch set: " + h.hexdigest())


def verify_source_fixes(top):
    from compat import PATCHES, pending_patches
    verify_patch_set(PATCHES)
    pending = pending_patches(top)
    if pending:
        raise ValueError("Unapplied release patches: " + ", ".join(str(p) for _, p in pending))
    required = {
        "system/core/healthd/BatteryMonitor.cpp": (
            'POWER_SUPPLY_SYSFS_PATH "/battery/current_now"',
            "__builtin_mul_overflow(value, -1000, &value)"),
        "packages/modules/Bluetooth/system/audio_hal_interface/aidl/le_audio_software_aidl.cc":
            ("supported_lc3_frame", "octets >= 20 && octets <= 400"),
        "frameworks/base/services/core/java/com/android/server/camera/CameraServiceProxy.java":
            ("mProfileReceiverContext",),
        "hardware/oplus/ltpo/src/com/crdroid/ltpo/oplus/LtpoSwitchProvider.kt":
            ("UserHandle.getAppId(Binder.getCallingUid())",),
    }
    for rel, needles in required.items():
        text = (top / rel).read_text(encoding="utf8")
        if any(needle not in text for needle in needles):
            raise ValueError("Missing source fix: " + rel)
    pinner = (top / "device/oneplus/sm8650-common/overlay/OPlusFrameworksResCommon/res/"
                     "values/config.xml").read_text(encoding="utf8")
    if "config_defaultPinnerServiceFiles" not in pinner or "/system/lib/" in pinner or "/vendor/lib/" in pinner:
        raise ValueError("Missing PinnerService source fix")
    dts = (top / "kernel/oneplus/sm8650-devicetrees/oplus/"
                  "corvette-23814-pineapple-overlay.dts").read_text(encoding="utf8")
    if "qcom,msm-id" not in dts or dts.count("qcom,adc-tm-type = <0>;") < 2:
        raise ValueError("Missing thermal DTBO source fix")


def prepare(top, keys, archive):
    root = top / "out/target/product/corvette"
    original = root / "obj/PACKAGING/target_files_intermediates/pjx110-target_files"
    tools = top / "out/host/linux-x86/bin"
    if TREE.exists():
        raise FileExistsError(TREE)
    if not original.is_dir():
        raise ValueError("Run the full user otapackage first")
    verify_source_fixes(top)
    verify_kernel(original, top, keys)
    verify_release_fixes(original, tools)
    props = read_props((original / "SYSTEM/build.prop").read_text())
    if (props.get("ro.build.type") != "user" or props.get("ro.build.tags") != "test-keys"
            or ":user/test-keys" not in props.get("ro.system.build.fingerprint", "")):
        raise ValueError("Unexpected user build properties: " + repr(
            (props.get("ro.build.type"), props.get("ro.build.tags"), props.get("ro.system.build.fingerprint"))))
    for rel in SYSTEMUI_FILES:
        if not (original / rel).is_file() or digest(original / rel) != digest(root / "system_ext" / rel.removeprefix("SYSTEM_EXT/")):
            raise ValueError("User target-files do not contain current SystemUI: " + rel)
    verify_camera(top, keys, original / "PRODUCT/app/Camera/Camera.apk")
    init_rc = (original / "ODM/etc/init/init.oplus.rc").read_text(errors="replace")
    odm_rc = (original / "ODM/etc/init/hw/init.oplus.display.rc").read_text(errors="replace")
    if init_rc.count("chmod 0000 /sys/kernel/oplus_display/hbm") < 2 or \
            "chmod 0666 /sys/kernel/oplus_display/hbm" in init_rc or \
            "chmod 0666 /sys/kernel/oplus_display/hbm" in odm_rc or \
            "chmod 0000 /sys/kernel/oplus_display/hbm" not in odm_rc:
        raise ValueError("HBM init policy missing")
    rro = original / "VENDOR/overlay/Settings__pjx110__auto_generated_rro_vendor.apk"
    resources = subprocess.check_output([str(tools / "aapt2"), "dump", "resources", str(rro)], text=True)
    for name, value in (("config_chargingSlowlyThreshold", "5000000"),
                        ("config_chargingFastThreshold", "7500000")):
        if not re.search(r"integer/" + name + r"\s*\n\s*\(\)\s+" + value, resources):
            raise ValueError("Charging threshold RRO: " + name)
    verify_chain_release(top, original / "IMAGES", keys)
    verify_recovery_release(top, original / "IMAGES", keys / "avb_recovery.pem",
                            "testkey.x509.pem",
                            (top / "build/make/target/product/security/testkey.x509.pem").read_bytes())

    shutil.copytree(original, TREE, symlinks=True)
    images = TREE / "IMAGES"
    donor = top / "vendor/oneplus/sm8650-common/proprietary/vendor/lib64"
    paths = {"lib64/" + n: (donor / n, h) for n, h in AUDIO_FILES.items()}
    paths.update({"lib/rfsa/adsp/" + n: (original / "ODM/lib/rfsa/adsp" / n, h)
                  for n, h in DSP_FILES.items()})
    health = "bin/hw/android.hardware.health-service.qti"
    paths[health] = (original / "VENDOR" / health, digest(original / "VENDOR" / health))
    for src, h in paths.values():
        if digest(src) != h:
            raise ValueError("Source payload mismatch: " + str(src))
    config = TREE / "META/vendor_filesystem_config.txt"
    lines = config.read_text().splitlines()
    for rel, (src, _) in paths.items():
        dst = TREE / "VENDOR" / rel
        if rel.startswith("lib/rfsa/"):
            if dst.exists() or any(l.startswith("vendor/" + rel + " ") for l in lines):
                raise ValueError("Unexpected DSP target: " + rel)
            lines.append(f"vendor/{rel} 0 0 644 capabilities=0x0")
        elif not dst.is_file() or dst.is_symlink():
            raise ValueError("Missing vendor target: " + rel)
        shutil.copyfile(src, dst)
    config.write_text("\n".join(sorted(lines)) + "\n")
    oemcrypto.install(top, TREE, archive)
    dlkm.install(top, TREE)
    configure_perf(TREE)
    configure_zram(TREE)
    for n in ("odm.img", "system_dlkm.img", "vendor.img", "vbmeta_vendor.img",
              "vbmeta_system.img", "vbmeta.img"):
        p = images / n
        if p.exists():
            p.unlink()
    subprocess.run([str(tools / "add_img_to_target_files"), "-a", str(TREE)], check=True)
    verify_chain_release(top, images, keys)
    oemcrypto.verify(tools, TREE)
    dlkm.verify(top, tools, TREE)
    verify_port_payloads(top, TREE, tools)
    verify_recovery_release(top, images, keys / "avb_recovery.pem", "testkey.x509.pem",
                            (top / "build/make/target/product/security/testkey.x509.pem").read_bytes())
    allowed = {"odm", "system_dlkm", "vendor", "vbmeta_system", "vbmeta_vendor", "vbmeta"}
    changed = []
    for name in OTA:
        if digest(original / f"IMAGES/{name}.img") != digest(images / f"{name}.img"):
            changed.append(name)
            if name not in allowed:
                raise ValueError("Unexpected changed image: " + name)
    if not {"odm", "system_dlkm", "vendor", "vbmeta_system"} <= set(changed):
        raise ValueError("Expected port/header images not rebuilt: " + repr(changed))
    print("Prepared user target-files:", TREE, "changed images:", changed, flush=True)


def zip_tree(src, out_zip):
    if out_zip.exists():
        out_zip.unlink()

    def add(zf, path, rel):
        for entry in sorted(os.scandir(path), key=lambda e: e.name):
            r = rel + entry.name
            st = entry.stat(follow_symlinks=False)
            if entry.is_symlink():
                zi = zipfile.ZipInfo(r)
                zi.create_system = 3
                zi.external_attr = (stat.S_IFLNK | 0o777) << 16
                zf.writestr(zi, os.readlink(entry.path).encode(), compress_type=zipfile.ZIP_STORED)
            elif entry.is_dir(follow_symlinks=False):
                if r == "IMAGES":
                    continue
                zi = zipfile.ZipInfo(r)
                zi.create_system = 3
                zi.external_attr = ((stat.S_IFDIR | 0o755) << 16) | 0x10
                zf.writestr(zi, b"", compress_type=zipfile.ZIP_STORED)
                add(zf, Path(entry.path), r + "/")
            elif entry.is_file(follow_symlinks=False):
                zf.write(entry.path, r, compress_type=zipfile.ZIP_DEFLATED, compresslevel=1)

    with zipfile.ZipFile(out_zip, "w", allowZip64=True) as zf:
        add(zf, src, "")


def extract_zip(src_zip, dest):
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with zipfile.ZipFile(src_zip) as zf:
        for info in zf.infolist():
            name = info.filename
            if name.endswith("/"):
                (dest / name).mkdir(parents=True, exist_ok=True)
                continue
            target = dest / name
            if dest.resolve() not in target.resolve().parents and target.resolve() != dest.resolve():
                raise ValueError("Unsafe zip path: " + name)
            target.parent.mkdir(parents=True, exist_ok=True)
            mode = (info.external_attr >> 16) & 0o170777
            if stat.S_ISDIR(mode):
                target.mkdir(parents=True, exist_ok=True)
                os.chmod(target, stat.S_IMODE(mode) or 0o755)
                continue
            if stat.S_ISLNK(mode):
                os.symlink(zf.read(info).decode(), target)
            else:
                with zf.open(info) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst, 4 * 1024 * 1024)
                os.chmod(target, stat.S_IMODE(mode) or 0o644)


def sign(top, keys, reuse=False):
    tools = top / "out/host/linux-x86/bin"
    if not TREE.is_dir():
        raise ValueError("Run prepare first")
    apex_names = []
    for line in (TREE / "META/apexkeys.txt").read_text().splitlines():
        m = re.search(r'name="([^"]+\.apex)"', line)
        if m:
            apex_names.append(m.group(1))
    if len(apex_names) != 42:
        raise ValueError("Expected 42 APEXes, got " + str(len(apex_names)))
    if not reuse:
        zip_tree(TREE, INPUT_ZIP)
    print("Input target-files zip:", INPUT_ZIP.stat().st_size, "bytes", flush=True)
    args = [str(tools / "sign_target_files_apks"), "--path", str(tools.parent),
            "-d", str(keys), "-o",
            "-k", f"build/make/target/product/security/cts_uicc_2021={keys / 'cts_uicc_2021'}",
             "--threads", "16"]
    for old, new in apex_apps.mappings(keys, apex_apps.inventory(TREE, tools)).items():
        if not Path(str(new) + ".pk8").is_file():
            raise ValueError("Missing APK key: " + str(new))
        args += ["-k", f"{old}={new}"]
    for apex in apex_names:
        safe = apex.removesuffix(".apex").replace(".", "_")
        pkey = keys / "apex" / (safe + "_payload.pem")
        ckey = keys / "apex" / (safe + "_container")
        if not pkey.is_file() or not (keys / "apex" / (safe + "_container.pk8")).is_file() \
                or not (keys / "apex" / (safe + "_container.x509.pem")).is_file():
            raise ValueError("Missing APEX key for " + apex)
        args += ["--extra_apks", f"{apex}={ckey}",
                 "--extra_apex_payload_key", f"{apex}={pkey}"]
    args += [str(INPUT_ZIP), str(SIGNED_ZIP)]
    env = os.environ.copy()
    env["PATH"] = f"{tools}:{top / 'prebuilts/jdk/jdk21/linux-x86/bin'}:" + env.get("PATH", "")
    env["PYTHONPATH"] = f"{top / 'build/make/tools/releasetools'}:{top / 'external/avb'}:" + env.get("PYTHONPATH", "")
    log = top / ".repo/pjx110-release-sign.log"
    print("Signing target-files (APKs + 42 APEX + AVB images)...", flush=True)
    with log.open("w") as stream:
        r = subprocess.run(args, cwd=top, env=env, stdout=stream, stderr=subprocess.STDOUT)
    tail = log.read_text(errors="replace")[-2600:]
    print(tail, flush=True)
    if r.returncode:
        raise RuntimeError(f"Signing failed ({r.returncode}), see {log}")
    if not SIGNED_ZIP.is_file():
        raise ValueError("Signed target-files zip missing")
    print("Signed target-files zip:", SIGNED_ZIP.stat().st_size, "bytes", flush=True)


def verify_signed(top, keys, full=True):
    verify_source_fixes(top)
    tools = top / "out/host/linux-x86/bin"
    if not SIGNED_ZIP.is_file():
        raise ValueError("Run sign first")
    if not SIGNED_TREE.is_dir():
        extract_zip(SIGNED_ZIP, SIGNED_TREE)
    kernel_version = verify_kernel(SIGNED_TREE, top, keys)
    verify_release_fixes(SIGNED_TREE, tools)
    props = read_props((SIGNED_TREE / "SYSTEM/build.prop").read_text())
    fp = props.get("ro.system.build.fingerprint", "")
    if (props.get("ro.build.type") != "user" or props.get("ro.build.tags") != "release-keys"
            or ":user/release-keys" not in fp or props.get("ro.debuggable") != "0"
            or props.get("ro.secure") != "1"):
        raise ValueError("Unexpected signed props: " + repr(
            (props.get("ro.build.type"), props.get("ro.build.tags"), fp,
             props.get("ro.debuggable"), props.get("ro.secure"))))
    misc = read_props((SIGNED_TREE / "META/misc_info.txt").read_text())
    default_cert = misc.get("default_system_dev_certificate", "")
    if not default_cert.endswith("/releasekey") or "testkey" in default_cert:
        raise ValueError("Unexpected default cert: " + default_cert)
    for k, v in misc.items():
        if k.startswith("avb_") and k.endswith("_key_path"):
            if "testkey" in v or not v.endswith(".pem"):
                raise ValueError("Test AVB key in misc_info: " + k + "=" + v)
    apkcerts = (TREE / "META/apkcerts.txt").read_text().splitlines()
    verify_chain_release(top, SIGNED_TREE / "IMAGES", keys)
    verify_recovery_release(top, SIGNED_TREE / "IMAGES", keys / "avb_recovery.pem",
                            "releasekey.x509.pem", (keys / "releasekey.x509.pem").read_bytes())
    health_hash = verify_port_payloads(top, SIGNED_TREE, tools, signed=True)
    oemcrypto.verify(tools, SIGNED_TREE)
    dlkm.verify(top, tools, SIGNED_TREE)
    for rel in ("SYSTEM/etc/security/otacerts.zip", "RECOVERY/RAMDISK/system/etc/security/otacerts.zip"):
        p = SIGNED_TREE / rel
        with zipfile.ZipFile(p) as z:
            if not check_otacerts(z, "releasekey.x509.pem", (keys / "releasekey.x509.pem").read_bytes()):
                raise ValueError("Bad OTA certs: " + rel)
    camera_rel = Path("PRODUCT/app/Camera/Camera.apk")
    verify_camera(top, keys, TREE / camera_rel)
    if digest(SIGNED_TREE / camera_rel) != digest(TREE / camera_rel):
        raise ValueError("Camera changed during signing")
    if not full:
        print("Signed target-files structural checks passed; fingerprint:", fp, flush=True)
        return {"fingerprint": fp, "health_sha256": health_hash}
    key_digests = {}
    for p in [*keys.glob("*.x509.pem"), *(keys / "apex-apps").glob("*.x509.pem")]:
        out = subprocess.check_output(["openssl", "x509", "-in", str(p), "-noout",
                                       "-fingerprint", "-sha256"], text=True)
        key_digests[str(p)] = out.strip().split("=", 1)[1].replace(":", "").lower()
    apk_expect = {}
    for line in apkcerts:
        m = re.search(r'name="([^"]+)" certificate="([^"]+)"', line)
        if not m:
            continue
        name, cert = m.group(1), m.group(2)
        if cert.startswith("build/make/target/product/security/"):
            cert = str(keys / Path(cert).name.replace("testkey.", "releasekey."))
        apk_expect[name] = cert
    sources = {p.relative_to(TREE) for p in TREE.rglob("*.apk") if p.is_file()}
    apks = [p for p in SIGNED_TREE.rglob("*.apk") if not p.is_symlink() and p.is_file()]
    if not sources or sources != {p.relative_to(SIGNED_TREE) for p in apks}:
        raise ValueError("APK inventory changed")
    apksigner_bin = apksigner()
    def check_signature(p, expected):
        if signer_digests(apksigner_bin, p) != {expected.lower()}:
            raise ValueError("APK signature mismatch: " + str(p.relative_to(SIGNED_TREE)))
    def check_apk(p):
        cert = apk_expect[p.name]
        if cert == "PRESIGNED":
            if digest(p) != digest(TREE / p.relative_to(SIGNED_TREE)):
                raise ValueError("Presigned APK changed: " + p.name)
            return
        check_signature(p, key_digests[cert])
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        list(pool.map(check_apk, apks))
    check_signature(SIGNED_TREE / camera_rel, camera_certificate(keys))
    expected_apex = {}
    for line in (SIGNED_TREE / "META/apexkeys.txt").read_text().splitlines():
        m = re.search(r'name="([^"]+\.apex)"', line)
        if m:
            expected_apex[m.group(1)] = True
    apex_files = [p for p in SIGNED_TREE.rglob("*") if p.is_file()
                  and (p.name.endswith(".apex") or p.name.endswith(".capex"))]
    seen = set()
    embedded = apex_apps.inventory(TREE, tools)
    for p in apex_files:
        name = p.name.removesuffix(".capex") + (".apex" if p.name.endswith(".capex") else "")
        if name not in expected_apex or name in seen or p.suffix != ".apex":
            raise ValueError("Unexpected APEX: " + str(p))
        seen.add(name)
        safe = name.removesuffix(".apex").replace(".", "_")
        pub = (keys / "apex" / (safe + "_payload.avbpubkey")).read_bytes()
        with zipfile.ZipFile(p) as z:
            if z.read("apex_pubkey") != pub:
                raise ValueError("APEX payload pubkey mismatch: " + name)
            with tempfile.TemporaryDirectory(dir=top / ".repo") as tmp:
                tmp = Path(tmp)
                exp_c = subprocess.check_output(
                    ["openssl", "x509", "-in", str(keys / "apex" / (safe + "_container.x509.pem")),
                     "-noout", "-fingerprint", "-sha256"], text=True).strip().split("=", 1)[1].replace(":", "").lower()
                check_signature(p, exp_c)
                payload = tmp / "apex_payload.img"
                payload.write_bytes(z.read("apex_payload.img"))
                run_avb(top, "verify_image", "--image", payload,
                        "--key", keys / "apex" / (safe + "_payload.pem"))
                apps = apex_apps.extract(tools, p, tmp / "apps")
                if sorted(a.name for a in apps) != sorted(embedded[name]):
                    raise ValueError("Embedded APK list changed: " + name)
                for app in apps:
                    prefix = apex_apps.key_for(keys, embedded[name][app.name])
                    check_signature(app, key_digests[str(prefix) + ".x509.pem"])
        print("APEX OK:", name, flush=True)
    if len(seen) != 42:
        raise ValueError(f"Expected 42 signed APEX, saw {len(seen)}")
    print("Verified signed target-files:", fp, flush=True)
    return {"fingerprint": fp, "kernel_release": kernel_version, "apks": len(apks),
            "apex": len(seen), "health_sha256": health_hash}


def package(top, keys, dest, *, tree=None, suffix=""):
    tools = top / "out/host/linux-x86/bin"
    tree = tree or SIGNED_TREE
    if not tree.is_dir():
        raise ValueError("Run sign/verify first")
    dest.mkdir(parents=True, exist_ok=True)
    base = top / (".repo/pjx110-release-user-ota" + suffix)
    ota, meta, log = (base.with_suffix(ext) for ext in (".zip", ".metadata", ".log"))
    host = top / "out/host/linux-x86"
    env = os.environ.copy()
    env["PATH"] = f"{host / 'bin'}:{top / 'prebuilts/jdk/jdk21/linux-x86/bin'}:" + env.get("PATH", "")
    env["PYTHONPATH"] = f"{top / 'build/make/tools/releasetools'}:{top / 'external/avb'}:" + env.get("PYTHONPATH", "")
    if ota.exists():
        ota.unlink()
    if meta.exists():
        meta.unlink()
    cmd = [str(host / "bin/ota_from_target_files"), "--verbose",
           "--path", str(host), "-k", str(keys / "releasekey"),
           "--output_metadata_path", str(meta), str(tree), str(ota)]
    with log.open("w") as stream:
        r = subprocess.run(cmd, cwd=top, env=env, stdout=stream, stderr=subprocess.STDOUT)
    print(log.read_text(errors="replace")[-2600:], flush=True)
    r.check_returncode()
    report = verify_ota(top, keys, dest, ota, meta, tree)
    report["kernel_release"] = (tree / "META/kernel_version.txt").read_text().strip()
    target = dest / (RELEASE_NAME_PREFIX + (suffix.strip("-").upper() + "-" if suffix else "") + report["sha256"][:8] + ".zip")
    if not target.exists():
        shutil.copyfile(ota, target)
    if digest(target) != report["sha256"]:
        raise ValueError("Release copy digest mismatch")
    report["file"] = str(target)
    (dest / f"android-ota-release{suffix}.json").write_text(json.dumps(report, indent=2) + "\n")
    print("Release OTA:", target, report["sha256"], flush=True)


def verify_module_image(tree, folder, files):
    root = tree / folder / "lib/modules"
    expected = {p.name: digest(p) for p in root.iterdir()
                if p.name.endswith(".ko") or p.name.startswith("modules.")}
    if expected.keys() & EXCLUDED_MODULES or files != expected:
        raise ValueError("Packed module inventory or metadata mismatch: " + folder)
    deps = (root / "modules.dep").read_text()
    if any(name in deps for name in EXCLUDED_MODULES):
        raise ValueError("Excluded debug module in dependencies: " + folder)


def verify_image_fixes(name, raw, tools, tmp, tree):
    if name == "vendor_boot":
        verify_dtb(tree, raw)
        archive = tmp / "vendor_ramdisk.lz4"
        with raw.open("rb") as stream:
            size, = struct.unpack_from("<I", stream.read(4096), 24)
            archive.write_bytes(stream.read(size))
        files = {path.removeprefix("lib/modules/"): hashlib.sha256(data).hexdigest()
                 for path, (_, data) in ramdisk(archive).items()
                 if path.startswith("lib/modules/") and
                 (path.endswith(".ko") or Path(path).name.startswith("modules."))}
        verify_module_image(tree, "VENDOR_BOOT/RAMDISK", files)
    elif name == "vendor_dlkm":
        out = tmp / name
        out.mkdir()
        subprocess.run([tools / "fsck.erofs", "--no-preserve", "--extract=" + str(out), raw],
                       check=True)
        root = out / "lib/modules"
        files = {p.relative_to(root).as_posix(): digest(p) for p in root.rglob("*")
                 if p.name.endswith(".ko") or p.name.startswith("modules.")}
        verify_module_image(tree, "VENDOR_DLKM", files)
    elif name == "system":
        for path, expected in SYSTEM_FIXES.items():
            out = tmp / Path(path).name
            subprocess.run([tools / "debugfs_static", "-R", f"dump /system/{path} {out}", raw],
                           check=True)
            if not out.is_file() or digest(out) != expected:
                raise ValueError("Unexpected file in system.img: " + path)
    elif name in ("odm", "vendor"):
        out = tmp / name
        out.mkdir()
        subprocess.run([tools / "fsck.erofs", "--no-preserve", "--extract=" + str(out), raw],
                       check=True)
        if name == "vendor":
            verify_vendor_init(out)
            return
        verify_odm_init(out)
        if (out / UFF).is_symlink() or digest(out / UFF) != UFF_SHA256:
            raise ValueError("Unexpected UFF in odm.img")
    elif name == "boot":
        kernel = (tree / "BOOT/kernel").read_bytes()
        with raw.open("rb") as stream:
            header = stream.read(4096)
            if (header[:8] != b"ANDROID!" or struct.unpack_from("<I", header, 8)[0] != len(kernel)
                    or stream.read(len(kernel)) != kernel):
                raise ValueError("Kernel mismatch in boot.img")


def verify_ota(top, keys, dest, package_path, metadata_path, tree=SIGNED_TREE):
    tools = top / "out/host/linux-x86/bin"
    cert = keys / "releasekey.x509.pem"
    images = tree / "IMAGES"
    verify_chain_release(top, images, keys)
    verify_recovery_release(top, images, keys / "avb_recovery.pem", "releasekey.x509.pem",
                            cert.read_bytes())
    subprocess.run([str(tools / "check_ota_package_signature"), str(cert),
                    str(package_path)], check=True)
    with zipfile.ZipFile(package_path) as z:
        if len(set(z.namelist())) != len(z.namelist()) or \
                z.read("META-INF/com/android/otacert") != cert.read_bytes():
            raise ValueError("OTA entries or signing cert mismatch")
        meta = dict(x.split("=", 1) for x in z.read("META-INF/com/android/metadata").decode().splitlines())
        pb = meta.get("post-build", "")
        if (meta.get("ota-type") != "AB" or meta.get("pre-device") != "corvette"
                or ":user/release-keys" not in pb
                or {"ota-wipe", "ota-downgrade", "pre-build", "pre-build-incremental"} & meta.keys()):
            raise ValueError("Release OTA metadata: " + repr(meta))
        props = dict(x.split("=", 1) for x in z.read("payload_properties.txt").decode().splitlines())
        with z.open("payload.bin") as stream:
            import base64
            header = stream.read(24)
            magic, version, length, siglen = struct.unpack(">4sQQI", header)
            if (magic, version, length + 24) != (b"CrAU", 2, int(props["METADATA_SIZE"])) or not siglen:
                raise ValueError("Payload header")
            data = stream.read(length)
            h = hashlib.sha256(header + data)
            if h.digest() != base64.b64decode(props["METADATA_HASH"]):
                raise ValueError("Payload metadata hash")
            while buf := stream.read(4 << 20):
                h.update(buf)
            if h.digest() != base64.b64decode(props["FILE_HASH"]) or stream.tell() != int(props["FILE_SIZE"]):
                raise ValueError("Payload integrity")
    from checks.check_ota import fields
    partitions = list(fields(data, 13))
    if sorted(next(fields(p, 1)).decode() for p in partitions) != OTA:
        raise ValueError("Release OTA partition list")
    raw_hashes = {}
    with tempfile.TemporaryDirectory(dir=top / ".repo") as tmp:
        for p in partitions:
            name = next(fields(p, 1)).decode()
            if list(fields(p, 6)):
                raise ValueError("Incremental partition: " + name)
            if name == "odm" and (next(fields(p, 2), 0) != 1 or next(fields(p, 9), 0)
                                  or next(fields(p, 3)) != b"bin/xbl_config_arb_check"):
                raise ValueError("ODM postinstall")
            info = next(fields(p, 7))
            image = images / (name + ".img")
            with image.open("rb") as f:
                sparse = f.read(4) == b"\x3a\xff\x26\xed"
            raw = Path(tmp) / image.name if sparse else image
            if sparse:
                subprocess.run([str(tools / "simg2img"), str(image), str(raw)], check=True)
            h = digest(raw)
            raw_hashes[name] = h
            if raw.stat().st_size != next(fields(info, 1)) or h != next(fields(info, 2)).hex():
                raise ValueError("Payload image mismatch: " + name)
            verify_image_fixes(name, raw, tools, Path(tmp), tree)
            if sparse:
                raw.unlink()
    with zipfile.ZipFile(package_path) as z:
        certs = z.read("META-INF/com/android/otacert")
    return {"sha256": digest(package_path), "bytes": package_path.stat().st_size,
            "metadata": meta, "raw_sha256": raw_hashes, "release_key": True,
            "package_cert_sha256": hashlib.sha256(certs).hexdigest()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=["prepare", "sign", "verify", "package", "prepare-verify", "verify-console"])
    ap.add_argument("--top", default=str(TOP))
    ap.add_argument("--keys", default=str(KEYS))
    ap.add_argument("--out", default=str(OUT_RELEASE))
    ap.add_argument("--reuse-input", action="store_true")
    ap.add_argument("--donor-archive", default=str(DONOR_ARCHIVE))
    a = ap.parse_args()
    top, keys, out = Path(a.top), Path(a.keys), Path(a.out)
    if a.stage == "verify-console":
        verify_console(sys.stdin.read())
    elif a.stage == "prepare":
        prepare(top, keys, Path(a.donor_archive).resolve())
    elif a.stage == "sign":
        sign(top, keys, a.reuse_input)
    elif a.stage == "verify":
        print(json.dumps(verify_signed(top, keys), indent=2))
    elif a.stage == "prepare-verify":
        verify_signed(top, keys, full=False)
    elif a.stage == "package":
        verify_source_fixes(top)
        verify_release_fixes(SIGNED_TREE, top / "out/host/linux-x86/bin")
        verify_kernel(SIGNED_TREE, top, keys)
        package(top, keys, out, suffix="-va48")


if __name__ == "__main__":
    main()
