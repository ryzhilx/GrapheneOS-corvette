"""Build and validate the PJX110 kernel without a previous kernel checkout or Image."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

import hardened_kernel
import kernel_inputs
import release_user
import stage_modules

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import check_debug_modules
import check_gki_symbols
import check_kernel_bti
import check_module_signatures
import check_pineapple_dt
import check_trim_ksyms

ASSETS = ROOT / "assets/kernel-6.1.196"
ACK = "pjx110-6.1.196-r2.patch"
SANITIZE = "page-sanitize-f0ba9cdb4b18.patch"
PROFILE = "pineapple-dt-exp01"
HASHES = {
    ACK: "4710d441b0bbae95e96b90471f6ec0a31e3cc4d113e7d6b0b973078cee987e15",
    SANITIZE: "bb31e0bad7d95e092d8d34a70b34a7a71b7cc4f97381f398157982ea4359be83",
    "corvette.ksyms": "339fe9ec1fb62960b62e45505f844d72c01854022e01615133e6f1cd6235d850",
    "gki_module_unprotected.h": "e45aad4b061ce2a1c0bd90440dffc3960b7c744b3af4c085d3aac4b2dd251e2e",
    "gki_module_protected_exports.h": "7bbc940863d4fe024775f42f60af3142798f0cbb23b96a432282355cf85eec1d",
}


def assets():
    for name, digest in HASHES.items():
        if kernel_inputs.digest(ASSETS / name) != digest:
            raise ValueError("Unexpected kernel input: " + name)
    return set((ASSETS / "corvette.ksyms").read_text().splitlines())


def fingerprint(rows, expected, label):
    data = ("\n".join(sorted(rows)) + "\n").encode()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Review 6.1.196 " + label)


def verify(top, build, destination):
    assets()
    out = build / "out/sm8650"
    abi = json.loads((out / "abi-all.json").read_text())
    if abi["issues"] or len(abi["modules"]) != 530 or not abi["release"].startswith("6.1.196-corvette-va48-"):
        raise ValueError("Review kernel ABI")
    requested = {n for part in abi["partitions"].values() for n in part["load"]}
    fingerprint(requested, "c19cc3676c1f151b8add56115ea5b61e7287ad639acc8f6ed2ae47f37fe39bba", "module names")
    config = check_kernel_bti.config(top, out / "arch/arm64/boot/Image")
    if config != {s for s in (out / ".config").read_text().splitlines() if s.startswith(("CONFIG_", "# CONFIG_"))}:
        raise ValueError("Embedded configuration mismatch")
    release_user.verify_console("\n".join(config))
    fingerprint((s for s in config if s.startswith("CONFIG_") and not s.startswith("CONFIG_MODULE_SIG_KEY=")),
                "41e2eaa8e49595607a83beaff1ac8dd76e8812137d1757db896ee14d13c5ed83", "configuration")
    fingerprint(check_trim_ksyms.exports(out),
                "e86061088f74abace51636bcc5cb9064eb0bb12324197a80ac4c897c582181ea", "linked exports")
    hardened_kernel.verify_randstruct(out, abi)
    check_kernel_bti.check_objects(build, requested)
    inputs = build / "stage/vendor/oneplus/pjx110-kernel"
    check_gki_symbols.check_headers(ASSETS, inputs)
    check_module_signatures.check(build)
    with tempfile.TemporaryDirectory(dir=build) as tmp:
        root = Path(tmp)
        candidate = root / "verified"
        check_pineapple_dt.check(build, root, candidate)
        kernel = candidate / "pjx110-kernel"
        check_debug_modules.audit(kernel, root)
        data = b"".join(p.read_bytes() for p in sorted((kernel / "dtb").glob("*.dtb")))
        if hashlib.sha256(data).hexdigest() != release_user.DTB_SHA256[PROFILE]:
            raise ValueError("Unexpected combined DTB")
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        candidate.rename(destination)
    print("Verified kernel inputs:", destination / "pjx110-kernel")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("build", "verify"))
    parser.add_argument("top", type=Path)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    top, build = args.top.resolve(), args.build.resolve()
    destination = build / "verified"
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if args.mode == "build":
        hardened_kernel.build(top, build, bti=True, force_sig=True, memory_checks=True,
                              lockdown=True, randstruct=True, keep=assets(),
                              ack_patch=ASSETS / ACK, sanitize_patch=ASSETS / SANITIZE)
        stage_modules.stage(build, build / "reports/kernel")
        (build / "stage/vendor/oneplus").mkdir(parents=True)
        kernel_inputs.publish(build / "stage", build, build / "reports")
    verify(top, build, destination)


if __name__ == "__main__":
    main()
