"""Compare vendor module symbols with the GKI rules from the baseline kernel."""
from pathlib import Path
import re
import subprocess
import sys

from elftools.elf.elffile import ELFFile


def symbols(path, exports):
    if exports:
        # modprobe --show-exports fails for modules with no export section.
        with path.open("rb") as stream:
            if not any(s.name in ("__ksymtab", "__ksymtab_gpl") and s["sh_size"]
                       for s in ELFFile(stream).iter_sections()):
                return set()
    cmd = (["/usr/sbin/modprobe", "--show-exports"] if exports else
           ["llvm-nm-18", "--undefined-only", "-j"])
    data = subprocess.check_output([*cmd, path], text=True)
    return {line.split()[-1] for line in data.splitlines() if line.strip()}


def check(reference, inputs):
    out = reference / "out/sm8650"
    if "CONFIG_MODULE_SIG_PROTECT=y" not in (out / ".config").read_text().splitlines():
        raise ValueError("Provide the original SIG_PROTECT build as reference")

    check_headers(out / "include/generated", inputs)


def check_headers(headers, inputs):
    def read_list(name):
        header = headers / f"gki_module_{name}.h"
        result = set(re.findall(r'^\s*"([^"]+)"', header.read_text(), re.M))
        if not result:
            raise ValueError(header)
        return result

    protected = read_list("protected_exports")
    allowed = read_list("unprotected")
    gki = list((inputs / "system_dlkm").glob("*.ko"))
    vendor = {}
    for folder in ("vendor_ramdisk", "vendor_dlkm"):
        for path in (inputs / folder).glob("*.ko"):
            first = vendor.setdefault(path.name, path)
            if first != path and first.read_bytes() != path.read_bytes():
                raise ValueError("Inconsistent vendor copies: " + path.name)
    if len(gki) != 60 or len(vendor) != 462 or vendor.keys() & {p.name for p in gki}:
        raise ValueError("Unexpected module inventory")
    # In main.c resolve_symbol() only restricts exports with a signed module
    # owner. Built-in vmlinux symbols have no module owner.
    gki_exports = set().union(*(symbols(path, True) for path in gki))
    if not gki_exports:
        raise ValueError("Missing GKI exports")
    problems = []
    imports = exports = gki_imports = 0
    for name, path in sorted(vendor.items()):
        used, provided = symbols(path, False), symbols(path, True)
        imports += len(used)
        exports += len(provided)
        gki_imports += len(used & gki_exports)
        forbidden = (used & gki_exports) - allowed
        conflicts = provided & (protected | gki_exports)
        if forbidden or conflicts:
            problems.append((name, sorted(forbidden), sorted(conflicts)))
    print("GKI lists:", len(allowed), "allowed,", len(protected), "protected; GKI exports:", len(gki_exports))
    print("Vendor modules:", len(vendor), "imports:", imports, "from GKI:", gki_imports,
          "exports:", exports, "conflicts:", len(problems))
    if problems or not imports or not exports:
        raise ValueError(problems[:10])


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
