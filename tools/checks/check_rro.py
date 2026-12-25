import hashlib
import json
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET
import zipfile


NAME = "OPlusFrameworksResTarget"
NS = "{http://schemas.android.com/apk/res/android}"


def resources(top, apk, source):
    aapt = top / "prebuilts/sdk/tools/linux/bin/aapt2"
    info = subprocess.check_output([aapt, "dump", "badging", apk], text=True)
    manifest = ET.parse(source / "AndroidManifest.xml").getroot()
    overlay = manifest.find("overlay")
    if f"package: name='{manifest.attrib['package']}'" not in info or overlay is None:
        raise ValueError(f"{apk}: unexpected package or missing overlay")
    line, = [line for line in info.splitlines() if line.startswith("overlay:")]
    for key in ("targetPackage", "priority", "isStatic"):
        value = overlay.get(NS + key, "0") if key == "priority" else overlay.attrib[NS + key]
        if f"{key}='{value}'" not in line:
            raise ValueError(f"{apk}: {key} mismatch")
    data = subprocess.check_output([aapt, "dump", "resources", apk], text=True)
    if "com.google.android.gms" in data:
        raise ValueError(f"{apk}: unexpected package reference in compiled resources")
    found = set(re.findall(r"^\s*resource 0x[0-9a-f]+ (\w+/[\w.]+)", data, re.M))
    res = source / "res"
    expected = {p.parent.name + "/" + p.stem for kind in ("xml", "raw")
                for p in (res / kind).glob("*") if p.is_file()}
    for xml in res.glob("values*/*.xml"):
        for item in ET.parse(xml).getroot():
            kind = item.get("type", item.tag)
            if kind.endswith("-array"):
                kind = "array"
            expected.add(kind + "/" + item.attrib["name"])
    if not expected or expected != found:
        raise ValueError((apk, expected - found, found - expected))
    with zipfile.ZipFile(apk) as z:
        if z.testzip() or any(n.endswith((".dex", ".so")) for n in z.namelist()):
            raise ValueError("Corrupt archive or executable payload")
    return sorted(found)


def check_apk(top, apk, source):
    entries = resources(top, apk, source)
    signature = subprocess.check_output(
        ["java", "-jar", top / "prebuilts/sdk/tools/linux/lib/apksigner.jar",
         "verify", "--verbose", "--print-certs", apk], text=True)
    if not re.search(r"^Number of signers: 1$", signature, re.M):
        raise ValueError("Unexpected signer count")
    cert, = set(re.findall(r"Signer(?: #1|:) certificate SHA-256 digest: ([0-9a-f]{64})", signature))
    expected = subprocess.check_output(["openssl", "x509", "-in",
        top / "build/make/target/product/security/testkey.x509.pem", "-outform", "DER"])
    if cert != hashlib.sha256(expected).hexdigest():
        raise ValueError("Unexpected development signer")
    return {"path": str(apk), "resources": entries, "certificate_sha256": cert,
            "apk_sha256": hashlib.sha256(apk.read_bytes()).hexdigest(), "flashable": False,
            "test_key": True}


def verify(top, output, report, *, all_overlays=False):
    root = output / "target/product/corvette"
    sources = list((top / "device/oneplus").glob("*/overlay/*/Android.bp"))
    for group in ("generic", "qssi"):
        sources.extend((top / "hardware/oplus/overlay" / group).glob("*/Android.bp"))
    sources.append(top / "vendor/oneplus/pjx110-framework/NcmTetheringOverlay/Android.bp")
    checked = {}
    for bp in sorted(sources):
        body = bp.read_text()
        name, = re.findall(r'^\s*name: "([^"]+)"', body, re.M)
        if name in {"KeyHandlerResTarget", "OplusDozeResCommon", "OPlusSettingsResPhoneCommon"} or (
                not all_overlays and name != NAME):
            continue
        partition = next((p for tag, p in [("device_specific", "odm"), ("vendor", "vendor"),
                                          ("soc_specific", "vendor"), ("system_ext_specific", "system_ext")]
                          if tag + ": true" in body), "product")
        apk = root / partition / "overlay" / (name + ".apk")
        checked[name] = check_apk(top, apk, bp.parent)
    if len(checked) != (24 if all_overlays else 1):
        raise ValueError(f"Unexpected set of overlays: {list(checked)}")
    info = checked if all_overlays else checked[NAME]
    report.write_text(json.dumps(info, indent=2))
    print("Verified", len(checked), "APK signatures and manifests;",
          sum(len(x["resources"]) for x in checked.values()), "resource names")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("top", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("report", type=Path)
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    verify(args.top.resolve(), args.output.resolve(), args.report, all_overlays=args.all)
