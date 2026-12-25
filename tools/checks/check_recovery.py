import hashlib
import io
import json
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile

from checks.check_boot import digest, ramdisk
from checks.check_plan import KEY


def verify(top, root=None):
    root = root or top / "out/target/product/corvette"
    image = root / "recovery.img"
    with image.open("rb") as stream:
        magic, kernel, size, version = struct.unpack("<8sII24xI", stream.read(44))
    if (magic, kernel, version, image.stat().st_size) != (b"ANDROID!", 0, 4, 104857600) or not size:
        raise ValueError("Check PJX110 recovery header and partition size")
    avb = [sys.executable, top / "external/avb/avbtool.py"]
    info = subprocess.check_output(avb + ["info_image", "--image", image], text=True)
    for field, value in (("Partition Name", "recovery"), ("Algorithm", "SHA256_RSA4096"),
                         ("Rollback Index", "1796428800"), ("Flags", "0")):
        if not re.search(rf"^[ \t]*{field}:\s+{value}$", info, re.M):
            raise ValueError(field)
    subprocess.run(avb + ["verify_image", "--image", image, "--key", top / KEY], check=True)
    with tempfile.TemporaryDirectory(dir=top / ".repo") as tmp:
        subprocess.run([sys.executable, top / "system/tools/mkbootimg/unpack_bootimg.py",
                        "--boot_img", image, "--out", tmp], stdout=subprocess.DEVNULL, check=True)
        files = ramdisk(Path(tmp) / "ramdisk")
    if not stat.S_ISLNK(files["init"][0]) or files["init"][1] != b"/system/bin/init":
        raise ValueError("Recovery init link")
    for binary in ("init", "recovery", "adbd", "update_engine_sideload", "hw/android.hardware.boot-service.qti.recovery",
                   "hw/android.hardware.health-service.qti_recovery", "hw/android.hardware.fastboot-service.example_recovery"):
        mode, data = files["system/bin/" + binary]
        if not stat.S_ISREG(mode) or not mode & 0o111 or data[:6] != b"\x7fELF\x02\x01" or data[18:20] != b"\xb7\0":
            raise ValueError(binary)
    if files["system/etc/recovery.fstab"][1] != (top / "device/oneplus/sm8650-common/init/fstab.qcom").read_bytes():
        raise ValueError("Recovery fstab")
    with zipfile.ZipFile(io.BytesIO(files["system/etc/security/otacerts.zip"][1])) as certs:
        if certs.namelist() != ["testkey.x509.pem"] or certs.read("testkey.x509.pem") != (
                top / "build/make/target/product/security/testkey.x509.pem").read_bytes():
            raise ValueError("Review recovery OTA signer")
    missing = {}
    for path, (_, data) in files.items():
        if path.startswith("system/etc/init/") and path.endswith(".rc"):
            for name, exe in re.findall(rb"^service\s+(\S+)\s+(/system/bin/\S+)", data, re.M):
                if exe.decode().lstrip("/") not in files:
                    missing[name.decode()] = exe.decode()
    print("Recovery: v4, separate kernel, ramdisk entries:", len(files), "missing init executables:", missing)
    return {"flashable": False, "test_key": True, "boot_tested": False, "sha256": digest(image),
            "header": version, "bytes": image.stat().st_size, "entries": len(files), "missing_services": missing,
            "sepolicy": hashlib.sha256(files["sepolicy"][1]).hexdigest()}


if __name__ == "__main__":
    report = verify(Path(sys.argv[1]).resolve())
    Path(sys.argv[2]).write_text(json.dumps(report, indent=2))
    if report["missing_services"]:
        raise SystemExit("Recovery requires review: missing service executables")
