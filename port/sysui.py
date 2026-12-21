from pathlib import Path
import shutil
import subprocess
import tempfile

from check_boot import digest

FILES = {
    "SYSTEM_EXT/priv-app/SystemUI/SystemUI.apk": (
        "system_ext/priv-app/SystemUI/SystemUI.apk",
        "ed31abc41a2e2a73b1da51faa8903b4a391a15cc47f452761c3f0ecadbd4facf",
    ),
    "SYSTEM_EXT/priv-app/SystemUI/oat/arm64/SystemUI.odex": (
        "system_ext/priv-app/SystemUI/oat/arm64/SystemUI.odex",
        "bd1d5faa5f0e0568e76197cd13b65ef61ff15c68432ee8963a158c89174169a3",
    ),
    "SYSTEM_EXT/priv-app/SystemUI/oat/arm64/SystemUI.vdex": (
        "system_ext/priv-app/SystemUI/oat/arm64/SystemUI.vdex",
        "19ebc62a3e5808925be15c38d7485990ebfb5c445f3b862708d4c0d65bd5233a",
    ),
}


def install(top, tree):
    root = top / "out/target/product/corvette"
    for tf_rel, (rel, expected) in FILES.items():
        src = root / rel
        dst = tree / tf_rel
        if digest(src) != expected:
            raise ValueError("Unexpected rebuilt SystemUI artifact: " + rel)
        if not dst.is_file() or dst.is_symlink():
            raise ValueError("Missing SystemUI target: " + tf_rel)
        shutil.copyfile(src, dst)
        dst.chmod(0o644)


def verify(tools, tree):
    with tempfile.TemporaryDirectory(dir=tree.parent) as tmp:
        raw = Path(tmp) / "system_ext.raw"
        subprocess.run([tools / "simg2img", tree / "IMAGES/system_ext.img", raw], check=True)
        for tf_rel, (_, expected) in FILES.items():
            rel = tf_rel.removeprefix("SYSTEM_EXT/")
            out = Path(tmp) / ("dump_" + rel.replace("/", "_"))
            subprocess.run([tools / "debugfs", "-R", f"dump /{rel} {out}", str(raw)],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if digest(out) != expected:
                raise ValueError("Rebuilt system_ext mismatch: " + rel)
    print("system_ext SystemUI", len(FILES), "artifacts verified", flush=True)
