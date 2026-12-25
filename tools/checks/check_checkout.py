import json
from pathlib import Path
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from sources import GRAPHENE, TAG, local_manifest


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def check(top):
    manifests = top / ".repo/manifests"
    if git(manifests, "rev-parse", "HEAD") != GRAPHENE:
        raise ValueError("Unexpected manifest revision")
    base = ET.fromstring(git(manifests, "show", GRAPHENE + ":default.xml"))
    local = top / ".repo/local_manifests/corvette.xml"
    if local.read_bytes() != local_manifest():
        raise ValueError("Local manifest differs from the port")
    projects = base.findall("project") + ET.parse(local).findall("project")
    pins = {p.get("path", p.get("name")): p.get("revision") for p in projects}
    repo = shutil.which("repo") or str(Path.home() / ".local/bin/repo")
    paths = subprocess.check_output([repo, "list", "-p"], cwd=top, text=True)
    if len(pins) != len(projects) or set(pins) != set(paths.splitlines()):
        raise ValueError("Checkout paths do not match manifests")
    for path, sha in pins.items():
        if not (top / path / ".git").exists() or git(top / path, "rev-parse", "HEAD") != sha:
            raise ValueError("Unexpected revision: " + path)
    print("Verified project revisions:", len(pins))
    return {"grapheneos": TAG, "manifest": GRAPHENE, "head_revisions": pins}


if __name__ == "__main__":
    result = check(Path(sys.argv[1]).resolve())
    Path(sys.argv[2]).write_text(json.dumps(result, indent=2, sort_keys=True))
