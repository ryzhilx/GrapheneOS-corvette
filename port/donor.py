import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tarfile
import tempfile
import oemcrypto
from prepare import COMMON, DEVICE, prepare, sources
from sources import BASE, ONEPLUS, UPSTREAM_DEVICE

OTA = "2cae45177877ba385c511c7aba6f0f3ccfb05587ec33f122094dd700500cf661"
TOOL = "18b88825e869d9cdc38c19299e9eb25a5b854c600f11a0d761440915a11bc76d"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def varint(stream):
    n = 0
    for shift in range(0, 70, 7):
        x = stream.read(1)[0]
        n |= (x & 127) << shift
        if x < 128:
            return n
    raise ValueError("Invalid protobuf")


def fields(data, number):
    stream = io.BytesIO(data)
    while stream.tell() < len(data):
        tag = varint(stream)
        wire = tag & 7
        if wire == 0:
            value = varint(stream)
        elif wire == 2:
            value = stream.read(varint(stream))
        else:
            value = stream.read({1: 8, 5: 4}[wire])
        if tag >> 3 == number:
            yield value


def check_images(folder, ota):
    if sha(ota) != OTA:
        raise ValueError("Expected PJX110 16.0.5.701")
    with ota.open("rb") as f:
        magic, version, size, _ = struct.unpack(">4sQQI", f.read(24))
        if (magic, version) != (b"CrAU", 2):
            raise ValueError("Invalid payload")
        manifest = {next(fields(entry, 1)).decode(): next(fields(entry, 7))
                    for entry in fields(f.read(size), 13)}
    checked = {}
    for image in sorted(folder.glob("*.img")):
        info = manifest[image.stem]
        digest = sha(image)
        if image.stat().st_size != next(fields(info, 1)) or digest != next(fields(info, 2)).hex():
            raise ValueError(image)
        checked[image.name] = digest
    print("SHA256 verified:", len(checked), "images from", len(manifest), "payload partitions")
    return checked


def donor_lists(trees, stage):
    head = subprocess.check_output(["git", "-C", trees / DEVICE, "rev-parse", "HEAD"], text=True).strip()
    revisions = next((pins for pins in (UPSTREAM_DEVICE, BASE, ONEPLUS) if pins[DEVICE] == head), None)
    if revisions is None:
        raise ValueError("Unexpected device revision")
    changes = prepare(trees, stage, revisions=revisions)
    lists = [trees / DEVICE / "proprietary-files.txt", stage / COMMON / "proprietary-files.txt",
             stage / COMMON / "proprietary-files-phone.txt"]
    groups = {f.parent.name + "/" + f.name: sources(f.read_text()) for f in lists}
    return changes, groups, sorted({oemcrypto.MEMBER}.union(*groups.values()))


def package(root, tool):
    if sha(tool) != TOOL:
        raise ValueError("Unexpected EROFS extractor")
    folder = root / "donor/images"
    trees = root / "sources"
    checked = check_images(folder, root / "donor/payload.bin")
    with tempfile.TemporaryDirectory(dir=root) as stage:
        changes, groups, wanted = donor_lists(trees, Path(stage))
    firmware = sources((trees / DEVICE / "proprietary-firmware.txt").read_text())
    if len(firmware) != 25 or not set(firmware) <= checked.keys() or len(checked) != 37:
        raise ValueError("Incomplete image set")
    report = {"payload_sha256": OTA, "images": checked, "changes": changes,
              "list_counts": {k: len(v) for k, v in groups.items()}, "files": {}}
    out = root / "donor/pjx110.tar"
    pending = out.with_suffix(".partial")
    with tempfile.TemporaryDirectory(dir=root) as work, tarfile.open(pending, "w") as archive:
        for path in wanted:
            part, rel = path.split("/", 1)
            if part not in {"system", "system_ext", "vendor", "odm", "product", "my_product"} or (
                    ".." in path or "\\" in path or rel.startswith("/") or ":" in rel):
                raise ValueError(path)
            if part == "system":
                rel = "system/" + rel
            file = Path(work) / part / rel
            file.parent.mkdir(parents=True, exist_ok=True)
            selection = ["/" + rel] if "," not in rel else ["/" + rel.rsplit("/", 1)[0], "-r"]
            for attempt in range(4):
                file.unlink(missing_ok=True)
                result = subprocess.run([tool, "-i", part + ".img", "-X", *selection,
                                         "-o", work, "-T1", "-s"], cwd=folder, capture_output=True,
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                if result.returncode != 0xC0000142:
                    break
            if result.returncode or not file.is_file():
                raise ValueError((path, result.returncode, result.stderr[:300]))
            data = file.read_bytes()
            if path == oemcrypto.MEMBER and hashlib.sha256(data).hexdigest() != oemcrypto.LIBRARY:
                raise ValueError("Unexpected OEMCrypto library")
            if path.endswith("manifest_oplus_charger_aidl.xml") and b"<version>10</version>" not in data:
                raise ValueError("Unexpected charger HAL")
            entry = tarfile.TarInfo(path)
            entry.size = len(data)
            entry.mode = 0o755 if "/bin/" in path else 0o644
            archive.addfile(entry, io.BytesIO(data))
            report["files"][path] = hashlib.sha256(data).hexdigest()
            file.unlink()
    with tarfile.open(pending) as archive:
        names = []
        for member in archive:
            names.append(member.name)
            with archive.extractfile(member) as f:
                digest = hashlib.file_digest(f, "sha256").hexdigest()
            if report["files"][member.name] != digest:
                raise ValueError(member.name)
        if names != wanted:
            raise ValueError("Incomplete tar")
    report["tar_sha256"] = sha(pending)
    pending.replace(out)
    out.with_suffix(".json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report["list_counts"])
    print(len(wanted), "unique donor files verified;", out.stat().st_size, "bytes")
    print("SHA256", report["tar_sha256"])


if __name__ == "__main__":
    package(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
