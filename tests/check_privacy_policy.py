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


def check_qwes(tool, policy):
    domain = "vendor_qwesd"
    network = subprocess.check_output([tool, policy, "attribute", "netdomain"], text=True).split()
    if domain in network:
        raise ValueError("QWES still has netdomain")
    for obj, perms in (
        ("self:rawip_socket", "create connect"), ("self:icmp_socket", "create connect"),
        ("dnsproxyd_socket:sock_file", "write"), ("fwmarkd_socket:sock_file", "write"),
    ):
        if domain in grants(tool, policy, obj, perms):
            raise ValueError("Unexpected QWES access: " + obj)
    for obj, perms in (
        ("self:qipcrtr_socket", "create connect"),
        ("vendor_ssgtzd_socket:sock_file", "write"),
        ("vendor_ssgtzd:unix_stream_socket", "connectto"),
    ):
        if not set(perms.split()) <= grants(tool, policy, obj, perms).get(domain, set()):
            raise ValueError("Missing QWES IPC permission: " + obj)
    print("QWES: no netdomain, raw IP, ICMP, DNS proxy or fwmarkd; QRTR and ssgtzd IPC retained")


def check_qms(tool, policy):
    domain = "vendor_qms"
    workers = {f"vendor_qms_{n}" for n in range(3)}
    domains = set(subprocess.check_output([tool, policy, "attribute", "domain"], text=True).split())
    if not workers <= domains:
        raise ValueError(f"Missing QMS domains: {workers - domains}")
    for obj, perms in (
        ("self:tcp_socket", "create connect"), ("self:udp_socket", "create connect"),
        ("self:rawip_socket", "create"), ("self:icmp_socket", "create"),
        ("vendor_qms:tcp_socket", "read write connect"), ("vendor_qms:udp_socket", "read write connect"),
        ("dnsproxyd_socket:sock_file", "write"), ("fwmarkd_socket:sock_file", "write"),
    ):
        allowed = workers & grants(tool, policy, obj, perms).keys()
        if allowed:
            raise ValueError(f"Review QMS worker access: {obj} {allowed}")
    if set(grants(tool, policy, "vendor_qms_prop:property_service", "set")) != {"init"}:
        raise ValueError("Review QMS property writers")
    for kind in ("tcp_socket", "udp_socket"):
        if domain in grants(tool, policy, "vendor_qms_app:" + kind, "connect getopt read write"):
            raise ValueError("QMS can access companion " + kind)
    for obj, perms in (
        ("vendor_hal_qms_service:service_manager", "add"),
        ("self:qipcrtr_socket", "create connect"),
        ("self:netlink_generic_socket", "create connect"),
        ("self:netlink_route_socket", "create bind nlmsg_read nlmsg_readpriv"),
        ("hal_wifi_supplicant_default:unix_dgram_socket", "sendto"),
        ("hal_wifi_hostapd_default:unix_dgram_socket", "sendto"),
    ):
        if not set(perms.split()) <= grants(tool, policy, obj, perms).get(domain, set()):
            raise ValueError("Missing QMS permission: " + obj)
    clients = grants(tool, policy, "vendor_qms:binder", "call")
    required = {"rild", "hal_wifi_hostapd_default", "hal_wifi_supplicant_default", "hal_bluetooth_default"}
    if required - clients.keys():
        raise ValueError(f"Missing QMS Binder clients: {required - clients.keys()}")
    print("QMS: worker network restrictions checked; companion sockets restricted; radio and Wi-Fi IPC retained")


def check_connectivity(tool, policy):
    writers = grants(tool, policy, "vendor_mwqem_prop:property_service", "set")
    if set(writers) != {"init"}:
        raise ValueError(f"Review MWQEM property writers: {set(writers)}")
    dpm = {"vendor_dpmd", "vendor_dpmd_vndr"}
    for kind in ("dir", "file", "lnk_file"):
        access = grants(tool, policy, "untrusted_app_all:" + kind, "read")
        if dpm & access.keys():
            raise ValueError(f"DPM can read untrusted app {kind}: {dpm & access.keys()}")
    for target, clients in (
        ("vendor_cnd", {"vendor_dpmd_vndr", "hal_wifi_supplicant_default",
                        "hal_wifi_hostapd_default", "vendor_ims_service"}),
        ("vendor_dpmd_vndr", {"vendor_cnd", "vendor_hal_dpmQmiMgr"}),
        ("vendor_hal_dpmQmiMgr", dpm),
    ):
        missing = clients - grants(tool, policy, target + ":binder", "call").keys()
        if missing:
            raise ValueError(f"Missing Binder clients for {target}: {missing}")
    print("DPM: no direct read grants to untrusted_app_all; CND, IMS, Wi-Fi and QMI Binder grants retained")


def check(top, policy=None):
    tool = top / "out/host/linux-x86/bin/sepolicy-analyze"
    tree = top / ".repo/pjx110-release-user-signed"
    standalone = policy is not None
    if not standalone:
        policy = tree / "ODM/etc/selinux/precompiled_sepolicy"
    print("Policy:", policy)
    permissive = subprocess.check_output([tool, policy, "permissive"], text=True).strip()
    if permissive:
        raise ValueError("Permissive domains: " + permissive)
    print("No permissive domains")
    tcp = grants(tool, policy, "self:tcp_socket", "create connect")
    udp = grants(tool, policy, "self:udp_socket", "create connect")
    domains = set(subprocess.check_output([tool, policy, "attribute", "domain"], text=True).split())
    local = {"oplus_touchdaemon", "hal_oplus_touch_aidl", "hal_oplus_commondcs_aidl",
             "hal_oplus_osense_aidl", "hal_oplus_performance_aidl", "hal_oplus_commcenter_aidl",
             "vendor_qccvendor", "vendor_qccsyshal_qti", "vendor_qwesd"}
    connectivity = {"vendor_cnd", "vendor_dpmd_vndr", "vendor_dpmd", "vendor_hal_dpmQmiMgr"}
    for name in sorted(local | connectivity | {"vendor_qms",
                                "vendor_location_xtra_daemon", "vendor_location_lowi_server"}):
        if name not in domains:
            raise ValueError("Missing domain: " + name)
        print(name, "TCP:", ",".join(sorted(tcp.get(name, []))) or "-",
              "UDP:", ",".join(sorted(udp.get(name, []))) or "-")
    if local & (tcp.keys() | udp.keys()):
        raise ValueError(f"Review direct socket permissions: {local & (tcp.keys() | udp.keys())}")
    check_qwes(tool, policy)
    check_qms(tool, policy)
    check_connectivity(tool, policy)
    loaders = grants(tool, policy, "self:capability", "sys_module").keys()
    if "vendor_qti_init_shell" in loaders or not {"vendor_modprobe", "modprobe", "hal_wifi_default"} <= loaders:
        raise ValueError("Review module loading permissions")
    if set(grants(tool, policy, "self:bpf", "prog_load")) != {"bpfloader"}:
        raise ValueError("Unexpected BPF program loader")
    writers = grants(tool, policy, "vendor_sysfs_qdss_dev:file", "write")
    if set(writers) - {"ueventd", "vendor_init"}:
        raise ValueError("Unexpected QDSS writer")
    for target, perms in (("debugfs:filesystem", "mount"), ("debugfs:file", "read write"),
                          ("device:chr_file", "open read write"),
                          ("vendor_qdss_device:chr_file", "open read write"),
                          ("vendor_diag_device:chr_file", "open read write")):
        subprocess.run([tool, policy, "neverallow", "-n",
                        f"neverallow domain {target} {{ {perms} }};"], check=True)
    print("Module and BPF loaders, debugfs, DIAG and QDSS permissions checked")
    for obj, allowed in (
        ("oplus_touchdaemon_device:chr_file", {"oplus_touchdaemon", "hal_oplus_touch_aidl"}),
        ("vendor_persist_oplus_touch_file:file",
         {"oplus_touchdaemon", "hal_oplus_touch_aidl", "vendor_init", "init"}),
    ):
        access = grants(tool, policy, obj, "open read write")
        print(obj, ":", ", ".join(sorted(access)))
        if access.keys() - allowed:
            raise ValueError(f"Review extra access to {obj}: {access.keys() - allowed}")
    readers = grants(tool, policy, "logdr_socket:sock_file", "write")
    streams = grants(tool, policy, "logd:unix_stream_socket", "connectto")
    for domain in sorted(connectivity | {"vendor_qccvendor", "vendor_qccsyshal_qti",
                                         "vendor_qms", "vendor_qwesd"}):
        print(domain, "logdr:", domain in readers, "logd stream:", domain in streams)
        if domain in readers:
            raise ValueError(f"Unexpected log reader access: {domain}")
    if standalone:
        return
    for rc in sorted((tree / "ODM/etc/init").glob("*[tT]ouch*.rc")):
        count = len(re.findall(r"^\s*chmod\s+0?777\s+", rc.read_text(), re.M))
        if count:
            print(f"REVIEW {rc.name}: {count} chmod 0777 directives")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else None)
