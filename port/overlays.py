import hashlib
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile


def build(root):
    aapt = root / "sdk/android-37.0/aapt2.exe"
    jar = root / "sdk/android-37.2/android.jar"
    out = root / "out/pjx110-overlays"
    out.mkdir(exist_ok=True, parents=True)
    report = {}
    errors = []
    for manifest in sorted((root / "target/device/oneplus").glob("*/overlay/*/AndroidManifest.xml")):
        folder = manifest.parent
        name = folder.name
        if name == "OPlusSettingsResPhoneCommon":
            continue
        res = out / (name + ".zip")
        apk = out / (name + ".apk")
        apk.unlink(missing_ok=True)
        res.unlink(missing_ok=True)
        try:
            subprocess.run([aapt, "compile", "--dir", folder / "res", "-o", res], check=True)
            subprocess.run([aapt, "link", "-I", jar, "--manifest", manifest, "--no-resource-deduping",
                            "--no-resource-removal", "--min-sdk-version", "34", "--target-sdk-version", "37",
                            "-o", apk, res], check=True)
            with ZipFile(apk) as z:
                if z.testzip() or not {"AndroidManifest.xml", "resources.arsc"} <= set(z.namelist()):
                    raise ValueError(f"{name}: APK structure")
            package = ET.parse(manifest).getroot().get("package")
            actual = subprocess.check_output([aapt, "dump", "packagename", apk]).decode().strip()
            if actual != package:
                raise ValueError(f"{actual} != {package}")
            report[name] = {"package": package, "sha256": hashlib.sha256(apk.read_bytes()).hexdigest()}
            print("OK", name, package)
        except (ValueError, subprocess.CalledProcessError) as err:
            errors.append(name)
            print("FAIL", name, err)
    if "OPlusFrameworksResTarget" not in report or len(report) != 17:
        errors.append("incomplete overlay set")
    (out / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if errors:
        raise SystemExit("Failed: " + ", ".join(errors))
    print(len(report), "unsigned overlays compiled and inspected")


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
