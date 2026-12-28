"""Compare the PJX110 signed target files with the local donor (no build required)."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile


FILES = (
    "etc/init/qms.rc",
    "etc/seccomp_policy/qms.policy",
    "etc/vintf/manifest/qms-saidl.xml",
    "bin/qwesd",
    "etc/init/qwesd.rc",
    "etc/seccomp_policy/qwesd@2.0.policy",
    "lib64/libloc_qwes_iface.so",
    "bin/hw/android.hardware.security.keymint-service-qti",
    "etc/init/android.hardware.security.keymint-service-qti.rc",
    "etc/vintf/manifest/android.hardware.security.keymint-service-qti.xml",
    "bin/qseecomd",
    "etc/init/qseecomd.rc",
    "bin/hw/vendor.qti.hardware.qseecom@1.0-service",
    "lib64/hw/vendor.qti.hardware.qseecom@1.0-impl.so",
    "etc/init/vendor.qti.hardware.qseecom@1.0-service.rc",
    "etc/vintf/manifest/vendor.qti.hardware.qseecom@1.0-service.xml",
    "lib64/libqtikeymint.so",
    "lib64/libqcbor.so",
    "lib64/libkeymasterdeviceutils.so",
    "lib64/libkeymasterutils.so",
    "lib64/libkeymasterprovision.so",
    "lib64/libminkdescriptor.so",
    "lib64/libQSEEComAPI.so",
    "lib64/com.qti.qseeaon.so",
    "lib64/vendor.oplus.hardware.camera.aon-service-impl.so",
    "lib64/vendor.qti.hardware.camera.aon-service-impl.so",
    "lib64/hw/camera.qcom.so",
    "lib64/hw/camera.qcom.sm8650.so",
    "lib64/libqshcamera.so",
    "lib64/libsnsapi.so",
    "lib64/camera/components/com.qti.node.aon.so",
    "lib64/camera/com.qti.sensor.s5k3p9.so",
    "etc/sensors/config/qsh_camera_common.json",
    "etc/sensors/config/sns_aont.json",
    "etc/sensors/config/qsh_camera_s5k3p9_3.json",
    "lib64/camera/s5k3p9_3.pb",
)


def symbols(path, *, imports=False):
    """Compare dynamic names and object sizes, never the size of compiled functions."""
    table = subprocess.check_output(["readelf", "--dyn-syms", "--wide", path], text=True)
    result = {}
    for line in table.splitlines():
        fields = line.split()
        if len(fields) < 8 or not fields[0].endswith(":"):
            continue
        _, _, size, kind, binding, visibility, section, name = fields[:8]
        if (section == "UND") != imports or binding not in ("GLOBAL", "WEAK"):
            continue
        if visibility not in ("DEFAULT", "PROTECTED"):
            continue
        result[name] = (kind, int(size) if kind == "OBJECT" else None)
    return result


def compare_keymint_symbols(original, current, needed):
    used = needed.keys() & original.keys()
    csr = {s for s in used if "GenerateCsrV2" in s}
    for method in ("InitKeysToSign", "SetKeyToSign", "SetChallenge"):
        if not any("GenerateCsrV2Request" in s and method in s for s in csr):
            raise ValueError("Missing Qualcomm CSR import: " + method)
    for kind in ("Request", "Response"):
        if not any(s.startswith("_ZTV") and "GenerateCsrV2" + kind in s for s in csr):
            raise ValueError("Missing CSR vtable: " + kind)
    changed = sorted(s for s in used if original[s] != current.get(s))
    if changed:
        raise ValueError("Incompatible KeyMint imports: " + ", ".join(changed))
    return len(used), len(csr)


def check_connectivity_fixups(top, image, vendor, hashes):
    """Replay the SM8650 Binder dependency fixup on temporary donor copies."""
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("bin/qms", "lib64/libqms_client.so", "lib64/libcne.so"):
            copy = Path(tmp) / Path(name).name
            subprocess.run([top / "out/host/linux-x86/bin/fsck.erofs", f"--extract={copy}",
                            f"--path=/{name}", image], check=True)
            if hashlib.sha256(copy.read_bytes()).hexdigest() != hashes["vendor/" + name]:
                raise ValueError(f"Unexpected connectivity donor: {name}")
            subprocess.run([top / "prebuilts/extract-tools/linux-x86/bin/patchelf-0_18",
                            "--add-needed", "libbinder_shim.so", copy], check=True)
            if copy.read_bytes() != (vendor / name).read_bytes():
                raise ValueError(f"Unexpected changes after Binder fixup: {name}")
    print("Reproduced QMS daemon, client and libcne.so byte-for-byte with Binder shim")


def check_ims_inputs(top, image, tree, hashes):
    configs = {k for k in hashes if k.startswith("vendor/etc/cne/")}
    installed = {"vendor/" + f.relative_to(tree / "VENDOR").as_posix()
                 for f in (tree / "VENDOR/etc/cne").rglob("*") if f.is_file()}
    if not configs or configs != installed:
        raise ValueError(f"Check CNE profiles: {configs ^ installed}")
    for key in configs | {"vendor/bin/cnd", "vendor/bin/imsdaemon",
                          "vendor/bin/ims-dataservice-daemon", "vendor/etc/dpm_vndr/vendor.dpm.conf",
                          "system_ext/etc/dpm/dpm.conf"}:
        part, name = key.split("/", 1)
        if hashlib.sha256((tree / part.upper() / name).read_bytes()).hexdigest() != hashes[key]:
            raise ValueError(f"Different IMS input: {key}")

    def contents(path):
        with zipfile.ZipFile(path) as apk:
            if len(set(apk.namelist())) != len(apk.namelist()):
                raise ValueError(f"Duplicate APK entries: {path}")
            return {n: apk.read(n) for n in apk.namelist()
                    if not re.fullmatch(r"META-INF/(MANIFEST\.MF|[^/]+\.(SF|RSA|DSA|EC))", n)}

    with tempfile.TemporaryDirectory() as tmp:
        for app in ("CneApp", "IWlanService"):
            name = f"app/{app}/{app}.apk"
            original = Path(tmp) / (app + ".apk")
            subprocess.run([top / "out/host/linux-x86/bin/fsck.erofs", f"--extract={original}",
                            f"--path=/{name}", image], check=True)
            if hashlib.sha256(original.read_bytes()).hexdigest() != hashes["vendor/" + name]:
                raise ValueError(f"Unexpected donor: {app}")
            if contents(original) != contents(tree / "VENDOR" / name):
                raise ValueError(f"Changed APK contents: {app}")
    print(f"Matched {len(configs)} CNE configs, DPM configs, IMS daemons and CNE/IWLAN APK contents")


def check_keymint_imports(top, donor, vendor, image_hash):
    """Compare symbols only: this cannot prove C++ layout or wire compatibility."""
    name = "libkeymaster_messages.so"
    image = donor / "images/vendor.img"
    with image.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != image_hash:
            raise ValueError("Unexpected donor vendor.img")
    with tempfile.TemporaryDirectory() as tmp:
        stock = Path(tmp) / name
        subprocess.run([top / "out/host/linux-x86/bin/fsck.erofs", f"--extract={stock}",
                        f"--path=/lib64/{name}", image], check=True)
        original = symbols(stock)
        clients = {client: symbols(vendor / client, imports=True) for client in (
            "bin/hw/android.hardware.security.keymint-service-qti", "lib64/libqtikeymint.so")}
        count = 0
        for interface in ("keymint-V3", "rkp-V3", "secureclock-V1", "sharedsecret-V1"):
            lib = f"android.hardware.security.{interface}-ndk.so"
            path = Path(tmp) / lib
            subprocess.run([top / "out/host/linux-x86/bin/fsck.erofs", f"--extract={path}",
                            f"--path=/lib64/{lib}", image], check=True)
            before, after = symbols(path), symbols(vendor / "lib64" / lib)
            for client, imports in clients.items():
                used = before.keys() & imports.keys()
                if not used or any(before[s] != after.get(s) for s in used):
                    raise ValueError(f"Check AIDL imports: {client} -> {lib}")
                count += len(used)
        print(f"Matched {count} client imports across four Qualcomm KeyMint AIDL dependencies")
    current = symbols(vendor / "lib64" / name)
    needed = clients["lib64/libqtikeymint.so"]
    used, csr = compare_keymint_symbols(original, current, needed)
    print(f"Matched {used} KeyMint imports from {name}, including {csr} CSR v2 symbols")


def check_attestation_properties(top, donor, tree, image_hash):
    """Compare the default PJX110 ODM profile with Build.*_FOR_ATTESTATION inputs."""
    image = donor / "images/odm.img"
    with image.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != image_hash:
            raise ValueError("Unexpected donor odm.img")
    with tempfile.TemporaryDirectory() as tmp:
        profile = Path(tmp) / "build.default.prop"
        subprocess.run([top / "out/host/linux-x86/bin/fsck.erofs", f"--extract={profile}",
                        "--path=/etc/23814/build.default.prop", image], check=True)
        stock = dict(re.findall(r"^ro\.product\.(\w+)=(.*)$", profile.read_text(), re.M))
    props = {}
    for partition in ("SYSTEM", "SYSTEM_EXT", "VENDOR", "ODM", "PRODUCT"):
        for name in ("build.prop", "etc/build.prop"):
            path = tree / partition / name
            if not path.is_file():
                continue
            for key, value in re.findall(r"^ro\.product\.([\w.]+)=(.*)$", path.read_text(), re.M):
                if value and value != "unknown":
                    props.setdefault(key, set()).add(value)
    for name in ("brand", "device", "name", "manufacturer", "model"):
        values = props.get(name + "_for_attestation") or props.get("vendor." + name)
        if not stock.get(name) or values != {stock[name]}:
            raise ValueError("Attestation property differs from OnePlus profile: " + name)
    print("Matched five Android attestation properties against ODM profile 23814; TEE contents unknown")


def check_overlay(top, image, index):
    with tempfile.TemporaryDirectory() as tmp:
        prefix = Path(tmp) / "overlay"
        subprocess.run([sys.executable, top / "system/libufdt/utils/src/mkdtboimg.py",
                        "dump", image, "-b", prefix], check=True, stdout=subprocess.DEVNULL)
        dts = subprocess.check_output(["dtc", "-qqq", "-I", "dtb", "-O", "dts",
                                       f"{prefix}.{index}"], text=True)
    nodes = [node for node in re.findall(r"qcom,cam-sensor3\s*\{([^{}]*)\}", dts)
             if "aon-camera-id" in node]
    if len(nodes) != 1 or not re.search(r'\bstatus = "ok(?:ay)?";', nodes[0]):
        raise ValueError(f"{image}: missing or ambiguous enabled front AON node")
    for prop, expected in (("cell-index", 3), ("csiphy-sd-index", 4), ("aon-camera-id", 0)):
        match = re.search(rf"^\s*{prop} = <(\w+)>;", nodes[0], re.M)
        if not match or int(match[1], 0) != expected:
            raise ValueError(f"{image}: unexpected {prop}")


def check_no_provisioning_startup(tree):
    """Keep automatic KeyMint provisioning out of signed PJX110 images."""
    for partition in ("SYSTEM", "SYSTEM_EXT", "VENDOR", "ODM", "PRODUCT",
                      "BOOT/RAMDISK", "VENDOR_BOOT/RAMDISK", "INIT_BOOT/RAMDISK"):
        root = tree / partition
        if (root / "bin/KmSetDeviceIds").exists():
            raise ValueError(f"{partition}: unexpected KmSetDeviceIds")
        for path in root.rglob("*.rc"):
            for line in path.read_bytes().splitlines():
                if re.search(rb"\b(?:KmSetDeviceIds|KmInstallKeybox)\b", line.split(b"#", 1)[0]):
                    raise ValueError("Unexpected provisioning command in " + str(path.relative_to(tree)))


def check(top, donor, index):
    tree = top / ".repo/pjx110-release-user-signed"
    manifest = json.loads((donor / "pjx110.json").read_text())
    check_no_provisioning_startup(tree)
    check_attestation_properties(top, donor, tree, manifest["images"]["odm.img"])
    hashes = manifest["files"]
    for name in FILES:
        path = tree / "VENDOR" / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != hashes["vendor/" + name]:
            raise ValueError(f"Different from donor: {name}")
    print(f"Matched {len(FILES)} KeyMint, QSEECom, QWES, QMS and camera files")
    for stem in ("qsh_camera_common", "qsh_camera_s5k3p9_3"):
        config = json.loads((tree / f"VENDOR/etc/sensors/config/{stem}.json").read_text())["config"]
        if "557" not in config["soc_id"] or "MTP" not in config["hw_platform"]:
            raise ValueError(f"{stem}: PJX110 platform not supported")
    check_keymint_imports(top, donor, tree / "VENDOR", manifest["images"]["vendor.img"])
    check_connectivity_fixups(top, donor / "images/vendor.img", tree / "VENDOR", hashes)
    check_ims_inputs(top, donor / "images/vendor.img", tree, hashes)
    for image in (donor / "images/dtbo.img", tree / "IMAGES/dtbo.img"):
        check_overlay(top, image, index)
    print(f"DTBO {index}: both images have front slot 3, CSIPHY 4, AON ID 0")


if __name__ == "__main__":
    check(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
