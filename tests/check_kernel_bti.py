"""Compare a standalone BTI build with the current PJX110 release inputs."""
import collections
import json
from pathlib import Path
import subprocess
import sys

from elftools.elf.elffile import ELFFile


def config(top, image):
    text = subprocess.check_output(
        [sys.executable, top / "build/make/tools/extract_kernel.py", "--input", image,
         "--output-configs", "-"], text=True)
    return {line for line in text.splitlines() if line.startswith(("CONFIG_", "# CONFIG_"))}


def inspect_module(path):
    # PACIASP and PACIBSP are also valid landing pads for indirect calls.
    entries = {0xd503245f: "bti c", 0xd50324df: "bti jc",
               0xd503233f: "paciasp", 0xd503237f: "pacibsp"}
    counts = collections.Counter()
    unexpected = []
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        if elf["e_machine"] != "EM_AARCH64" or elf["e_type"] != "ET_REL":
            raise ValueError(path)
        sections = list(elf.iter_sections())
        for sym in elf.get_section_by_name(".symtab").iter_symbols():
            idx = sym["st_shndx"]
            if sym["st_info"]["type"] != "STT_FUNC" or not isinstance(idx, int):
                continue
            section = sections[idx]
            offset = sym["st_value"] - section["sh_addr"]
            if not section["sh_flags"] & 4 or not 0 <= offset <= section["sh_size"] - 4:
                raise ValueError((path, sym.name))
            stream.seek(section["sh_offset"] + offset)
            instruction = int.from_bytes(stream.read(4), "little")
            if instruction not in entries:
                unexpected.append(sym.name)
            else:
                counts[entries[instruction]] += 1
    notes = subprocess.check_output(["llvm-readelf-18", "-n", path], text=True)
    return counts, unexpected, "aarch64 feature: BTI, PAC" in notes


def ack196_config(baseline):
    """Reviewed delta from the hardened 6.1.182 image installed by 2026122804."""
    required = {f"CONFIG_{name}=y" for name in (
        "ARM64_BTI_KERNEL", "MODULE_SIG_FORCE", "RANDOMIZE_KSTACK_OFFSET_DEFAULT",
        "INIT_ON_FREE_DEFAULT_ON", "DEBUG_CREDENTIALS", "DEBUG_SG",
        "SECURITY_LOCKDOWN_LSM_EARLY", "LOCK_DOWN_KERNEL_FORCE_CONFIDENTIALITY",
        "RANDSTRUCT_FULL", "CFI_CLANG", "MODVERSIONS")}
    removed = {f"# CONFIG_{name} is not set" for name in (
        "CRYPTO_SHA3", "JOYSTICK_XPAD_FF", "JOYSTICK_XPAD_LEDS", "NTFS_FS")}
    if not (required | removed) <= baseline:
        raise ValueError("Expected the combined 6.1.182 baseline")
    return (baseline - removed) | {
        "# CONFIG_ANDROID_WRAPFD_KUNIT_TEST is not set", "# CONFIG_SM_GCC_8550 is not set",
        "CONFIG_ARM64_ERRATUM_2738461=y", "CONFIG_ARM64_ERRATUM_3821522=y",
        "CONFIG_ARM64_WORKAROUND_BROKEN_AMU_CONSTCNT=y",
        "CONFIG_ARM64_WORKAROUND_BROKEN_AMU_CORECNT=y", "CONFIG_CRYPTO_SHA3=y",
        "CONFIG_EROFS_FS_ZIP_LZMA_DEFAULT_MAX_STREAMS=16", "CONFIG_JOYSTICK_XPAD_FF=y",
        "CONFIG_JOYSTICK_XPAD_LEDS=y"}


def check(top, build, force_sig=False, memory_checks=False, lockdown=False, randstruct=False,
          ack196=False, trim196=False, sanitize196=False):
    if sanitize196 and trim196:
        raise ValueError("Use --sanitize196 alone; it already includes TRIM")
    trim196 = trim196 or sanitize196
    if trim196 and (ack196 or force_sig or memory_checks or lockdown or randstruct):
        raise ValueError("Use --trim196 alone")
    if ack196 and (force_sig or memory_checks or lockdown or randstruct):
        raise ValueError("Use --ack196 alone with the combined 6.1.182 baseline")
    memory_checks = memory_checks or lockdown or randstruct
    old = top / "vendor/oneplus/pjx110-kernel"
    out = build / "out/sm8650"
    baseline = config(top, old / "Image")
    current = config(top, out / "arch/arm64/boot/Image")
    expected = (baseline - {"# CONFIG_ARM64_BTI_KERNEL is not set"}) | {"CONFIG_ARM64_BTI_KERNEL=y"}
    if force_sig or memory_checks:
        expected -= {"# CONFIG_MODULE_SIG_FORCE is not set", "CONFIG_MODULE_SIG_PROTECT=y"}
        expected.add("CONFIG_MODULE_SIG_FORCE=y")
    if memory_checks:
        for option in ("RANDOMIZE_KSTACK_OFFSET_DEFAULT", "INIT_ON_FREE_DEFAULT_ON",
                       "DEBUG_CREDENTIALS", "DEBUG_SG"):
            expected.remove(f"# CONFIG_{option} is not set")
            expected.add(f"CONFIG_{option}=y")
    if lockdown:
        expected.remove("# CONFIG_SECURITY_LOCKDOWN_LSM is not set")
        expected.update({"CONFIG_SECURITY_LOCKDOWN_LSM=y", "CONFIG_SECURITY_LOCKDOWN_LSM_EARLY=y",
                         "# CONFIG_LOCK_DOWN_KERNEL_FORCE_NONE is not set",
                         "# CONFIG_LOCK_DOWN_KERNEL_FORCE_INTEGRITY is not set",
                         "CONFIG_LOCK_DOWN_KERNEL_FORCE_CONFIDENTIALITY=y"})
    if randstruct:
        expected.remove("CONFIG_RANDSTRUCT_NONE=y")
        expected.remove("# CONFIG_RANDSTRUCT_FULL is not set")
        expected.update({"# CONFIG_RANDSTRUCT_NONE is not set", "CONFIG_RANDSTRUCT_FULL=y",
                         "CONFIG_RANDSTRUCT=y"})
    if ack196:
        expected = ack196_config(baseline)
        if not (out / "include/config/kernel.release").read_text().startswith("6.1.196-corvette-va48-"):
            raise ValueError("Expected PJX110 Linux 6.1.196")
    if trim196:
        expected = baseline.copy()
        expected.remove("# CONFIG_TRIM_UNUSED_KSYMS is not set")
        expected.update({"CONFIG_TRIM_UNUSED_KSYMS=y", 'CONFIG_UNUSED_KSYMS_WHITELIST="corvette.ksyms"'})
        if sanitize196:
            for previous, replacement in (
                    ("ARCH_MMAP_RND_BITS=18", "ARCH_MMAP_RND_BITS=33"),
                    ("ARCH_MMAP_RND_COMPAT_BITS=11", "ARCH_MMAP_RND_COMPAT_BITS=16"),
                    ("MAGIC_SYSRQ_DEFAULT_ENABLE=0x1", "MAGIC_SYSRQ_DEFAULT_ENABLE=0x0")):
                expected.remove("CONFIG_" + previous)
                expected.add("CONFIG_" + replacement)
            expected.add("CONFIG_PAGE_SANITIZE_VERIFY=y")
        if not (out / "include/config/kernel.release").read_text().startswith("6.1.196-corvette-va48-"):
            raise ValueError("Expected PJX110 Linux 6.1.196")
    if current != expected:
        raise ValueError("Unexpected kernel config differences: " + repr(current ^ expected))
    abi = json.loads((out / "abi-all.json").read_text())
    requested = {name for part in abi["partitions"].values() for name in part["load"]}
    if abi["issues"] or requested != {p.name for p in old.rglob("*.ko")} or len(requested) != 522:
        raise ValueError("Unexpected module inventory or ABI issues")
    check_objects(build, requested)


def check_objects(build, requested):
    out = build / "out/sm8650"
    modules = [p for d in (out, build / "out/sm8650-modules") for p in d.rglob("*.ko")
               if p.name in requested]
    if len(modules) != len(requested) or {p.name for p in modules} != requested:
        raise ValueError("Duplicate or missing modules")
    totals = collections.Counter()
    issues = {}
    for path in [out / "init/main.o", *sorted(modules)]:
        counts, unexpected, marked = inspect_module(path)
        if not marked or unexpected:
            issues[path.name] = {"BTI_PAC": marked, "review": unexpected}
        totals.update(counts)
    report = {"modules": len(modules), "entries_including_init_main": totals, "issues": issues}
    (out / "bti.json").write_text(json.dumps(report, indent=2) + "\n")
    print(len(modules), "modules; landing pads:", dict(totals))
    if issues or not totals["bti c"]:
        raise ValueError(f"Review {len(issues)} objects in {out / 'bti.json'}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("top", type=Path)
    parser.add_argument("build", type=Path)
    parser.add_argument("--force-sig", action="store_true")
    parser.add_argument("--memory-checks", action="store_true", help="Includes BTI and FORCE")
    parser.add_argument("--lockdown", action="store_true", help="Early confidentiality lockdown with memory checks")
    parser.add_argument("--randstruct", action="store_true", help="Full RANDSTRUCT with memory checks")
    parser.add_argument("--ack196", action="store_true", help="Combined 6.1.182 to ACK 6.1.196")
    parser.add_argument("--trim196", action="store_true", help="Trim 2026122901 exports")
    parser.add_argument("--sanitize196", action="store_true", help="TRIM, zero verification, ASLR and SysRq")
    args = parser.parse_args()
    check(args.top.resolve(), args.build.resolve(), args.force_sig, args.memory_checks, args.lockdown,
          args.randstruct, args.ack196, args.trim196, args.sanitize196)
