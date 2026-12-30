"""Estimate trimming and optionally verify the linked PJX110 kernel exports."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def imports(folder, expected):
    modules = sorted(folder.rglob("*.ko"))
    if len(modules) != expected or len({p.name for p in modules}) != expected:
        raise ValueError(f"Review module inventory in {folder}")
    output = subprocess.check_output(
        ["llvm-nm-18", "--undefined-only", "-A", *modules], text=True)
    names = {line.split()[-1] for line in output.splitlines() if line.strip()}
    if not names or names & {"__symbol_get", "kallsyms_lookup_name"}:
        raise ValueError("Review missing or dynamic imports")
    return names


def exports(out):
    rows = (out / "Module.symvers").read_text().splitlines()
    table = {row.split()[1] for row in rows if row.split()[2] == "vmlinux"}
    symbols = subprocess.check_output(["llvm-nm-18", out / "vmlinux"], text=True)
    linked = set(re.findall(r"^\S+\s+\S\s+__ksymtab_(\S+)$", symbols, re.M))
    if linked != table:
        raise ValueError(f"{out}: Module.symvers differs from linked exports by {len(linked ^ table)}")
    return linked


def check(build, reference, trimmed=None):
    out = build / "out/sm8650"
    config = (out / ".config").read_text().splitlines()
    if not {"# CONFIG_TRIM_UNUSED_KSYMS is not set", "CONFIG_MODVERSIONS=y"} <= set(config):
        raise ValueError("Use an untrimmed MODVERSIONS build")
    core = exports(out)
    header = reference / "out/sm8650/include/generated/gki_module_unprotected.h"
    allowed = set(re.findall(r'^\s*"([^"]+)"', header.read_text(), re.M))
    if len(allowed) != 8910 or "module_layout" not in core:
        raise ValueError("Review GKI reference or vmlinux exports")
    internal = imports(out, 375) & core
    external = imports(build / "out/sm8650-modules", 155) & core
    automatic = internal | {"module_layout"}
    extra = external - automatic
    if extra - allowed:
        raise ValueError(f"Review external imports outside GKI list: {sorted(extra - allowed)}")

    # Exercise the actual whitelist parser without writing to either build.
    # This models the in-tree .usyms union, not the recursive compiler passes.
    generator = build / "kernel/oneplus/sm8650/scripts/gen_autoksyms.sh"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "include/config").mkdir(parents=True)
        (root / "include/config/auto.conf").write_text(
            "CONFIG_MODVERSIONS=y\nCONFIG_UNUSED_KSYMS_WHITELIST=keep\n")
        (root / "modules.order").write_text("internal.ko\n")
        (root / "internal.usyms").write_text("\n".join(sorted(internal)) + "\n")
        (root / "keep").write_text("\n".join(sorted(allowed & core)) + "\n")
        subprocess.run(["sh", generator, "--modorder", "autoksyms.h"], cwd=root, check=True)
        generated = set(re.findall(r"^#define __KSYM_(\S+) 1$",
                                   (root / "autoksyms.h").read_text(), re.M))
    if generated != automatic | (allowed & core) or not external <= generated:
        raise ValueError("Unexpected autoksyms coverage")
    print("vmlinux:", len(core), "in-tree imports:", len(internal),
          "external imports:", len(external), "external only:", len(extra))
    print("Estimated removable exports: direct imports only:", len(core - automatic - external),
          "preserving GKI list:", len(core - generated))
    if trimmed:
        actual = exports(trimmed / "out/sm8650")
        print("Actual vmlinux exports:", len(actual), "removed:", len(core - actual))
        if actual != generated:
            raise ValueError(f"Missing: {sorted(generated - actual)[:20]}, "
                             f"extra: {sorted(actual - generated)[:20]}")
    return allowed & core


if __name__ == "__main__":
    check(*(Path(arg).resolve() for arg in sys.argv[1:]))
