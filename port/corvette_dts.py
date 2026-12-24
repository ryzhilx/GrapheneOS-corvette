import argparse
from pathlib import Path
import subprocess
from sources import BASE, ONEPLUS, without_legacy_comments


def patch(top, *, thermal_trial=False):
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
    previous = original.replace(anchor, """    qcom,msm-id = <557 0x10000>, <577 0x10000>, <557 0x20000>, <577 0x20000>;
""" + anchor)
    trial = previous.rstrip() + """

&pmk8550_vadc {
	usb_con_therm_adc {
		qcom,adc-tm-type = <0>;
	};
	pm8550b_batt_therm {
		qcom,adc-tm-type = <0>;
	};
};
"""
    text = trial if thermal_trial else previous
    file = src / name
    current = file.read_text()
    clean = without_legacy_comments(current)
    if clean == text:
        return
    if clean not in (original, previous, trial):
        raise ValueError("Existing changes in " + name)
    file.write_text(current.replace(clean, text))
    print("Configured Pineapple revisions for project 23814, thermal trial:", thermal_trial)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("top", type=Path)
    parser.add_argument("--thermal-trial", action="store_true")
    args = parser.parse_args()
    patch(args.top.resolve(), thermal_trial=args.thermal_trial)
