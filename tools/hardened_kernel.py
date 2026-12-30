import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from sources import HERE, ONEPLUS
import dtbo

PATCH = HERE.parent / "tests/kernel/grapheneos_flags.patch"
FRAGMENT = "arch/arm64/configs/corvette_va48.config"
KERNEL = "kernel/oneplus/sm8650"
JAVA = "core/java/com/android/internal/os/SELinuxFlags.java"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def verify_patch(kernel):
    data = PATCH.read_bytes().replace(b"\r\n", b"\n")
    if hashlib.sha256(data).hexdigest() != "0f940a850307ecd19b76248e3f6f31f48beeba1ecaf01d5c07745efa37528ed4":
        raise ValueError("Unexpected kernel patch")
    subprocess.run(["git", "-c", "core.autocrlf=false", "apply", "--reverse", "--check", "-"],
                   input=data, cwd=kernel, check=True)
    for old, new, name in re.findall(rb"index (\w+)\.\.(\w+) \d+\n--- a/(\S+)", data):
        blob = (kernel / name.decode()).read_bytes()
        if hashlib.sha1(b"blob %d\0" % len(blob) + blob).hexdigest().encode() != new:
            raise ValueError(name)


def check_contract(kernel, java, policy):
    sel = kernel / "security/selinux"
    header = (sel / "include/objsec.h").read_text(encoding="utf8")
    flags = dict(re.findall(r"^#define TSEC_FLAG_(\w+) \(1 << (\d+)\)$", header, re.M))
    expected = dict(re.findall(r"public static final long (\w+) = \(1 << (\d+)\);", java))
    if "public static final long DENY_EXECMEM = 1;" in java:
        expected["DENY_EXECMEM"] = "0"
    if flags != expected or set(flags.values()) != set(map(str, range(11))):
        raise ValueError((flags, expected))
    if "/proc/self/attr/grapheneos_flags" not in java:
        raise ValueError("Unexpected framework proc path")
    types = re.findall(r"^\s*RESOLVE_TYPE\((\w+)\);", (sel / "selinuxfs.c").read_text(), re.M)
    declared = set(re.findall(r"^type\s+(\w+)[,;]", policy, re.M))
    if len(types) != 9 or set(types) - declared:
        raise ValueError(("Missing SELinux types", set(types) - declared))
    for domain in ("zygote", "zygote_next", "webview_zygote"):
        if f"allow {domain} self:process setcurrent;" not in policy:
            raise ValueError("Check setcurrent policy: " + domain)
    print("Framework bits:", len(flags), "SELinux source types:", len(types))


def test_va(repo, tmp):
    import kconfiglib
    source = git(repo, "show", "HEAD:arch/arm64/Kconfig").decode()
    choices = source[source.index('choice\n\tprompt "Page size"'):
                     source.index('choice\n\tprompt "Physical address space size"')]
    levels = source[source.index("config PGTABLE_LEVELS\n"):source.index("config ARCH_SUPPORTS_UPROBES\n")]
    path = tmp / "Kconfig"
    path.write_text(choices + levels, encoding="utf8")
    k = kconfiglib.Kconfig(str(path), warn=False)
    names = ("ARM64_4K_PAGES", "ARM64_VA_BITS_39", "ARM64_VA_BITS_48", "ARM64_VA_BITS", "PGTABLE_LEVELS")
    for config in ("gki_defconfig", "vendor/pineapple_GKI.config", "vendor/oplus/pineapple_GKI.config"):
        part = tmp / "part"
        part.write_bytes(git(repo, "show", "HEAD:arch/arm64/configs/" + config))
        k.load_config(str(part), replace=False)
    for expected in (("y", "y", "n", "39", "3"), ("y", "n", "y", "48", "4")):
        if expected[3] == "48":
            part.write_bytes(git(repo, "show", "HEAD:" + FRAGMENT))
            k.load_config(str(part), replace=False)
        actual = tuple(k.syms[name].str_value for name in names)
        if actual != expected:
            raise ValueError((actual, expected))
        print("4 KiB: VA bits", actual[3], "page table levels", actual[4])


def test_sources(mirrors, policy_repo):
    repo = mirrors / "sm8650.git"
    if git(repo, "rev-parse", "HEAD").decode().strip() != ONEPLUS[KERNEL]:
        raise ValueError("Unexpected kernel base")
    with tempfile.TemporaryDirectory() as tmp:
        kernel = Path(tmp)
        for name in re.findall(r"^--- a/(\S+)", PATCH.read_text(), re.M):
            target = kernel / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(git(repo, "show", "HEAD:" + name))
        verify_patch(kernel)
        policy = git(policy_repo, "grep", "-h", "-E", "^(type |allow .* self:process setcurrent;)",
                     "2026121600", "--", "private", "public")
        check_contract(kernel, git(mirrors / "frameworks-base.git", "show", "HEAD:" + JAVA).decode(),
                       policy.decode())
        test_va(repo, kernel)


def check_console(path):
    # VA48 maps console=null to ttynull; Android checks the literal boot argument.
    config = path.read_text()
    lines = [line for line in config.splitlines() if line.startswith("CONFIG_CMDLINE=")]
    if len(lines) != 1 or not lines[0].startswith('CONFIG_CMDLINE="console=null '):
        raise ValueError("Unexpected GKI console configuration")
    return lines[0]


MEMORY_CHECKS = (
    "CONFIG_RANDOMIZE_KSTACK_OFFSET_DEFAULT=y",
    "CONFIG_INIT_ON_FREE_DEFAULT_ON=y",
    "CONFIG_DEBUG_CREDENTIALS=y",
    "CONFIG_DEBUG_SG=y",
)


LOCKDOWN = (
    "CONFIG_SECURITY_LOCKDOWN_LSM=y",
    "CONFIG_SECURITY_LOCKDOWN_LSM_EARLY=y",
    "CONFIG_LOCK_DOWN_KERNEL_FORCE_CONFIDENTIALITY=y",
)


def prepare_randstruct(kernel):
    # Clang randomizes structs made up entirely of function pointers.
    modules = kernel.with_name("sm8650-modules")
    git(modules, "apply", "--whitespace=error", PATCH.with_name("randstruct-modules.patch"))


def verify_randstruct(out, abi):
    seed = out / "scripts/basic/randstruct.seed"
    if seed.stat().st_mode & 0o077:
        raise ValueError("Insecure RANDSTRUCT seed permissions")
    raw = seed.read_bytes().strip()
    if not re.fullmatch(rb"[0-9a-f]{64}", raw):
        raise ValueError("Invalid RANDSTRUCT seed")
    tag = "RANDSTRUCT_" + hashlib.sha256(raw).hexdigest()
    if tag.encode() not in (out / "arch/arm64/boot/Image").read_bytes():
        raise ValueError("Kernel RANDSTRUCT tag mismatch")
    for name, info in abi["modules"].items():
        if not info["vermagic"].endswith(tag):
            raise ValueError("Module RANDSTRUCT tag mismatch: " + name)
    print("Verified RANDSTRUCT tag for kernel and", len(abi["modules"]), "modules")


def build(top, dest, donor=None, *, bti=False, force_sig=False, memory_checks=False,
          lockdown=False, randstruct=False, ack_patch=None, keep=None, sanitize_patch=None):
    if sanitize_patch and not keep:
        raise ValueError("Page verification experiment requires the TRIM baseline")
    if keep is not None and not (keep and ack_patch and lockdown and randstruct):
        raise ValueError("TRIM requires the full ACK configuration and a symbol list")
    if (lockdown or randstruct) and not memory_checks:
        raise ValueError("Experiment requires the memory checks baseline")
    if memory_checks and not (bti and force_sig):
        raise ValueError("Memory checks require the BTI + FORCE experiment")
    if sys.platform != "linux" or os.geteuid() == 0 or dest.is_relative_to(top):
        raise ValueError("Use a new independent native Linux directory as builder")
    donor = Path(donor or Path(os.environ.get("CORVETTE_WORK", Path.home() / "corvette-work")) / "donor").resolve()
    if not (donor / "images/dtbo.img").is_file() or not (donor / "pjx110.json").is_file():
        raise ValueError("Missing donor images/dtbo.img or pjx110.json: " + str(donor))
    if dest.exists():
        if not dest.is_dir() or any(dest.iterdir()):
            raise ValueError("Use a new empty native Linux directory as builder")
    else:
        dest.mkdir()
    for repo in (KERNEL, KERNEL + "-modules", KERNEL + "-devicetrees"):
        target = dest / repo
        target.parent.mkdir(parents=True, exist_ok=True)
        git(top / repo, "clone", "--no-checkout", "--depth=3", (top / repo).as_uri(), str(target))
        git(target, "checkout", "--detach", ONEPLUS[repo])
    kernel = dest / KERNEL
    verify_patch(kernel)
    if randstruct:
        prepare_randstruct(kernel)
    if ack_patch:
        if hashlib.sha256(ack_patch.read_bytes()).hexdigest() != \
                "4710d441b0bbae95e96b90471f6ec0a31e3cc4d113e7d6b0b973078cee987e15":
            raise ValueError("Expected PJX110 ACK 6.1.196 r2 with RichTap")
        git(kernel, "apply", "--index", "--whitespace=nowarn", ack_patch)
        if git(kernel, "write-tree").strip() != b"7c615e2e47a04fc407ea2bb216135a6f3e929e29":
            raise ValueError("Unexpected ACK tree")
        git(dest / (KERNEL + "-modules"), "apply", "--whitespace=error",
            PATCH.with_name("ack196-tdls.patch"))
    if sanitize_patch:
        # GrapheneOS/kernel_common-6.1 f0ba9cdb4b184d4be28cc85544500767d6a371b3
        data = sanitize_patch.read_bytes()
        if hashlib.sha256(data).hexdigest() != \
                "bb31e0bad7d95e092d8d34a70b34a7a71b7cc4f97381f398157982ea4359be83":
            raise ValueError("Unexpected GrapheneOS page sanitization patch")
        subprocess.run(["git", "apply", "--index", "--whitespace=error", "-"],
                       input=data, cwd=kernel, check=True)
    cmdline = check_console(kernel / "arch/arm64/configs/gki_defconfig")
    policy = top / "system/sepolicy"
    check_contract(kernel, (top / "frameworks/base" / JAVA).read_text(),
                   "\n".join(f.read_text() for d in ("private", "public") for f in (policy / d).glob("*.te")))
    board = Path("device/oneplus/sm8650-common/BoardConfigCommon.mk")
    (dest / board).parent.mkdir(parents=True)
    (dest / board).write_bytes((top / board).read_bytes())
    config = kernel / "arch/arm64/configs/vendor/oplus/pineapple_GKI.config"
    fragment = kernel / FRAGMENT
    if fragment.read_bytes() != git(kernel, "show", "HEAD:" + FRAGMENT):
        raise ValueError("Unexpected VA48 config")
    key = Path(os.environ.get("CORVETTE_RELEASE_KEYS",
                              Path.home() / "corvette-release-keys")) / "kernel_modules.pem"
    if not key.is_file() or key.stat().st_mode & 0o077:
        raise ValueError("Missing or insecure module key")
    key_config = f'CONFIG_MODULE_SIG_KEY="{key}"'
    with config.open("a") as f:
        f.write("\n" + fragment.read_text() + "\n" + key_config + "\n")
        if bti:
            f.write("CONFIG_ARM64_BTI_KERNEL=y\n")
        if force_sig:
            f.write("CONFIG_MODULE_SIG_FORCE=y\n")
        if memory_checks:
            f.write("\n".join(MEMORY_CHECKS) + "\n")
        if lockdown:
            f.write("\n".join(LOCKDOWN) + "\n")
        if randstruct:
            f.write("CONFIG_RANDSTRUCT_FULL=y\n")
        if keep:
            (kernel / "corvette.ksyms").write_text("\n".join(sorted(keep)) + "\n")
            f.write('CONFIG_TRIM_UNUSED_KSYMS=y\nCONFIG_UNUSED_KSYMS_WHITELIST="corvette.ksyms"\n')
        if sanitize_patch:
            f.write("CONFIG_PAGE_SANITIZE_VERIFY=y\nCONFIG_ARCH_MMAP_RND_BITS=33\n"
                    "CONFIG_ARCH_MMAP_RND_COMPAT_BITS=16\nCONFIG_MAGIC_SYSRQ_DEFAULT_ENABLE=0x0\n")
    env = dict(os.environ, KERNEL_JOBS=os.environ.get("KERNEL_JOBS", "16"),
               PYTHONDONTWRITEBYTECODE="1")
    def run(*cmd):
        subprocess.run(cmd, cwd=dest, env=env, check=True)
    out = dest / "out/sm8650"
    run("bash", HERE.parent / "scripts/kernel.sh", dest, "config")
    lines = set((out / ".config").read_text().splitlines())
    required = {cmdline, "CONFIG_ARM64_4K_PAGES=y", "CONFIG_ARM64_VA_BITS_48=y", "CONFIG_ARM64_VA_BITS=48",
                "CONFIG_PGTABLE_LEVELS=4", "CONFIG_SECURITY_SELINUX=y", "CONFIG_AUDIT=y",
                'CONFIG_LOCALVERSION="-corvette-va48"', key_config, "CONFIG_MODULE_SIG_SHA256=y"}
    if bti:
        required.update({"CONFIG_ARM64_BTI=y", "CONFIG_ARM64_BTI_KERNEL=y",
                         "CONFIG_ARM64_PTR_AUTH_KERNEL=y", "CONFIG_SHADOW_CALL_STACK=y",
                         "CONFIG_CFI_CLANG=y", "# CONFIG_CFI_PERMISSIVE is not set"})
    if force_sig:
        required.update({"CONFIG_MODULE_SIG_FORCE=y", "CONFIG_MODULE_SIG=y",
                         "CONFIG_SYSTEM_TRUSTED_KEYRING=y", 'CONFIG_SYSTEM_TRUSTED_KEYS=""'})
        if "CONFIG_MODULE_SIG_PROTECT=y" in lines:
            raise ValueError("GKI symbol protection conflicts with signature enforcement")
    if memory_checks:
        required.update(MEMORY_CHECKS)
        required.update({"CONFIG_RANDOMIZE_KSTACK_OFFSET=y", "CONFIG_INIT_ON_ALLOC_DEFAULT_ON=y"})
    if lockdown:
        required.update(LOCKDOWN)
    if randstruct:
        required.update({"CONFIG_CC_HAS_RANDSTRUCT=y", "CONFIG_RANDSTRUCT_FULL=y",
                         "CONFIG_RANDSTRUCT=y", "CONFIG_MODVERSIONS=y"})
    if keep:
        required.update({"CONFIG_TRIM_UNUSED_KSYMS=y", 'CONFIG_UNUSED_KSYMS_WHITELIST="corvette.ksyms"'})
    elif lockdown and randstruct:
        required.add("# CONFIG_TRIM_UNUSED_KSYMS is not set")
    if sanitize_patch:
        required.update({"CONFIG_PAGE_SANITIZE_VERIFY=y", "CONFIG_INIT_ON_FREE_DEFAULT_ON=y",
                         "CONFIG_ARCH_MMAP_RND_BITS=33", "CONFIG_ARCH_MMAP_RND_COMPAT_BITS=16",
                         "CONFIG_MAGIC_SYSRQ_DEFAULT_ENABLE=0x0", "# CONFIG_PAGE_POISONING is not set"})
    if required - lines:
        raise ValueError(required - lines)
    finish_build(dest, donor, run, randstruct)


def finish_build(dest, donor, run, randstruct):
    out = dest / "out/sm8650"
    for target in ("Image", "modules", "dtbs"):
        run("bash", HERE.parent / "scripts/kernel.sh", dest, target)
    run(sys.executable, "-B", HERE / "ext_modules.py", dest)
    report = out / "abi-all.json"
    run(sys.executable, "-B", HERE / "checks/check_modules.py", dest, report)
    abi = json.loads(report.read_text())
    if randstruct:
        verify_randstruct(out, abi)
    if any(p["missing"] for p in abi["partitions"].values()) or "-corvette-va48" not in abi["release"]:
        raise ValueError("Incomplete or mismatched kernel modules")
    if b"grapheneos_flags\0" not in (out / "arch/arm64/boot/Image").read_bytes():
        raise ValueError("Missing proc attribute in Image")
    dtbo.build(dest, donor)
    reports = dest / "reports/kernel"
    reports.mkdir(parents=True, exist_ok=True)
    for name, source in (("Image", out / "arch/arm64/boot/Image"), (".config", out / ".config"),
                         ("abi-all.json", out / "abi-all.json")):
        link = reports / name
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(source)
    print("Standalone kernel verified:", abi["release"], report)


if __name__ == "__main__":
    checks = ("build-bti-checks", "build-lockdown", "build-randstruct", "build-combined")
    modes = ("build", "build-bti", "build-bti-sig", *checks)
    if sys.argv[1] in modes:
        if len(sys.argv) not in (4, 5):
            raise SystemExit("Use python3 -B tools/hardened_kernel.py " + "|".join(modes) + " TOP DEST [DONOR]")
        mode = sys.argv[1]
        randstruct = mode in ("build-randstruct", "build-combined")
        if randstruct:
            os.umask(0o077)
        build(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve(),
              Path(sys.argv[4]).resolve() if len(sys.argv) == 5 else None,
              bti=mode != "build", force_sig=mode == "build-bti-sig" or mode in checks,
              memory_checks=mode in checks, lockdown=mode in ("build-lockdown", "build-combined"),
              randstruct=randstruct)
    else:
        mode, first, second = sys.argv[1:]
        if mode != "test":
            raise SystemExit("Unknown mode: " + mode)
        test_sources(Path(first).resolve(), Path(second).resolve())
