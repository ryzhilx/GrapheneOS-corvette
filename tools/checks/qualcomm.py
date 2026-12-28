"""PJX110 Qualcomm components and location defaults."""
import hashlib
import re


QCC_APP_LIBS = {"libqcc", "libqccdme", "libqccfileservice"}
IZAT = {
    "vendor": "d58fe72f517ecc5390ec3bf59b90acdbfc5d8d24674b395fbfa0d64e7f28c90c",
    "odm": "0a28f6e7ba320a531aa90fd72b3b03a881c64cbb0e5aa17b0916cf8e2e387240",
}


def exclude_qcc_libs(product):
    if hashlib.sha256(product).hexdigest() == "a026562ed03bb65f54d5ab43520c274409a4e25f84bf8e150471387c785ca57e":
        removed = {name.encode() + b" \\" for name in QCC_APP_LIBS}
        product = b"".join(line for line in product.splitlines(True) if line.strip() not in removed)
    if hashlib.sha256(product).hexdigest() != "0838dc5216b831adab86e5f96b16ac4d1bfd0847fb833254cbf68b1d77ccd5cb":
        raise ValueError("Unexpected sm8650-common-vendor.mk")
    return product


def disable_xtwifi(part, data):
    for name in (b"xtwifi-client", b"xtwifi-inet-agent"):
        prefix = b"PROCESS_NAME=" + name + b"\nPROCESS_ARGUMENT=\nPROCESS_STATE="
        data = data.replace(prefix + b"ENABLED\n", prefix + b"DISABLED\n")
    if hashlib.sha256(data).hexdigest() != IZAT[part]:
        raise ValueError(f"Unexpected {part} IZat configuration")
    return data


def verify_qualcomm(tree):
    blocked = {name + ".so" for name in QCC_APP_LIBS} | {"QCC.apk", "com.qti.qcc.vendor_qcc.xml"}
    for part in ("SYSTEM", "SYSTEM_EXT", "PRODUCT", "VENDOR", "ODM"):
        root = tree / part
        for path in root.rglob("*"):
            if path.name in blocked:
                raise ValueError(f"Unexpected QCC component: {path}")
        for path in (root / "build.prop", root / "etc/build.prop"):
            if path.is_file() and re.search(r"(?m)^[ \t]*persist\.backup\.ntpServer\s*=", path.read_text()):
                raise ValueError(f"Unexpected backup NTP property: {path}")
    for part, digest in IZAT.items():
        if hashlib.sha256((tree / part.upper() / "etc/izat.conf").read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected {part} IZat configuration")
    for name in ("VENDOR/bin/qcc-vendor", "VENDOR/lib64/libqcc_sdk.so",
                 "SYSTEM_EXT/lib64/libqcc_file_agent_sys.so", "VENDOR/bin/qms",
                 "VENDOR/bin/lowi-server", "VENDOR/bin/xtra-daemon"):
        if not (tree / name).is_file():
            raise ValueError(f"Missing Qualcomm component: {name}")
