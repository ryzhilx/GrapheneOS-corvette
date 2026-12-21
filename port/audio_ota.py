from pathlib import Path
import json
import os
import shutil
import subprocess
import sys

from check_boot import digest
from check_ota import verify


def package(top, dest):
    os.chdir(top)
    tree = top / ".repo/pjx110-audio-usb"
    output = tree.with_suffix(".zip")
    base = json.loads((dest/"android-ota.json").read_text())
    for name, h in {
        "vendor": "bf988c53ee9b8bb901af926ad18204876943fa8339d7de1ac085feadba94b267",
        "vbmeta_vendor": "fa3d28ba0a92417829a3bac52eeec08a47390a4711f2d5bf4725e1b2b120c00b",
        "recovery": "a1b9913b2d7ffcfbf708f9b777ca43db67881c36bccbbd6e10a9f5edd6d15234",
    }.items():
        if digest(tree/f"IMAGES/{name}.img") != h:
            raise ValueError(name)
    host = top/"out/host/linux-x86"
    os.environ["PATH"] = f"{host}/bin:{top}/prebuilts/jdk/jdk21/linux-x86/bin:"+os.environ["PATH"]
    if not output.exists():
        with (top/".repo/pjx110-audio-ota.log").open("w") as log:
            subprocess.run([host/"bin/ota_from_target_files", "--verbose", "--path", host,
                            "-k", "build/make/target/product/security/testkey",
                            "--output_metadata_path", tree.with_suffix(".metadata"), tree, output],
                           stdout=log, stderr=subprocess.STDOUT, check=True)
    report = verify(top, dest, package=output, tree=tree)
    changed = sorted(n for n, h in report["raw_sha256"].items() if base["raw_sha256"][n] != h)
    if set(changed) - {"vendor", "vbmeta_vendor", "vbmeta", "recovery"}:
        raise ValueError(changed)
    target = dest / ("GrapheneOS-corvette-PJX110-17-AUDIO-USB-TEST-"+report["sha256"][:8]+".zip")
    if not target.exists():
        shutil.copyfile(output, target)
    if digest(target) != report["sha256"]:
        raise ValueError(target)
    report["changed"] = changed
    (dest/"android-ota-audio-usb.json").write_text(json.dumps(report, indent=2))
    print(target, report["sha256"], changed)


if __name__ == "__main__":
    package(*(Path(x).resolve() for x in sys.argv[1:]))
