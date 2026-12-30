"""Audit debug module users and DT bindings against the complete signed input set."""
from collections import defaultdict
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

from elftools.elf.elffile import ELFFile
from board import identifiers
from checks.check_dt import pairs
from release_user import EXCLUDED_MODULES


# Some vendor drivers have an of_match_table without MODULE_DEVICE_TABLE.
COMPATIBLE = {
    "debugcc_cliffs": "qcom,cliffs-debugcc",
    "debugcc_volcano": "qcom,volcano-debugcc",
    "debugcc_pineapple": "qcom,pineapple-debugcc",
    "coresight_dummy": "qcom,coresight-dummy",
    "coresight_hwevent": "qcom,coresight-hwevent",
}


def inventory(root):
    modules = {}
    users = defaultdict(set)
    for path in root.rglob("*.ko"):
        with path.open("rb") as stream:
            data = ELFFile(stream).get_section_by_name(".modinfo").data()
        info = defaultdict(list)
        for item in data.split(b"\0"):
            if b"=" in item:
                key, value = item.decode().split("=", 1)
                info[key].append(value)
        name, = info["name"]
        if name in modules and modules[name] != info:
            raise ValueError(f"Inconsistent copies of {name}")
        modules[name] = info
        for value in info.get("depends", []) + info.get("softdep", []):
            for dep in re.split(r"[\s,]+", value):
                if dep and not dep.endswith(":"):
                    users[dep.replace("-", "_")].add(name)
    if len(modules) != 522:
        raise ValueError("Use the complete 522-module input set")
    return modules, users


def trees(root, tmp):
    table = (root / "dtbo.bin").read_bytes()
    if struct.unpack_from(">I", table)[0] != 0xd7b7ab1e or struct.unpack_from(">I", table, 16)[0] != 4:
        raise ValueError("Unexpected DTBO table")
    bases = {p: pairs(identifiers(p.read_bytes())) for p in (root / "dtb").glob("*.dtb")}
    if len(bases) != 4:
        raise ValueError("Expected four base trees")
    overlay, merged = tmp / "overlay.dtbo", tmp / "merged.dtb"
    for index in range(4):
        length, start = struct.unpack_from(">II", table, 32 + 32 * index)
        data = table[start:start + length]
        overlay.write_bytes(data)
        for soc in pairs(identifiers(data)):
            base, = [p for p, ids in bases.items() if soc in ids]
            subprocess.run(["fdtoverlay", "-i", base, "-o", merged, overlay], check=True)
            yield merged.read_bytes()


def check_dma(tree):
    text = subprocess.check_output(["dtc", "-qqq", "-I", "dtb", "-O", "dts"], input=tree).decode()
    nodes, exceptions = [], {}
    for line in text.splitlines():
        item = line.strip()
        if item.endswith(" {"):
            nodes.append(item[:-2])
        elif item == "};":
            nodes.pop()
        elif item.startswith("qcom,iommu-dma = ") and item.endswith(('"bypass";', '"disabled";')):
            exceptions["/".join(nodes[1:])] = item.split('"')[1]
    # KGSL, GMU and USB audio manage their own domains. The ETR is a separate exception.
    expected = {"soc/tmc@10048000": "bypass", "soc/qcom,gmu@3d69000": "disabled",
                "soc/usb_audio_qmi_dev": "disabled"}
    for context in ("gfx3d_secure", "gfx3d_lpac", "gfx3d_user"):
        expected["soc/qcom,kgsl-iommu@3da0000/" + context] = "disabled"
    if exceptions != expected:
        raise ValueError(f"Review Qualcomm DMA modes: {exceptions}")


def audit(root, tmp):
    modules, users = inventory(root)
    boards = list(trees(root, tmp))
    if len(boards) != 8:
        raise ValueError("Incomplete DT coverage")
    for board in boards:
        check_dma(board)
    print("Reviewed DMA exceptions match on all eight boards")
    excluded = {Path(p).stem.replace("-", "_") for p in EXCLUDED_MODULES}
    for name in excluded:
        if name not in modules or users[name]:
            raise ValueError(f"Review excluded driver {name}: users={users[name]}")
    for name in sorted(modules):
        if not re.search(r"debug|^coresight|^stm_|^usb_f_qdss|^iommu_logger", name):
            continue
        aliases = {a.partition("C")[2].removesuffix("C*") for a in modules[name]["alias"]
                   if a.startswith("of:") and "C" in a}
        if name in COMPATIBLE:
            aliases.add(COMPATIBLE[name])
        # Count disabled nodes too. No alias is inconclusive, never proof of absence.
        matches = sum(any(a.encode() + b"\0" in b for a in aliases) for b in boards)
        if name in COMPATIBLE and name in excluded and matches:
            raise ValueError("Excluded driver has board bindings: " + name)
        print(name, "users:", ",".join(sorted(users[name])) or "-",
              "DT:", f"{matches}/8" if aliases else "unknown", sorted(aliases))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        audit(Path(sys.argv[1]), Path(work))
