import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from audio_trial import files, dsp_files
from check_boot import digest
from check_full import verify_chain


def build(top, report, dest):
    os.chdir(top)
    tools = top / "out/host/linux-x86/bin"
    os.environ["PATH"] = f"{tools}:" + os.environ["PATH"]
    root = top / "out/target/product/corvette"
    original = root / "obj/PACKAGING/target_files_intermediates/pjx110-target_files"
    expected = json.loads(report.read_text())["raw_sha256"]
    if dest.exists():
        raise FileExistsError(dest)
    for name in ("vendor", "vbmeta_vendor", "recovery"):
        if digest(original / f"IMAGES/{name}.img") != expected[name]:
            raise ValueError(f"Unexpected base {name}")
    donor = top / "vendor/oneplus/sm8650-common/proprietary/vendor/lib64"
    paths = {"lib64/"+n: (donor/n, h) for n, h in files.items()}
    paths.update({"lib/rfsa/adsp/"+n: (original/"ODM/lib/rfsa/adsp"/n, h)
                  for n, h in dsp_files.items()})
    health = "bin/hw/android.hardware.health-service.qti"
    binary = root/"vendor"/health
    if digest(binary) == digest(original/"VENDOR"/health) or b"ro.product.vendor.device" not in binary.read_bytes():
        raise ValueError("Build the corrected Health service first")
    paths[health] = binary, digest(binary)
    for src, h in paths.values():
        if digest(src) != h:
            raise ValueError(src)
    shutil.copytree(original, dest, symlinks=True)
    images = dest/"IMAGES"
    config = dest/"META/vendor_filesystem_config.txt"
    lines = config.read_text().splitlines()
    for rel, (src, _) in paths.items():
        dst = dest/"VENDOR"/rel
        if rel.startswith("lib/rfsa/"):
            if dst.exists() or any(l.startswith("vendor/"+rel+" ") for l in lines):
                raise ValueError(rel)
            lines.append(f"vendor/{rel} 0 0 644 capabilities=0x0")
        elif not dst.is_file() or dst.is_symlink():
            raise ValueError(rel)
        shutil.copyfile(src, dst)
    config.write_text("\n".join(sorted(lines))+"\n")
    sideload = "system/bin/update_engine_sideload"
    if digest(root/"recovery/root"/sideload) != "8ac4d910cdcdd779325ab8b4a9f2dd27f5f427eb119fab7a3957a63e9092f3dd":
        raise ValueError("Check recovery installer")
    shutil.copyfile(root/"recovery/root"/sideload, dest/"RECOVERY/RAMDISK"/sideload)
    if digest(root/"recovery.img") != "a1b9913b2d7ffcfbf708f9b777ca43db67881c36bccbbd6e10a9f5edd6d15234":
        raise ValueError("Check recovery hash")
    shutil.copyfile(root/"recovery.img", images/"recovery.img")
    for n in ("vendor.img", "vbmeta_vendor.img", "vbmeta.img"):
        (images/n).unlink()
    subprocess.run([tools/"add_img_to_target_files", "-a", dest], check=True)
    verify_chain(top, images)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        subprocess.run([tools/"fsck.erofs", "--extract="+tmp, images/"vendor.img"], check=True)
        for rel, (_, h) in paths.items():
            if digest(Path(tmp)/rel) != h:
                raise ValueError(rel)
            print(rel, h, flush=True)
    for name in expected.keys() - {"vendor", "vbmeta_vendor", "vbmeta", "recovery"}:
        if digest(images/f"{name}.img") != digest(original/f"IMAGES/{name}.img"):
            raise ValueError("Unexpected change: "+name)
    print("Audio, Health, recovery and AVB verified", dest)


if __name__ == "__main__":
    build(*(Path(x).resolve() for x in sys.argv[1:]))
