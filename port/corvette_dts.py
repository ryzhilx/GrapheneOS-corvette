from pathlib import Path
import subprocess
import sys
from sources import BASE, ONEPLUS, without_legacy_comments


def patch(top):
    repo = "kernel/oneplus/sm8650-devicetrees"
    src = top / repo
    name = "oplus/corvette-23814-pineapple-overlay.dts"
    rev = subprocess.check_output(["git", "-C", src, "rev-parse", "HEAD"]).decode().strip()
    if rev != ONEPLUS[repo]:
        raise ValueError(rev)
    original = subprocess.check_output(["git", "-C", src, "show", BASE[repo] + ":" + name]).decode()
    anchor = "    oplus,project-id = <23814>;"
    if original.count(anchor) != 1:
        raise ValueError("Unexpected project")
    text = original.replace(anchor, """    qcom,msm-id = <557 0x10000>, <577 0x10000>, <557 0x20000>, <577 0x20000>;
""" + anchor)
    file = src / name
    if without_legacy_comments(file.read_text()) == text:
        return
    if file.read_text() != original:
        raise ValueError("Existing changes in " + name)
    file.write_text(text)
    print("Configured both Pineapple revisions for project 23814")


if __name__ == "__main__":
    patch(Path(sys.argv[1]).resolve())
