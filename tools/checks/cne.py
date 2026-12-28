"""PJX110 CNE defaults. Do not change shared UID permissions at runtime."""
import hashlib
import re
import xml.etree.ElementTree as ET


CNE_XML = "etc/default-permissions/com.qualcomm.qti.cne.xml"
ORIGINAL = "9d20226a40d1aa054b06fad4c13cb470db886f480791c0d424de4b6fc1d1de69"
RESTRICTED = "9379ce7fe3848a29728deac735003f00aacabe51b7564d5a8b4ff128c4caaa81"
CND = "f53ac831e175d671ab8cd144e223ef3e9dab6a6bc01c87cb09728e8b66e31c0f"


def restrict_cne(data):
    digest = hashlib.sha256(data).hexdigest()
    if digest == RESTRICTED:
        return data
    if digest != ORIGINAL:
        raise ValueError("Unexpected CNE default permissions")
    data = data.replace(b'        <permission name="android.permission.PACKAGE_USAGE_STATS" fixed="false"/>\n', b"")
    if hashlib.sha256(data).hexdigest() != RESTRICTED:
        raise ValueError("Unexpected CNE permission edit")
    return data


def verify_cne(tree):
    # This cnd build reads persist.vendor.mwqem.enable with fallback "0".
    if hashlib.sha256((tree / "VENDOR/bin/cnd").read_bytes()).hexdigest() != CND:
        raise ValueError("Recheck MWQEM default for changed cnd")
    if hashlib.sha256((tree / "VENDOR" / CNE_XML).read_bytes()).hexdigest() != RESTRICTED:
        raise ValueError("Missing CNE default permission restriction")
    for partition in ("SYSTEM", "SYSTEM_EXT", "VENDOR", "ODM", "PRODUCT"):
        root = tree / partition
        for path in (root / "build.prop", root / "etc/build.prop"):
            if path.is_file():
                for value in re.findall(r"(?m)^[ \t]*persist\.vendor\.mwqem\.enable\s*=(.*)$", path.read_text()):
                    if value.strip() != "0":
                        raise ValueError(f"Unexpected MWQEM override in {path}")
        for path in (root / "etc/default-permissions").glob("*.xml"):
            for entry in ET.parse(path).iter("exception"):
                if entry.get("package") == "com.qualcomm.qti.cne" and any(
                    p.get("name") == "android.permission.PACKAGE_USAGE_STATS" for p in entry.iter("permission")
                ):
                    raise ValueError(f"Unexpected CNE usage statistics grant in {path}")
