import json
from pathlib import Path
import re
import sys


GROUPS = {"system": ["product", "system", "system_dlkm", "system_ext"],
          "vendor": ["odm", "vendor", "vendor_dlkm"]}
DYNAMIC = sorted(GROUPS["system"] + GROUPS["vendor"])
OTA = sorted(DYNAMIC + ["boot", "dtbo", "init_boot", "recovery", "vbmeta", "vbmeta_system",
                        "vbmeta_vendor", "vendor_boot"])
LOCATIONS = {"boot": 4, "dtbo": 3, "recovery": 1, "vbmeta_system": 2, "vbmeta_vendor": 5}
KEY = "external/avb/test/data/testkey_rsa4096.pem"


def check_board(board, fstab):
    if (not board["AbOtaUpdater"] or sorted(board["AbOtaPartitions"]) != OTA or
            board["AbOtaRadioPartitions"] or board["AbOtaBootloaderPartitions"]):
        raise ValueError("Unexpected OTA partition list")
    if not board["BoardAvbEnable"] or not board["ProductUseDynamicPartitions"]:
        raise ValueError("Check AVB and dynamic partitions")
    if board["BoardSuperPartitionSize"] != "16642998272" or board["BoardSuperPartitionGroups"] != {
            "qti_dynamic_partitions": {"GroupSize": "16638803968", "PartitionList": DYNAMIC}}:
        raise ValueError("Super partition geometry differs from PJX110")
    if set(board["ChainedVbmetaPartitions"]) != set(GROUPS):
        raise ValueError("Unexpected chained vbmeta groups")
    for group, parts in GROUPS.items():
        chain = board["ChainedVbmetaPartitions"][group]
        if (sorted(chain["Partitions"]) != parts or chain["Algorithm"] != "SHA256_RSA4096" or
                chain["Key"] != KEY or int(chain["RollbackIndexLocation"]) != LOCATIONS["vbmeta_" + group]
                or int(chain["RollbackIndex"]) != 1796428800):
            raise ValueError("Check development signing: " + group)
        for part in parts:
            row, = [line.split() for line in fstab.splitlines() if line.split()[:1] == [part]]
            fs = board["PartitionQualifiedVariables"][part]["BoardFileSystemType"]
            if row[1:3] != ["/" + part, fs] or not {
                    "slotselect", "logical", "first_stage_mount", "avb=vbmeta_" + group} <= set(row[4].split(",")):
                raise ValueError("Check first-stage mount: " + part)
    if not {"RUN_POSTINSTALL_odm=true", "POSTINSTALL_PATH_odm=bin/xbl_config_arb_check",
            "POSTINSTALL_OPTIONAL_odm=false"} <= set(board["AbOtaPostInstallConfig"]):
        raise ValueError("Missing mandatory ODM postinstall check")


def check_rules(lines):
    seen = set()
    for line in lines:
        if "META/ab_partitions.txt" in line:
            parts, = re.findall(r"for part in ([\w ]+); do[^;]*META/ab_partitions.txt", line)
            if sorted(parts.split()) != OTA:
                raise ValueError("Unexpected target-files partition list")
            seen.add("target_files")
        if "add_hash_footer" in line and "--partition_name dtbo " in line:
            if not all(token in line for token in ("--partition_size 25165824 ", "--algorithm SHA256_RSA4096 ",
                                                  "--key " + KEY + " ", "--rollback_index 1796428800 ")):
                raise ValueError("Check DTBO development signing")
            seen.add("dtbo")
        if "make_vbmeta_image " in line and "--chain_partition " in line:
            chains = re.findall(r"--chain_partition (\w+):(\d+):", line)
            direct = re.findall(r"--include_descriptors_from_image \S+/(\w+)\.img", line)
            if (sorted(chains) != sorted((k, str(v)) for k, v in LOCATIONS.items()) or
                    sorted(direct) != ["init_boot", "vendor_boot"] or "--flags" in line or
                    "--algorithm SHA256_RSA4096 --key " + KEY not in line):
                raise ValueError("Check root vbmeta command")
            seen.add("vbmeta")
    if seen != {"target_files", "dtbo", "vbmeta"}:
        raise ValueError(f"Incomplete packaging rules: {seen}")


def verify(top):
    out = top / "out"
    variables = json.loads((out / "soong/soong.pjx110.variables").read_text())
    board = variables["PartitionVarsForSoongMigrationOnlyDoNotUse"]
    check_board(board, (top / "device/oneplus/sm8650-common/init/fstab.qcom").read_text())
    with (out / "build-pjx110.ninja").open() as rules:
        check_rules(rules)
    print("Make/Soong rules: 15 A/B partitions, 7 logical mounts, 5 AVB locations, test-signed DTBO planned")
    return {"plan_only": True, "flashable": False, "test_key": True, "ota": OTA, "groups": GROUPS,
            "locations": LOCATIONS, "super_size": int(board["BoardSuperPartitionSize"]),
            "postinstall": board["AbOtaPostInstallConfig"], "rollback_safety_verified": False}


if __name__ == "__main__":
    result = verify(Path(sys.argv[1]).resolve())
    Path(sys.argv[2]).write_text(json.dumps(result, indent=2))
