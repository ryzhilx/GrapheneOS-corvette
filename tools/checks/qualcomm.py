"""PJX110 Qualcomm components and location defaults."""
import hashlib
import re


QCC_APP_LIBS = {"libqcc", "libqccdme", "libqccfileservice"}
PRODUCT_SHA = "8d8f9edaefa0c80cae34a971399cb8fc9640da69bbb4ba4bd8ec36c0e03dbe83"
ODM_INIT = {
    "init.network.rc": ("188c5a1d5028520e21f01c6fd5fd967d6a0e55b27c5c87cc8793a33bb8c88a17",
                        "2523a757a03a97de7c61809aa62946234c0e6cbdf99d819e680501071f8c6e37"),
    "init.camera_process.rc": ("48d61d8131dece644a8bc04a264aafe811bdf09322a6a13b6abc243edd5a6eab",
                               "c465d6d8ed8f867d144228abd47a0f49e6198698ecdac7bfc3880015ea233fa0"),
}
IZAT = {
    "vendor": "d58fe72f517ecc5390ec3bf59b90acdbfc5d8d24674b395fbfa0d64e7f28c90c",
    "odm": "0a28f6e7ba320a531aa90fd72b3b03a881c64cbb0e5aa17b0916cf8e2e387240",
}


def restrict_product(product):
    if hashlib.sha256(product).hexdigest() == PRODUCT_SHA:
        return product
    if hashlib.sha256(product).hexdigest() == "a026562ed03bb65f54d5ab43520c274409a4e25f84bf8e150471387c785ca57e":
        removed = {name.encode() + b" \\" for name in QCC_APP_LIBS}
        product = b"".join(line for line in product.splitlines(True) if line.strip() not in removed)
    if hashlib.sha256(product).hexdigest() != "0838dc5216b831adab86e5f96b16ac4d1bfd0847fb833254cbf68b1d77ccd5cb":
        raise ValueError("Unexpected sm8650-common-vendor.mk")
    result = b"".join(line for line in product.splitlines(True)
                      if line.strip() != b"diag-router \\" and b"/vendor.qti.diag.rc:" not in line)
    if hashlib.sha256(result).hexdigest() != PRODUCT_SHA:
        raise ValueError("Unexpected diagnostic package selection")
    return result


def restrict_init(name, data):
    original, expected = ODM_INIT[name]
    digest = hashlib.sha256(data).hexdigest()
    if digest == expected:
        return data
    if digest != original:
        raise ValueError("Unexpected donor init: " + name)
    if name == "init.network.rc":
        # Retain trace reset/disable writes, modem properties and RF setup.
        data = b"".join(line for line in data.splitlines(True)
                        if not (b"/sys/bus/coresight/" in line and line.strip().startswith((b"chmod ", b"chown ")))
                        and b"suid_dumpable" not in line)
        data = data[:data.index(b"service oplus_diag_mdlog_start")] + data[data.index(b"#ifdef OPLUS_FEATURE_MODEM_MINIDUMP"):]
        data = data.replace(b"0777 system system", b"0770 system system")
    else:
        data = data.replace(b"0777 camera camera", b"0770 camera camera")
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Unexpected restricted init: " + name)
    return data


def verify_diagnostics(tree):
    verify_vendor_init(tree / "VENDOR")
    verify_odm_init(tree / "ODM")


def verify_vendor_init(root):
    for path in ("bin/diag-router", "etc/init/vendor.qti.diag.rc", "bin/diag_mdlog"):
        if (root / path).exists() or (root / path).is_symlink():
            raise ValueError("Unexpected diagnostic component: " + path)
    qcom = root / "etc/init/hw/init.qcom.rc"
    if qcom.is_symlink() or hashlib.sha256(qcom.read_bytes()).hexdigest() != "903310207f205716435d6535fa7fd18008f94205adb92a818bd6e2bd59e4ffa0":
        raise ValueError("Unexpected Qualcomm init")


def verify_odm_init(root):
    for name, (_, expected) in ODM_INIT.items():
        path = root / "etc/init" / name
        if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError("Unexpected packaged init: " + name)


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
