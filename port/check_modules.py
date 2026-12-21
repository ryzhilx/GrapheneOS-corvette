import collections
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def names(path):
    return [s.strip() for s in path.read_text().splitlines() if s.strip().endswith(".ko")]


def check(top, report_file, internal_only):
    source = top / "kernel/oneplus/sm8650"
    out = top / "out/sm8650"
    release = (out / "include/config/kernel.release").read_text().strip()
    files = [out / path for path in names(out / "modules.order")]
    versions = [out / "Module.symvers"]
    if not internal_only:
        ext = top / "out/sm8650-modules"
        files.extend(sorted(ext.rglob("*.ko")))
        versions.extend(sorted(ext.rglob("Module.symvers")))
    by_name = collections.defaultdict(list)
    for path in files:
        by_name[path.name].append(path)
    symbols = collections.defaultdict(set)
    for path in versions:
        for line in path.read_text().splitlines():
            crc, symbol, *_ = line.split()
            symbols[symbol].add(int(crc, 16))
    result = {"release": release, "in_tree_only": internal_only, "modules": {}, "partitions": {}}
    for part in ("system_dlkm", "vendor_dlkm", "vendor_boot", "recovery"):
        expected = [n for variant in ["msm", "oplus"]
                    for f in source.glob(f"modules.{part}.list.{variant}.pineapple") for n in names(f)]
        if not expected:
            raise ValueError(part)
        missing = sorted(set(expected) - by_name.keys())
        result["partitions"][part] = {"load": expected, "missing": missing}
        print(part, len(set(expected)) - len(missing), "/", len(set(expected)))
    imported = 0
    issues = []
    for filename, candidates in sorted(by_name.items()):
        if len(candidates) != 1:
            issues.append(f"{filename}: multiple candidates {candidates}")
            continue
        path, = candidates
        info = subprocess.check_output(["/usr/sbin/modinfo", path], text=True)
        fields = dict(line.split(":", 1) for line in info.splitlines() if ":" in line)
        vermagic = fields["vermagic"].strip()
        if vermagic.split()[0] != release or "aarch64" not in vermagic:
            issues.append(f"{filename}: {vermagic}")
        version_list = subprocess.check_output(["/usr/sbin/modprobe", "--show-modversions", path], text=True)
        for item in version_list.splitlines():
            crc, symbol = item.split()
            imported += 1
            if int(crc, 16) not in symbols[symbol]:
                issues.append(f"{filename}: {symbol} {crc}")
        with path.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        result["modules"][filename] = {"sha256": digest, "vermagic": vermagic,
                                       "dependencies": fields.get("depends", "").strip()}
    if not imported or not files:
        raise ValueError("No versioned symbols found")
    result["symbol_checks"] = imported
    result["issues"] = issues
    report_file.write_text(json.dumps(result, indent=2))
    print(release, "modules:", len(files), "symbol versions:", imported, "issues:", len(issues))
    if issues:
        raise SystemExit("\n".join(issues[:12]))


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]), "--internal" in sys.argv[3:])
