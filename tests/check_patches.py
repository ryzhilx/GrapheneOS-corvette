"""Replay the tracked patches against clean files from a local Android checkout."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from compat import PATCHES, apply, disable_xtra, pending_patches


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def check(top, tmp):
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
    for name in (
        "device/oneplus/sm8650-common/common.mk",
        "prebuilts/misc/protobuf_vendorcompat/Android.bp",
        "vendor/oneplus/sm8650-common/Android.bp",
        "vendor/oneplus/sm8650-common/sm8650-common-vendor.mk",
        "vendor/oneplus/sm8650-common/proprietary/vendor/etc/izat.conf",
        "vendor/oneplus/sm8650-common/proprietary/odm/etc/izat.conf",
        "vendor/oneplus/sm8650-common/proprietary/vendor/etc/vintf/manifest/android.hardware.drm-service.xml",
        "vendor/oneplus/corvette/proprietary/odm/etc/init/hw/init.oplus.display.rc",
    ):
        (tmp / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(top / name, tmp / name)
        if name.endswith("/izat.conf"):
            path = tmp / name
            expected[path] = disable_xtra(path.read_bytes())
            path.write_bytes(expected[path].replace(
                b"PROCESS_NAME=xtra-daemon\nPROCESS_ARGUMENT=\nPROCESS_STATE=DISABLED\n",
                b"PROCESS_NAME=xtra-daemon\nPROCESS_ARGUMENT=\nPROCESS_STATE=ENABLED\n"))
    pending = pending_patches(tmp)
    apply(tmp)
    apply(tmp)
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
