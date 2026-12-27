#!/system/bin/sh
# Run from an authorized adb shell on corvette. No capture, signing server or key export.
set -eu
[ "$(getprop ro.product.device)" = corvette ] || exit 2
failed=0
echo "Build: $(getprop ro.build.version.incremental), DTBO: $(getprop ro.boot.dtbo_idx)"
for name in vendor.oplus.hardware.performance.IPerformance \
            vendor.oplus.hardware.camera.aon.IAONService \
            vendor.qti.hardware.camera.aon.IAONService; do
    result=$(service check "$name/default")
    echo "$result"
    case "$result" in *": found") ;; *) failed=1 ;; esac
done

# Check Android's attention service separately from vendor AON registration.
# This cannot tell whether the camera firmware is streaming.
if ! dumpsys attention | awk '
    /^[[:space:]]*AttentionServicePackageName=/ {
        seen++
        if ($0 !~ /=null[[:space:]]*$/) configured++
    }
    END {
        if (seen != 1) { print "FAIL attention service configuration unavailable"; exit 1 }
        if (configured) { print "FAIL Android attention service configured"; exit 1 }
        print "OK Android attention service not configured"
    }
'; then
    failed=1
fi

# Public camera IDs and physical sensor slots are separate namespaces.
dumpsys media.camera | awk '
    /^Number of normal camera devices:/ { normal = $NF; print }
    /^== Camera HAL device .*static information:/ { device = $5 }
    /android.lens.facing / { facing = 1; next }
    facing {
        if ($0 ~ /FRONT/) { print "Front camera:", device; front++ }
        facing = 0
    }
    END { if (normal < 3 || !front) exit 1 }
' || { echo "FAIL camera enumeration"; failed=1; }

# Boot records can rotate out. Count matching errors without printing client data.
provider=$(pidof vendor.qti.camera.provider-service_64 || true)
case "$provider" in
    ""|*[!0-9]*) echo "Camera provider PID unavailable; AON log check skipped" ;;
    *)
        if lines=$(logcat -d --pid="$provider" -b main -b system -v brief '*:E' 2>/dev/null); then
            printf '%s\n' "$lines" | awk '
                tolower($0) ~ /aon/ {
                    if (tolower($0) ~ /fail|error|invalid|unable/) errors++
                }
                END { printf "AON errors in retained camera provider logs: %d\n", errors }
            '
            unset lines
        else
            echo "Camera provider logs unavailable"
        fi ;;
esac

# Separate opt-in because CSR generation invokes the secure hardware.
case "${1:-}" in
    "") sizes="" ;;
    csr) sizes=32 ;;
    csr-range) sizes="0 32 64" ;;
    *) echo "Usage: sh check_hal_runtime.sh [csr|csr-range]" >&2; exit 2 ;;
esac
for size in $sizes; do
    challenge=$(head -c "$size" /dev/urandom | base64 | tr -d '\r\n')
    [ "${#challenge}" = "$(( (size + 2) / 3 * 4 ))" ] || exit 2
    for instance in default strongbox; do
        # A successful command should return a non-empty base64 CSR. Never log it.
        if reply=$(cmd remote_provisioning csr --challenge "$challenge" "$instance" 2>/dev/null) &&
                [ -n "$reply" ] && printf '%s' "$reply" | base64 -d >/dev/null 2>&1; then
            echo "OK $instance local CSR (challenge bytes: $size)"
        else
            echo "FAIL $instance local CSR (challenge bytes: $size)"
            failed=1
        fi
        unset reply
    done
done
exit "$failed"
