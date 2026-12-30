"""Local integration test for an existing, untrimmed 6.1.196 build.

PYTHONPATH=tools python3 -B tests/build_trim196.py TOP DEST DONOR BASELINE GKI [SANITIZE_PATCH]

BASELINE must include the local pjx110-6.1.196-r2.patch and untrimmed build
outputs. GKI supplies the original MODULE_SIG_PROTECT tables. These inputs
are external to the checkout; the standard README build does not use them.
"""
import hashlib
import os
from pathlib import Path
import subprocess
import sys

import check_trim_ksyms

TESTS = Path(__file__).resolve().parent
TOOLS = TESTS.parent / "tools"
sys.path.insert(0, str(TOOLS))
import hardened_kernel


def main(top, dest, donor, baseline, gki, sanitize_patch=None):
    os.umask(0o077)
    for image in (baseline / "out/sm8650/arch/arm64/boot/Image",
                  top / "vendor/oneplus/pjx110-kernel/Image"):
        if hashlib.sha256(image.read_bytes()).hexdigest() != \
                "44c7ac85134d4db6e7d6a68904a01d7c53edda2524f687e9f803fc59f3b30578":
            raise ValueError("Expected untrimmed 2026122901")
    keep = check_trim_ksyms.check(baseline, gki)
    hardened_kernel.build(top, dest, donor, bti=True, force_sig=True, memory_checks=True,
                          lockdown=True, randstruct=True, keep=keep, sanitize_patch=sanitize_patch,
                          ack_patch=baseline / "pjx110-6.1.196-r2.patch")
    verify(top, dest, baseline, gki, bool(sanitize_patch))


def verify(top, dest, baseline, gki, sanitize):
    os.umask(0o077)
    check_trim_ksyms.check(baseline, gki, dest)

    def run(script, *args):
        subprocess.run([sys.executable, "-B", script, *args], cwd=dest, check=True)

    run(TESTS / "check_kernel_bti.py", top, dest, "--sanitize196" if sanitize else "--trim196")
    run(TOOLS / "stage_modules.py", dest, dest / "reports/kernel")
    (dest / "stage/vendor/oneplus").mkdir(parents=True)
    run(TOOLS / "kernel_inputs.py", dest / "stage", dest, dest / "reports")
    run(TESTS / "check_gki_symbols.py", gki, dest / "stage/vendor/oneplus/pjx110-kernel")
    run(TESTS / "check_module_signatures.py", dest)


if __name__ == "__main__":
    main(*(Path(arg).resolve() for arg in sys.argv[1:]))
