import json
import os
from pathlib import Path
import re
import subprocess
import sys


def build(top, start=0):
    kernel = top / "kernel/oneplus/sm8650"
    out = top / "out/sm8650"
    if not (out / "Module.symvers").is_file() or not (out / "modules.order").is_file():
        raise ValueError("Build in-tree modules first")
    board = (top / "device/oneplus/sm8650-common/BoardConfigCommon.mk").read_text()
    items = re.findall(r"^TARGET_KERNEL_EXT_MODULES [:+]= (.+)$", board.replace("\\\n", " "), re.M)
    tasks = " ".join(items).split()
    if len(tasks) != 48 or not 0 <= start < len(tasks):
        raise ValueError((len(tasks), start))
    logs = top / "out/ext-logs"
    logs.mkdir(exist_ok=True)
    env = dict(os.environ, PATH="/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
               ARCH="arm64", LLVM=os.environ.get("LLVM", "-18"), CROSS_COMPILE="aarch64-linux-gnu-",
               TARGET_BOARD_PLATFORM="pineapple", KBUILD_BUILD_USER="builder", KBUILD_BUILD_HOST="corvette")
    for i, task in enumerate(tasks):
        if i < start:
            continue
        path, _, kind = task.partition(":")
        rel = "../sm8650-modules/" + path
        cmd = ["make", "-j" + os.environ.get("KERNEL_JOBS", str(len(os.sched_getaffinity(0)))), "M=" + rel, "O=" + str(out),
               "CONFIG_OPLUS_DEVICE_DTBS=y", "CONFIG_CORVETTE_DTB=y"]
        if kind == "kbuild":
            work = kernel
        else:
            work = kernel / rel
            cmd += ["KERNEL_SRC=" + str(kernel), "OUT_DIR=" + str(out)]
        log = logs / f"{i:02}.log"
        with log.open("wb") as stream:
            status = subprocess.run(cmd, cwd=work, env=env, stdout=stream, stderr=subprocess.STDOUT)
        if status.returncode:
            print(log.read_text(errors="replace")[-2400:])
            raise SystemExit(f"Failure at index {i}: {path}")
        print(i, "OK", path, flush=True)


def inventory(top):
    kernel = top / "kernel/oneplus/sm8650"
    out = top / "out"
    built = {ko.name for group in ("sm8650", "sm8650-modules") for ko in (out / group).rglob("*.ko")}
    print("Distinct module filenames:", len(built))
    results = {}
    for part in ("system_dlkm", "vendor_dlkm", "vendor_boot", "recovery"):
        expected = {line.strip() for f in kernel.glob(f"modules.{part}.list.*.pineapple")
                    for line in f.read_text().splitlines() if line.strip().endswith(".ko")}
        if not expected:
            raise ValueError(part)
        results[part] = {"expected": len(expected), "missing": sorted(expected - built)}
        print(part, len(expected & built), "/", len(expected))
    (out / "modules.json").write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    if sys.argv[2:] != ["--inventory"]:
        build(root, int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    inventory(root)
