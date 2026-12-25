from pathlib import Path
import shutil
import subprocess
import tempfile

from checks.check_boot import digest

CONFIG = "META/system_dlkm_filesystem_config.txt"
VA48_CONFIG = {
    "CONFIG_ARM64_4K_PAGES=y",
    "CONFIG_ARM64_VA_BITS=48",
    "CONFIG_PGTABLE_LEVELS=4",
}


def kernel_release(tree):
    version = (tree / "META/kernel_version.txt").read_text().strip()
    if not version:
        raise ValueError("Missing kernel version in target-files")
    return version


def check_kernel(tree):
    version = kernel_release(tree)
    config = set((tree / "META/kernel_configs.txt").read_text().splitlines())
    if "-corvette-va48" not in version or not VA48_CONFIG <= config:
        raise ValueError("Expected VA48 4K kernel in target-files: " + version)
    return version


def install(top, tree):
    version = check_kernel(tree)
    modules = tree / "SYSTEM_DLKM/lib/modules"
    load = (modules / "modules.load").read_text().splitlines()
    files = sorted(p for p in modules.iterdir() if p.is_file())
    if len(load) != 60 or not load:
        raise ValueError("Unexpected system_dlkm load list")
    if {p.name for p in files if p.suffix == ".ko"} != set(load):
        raise ValueError("system_dlkm module set does not match modules.load")
    if any(not p.is_file() or p.is_symlink() for p in files):
        raise ValueError("Unexpected system_dlkm entry")
    dest = modules / version
    if dest.exists() or dest.is_symlink():
        raise ValueError("Versioned system_dlkm directory already exists")
    config = tree / CONFIG
    lines = config.read_text().splitlines()
    prefix = f"system_dlkm/lib/modules/{version}"
    if any(l.startswith(prefix + " ") or l.startswith(prefix + "/") for l in lines):
        raise ValueError("system_dlkm filesystem config already has the versioned directory")

    dest.mkdir(mode=0o755)
    for src in files:
        dst = dest / src.name
        shutil.copyfile(src, dst)
        dst.chmod(0o644)
    lines.append(f"{prefix} 0 0 755 capabilities=0x0")
    lines.extend(f"{prefix}/{p.name} 0 0 644 capabilities=0x0" for p in files)
    lines.sort()
    config.write_text("\n".join(lines) + "\n")


def verify(top, tools, tree, version=None):
    version = version or kernel_release(tree)
    release = tree / "SYSTEM_DLKM/lib/modules" / version
    load = (tree / "SYSTEM_DLKM/lib/modules/modules.load").read_text()
    if (release / "modules.load").read_text() != load:
        raise ValueError("Versioned system_dlkm load list differs")
    expected = {p.name: digest(p) for p in release.iterdir() if p.is_file()}
    if len(expected) != 64 or not any(n == "modules.dep" for n in expected):
        raise ValueError("Unexpected versioned system_dlkm contents")
    prefix = f"system_dlkm/lib/modules/{version}"
    config = (tree / CONFIG).read_text().splitlines()
    if f"{prefix} 0 0 755 capabilities=0x0" not in config or \
            f"{prefix}/modules.load 0 0 644 capabilities=0x0" not in config:
        raise ValueError("Versioned system_dlkm missing from filesystem config")
    with tempfile.TemporaryDirectory(dir=tree.parent) as tmp:
        subprocess.run([tools / "fsck.erofs", "--extract=" + tmp, "--no-preserve",
                        tree / "IMAGES/system_dlkm.img"], check=True)
        extracted = Path(tmp) / "lib/modules" / version
        if not extracted.is_dir() or {p.name for p in extracted.iterdir()} != set(expected):
            raise ValueError("Rebuilt system_dlkm image has the wrong versioned layout")
        for name, h in expected.items():
            if digest(extracted / name) != h:
                raise ValueError("Rebuilt system_dlkm file mismatch: " + name)
        flat = Path(tmp) / "lib/modules"
        if len(list(flat.glob("*.ko"))) != 60:
            raise ValueError("Flat compatibility modules missing from system_dlkm")
    print("system_dlkm/lib/modules/" + version, len(expected), "files verified", flush=True)
