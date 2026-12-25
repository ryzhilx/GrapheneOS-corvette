import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


def verify(top, tree):
    source = subprocess.check_output(
        ["git", "-C", top / "device/sample", "show", "HEAD:etc/apns-full-conf.xml"]
    )
    if (tree / "PRODUCT/etc/apns-conf.xml").read_bytes() != source:
        raise ValueError("Installed APNs differ from device/sample HEAD")
    apns = ET.fromstring(source)
    if not apns.findall("apn") or apns.get("version") != "8":
        raise ValueError("Empty or incompatible APN database")
    config = tree / "SYSTEM_EXT/priv-app/CarrierConfig/CarrierConfig.apk"
    assets = top / "packages/apps/CarrierConfig/assets"
    with zipfile.ZipFile(config) as apk:
        packaged = {n for n in apk.namelist() if n.startswith("assets/carrier_config_")}
        expected = {"assets/" + p.name for p in assets.glob("carrier_config_*.xml")}
        if not expected or packaged != expected:
            raise ValueError("CarrierConfig asset mismatch: " + repr(packaged ^ expected))
        if any(apk.read(n) != (assets / Path(n).name).read_bytes() for n in packaged):
            raise ValueError("Modified CarrierConfig XML in APK")
    subprocess.run(["git", "-C", assets.parent, "diff", "--exit-code", "HEAD", "--", "assets"],
                   check=True, stdout=subprocess.DEVNULL)
    if subprocess.check_output(["git", "-C", assets.parent, "ls-files", "--others", "--", "assets"]):
        raise ValueError("Untracked carrier overrides")
    entries = set()
    for partition in ("VENDOR", "ODM"):
        for path in (tree / partition / "etc/vintf").rglob("*.xml"):
            manifest = ET.parse(path).getroot()
            if manifest.tag == "manifest":
                entries.update(n.text for n in manifest.findall("hal/fqname"))
    if "IDrmFactory/wfdhdcp" in entries or "IDrmFactory/clearkey" not in entries:
        raise ValueError("Check DRM manifest fragments")
    widevine = tree / "VENDOR/apex/com.google.android.widevine.nonupdatable.apex"
    if not widevine.is_file():
        raise ValueError("Missing Widevine APEX")
    print("AOSP APNs:", len(apns.findall("apn")), "CarrierConfig assets:", len(packaged),
          "ClearKey and Widevine present, WFD-only fragment absent")


if __name__ == "__main__":
    verify(*(Path(s).resolve() for s in sys.argv[1:]))
