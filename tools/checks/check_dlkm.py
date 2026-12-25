import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from checks.check_boot import digest


def verify(top, output, report):
    variables = json.loads((output / "soong/soong.pjx110.variables").read_text())
    board = variables["PartitionVarsForSoongMigrationOnlyDoNotUse"]
    tools = output / "host/linux-x86/bin"
    avb = [sys.executable, top / "external/avb/avbtool.py"]
    result = {"partial": True, "flashable": False, "vbmeta_chain_verified": False}
    available = set()
    for partition, sources, load_key in [
            ("system_dlkm", "SystemKernelModules", "SystemKernelLoadModules"),
            ("vendor_dlkm", "VendorKernelModules", "VendorKernelModulesLoad")]:
        directory = output / "soong/.intermediates/build/soong/fsgen" / f"pjx110_generated_{partition}_image"
        image = directory / "android_common" / (partition + ".img")
        info = subprocess.check_output(avb + ["info_image", "--image", image], text=True)
        if ("Hashtree descriptor:" not in info or not re.search(rf"^\s+Partition Name:\s+{partition}$", info, re.M)
                or not re.search(r"^\s+Hash Algorithm:\s+sha256$", info, re.M)
                or re.search(r"^\s*Flags:\s+[1-9]", info, re.M)):
            raise ValueError(f"{partition}: unexpected AVB metadata")
        subprocess.run(avb + ["verify_image", "--image", image], check=True)
        with tempfile.TemporaryDirectory(dir=top / ".repo") as tmp:
            subprocess.run([tools / "fsck.erofs", "--extract=" + tmp, "--no-preserve", image], check=True)
            modules = Path(tmp) / "lib/modules"
            files = {Path(p).name: top / p for p in board[sources]}
            if not files or set(files) != {p.name for p in modules.glob("*.ko")}:
                raise ValueError(f"{partition}: module set mismatch")
            for name, src in files.items():
                if digest(src) != digest(modules / name):
                    raise ValueError(f"{partition}: changed {name}")
            load = (modules / "modules.load").read_text().splitlines()
            if load != board[load_key]:
                raise ValueError(f"{partition}: incorrect module load order")
            if partition == "vendor_dlkm":
                blocklist = top / "kernel/oneplus/sm8650/modules.systemdlkm_blocklist.msm.pineapple"
                if digest(modules / "system_dlkm.modules.blocklist") != digest(blocklist):
                    raise ValueError("Missing or stale system DLKM blocklist")
            prefix = "/" + partition.removesuffix("_dlkm") + "/lib/modules/"
            expected = {prefix + name for name in files}
            available.update(expected)
            deps = dict(line.split(":", 1) for line in (modules / "modules.dep").read_text().splitlines())
            if not expected <= deps.keys() or not set(deps) <= available:
                raise ValueError(f"{partition}: unexpected modules.dep paths")
            for name, dependencies in deps.items():
                if set(dependencies.split()) - available:
                    raise ValueError(f"{partition}: missing dependency for {name}")
            result[partition] = {"sha256": digest(image), "bytes": image.stat().st_size,
                                 "verified_modules": len(files), "load": len(load)}
            print(partition, "EROFS: exact modules and load order verified:", len(files))
    report.write_text(json.dumps(result, indent=2))


if __name__ == "__main__":
    verify(*(Path(p).resolve() for p in sys.argv[1:]))
