import hashlib
import json
from pathlib import Path
import re
import sys
import oemcrypto


def verify(top, catalog):
    hashes = json.loads(catalog.read_text())["files"]
    report = {}
    if hashes.get(oemcrypto.MEMBER) != oemcrypto.LIBRARY:
        raise ValueError("Unexpected OEMCrypto donor entry")
    seen = {oemcrypto.MEMBER}
    for device in ("corvette", "sm8650-common"):
        vendor = top / "vendor/oneplus" / device
        folder = vendor / "proprietary"
        bp = (vendor / "Android.bp").read_text()
        names = re.findall(r'^    name: "([^"]+)"', bp, re.M)
        if not names or len(set(names)) != len(names):
            raise ValueError(f"{device}: missing or duplicate module names")
        for path in re.findall(r'"(proprietary/[^"]+)"', bp):
            if not (vendor / path).exists():
                raise ValueError(path)
        dests = {}
        for file in (top / "device/oneplus" / device).glob("proprietary-files*.txt"):
            for line in file.read_text().splitlines():
                if not line or line.startswith("#"):
                    continue
                entry = re.split("[;|]", line)[0].split(":")
                src, dst = entry[0], entry[-1]
                if dst in dests or src not in hashes or (dst.endswith(".img") and not dst.startswith("odm/firmware/tp/23814/")):
                    raise ValueError(line)
                seen.add(src)
                dests[dst] = src
        actual = {f.relative_to(folder).as_posix() for f in folder.rglob("*") if f.is_file()}
        if actual != dests.keys():
            raise ValueError(actual ^ dests.keys())
        changed = {}
        for dst, src in dests.items():
            with (folder / dst).open("rb") as f:
                digest = hashlib.file_digest(f, "sha256").hexdigest()
            if hashes[src] != digest:
                changed[dst] = digest
        report[device] = {"files": len(actual), "modules": len(names), "modified": changed}
        print(device, len(actual), "files;", len(names), "named modules;", len(changed), "changed files")
    if seen != hashes.keys():
        raise ValueError(seen ^ hashes.keys())
    print(len(seen), "unique donor paths accounted for")
    return report


if __name__ == "__main__":
    result = verify(Path(sys.argv[1]), Path(sys.argv[2]))
    Path(sys.argv[3]).write_text(json.dumps(result, indent=2))
