"""Check the signed PJX110 vendor policy, CommonDCS implementation and APK inventory."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from check_privacy_policy import grants


LOCAL = {
    "horae", "hal_oplus_commondcs_aidl", "hal_oplus_commondcs_default",
    "hal_fingerprint_default", "hal_fingerprintpay_oplus", "hal_oplus_touch_aidl",
    "oplus_touchdaemon", "hal_camera_default", "vendor_hal_cameraMDM_default",
    "vendor_diag", "vendor_ssr_diag",
}


def check(top, tree):
    tools = top / "out/host/linux-x86/bin"
    tool = tools / "sepolicy-analyze"
    policy = tree / "ODM/etc/selinux/precompiled_sepolicy"
    domains = set(subprocess.check_output([tool, policy, "attribute", "domain"], text=True).split())
    if LOCAL - domains:
        raise ValueError(f"Missing domains: {LOCAL - domains}")
    for target, perms in (
            ("self:tcp_socket", "create connect"), ("self:udp_socket", "create connect"),
            ("self:rawip_socket", "create"), ("dnsproxyd_socket:sock_file", "write"),
            ("logdr_socket:sock_file", "write"), ("logd:unix_stream_socket", "connectto"),
            ("serialno_prop:file", "read"), ("proc_net:file", "read"),
            ("vendor_persist_file:file", "read write"),
            ("self:capability", "sys_admin sys_ptrace net_admin dac_override")):
        unexpected = LOCAL & grants(tool, policy, target, perms).keys()
        if unexpected:
            raise ValueError(f"Review {target}: {sorted(unexpected)}")
    for target, permission in (("hal_oplus_olc_aidl_service:service_manager", "add"),
                               ("vendor_file:file", "entrypoint")):
        subprocess.run([tool, policy, "neverallow", "-n",
                        f"neverallow domain {target} {permission};"], check=True)
    print(len(LOCAL), "domains checked; no OLC service registration or vendor_file entrypoint")
    for target in ("netd:binder", "hal_radio_default:binder", "hal_wifi_default:binder",
                   "vendor_hal_gnss_qti:binder"):
        clients = grants(tool, policy, target, "call")
        if LOCAL & clients.keys():
            raise ValueError(f"Review direct IPC to {target}: {LOCAL & clients.keys()}")
    sensitive = grants(tool, policy, "vendor_sysfs_soc_sensitive:file", "read")
    unexpected = (LOCAL | {"vendor_qms", "vendor_qccvendor", "vendor_qccsyshal_qti", "vendor_qwesd"}) & sensitive.keys()
    if unexpected:
        raise ValueError(f"Review SoC serial access: {unexpected}")
    for target in ("proc_security:file", "usermodehelper:file"):
        if set(grants(tool, policy, target, "write")) != {"init"}:
            raise ValueError("Review sysctl writers: " + target)
    print("Checked direct Binder clients, SoC serial readers and sysctl writers")
    with tempfile.TemporaryDirectory() as work:
        contexts, cases = Path(work) / "contexts", Path(work) / "cases"
        files = sorted(tree.glob("*/etc/selinux/*_file_contexts"))
        if {p.parents[2].name for p in files} != {"SYSTEM", "SYSTEM_EXT", "PRODUCT", "VENDOR", "ODM"}:
            raise ValueError("Missing partition file contexts")
        contexts.write_bytes(b"\n".join(f.read_bytes() for f in files))
        cases.write_text("/vendor/bin/diag-router vendor_file\n/system_ext/bin/horae horae_exec\n"
                         "/vendor/bin/hw/vendor.oplus.hardware.commondcs-service hal_oplus_commondcs_aidl_exec\n")
        result = subprocess.run([tools / "checkfc", "-t", contexts, cases], capture_output=True)
        # checkfc returns 2 for unrelated rules without test cases, 1 for a mismatch.
        if result.returncode and not (result.returncode == 2 and
                                      b"No test entries were found for the contexts above" in result.stderr):
            raise ValueError(result.stderr[:300])
    print("Verified labels for diag-router, Horae and CommonDCS")
    source = top / "hardware/oplus/aidl/commondcs/CommonDcsAidlHalService.cpp"
    service = tree / "VENDOR/bin/hw/vendor.oplus.hardware.commondcs-service"
    for path, digest in (
            (source, "6134e62964ab972fbc10da0ab2e6ee2e56f8d7ea3030b5cd23334a3e35437c54"),
            (service, "9ca182b2640b997a9513035ffc69c738819a61cf8ca079baaf7afe24772b5bc9")):
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Review CommonDCS: " + str(path))
    for path in ("VENDOR/bin/diag_mdlog", "VENDOR/bin/mstatdaemon", "SYSTEM/bin/mm_events"):
        if (tree / path).exists() or (tree / path).is_symlink():
            raise ValueError("Review diagnostic executable: " + path)
    count = 0
    for partition in ("SYSTEM", "SYSTEM_EXT", "PRODUCT", "VENDOR", "ODM"):
        for apk in (tree / partition).rglob("*.apk"):
            package = subprocess.check_output([tools / "aapt2", "dump", "packagename", apk], text=True).strip()
            if not package or re.search(r"mstatssystemservice|perfdump|logkit|commondcs|securityevent|\.olc\b",
                                        package, re.I):
                raise ValueError("Review APK: " + str(apk))
            count += 1
    if not count:
        raise ValueError("Missing APKs")
    print("CommonDCS and diagnostic executables checked;", count, "APK package names inspected")


if __name__ == "__main__":
    top = Path(sys.argv[1]).resolve()
    check(top, Path(sys.argv[2]) if len(sys.argv) > 2 else top / ".repo/pjx110-release-user-signed")
