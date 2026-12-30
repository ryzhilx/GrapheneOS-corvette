"""Replay the tracked patches against clean files from a local Android checkout."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from compat import PATCHES, apply, disable_xtra, pending_patches
from checks.qualcomm import disable_xtwifi, restrict_init, restrict_product
from checks.touch import TOUCH_RC, harden_touch, verify_touch
from checks.uff import UFF, fix_uff_iov
from checks.cne import CNE_XML, restrict_cne
from release_user import verify_patch_set


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def check(top, tmp):
    verify_patch_set(PATCHES)
    with tempfile.TemporaryDirectory() as copy:
        root = shutil.copytree(PATCHES, Path(copy) / "patches")
        bpf = root / "system/bpfprogs.patch"
        data = bpf.read_bytes()
        bpf.unlink()
        for variant in (None, data + b"\n"):
            if variant is not None:
                bpf.write_bytes(variant)
            try:
                verify_patch_set(root)
            except ValueError:
                continue
            raise ValueError("Incomplete or modified release patch set accepted")
    expected = {}
    for patch in PATCHES.rglob("*.patch"):
        project = patch.relative_to(PATCHES).with_suffix("")
        source = top / project
        repo = tmp / project
        repo.mkdir(parents=True)
        git(repo, "init", "-q")
        objects = git(source, "rev-parse", "--path-format=absolute", "--git-path", "objects")
        (repo / ".git/objects/info/alternates").write_text(objects + "\n")
        git(repo, "update-ref", "HEAD", git(source, "rev-parse", "HEAD"))
        names = re.findall(r"^--- a/(.+)$", patch.read_text(), re.M)
        git(repo, "checkout", "HEAD", "--", *names)
        for name in names:
            expected[repo / name] = (source / name).read_bytes()

    # Keep generated vendor files isolated; the policy repository is read only.
    policy = Path("device/lineage/sepolicy")
    (tmp / policy).parent.mkdir(parents=True, exist_ok=True)
    (tmp / policy).symlink_to(top / policy, target_is_directory=True)
    cne = Path("vendor/oneplus/sm8650-common/proprietary/vendor") / CNE_XML
    (tmp / cne).parent.mkdir(parents=True)
    shutil.copyfile(top / cne, tmp / cne)
    expected[tmp / cne] = restrict_cne((top / cne).read_bytes())
    uff = Path("vendor/oneplus/sm8650-common/proprietary/odm") / UFF
    (tmp / uff).parent.mkdir(parents=True)
    shutil.copyfile(top / uff, tmp / uff)
    original = (tmp / uff).read_bytes()
    expected[tmp / uff] = fix_uff_iov(original)
    for data in (original, expected[tmp / uff]):
        try:
            fix_uff_iov(data[:-1] + bytes([data[-1] ^ 1]))
        except ValueError:
            pass
        else:
            raise ValueError("Unexpected UFF HAL accepted")
    touch = Path("vendor/oneplus/sm8650-common/proprietary/odm/etc/init")
    (tmp / touch).mkdir(parents=True)
    for name in TOUCH_RC:
        path = tmp / touch / name
        data = (top / touch / name).read_bytes()
        path.write_bytes(data)
        expected[path] = harden_touch(name, data)
        try:
            harden_touch(name, data + b"# local change\n")
        except ValueError:
            pass
        else:
            raise ValueError("Unexpected touch init edit accepted: " + name)
    for name in (
        "device/oneplus/sm8650-common/common.mk",
        "prebuilts/misc/protobuf_vendorcompat/Android.bp",
        "vendor/oneplus/sm8650-common/Android.bp",
        "vendor/oneplus/sm8650-common/sm8650-common-vendor.mk",
        "vendor/oneplus/sm8650-common/proprietary/odm/etc/init/init.network.rc",
        "vendor/oneplus/corvette/proprietary/odm/etc/init/init.camera_process.rc",
        "vendor/oneplus/sm8650-common/proprietary/vendor/etc/izat.conf",
        "vendor/oneplus/sm8650-common/proprietary/odm/etc/izat.conf",
        "vendor/oneplus/sm8650-common/proprietary/vendor/etc/vintf/manifest/android.hardware.drm-service.xml",
        "vendor/oneplus/corvette/proprietary/odm/etc/init/hw/init.oplus.display.rc",
    ):
        (tmp / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(top / name, tmp / name)
        if name.endswith("-vendor.mk"):
            path = tmp / name
            expected[path] = restrict_product(path.read_bytes())
        if name.endswith(("/init.network.rc", "/init.camera_process.rc")):
            path = tmp / name
            expected[path] = restrict_init(path.name, path.read_bytes())
        if name.endswith("/izat.conf"):
            path = tmp / name
            part = path.parents[1].name
            expected[path] = disable_xtwifi(part, disable_xtra(path.read_bytes()))
            data = expected[path]
            for proc in (["xtra-daemon", "xtwifi-client", "xtwifi-inet-agent"] if part == "odm" else ["xtra-daemon"]):
                prefix = f"PROCESS_NAME={proc}\nPROCESS_ARGUMENT=\nPROCESS_STATE=".encode()
                data = data.replace(prefix + b"DISABLED\n", prefix + b"ENABLED\n")
            path.write_bytes(data)
    pending = pending_patches(tmp)
    apply(tmp)
    apply(tmp)
    verify_touch(tmp / touch)
    verifier = top / "out/host/linux-x86/bin/host_init_verifier"
    if verifier.is_file():
        for name in TOUCH_RC:
            subprocess.run([verifier, tmp / touch / name], check=True)
    else:
        print("Skipping init syntax check: host_init_verifier not built yet")
    # genfs_contexts in the copied assets references types defined by the
    # hardware/oplus patch. A checkout can hide a missing policy hunk.
    memory_policy = tmp / "hardware/oplus/sepolicy/qti/vendor/hal_oplus_performance_aidl.te"
    if memory_policy not in expected:
        raise ValueError("Missing Performance policy in hardware/oplus.patch")
    contexts = tmp / "vendor/oneplus/pjx110-framework/sepolicy/vendor/genfs_contexts"
    for label in set(re.findall(r"u:object_r:(vendor_proc_corvette_\w+):s0", contexts.read_text())):
        if f"type {label}," not in memory_policy.read_text():
            raise ValueError(f"Missing Performance proc type: {label}")
    for path in (tmp / "vendor/oneplus/pjx110-framework").rglob("*"):
        if path.is_file():
            expected[path] = (top / path.relative_to(tmp)).read_bytes()
    if pending_patches(tmp):
        raise ValueError("Patch replay is not idempotent")
    for path, data in expected.items():
        if path.read_bytes() != data:
            raise ValueError("Differs from prepared checkout: " + str(path.relative_to(tmp)))
    edited = next(iter(expected))
    edited.write_bytes(b"local edit\n")
    try:
        pending_patches(tmp)
    except ValueError as exc:
        if str(edited) not in str(exc):
            raise
    else:
        raise ValueError("Local edit was accepted")
    print(f"Verified {len(pending)} projects, {len(expected)} files and local edit detection")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(sys.argv[1]).resolve(), Path(tmp))
