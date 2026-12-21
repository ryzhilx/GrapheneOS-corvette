import io
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import zipfile

from check_boot import digest, ramdisk
from release_user import TOP, KEYS, OUT_RELEASE, WORK, run_avb, verify_recovery_release


def build():
    source = Path(os.environ.get("CORVETTE_TRANSITION_RECOVERY",
                                WORK / "out/recovery-allfix-f5cbecf5.img"))
    if digest(source) != "f5cbecf54be0500bc99553c932bc923b51e24f8fedaacdecf28eda8df920887c":
        raise ValueError(source)
    cert = (KEYS / "releasekey.x509.pem").read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("releasekey.x509.pem", cert)
    target = "system/etc/security/otacerts.zip"
    key = KEYS / "avb_recovery.pem"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        args = shlex.split(subprocess.check_output([sys.executable, TOP / "system/tools/mkbootimg/unpack_bootimg.py",
            "--boot_img", source, "--out", root, "--format=mkbootimg"], text=True))
        rd = root / "ramdisk"
        original = ramdisk(rd)
        data = subprocess.check_output(["lz4", "-dc", rd])
        props = original["prop.default"][1]
        if b"ro.build.tags=test-keys\n" not in props:
            raise ValueError("Unexpected input build tags")
        replacements = {target: buf.getvalue(), "prop.default": props.replace(b"test-keys", b"release-keys")}
        output = bytearray()
        pos = 0
        while data[pos:pos+6] == b"070701":
            size = int(data[pos+54:pos+62], 16)
            namesize = int(data[pos+94:pos+102], 16)
            name = data[pos+110:pos+109+namesize].decode()
            start = (pos + 110 + namesize + 3) & ~3
            end = (start + size + 3) & ~3
            if name in replacements:
                new = replacements.pop(name)
                output.extend(data[pos:pos+54] + f"{len(new):08x}".encode() + data[pos+62:start])
                output.extend(new + bytes(-len(new) % 4))
                original[name] = (original[name][0], new)
            else:
                output.extend(data[pos:end])
            pos = end
        if replacements or any(data[pos:]):
            raise ValueError("Unexpected cpio layout")
        output.extend(bytes(-len(output) % 512))
        rd.write_bytes(subprocess.check_output(["lz4", "-l", "-12", "-c"], input=output))
        if ramdisk(rd) != original:
            raise ValueError("Unexpected change to ramdisk")
        image = root / "recovery.img"
        subprocess.run([TOP / "out/host/linux-x86/bin/mkbootimg", *args, "--output", image], check=True)
        run_avb(TOP, "add_hash_footer", "--image", image, "--partition_name", "recovery",
                "--partition_size", "104857600", "--algorithm", "SHA256_RSA4096", "--key", key,
                "--rollback_index", "1796428800", "--hash_algorithm", "sha256", "--prop",
                "com.android.build.recovery.fingerprint:OnePlus/pjx110/corvette:17/CP4A.261205.010/2026121900:userdebug/release-keys")
        result = verify_recovery_release(TOP, root, key, "releasekey.x509.pem", cert)
        out = OUT_RELEASE / ("transition-recovery-" + result["sha256"][:8] + ".img")
        with out.open("xb") as f:
            f.write(image.read_bytes())
        if digest(out) != result["sha256"]:
            raise ValueError(out)
        print(out, result)


if __name__ == "__main__":
    build()
