import hashlib
import json
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def ramdisk(path):
    data = subprocess.check_output(["lz4", "-dc", path])
    pos, members = 0, {}
    while True:
        if data[pos:pos+6] != b"070701":
            raise ValueError(f"{path}: invalid newc header at {pos}")
        fields = [int(data[i:i+8], 16) for i in range(pos+6, pos+110, 8)]
        mode, size, namesize = fields[1], fields[6], fields[11]
        pos += 110
        name = data[pos:pos+namesize-1].decode()
        pos = (pos + namesize + 3) & ~3
        if name == "TRAILER!!!":
            if any(data[pos:]):
                raise ValueError("Unexpected second archive")
            return members
        if pos + size > len(data) or (name in members and not stat.S_ISDIR(mode)):
            raise ValueError(f"Bad ramdisk entry: {name}")
        members[name] = (mode, data[pos:pos+size])
        pos = (pos + size + 3) & ~3


def verify_ramdisks(top, images, board, result):
    for name in ("init_boot", "vendor_boot"):
        with tempfile.TemporaryDirectory(dir=top / ".repo") as tmp:
            args = shlex.split(subprocess.check_output([sys.executable, top / "system/tools/mkbootimg/unpack_bootimg.py",
                "--boot_img", images / (name + ".img"), "--out", tmp, "--format=mkbootimg"], text=True))
            root = Path(tmp)
            if args[args.index("--header_version") + 1] != "4":
                raise ValueError(name)
            result[name]["header"] = 4
            if name == "init_boot":
                files = ramdisk(root / "ramdisk")
                if (root / "kernel").stat().st_size:
                    raise ValueError("Unexpected kernel in init_boot")
                if files["system/bin/snapuserd"][1] != b"snapuserd_ramdisk" or not files["system/etc/init/snapuserd.rc"][1]:
                    raise ValueError("Check snapuserd symlink and init service")
                for binary in ("init", "system/bin/snapuserd_ramdisk", "system/bin/modprobe", "system/bin/toolbox_ramdisk"):
                    mode, data = files[binary]
                    if not (stat.S_ISREG(mode) and mode & 0o111 and data.startswith(b"\x7fELF\x02\x01")
                            and data[18:20] == b"\xb7\x00"):
                        raise ValueError(f"Bad first-stage executable: {binary}")
                    result[name][binary] = hashlib.sha256(data).hexdigest()
                continue
            geometry = {"--pagesize": 4096, "--kernel_offset": 0x8000, "--ramdisk_offset": 0x1000000,
                        "--tags_offset": 0x100, "--dtb_offset": 0x1f00000, "--ramdisk_type": 1}
            if args.count("--vendor_ramdisk_fragment") != 1 or any(
                    int(args[args.index(k) + 1], 0) != value for k, value in geometry.items()):
                raise ValueError("Vendor boot geometry differs from PJX110")
            dtbs = sorted((top / "vendor/oneplus/pjx110-kernel/dtb").glob("*.dtb"))
            if len(dtbs) != 4 or (root / "dtb").read_bytes() != b"".join(p.read_bytes() for p in dtbs):
                raise ValueError("Wrong packed DTB sequence")
            config = (root / "bootconfig").read_text().splitlines()
            if not {"androidboot.hardware=qcom", "androidboot.usbcontroller=a600000.dwc3",
                    "androidboot.load_modules_parallel=true"} <= set(config):
                raise ValueError("Bootconfig is missing hardware settings")
            files = ramdisk(root / "vendor_ramdisk00")
            for path in ("system/bin/e2fsck", "system/bin/fsck.f2fs", "system/bin/linker64", "system/bin/modprobe"):
                mode, data = files[path]
                if not stat.S_ISREG(mode) or not mode & 0o111 or data[:6] != b"\x7fELF\x02\x01" or data[18:20] != b"\xb7\x00":
                    raise ValueError(f"Bad vendor ramdisk executable: {path}")
            if hashlib.sha256(files["system/bin/modprobe"][1]).hexdigest() != result["init_boot"]["system/bin/modprobe"]:
                raise ValueError("Conflicting modprobe binaries across ramdisks")
            binaries = 0
            for path, (mode, data) in files.items():
                if not path.startswith("system/") or not stat.S_ISREG(mode) or not data.startswith(b"\x7fELF"):
                    continue
                binary = root / "check-elf"
                binary.write_bytes(data)
                dynamic = subprocess.check_output(["readelf", "-d", binary], text=True)
                for dep in re.findall(r"Shared library: \[([^\]]+)\]", dynamic):
                    if "system/lib64/" + dep not in files:
                        raise ValueError(f"Vendor ramdisk: missing {dep} for {path}")
                binaries += 1
            result[name]["elf_checked"] = binaries
            fstab = top / "device/oneplus/sm8650-common/init/fstab.qcom"
            if "init" in files or files["first_stage_ramdisk/fstab.qcom"][1] != fstab.read_bytes():
                raise ValueError("Unexpected recovery init or wrong fstab in vendor ramdisk")
            mods = {n for n in files if n.endswith(".ko")}
            if mods != {"lib/modules/" + Path(p).name for p in board["VendorRamdiskKernelModules"]}:
                raise ValueError("Vendor ramdisk module set mismatch")
            for path in board["VendorRamdiskKernelModules"]:
                if files["lib/modules/" + Path(path).name][1] != (top / path).read_bytes():
                    raise ValueError(f"Kernel module changed during packaging: {path}")
            deps = {}
            for line in files["lib/modules/modules.dep"][1].decode().splitlines():
                module, values = line.split(":", 1)
                if any(dep.removeprefix("/") not in mods for dep in values.split()):
                    raise ValueError(f"Missing ramdisk dependency: {line}")
                deps[module.removeprefix("/")] = values.split()
            if set(deps) != mods or "/lib/modules/qmi_helpers.ko" not in deps["lib/modules/oplus_network_oem_qmi.ko"]:
                raise ValueError("Incomplete ramdisk modules.dep")
            for suffix, key in [("", "VendorRamdiskKernelLoadModules"), (".recovery", "VendorRamdiskRecoveryKernelModulesLoad")]:
                file = "modules.load" + suffix
                load = files["lib/modules/" + file][1].decode().splitlines()
                if load != board[key]:
                    raise ValueError(f"Vendor ramdisk: check {file}")
                result[name][file] = len(load)
            result[name].update(pagesize=4096, dtb=digest(root / "dtb"), fstab=digest(fstab),
                                modules=len(mods), dependencies_checked=len(deps), bootconfig=config)


def verify(top, output, report):
    vars = json.loads((output / "soong/soong.pjx110.variables").read_text())
    board = vars["PartitionVarsForSoongMigrationOnlyDoNotUse"]
    params = board["PartitionQualifiedVariables"]["boot"]
    boot = output / "target/product/corvette/system/etc/boot.img"
    images = boot.parent
    dtbo, = (output / "soong/.intermediates/pjx110_generated_dtbo_image").glob("android_arm64_*/dtbo.bin")
    key = "external/avb/test/data/testkey_rsa4096.pem"
    if params["BoardAvbKeyPath"] != key or not board["BoardAvbEnable"]:
        raise ValueError("Unexpected AVB development configuration")
    tools = [sys.executable, top / "external/avb/avbtool.py"]
    result = {"partial": True, "test_key": True, "flashable": False, "vbmeta_chain_verified": False}
    for name, image, size in [("boot", boot, board["BoardBootimagePartitionSize"]),
                              ("init_boot", images / "init_boot.img", board["BoardInitBootimagePartitionSize"]),
                              ("vendor_boot", images / "vendor_boot.img", board["BoardVendorBootimagePartitionSize"]),
                              ("dtbo", dtbo, board["BoardDtboPartitionSize"])]:
        meta = subprocess.check_output(tools + ["info_image", "--image", image], text=True)
        fields = dict(re.findall(r"^([A-Za-z ()]+): +(.+)$", meta, re.M))
        if image.stat().st_size != int(size) or fields["Flags"] != "0" or not re.search(
                rf"^\s+Partition Name:\s+{name}$", meta, re.M):
            raise ValueError(f"{name}: partition or AVB flags mismatch")
        verify_args = []
        if name == "boot":
            if fields["Algorithm"] != "SHA256_RSA4096" or (
                    fields["Rollback Index"] != params["BoardAvbRollbackIndex"] or
                    f"com.android.build.boot.security_patch -> '{board['BootSecurityPatch']}'" not in meta):
                raise ValueError("Boot AVB metadata mismatch")
            verify_args = ["--key", top / key]
        elif fields["Algorithm"] != "NONE":
            raise ValueError(f"Review updated {name} signing and parent vbmeta configuration")
        subprocess.run(tools + ["verify_image", "--image", image] + verify_args, check=True)
        result[name] = {"sha256": digest(image), "bytes": image.stat().st_size,
                        "algorithm": fields["Algorithm"], "rollback_index": int(fields["Rollback Index"])}
    original = top / board["BoardPrebuiltDtboImage"]
    with dtbo.open("rb") as stream:
        if int(fields["Original image size"].split()[0]) != original.stat().st_size or (
                stream.read(original.stat().st_size) != original.read_bytes()):
            raise ValueError("Soong changed the DTBO payload")
    result["dtbo"]["payload"] = digest(original)
    with tempfile.TemporaryDirectory(dir=top / ".repo") as temp:
        args = shlex.split(subprocess.check_output([sys.executable, top / "system/tools/mkbootimg/unpack_bootimg.py",
            "--boot_img", boot, "--out", temp, "--format=mkbootimg"], text=True))
        if args[args.index("--header_version") + 1] != "4" or (Path(temp) / "ramdisk").stat().st_size:
            raise ValueError("Expected v4 boot header and separate init_boot")
        kernel = digest(Path(temp) / "kernel")
        if kernel != digest(top / "vendor/oneplus/pjx110-kernel/Image"):
            raise ValueError("Packed kernel mismatch")
        result["boot"].update(kernel=kernel, header=4, security_patch=board["BootSecurityPatch"])
    verify_ramdisks(top, images, board, result)
    report.write_text(json.dumps(result, indent=2))
    print("init_boot: ARM64 init and snapuserd; vendor_boot: 4 DTBs, fstab and module lists verified")
    print("boot: v4, exact kernel, test signature OK; dtbo: exact payload, hash only")


if __name__ == "__main__":
    verify(*(Path(p).resolve() for p in sys.argv[1:]))
