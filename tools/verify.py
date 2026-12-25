import json
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import oemcrypto
import xml.etree.ElementTree as ET
from donor import sha, OTA, COMMON, DEVICE, sources
from sources import GRAPHENE, HERE, MANIFEST, TAG


def require(ok, why):
    if not ok:
        raise ValueError(why)


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def check_resources(root, target):
    trees = {"android": ("frameworks-base", "core/res/res/values"),
             "com.android.systemui": ("frameworks-base", "packages/SystemUI/res/values"),
             "com.android.providers.settings": ("frameworks-base", "packages/SettingsProvider/res/values"),
             "com.android.settings": ("settings", "res/values")}
    built = json.loads((root / "out/pjx110-overlays/results.json").read_text())
    require(len(built) == 17, "Missing overlay APKs")
    for name, info in built.items():
        require(sha(root / "out/pjx110-overlays" / (name + ".apk")) == info["sha256"], name)
    verified = {}
    for package, (tree, prefix) in trees.items():
        keys = set()
        repo = root / "git" / (tree + ".git")
        for path in git(repo, "ls-tree", "-r", "--name-only", "HEAD", prefix).decode().splitlines():
            if path.endswith(".xml"):
                keys.update(item.get("name") for item in ET.fromstring(git(repo, "show", "HEAD:" + path))
                            if item.tag not in ("public", "java-symbol"))
        for manifest in (target / "device/oneplus").glob("*/overlay/*/AndroidManifest.xml"):
            name = manifest.parent.name
            owner = ET.parse(manifest).find("overlay").get("{http://schemas.android.com/apk/res/android}targetPackage")
            if owner == package and name in built:
                used = {item.attrib["name"] for xml in manifest.parent.glob("res/values*/*.xml")
                        for item in ET.parse(xml).getroot()}
                require(not used - keys, (name, used - keys))
                verified[name] = len(used)
    require(len(verified) >= 10, verified)
    print("Resource names:", sum(verified.values()), "matched in", len(verified), "overlays; APK digests:", len(built))
    return verified


def run(root):
    base = root / "sources/manifest"
    git(base, "-c", "gpg.ssh.allowedSignersFile=" + (root / "allowed_signers").as_posix(), "verify-tag", TAG)
    require(git(base, "rev-parse", TAG + "^{commit}").decode().strip() == GRAPHENE, TAG)
    projects = ET.fromstring(git(base, "show", GRAPHENE + ":default.xml")).findall("project")
    hardware = ET.parse(MANIFEST).findall("project")
    pins = {p.get("path", p.get("name")): p.get("revision") for p in projects + hardware}
    require(len(pins) == len(projects) + len(hardware), "Manifest path collision")
    require(all(re.fullmatch("[0-9a-f]{40}", x) for x in pins.values()), "Unpinned project")
    bare = {"packages/apps/Settings": "settings", "frameworks/base": "frameworks-base",
            "frameworks/native": "frameworks-native"}
    for path in pins:
        if path.startswith("kernel/oneplus/"):
            bare[path] = path.split("/")[-1]
    cached = {}
    for path, revision in pins.items():
        repo = root / "git" / (bare[path] + ".git") if path in bare else root / "sources" / path
        if path in bare or (repo / ".git").exists():
            require(git(repo, "rev-parse", "HEAD").decode().strip() == revision, path)
            cached[path] = revision
    print("Projects pinned:", len(projects), "+", len(hardware), "local revisions checked:", len(cached))
    target = root / "target"
    for repo in [DEVICE, COMMON]:
        require(git(target / repo, "rev-parse", "HEAD").decode().strip() == pins[repo], repo)
        git(target / repo, "-c", "core.autocrlf=false", "diff", "--check")
    product = target / DEVICE / "pjx110.mk"
    require(product.read_text() == git(product.parent, "show", "HEAD:" + product.name).decode(), "Stale product")
    require(product.name in (product.parent / "AndroidProducts.mk").read_text(), "Unregistered product")
    board = (target / COMMON / "BoardConfigCommon.mk").read_text()
    require("BOARD_AVB_ENABLE := true" in board and "--flags" not in board, "Check AVB settings")
    require("BOOT_SECURITY_PATCH := 2026-04-01" in board, "Donor patch date")
    require("add_firmware_proprietary_file=False" in (product.parent / "extract-files.py").read_text(),
            "Firmware inclusion")
    donor = json.loads((root / "donor/pjx110.json").read_text())
    require(OTA == donor["payload_sha256"] and len(donor["images"]) == 37, "Donor manifest")
    wanted = {name for p in (target / "device/oneplus").glob("*/proprietary-files*.txt")
              for name in sources(p.read_text())}
    wanted.add(oemcrypto.MEMBER)
    require(donor["files"].get(oemcrypto.MEMBER) == oemcrypto.LIBRARY, "OEMCrypto hash")
    require(wanted == set(donor["files"]), "Device trees and donor disagree")
    require(sha(root / "donor/pjx110.tar") == donor["tar_sha256"], "Donor archive changed")
    require(donor["tar_sha256"] in (HERE.parent / "scripts/linux.sh").read_text(), "Linux archive pin")
    with tarfile.open(root / "donor/pjx110.tar") as archive:
        names = archive.getnames()
        require(set(names) == wanted and len(names) == len(wanted), "Missing or duplicate files")
    print("Archive:", len(wanted), "files;", len([f for f in wanted if f.endswith(".apk")]), "APKs; SHA256 OK")
    dt = json.loads((root / "out/board/report.json").read_text())
    require(sha(root / "out/board/corvette-23814.dtbo") == dt["sha256"], "DTBO digest")
    stats = check_resources(root, target)
    result = {"grapheneos": TAG, "target": "pjx110-cur-userdebug", "cached": cached,
              "resource_names_checked": stats, "donor_files": len(wanted), "archive": donor["tar_sha256"],
              "dtbo": dt, "android_built": False, "flashable": False, "boot_tested": False}
    out = root / "out"
    if (out / "checkout.json").exists():
        checkout = json.loads((out / "checkout.json").read_text())
        require(checkout["head_revisions"] == pins and checkout["manifest"] == GRAPHENE and
                checkout["grapheneos"] == TAG, "Refresh Linux checkout report")
        result["linux_checkout"] = {"projects": len(pins), "report_sha256": sha(out / "checkout.json")}
        print("Linux checkout report:", len(pins), "revisions match both manifests")
    if (out / "android-config.json").exists():
        config = json.loads((out / "android-config.json").read_text())
        require(config["checked"].get("kernel") == "vendor/oneplus/pjx110-kernel/Image",
                "Full kernel inputs missing from product")
        require(set(config["settings"]) == {"qcom_wifi", "wifi", "wpa_supplicant_8", "qti_vibrator", "qtipower", "qtiaudio",
                                            "qtidisplay"}, "Unexpected hardware groups")
        result["android_config"] = config
        require(config["module_names_checked"] > 0 and config["gmscompat"]
                and set(config["excluded_app_modules"]) == {"QCC", "GmsCore", "Phonesky", "microG"},
                "Refresh Android module report")
        print("Android config report:", config["destinations"], "copy destinations;",
              config["module_names_checked"], "module names checked")
    if (out / "android-plan.json").exists():
        from checks.check_plan import OTA as partitions, LOCATIONS, GROUPS
        plan = json.loads((out / "android-plan.json").read_text())
        require(plan["plan_only"] and not plan["flashable"] and plan["test_key"]
                and not plan["rollback_safety_verified"], "Unexpected packaging status")
        require(plan["ota"] == partitions and plan["locations"] == LOCATIONS and plan["groups"] == GROUPS
                and plan["super_size"] == 16642998272, "Check A/B and AVB plan")
        firmware = {Path(p).stem for p in sources((target / DEVICE / "proprietary-firmware.txt").read_text())}
        require(len(firmware) == 25 and firmware.isdisjoint(partitions), "Firmware in OTA plan")
        result["packaging_plan"] = plan
        print("Packaging rules: 15 A/B partitions; all 25 firmware partitions excluded; test keys")
    if (out / "android-rro.json").exists():
        overlay = json.loads((out / "android-rro.json").read_text())
        require(overlay["test_key"] and not overlay["flashable"] and len(overlay["resources"]) == 30,
                "Unexpected Soong overlay report")
        require(overlay["certificate_sha256"] == "a40da80a59d170caa950cf15c18c454d47a39b26989d8b640ecd745ba71bf5dc",
                "Unexpected signer")
        result["soong_overlay"] = overlay
        print("Soong overlay report:", len(overlay["resources"]), "resources; Android test certificate")
    if (out / "android-overlays.json").exists():
        overlays = json.loads((out / "android-overlays.json").read_text())
        display = result["soong_overlay"]
        require(len(overlays) == 24 and "KeyHandlerResTarget" not in overlays
                and overlays["OPlusFrameworksResTarget"] == display,
                "Refresh both Soong overlay reports")
        for name, apk in overlays.items():
            require(apk["path"].endswith("/overlay/" + name + ".apk") and apk["test_key"]
                    and not apk["flashable"] and apk["certificate_sha256"] == display["certificate_sha256"]
                    and re.fullmatch("[0-9a-f]{64}", apk["apk_sha256"]) and apk["resources"], name)
        result["soong_overlays"] = overlays
        print("Signed overlay report:", len(overlays), "APKs;",
              sum(len(apk["resources"]) for apk in overlays.values()), "resource names")
    if (out / "android-hal.json").exists():
        from checks.check_hal import SERVICES, RECOVERY, LIBS
        hal = json.loads((out / "android-hal.json").read_text())
        expected = set(SERVICES) | {k + v for k, v in RECOVERY.items()}
        require(hal["partial"] and not hal["flashable"] and set(hal["services"]) == expected
                and set(hal["libraries"]) == set(LIBS) and hal["framework_matrix_entries"] > 0,
                "Unexpected HAL build report")
        for name, info in {**hal["services"], **hal["libraries"]}.items():
            require(re.fullmatch("[0-9a-f]{64}", info["sha256"]) and info["needed"], name)
        result["soong_hal"] = hal
        print("ARM64 HAL report:", len(expected), "services including", len(RECOVERY), "recovery variants")
    if (out / "android-connectivity.json").exists():
        from checks.check_connectivity import AUDIO, WIFI, LIBS as NETWORK_AUDIO_LIBS
        stack = json.loads((out / "android-connectivity.json").read_text())
        require(stack["partial"] and not stack["flashable"] and set(stack["services"]) == set(WIFI) | {AUDIO}
                and set(stack["libraries"]) == set(NETWORK_AUDIO_LIBS), "Unexpected Wi-Fi or audio report")
        for name, info in {**stack["services"], **stack["libraries"]}.items():
            require(re.fullmatch("[0-9a-f]{64}", info["sha256"]) and info["needed"], name)
        for name in ("libwifi-hal.so", "libwifi-hal-qcom.so"):
            require(stack["libraries"][name]["masked_mac_formats"] > 0, name)
        for name in ("libqtigefar.so", "vendor.qti.hardware.pal@1.0-impl.so"):
            require(not stack["donor_pal_consumers"][name]["missing"], name)
        result["soong_connectivity"] = stack
        print("Wi-Fi/audio report: 4 services; 8 libraries; masked Qualcomm MAC log formats")
    if (out / "android-radio.json").exists():
        from checks.check_radio import RADIO, LLNDK, DAEMON, DATA
        radio = json.loads((out / "android-radio.json").read_text())
        require(radio["source_only"] and not radio["flashable"] and not radio["runtime_tested"]
                and radio["mode"] == "dsds", "Radio report status")
        versions = {"android.hardware.radio." + k: v for k, (_, v) in RADIO.items()}
        require(radio["aidl"] == {**versions, "android.hardware.radio.config": 2}, "Radio AIDL versions")
        require(set(radio["llndk"]) == {lib + ".so" for lib in LLNDK}, "Radio LLNDK")
        bins = radio["binaries"]
        require({DAEMON, DATA} <= {b["path"] for b in bins.values()}, "Missing radio entry points")
        external = {name for b in bins.values() for name in b["needed"]} - bins.keys()
        require(external == radio["external_candidates"].keys() | radio["llndk"].keys(), "Radio dependencies")
        for lib, paths in radio["external_candidates"].items():
            require(len(paths) == 1 and paths[0] in ("vendor/lib64/" + lib, "odm/lib64/" + lib), lib)
        for name, info in bins.items():
            path = info["path"]
            require(path.endswith("/" + name) and path in donor["files"], name)
            if path == "vendor/lib64/libqms_client.so":
                require("libbinder_shim.so" in info["needed"] and re.fullmatch("[0-9a-f]{64}", info["sha256"]),
                        "Radio binder fixup")
            else:
                require(info["sha256"] == donor["files"][path], path)
        result["radio_sources"] = radio
        print("Radio source report: DSDS;", len(bins), "donor files;", len(external), "external dependencies")
    if (out / "android-policy.json").exists():
        policy = json.loads((out / "android-policy.json").read_text())
        require(policy["variant"] == "userdebug" and not policy["flashable"] and
                set(policy["policies"]) == {"odm/etc/selinux/precompiled_sepolicy", "recovery/root/sepolicy"},
                "Unexpected SELinux report")
        for name, info in policy["policies"].items():
            require(set(info["permissive"]) <= {"su"} and re.fullmatch("[0-9a-f]{64}", info["sha256"]), name)
        result["soong_policy"] = policy
        print("SELinux report: ODM and recovery; no permissive vendor domains")
    if (out / "linux-dt.json").exists():
        linux = json.loads((out / "linux-dt.json").read_text())
        require(not linux["missing"] and len(linux["tested"]) == 8, "Missing board variants")
        require(sha(out / "dtbo.unsigned.bin") == linux["unsigned_table"]["sha256"], "DTBO changed")
        result["linux_dtbo"] = linux
        print("Linux DTBO:", len(linux["tested"]), "tested combinations; unsigned table SHA256 OK")
    if (out / "vendor.json").exists():
        vendor = json.loads((out / "vendor.json").read_text())
        result["linux_vendor"] = vendor
        print("Linux vendor report:", sum(item["modules"] for item in vendor.values()), "named modules")
    if (out / "kernel/Image").exists():
        kernel = out / "kernel/Image"
        with kernel.open("rb") as f:
            require(f.read(60)[56:60] == b"ARMd", "Missing ARM64 image header")
        release = (kernel.parent / "kernel.release").read_text().strip()
        result["kernel"] = {"release": release, "sha256": sha(kernel), "bytes": kernel.stat().st_size}
        print("ARM64 kernel:", release, result["kernel"]["sha256"])
        if (kernel.parent / "modules-stage.json").exists():
            modules = json.loads((kernel.parent / "abi-all.json").read_text())
            staged = json.loads((kernel.parent / "modules-stage.json").read_text())
            require(modules["release"] == release == staged["release"], "Kernel release mismatch")
            require(not modules["issues"] and not modules["in_tree_only"], "Module ABI check failed")
            groups = modules["partitions"]
            used = set().union(*(g["load"] for g in groups.values()))
            require(all(not g["missing"] for g in groups.values()), "Incomplete module sets")
            require(used <= modules["modules"].keys() and len(used) == staged["unique_requested"],
                    "Module reports disagree")
            result["kernel"]["module_stage"] = staged
            result["kernel"]["symbol_checks"] = modules["symbol_checks"]
            print("Kernel reports:", len(modules["modules"]), "built;", len(used),
                  "selected;", modules["symbol_checks"], "symbol versions checked")
            inputs = kernel.parent / "android-inputs.json"
            if inputs.exists():
                published = json.loads(inputs.read_text())
                files = published["files"]
                require(published["release"] == release and files["Image"] == sha(kernel), "Android kernel")
                require(files["dtbo.bin"] == sha(out / "dtbo.unsigned.bin"), "Android DTBO")
                require(len([k for k in files if k.startswith("dtb/") and k.endswith(".dtb")]) == 4,
                        "Incorrect Android DTB count")
                for part, key in (("vendor_ramdisk", "recovery"), ("system_dlkm", "system_dlkm"),
                                  ("vendor_dlkm", "vendor_dlkm")):
                    expected = {part + "/" + f for f in groups[key]["load"]}
                    require(expected == {f for f in files if f.startswith(part + "/")}, part)
                require(published["gki_test_signed"] == len(groups["system_dlkm"]["load"]),
                        "GKI signature count")
                result["kernel"]["android_inputs"] = {"files": len(files), "sha256_report": sha(inputs),
                                                       "gki_test_signed": published["gki_test_signed"]}
                print("Android kernel input report:", len(files), "files;",
                      published["gki_test_signed"], "test-signed GKI modules")
    if (out / "android-recovery.json").exists():
        recovery = json.loads((out / "android-recovery.json").read_text())
        require(recovery["test_key"] and not recovery["flashable"] and not recovery["boot_tested"]
                and recovery["header"] == 4 and recovery["bytes"] == 104857600
                and recovery["entries"] > 0 and recovery["missing_services"] == {}
                and all(len(bytes.fromhex(recovery[k])) == 32 for k in ("sha256", "sepolicy")),
                "Refresh recovery image report and check init executables")
        result["recovery"] = recovery
        print("Recovery report:", recovery["entries"], "entries; test key; no missing init executables")
    if (out / "android-boot.json").exists():
        images = json.loads((out / "android-boot.json").read_text())
        boot, dtbo = images["boot"], images["dtbo"]
        require(images["partial"] and images["test_key"] and not images["flashable"]
                and not images["vbmeta_chain_verified"], "Unexpected boot verification state")
        require(boot["kernel"] == result["kernel"]["sha256"] and boot["header"] == 4
                and boot["bytes"] == 201326592 and boot["security_patch"] == "2026-04-01"
                and boot["algorithm"] == "SHA256_RSA4096" and boot["rollback_index"] == 1796428800,
                "Check boot image metadata")
        require(dtbo["payload"] == result["linux_dtbo"]["unsigned_table"]["sha256"]
                and dtbo["bytes"] == 25165824 and dtbo["algorithm"] == "NONE", "Check partial DTBO")
        init, vendor = images["init_boot"], images["vendor_boot"]
        require(init["bytes"] == 8388608 and vendor["bytes"] == 201326592
                and init["header"] == vendor["header"] == 4 and vendor["pagesize"] == 4096
                and init["algorithm"] == vendor["algorithm"] == "NONE", "Ramdisk image layout")
        require(all(re.fullmatch("[0-9a-f]{64}", init[p]) for p in ("init", "system/bin/snapuserd_ramdisk",
                "system/bin/modprobe", "system/bin/toolbox_ramdisk")), "First-stage binaries")
        require(vendor["fstab"] == sha(target / COMMON / "init/fstab.qcom")
                and vendor["modules.load"] == 123 and vendor["modules.load.recovery"] == 373
                and vendor["modules"] == vendor["dependencies_checked"] == 373 and vendor["elf_checked"] >= 4,
                "Vendor ramdisk metadata")
        result["soong_boot"] = images
        print("Partial boot report: boot v4, init_boot, vendor_boot (373 modules), DTBO; vbmeta chain unverified")
    if (out / "android-dlkm.json").exists():
        dlkm = json.loads((out / "android-dlkm.json").read_text())
        require(dlkm["partial"] and not dlkm["flashable"] and not dlkm["vbmeta_chain_verified"], "DLKM state")
        for partition, count in (("system_dlkm", 60), ("vendor_dlkm", 344)):
            part = dlkm[partition]
            require(part["verified_modules"] == part["load"] == count and part["bytes"] > 0
                    and re.fullmatch("[0-9a-f]{64}", part["sha256"]), partition)
        result["soong_dlkm"] = dlkm
        print("Partial EROFS reports: system_dlkm 60/60; vendor_dlkm 344/344")
    if (out / "android-full.json").exists():
        from checks.check_plan import OTA as partitions, LOCATIONS
        full = json.loads((out / "android-full.json").read_text())
        require(full["android_built"] and full["test_key"] and full["variant"] == "userdebug"
                and not full["flashable"] and not full["boot_tested"] and not full["rollback_safety_verified"]
                and full["vintf"] == "COMPATIBLE" and full["avb_locations"] == LOCATIONS
                and sorted(full["images_sha256"]) == partitions
                and all(len(bytes.fromhex(h)) == 32 for h in full["images_sha256"].values())
                and full["images_sha256"]["recovery"] == result["recovery"]["sha256"], "Full build report")
        result.update(android_built=True, full_build=full)
    if (out / "android-ota.json").exists():
        ota_report = json.loads((out / "android-ota.json").read_text())
        package = out / f"GrapheneOS-corvette-PJX110-17-2026121900-userdebug-TEST-{ota_report['sha256'][:8]}.zip"
        require(result["android_built"] and ota_report["test_key"] and not ota_report["flashable"]
                and not ota_report["boot_tested"] and not ota_report["rollback_safety_verified"]
                and sorted(ota_report["raw_sha256"]) == partitions
                and ota_report["metadata"]["pre-device"] == "corvette"
                and ota_report["metadata"]["ota-type"] == "AB"
                and not ota_report["recovery"]["missing_services"]
                and ota_report["recovery"]["sha256"] == ota_report["raw_sha256"]["recovery"]
                and package.stat().st_size == ota_report["bytes"] and sha(package) == ota_report["sha256"],
                "Check development OTA and Windows copy")
        result["development_ota"] = {"path": str(package), "sha256": ota_report["sha256"]}
        print("Verified Windows OTA copy:", package.name)
    (root / "out/status.json").write_text(json.dumps(result, indent=2))
    print(f"Offline checks passed. Android built: {result['android_built']}; flashable: false; boot tested: false")


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
