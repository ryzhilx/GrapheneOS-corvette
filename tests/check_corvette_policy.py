"""Host tests for PJX110 charging, NFC, IZat and Oplus Performance."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from compat import disable_xtra
from checks.cne import CNE_XML, restrict_cne, verify_cne
from checks.qualcomm import QCC_APP_LIBS, disable_xtwifi, restrict_init, restrict_product, verify_diagnostics, verify_qualcomm


class PolicyTests(unittest.TestCase):
    def test_qcc_selection(self):
        mk = TOP / "vendor/oneplus/sm8650-common/sm8650-common-vendor.mk"
        result = restrict_product(mk.read_bytes())
        self.assertEqual(restrict_product(result), result)
        self.assertNotIn(b"diag-router", result)
        self.assertNotIn(b"vendor.qti.diag.rc", result)
        prefix = b"    vendor/oneplus/sm8650-common/proprietary/vendor/etc/init/"
        next_rc = prefix + b"vendor.qti.hardware.alarm-service.rc:"
        previous = result.replace(next_rc, prefix + b"vendor.qti.diag.rc:$(TARGET_COPY_OUT_VENDOR)/etc/init/vendor.qti.diag.rc \\\n" + next_rc)
        previous = previous.replace(b"    dspservice \\\n", b"    diag-router \\\n    dspservice \\\n")
        self.assertEqual(restrict_product(previous), result)
        agent = b"    libqcc_file_agent_sys \\\n"
        previous = previous.replace(agent, b"    libqcc \\\n" + agent +
                                  b"    libqccdme \\\n    libqccfileservice \\\n")
        self.assertNotEqual(previous, result)
        self.assertEqual(restrict_product(previous), result)
        names = {line.strip().removesuffix(b" \\").decode() for line in result.splitlines()}
        self.assertFalse(names & QCC_APP_LIBS)
        self.assertTrue({"libqcc_sdk", "libqcc_file_agent_sys", "qcc-vendor", "qms"} <= names)
        with self.assertRaises(ValueError):
            restrict_product(result + b"# unexpected change\n")

    def test_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            vendor = tree / "VENDOR/etc/init/hw"
            vendor.mkdir(parents=True)
            (vendor / "init.qcom.rc").write_bytes((TOP / "device/oneplus/sm8650-common/init/init.qcom.rc").read_bytes())
            odm = tree / "ODM/etc/init"
            odm.mkdir(parents=True)
            for device, name, count in (("sm8650-common", "init.network.rc", 5),
                                        ("corvette", "init.camera_process.rc", 3)):
                data = (TOP / "vendor/oneplus" / device / "proprietary/odm/etc/init" / name).read_bytes()
                result = restrict_init(name, data)
                self.assertEqual(restrict_init(name, result), result)
                self.assertEqual(result.count(b" 0770 "), count)
                self.assertNotIn(b"0777", result)
                self.assertNotIn(b"diag_mdlog", result)
                self.assertNotIn(b"suid_dumpable", result)
                if name == "init.network.rc":
                    self.assertIn(b"write /sys/bus/coresight/reset_source_sink 1", result)
                    self.assertNotRegex(result, rb"(?:chmod|chown).*?/sys/bus/coresight/")
                with self.assertRaises(ValueError):
                    restrict_init(name, result + b"\n")
                (odm / name).write_bytes(result)
            verify_diagnostics(tree)
            for path in ("VENDOR/bin/diag-router", "VENDOR/etc/init/vendor.qti.diag.rc", "VENDOR/bin/diag_mdlog"):
                extra = tree / path
                extra.parent.mkdir(parents=True, exist_ok=True)
                extra.touch()
                with self.assertRaisesRegex(ValueError, "diagnostic component"):
                    verify_diagnostics(tree)
                extra.unlink()

    def test_qualcomm_release(self):
        src = TOP / "vendor/oneplus/sm8650-common/proprietary"
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            for part in ("odm", "vendor"):
                path = tree / part.upper() / "etc/izat.conf"
                path.parent.mkdir(parents=True)
                data = disable_xtra((src / part / "etc/izat.conf").read_bytes())
                data = disable_xtwifi(part, data)
                path.write_bytes(data)
                for proc in ("xtwifi-client", "xtwifi-inet-agent", "xtra-daemon"):
                    self.assertIn(f"PROCESS_NAME={proc}\nPROCESS_ARGUMENT=\nPROCESS_STATE=DISABLED\n".encode(), data)
                self.assertIn(b"PROCESS_NAME=lowi-server\nPROCESS_ARGUMENT=\nPROCESS_STATE=ENABLED\n", data)
            for name in ("vendor/bin/qcc-vendor", "vendor/lib64/libqcc_sdk.so",
                         "system_ext/lib64/libqcc_file_agent_sys.so", "vendor/bin/qms",
                         "vendor/bin/lowi-server", "vendor/bin/xtra-daemon"):
                part, rel = name.split("/", 1)
                dst = tree / part.upper() / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.symlink_to(src / name)
            verify_qualcomm(tree)
            for name in QCC_APP_LIBS:
                extra = tree / "SYSTEM_EXT/lib64" / (name + ".so")
                extra.touch()
                with self.assertRaisesRegex(ValueError, "Unexpected QCC"):
                    verify_qualcomm(tree)
                extra.unlink()
            prop = tree / "VENDOR/build.prop"
            prop.write_text("persist.backup.ntpServer=0.pool.ntp.org\n")
            with self.assertRaisesRegex(ValueError, "backup NTP"):
                verify_qualcomm(tree)
            prop.unlink()
            path.write_bytes(data.replace(b"GTP_MODE=DISABLED", b"GTP_MODE=ENABLED"))
            with self.assertRaisesRegex(ValueError, "IZat"):
                verify_qualcomm(tree)

    def test_cne_defaults(self):
        vendor = TOP / "vendor/oneplus/sm8650-common/proprietary/vendor"
        data = (vendor / CNE_XML).read_bytes()
        restricted = restrict_cne(data)
        self.assertEqual(restricted, restrict_cne(restricted))
        self.assertNotIn(b"PACKAGE_USAGE_STATS", restricted)
        with self.assertRaises(ValueError):
            restrict_cne(data + b"\n")
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            xml = tree / "VENDOR" / CNE_XML
            xml.parent.mkdir(parents=True)
            xml.write_bytes(restricted)
            (tree / "VENDOR/bin").mkdir()
            (tree / "VENDOR/bin/cnd").write_bytes((vendor / "bin/cnd").read_bytes())
            verify_cne(tree)
            extra = xml.with_name("other.xml")
            extra.write_text('<exceptions><exception package="com.qualcomm.qti.cne">'
                             '<permission name="android.permission.PACKAGE_USAGE_STATS"/>'
                             '</exception></exceptions>')
            with self.assertRaisesRegex(ValueError, "usage statistics grant"):
                verify_cne(tree)
            extra.unlink()
            (tree / "VENDOR/build.prop").write_text("persist.vendor.mwqem.enable=1\n")
            with self.assertRaisesRegex(ValueError, "MWQEM override"):
                verify_cne(tree)

    def test_charge_property(self):
        source = (TOP / "frameworks/base/services/core/java/com/android/server/BatteryService.java").read_text()
        contexts = (TOP / "hardware/oplus/sepolicy/qti/private/property_contexts").read_text()
        policy = (TOP / "vendor/oneplus/pjx110-framework/sepolicy/private/charge.te").read_text()
        self.assertIn('"sys.corvette.charge_paused"', source)
        self.assertRegex(contexts, r"(?m)^sys\.corvette\.charge_paused\s+u:object_r:corvette_charge_prop:s0 exact bool$")
        self.assertIn("system_internal_prop(corvette_charge_prop)", policy)
        self.assertIn("set_prop(system_server, corvette_charge_prop)", policy)

    def test_performance_access(self):
        source = (TOP / "hardware/oplus/aidl/performance/Performance.cpp").read_text()
        paths = {"ddr", "ufs", "ufs_version", "ufsplus_status"}
        self.assertEqual(set(re.findall(r'readDeviceInfo\("/proc/devinfo/(\w+)"\)', source)), paths)
        vendor = TOP / "vendor/oneplus/pjx110-framework/sepolicy/vendor"
        contexts = (vendor / "genfs_contexts").read_text()
        labels = dict(re.findall(r"^genfscon proc /devinfo/(\w+)\s+u:object_r:(\w+):s0$",
                                 contexts, re.M))
        target = "vendor_proc_corvette_memory_info"
        self.assertEqual({name for name, label in labels.items() if label == target}, paths)
        self.assertNotEqual(labels["ddr_type"], target)
        policy = (TOP / "hardware/oplus/sepolicy/qti/vendor/hal_oplus_performance_aidl.te").read_text()
        self.assertIn(f"allow hal_oplus_performance_aidl {target}:file {{ getattr open read }};", policy)
        self.assertNotIn("rw_dir_file", policy)

    def test_uicc_restore(self):
        source = (TOP / "hardware/nxp/nfc/snxxx/halimpl/hal/phNxpNciHal_extOperations.cc").read_text()
        start = source.index("NFCSTATUS phNxpNciHal_restore_uicc_params() {")
        method = source[start:source.index("\n}", start) + 2]
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp) / "restore.cpp"
            test.write_text("""#include <cassert>
#include <vector>
#define IS_CHIP_TYPE_L(chip) false
#define NXPLOG_NCIHAL_E(...)
using NFCSTATUS = int;
constexpr int NFCSTATUS_SUCCESS = 0;
enum Slot { EEPROM_UICC1_SESSION_ID, EEPROM_UICC2_SESSION_ID, EEPROM_UICC_HCI_CE_STATE };
std::vector<unsigned char> uicc1HciParams, uicc2HciParams, uiccHciCeParams;
int results[3] = {0, 0, 0};
int phNxpNciHal_set_uicc_hci_params(std::vector<unsigned char>&, int, Slot slot) {
    return results[slot];
}
""" + method + """
int main() {
    assert(phNxpNciHal_restore_uicc_params() == 0);
    uicc1HciParams = uicc2HciParams = uiccHciCeParams = {1};
    results[0] = 7;
    results[1] = 8;
    assert(phNxpNciHal_restore_uicc_params() == 7);
    assert(!uicc1HciParams.empty() && !uicc2HciParams.empty() && uiccHciCeParams.empty());
    results[0] = results[1] = 0;
    assert(phNxpNciHal_restore_uicc_params() == 0);
    assert(uicc1HciParams.empty() && uicc2HciParams.empty());
}
""")
            subprocess.run(["c++", "-std=c++17", str(test), "-o", "restore"], cwd=tmp, check=True)
            subprocess.run(["./restore"], cwd=tmp, check=True)

    def test_xtra_only(self):
        on = b"PROCESS_ARGUMENT=\nPROCESS_STATE=ENABLED\n"
        other = b"PROCESS_NAME=other\n" + on
        xtra = b"PROCESS_NAME=xtra-daemon\n" + on
        expected = other + xtra.replace(b"ENABLED", b"DISABLED") + other
        self.assertEqual(disable_xtra(other + xtra + other), expected)
        self.assertEqual(disable_xtra(expected), expected)
        for invalid in (other, xtra * 2, xtra.replace(b"ENABLED", b"UNKNOWN")):
            with self.assertRaises(ValueError):
                disable_xtra(invalid)

    def test_charge_vote(self):
        # Exercise the actual Java implementation against a temporary file.
        source = (TOP / "frameworks/base/services/core/java/com/android/server/BatteryService.java").read_text()
        start = source.index("    private void applyCorvetteChargeLimit()")
        method = source[start:source.index("\n    }", start) + 6]
        method = method.replace('"/sys/devices/virtual/oplus_chg/battery/mmi_charging_enable"', "file")
        method = method.replace("android.os.FileUtils.readTextFile(node.toFile(), 16, null)",
                                "java.nio.file.Files.readString(node)")
        method = method.replace("BatteryChargeLimit.isChargeLimitEnabled(mContext)", "enabled")
        method = method.replace("BatteryChargeLimit.CHARGE_LEVEL", "80")
        method = method.replace("mCorvetteChargeHandler.removeCallbacks(mCorvetteChargeUpdate);",
                                "retry = false;")
        method = method.replace("mCorvetteChargeHandler.postDelayed(mCorvetteChargeUpdate, 30000);",
                                "retry = true;")
        method = method.replace('Slog.e(TAG, "Cannot apply OnePlus charge limit", e);', "")
        with tempfile.TemporaryDirectory() as tmp:
            test = Path(tmp) / "ChargeTest.java"
            test.write_text("""import java.nio.file.*;
class ChargeTest {
    static class SystemProperties {
        static boolean paused;
        static boolean getBoolean(String name, boolean fallback) { return paused; }
        static void set(String name, String value) { paused = "1".equals(value); }
    }
    boolean enabled = true, retry;
    String file = "vote";
    int mCorvetteBatteryLevel;
""" + method + """
    void step(int level, String expected) throws Exception {
        mCorvetteBatteryLevel = level;
        applyCorvetteChargeLimit();
        if (!Files.readString(Path.of(file)).equals(expected)) throw new AssertionError(level);
    }
    public static void main(String[] args) throws Exception {
        var t = new ChargeTest();
        Files.writeString(Path.of(t.file), "1");
        t.step(79, "1");
        t.step(80, "0");
        if (!SystemProperties.paused) throw new AssertionError("missing ownership");
        t = new ChargeTest(); // same boot, new service
        t.step(79, "0");
        t.step(78, "1");
        if (SystemProperties.paused) throw new AssertionError("stale ownership");
        t.step(93, "0");
        t.enabled = false;
        t.step(-1, "1"); // the user can turn off the limit without a fresh reading
        Files.writeString(Path.of(t.file), "0");
        t.step(76, "0"); // pre-existing MMI block, limit disabled
        t.enabled = true;
        t.step(85, "0");
        t.step(78, "0");
        if (SystemProperties.paused) throw new AssertionError("claimed another MMI vote");
        Files.writeString(Path.of(t.file), "1");
        t.step(101, "1");
        Files.writeString(Path.of(t.file), "?");
        t.step(80, "?");
        if (!t.retry) throw new AssertionError("no retry");
    }
}
""")
            subprocess.run([TOP / "prebuilts/jdk/jdk21/linux-x86/bin/java", test], cwd=tmp, check=True)


if __name__ == "__main__":
    TOP = Path(sys.argv.pop(1)).resolve()
    unittest.main()
