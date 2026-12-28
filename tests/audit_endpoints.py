"""Offline inventory of address literals in signed PJX110 target files."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile


PARTS = ("SYSTEM", "PRODUCT", "SYSTEM_EXT", "VENDOR", "ODM")
URL = re.compile(rb"(?i)\b(?:https?|wss?|ntp|sntp|ftp|rtsp|mqtts?)://"
                 rb"([a-z0-9_-]+(?:\.[a-z0-9_-]+)+)(?![a-z0-9_.-])")
HOST = re.compile(rb"(?i)(?<![a-z0-9_.-])((?:[a-z0-9_-]{1,63}\.){0,8}"
                  rb"(?:oppo|oplus|oneplus|heytap|coloros|realme|qualcomm|qti|xtracloud|"
                  rb"izatcloud|gpsonextra|grapheneos|googleapis|gstatic|3gppnetwork|"
                  rb"ntp|supl|time\.android|supl\.google|dns\.google)"
                  rb"\.(?:com|org|net|cn|network|online|pub|io|cloud))(?![a-z0-9_.-])")
STRINGS = re.compile(rb"[A-Za-z0-9_:/.-]{6,}")
WIDE = re.compile(rb"(?:[A-Za-z0-9_:/.-]\x00){6,}")


def inventory(top):
    root = top / ".repo/pjx110-release-user-signed"
    tools = top / "out/host/linux-x86/bin"
    hits = defaultdict(set)
    counts = Counter()

    def scan(data, name):
        for pattern, stride in ((STRINGS, 1), (WIDE, 2)):
            for match in pattern.finditer(data):
                text = match[0][::stride]
                if b"." not in text:
                    continue
                for kind, regex in (("url", URL), ("host", HOST)):
                    if kind == "url" and b"://" not in text:
                        continue
                    for host in regex.findall(text):
                        hits[host.lower().decode(), kind].add(name)

    def inspect(path, name):
        if path.is_symlink() or not path.is_file():
            return
        suffix = path.suffix.lower()
        if suffix == ".apex":
            counts["apex"] += 1
            with tempfile.TemporaryDirectory() as work:
                dest = Path(work) / "payload"
                subprocess.run([tools / "deapexer", "--debugfs_path", tools / "debugfs_static",
                                "--fsckerofs_path", tools / "fsck.erofs", "extract", path, dest],
                               check=True, stdout=subprocess.DEVNULL)
                for child in dest.rglob("*"):
                    inspect(child, name + "!/" + str(child.relative_to(dest)))
        elif suffix in (".apk", ".jar", ".zip") and zipfile.is_zipfile(path):
            counts[suffix] += 1
            with zipfile.ZipFile(path) as archive:
                for entry in archive.infolist():
                    if not entry.is_dir():
                        scan(archive.read(entry), name + "!/" + entry.filename)
        else:
            counts["files"] += 1
            scan(path.read_bytes(), name)

    for part in PARTS:
        if not (root / part).is_dir():
            raise FileNotFoundError(root / part)
        for path in (root / part).rglob("*"):
            inspect(path, str(path.relative_to(root)))
    print(dict(counts))
    for (host, kind), paths in sorted(hits.items()):
        for path in sorted(paths):
            print(host, kind, path, sep="\t")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("top", type=Path)
    inventory(parser.parse_args().top.resolve())
