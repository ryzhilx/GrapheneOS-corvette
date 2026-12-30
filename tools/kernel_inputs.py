import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

DTBO_THERMAL = "29eb404fb1f8080135203082285f0c8b9fef592a792e9e35cfbb67ce7d9760d8"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_signatures(modules, extract, cert_der, unsigned=None):
    with tempfile.TemporaryDirectory() as tmp:
        pem = Path(tmp) / "kernel.crt"
        body = Path(tmp) / "module"
        subprocess.run(["openssl", "x509", "-inform", "DER", "-out", pem], input=cert_der, check=True)
        for module in modules:
            body.write_bytes(subprocess.check_output(["perl", extract, "-0", module], stderr=subprocess.PIPE))
            if unsigned is not None and digest(body) != digest(unsigned / module.name):
                raise ValueError("Module body changed during signing: " + module.name)
            signature = subprocess.check_output(["perl", extract, "-s", module], stderr=subprocess.PIPE)
            result = subprocess.run(["openssl", "cms", "-verify", "-binary", "-inform", "DER",
                                     "-nointern", "-certfile", pem, "-CAfile", pem, "-purpose", "any",
                                     "-content", body, "-out", "/dev/null"], input=signature, stderr=subprocess.PIPE)
            if result.returncode:
                raise ValueError((module, result.stderr.decode()))
    fingerprint = hashlib.sha256(cert_der).hexdigest()
    print("Verified module signatures:", len(modules), "certificate SHA256:", fingerprint)
    return fingerprint


def publish(top, build, reports):
    out = build / "out/sm8650"
    release = (out / "include/config/kernel.release").read_text().strip()
    abi = json.loads((reports / "kernel/abi-all.json").read_text())
    staged = json.loads((reports / "kernel/modules-stage.json").read_text())
    dt = json.loads((reports / "linux-dt.json").read_text())
    dest = top / "vendor/oneplus/pjx110-kernel"
    if abi["issues"] or abi["in_tree_only"] or not release == abi["release"] == staged["release"]:
        raise ValueError("Invalid kernel ABI report")
    if dt["missing"] or len(dt["tested"]) != 8:
        raise ValueError("Incomplete board test")
    image = out / "arch/arm64/boot/Image"
    hardened = "-corvette-va48" in release
    config = set((out / ".config").read_text().splitlines())
    force_sig = "CONFIG_MODULE_SIG_FORCE=y" in config
    if force_sig and (not hardened or "CONFIG_MODULE_SIG_PROTECT=y" in config):
        raise ValueError("Expected a release kernel with mandatory module signatures")
    keys_dir = Path(os.environ.get("CORVETTE_RELEASE_KEYS", Path.home() / "corvette-release-keys"))
    signing_key = keys_dir / "kernel_modules.pem" if hardened else out / "certs/signing_key.pem"
    if hardened:
        expected = subprocess.check_output(["openssl", "x509", "-in", signing_key, "-outform", "DER"])
        if expected != (out / "certs/signing_key.x509").read_bytes():
            raise ValueError("Kernel module signing certificate mismatch")
    if digest(image) != digest(reports / "kernel/Image") or digest(out / ".config") != digest(reports / "kernel/.config"):
        raise ValueError("Kernel changed")
    dtbo = reports / "dtbo.unsigned.bin"
    if digest(dtbo) != dt["unsigned_table"]["sha256"] or digest(dtbo) != DTBO_THERMAL:
        raise ValueError("Expected verified thermal DTBO")
    selected = Path(staged["stage"])
    load = {k: set(v["load"]) for k, v in abi["partitions"].items()}
    if any(v["missing"] for v in abi["partitions"].values()) or not load["vendor_boot"] <= load["recovery"]:
        raise ValueError("Incomplete ramdisk")
    groups = {"system_dlkm": load["system_dlkm"], "vendor_dlkm": load["vendor_dlkm"],
              "vendor_ramdisk": load["recovery"]}
    if {k: len(v) for k, v in groups.items()} != staged["packaged"]:
        raise ValueError("Inconsistent module lists")
    requested = set.union(*groups.values())
    if (len(requested) != 522 or len(groups["system_dlkm"]) != 60 or
            "qmi_helpers.ko" not in groups["vendor_ramdisk"]):
        raise ValueError("Unexpected driver set")
    originals = {}
    for sub in ("sm8650", "sm8650-modules"):
        for path in (build / "out" / sub).rglob("*.ko"):
            if path.name in requested:
                if path.name in originals or digest(path) != abi["modules"][path.name]["sha256"]:
                    raise ValueError(path)
                originals[path.name] = path
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp) / "inputs"
        (root / "dtb").mkdir(parents=True)
        shutil.copyfile(image, root / "Image")
        shutil.copyfile(dtbo, root / "dtbo.bin")
        tree = Path(dt["source"])
        ufdt = Path(os.environ.get("CORVETTE_UFDT_OVERLAY",
                                   build / "host/libufdt/ufdt_apply_overlay"))
        if not ufdt.is_file():
            raise ValueError("Missing ufdt_apply_overlay: " + str(ufdt))
        for entry in dt["tested"]:
            base, overlay = tree / "merged" / entry["base"], tree / "merged" / entry["overlay"]
            result = Path(tmp) / "combined.dtb"
            subprocess.run([str(ufdt), base, overlay, result],
                           stdout=subprocess.DEVNULL, check=True)
            if digest(result) != entry["applied_sha256"]:
                raise ValueError(base)
            shutil.copyfile(base, root / "dtb" / base.name)
        if len(list((root / "dtb").glob("*.dtb"))) != 4:
            raise ValueError("Expected four Pineapple DTBs")
        signed = {}
        for part, files in groups.items():
            (root / part).mkdir()
            for name in sorted(files):
                target = root / part / name
                if name in signed:
                    # The same driver may appear in vendor_boot and vendor_dlkm.
                    if digest(selected / part / name) != digest(selected / "selected" / name):
                        raise ValueError("Different staged copies of " + name)
                    shutil.copyfile(signed[name], target)
                    continue
                subprocess.run(["llvm-strip-18", "--strip-debug", "-o", target, originals[name]], check=True)
                if digest(target) != digest(selected / part / name):
                    raise ValueError(name)
                if force_sig or part == "system_dlkm":
                    subprocess.run([out / "scripts/sign-file", "sha256", signing_key,
                                    out / "certs/signing_key.x509", target], check=True)
                    if subprocess.check_output(["/usr/sbin/modinfo", "-F", "sig_hashalgo", target]).strip() != b"sha256":
                        raise ValueError("Missing module signature: " + name)
                    signed[name] = target

        def hashes(folder):
            return {str(p.relative_to(folder)): digest(p) for p in sorted(folder.rglob("*")) if p.is_file()}

        if signed.keys() != (requested if force_sig else groups["system_dlkm"]):
            raise ValueError("Unexpected signed module set")
        cert_digest = verify_signatures(
            signed.values(), build / "kernel/oneplus/sm8650/scripts/extract-module-sig.pl",
            (out / "certs/signing_key.x509").read_bytes(), selected / "selected")
        files = hashes(root)
        if dest.exists():
            if hashes(dest) != files:
                raise ValueError("Existing kernel inputs differ; inspect before replacing")
        else:
            root.rename(dest)
        report = {"release": release, "files": files, "module_sig_force": force_sig,
                  "unique_signed": len(signed),
                  "gki_test_signed": 0 if hardened else len(groups["system_dlkm"]),
                  "gki_release_signed": len(groups["system_dlkm"]) if hardened else 0,
                  "gki_certificate_sha256": cert_digest, "flashable": False}
        (reports / "kernel/android-inputs.json").write_text(json.dumps(report, indent=2))
        print(release, "Android inputs:", len(files), "signed modules:", len(signed))


if __name__ == "__main__":
    publish(*(Path(p).resolve() for p in sys.argv[1:]))
