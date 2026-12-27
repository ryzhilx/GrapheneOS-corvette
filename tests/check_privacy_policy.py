"""Inspect SELinux grants in the signed PJX110 policy without editing or rebuilding it."""
from pathlib import Path
import re
import subprocess
import sys


def grants(tool, policy, target, permissions):
    # Query an artificial negative assertion. Only explicit violations mean "allowed".
    rule = f"neverallow domain {target} {{ {permissions} }};"
    result = subprocess.run([tool, policy, "neverallow", "-n", rule],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    rows = re.findall(r"neverallow violated by allow (\w+) (\w+):\w+ \{ ([^}]+) \};", result.stdout)
    if not rows or result.returncode == 0:
        raise ValueError(f"Unexpected sepolicy-analyze output for {target}: {result.stdout[:300]}")
    found = {}
    for domain, obj, perms in rows:
        if target.startswith("self:") and domain != obj:
            raise ValueError(f"Unexpected target: {domain} {obj}")
        found.setdefault(domain, set()).update(perms.split())
    return found


def check(top):
    tool = top / "out/host/linux-x86/bin/sepolicy-analyze"
    tree = top / ".repo/pjx110-release-user-signed"
    policy = tree / "ODM/etc/selinux/precompiled_sepolicy"
    permissive = subprocess.check_output([tool, policy, "permissive"], text=True).strip()
    if permissive:
        raise ValueError("Permissive domains: " + permissive)
    print("No permissive domains in signed policy")
    tcp = grants(tool, policy, "self:tcp_socket", "create connect")
    udp = grants(tool, policy, "self:udp_socket", "create connect")
    domains = set(subprocess.check_output([tool, policy, "attribute", "domain"], text=True).split())
    local = {"oplus_touchdaemon", "hal_oplus_touch_aidl", "hal_oplus_commondcs_aidl",
             "hal_oplus_osense_aidl", "hal_oplus_performance_aidl", "hal_oplus_commcenter_aidl",
             "vendor_qccvendor", "vendor_qccsyshal_qti"}
    for name in sorted(local | {"vendor_qms", "vendor_cnd", "vendor_dpmd_vndr", "vendor_qwesd",
                                "vendor_location_xtra_daemon", "vendor_location_lowi_server"}):
        if name not in domains:
            raise ValueError("Missing domain: " + name)
        print(name, "TCP:", ",".join(sorted(tcp.get(name, []))) or "-",
              "UDP:", ",".join(sorted(udp.get(name, []))) or "-")
    if local & (tcp.keys() | udp.keys()):
        raise ValueError("Review new direct socket permissions for local services")
    for obj, allowed in (
        ("oplus_touchdaemon_device:chr_file", {"oplus_touchdaemon", "hal_oplus_touch_aidl"}),
        ("vendor_persist_oplus_touch_file:file",
         {"oplus_touchdaemon", "hal_oplus_touch_aidl", "vendor_init", "init"}),
    ):
        access = grants(tool, policy, obj, "open read write")
        print(obj, ":", ", ".join(sorted(access)))
        if access.keys() - allowed:
            raise ValueError(f"Review extra access to {obj}: {access.keys() - allowed}")
    for rc in sorted((tree / "ODM/etc/init").glob("*[tT]ouch*.rc")):
        count = len(re.findall(r"^\s*chmod\s+0?777\s+", rc.read_text(), re.M))
        if count:
            print(f"REVIEW {rc.name}: {count} chmod 0777 directives")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
