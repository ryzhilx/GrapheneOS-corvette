from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from gen_release_keys import make_pair, sha256


def extract(tools, apex, dest):
    subprocess.run([tools / "deapexer", "--debugfs_path", tools / "debugfs",
                    "--fsckerofs_path", tools / "fsck.erofs", "extract", apex, dest],
                   stdout=subprocess.DEVNULL, check=True)
    return list(dest.rglob("*.apk"))


def inventory(tree, tools):
    certs = dict(re.findall(r'name="([^"]+)" certificate="([^"]+)"',
                            (tree / "META/apkcerts.txt").read_text()))
    def scan(apex):
        with tempfile.TemporaryDirectory() as tmp:
            return apex.name, {p.name: certs[p.name] for p in extract(tools, apex, Path(tmp) / "out")}
    with ThreadPoolExecutor(5) as pool:
        result = dict(pool.map(scan, tree.rglob("*.apex")))
    if len(result) != 42 or sum(map(len, result.values())) != 34:
        raise ValueError("Unexpected APEX inventory")
    return result


def key_for(keys, cert):
    name = Path(cert).name.removesuffix(".x509.pem")
    if cert.startswith("build/make/target/product/security/"):
        return keys / ("releasekey" if name == "testkey" else name)
    if not cert.startswith("packages/modules/") or not re.fullmatch(r"com\.android\.[a-z0-9.]+", name):
        raise ValueError(cert)
    if name == "com.android.bluetooth":
        return keys / "bluetooth"
    return keys / "apex-apps" / name


def mappings(keys, apps):
    return {cert.removesuffix(".x509.pem"): key_for(keys, cert)
            for entries in apps.values() for cert in entries.values() if cert.startswith("packages/modules/")}


def provision(keys, backup, apps):
    os.umask(0o077)
    directory = keys / "apex-apps"
    directory.mkdir(mode=0o700, exist_ok=True)
    (backup / directory.name).mkdir(mode=0o700, exist_ok=True)
    hashes = {}
    for key in mappings(keys, apps).values():
        if key.parent != directory:
            continue
        files = [Path(str(key) + ext) for ext in (".pem", ".pk8", ".x509.pem")]
        if not any(f.exists() or (backup / directory.name / f.name).exists() for f in files):
            make_pair(directory, key.name, "/CN=PJX110 " + key.name, "openssl")
        for f in files:
            target = backup / directory.name / f.name
            if not target.exists():
                with f.open("rb") as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
            if sha256(f) != sha256(target):
                raise ValueError("Backup differs: " + f.name)
            hashes[f.name] = sha256(f)
    for base in (directory, backup / directory.name):
        manifest = base / "manifest.json"
        if manifest.exists() and json.loads(manifest.read_text()) != hashes:
            raise ValueError("Unexpected existing manifest")
        if not manifest.exists():
            manifest.write_text(json.dumps(hashes, indent=2, sort_keys=True) + "\n")
    print("Additional APK keys backed up:", len(hashes) // 3)


if __name__ == "__main__":
    from release_user import TOP, TREE, KEYS, WORK
    backup = Path(os.environ.get("CORVETTE_RELEASE_KEYS_BACKUP", WORK / "release-keys"))
    provision(KEYS, backup, inventory(TREE, TOP / "out/host/linux-x86/bin"))
