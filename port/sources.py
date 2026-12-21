from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
REPOSITORY = "GrapheneOS-corvette"
TAG = "2026121600"
GRAPHENE = "b8bb8e751c76ff8cf8b99a8b5162a323df32327c"
LINEAGE = "8f999e214b9134cad51f34ff78ac62cb9c1db8a1"
UPSTREAM_DEVICE = {
    "device/oneplus/corvette": "9454918945ed3af6f3771c32cdc5f6066b2f8b98",
    "device/oneplus/sm8650-common": "dd990311fb058fddb6097688c4f068c000b65cdf",
}
BASE = {
    "device/oneplus/corvette": "5812c51b092ec0b6edd71c02ac9c07a899a934f9",
    "device/oneplus/sm8650-common": "6f909abf9387aeb447df5fa854c0662f5136b2b4",
    "hardware/oplus": "0bc7baf44929a5a44acae55cd22121b26ca5d91d",
    "kernel/oneplus/sm8650": "e32af4c2d9f565b9f8399a8398fe525f4cef33ff",
    "kernel/oneplus/sm8650-modules": "7cd4310011904c1cd4be951c85646c2923efed00",
    "kernel/oneplus/sm8650-devicetrees": "ea1120066bf6e220cd3382713ac6956a8c5d6e84",
}
ONEPLUS = {
    "device/oneplus/corvette": "e9a9645c36699960ed49636129733846d0df993a",
    "device/oneplus/sm8650-common": "f20b1c07da0987c5e275bb469e2cdf220cffb8d6",
    "hardware/oplus": "6eebcbcebce82d06a43dc0e3df6ceccfab95782b",
    "kernel/oneplus/sm8650": "4d50a1881f57b7e680ba7ec6053f8b5d8e3f744b",
    "kernel/oneplus/sm8650-modules": BASE["kernel/oneplus/sm8650-modules"],
    "kernel/oneplus/sm8650-devicetrees": "69c1f03f0752bf9bbff99324627a1c4904ec089c",
}
BRANCHES = {
    "device/oneplus/corvette": "device-corvette",
    "device/oneplus/sm8650-common": "device-sm8650-common",
    "hardware/oplus": "hardware-oplus",
    "kernel/oneplus/sm8650": "kernel-sm8650",
    "kernel/oneplus/sm8650-modules": "kernel-sm8650-modules",
    "kernel/oneplus/sm8650-devicetrees": "kernel-sm8650-devicetrees",
}


def local_manifest():
    root = HERE.parent
    tree = ET.parse(HERE / "corvette.xml")
    tree.find("remote[@name='corvette-local']").set("fetch", root.parent.as_uri().rstrip("/") + "/")
    projects = tree.findall("project[@remote='corvette-local']")
    if {p.get("path"): p.get("revision") for p in projects} != ONEPLUS:
        raise ValueError(f"Unexpected {REPOSITORY} revisions")
    refs = subprocess.check_output(["git", "-C", root, "for-each-ref", "--format=%(refname) %(objectname)",
                                    "refs/heads", "refs/remotes/origin"], text=True)
    tips = dict(line.split(" ", 1) for line in refs.splitlines())
    for p in projects:
        branch = BRANCHES[p.get("path")]
        head = "refs/heads/" + branch
        if p.get("name") != REPOSITORY or p.get("upstream") != head:
            raise ValueError("Unexpected project for " + branch)
        p.set("name", root.name)
        for ref in (head, "refs/remotes/origin/" + branch):
            if tips.get(ref) == p.get("revision"):
                p.set("upstream", ref)
                break
        else:
            raise ValueError("Missing pinned branch: " + branch)
    return ET.tostring(tree.getroot(), encoding="utf-8", xml_declaration=True)


def without_legacy_comments(text):
    text = re.sub(r"(?m)^(?:# |// |;; |<!-- |/\* )Modified for PJX110 on 2026-12-21\.(?: -->| \*/)?\n",
                  "", text, count=1)
    return re.sub(
        r"(?m)^[ \t]*(?:# (?:Experimental local GrapheneOS|Local development kernel|"
        r"Pineapple hardware modules|Block vendor fingerprint HAL|PJX110: oplus-fwk)|"
        r"// (?:PJX110 uses the |PJX110: the Hall driver|No eSIM policy on PJX110|"
        r"Settings runs with a per-user UID|Generated for the experimental PJX110)|"
        r"/\* PJX110: select the corresponding Pineapple EVA[^\n]*\*/)[^\n]*\n", "", text)


def pin(project):
    name = project.get("name")
    ref = project.get("revision", "lineage-24.0")
    result = subprocess.check_output(
        ["git", "ls-remote", "--exit-code", "--heads", "https://github.com/" + name + ".git", ref],
        env=dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never"), timeout=60)
    rev, branch = result.decode().strip().split()
    if not re.fullmatch("[a-f0-9]{40}", rev) or branch != "refs/heads/" + ref:
        raise ValueError((name, branch))
    project.attrib = dict(path=project.get("path"), name=name, remote="corvette-github",
                          revision=rev, upstream=branch)
    for child in list(project):
        if child.get("dest") not in {"device/qcom/sepolicy_vndr/SEPolicy.mk",
                                     "hardware/qcom-caf/sm8650/Android.bp"}:
            project.remove(child)
    return project


def generate(root):
    manifest = root / "sources/manifest"
    head = subprocess.check_output(["git", "-C", manifest, "rev-parse", "HEAD"]).decode().strip()
    if head != GRAPHENE:
        raise ValueError(head)
    subprocess.run(["git", "-C", manifest, "-c", "gpg.ssh.allowedSignersFile=" +
                    (root / "allowed_signers").as_posix(), "verify-tag", TAG], check=True)
    base = ET.parse(manifest / "default.xml")
    paths = {e.get("path", e.get("name")) for e in base.findall("project")}
    lineage = ET.fromstring(subprocess.check_output(["curl.exe", "-fsSL", "--max-time", "40",
        f"https://raw.githubusercontent.com/LineageOS/android/{LINEAGE}/snippets/lineage.xml"]))
    local = ET.Element("manifest")
    ET.SubElement(local, "remote", name="corvette-github", fetch="https://github.com/")
    ET.SubElement(local, "remote", name="corvette-local", fetch="file:///")
    for path, sha in ONEPLUS.items():
        ET.SubElement(local, "project", path=path, name=REPOSITORY,
                      remote="corvette-local", revision=sha, upstream="refs/heads/" + BRANCHES[path],
                      **{"clone-depth": "4" if path == "device/oneplus/corvette" else "3"})
    default = ET.fromstring(subprocess.check_output(["curl.exe", "-fsSL", "--max-time", "40",
        f"https://raw.githubusercontent.com/LineageOS/android/{LINEAGE}/default.xml"]))
    selected = [item for item in default.findall("project") if item.get("path") in
                {"hardware/nxp/nfc", "hardware/nxp/secure_element"}]
    if len(selected) != 2:
        raise ValueError("Missing NXP projects")
    for item in lineage.findall("project"):
        path = item.get("path")
        if path in {"tools/extract-utils", "prebuilts/extract-tools", "device/qcom/sepolicy",
                    "vendor/codeaurora/telephony", "device/lineage/sepolicy", "packages/resources/devicesettings",
                    "external/ant-wireless/hidl", "external/json-c",
                    "vendor/qcom/opensource/audio-hal/st-hal-ar-legacy",
                    "device/qcom/sepolicy_vndr/sm8650", "hardware/lineage/interfaces",
                    "hardware/lineage/compat", "hardware/qcom-caf/common", "hardware/qcom-caf/bootctrl",
                    "hardware/qcom-caf/thermal", "hardware/qcom-caf/wlan"} or (
                path.startswith(("hardware/qcom-caf/sm8650/", "vendor/qcom/opensource/"))
                and "legacy" not in path and not path.endswith(("/st-hal", "/fm", "/libfmjni"))):
            selected.append(item)
    with ThreadPoolExecutor(5) as pool:
        local.extend(pool.map(pin, selected))
    additions = [e.get("path") for e in local.findall("project")]
    if len(set(additions)) != len(additions) or paths.intersection(additions):
        raise ValueError("Duplicate project " + str(paths.intersection(additions)))
    ET.indent(local, space="  ")
    ET.ElementTree(local).write(HERE / "corvette.xml", encoding="utf-8", xml_declaration=True)
    print(len(paths), "upstream projects;", len(additions), "additional projects pinned")


if __name__ == "__main__":
    if sys.argv[1] == "local":
        Path(sys.argv[2]).write_bytes(local_manifest())
    else:
        generate(Path(sys.argv[1]).resolve())
