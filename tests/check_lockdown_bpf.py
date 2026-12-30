"""List direct calls affected by Linux 6.1 lockdown in PJX110 target-files."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zipfile

from elftools.elf.elffile import ELFFile


# include/uapi/linux/bpf.h, kernel/trace/bpf_trace.c and kernel/bpf/helpers.c.
# ARM64 also enables ARCH_HAS_NON_OVERLAPPING_ADDRESS_SPACE.
READ = {4, 45, 113, 115}
WRITE = {36}


def calls(path):
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        if elf["e_machine"] != "EM_BPF" or not elf.little_endian:
            raise ValueError(path)
        for section in elf.iter_sections():
            if not section["sh_flags"] & 4:
                continue
            # BPF_CALL with src_reg == 0; exclude pseudo-calls to subprograms.
            ids = {imm for op, regs, _, imm in struct.iter_unpack("<BBhi", section.data())
                   if op == 0x85 and regs == 0}
            if ids & (READ | WRITE):
                yield section.name, ids & (READ | WRITE)


def check(top, tree):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with zipfile.ZipFile(tree / "SYSTEM/apex/com.android.tethering.apex") as apex:
            image = apex.extract("apex_payload.img", tmp)
        subprocess.run([top / "out/host/linux-x86/bin/debugfs_static", "-R",
                        "rdump /etc/bpf .", image], cwd=root, check=True)
        errors = []
        for label, folder, ext, count in (
                ("tethering", root / "bpf", "*.o", 10),
                ("vendor", tree / "VENDOR/etc/bpf", "*.o", 1),
                ("system", tree / "SYSTEM/etc/bpf", "*.bpf", 16)):
            files = sorted(folder.rglob(ext))
            if len(files) != count:
                raise ValueError(f"Review {label} inventory: expected {count}, found {len(files)}")
            affected = set()
            for path in files:
                for section, ids in calls(path):
                    affected.add(path)
                    print(label, path.name, section, sorted(ids))
                    if label != "system" or ids & WRITE:
                        errors.append((path.name, section))
            print(label, "objects requiring review:", len(affected), "/", count)
        if errors:
            raise ValueError(f"Review network, vendor or write helpers: {errors}")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
