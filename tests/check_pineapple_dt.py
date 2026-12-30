"""Rebuild experimental PJX110 trees in a temporary directory, never stage them.

python3 -B tests/check_pineapple_dt.py BUILD_DIR
Requires the original kernel build, merged trees and reports/linux-dt.json.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile


def run(*args, **kwargs):
    return subprocess.check_output(args, **kwargs)


def canonical(path):
    return run("dtc", "-qqq", "-s", "-I", "dtb", "-O", "dts", path)


def change(data, flags, disable_test):
    for token in flags:
        part = b" " + token + b" "
        if data.count(part) != 1:
            raise ValueError(f"Unexpected bootargs: {token}")
        data = data.replace(part, b" ")
    if disable_test:
        marker = b'compatible = "qcom,iommu-debug-test";'
        if data.count(marker) != 1:
            raise ValueError("Unexpected IOMMU test node")
        data = data.replace(marker, marker + b'\n\t\tstatus = "disabled";')
    return data


def check(build, tmp, destination=None):
    report = json.loads((build / "reports/linux-dt.json").read_text())
    stage = Path(report["source"]).resolve()
    if stage.parent != build / "out" or report["missing"] or len(report["tested"]) != 8:
        raise ValueError("Expected complete PJX110 DT report for this build")
    src = build / "kernel/oneplus/sm8650-devicetrees"
    if run("git", "-C", src, "rev-parse", "HEAD").strip() != b"5b46918fdc287f2df0f3b2a0c7f5486186a0d004":
        raise ValueError("Unexpected Device Tree revision")
    qcom = shutil.copytree(src / "qcom", tmp / "qcom")
    base = shutil.copytree(stage / "base", tmp / "base")
    tech = shutil.copytree(stage / "tech", tmp / "tech")
    include = build / "kernel/oneplus/sm8650/scripts/dtc/include-prefixes"
    dtc = build / "out/sm8650/scripts/dtc/dtc"
    env = dict(os.environ, PATH=f"{build}/host/dtc:{build}/host/libufdt:/usr/bin:/bin")
    merger = Path(__file__).resolve().parents[1] / "tools/merge_dtbs.py"
    inputs = build / "stage/vendor/oneplus/pjx110-kernel"
    table = (inputs / "dtbo.bin").read_bytes()
    if hashlib.sha256(table).hexdigest() != report["unsigned_table"]["sha256"]:
        raise ValueError("DTBO mismatch")
    switches = (b"kpti=0", b"kasan=off")
    variants = [("baseline", (), False), ("kpti", switches[:1], False),
                ("kasan", switches[1:], False), ("iommu", (), True), ("combined", switches, True)]
    reference = {}
    for variant, flags, disable_test in variants:
        for name, args, test in (("pineapple.dtsi", flags, False),
                                 ("msm-arm-smmu-pineapple.dtsi", (), disable_test)):
            data = (src / "qcom" / name).read_bytes()
            (qcom / name).write_bytes(change(data, args, test))
        for path in sorted(base.glob("pineapple*.dtb")):
            text = run("clang-18", "-E", "-nostdinc", "-I", include, "-undef", "-D__DTS__",
                       "-x", "assembler-with-cpp", qcom / path.with_suffix(".dts").name)
            run(dtc, "-qqq", "-@", "-b", "0", "-i", qcom, "-i", include, "-o", path, input=text)
            if variant == "baseline" and path.read_bytes() != (stage / "base" / path.name).read_bytes():
                raise ValueError("Base DTB not reproduced: " + path.name)
        out = tmp / variant
        out.mkdir()
        run(sys.executable, "-B", merger, "--base", base, "--techpack", tech, "--out", out,
            env=env, cwd=tmp, stderr=subprocess.STDOUT)
        for i, row in enumerate(report["tested"]):
            dtb = out / row["base"]
            n, offset = struct.unpack_from(">II", table, 32 + 32 * row["stock_index"])
            overlay, = (p for p in out.glob("corvette*.dtbo") if p.read_bytes() == table[offset:offset+n])
            applied = tmp / f"{variant}-{i}.dtb"
            run(build / "host/libufdt/ufdt_apply_overlay", dtb, overlay, applied)
            if variant == "baseline":
                if dtb.read_bytes() != (inputs / "dtb" / dtb.name).read_bytes():
                    raise ValueError("Merged DTB mismatch")
                if hashlib.sha256(applied.read_bytes()).hexdigest() != row["applied_sha256"]:
                    raise ValueError("Original overlay result mismatch")
                reference[i] = applied
            else:
                # Independently edit the original flattened tree, then compare all nodes.
                expected = tmp / "expected.dtb"
                shutil.copyfile(reference[i], expected)
                if flags:
                    old = run("fdtget", expected, "/chosen", "bootargs").rstrip(b"\n")
                    run("fdtput", "-t", "s", expected, "/chosen", "bootargs", change(old, flags, False))
                if disable_test:
                    run("fdtput", "-t", "s", expected, "/soc/iommu_test_device", "status", "disabled")
                if canonical(applied) != canonical(expected):
                    raise ValueError(f"Unexpected tree difference: {variant} {i}")
        print(f"{variant}: verified 8/8 combinations", flush=True)
    if destination:
        manifest = json.loads((build / "reports/kernel/android-inputs.json").read_text())["files"]
        def hashes(root):
            return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                    for p in root.rglob("*") if p.is_file()}

        if len(manifest) != 783 or hashes(inputs) != manifest:
            raise ValueError("Kernel inputs changed")
        candidate = shutil.copytree(inputs, tmp / "candidate")
        changed = set()
        for row in report["tested"]:
            name = row["base"]
            if Path(name).name != name or not name.endswith(".dtb"):
                raise ValueError(name)
            shutil.copyfile(tmp / "combined" / name, candidate / "dtb" / name)
            changed.add("dtb/" + name)
        actual = hashes(candidate)
        if len(changed) != 4 or actual.keys() != manifest.keys() or {
                k for k in actual if manifest[k] != actual[k]} != changed:
            raise ValueError("Unexpected candidate changes")
        destination.mkdir()
        saved = shutil.copytree(candidate, destination / "pjx110-kernel")
        if hashes(saved) != actual:
            raise ValueError("Copy mismatch")
        (destination / "experiment.json").write_text(json.dumps({
            "flashable": False, "removed_bootargs": [s.decode() for s in switches],
            "disabled_node": "/soc/iommu_test_device", "changed": sorted(changed),
            "files": actual}, indent=2, sort_keys=True) + "\n")
        print("Saved isolated candidate:", sorted(changed))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--save", type=Path, help="New directory for the combined experiment")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        check(args.build.resolve(), Path(work), args.save)
