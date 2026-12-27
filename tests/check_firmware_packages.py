"""Compare local PJX110 firmware packages only. No device partitions are accessed."""
import json
from pathlib import Path
import struct
import sys
import zipfile

from checks.check_restore import NAME, SHA
from donor import DEVICE, OTA, fields, pinned_list, sha


def check(work):
    archive, = (work / "restore-crDroid-12.13").rglob(NAME)
    if sha(archive) != SHA:
        raise ValueError("Unexpected restore archive")
    donor = work / "donor"
    report = json.loads((donor / "pjx110.json").read_text())
    if report["payload_sha256"] != OTA:
        raise ValueError("Unexpected OnePlus donor")
    with zipfile.ZipFile(archive) as z, z.open("payload.bin") as payload:
        magic, version, length, _ = struct.unpack(">4sQQI", payload.read(24))
        if (magic, version) != (b"CrAU", 2):
            raise ValueError("Unexpected OTA payload")
        info = {next(fields(entry, 1)).decode(): next(fields(entry, 7))
                for entry in fields(payload.read(length), 13)}
    files = pinned_list(DEVICE, "proprietary-firmware.txt")
    if not {"tz.img", "keymaster.img"} <= set(files):
        raise ValueError("Missing security firmware in device list")
    for name in files:
        image = donor / "images" / name
        expected = info[image.stem]
        digest = sha(image)
        if (image.stat().st_size != next(fields(expected, 1))
                or digest != next(fields(expected, 2)).hex()
                or digest != report["images"][name]):
            raise ValueError(f"Firmware image mismatch: {name}")
    print(f"Matched {len(files)} local firmware images including tz and keymaster; "
          "installed firmware not checked")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
