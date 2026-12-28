"""Compare the pinned local crDroid OTA with signed PJX110 target files, offline."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import zipfile

from checks.check_restore import NAME, SHA
from checks.cne import CNE_XML, restrict_cne
from donor import fields, sha


def framework_classes(jar):
    """Read DEX class definitions, not references or arbitrary string matches."""
    names = set()
    with zipfile.ZipFile(jar) as archive:
        for entry in archive.namelist():
            if not entry.endswith(".dex"):
                continue
            data = archive.read(entry)
            if not data.startswith(b"dex\n"):
                raise ValueError("Unexpected framework DEX")

            def u32(offset):
                return struct.unpack_from("<I", data, offset)[0]

            strings, types, count, classes = map(u32, (60, 68, 96, 100))
            for i in range(count):
                pos = u32(strings + 4 * u32(types + 4 * u32(classes + 32 * i)))
                while data[pos] & 128:
                    pos += 1
                names.add(data[pos + 1:data.index(b"\0", pos + 1)].split(b"/")[-1])
    return names


def compare(top, work):
    ota, = (work / "restore-crDroid-12.13").rglob(NAME)
    if sha(ota) != SHA:
        raise ValueError("Unexpected crDroid archive")
    tools = top / "out/host/linux-x86/bin"
    tree = top / ".repo/pjx110-release-user-signed"
    with zipfile.ZipFile(ota) as z, z.open("payload.bin") as payload:
        meta = dict(s.split("=", 1) for s in z.read("META-INF/com/android/metadata").decode().splitlines())
        offset, = [s.split(":")[1] for s in meta["ota-property-files"].split(",") if s.startswith("payload.bin:")]
        _, _, length, _ = struct.unpack(">4sQQI", payload.read(24))
        hashes = {next(fields(e, 1)).decode(): next(fields(next(fields(e, 7)), 2)).hex()
                  for e in fields(payload.read(length), 13)}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        parts = ("vendor", "system", "system_ext", "product", "odm")
        subprocess.run([tools / "ota_extractor", f"--payload={ota}", f"--payload_offset={offset}",
                        "--partitions=" + ",".join(parts), f"--output_dir={root}"], check=True,
                       stdout=subprocess.DEVNULL)
        for part in parts:
            if sha(root / (part + ".img")) != hashes[part]:
                raise ValueError("Unexpected partition: " + part)

        def extract(path):
            part, rel = path.split("/", 1)
            out = root / path
            out.parent.mkdir(parents=True, exist_ok=True)
            image = root / (part + ".img")
            if part in ("vendor", "odm"):
                cmd = [tools / "fsck.erofs", f"--extract={out}", f"--path=/{rel}", image]
            else:
                src = path if part == "system" else rel
                cmd = [tools / "debugfs", "-R", f'dump /{src} "{out}"', image]
            subprocess.run(cmd, check=True, capture_output=True)
            return out

        for path in (
            "vendor/etc/init/cnd.rc", "vendor/etc/init/vendor.dpmd.rc", "vendor/etc/init/dpmQmiMgr.rc",
            "vendor/etc/cne/mwqem.conf", "vendor/etc/default-permissions/com.qualcomm.qti.cne.xml",
            "vendor/etc/dpm_vndr/vendor.dpm.conf", "system_ext/etc/dpm/dpm.conf", "system_ext/etc/init/dpmd.rc",
            "vendor/bin/hw/android.hardware.security.keymint-service-qti", "vendor/lib64/libqtikeymint.so",
            "vendor/bin/qseecomd", "vendor/etc/init/android.hardware.security.keymint-service-qti.rc",
            "vendor/etc/vintf/manifest/android.hardware.security.keymint-service-qti.xml",
        ):
            part, rel = path.split("/", 1)
            reference = extract(path)
            current = tree / part.upper() / rel
            if path == "vendor/" + CNE_XML and current.read_bytes() == restrict_cne(reference.read_bytes()):
                print("CNE: expected removal of PACKAGE_USAGE_STATS from defaults")
                continue
            if sha(reference) != sha(current):
                raise ValueError("Review difference: " + path)
        print("Checked eight connectivity configs and five KeyMint/QSEECom files")
        for rel in (
            "bin/nicmd", "etc/init/nicmd.rc", "etc/data/nicm_config.xml", "etc/IPACM_cfg.xml",
            "lib64/libqcrilDataModule.so", "lib64/libWlanServiceJni.so",
            *(f"lib64/libnicm{suffix}.so" for suffix in (
                "", "_dsi", "_interface", "_internal", "_modemproxy", "_netlink",
                "_recovery", "_utils", "_vh",
            )),
        ):
            if sha(extract("vendor/" + rel)) != sha(tree / "VENDOR" / rel):
                raise ValueError("Review crDroid IWLAN difference: " + rel)
        print("Checked NICM, IPACM config and IWLAN data libraries")
        for part in parts:
            rel = "build.prop" if part in ("system", "vendor") else "etc/build.prop"
            for line in extract(part + "/" + rel).read_text().splitlines():
                if line.startswith(("persist.vendor.cne.", "persist.vendor.dpm.", "remote_provisioning.")):
                    print("crDroid", part, line)
        for label, jar in (("crDroid", extract("system/framework/framework.jar")),
                           ("port", tree / "SYSTEM/framework/framework.jar")):
            names = framework_classes(jar)
            for name in ("PlayIntegritySpoofService", "KeyBoxManager", "AswBlockPlayIntegrityApi"):
                print(label, name, (name + ";").encode() in names)


if __name__ == "__main__":
    compare(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
