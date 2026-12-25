import hashlib
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
DTBO_THERMAL = "29eb404fb1f8080135203082285f0c8b9fef592a792e9e35cfbb67ce7d9760d8"
DTC_REPO = "https://github.com/LineageOS/android_external_dtc.git"
DTC_REV = "c1197f56b8f468effbbf5e79feae353c4280e2ea"
UFDT_REPO = "https://github.com/LineageOS/android_system_libufdt.git"
UFDT_REV = "70c20864187df19f3e7d358ca8436f77d61a3f39"


def run(cmd, cwd=None):
    subprocess.run(cmd, cwd=cwd, check=True)


def git_head(repo):
    return subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()


def checkout(repo, url, revision):
    fresh = not (repo / ".git").is_dir()
    if fresh:
        repo.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "clone", "--no-checkout", url, str(repo)])
    if fresh or git_head(repo) != revision:
        if subprocess.run(["git", "-C", str(repo), "cat-file", "-e", revision + "^{commit}"],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            run(["git", "-C", str(repo), "fetch", "--depth=1", "origin", revision])
        run(["git", "-C", str(repo), "checkout", "--detach", revision])
    if git_head(repo) != revision:
        raise ValueError("Unexpected host tool revision: " + str(repo))


def prepare_host(dest):
    host = dest / "host"
    dtc = host / "dtc"
    libufdt = host / "libufdt"
    checkout(dtc, DTC_REPO, DTC_REV)
    checkout(libufdt, UFDT_REPO, UFDT_REV)
    run(["make", "-C", str(dtc), "-j2", "NO_PYTHON=1", "NO_YAML=1",
         "CFLAGS=-Wno-error=sign-compare", "fdtoverlaymerge", "fdtoverlay", "fdtget", "fdtput"])
    files = sorted(str(p) for p in libufdt.glob("ufdt_*.c"))
    run(["cc", "-O2", "-Iinclude", "-Isysdeps/include", "-I../dtc/libfdt",
         *files, "sysdeps/libufdt_sysdeps_posix.c", "tests/src/ufdt_overlay_test_app.c",
         "tests/src/util.c", "../dtc/libfdt/libfdt.a", "-o", "ufdt_apply_overlay"],
        cwd=libufdt)


def build(dest, donor, reports=None):
    dest = Path(dest).resolve()
    donor = Path(donor).resolve()
    reports = Path(reports).resolve() if reports else dest / "reports"
    if not (dest / "out/sm8650/arch/arm64/boot/dts/vendor").is_dir():
        raise ValueError("Build kernel dtbs first")
    if not (donor / "images/dtbo.img").is_file() or not (donor / "pjx110.json").is_file():
        raise ValueError("Missing donor images/dtbo.img or pjx110.json: " + str(donor))
    prepare_host(dest)
    link = dest / "donor"
    if link.is_symlink():
        if link.resolve() != donor:
            link.unlink()
    elif link.exists():
        raise ValueError("Unexpected donor path: " + str(link))
    if not link.exists():
        link.symlink_to(donor, target_is_directory=True)
    reports.mkdir(parents=True, exist_ok=True)
    run(["bash", str(HERE.parent / "scripts/merge.sh"), str(dest), str(reports)])
    dtbo = reports / "dtbo.unsigned.bin"
    if hashlib.sha256(dtbo.read_bytes()).hexdigest() != DTBO_THERMAL:
        raise ValueError("Unexpected thermal DTBO")
    return reports


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        raise SystemExit("Use python3 -B tools/dtbo.py BUILD_DIR DONOR_DIR [REPORTS_DIR]")
    build(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) == 4 else None)
