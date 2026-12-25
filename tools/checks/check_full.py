import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from checks.check_boot import digest
from checks.check_plan import KEY, LOCATIONS, OTA, GROUPS


def verify(top, donor):
    root = top / "out/target/product/corvette"
    vintf = root / "obj/PACKAGING/check_vintf_all_intermediates/check_vintf_compatible.log"
    if vintf.read_text().splitlines()[-1] != "COMPATIBLE":
        raise ValueError("Check full VINTF compatibility")
    verify_chain(top, root)
    files = json.loads(donor.read_text())["files"]
    for name in ("libqmi_cci", "libqmiservices", "libminkdescriptor", "libPeripheralStateUtils"):
        rel = f"vendor/lib64/{name}.so"
        if digest(root / rel) != files[rel]:
            raise ValueError(rel)
    images = {name: digest(root / (name + ".img")) for name in OTA}
    return {"android_built": True, "variant": "userdebug", "test_key": True, "flashable": False,
            "boot_tested": False, "vintf": "COMPATIBLE", "avb_locations": LOCATIONS,
            "images_sha256": images, "rollback_safety_verified": False}


def verify_chain(top, root):
    avb = [sys.executable, top / "external/avb/avbtool.py"]
    expected = {"vbmeta": sorted([*LOCATIONS, "init_boot", "vendor_boot"]),
                **{"vbmeta_" + k: v for k, v in GROUPS.items()}}
    with tempfile.TemporaryDirectory(dir=top / ".repo") as tmp:
        pub = Path(tmp) / "test.avbpubkey"
        subprocess.run(avb + ["extract_public_key", "--key", top / KEY, "--output", pub], check=True)
        args = ["verify_image", "--image", root / "vbmeta.img", "--key", top / KEY,
                "--follow_chain_partitions"]
        for name, location in LOCATIONS.items():
            args.extend(["--expected_chain_partition", f"{name}:{location}:{pub}"])
        subprocess.run(avb + args, check=True)
    for name in ["vbmeta", *LOCATIONS]:
        info = subprocess.check_output(avb + ["info_image", "--image", root / (name + ".img")], text=True)
        parts = re.findall(r"^\s*Partition Name:\s+(\S+)$", info, re.M)
        if (sorted(parts) != expected.get(name, [name])
                or not re.search(r"^Algorithm:\s+SHA256_RSA4096$", info, re.M)
                or re.findall(r"^\s*Flags:\s+(\d+)$", info, re.M)[:1] != ["0"]):
            raise ValueError("Check AVB descriptors: " + name)


if __name__ == "__main__":
    dest = Path(sys.argv[2])
    report = verify(Path(sys.argv[1]).resolve(), dest.parent / "donor/pjx110.json")
    (dest / "android-full.json").write_text(json.dumps(report, indent=2))
    print("Verified 15 images, 5 AVB chain locations, VINTF and 4 staged donor libraries")
