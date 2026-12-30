import hashlib
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from sources import HERE, MANIFEST
from checks.touch import TOUCH_RC, harden_touch
from checks.uff import UFF, fix_uff_iov
from checks.cne import CNE_XML, restrict_cne
from checks.qualcomm import disable_xtwifi, restrict_init, restrict_product


PATCHES = HERE.parent / "patches"


def disable_xtra(data):
    # Both IZat launchers can start Qualcomm's independent network downloader.
    prefix = b"PROCESS_NAME=xtra-daemon\nPROCESS_ARGUMENT=\nPROCESS_STATE="
    if data.count(prefix) != 1:
        raise ValueError("Unexpected XTRA launcher configuration")
    data = data.replace(prefix + b"ENABLED\n", prefix + b"DISABLED\n")
    if prefix + b"DISABLED\n" not in data:
        raise ValueError("Unknown XTRA process state")
    return data


def pending_patches(top):
    pending = []
    tracked = subprocess.check_output(["git", "-C", PATCHES, "ls-files", "--", "*.patch"],
                                      text=True).splitlines()
    present = {p.relative_to(PATCHES).as_posix() for p in PATCHES.rglob("*.patch")}
    if present != set(tracked):
        raise ValueError("Patch files differ from Git: " + repr(sorted(present ^ set(tracked))))
    if "system/netd.patch" not in tracked:
        raise ValueError("Missing required system/netd.patch")
    for relative in tracked:
        patch = PATCHES / relative
        repo = top / patch.relative_to(PATCHES).with_suffix("")
        diff = patch.read_text()
        head = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
        if diff.splitlines()[0] != "Base: " + head:
            raise ValueError("Unexpected revision: " + str(repo))
        files = re.findall(r"^index ([a-f0-9]{40})\.\.([a-f0-9]{40}) 100(?:644|755)\n--- a/(.+)\n\+\+\+ b/\3$",
                           diff, re.M)
        if not files or len(files) != diff.count("\ndiff --git "):
            raise ValueError("Expected full-index text patch: " + str(patch))
        applied = set()
        for before, after, name in files:
            path = repo / name
            data = path.read_bytes()
            blob = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
            if blob not in (before, after):
                raise ValueError("Unexpected local changes in " + str(path))
            applied.add(blob == after)
        if len(applied) != 1:
            raise ValueError("Partially applied patch: " + str(patch))
        if False in applied:
            subprocess.run(["git", "-C", repo, "apply", "--check", patch], check=True)
            pending.append((repo, patch))
    return pending


def apply(top):
    patches = pending_patches(top)
    product = (top / "device/oneplus/sm8650-common/common.mk").read_text()
    if "android.hardware.power-service-qti" not in product or "lineage-libperfmgr" in product:
        raise ValueError("Check power service selection")
    providers = ["libminkdescriptor", "libqmi_cci", "libqmiservices"]
    vendor_bp = (top / "vendor/oneplus/sm8650-common/Android.bp").read_text()
    for lib in providers + ["libPeripheralStateUtils"]:
        block, = [b for b in vendor_bp.split("\n}\n") if f'name: "{lib}",' in b]
        if "prefer: true," not in block or f'"proprietary/vendor/lib64/{lib}.so"' not in block:
            raise ValueError("Missing Qualcomm donor provider: " + lib)
    for kind in ("full", "lite"):
        name = f"libprotobuf-cpp-{kind}-21.12-vendorcompat"
        if name not in (top / "prebuilts/misc/protobuf_vendorcompat/Android.bp").read_text():
            raise ValueError(name)
        if any(name in p.read_text() for p in (top / "vendor/oneplus").glob("*/Android.bp")):
            raise ValueError("Check ARM64 variant for " + name)
    for name in ("libgui_shim_vendor", "libgui_buffer_shim_vendor", "libwfdservice_shim"):
        if any(name in p.read_text() for p in (top / "vendor/oneplus").glob("*/Android.bp")):
            raise ValueError("Check vendor dependency " + name)

    framework = Path("vendor/oneplus/pjx110-framework")
    src = HERE.parent / "assets/pjx110-framework"
    assets = {top / framework / p.relative_to(src): p.read_bytes() for p in src.rglob("*") if p.is_file()}
    policy = "device/lineage/sepolicy"
    revision = ET.parse(MANIFEST).find("project[@path='device/lineage/sepolicy']").get("revision")
    subset = framework / "sepolicy"
    selected = {
        "public": ["te_macros", "attributes", "property.te"],
        "dynamic": ["service.te", "service_contexts", "file.te"] + [
            f"hal_lineage_{kind}.te" for kind in
            ("accessories", "health", "livedisplay", "powershare", "touch")],
        "vendor": ["property.te", "property_contexts"] + [f"hal_lineage_{kind}.te" for kind in
                   ("accessories_default", "health_default", "livedisplay_sysfs",
                    "powershare_default", "touch_default")],
    }
    for group, names in selected.items():
        for name in names:
            relative = f"common/{group}/{name}"
            assets[top / subset / group / name] = subprocess.check_output(
                ["git", "-C", top / policy, "show", revision + ":" + relative])
    for path, data in assets.items():
        if path.exists() and path.read_bytes() != data:
            raise ValueError("Unexpected local changes in " + str(path))

    vendor_mk = top / "vendor/oneplus/sm8650-common/sm8650-common-vendor.mk"
    original_hash = "44607b262178380b9d6075ca0d950203f96ebb3ab88306966d4b74cf2067c40f"
    current = vendor_mk.read_bytes()
    product = current
    if hashlib.sha256(current).hexdigest() == original_hash:
        lines = current.splitlines(keepends=True)
        filtered = [s for s in lines if s.strip() != b"QCC \\" and b"com.qti.qcc.vendor_qcc.xml:" not in s]
        if len(lines) - len(filtered) != 2:
            raise ValueError("Check QCC package selection")
        product = b"".join(filtered)
    fragment = vendor_mk.parent / "proprietary/vendor/etc/vintf/manifest/android.hardware.drm-service.xml"
    if hashlib.sha256(fragment.read_bytes()).hexdigest() != "18afb08137f762a95e864925f6c1192910f0b4e8c40666747be04e11848bc515":
        raise ValueError("Recheck WFD-only fragment: " + str(fragment))
    if hashlib.sha256(product).hexdigest() == "8cf7fed60abb0143cc49503706f4e17ea121cd92ad7f088d6f6797ccdb3fcb84":
        product = b"".join(s for s in product.splitlines(keepends=True)
                           if s.strip() != b"android.hardware.drm-service.xml \\")
    product = restrict_product(product)

    configs = {}
    for device, name in (("sm8650-common", "init.network.rc"), ("corvette", "init.camera_process.rc")):
        path = vendor_mk.parent.parent / device / "proprietary/odm/etc/init" / name
        data = path.read_bytes()
        updated = restrict_init(name, data)
        if data != updated:
            configs[path] = updated
    uff = vendor_mk.parent / "proprietary/odm" / UFF
    data = uff.read_bytes()
    updated = fix_uff_iov(data)
    if updated != data:
        configs[uff] = updated
    cne = vendor_mk.parent / "proprietary/vendor" / CNE_XML
    data = cne.read_bytes()
    updated = restrict_cne(data)
    if updated != data:
        configs[cne] = updated
    for name in TOUCH_RC:
        path = vendor_mk.parent / "proprietary/odm/etc/init" / name
        data = path.read_bytes()
        updated = harden_touch(name, data)
        if data != updated:
            configs[path] = updated
    for partition in ("vendor", "odm"):
        path = vendor_mk.parent / "proprietary" / partition / "etc/izat.conf"
        data = path.read_bytes()
        updated = disable_xtwifi(partition, disable_xtra(data))
        if data != updated:
            configs[path] = updated

    for repo, patch in patches:
        subprocess.run(["git", "-C", repo, "apply", "--whitespace=nowarn", patch], check=True)
    for path, data in configs.items():
        path.write_bytes(data)
    if current != product:
        vendor_mk.write_bytes(product)
    for path, data in assets.items():
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    odm_rc = top / "vendor/oneplus/corvette/proprietary/odm/etc/init/hw/init.oplus.display.rc"
    if odm_rc.is_file():
        data = odm_rc.read_bytes()
        old = b"chmod 0666 /sys/kernel/oplus_display/hbm"
        new = b"chmod 0000 /sys/kernel/oplus_display/hbm"
        if old in data:
            data = data.replace(old, new)
            odm_rc.write_bytes(data)
        if old in odm_rc.read_bytes() or new not in odm_rc.read_bytes():
            raise ValueError("Check ODM HBM permissions: " + str(odm_rc))
    print("Applied project patches:", len(patches))


if __name__ == "__main__":
    apply(Path(sys.argv[1]).resolve())
