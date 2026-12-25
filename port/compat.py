import hashlib
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from sources import BASE, without_legacy_comments


def camera_receiver(code):
    if hashlib.sha256(code.encode()).hexdigest() != "86c12786a168c20aa3acf95a0eadc430ea5718dc4d9dd01a022fd93de709359e":
        raise ValueError("Check CameraServiceProxy receiver lifecycle")
    start = code.index("    @VisibleForTesting\n    void updateBroadcastReceiver(")
    end = code.index("\n    }\n", start)
    return code[:start] + """    @Nullable private Context mProfileReceiverContext;

    @VisibleForTesting
    synchronized void updateBroadcastReceiver(@Nullable TargetUser from, TargetUser to) {
        int userId = to.getUserIdentifier();
        if (mProfileReceiverContext != null) {
            if (mProfileReceiverContext.getUserId() == userId) {
                return;
            }
            mProfileReceiverContext.unregisterReceiver(mIntentReceiver);
            mProfileReceiverContext = null;
        }
        if (userId == UserHandle.USER_SYSTEM) {
            return;
        }
        IntentFilter filter = new IntentFilter();
        filter.addAction(Intent.ACTION_MANAGED_PROFILE_ADDED);
        filter.addAction(Intent.ACTION_MANAGED_PROFILE_REMOVED);
        Context context = mContext.createContextAsUser(to.getUserHandle(), 0);
        context.registerReceiver(mIntentReceiver, filter);
        mProfileReceiverContext = context;""" + code[end:]


def camera_receiver_test(code):
    if hashlib.sha256(code.encode()).hexdigest() != "4f6aa522763247df5ea820bd4b139ec453d5c03e54ab56e0d930e4d7fa808147":
        raise ValueError("Check CameraServiceProxyTest receiver lifecycle")
    anchor = "        Context contextFrom = mockCreateContextAsUser(from);\n"
    code = code.replace(anchor, anchor + """        mProxy.updateBroadcastReceiver(null, from);
        mockCreateContextAsUser(from);
""")
    anchor = "        verifyContextUnregistered(contextFrom, receiver);\n"
    return code.replace(anchor, anchor + """        mProxy.updateBroadcastReceiver(to, to);
        verifyIntentFilterRegisteredAndGetReceiver(contextTo);
        TargetUser system = newTargetUser(UserHandle.USER_SYSTEM);
        Context systemContext = mockCreateContextAsUser(system);
        mProxy.updateBroadcastReceiver(to, system);
        verifyContextUnregistered(contextTo, receiver);
        org.mockito.Mockito.verifyNoInteractions(systemContext);
""").replace("        Context mockContext = mock(Context.class);", """        Context mockContext = mock(Context.class);
        doReturn(user.getIdentifier()).when(mockContext).getUserId();""")


def battery_current(code):
    anchor = "    if (!android::base::ParseInt(buf, &value)) return base::ErrnoError();\n"
    if code.count(anchor) != 1 or code.count('"%s/%s/current_now"') != 1:
        raise ValueError("Check BatteryMonitor current input")
    return code.replace(anchor, anchor + """    if (path == POWER_SUPPLY_SYSFS_PATH "/battery/current_now") {
        char device[PROPERTY_VALUE_MAX];
        property_get("ro.product.vendor.device", device, "");
        if (!strcmp(device, "corvette")) {
            if (__builtin_mul_overflow(value, -1000, &value)) {
                errno = ERANGE;
                return base::ErrnoError();
            }
        }
    }
""")


def le_audio_frames(code):
    if hashlib.sha256(code.encode()).hexdigest() != "67875e4732646be4ab02d60ae3ad627ae34efb2b8ca33b3ce675f0dad18a730b":
        raise ValueError("Check Bluetooth LC3 capability conversion")
    map_anchor = "static std::unordered_map<int32_t, uint16_t> octets_per_frame_map{"
    check = "octets_per_frame_map.find(octets_per_frame) == octets_per_frame_map.end()"
    if code.count(map_anchor) != 1 or code.count(check) != 2 or code.count("octets_per_frame_map[octets_per_frame]") != 2:
        raise ValueError("Check Bluetooth LC3 frame sizes")
    code = code.replace(check, "!supported_lc3_frame(sample_rate_hz, frame_duration_us, octets_per_frame)").replace(
        "octets_per_frame_map[octets_per_frame]", "static_cast<uint16_t>(octets_per_frame)")
    start = code.index(map_anchor)
    end = code.index("};\n", start) + len("};\n")
    if code[start:end].count("kLeAudioCodecFrameLen") != 6:
        raise ValueError("Check Bluetooth LC3 frame map")
    return code[:start] + """static bool supported_lc3_frame(int32_t, int32_t, int32_t octets) {
  // LC3 1.0 non-high-resolution accepts 20..400 octets per frame. Sampling
  // rate and frame duration are validated by the maps above.
  return octets >= 20 && octets <= 400;
}
""" + code[end:]


def apply(top):
    pins = {p.get("path"): p.get("revision") for p in
            ET.parse(Path(__file__).with_name("corvette.xml")).findall("project")}
    changes = {}
    previous = {}
    pins["bionic"] = "e1e67306b5636a10336722ae5f1f437f7cbf8eaf"
    pins["frameworks/native"] = "29ef5bb0d8a1f4448e844c8b4940764d53138d66"
    pins["build/soong"] = "0e53efb248683fa29cf12b68ccb7b891ede7513f"
    pins["hardware/qcom/wlan"] = "d505c0672c66e93a7b4fd8ba2c273a0e850c261b"
    pins["frameworks/base"] = "7bd69b2386513c122654246ce47ee84a3b73f0c0"
    pins["system/update_engine"] = "add1da47c5d14686d90a5576382ddfaf54289c40"
    pins["system/core"] = "d60ff1510b60750246f34d384f7bf184a3fcb34f"
    pins["packages/modules/Bluetooth"] = "5d63092a4ef9d163932a751f055192b1bf355272"

    def source(repo, name="Android.bp"):
        cmd = ["git", "-C", top / repo]
        if subprocess.check_output(cmd + ["rev-parse", "HEAD"], text=True).strip() != pins[repo]:
            raise ValueError(repo)
        text = subprocess.check_output(cmd + ["show", BASE.get(repo, "HEAD") + ":" + name], text=True)
        changes[top / repo / name] = text
        return text

    def remove(text, pattern, count):
        result, matches = re.subn(pattern, "", text, flags=re.M | re.S)
        if matches != count:
            raise ValueError(pattern)
        return result

    monitor = "healthd/BatteryMonitor.cpp"
    code = source("system/core", monitor)
    scan = "    for (const auto& chargerName : mChargerNames) {"
    if code.count(scan) != 1 or "updateChargerPresence(name, ty);" not in code:
        raise ValueError("Check USB charger discovery")
    changes[top / "system/core" / monitor] = code.replace(scan, """    if (mChargerNames.find("usb") == mChargerNames.end()) {
        char device[PROPERTY_VALUE_MAX];
        property_get("ro.product.vendor.device", device, "");
        if (!strcmp(device, "corvette")) {
            updateChargerPresence("usb");
        }
    }

""" + scan)
    previous[top / "system/core" / monitor] = [changes[top / "system/core" / monitor]]
    changes[top / "system/core" / monitor] = battery_current(changes[top / "system/core" / monitor])
    bt = "packages/modules/Bluetooth"
    le_audio = "system/audio_hal_interface/aidl/le_audio_software_aidl.cc"
    changes[top / bt / le_audio] = le_audio_frames(source(bt, le_audio))

    for path, transform in (
        ("services/core/java/com/android/server/camera/CameraServiceProxy.java", camera_receiver),
        ("services/tests/mockingservicestests/src/com/android/server/camera/CameraServiceProxyTest.java",
         camera_receiver_test),
    ):
        changes[top / "frameworks/base" / path] = transform(source("frameworks/base", path))

    brightness = ("packages/SettingsLib/DisplayUtils/src/com/android/settingslib/"
                  "display/BrightnessUtils.java")
    code = source("frameworks/base", brightness)
    for signature, body in [
        ("int convertGammaToLinear(int val, int min, int max)",
         "return Math.round(convertGammaToLinearFloat(val, min, max));"),
        ("float convertGammaToLinearFloat(int val, float min, float max)",
         """float x = MathUtils.constrain(val, GAMMA_SPACE_MIN, GAMMA_SPACE_MAX)
                    / (float) GAMMA_SPACE_MAX;
            return MathUtils.lerp(min, max, x * x);"""),
        ("int convertLinearToGammaFloat(float val, float min, float max)",
         """if (max <= min) return GAMMA_SPACE_MIN;
            float x = MathUtils.constrain(MathUtils.norm(min, max, val), 0f, 1f);
            return Math.round(GAMMA_SPACE_MAX * MathUtils.sqrt(x));"""),
    ]:
        anchor = "public static final " + signature + " {"
        if code.count(anchor) != 1:
            raise ValueError("Check brightness conversion: " + signature)
        code = code.replace(anchor, anchor + """
        if ("corvette".equals(android.os.Build.DEVICE)) {
            """ + body + """
        }""")
    changes[top / "frameworks/base" / brightness] = code

    phone = ("packages/SystemUI/pods/auth/biometrics/fingerprint/udfps/src/main/"
             "controller/PhoneUdfpsController.java")
    code = source("frameworks/base", phone)
    down = "        mOnFingerDown = true;\n        mFingerprintManager.onPointerDown("
    stop = "    private void unconfigureDisplay() {\n"
    if code.count(down) != 1 or code.count(stop) != 1:
        raise ValueError("Check optical UDFPS touch lifecycle")
    phone_path = top / "frameworks/base" / phone
    if hashlib.sha256(phone_path.read_bytes()).hexdigest() in (
            "8d7c349ff84f5c1466cf1db6fb5183687410674878cab0ebdf3788566e60af51",
            "c083cfb646caa09099bc270bfb6d8c8ab5f83abd46b173632c64195a94f83dfa",
            "ac944fbb2ed7e4d3f6432544b580a8eb7baa573f1de85fa1ff034d77413be140",
            "d2926dbf391cbe266bbed99731db15f9752676e79d00d59b5f9de06a0ac31848"):
        previous[phone_path] = [phone_path.read_text()]
    changes[phone_path] = code.replace(down, """        if (!mOnFingerDown && isOptical() && "corvette".equals(Build.DEVICE)) {
            showCorvetteSpot(mOverlay.getTouchOverlay());
        }
""" + down).replace(stop, """    private Runnable mRemoveCorvetteSpot;

    private void showCorvetteSpot(View view) {
        if (view == null || !view.isAttachedToWindow()) return;
        if (mRemoveCorvetteSpot != null) mRemoveCorvetteSpot.run();
        final Rect bounds = new Rect(mOverlayParams.getSensorBounds());
        if (bounds.isEmpty()) return;
        android.util.RotationUtils.rotateBounds(bounds,
                mOverlayParams.getNaturalDisplayWidth(), mOverlayParams.getNaturalDisplayHeight(),
                mOverlayParams.getRotation());
        if (!(view instanceof android.widget.FrameLayout)) return;
        final android.widget.FrameLayout parent = (android.widget.FrameLayout) view;
        final android.view.SurfaceView spot = new android.view.SurfaceView(view.getContext());
        final Runnable remove = () -> parent.removeView(spot);
        mRemoveCorvetteSpot = () -> view.post(remove);
        view.post(() -> {
            if (!view.isAttachedToWindow()) return;
            int[] origin = new int[2];
            view.getLocationOnScreen(origin);
            bounds.offset(-origin[0], -origin[1]);
            spot.setZOrderOnTop(true);
            spot.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            spot.getHolder().setFormat(android.graphics.PixelFormat.TRANSLUCENT);
            spot.getHolder().addCallback(new android.view.SurfaceHolder.Callback() {
                public void surfaceCreated(android.view.SurfaceHolder holder) {}
                public void surfaceDestroyed(android.view.SurfaceHolder holder) {}
                public void surfaceChanged(android.view.SurfaceHolder holder, int format,
                        int width, int height) {
                    android.graphics.Canvas c = holder.lockCanvas();
                    if (c == null) return;
                    try {
                        c.drawColor(0, android.graphics.PorterDuff.Mode.CLEAR);
                        android.graphics.Paint paint =
                                new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
                        paint.setColor(0xffffffe6);
                        c.drawOval(0, 0, width, height, paint);
                    } finally {
                        holder.unlockCanvasAndPost(c);
                    }
                }
            });
            android.widget.FrameLayout.LayoutParams lp = new android.widget.FrameLayout.LayoutParams(
                    bounds.width(), bounds.height(), android.view.Gravity.TOP | android.view.Gravity.LEFT);
            lp.leftMargin = bounds.left;
            lp.topMargin = bounds.top;
            parent.addView(spot, lp);
            view.postDelayed(remove, 2000);
        });
    }

""" + stop + """        if (mRemoveCorvetteSpot != null) {
            mRemoveCorvetteSpot.run();
            mRemoveCorvetteSpot = null;
        }
""")

    engine = "system/update_engine"
    control = "aosp/dynamic_partition_control_android.cc"
    code = source(engine, control)
    call = "  return GetSnapshotManager()->MapAllSnapshots(kMapSnapshotTimeout);"
    if (code.count(call) != 1 or code.count("recovery_fallback_to_direct_update_ = true;") != 1
            or "bool DynamicPartitionControlAndroid::MapAllPartitions() {" not in code):
        raise ValueError("Check Virtual A/B recovery mapping")
    changes[top / engine / control] = code.replace(call, """  if (IsRecovery() && recovery_fallback_to_direct_update_) {
    if (GetSnapshotManager()->GetUpdateState() != UpdateState::None ||
        mapped_devices_.empty()) {
      LOG(ERROR) << "Unexpected direct recovery update state";
      return false;
    }
    for (const auto& device : mapped_devices_) {
      if (GetState(device) != DmDeviceState::ACTIVE) {
        LOG(ERROR) << "Inactive direct recovery mapping: " << device;
        return false;
      }
    }
    LOG(INFO) << "Verified direct recovery mappings for postinstall";
    return true;
  }
""" + call)

    allow = "scripts/check_boot_jars/package_allowed_list.txt"
    packages = ["com.oplus." + suffix for suffix in """
        app content dynamicframerate evolution flexiblewindow graphics ims ims.stub
        inner.hardware.camera2.impl internal.evolution media multiuser nec orms orms.info
        os osense osense.eventinfo osense.task screenshot settings shoulderpressure uah
        uah.info uifirst util view wrapper.graphics wrapper.hardware.devicestate
        wrapper.os wrapper.view zoomwindow
    """.split()] + [
        "net.oneplus.odm", "oplus.app", "oplus.content.res", "org.codeaurora.internal",
        "vendor.oplus.hardware.cammidasservice.V1_0", "vendor.oplus.hardware.performance.V1_0",
    ]
    changes[top / "build/soong" / allow] = source("build/soong", allow) + (
        "\n" + "".join(re.escape(p) + "\n" for p in packages))

    native = "frameworks/native"
    h = "libs/gui/include/gui/Surface.h"
    cpp = "libs/gui/Surface.cpp"
    header = source(native, h)
    code = source(native, cpp)
    defaults = """            const sp<IBinder>& surfaceControlHandle = nullptr,
            std::optional<IGraphicBufferProducer::SurfaceConfig> surfaceConfig = std::nullopt);"""
    signature = """Surface::Surface(const sp<IGraphicBufferProducer>& bufferProducer, bool controlledByApp,
                 const sp<IBinder>& surfaceControlHandle"""
    if header.count(defaults) != 1 or code.count(signature) != 1:
        raise ValueError("Check libgui Surface ABI")
    changes[top / native / h] = header.replace(defaults, """            const sp<IBinder>& surfaceControlHandle = nullptr);
    explicit Surface(
            const sp<IGraphicBufferProducer>& bufferProducer, bool controlledByApp,
            const sp<IBinder>& surfaceControlHandle,
            std::optional<IGraphicBufferProducer::SurfaceConfig> surfaceConfig);""")
    changes[top / native / cpp] = code.replace(signature, signature + """)
      : Surface(bufferProducer, controlledByApp, surfaceControlHandle, std::nullopt) {}

""" + signature)

    fsgen = "fsgen/prebuilt_etc_modules_gen.go"
    code = source("build/soong", fsgen)
    if code.count("if strings.HasPrefix(destDir, etcInstallPath) {") != 1:
        raise ValueError("Unexpected prebuilt directory lookup")
    changes[top / "build/soong" / fsgen] = code.replace(
        "if strings.HasPrefix(destDir, etcInstallPath) {",
        "if isSubdirectory(etcInstallPath, destDir) {")

    bootimg = "filesystem/bootimg.go"
    code = source("build/soong", bootimg)
    marker = '\tcmd.FlagWithArg("--header_version ", headerVersion)\n'
    board = (top / "device/oneplus/sm8650-common/BoardConfigCommon.mk").read_text()
    if (code.count(marker) != 1 or "BOARD_KERNEL_BASE := 0x00000000\n" not in board or
            "BOARD_KERNEL_PAGESIZE := 4096\n" not in board):
        raise ValueError("Check PJX110 vendor_boot geometry")
    changes[top / "build/soong" / bootimg] = code.replace(marker, marker + '''
\tif b.bootImageType.isVendorBoot() && strings.HasPrefix(ctx.ModuleName(), "pjx110_generated_vendor_boot") {
\t\tcmd.FlagWithArg("--base ", "0x00000000")
\t\tcmd.FlagWithArg("--pagesize ", "4096")
\t}
''')
    creator = "fsgen/filesystem_creator.go"
    code = source("build/soong", creator)
    merge = 'recoveryName != "" && !ctx.DeviceConfig().BoardIncludeRecoveryRamdiskInVendorBoot() {'
    fragment = 'partitionType == "vendor_ramdisk_fragment_dlkm" && len(partitionVars.VendorRamdiskRecoveryKernelModulesLoad)'
    if code.count(merge) != 3 or code.count(fragment) != 1:
        raise ValueError("Check dedicated recovery and module lists")
    changes[top / "build/soong" / creator] = code.replace(merge, merge[:-1] +
        '&&\n\t\t\t(ctx.Config().DeviceProduct() != "pjx110" || ctx.DeviceConfig().BoardMoveRecoveryResourcesToVendorBoot()) {'
        ).replace(fragment,
        '(partitionType == "vendor_ramdisk_fragment_dlkm" || (partitionType == "vendor_ramdisk" && '
        'ctx.Config().DeviceProduct() == "pjx110")) && len(partitionVars.VendorRamdiskRecoveryKernelModulesLoad)')

    health = "vendor/qcom/opensource/healthd-ext"
    bp = source(health, "aidl/Android.bp")
    if 'overrides: ["charger"],' not in bp or 'name: "android.hardware.health-service.qti_recovery"' not in bp:
        raise ValueError("Check QTI charger service split")
    changes[top / health / "aidl/Android.bp"] = remove(bp, r'^    overrides: \["charger\.recovery"\],\n', 1)

    ipa = "hardware/qcom-caf/sm8650/data-ipa-cfg-mgr"
    offload = "ipacm/inc/IPACM_OffloadManager.h"
    header = source(ipa, offload)
    if header.count("#include <list>") != 1 or "std::vector<Prefix>" not in header or "#include <vector>" in header:
        raise ValueError("Check IPACM offload header")
    changes[top / ipa / offload] = header.replace("#include <list>", "#include <list>\n#include <vector>")

    pal = "hardware/qcom-caf/sm8650/audio/pal"
    listener = "utils/inc/ChargerListener.h"
    header = source(pal, listener)
    if header.count("#include <functional>\n#endif") != 1:
        raise ValueError("Check PAL callback declarations")
    changes[top / pal / listener] = header.replace(
        "#include <functional>\n#endif", "#endif\n#include <functional>\n#include <mutex>\n#include <thread>")
    client = "ipc/HwBinders/pal_ipc_client/src/pal_client_wrapper.cpp"
    code = source(pal, client)
    if code.count("#include <log/log.h>") != 1 or "std::mutex gLock;" not in code or "#include <mutex>" in code:
        raise ValueError("Check Qualcomm PAL client locking headers")
    changes[top / pal / client] = code.replace("#include <log/log.h>", "#include <log/log.h>\n#include <mutex>")
    primary = "hardware/qcom-caf/sm8650/audio/primary-hal"
    stream = "hal/inc/AudioStream.h"
    header = source(primary, stream)
    if header.count("#include <mutex>") != 1 or "#include <memory>" in header:
        raise ValueError("Check primary audio includes")
    changes[top / primary / stream] = header.replace("#include <mutex>", "#include <memory>\n#include <mutex>")

    wlan = "hardware/qcom-caf/wlan"
    platform_wlan = "hardware/qcom/wlan"
    bp = source(platform_wlan)
    if bp.count('        "wcn8850",\n') != 1 or bp.count("        board_wlan_chip: {\n") != 1:
        raise ValueError("Check platform Wi-Fi selection")
    changes[top / platform_wlan / "Android.bp"] = bp.replace(
        '        "wcn8850",\n', '        "wcn8850",\n        "qcwcn_caf",\n').replace(
        "        board_wlan_chip: {\n", """        board_wlan_chip: {
            qcwcn_caf: {
                whole_static_libs: ["//hardware/qcom-caf/wlan/qcwcn:libwifi-hal-qcom"],
                shared_libs: [
                    "//hardware/qcom-caf/wlan:libcld80211",
                    "libcrypto",
                    "libpasn",
                ],
            },
""")
    initiator = "qcwcn/wifi_hal/nan_pairing_initiator.cpp"
    code = source(wlan, initiator)
    for old, new in [
            ("NULL, WPA_KEY_MGMT_SAE, 0))", "NULL, WPA_KEY_MGMT_SAE, NULL, 0))"),
            ("pmksa_cache_flush(pmksa, NULL, NULL, 0, false);",
             "pmksa_cache_flush(pmksa, NULL, NULL, 0, false, NULL);")]:
        if code.count(old) != 1:
            raise ValueError("Check NAN pairing API")
        code = code.replace(old, new)
    changes[top / wlan / initiator] = code
    pairing = "qcwcn/wifi_hal/nan_pairing.cpp"
    code = source(wlan, pairing)
    callbacks = "nan_pairing_validate_custom_pmkid);"
    code, count = re.subn(r"(ptksa_cache_add\([^;]+?pasn_get_akmp\(pasn\))\);",
                          r"\1, pasn->auth_alg);", code)
    if count != 2 or code.count(callbacks) != 2:
        raise ValueError("Check PASN registration")
    changes[top / wlan / pairing] = code.replace(
        callbacks, "nan_pairing_validate_custom_pmkid, NULL, NULL);")
    prefix = "qcwcn/wpa_supplicant_8_lib/driver_cmd_nl80211"
    common, driver = prefix + "_common.h", prefix + ".c"
    header, code = source(wlan, common), source(wlan, driver)
    declarations = "struct wpa_driver_nl80211_data *drv;\nstruct i802_bss *bss;\n"
    marker = '#include "driver_cmd_nl80211_common.h"\n'
    if header.count(declarations) != 1 or code.count(marker) != 1:
        raise ValueError("Check qcwcn shared driver state")
    changes[top / wlan / common] = header.replace(declarations, declarations.replace("struct ", "extern struct "))
    changes[top / wlan / driver] = code.replace(marker, marker + "\n" + declarations)

    core = "vendor/qcom/opensource/core-utils-vendor"
    detector = "fwk-detect/Android.bp"
    bp = source(core, detector)
    root_include = '    include_dirs: [\n        ".",\n    ],'
    if bp.count(root_include) != 1 or not (top / core / "fwk-detect/vndfwk-detect.h").is_file():
        raise ValueError("Unexpected framework detector headers")
    changes[top / core / detector] = bp.replace(root_include, '    local_include_dirs: ["."],')

    vibrator = "vendor/qcom/opensource/vibrator"
    selector = "aidl/VibratorSelector/VibratorSelector.h"
    header = source(vibrator, selector)
    if header.count("#include <vector>") != 1 or "std::shared_ptr" not in header:
        raise ValueError("Unexpected vibrator selector header")
    changes[top / vibrator / selector] = header.replace(
        "#include <vector>", "#include <cstdint>\n#include <memory>\n#include <string>\n#include <vector>")

    display_hal = "hardware/qcom-caf/sm8650/display"
    display_product = "config/display-product.mk"
    product_code = source(display_hal, display_product)
    old_display = top / display_hal / display_product
    if hashlib.sha256(old_display.read_bytes()).hexdigest() == "65966fc3e07bcdae14a3160e473fe8f23f06d9129d7b3e85f23ddd07b8e19b31":
        previous[old_display] = [old_display.read_text()]
    hwc = "composer/hwc_display.cpp"
    code = source(display_hal, hwc)
    if code.count("#include <UdfpsExtension.h>") != 1 or code.count("UDFPS_DIM_LAYER_NAME") != 1:
        raise ValueError("Check Oplus display layer names")
    changes[top / display_hal / hwc] = code.replace(
        "#include <UdfpsExtension.h>", 'static constexpr char UDFPS_DIM_LAYER_NAME[] = "UdfpsDimLayer";')
    device_impl = "services/config/src/device_impl.h"
    header = source(display_hal, device_impl)
    if header.count("#include <shared_mutex>") != 1 or "std::recursive_mutex" not in header:
        raise ValueError("Unexpected display config header")
    changes[top / display_hal / device_impl] = header.replace(
        "#include <shared_mutex>", "#include <memory>\n#include <mutex>\n#include <shared_mutex>")
    cpuhint = "composer/cpuhint.h"
    header = source(display_hal, cpuhint)
    if "std::mutex" not in header or "#include <mutex>" in header:
        raise ValueError("Unexpected composer CPU hint header")
    changes[top / display_hal / cpuhint] = header.replace("#include ", "#include <mutex>\n#include ", 1)
    aidl = "composer/DisplayConfigAIDL.cpp"
    code = source(display_hal, aidl)
    if code.count("disp_type = HWC_DISPLAY_BUILTIN_2;") != 1:
        raise ValueError("Check QTI display type")
    changes[top / display_hal / aidl] = code.replace(
        "disp_type = HWC_DISPLAY_BUILTIN_2;", "disp_type = sdm::HWC_DISPLAY_BUILTIN_2;")

    settings = "packages/resources/devicesettings"
    bp = source(settings)
    if '"SettingsLibDefaults"' not in bp or '"org.lineageos.settings.resources"' not in bp:
        raise ValueError("Unexpected device settings library")
    changes[top / settings / "Android.bp"] = remove(bp, r'^    sdk_version: "current",\n', 1)

    lazy = "libs/android_runtime_lazy/Android.bp"
    changes[top / "frameworks/native" / lazy] = source("frameworks/native", lazy).replace(
        '        ":__subpackages__",', '        ":__subpackages__",\n        "//vendor:__subpackages__",')

    changes[top / "bionic/libc/Android.bp"] = source("bionic", "libc/Android.bp") + """
cc_library_shared {
    name: "libstdc++_vendor",
    vendor: true,
    compile_multilib: "64",
    stl: "none",
    srcs: [
        "bionic/__cxa_guard.cpp",
        "bionic/__cxa_pure_virtual.cpp",
        "bionic/new.cpp",
    ],
    local_include_dirs: ["."],
    include_dirs: ["bionic/libstdc++/include"],
    static_libs: ["libasync_safe"],
    system_shared_libs: ["libc"],
    version_script: ":libstdc++.arm64.map",
}
"""
    compat = "hardware/lineage/compat"
    bp = source(compat)
    for kind in ("full", "lite"):
        name = f"libprotobuf-cpp-{kind}-21.12-vendorcompat"
        if name not in (top / "prebuilts/misc/protobuf_vendorcompat/Android.bp").read_text():
            raise ValueError(name)
        if any(name in p.read_text() for p in (top / "vendor/oneplus").glob("*/Android.bp")):
            raise ValueError("Check ARM64 variant for " + name)
        bp = remove(bp, r'^cc_prebuilt_library_shared \{\n    name: "' + re.escape(name) + r'",.*?^\}\n', 1)
    previous[top / compat / "Android.bp"] = [bp]
    for name in ("libgui_shim_vendor", "libgui_buffer_shim_vendor", "libwfdservice_shim"):
        if any(name in p.read_text() for p in (top / "vendor/oneplus").glob("*/Android.bp")):
            raise ValueError("Check vendor dependency " + name)
        if name == "libwfdservice_shim":
            previous[top / compat / "Android.bp"].append(bp)
        bp = remove(bp, r'^cc_library(?:_shared)? \{\n    name: "' + name + r'",.*?^\}\n', 1)
    changes[top / compat / "Android.bp"] = bp

    iface = "hardware/lineage/interfaces"
    power = "power-libperfmgr/Android.bp"
    product = (top / "device/oneplus/sm8650-common/common.mk").read_text()
    if "android.hardware.power-service-qti" not in product or "lineage-libperfmgr" in product:
        raise ValueError("Check power service selection")
    changes[top / iface / power] = source(iface, power).split("soong_namespace {", 1)[0]

    oplus = "hardware/oplus"
    matrix = "vintf/device_framework_matrix.xml"
    xml = source(oplus, matrix)
    if xml.count("</compatibility-matrix>") != 1 or "vendor.lineage." in xml:
        raise ValueError("Check Oplus framework matrix")
    for service, interface in (("livedisplay", "IPictureAdjustment"), ("touch", "ITouchscreenGesture")):
        xml = xml.replace("</compatibility-matrix>", f"""    <hal format="aidl" optional="true">
        <name>vendor.lineage.{service}</name>
        <version>1</version>
        <interface>
            <name>{interface}</name>
            <instance>default</instance>
        </interface>
    </hal>
</compatibility-matrix>""")
    changes[top / oplus / matrix] = xml
    ids = "KmSetDeviceIds/Android.bp"
    bp = source(oplus, ids)
    providers = ["libminkdescriptor", "libqmi_cci", "libqmiservices"]
    vendor_bp = (top / "vendor/oneplus/sm8650-common/Android.bp").read_text()
    if (re.findall(r'^    name: "([^"]+)"', bp, re.M) != providers + ["KmSetDeviceIds"]
            or bp.count("cc_library_shared {") != 3 or bp.count("srcs:") != 1
            or "KmSetDeviceIds" in product):
        raise ValueError("Check Oplus device ID module selection")
    peripheral = "peripheral_utils/Android.bp"
    stub = source(pal, peripheral)
    changes[top / pal / peripheral] = remove(stub,
        r'\ncc_library_shared \{\n    name: "libPeripheralStateUtils",\n    vendor: true,\n\}\n', 1)
    changes[top / pal / "Android.bp"] = remove(source(pal),
        r' \+ select\(soong_config_variable\("ANDROID", "target_board_platform"\), \{\n'
        r'        "pineapple": \["libPeripheralStateUtils"\],\n        default: \[\],\n    \}\)', 1)
    for lib in providers + ["libPeripheralStateUtils"]:
        block, = [b for b in vendor_bp.split("\n}\n") if f'name: "{lib}",' in b]
        if "prefer: true," not in block or f'"proprietary/vendor/lib64/{lib}.so"' not in block:
            raise ValueError("Missing Qualcomm donor provider: " + lib)
    changes[top / oplus / ids] = bp.split("cc_library_shared {", 1)[0]
    slider = "packages/KeyHandler/Android.bp"
    bp = source(oplus, slider)
    if not bp.startswith('android_app {\n    name: "KeyHandler",') or bp.count("sh_binary {") != 1:
        raise ValueError("Check slider calibration rule")
    changes[top / oplus / slider] = bp[bp.index("sh_binary {"):]
    policy = "services/core/java/com/android/server/policy/PhoneWindowManager.java"
    code = source("frameworks/base", policy)
    injected = "        final boolean isInjected = (policyFlags & WindowManagerPolicyConstants.FLAG_INJECTED) != 0;\n"
    boot = "        mSideFpsEventHandler.onFingerprintSensorReady();\n"
    field = "    boolean mSystemBooted;\n"
    if any(code.count(marker) != 1 for marker in (field, injected, boot)):
        raise ValueError("Check PJX110 key policy integration points")
    changes[top / "frameworks/base" / policy] = code.replace(field, field + """
    private void updateCorvetteSlider() {
        try (FileReader state = new FileReader("/proc/tristatekey/tri_state")) {
            final int mode;
            switch (state.read()) {
                case '1': mode = AudioManager.RINGER_MODE_SILENT; break;
                case '2': mode = AudioManager.RINGER_MODE_VIBRATE; break;
                case '3': mode = AudioManager.RINGER_MODE_NORMAL; break;
                default: return;
            }
            if (state.read() != '\\n') return;
            AudioManager audio = mContext.getSystemService(AudioManager.class);
            if (audio != null && audio.getRingerModeInternal() != mode) {
                audio.setRingerModeInternal(mode);
            }
        } catch (IOException | RuntimeException e) {
            Slog.w(TAG, "Cannot apply alert slider position", e);
        }
    }

    private void scheduleCorvetteSlider() {
        com.android.internal.os.BackgroundThread.getHandler().post(this::updateCorvetteSlider);
    }
""").replace(injected, injected + """
        if (!isInjected && event.getKeyCode() == KeyEvent.KEYCODE_F3 && event.getScanCode() == 61
                && "corvette".equals(android.os.Build.DEVICE)) {
            final InputDevice slider = event.getDevice();
            if (slider != null && !slider.isExternal() && !slider.isVirtual()
                    && "oplus,hall_tri_state_key".equals(slider.getName())) {
                if (event.getAction() == KeyEvent.ACTION_DOWN && !event.isCanceled()) {
                    scheduleCorvetteSlider();
                }
                return 0;
            }
        }
""").replace(boot, boot + """        if ("corvette".equals(android.os.Build.DEVICE)) {
            scheduleCorvetteSlider();
        }
""")
    euicc = "packages/Euicc/Android.bp"
    bp = source(oplus, euicc)
    if (re.findall(r'^\s*name: "([^"]+)"', bp, re.M) != ["OplusEuicc", "EuiccPolicyOplus"]
            or '"EuiccPolicy",' not in bp or "OplusEuicc" in product):
        raise ValueError("Check Oplus eSIM policy selection")
    changes[top / oplus / euicc] = bp.split("phony {", 1)[0]
    fwk = source(oplus, "oplus-fwk/Android.bp")
    changes[top / oplus / "oplus-fwk/Android.bp"] = fwk.replace(
        'java_library {\n    name: "oplus-fwk",\n    installable: true,',
        'filegroup {\n    name: "pjx110-oplus-fwk-sources",\n    path: "src",')
    jar = top / "vendor/oneplus/pjx110-framework/Android.bp"
    jar_data = '''java_library {
    name: "oplus-fwk",
    installable: true,
    srcs: ["//hardware/oplus:pjx110-oplus-fwk-sources"],
    aidl: {
        include_dirs: ["hardware/oplus/oplus-fwk/src"],
    },
}
'''
    if jar.exists() and jar.read_text() != jar_data:
        raise ValueError("Unexpected local changes in " + str(jar))
    ncm = Path(__file__).with_name("NcmTetheringOverlay")
    target = top / "vendor/oneplus/pjx110-framework/NcmTetheringOverlay"
    assets = {target / name: (ncm / name).read_text() for name in
              ("Android.bp", "AndroidManifest.xml", "res/values/config.xml")}
    policy = "device/lineage/sepolicy"
    subset = "vendor/oneplus/pjx110-framework/sepolicy"
    assets[top / subset / "vendor/file_contexts"] = (
        r"/vendor/bin/hw/android\.hardware\.weaver2-service\.nxp  u:object_r:vendor_hal_weaver_default_exec:s0" + "\n")
    for overlay, key in [("FrameworksResCommon", "config_persistentDataPackageName"),
                         ("TelephonyResCommon", "platform_number_verification_package")]:
        path = f"overlay/qssi/{overlay}/res/values/config.xml"
        changes[top / oplus / path] = remove(source(oplus, path),
            rf'^    <!-- [^\n]+ -->\n    <string name="{key}">com\.google\.android\.gms</string>\n', 1)
    selected = {
        "public": ["te_macros", "attributes", "property.te"],
        "dynamic": ["service.te", "service_contexts", "file.te"] + [
            f"hal_lineage_{kind}.te" for kind in
            ("accessories", "health", "livedisplay", "powershare", "touch")],
        "vendor": ["property.te", "property_contexts"] + [f"hal_lineage_{kind}.te" for kind in
                   ("accessories_default", "health_default", "livedisplay_sysfs",
                    "powershare_default", "touch_default")],
    }
    for group, names in selected.items():
        for name in names:
            relative = f"common/{group}/{name}"
            assets[top / subset / group / name] = source(policy, relative)
            del changes[top / policy / relative]
    mapping = "private/compat/202504/202504.ignore.cil"
    upstream = source(policy, "common/" + mapping)
    del changes[top / policy / "common" / mapping]
    target_map = "sepolicy/qti/" + mapping
    cil = source(oplus, target_map)
    props = re.findall(r"^system_\w+_prop\((\w+)\)$", assets[top / subset / "public/property.te"], re.M)
    if (props != ["vendor_persist_nfc_prop", "usb_uvc_config_prop", "xtra_control_prop"]
            or any(upstream.split("))")[0].split().count(p) != 1 or p in cil for p in props)
            or cil.count("    vendor_persist_engineer_file))") != 1):
        raise ValueError("Check system_ext compatibility for new Lineage properties")
    changes[top / oplus / target_map] = cil.replace("    vendor_persist_engineer_file))",
        "".join(f"    {p}\n" for p in sorted(props)) + "    vendor_persist_engineer_file))")
    rules = "sepolicy/qti/SEPolicy.mk"
    changes[top / oplus / rules] = source(oplus, rules) + (
        f"\nSYSTEM_EXT_PUBLIC_SEPOLICY_DIRS += {subset}/public\n"
        f"BOARD_VENDOR_SEPOLICY_DIRS += {subset}/dynamic {subset}/vendor\n")
    idle = "sepolicy/qti/private/system_app.te"
    changes[top / oplus / idle] = remove(source(oplus, idle),
        r"^set_prop\(system_app, surfaceflinger_idle_timer_prop\)\n", 1)
    vendor_policy = "device/qcom/sepolicy_vndr/sm8650"
    for repo, path, domain in [
        ("device/qcom/sepolicy", "generic/private/qti-testscripts.te", "qti-testscripts"),
        (vendor_policy, "generic/vendor/test/vendor-qti-testscripts.te", "vendor-qti-testscripts"),
        (vendor_policy, "generic/vendor/test/pdt_app.te", "vendor_pdt_app"),
        (vendor_policy, "qva/vendor/test/aoncameraservice_app.te", "aoncameraservice_app"),
        (vendor_policy, "qva/vendor/test/vendor_logkit_app.te", "vendor_logkit_app"),
        (vendor_policy, "qva/vendor/test/vendor_cta_app.te", "vendor_cta_app"),
        (vendor_policy, "qva/vendor/test/hal_debugutils_default.te", "vendor_hal_debugutils_default"),
    ]:
        changes[top / repo / path] = remove(source(repo, path),
            rf"^[ \t]*permissive {re.escape(domain)};[ \t]*\n", 1)
    generic = "generic/vendor/common/hwservice_contexts"
    qva = "qva/vendor/common/hwservice_contexts"
    pattern = r"^com\.qualcomm\.qti\.imscmservice::IImsCmService[ \t]+u:object_r:vendor_hal_imsrcsd_hwservice:s0\n"
    if not re.search(pattern, source(vendor_policy, generic), re.M):
        raise ValueError("Missing generic IMS service context")
    changes[top / vendor_policy / qva] = remove(source(vendor_policy, qva), pattern, 1)
    for path, data in assets.items():
        if path.exists() and path.read_text() != data:
            if path.is_relative_to(target) and path.read_text() == without_legacy_comments(data):
                continue
            raise ValueError("Unexpected local changes in " + str(path))
    interfaces = source(oplus, "interfaces/Android.bp")
    start = interfaces.index('name: "vendor.oplus.hardware.subsys_imsrtp"')
    offset = interfaces.index("    backend: {\n", start) + len("    backend: {\n")
    changes[top / oplus / "interfaces/Android.bp"] = (
        interfaces[:offset] + "        rust: { enabled: false },\n" + interfaces[offset:])

    qcom = "hardware/qcom-caf/common"
    config = source(qcom, "BoardConfigQcom.mk")
    changes[top / qcom / "BoardConfigQcom.mk"] = config.replace(
        "PRODUCT_SOONG_NAMESPACES +=", "PJX110_QCOM_NAMESPACES +=") + """
ifneq ($(strip $(filter-out $(PRODUCT_SOONG_NAMESPACES),$(PJX110_QCOM_NAMESPACES))),)
$(error Missing PJX110 namespaces: $(filter-out $(PRODUCT_SOONG_NAMESPACES),$(PJX110_QCOM_NAMESPACES)))
endif
"""
    board_path = top / qcom / "BoardConfigQcom.mk"
    previous[board_path] = [changes[board_path]]
    changes[board_path] += """ifeq ($(TARGET_PRODUCT),pjx110)
$(call soong_config_set,qtidisplay,oplus_udfps,true)
endif
"""
    changes[top / qcom / "Android.bp"] = remove(source(qcom), r"^mkdir \{.*?^\}\n", 6)
    display = "vendor/qcom/opensource/commonsys-intf/display"
    bp = source(display)
    flags = re.findall(r'"-D(GRALLOC_HANDLE_HAS_[A-Z_]+)"', bp)
    if len(flags) != 3 or "UM_6_1_FAMILY := pineapple" not in (top / qcom / "qcom_defs.mk").read_text():
        raise ValueError("Unexpected gralloc ABI")
    changes[top / display / "Android.bp"] = remove(bp, r"^    export_cflags: .*?(?=^    export_include_dirs:)", 1)
    for name in ("gralloc/QtiGrallocPriv.h", "gralloc/gr_priv_handle.h"):
        text = source(display, name)
        if not all("#ifdef " + f in text for f in flags):
            raise ValueError(name)
        defines = "".join(f"#ifndef {f}\n#define {f} 1\n#endif\n" for f in flags)
        changes[top / display / name] = text.replace("#ifndef ", defines + "\n#ifndef ", 1)

    vendor_mk = top / "vendor/oneplus/sm8650-common/sm8650-common-vendor.mk"
    original_hash = "44607b262178380b9d6075ca0d950203f96ebb3ab88306966d4b74cf2067c40f"
    current = vendor_mk.read_bytes()
    product = current
    if hashlib.sha256(current).hexdigest() == original_hash:
        lines = current.splitlines(keepends=True)
        filtered = [s for s in lines if s.strip() != b"QCC \\" and b"com.qti.qcc.vendor_qcc.xml:" not in s]
        if len(lines) - len(filtered) != 2:
            raise ValueError("Check QCC package selection")
        product = b"".join(filtered)
    fragment = vendor_mk.parent / "proprietary/vendor/etc/vintf/manifest/android.hardware.drm-service.xml"
    if hashlib.sha256(fragment.read_bytes()).hexdigest() != "18afb08137f762a95e864925f6c1192910f0b4e8c40666747be04e11848bc515":
        raise ValueError("Recheck WFD-only fragment: " + str(fragment))
    if hashlib.sha256(product).hexdigest() == "8cf7fed60abb0143cc49503706f4e17ea121cd92ad7f088d6f6797ccdb3fcb84":
        product = b"".join(s for s in product.splitlines(keepends=True)
                           if s.strip() != b"android.hardware.drm-service.xml \\")
    if hashlib.sha256(product).hexdigest() != "a026562ed03bb65f54d5ab43520c274409a4e25f84bf8e150471387c785ca57e":
        raise ValueError("Local changes in " + str(vendor_mk))

    ltpo = "ltpo/src/com/crdroid/ltpo/oplus/LtpoSwitchProvider.kt"
    code = source(oplus, ltpo)
    bug = "        if (Binder.getCallingUid() != Process.SYSTEM_UID) {\n"
    fixed_import = "import android.os.Process\nimport android.os.UserHandle\n"
    fixed_check = "        if (UserHandle.getAppId(Binder.getCallingUid()) != Process.SYSTEM_UID) {\n"
    if code.count(bug) != 1 or code.count("import android.os.Process\n") != 1:
        raise ValueError("Check LTPO switch caller validation")
    changes[top / oplus / ltpo] = code.replace(
        "import android.os.Process\n", fixed_import).replace(bug, fixed_check)
    manifest = "ltpo/AndroidManifest.xml"
    code = source(oplus, manifest)
    version_old = 'android:versionCode="1"\n          android:versionName="1.0" >'
    version_new = 'android:versionCode="2"\n          android:versionName="1.0.1" >'
    if code.count(version_old) != 1:
        raise ValueError("Check LTPO manifest version")
    changes[top / oplus / manifest] = code.replace(version_old, version_new)

    for path, data in changes.items():
        original = subprocess.check_output(["git", "-C", path.parent, "show", "HEAD:./" + path.name], text=True)
        existing = path.read_text()
        if without_legacy_comments(existing) == data:
            changes[path] = existing
        elif existing not in (original, data, *previous.get(path, [])):
            raise ValueError("Local changes in " + str(path))
    for path, data in changes.items():
        if path.read_text() != data:
            path.write_text(data)
    if current != product:
        vendor_mk.write_bytes(product)
    if not jar.exists():
        jar.parent.mkdir(exist_ok=True)
        jar.write_text(jar_data)
    for path, data in assets.items():
        if not path.exists() or path.read_text() != data:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data)
    odm_rc = top / "vendor/oneplus/corvette/proprietary/odm/etc/init/hw/init.oplus.display.rc"
    if odm_rc.is_file():
        data = odm_rc.read_bytes()
        old = b"chmod 0666 /sys/kernel/oplus_display/hbm"
        new = b"chmod 0000 /sys/kernel/oplus_display/hbm"
        if old in data:
            data = data.replace(old, new)
            odm_rc.write_bytes(data)
        if old in odm_rc.read_bytes() or new not in odm_rc.read_bytes():
            raise ValueError("Check ODM HBM permissions: " + str(odm_rc))
    print("Adapted Soong hardware files:", len(changes))


if __name__ == "__main__":
    apply(Path(sys.argv[1]).resolve())
