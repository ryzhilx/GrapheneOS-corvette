from pathlib import Path
import subprocess
import sys
from sources import ONEPLUS, without_legacy_comments


BP = """cc_library_headers {
    name: "generated_kernel_headers",
    vendor_available: true,
    recovery_available: true,
    export_include_dirs: ["extra", "extra/audio", "extra/display"],
}

cc_defaults {
    name: "generated_kernel_header_defaults",
    vendor_available: true,
    recovery_available: true,
    header_libs: ["generated_kernel_headers"],
    export_header_lib_headers: ["generated_kernel_headers"],
}
"""


def publish(top, build):
    for repo in ["kernel/oneplus/sm8650", "kernel/oneplus/sm8650-modules"]:
        sha = subprocess.check_output(["git", "-C", build / repo, "rev-parse", "HEAD"], text=True).strip()
        if sha != ONEPLUS[repo]:
            raise ValueError(repo)
    src = build / "out/sm8650/usr/include"
    dest = top / "vendor/oneplus/pjx110-uapi"
    for name in ("asm/unistd.h", "linux/msm_ipa.h", "linux/qti-smmu-proxy.h",
                 "audio/linux/msm_audio.h", "display/drm/sde_drm.h"):
        if not (src / name).is_file():
            raise ValueError("Missing exported header: " + name)
    files = {Path("include") / f.relative_to(src): f.read_bytes() for f in src.rglob("*.h")}
    bionic = top / "bionic/libc/kernel"
    system = [bionic / p for p in ("uapi", "uapi/asm-arm64", "android/uapi")]
    if not all(p.is_dir() for p in system):
        raise ValueError("Missing Android UAPI tree")
    extra = {}
    for path, data in files.items():
        name = path.relative_to("include")
        if not any((d / name).is_file() for d in system):
            extra[Path("extra") / name] = data
    if Path("extra/asm-generic/signal.h") in extra or Path("extra/linux/msm_ipa.h") not in extra:
        raise ValueError("Unexpected kernel header selection")
    bp = Path("Android.bp")
    old = BP.replace('"extra', '"include')
    prior = [{**files, bp: text.encode()} for text in
             (old, old.replace("generated_kernel_headers", "pjx110_kernel_uapi"))]
    files.update(extra)
    files[Path("Android.bp")] = BP.encode()
    if dest.exists():
        existing = {p.relative_to(dest): p.read_bytes() for p in dest.rglob("*") if p.is_file()}
        if bp in existing:
            existing[bp] = without_legacy_comments(existing[bp].decode()).encode()
        if existing in prior:
            for name, data in extra.items():
                path = dest / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            (dest / bp).write_bytes(files[bp])
        elif existing != files:
            raise ValueError("Unexpected local UAPI changes")
    else:
        for name, data in files.items():
            path = dest / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    print("ARM64 UAPI headers:", len(files) - len(extra) - 1, "additional headers:", len(extra))


if __name__ == "__main__":
    publish(*[Path(p).resolve() for p in sys.argv[1:]])
