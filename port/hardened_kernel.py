import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from sources import HERE, ONEPLUS
import corvette_dts
import dtbo

PATCH = HERE / "grapheneos_flags.patch"
FRAGMENT = HERE / "corvette_hardened.config"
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
            k.load_config(str(FRAGMENT), replace=False)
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


def configure_console(path):
    # VA48 maps console=null to ttynull; Android checks the literal boot argument.
    config = path.read_text()
    lines = [line for line in config.splitlines() if line.startswith("CONFIG_CMDLINE=")]
    if len(lines) != 1 or not lines[0].startswith(('CONFIG_CMDLINE="console=ttynull ', 'CONFIG_CMDLINE="console=null ')):
        raise ValueError("Unexpected GKI console configuration")
    updated = lines[0].replace("console=ttynull ", "console=null ", 1)
    if updated != lines[0]:
        path.write_text(config.replace(lines[0], updated, 1))
    return updated


def build(top, dest, donor=None):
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
    corvette_dts.patch(dest, thermal_trial=True)
    kernel = dest / KERNEL
    verify_patch(kernel)
    cmdline = configure_console(kernel / "arch/arm64/configs/gki_defconfig")
    policy = top / "system/sepolicy"
    check_contract(kernel, (top / "frameworks/base" / JAVA).read_text(),
                   "\n".join(f.read_text() for d in ("private", "public") for f in (policy / d).glob("*.te")))
    board = Path("device/oneplus/sm8650-common/BoardConfigCommon.mk")
    (dest / board).parent.mkdir(parents=True)
    (dest / board).write_bytes((top / board).read_bytes())
    config = kernel / "arch/arm64/configs/vendor/oplus/pineapple_GKI.config"
    fragment = kernel / "arch/arm64/configs/corvette_va48.config"
    if fragment.read_text() != FRAGMENT.read_text():
        raise ValueError("Unexpected VA48 config")
    key = Path(os.environ.get("CORVETTE_RELEASE_KEYS",
                              Path.home() / "corvette-release-keys")) / "kernel_modules.pem"
    if not key.is_file() or key.stat().st_mode & 0o077:
        raise ValueError("Missing or insecure module key")
    key_config = f'CONFIG_MODULE_SIG_KEY="{key}"'
    with config.open("a") as f:
        f.write("\n" + fragment.read_text() + "\n" + key_config + "\n")
    env = dict(os.environ, KERNEL_JOBS="16", PYTHONDONTWRITEBYTECODE="1")
    def run(*cmd):
        subprocess.run(cmd, cwd=dest, env=env, check=True)
    out = dest / "out/sm8650"
    run("bash", HERE / "kernel.sh", dest, "config")
    lines = set((out / ".config").read_text().splitlines())
    required = {cmdline, "CONFIG_ARM64_4K_PAGES=y", "CONFIG_ARM64_VA_BITS_48=y", "CONFIG_ARM64_VA_BITS=48",
                "CONFIG_PGTABLE_LEVELS=4", "CONFIG_SECURITY_SELINUX=y", "CONFIG_AUDIT=y",
                'CONFIG_LOCALVERSION="-corvette-va48"', key_config, "CONFIG_MODULE_SIG_SHA256=y"}
    if required - lines:
        raise ValueError(required - lines)
    for target in ("Image", "modules", "dtbs"):
        run("bash", HERE / "kernel.sh", dest, target)
    run(sys.executable, "-B", HERE / "ext_modules.py", dest)
    report = out / "abi-all.json"
    run(sys.executable, "-B", HERE / "check_modules.py", dest, report)
    abi = json.loads(report.read_text())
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
    if sys.argv[1] == "build":
        if len(sys.argv) not in (4, 5):
            raise SystemExit("Use python3 -B port/hardened_kernel.py build TOP DEST [DONOR]")
        build(Path(sys.argv[2]).resolve(), Path(sys.argv[3]).resolve(),
              Path(sys.argv[4]).resolve() if len(sys.argv) == 5 else None)
    else:
        mode, first, second = sys.argv[1:]
        if mode != "test":
            raise SystemExit("Unknown mode: " + mode)
        test_sources(Path(first).resolve(), Path(second).resolve())
