import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import dlkm
import oemcrypto
import sysui

from audio_trial import files as audio_files, dsp_files
from check_boot import digest
from check_full import verify_chain
from check_plan import OTA
from check_recovery import verify as verify_recovery

EXPECTED = {
    "VENDOR/bin/hw/vendor.qti.hardware.display.composer-service":
        "a352f3bf4dca42895849241764b18def52dc0d75aff5e8afae0e13c30780d6d0",
    "VENDOR/lib64/libsdedrm.so":
        "786035e5e8509133323c49f363cf6c0bacc45857ce4cd4c79d3a19ae783b8f32",
    "VENDOR/lib64/libsdmdal.so":
        "465074082201922243e2e2b3ab11c54f66672746b4a95dd2bfa870dd756eb962",
    "VENDOR/lib64/libsdmcore.so":
        "481a34980d5f47f9fe9a3a4a1287307eb8fa3c66681b6cb341be104fbde601b8",
    "VENDOR/bin/hw/android.hardware.health-service.qti":
        "fea2cc51e2f878bc47111a577721ec8a4e8ff73ef812b4242341e2299666727f",
}
RECOVERY_IMG = "f5cbecf54be0500bc99553c932bc923b51e24f8fedaacdecf28eda8df920887c"
SIDELOAD = "8ac4d910cdcdd779325ab8b4a9f2dd27f5f427eb119fab7a3957a63e9092f3dd"


def build(top, dest):
    os.chdir(top)
    tools = top / "out/host/linux-x86/bin"
    os.environ["PATH"] = f"{tools}:" + os.environ["PATH"]
    root = top / "out/target/product/corvette"
    original = root / "obj/PACKAGING/target_files_intermediates/pjx110-target_files"
    if dest.exists():
        raise FileExistsError(dest)
    if not original.is_dir():
        raise ValueError("Run m otapackage first")

    for rel, expected in EXPECTED.items():
        if digest(original / rel) != expected:
            raise ValueError("Unexpected release file: " + rel)
    old_systemui = "0952062075133c814dd53b157d0c566cbe14a3e71203d56444a61b791fa93094"
    base_systemui = digest(original / "SYSTEM_EXT/priv-app/SystemUI/SystemUI.apk")
    new_systemui = sysui.FILES["SYSTEM_EXT/priv-app/SystemUI/SystemUI.apk"][1]
    if base_systemui not in (old_systemui, new_systemui):
        raise ValueError("Unexpected baseline SystemUI.apk")

    init_rc = (original / "ODM/etc/init/init.oplus.rc").read_text(errors="replace")
    odm_rc = (original / "ODM/etc/init/hw/init.oplus.display.rc").read_text(errors="replace")
    if init_rc.count("chmod 0000 /sys/kernel/oplus_display/hbm") < 2 or \
            "chmod 0666 /sys/kernel/oplus_display/hbm" in init_rc or \
            "chmod 0666 /sys/kernel/oplus_display/hbm" in odm_rc or \
            "chmod 0000 /sys/kernel/oplus_display/hbm" not in odm_rc:
        raise ValueError("HBM init policy is not permanent in target-files")

    rro = original / "VENDOR/overlay/Settings__pjx110__auto_generated_rro_vendor.apk"
    resources = subprocess.check_output([str(tools / "aapt2"), "dump", "resources", str(rro)], text=True)
    for name, value in (("config_chargingSlowlyThreshold", "5000000"),
                        ("config_chargingFastThreshold", "7500000")):
        if not re.search(r"integer/" + name + r"\s*\n\s*\(\)\s+" + value, resources):
            raise ValueError("Charging threshold RRO not rebuilt: " + name)

    if digest(original / "IMAGES/recovery.img") != RECOVERY_IMG or \
            digest(original / "RECOVERY/RAMDISK/system/bin/update_engine_sideload") != SIDELOAD:
        raise ValueError("Corrected recovery is not in target-files")
    recovery = verify_recovery(top, original / "IMAGES")
    if recovery["sha256"] != RECOVERY_IMG or recovery["missing_services"]:
        raise ValueError("Recovery verification failed")
    verify_chain(top, original / "IMAGES")

    donor = top / "vendor/oneplus/sm8650-common/proprietary/vendor/lib64"
    paths = {"lib64/" + n: (donor / n, h) for n, h in audio_files.items()}
    paths.update({"lib/rfsa/adsp/" + n: (original / "ODM/lib/rfsa/adsp" / n, h)
                  for n, h in dsp_files.items()})
    health = "bin/hw/android.hardware.health-service.qti"
    paths[health] = (original / "VENDOR" / health, digest(original / "VENDOR" / health))
    for src, h in paths.values():
        if digest(src) != h:
            raise ValueError(src)

    shutil.copytree(original, dest, symlinks=True)
    images = dest / "IMAGES"
    config = dest / "META/vendor_filesystem_config.txt"
    lines = config.read_text().splitlines()
    for rel, (src, _) in paths.items():
        dst = dest / "VENDOR" / rel
        if rel.startswith("lib/rfsa/"):
            if dst.exists() or any(l.startswith("vendor/" + rel + " ") for l in lines):
                raise ValueError(rel)
            lines.append(f"vendor/{rel} 0 0 644 capabilities=0x0")
        elif not dst.is_file() or dst.is_symlink():
            raise ValueError("Missing vendor target: " + rel)
        shutil.copyfile(src, dst)
    config.write_text("\n".join(sorted(lines)) + "\n")

    from release_user import DONOR_ARCHIVE
    oemcrypto.install(top, dest, DONOR_ARCHIVE)
    dlkm.install(top, dest)
    sysui.install(top, dest)
    for n in ("odm.img", "system_ext.img", "system_dlkm.img", "vendor.img", "vbmeta_vendor.img",
              "vbmeta_system.img", "vbmeta.img"):
        (images / n).unlink()
    subprocess.run([str(tools / "add_img_to_target_files"), "-a", str(dest)], check=True)
    verify_chain(top, images)
    oemcrypto.verify(tools, dest)
    dlkm.verify(top, tools, dest)
    sysui.verify(tools, dest)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        subprocess.run([str(tools / "fsck.erofs"), "--extract=" + tmp, str(images / "vendor.img")], check=True)
        for rel, (_, h) in paths.items():
            if digest(Path(tmp) / rel) != h:
                raise ValueError("Extracted vendor mismatch: " + rel)
            print("vendor/" + rel, h, flush=True)
    allowed = {"odm", "system_dlkm", "system_ext", "vendor", "vbmeta_vendor",
               "vbmeta_system", "vbmeta"}
    for name in OTA:
        if name in allowed:
            continue
        if digest(images / f"{name}.img") != digest(original / f"IMAGES/{name}.img"):
            raise ValueError("Unexpected image change: " + name)
    print("Permanent release target-files verified:", dest)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
