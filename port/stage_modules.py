import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def modname(name):
    return name.removesuffix(".ko").replace("-", "_")


def stage(top, reports):
    abi = json.loads((reports / "abi-all.json").read_text())
    release = abi["release"]
    if abi["in_tree_only"] or abi["issues"] or any(v["missing"] for v in abi["partitions"].values()):
        raise ValueError("Incomplete module verification")
    modules = abi["modules"]
    lookup = {modname(k): k for k in modules}
    if len(lookup) != len(modules):
        raise ValueError("Ambiguous module name")
    deps = {k: [lookup[modname(q)] for q in v["dependencies"].split(",") if q]
            for k, v in modules.items()}

    def closure(load):
        selected = set()
        queue = list(load)
        while queue:
            name = queue.pop()
            if name not in selected:
                selected.add(name)
                queue.extend(deps[name])
        return selected

    load = {p: v["load"] for p, v in abi["partitions"].items()}
    requested = set().union(*load.values())
    if closure(requested) != requested:
        raise ValueError("Missing driver in the full load lists")
    needed = {p: closure(names) for p, names in load.items()}
    ramdisk = needed["vendor_boot"] | needed["recovery"]
    physical = {"vendor_ramdisk": ramdisk, "system_dlkm": needed["system_dlkm"],
                "vendor_dlkm": set(load["vendor_dlkm"])}
    by_name = {}
    for folder in ("sm8650", "sm8650-modules"):
        for path in (top / "out" / folder).rglob("*.ko"):
            if path.name in requested:
                if path.name in by_name:
                    raise ValueError(path.name)
                by_name[path.name] = path
    stage = Path(tempfile.mkdtemp(prefix="modules.", dir=top / "out"))
    print("Staging:", stage)
    all_files = stage / "selected"
    all_files.mkdir()
    for name in sorted(requested):
        source = by_name[name]
        with source.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != modules[name]["sha256"]:
                raise ValueError(source)
        subprocess.run(["llvm-strip-18", "--strip-debug", "-o", all_files / name, source], check=True)
    for group, files in physical.items():
        dest = stage / group
        dest.mkdir()
        for name in sorted(files):
            (dest / name).hardlink_to(all_files / name)
        key = "vendor_boot" if group == "vendor_ramdisk" else group
        (dest / "modules.load").write_text("\n".join(load[key]) + "\n")
        if group == "vendor_ramdisk":
            (dest / "modules.load.recovery").write_text("\n".join(load["recovery"]) + "\n")
    for label, files in (("ramdisk", ramdisk), ("all", requested)):
        base = stage / ("depmod-" + label)
        tree = base / "lib/modules" / release
        tree.mkdir(parents=True)
        for name in sorted(files):
            (tree / name).hardlink_to(all_files / name)
        for meta in ["modules.builtin", "modules.builtin.modinfo"]:
            (tree / meta).write_bytes((top / "out/sm8650" / meta).read_bytes())
        (tree / "modules.order").write_text("\n".join(sorted(files)) + "\n")
        result = subprocess.run(["/usr/sbin/depmod", "-b", base, "-e", "-F",
                                 top / "out/sm8650/System.map", release], check=True,
                                capture_output=True, text=True)
        (base / "depmod.log").write_text(result.stderr)
        if result.stderr:
            raise ValueError(result.stderr[:900])
        mapping = dict(l.split(":", 1) for l in (tree / "modules.dep").read_text().splitlines())
        if mapping.keys() != files:
            raise ValueError("Incorrect depmod file set")
        if "qmi_helpers.ko" not in mapping["oplus_network_oem_qmi.ko"].split():
            raise ValueError("Missing QMI dependency")
        print(label, "depmod OK:", len(mapping), "modules; QMI dependency resolved")
    info = {"stage": str(stage), "release": release, "unsigned": True, "flashable": False,
            "unique_requested": len(requested), "excluded": sorted(modules.keys() - requested),
            "packaged": {k: len(v) for k, v in physical.items()},
            "early_dependencies": sorted(needed["vendor_boot"] - set(load["vendor_boot"]))}
    (reports / "modules-stage.json").write_text(json.dumps(info, indent=2))
    print(info)


if __name__ == "__main__":
    stage(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
