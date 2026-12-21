import collections
import hashlib
import io
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
import tarfile
from sources import ONEPLUS


def identifiers(data, include_cvp=False):
    magic, size, pos, strings = struct.unpack_from(">4I", data)
    if magic != 0xd00dfeed or size > len(data):
        raise ValueError("Invalid FDT header")
    depth = 0
    nodes = []
    result = {}
    while pos < size:
        token, = struct.unpack_from(">I", data, pos)
        pos += 4
        if token == 1:
            depth += 1
            end = data.index(0, pos)
            nodes.append(data[pos:end])
            pos = (end + 4) & ~3
        elif token == 2:
            depth -= 1
            nodes.pop()
        elif token == 3:
            length, name = struct.unpack_from(">II", data, pos)
            pos += 8
            start = strings + name
            key = data[start:data.index(0, start)].decode()
            raw = data[pos:pos + length]
            pos = (pos + length + 3) & ~3
            if depth == 1 and key in ("oplus,project-id", "qcom,msm-id", "oplus,hw-id", "qcom,board-id"):
                result[key] = list(struct.unpack(f">{length // 4}I", raw))
            if depth == 1 and key == "model":
                result[key] = raw.rstrip(b"\0").decode()
            if include_cvp and nodes[-1] == b"qcom,cvp@ab00000" and key == "qcom,allowed-clock-rates":
                result["cvp_rates"] = list(struct.unpack(f">{length // 4}I", raw))
        elif token == 9 and depth == 0:
            return result
        elif token != 4:
            raise ValueError("Malformed FDT")
    raise ValueError("Truncated FDT")


def build(root, cpp):
    out = root / "out/board"
    out.mkdir(parents=True, exist_ok=True)
    for name, tree, dest in [("sm8650-devicetrees", "HEAD", out),
                             ("sm8650", "HEAD:include/dt-bindings", out / "include/dt-bindings")]:
        cmd = ["git", "-C", root / "git" / (name + ".git")]
        rev = subprocess.check_output(cmd + ["rev-parse", "HEAD"]).decode().strip()
        if rev != ONEPLUS["kernel/oneplus/" + name]:
            raise ValueError(rev)
        raw = subprocess.check_output(cmd + ["archive", tree])
        with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
            archive.extractall(dest, members=[m for m in archive if m.isfile()], filter="data")
    (out / "include/dt-bindings/input/linux-event-codes.h").write_bytes(
        subprocess.check_output(cmd + ["show", "HEAD:include/uapi/linux/input-event-codes.h"]))
    subprocess.run([cpp, "-nostdinc", "-Iinclude", "-undef", "-D__DTS__", "-x", "assembler-with-cpp",
                    "oplus/corvette-23814-pineapple-overlay.dts", "-o", "corvette.dts"], cwd=out, check=True)
    dtbo = out / "corvette-23814.dtbo"
    with (out / "dtc.log").open("wb") as log:
        subprocess.run([root / "sdk/ucrt64/bin/dtc.exe", "-@", "-I", "dts", "-O", "dtb",
                        "-o", dtbo, "corvette.dts"], cwd=out, stderr=log, check=True)
    compiled = identifiers(dtbo.read_bytes())
    image = (root / "donor/images/dtbo.img").read_bytes()
    magic, size, header, stride, count, off, _, version = struct.unpack_from(">8I", image)
    if (magic, header, stride, count, version) != (0xd7b7ab1e, 32, 32, 4, 0) or size > len(image):
        raise ValueError("Invalid stock DTBO table")
    stock = []
    for index in range(count):
        length, start = struct.unpack_from(">II", image, off + index * stride)
        tree = identifiers(image[start:start + length])
        for key in ["model", "oplus,project-id", "qcom,board-id"]:
            if compiled[key] != tree[key]:
                raise ValueError(key)
        stock.append(tree)
    if compiled["oplus,project-id"] != [23814] or set(compiled["oplus,hw-id"]) != set().union(
            *(x["oplus,hw-id"] for x in stock)):
        raise ValueError("PJX110 board mismatch")
    def socs(tree):
        ids = tree["qcom,msm-id"]
        return set(zip(ids[::2], ids[1::2]))
    unmatched = sorted(set().union(*map(socs, stock)) - socs(compiled))
    warnings = collections.Counter(re.findall(r"Warning \(([^)]+)\)", (out / "dtc.log").read_text()))
    report = {"compiled": compiled, "stock": stock, "unmatched_stock_soc_pairs": unmatched,
              "warnings": warnings, "flashable": False, "sha256": hashlib.sha256(dtbo.read_bytes()).hexdigest()}
    (out / "report.json").write_text(json.dumps(report, indent=2))
    print("Unmerged DTBO:", dtbo.stat().st_size, "bytes; project 23814; hardware IDs", compiled["oplus,hw-id"])
    print("Unmatched stock SoC pairs:", unmatched, "DTC warnings:", sum(warnings.values()))


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
