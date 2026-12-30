"""Exercise release checks on an isolated FORCE input tree, without an OTA."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from kernel_inputs import verify_signatures
from release_user import EXCLUDED_MODULES, KEYS, verify_forced_modules


def check(build):
    stage = build / "stage"
    inputs = stage / "vendor/oneplus/pjx110-kernel"
    extract = build / "kernel/oneplus/sm8650/scripts/extract-module-sig.pl"
    cert = (build / "out/sm8650/certs/signing_key.x509").read_bytes()
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        tree = Path(tmp)
        (tree / "BOOT").mkdir()
        (tree / "BOOT/kernel").symlink_to(inputs / "Image")
        for part, folder in (("SYSTEM_DLKM", "system_dlkm"), ("VENDOR_DLKM", "vendor_dlkm"),
                             ("VENDOR_BOOT", "vendor_ramdisk")):
            (tree / part).mkdir()
            for path in (inputs / folder).glob("*.ko"):
                if path.name not in EXCLUDED_MODULES:
                    (tree / part / path.name).symlink_to(path)
        partitions = json.loads((build / "out/sm8650/abi-all.json").read_text())["partitions"]
        for label, relative in (
                ("vendor_dlkm", "VENDOR_DLKM/lib/modules/modules.load"),
                ("vendor_boot", "VENDOR_BOOT/RAMDISK/lib/modules/modules.load"),
                ("recovery", "VENDOR_BOOT/RAMDISK/lib/modules/modules.load.recovery")):
            path = tree / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("".join(n + "\n" for n in partitions[label]["load"] if n not in EXCLUDED_MODULES))
        top = tree / "checkout"
        top.mkdir()
        (top / "kernel").symlink_to(build / "kernel")
        (top / "vendor").symlink_to(stage / "vendor")
        verify_forced_modules(top, KEYS, tree)
        extra = tree / "VENDOR_DLKM/qcom_iommu_debug.ko"
        extra.symlink_to(inputs / "vendor_dlkm" / extra.name)
        try:
            verify_forced_modules(top, KEYS, tree)
        except ValueError as exc:
            if "changed during packaging" not in str(exc):
                raise
            print("Rejected: excluded signed module")
        else:
            raise AssertionError("Excluded driver accepted")
        extra.unlink()
        module = tree / "VENDOR_BOOT/qmi_helpers.ko"
        data = module.read_bytes()
        body = subprocess.check_output(["perl", extract, "-0", module], stderr=subprocess.PIPE)
        module.unlink()
        for case, sample in (("unsigned", body), ("modified", data[:64] + bytes([data[64] ^ 1]) + data[65:]),
                             ("damaged signature", data[:-41] + bytes([data[-41] ^ 1]) + data[-40:])):
            module.write_bytes(sample)
            try:
                verify_signatures([module], extract, cert)
            except (ValueError, subprocess.CalledProcessError):
                print("Rejected:", case)
            else:
                raise AssertionError(case)
        try:
            verify_forced_modules(top, KEYS, tree)
        except ValueError as exc:
            if "changed during packaging" not in str(exc):
                raise
            print("Rejected: inconsistent ramdisk copy")
        else:
            raise AssertionError("Inconsistent ramdisk copy accepted")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
