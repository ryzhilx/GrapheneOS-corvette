#!/system/bin/sh
# Run with `adb shell sh < tests/probe/check_port.sh` after flashing PJX110.
# Read-only. A working USB connection cannot prove that data stops at lock.
set -eu
test "$(getprop ro.product.device)" = corvette || exit 2
failed=0
check() {
    if [ "$2" = "$3" ]; then
        echo "OK $1: $2"
    else
        echo "FAIL $1: got '$2', expected '$3'"
        failed=1
    fi
}

check "USB overlay" "$(cmd overlay lookup --user 0 android android:bool/config_usbPortSecuritySupported)" true
mode=$(getprop sys.port_security_mode)
data=$(dumpsys usb | sed -n 's/^ *usb_data_status=//p')
case "$mode" in
    ports_enabled) check "USB data" "$data" enabled ;;
    ports_disabled|charging-only|charging-only_immediate)
        case "$data" in
            *force*) echo "OK USB data: $data" ;;
            *) echo "FAIL USB data: $mode / $data"; failed=1 ;;
        esac ;;
    *) echo "FAIL unknown USB policy: '$mode'"; failed=1 ;;
esac
for part in vendor odm; do
    for proc in xtra-daemon xtwifi-client xtwifi-inet-agent lowi-server; do
        state=$(grep -A2 "^PROCESS_NAME=$proc\$" "/$part/etc/izat.conf" |
            sed -n 's/^PROCESS_STATE=//p')
        expected=DISABLED
        if [ "$proc" = lowi-server ]; then expected=ENABLED; fi
        check "$part $proc launcher" "$state" "$expected"
    done
done
for lib in libqcc libqccdme libqccfileservice; do
    if [ -e "/system_ext/lib64/$lib.so" ]; then
        echo "FAIL unexpected $lib.so"
        failed=1
    fi
done
consent=$(settings get global corvette_xtra)
if [ "$consent" = 1 ]; then
    echo "XTRA allowed; service state: $(getprop init.svc.vendor.corvette-xtra)"
    if [ -n "$(pidof xtra-daemon || true)" ]; then
        check "XTRA service" "$(getprop init.svc.vendor.corvette-xtra)" running
    else
        echo "XTRA inactive; verify the service with GNSS enabled"
    fi
else
    check "XTRA process" "$(pidof xtra-daemon || true)" ""
fi
check "Weaver service" "$(service check android.hardware.weaver.IWeaver/default | sed 's/^.*: //')" found
# Keep identifying values inside awk. Ignore leading zeroes in protector IDs.
dumpsys lock_settings | awk '
    /LSKF-based SP protector ID:/ {
        id = tolower($NF); sub(/^(0x)?0*/, "", id)
        if (id != "") active["id:" id]++
    }
    /\.weaver$/ {
        id = tolower($NF); sub(/\.weaver$/, "", id); sub(/^0*/, "", id)
        weaver["id:" id] = 1
    }
    END {
        for (i in active) { n += active[i]; if (i in weaver) matched += active[i] }
        printf "Weaver: %d/%d active protectors matched\n", matched, n
        if (!n || n != matched) exit 1
    }' || failed=1
check "SELinux" "$(getenforce)" Enforcing
echo "Charge limit setting: $(settings get global battery_charge_limit)"
echo "Boot state: $(getprop ro.boot.verifiedbootstate)"
exit "$failed"
