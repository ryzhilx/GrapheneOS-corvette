from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

from checks.check_boot import digest


LIBRARY = "c0c2a96e3e8030ca2e254817ddea9a572cc56f766b08e7e12eee65b0101d6560"
APEX = "87166b53a65b7eb1416485e6279120c098161fe31a98dd4b90e59ce1dcb9ad86"
REL = "lib64/liboemcrypto.so"
MEMBER = "odm/" + REL


def extract(archive, dest):
    with tarfile.open(archive, "r:") as donor:
        entries = [item for item in donor if item.name == MEMBER]
        if len(entries) != 1 or not entries[0].isfile():
            raise ValueError("Expected one regular " + MEMBER + " in pjx110.tar")
        with donor.extractfile(entries[0]) as src, dest.open("xb") as out:
            shutil.copyfileobj(src, out)
    if digest(dest) != LIBRARY:
        raise ValueError("Unexpected OEMCrypto library")


def install(top, tree, archive):
    tools = top / "out/host/linux-x86/bin"
    version = (tree / "META/kernel_version.txt").read_text().strip()
    config = set((tree / "META/kernel_configs.txt").read_text().splitlines())
    if "-corvette-va48" not in version or not {
            "CONFIG_ARM64_4K_PAGES=y", "CONFIG_ARM64_VA_BITS=48",
            "CONFIG_PGTABLE_LEVELS=4"} <= config:
        raise ValueError("Recheck kernel page size before installing 4K OEMCrypto")
    if digest(tree / "VENDOR/apex/com.google.android.widevine.nonupdatable.apex") != APEX:
        raise ValueError("Unexpected Widevine APEX")
    config = tree / "META/odm_filesystem_config.txt"
    lines = config.read_text().splitlines()
    dest = tree / "ODM" / REL
    if dest.exists() or dest.is_symlink() or any(l.startswith("odm/" + REL + " ") for l in lines):
        raise ValueError("OEMCrypto is already present; review the new tree")
    with tempfile.TemporaryDirectory(dir=tree.parent) as tmp:
        src = Path(tmp) / REL
        src.parent.mkdir()
        extract(archive, src)
        runtime = top / "out/target/product/corvette/apex/com.android.runtime/lib64/bionic"
        dirs = [tree / part / "lib64" for part in ("ODM", "VENDOR", "SYSTEM")] + [runtime]
        llvm = top / "prebuilts/clang/host/linux-x86/clang-r614150/bin/llvm-readobj"
        args = [tools / "check_elf_file", "--soname", src.name, "--max-page-size", "4096",
                "--llvm-readobj", llvm]
        dynamic = subprocess.check_output(["readelf", "-d", src], text=True)
        for name in re.findall(r"NEEDED.*?\[(.*?)\]", dynamic):
            provider = next((d / name for d in dirs if (d / name).is_file()), None)
            if not provider:
                raise ValueError("Missing dependency: " + name)
            args.extend(["--shared-lib", provider])
        subprocess.run([*args, src], check=True)
        shutil.copyfile(src, dest)
        dest.chmod(0o644)
    lines.append(f"odm/{REL} 0 0 644 capabilities=0x0")
    config.write_text("\n".join(sorted(lines)) + "\n")


def verify(tools, tree):
    with tempfile.TemporaryDirectory(dir=tree.parent) as tmp:
        subprocess.run([tools / "fsck.erofs", "--extract=" + tmp, "--no-preserve",
                        tree / "IMAGES/odm.img"], check=True)
        if digest(Path(tmp) / REL) != LIBRARY:
            raise ValueError("Rebuilt ODM does not contain the original OEMCrypto")
    print("odm/" + REL, LIBRARY, flush=True)
