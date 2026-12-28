#!/system/bin/sh
# Read-only. Do not copy application names, ANR traces or log messages.
set -eu
[ "$(getprop ro.product.device)" = corvette ] || exit 2
echo "Build: $(getprop ro.build.version.incremental), reason: $(getprop sys.boot.reason)"
awk '{print "Uptime (s):", $1}' /proc/uptime
# The cached list above HAL Ready can contain old readings.
dumpsys thermalservice | awk '
    /^IsStatusOverride:|^Thermal Status:|^HAL Ready:/ {print}
    /^Current temperatures from HAL:/ {live=1; next}
    /^Current cooling devices from HAL:/ {live=0; cooling=1; next}
    /^Temperature static thresholds/ {cooling=0}
    live && /Temperature\{/ {
        split($1,v,"="); temp=v[2]+0
        if (/mType=0,/ && (!ncpu++ || temp>cpu)) cpu=temp
        if (/mType=1,/ && (!ngpu++ || temp>gpu)) gpu=temp
        if (/mName=skin,/) skin=temp
        if (/mName=battery,/) bat=temp
        if (!/mStatus=0}/) throttled++
    }
    cooling && /CoolingDevice\{/ {total++; if (!/mValue=0,/) active++}
    END {
        if (!ncpu || !ngpu || skin=="" || bat=="" || !total) {
            print "Incomplete thermal dump"; exit 1
        }
        print "Current Celsius: CPU max",cpu,"GPU max",gpu,"skin",skin,"battery",bat
        print "Nonzero thermal statuses:",throttled+0,"active cooling devices:",active+0,"of",total
    }'
logcat -b events -d -v threadtime | awk '
    $6~/^thermal_changed:?$/ {thermal++; if (/,[3-6],[0-9]+\]/) severe++}
    $6~/^am_anr:?$/ {anr++}
    $6~/^am_crash:?$/ {crash++}
    $6~/^watchdog:?$/ {watchdog++}
    END {
        print "Retained events: thermal",thermal+0,"severe or higher",severe+0,
              "ANR",anr+0,"crash",crash+0,"watchdog",watchdog+0
    }'
dumpsys dropbox | awk '
    /^[0-9]+-[0-9]+-[0-9]+ / && $3=="SYSTEM_BOOT" {boot=$1 " " $2; delete n}
    boot && $3~/^(SYSTEM_TOMBSTONE|SYSTEM_LAST_KMSG|SYSTEM_RESTART|system_server_watchdog|system_server_crash|system_server_anr|system_app_anr|system_app_crash|data_app_anr|data_app_crash)$/ {n[$3]++}
    END {
        if (!boot) {print "No retained boot marker"; exit 1}
        print "DropBox since last retained SYSTEM_BOOT:",boot
        for (tag in n) print tag,n[tag]
    }'
