import base64
import concurrent.futures
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import zipfile

from checks.check_plan import OTA
from checks.check_full import verify_chain
from checks.check_recovery import verify as verify_recovery
from donor import fields, sha


def verify(top, reports, *, package=None, tree=None):
    root = top / "out/target/product/corvette"
    tools = top / "out/host/linux-x86/bin"
    package = package or root / "pjx110-ota.zip"
    cert = top / "build/make/target/product/security/testkey.x509.pem"
    tree = tree or root / "obj/PACKAGING/target_files_intermediates/pjx110-target_files"
    images = tree / "IMAGES"
    verify_chain(top, images)
    recovery = verify_recovery(top, images)
    if recovery["missing_services"]:
        raise ValueError(recovery)
    subprocess.run([tools / "check_ota_package_signature", cert, package], check=True)
    with zipfile.ZipFile(package) as z:
        if len(set(z.namelist())) != len(z.namelist()) or z.read("META-INF/com/android/otacert") != cert.read_bytes():
            raise ValueError("Check ZIP entries and signing certificate")
        meta = dict(x.split("=", 1) for x in z.read("META-INF/com/android/metadata").decode().splitlines())
        if (meta["ota-type"] != "AB" or meta["pre-device"] != "corvette" or
                not meta["post-build"].startswith("OnePlus/pjx110/corvette:17/") or
                {"ota-wipe", "ota-downgrade", "pre-build", "pre-build-incremental"} & meta.keys()):
            raise ValueError(meta)
        props = dict(x.split("=", 1) for x in z.read("payload_properties.txt").decode().splitlines())
        with z.open("payload.bin") as stream:
            header = stream.read(24)
            magic, version, length, siglen = struct.unpack(">4sQQI", header)
            if (magic, version, length + 24) != (b"CrAU", 2, int(props["METADATA_SIZE"])) or not siglen:
                raise ValueError("Payload format")
            data = stream.read(length)
            h = hashlib.sha256(header + data)
            if h.digest() != base64.b64decode(props["METADATA_HASH"]):
                raise ValueError("Payload metadata digest")
            while buf := stream.read(4 << 20):
                h.update(buf)
            if h.digest() != base64.b64decode(props["FILE_HASH"]) or stream.tell() != int(props["FILE_SIZE"]):
                raise ValueError("Payload integrity")
    partitions = list(fields(data, 13))
    if sorted(next(fields(p, 1)).decode() for p in partitions) != OTA:
        raise ValueError("Unexpected OTA partition list")
    raw_hashes = {}
    with tempfile.TemporaryDirectory(dir=top / ".repo") as tmp:
        for p in partitions:
            name = next(fields(p, 1)).decode()
            if list(fields(p, 6)):
                raise ValueError("Incremental partition " + name)
            if name == "odm" and (next(fields(p, 2), 0) != 1 or next(fields(p, 9), 0)
                                  or next(fields(p, 3)) != b"bin/xbl_config_arb_check"):
                raise ValueError("ODM postinstall")
            info = next(fields(p, 7))
            image = images / (name + ".img")
            with image.open("rb") as f:
                sparse = f.read(4) == b"\x3a\xff\x26\xed"
            raw = Path(tmp) / image.name if sparse else image
            if sparse:
                subprocess.run([tools / "simg2img", image, raw], check=True)
            raw_hashes[name] = sha(raw)
            if raw.stat().st_size != next(fields(info, 1)) or raw_hashes[name] != next(fields(info, 2)).hex():
                raise ValueError("Payload image mismatch: " + name)
            if sparse:
                raw.unlink()
            print(name, "OK", flush=True)

    def app(path):
        output = subprocess.check_output([tools / "aapt2", "dump", "badging", path], text=True)
        return str(path.relative_to(tree)), re.search(r"^package: name='([^']+)'", output, re.M)[1]
    with concurrent.futures.ThreadPoolExecutor(16) as pool:
        apps = dict(pool.map(app, sorted(tree.rglob("*.apk"))))
    banned = {"com.google.android.gms", "com.android.vending", "com.google.android.gsf", "com.qti.qcc"}
    if ("app.grapheneos.gmscompat" not in apps.values() or banned.intersection(apps.values())
            or any("microg" in v.lower() or "qcc" in v.lower() for v in apps.values())):
        raise ValueError("Check target APK selection")
    print("Target-files APKs:", len(apps))
    return {"sha256": sha(package), "bytes": package.stat().st_size, "metadata": meta,
            "raw_sha256": raw_hashes, "recovery": recovery, "target_apks": apps, "test_key": True, "flashable": False,
            "boot_tested": False, "rollback_safety_verified": False}


if __name__ == "__main__":
    dest = Path(sys.argv[2])
    report = verify(Path(sys.argv[1]).resolve(), dest)
    (dest / "android-ota.json").write_text(json.dumps(report, indent=2))
    print(report["sha256"])
