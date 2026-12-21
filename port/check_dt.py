import hashlib
import json
import struct
from pathlib import Path
import subprocess
import sys
from board import identifiers


def pairs(info):
    a = info["qcom,msm-id"]
    return set(zip(a[::2], a[1::2]))


def check(stage, stock):
    base = {}
    tool = stage.parent.parent / "host/libufdt/ufdt_apply_overlay"
    for path in (stage / "merged").glob("pineapple*.dtb"):
        for pair in pairs(identifiers(path.read_bytes())):
            if pair in base:
                raise ValueError(f"Duplicate base for {pair}")
            base[pair] = path
    matching = []
    missing = []
    overlays = {f: identifiers(f.read_bytes()) for f in (stage / "merged").glob("corvette*.dtbo")}
    for i, original in enumerate(stock):
        for pair in sorted(pairs(original)):
            found = [f for f, dt in overlays.items() if pair in pairs(dt)
                     and all(sorted(dt[key]) == sorted(original[key]) for key in
                             ("oplus,project-id", "qcom,board-id", "oplus,hw-id"))]
            if not found or pair not in base:
                missing.append({"stock_index": i, "soc": pair})
                continue
            if len(found) != 1:
                raise ValueError(f"Ambiguous match {found}")
            output = stage / f"applied-{i}-{pair[0]}.dtb"
            subprocess.run([tool, base[pair], found[0], output], check=True, stdout=subprocess.PIPE)
            data = output.read_bytes()
            rates = identifiers(data, include_cvp=True).get("cvp_rates")
            if not rates or rates != original["cvp_rates"]:
                raise ValueError((pair, rates, original["cvp_rates"]))
            matching.append({"stock_index": i, "soc": pair, "base": base[pair].name,
                             "cvp_rates": rates,
                             "overlay": found[0].name, "applied_sha256": hashlib.sha256(data).hexdigest()})
    print("Successful libufdt applications:", len(matching), "unmatched:", len(missing))
    print("Stock slots in DT table covered:", sorted({v["stock_index"] for v in matching}))
    print("Unmatched IDs:", sorted({v["soc"] for v in missing}))
    print("CVP clock rates matched:", sorted({tuple(v["cvp_rates"]) for v in matching}))
    if not matching:
        raise ValueError("No matching trees")
    result = {"source": str(stage), "tested": matching, "missing": missing, "flashable": False}
    if not missing:
        ordered = []
        for i in range(len(stock)):
            name, = {v["overlay"] for v in matching if v["stock_index"] == i}
            ordered.append(stage / "merged" / name)
        if len(set(ordered)) != 4 or len(overlays) != 4:
            raise ValueError("Expected exactly four board overlays")
        temp = stage / "dtbo.unsigned.bin"
        packer = stage.parent.parent / "host/libufdt/utils/src/mkdtboimg.py"
        subprocess.run([sys.executable, packer, "create", temp, "--page_size=4096", "--version=0",
                        *ordered], check=True)
        table = temp.read_bytes()
        size = 160 + sum(p.stat().st_size for p in ordered)
        if struct.unpack_from(">8I", table) != (0xd7b7ab1e, size, 32, 32, 4, 32, 4096, 0):
            raise ValueError("DTBO header")
        if len(table) != (size + 4095) // 4096 * 4096 or any(table[size:]):
            raise ValueError("Invalid DTBO page padding")
        next_start = 160
        for i, original in enumerate(ordered):
            length, start, *extra = struct.unpack_from(">8I", table, 32 + 32 * i)
            if start != next_start or any(extra) or table[start:start + length] != original.read_bytes():
                raise ValueError(f"DTBO entry {i}")
            next_start += length
        result["unsigned_table"] = {"bytes": len(table), "sha256": hashlib.sha256(table).hexdigest()}
        print("Unsigned DTBO table, four entries verified:", result["unsigned_table"])
    return result


if __name__ == "__main__":
    stage, reports = map(Path, sys.argv[1:])
    img = (reports.parent / "donor/images/dtbo.img").read_bytes()
    expected = json.loads((reports.parent / "donor/pjx110.json").read_text())["images"]["dtbo.img"]
    if hashlib.sha256(img).hexdigest() != expected:
        raise ValueError("Wrong dtbo.img")
    stock = []
    for i in range(4):
        length, start = struct.unpack_from(">II", img, 32 + 32 * i)
        stock.append(identifiers(img[start:start + length], include_cvp=True))
    result = check(stage.resolve(), stock)
    if "unsigned_table" in result:
        (reports / "dtbo.unsigned.bin").write_bytes((stage / "dtbo.unsigned.bin").read_bytes())
    (reports / "linux-dt.json").write_text(json.dumps(result, indent=2))
