import hashlib
import json
from pathlib import Path
import subprocess
import sys


def verify(output, report):
    root = output / "target/product/corvette"
    analyzer = output / "host/linux-x86/bin/sepolicy-analyze"
    policies = {}
    for path in ["odm/etc/selinux/precompiled_sepolicy", "recovery/root/sepolicy"]:
        policy = root / path
        domains = subprocess.check_output([analyzer, policy, "permissive"], text=True).split()
        if set(domains) - {"su"}:
            raise ValueError(f"{path}: unexpected permissive domains {domains}")
        policies[path] = {"permissive": domains, "sha256": hashlib.sha256(policy.read_bytes()).hexdigest()}
        print(path, "permissive domains:", domains)
    contexts = (output / "soong/.intermediates/system/sepolicy/contexts/vendor_hwservice_contexts"
                / "android_common/corvette/vendor_hwservice_contexts").read_text()
    ims = "com.qualcomm.qti.imscmservice::IImsCmService"
    entries = [line.split() for line in contexts.splitlines() if line.strip().startswith(ims)]
    if entries != [[ims, "u:object_r:vendor_hal_imsrcsd_hwservice:s0"]]:
        raise ValueError(f"Check IMS label: {entries}")
    report.write_text(json.dumps({"variant": "userdebug", "policies": policies, "ims": entries[0],
                                  "flashable": False}, indent=2))


if __name__ == "__main__":
    verify(*(Path(p).resolve() for p in sys.argv[1:]))
