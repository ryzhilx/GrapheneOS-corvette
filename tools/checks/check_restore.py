import hashlib
import json
from pathlib import Path
import ssl
import struct
import subprocess
import sys
import tempfile
import zipfile

from donor import fields, sha


NAME = "crDroidAndroid-16.0-20261029-corvette-v12.13.zip"
SHA = "af8c1298836adacb13d439a82c22ec0f285f61b3b525fa9aa0daf106a96d1f90"
CERT = "222c83c308540175700b58bd00293f271bba16b78e97d195613e0e238155ae76"
PARTS = ("boot", "dtbo", "init_boot", "recovery", "vbmeta", "vbmeta_system", "vbmeta_vendor", "vendor_boot")


def check(top, dest):
    tools = top / "out/host/linux-x86/bin"
    archive = dest / NAME
    key = dest / "recovery-ota.x509.pem"
    if hashlib.sha256(ssl.PEM_cert_to_DER_cert(key.read_text())).hexdigest() != CERT:
        raise ValueError("Unexpected recovery certificate")
    if archive.stat().st_size != 3448767253 or sha(archive) != SHA:
        raise ValueError("Unexpected crDroid archive")
    subprocess.run([tools / "check_ota_package_signature", key, archive], check=True)
    with zipfile.ZipFile(archive) as z:
        meta = dict(x.split("=", 1) for x in z.read("META-INF/com/android/metadata").decode().splitlines())
        if (meta["pre-device"] != "OP5D06L1" or meta["ota-type"] != "AB"
                or not meta["post-build"].startswith("OnePlus/PJX110/OP5D06L1:16/")):
            raise ValueError("Check fallback device")
        offset, = [int(x.split(":")[1]) for x in meta["ota-property-files"].split(",")
                   if x.startswith("payload.bin:")]
        with z.open("payload.bin") as payload:
            magic, version, length, _ = struct.unpack(">4sQQI", payload.read(24))
            if magic != b"CrAU" or version != 2:
                raise ValueError("Unexpected payload")
            info = {next(fields(p, 1)).decode(): next(fields(p, 7)) for p in fields(payload.read(length), 13)}
    images = {}
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        subprocess.run([tools / "ota_extractor", "--payload=" + str(archive), f"--payload_offset={offset}",
                        "--partitions=" + ",".join(PARTS), "--output_dir=" + tmp], check=True)
        for name in PARTS:
            image = Path(tmp) / (name + ".img")
            images[name] = sha(image)
            if (images[name] != next(fields(info[name], 2)).hex()
                    or image.stat().st_size != next(fields(info[name], 1))):
                raise ValueError(name)
            out = dest / image.name
            if out.exists() and sha(out) != images[name]:
                raise ValueError("Unexpected existing file: " + str(out))
        for name in PARTS:
            (Path(tmp) / (name + ".img")).replace(dest / (name + ".img"))
    report = {"archive": NAME, "sha256": SHA, "recovery_cert_sha256": CERT,
              "images": images, "post_build": meta["post-build"], "device_backup": False}
    (dest / "restore.json").write_text(json.dumps(report, indent=2))
    print("Verified official package and", len(images), "fallback images:", meta["post-build"])


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
