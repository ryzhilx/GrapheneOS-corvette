import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from check_boot import digest
from check_ota import verify

TREE_NAME = "pjx110-release"
OUTPUT_PREFIX = "GrapheneOS-corvette-PJX110-17-ALLFIX-TEST-"
ALLOWED_CHANGED = {"odm", "product", "recovery", "system", "system_dlkm", "system_ext",
                   "vbmeta", "vbmeta_system", "vbmeta_vendor", "vendor"}
EXPECTED_CHANGED = {"odm", "product", "recovery", "system", "system_dlkm", "system_ext",
                    "vbmeta_system", "vbmeta_vendor", "vendor"}


def package(top, dest):
    os.chdir(top)
    tree = top / ".repo" / TREE_NAME
    output = tree.with_suffix(".zip")
    base = json.loads((dest / "android-ota.json").read_text())
    host = top / "out/host/linux-x86"
    os.environ["PATH"] = f"{host}/bin:{top}/prebuilts/jdk/jdk21/linux-x86/bin:" + os.environ["PATH"]
    if not output.exists():
        with (top / ".repo/pjx110-release-ota.log").open("w") as log:
            subprocess.run([str(host / "bin/ota_from_target_files"), "--verbose", "--path", str(host),
                            "-k", "build/make/target/product/security/testkey",
                            "--output_metadata_path", str(tree.with_suffix(".metadata")),
                            str(tree), str(output)], stdout=log, stderr=subprocess.STDOUT, check=True)
    report = verify(top, dest, package=output, tree=tree)
    changed = sorted(n for n, h in report["raw_sha256"].items() if base["raw_sha256"][n] != h)
    if set(changed) - ALLOWED_CHANGED or not EXPECTED_CHANGED <= set(changed):
        raise ValueError("Unexpected changed partitions: " + repr(changed))
    target = dest / (OUTPUT_PREFIX + report["sha256"][:8] + ".zip")
    if not target.exists():
        shutil.copyfile(output, target)
    if digest(target) != report["sha256"]:
        raise ValueError(target)
    report["changed"] = changed
    latest = dest / "android-ota-allfix.json"
    if latest.exists():
        previous = json.loads(latest.read_text())
        if previous["sha256"] != report["sha256"]:
            report["previous_release"] = OUTPUT_PREFIX + previous["sha256"][:8] + ".zip"
            report["changed_since_previous"] = sorted(
                n for n, h in report["raw_sha256"].items() if previous["raw_sha256"][n] != h
            )
        else:
            for key in ("previous_release", "changed_since_previous"):
                if key in previous:
                    report[key] = previous[key]
    latest.write_text(json.dumps(report, indent=2))
    print(target, report["sha256"], changed)


if __name__ == "__main__":
    package(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
