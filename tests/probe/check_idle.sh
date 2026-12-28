#!/system/bin/sh
# Read-only. Filter on device; no package names, raw history or UID list.
set -eu
[ "$(getprop ro.product.device)" = corvette ] || exit 2
echo "Build: $(getprop ro.build.version.incremental)"
echo "Sleep mode: $(cat /sys/power/mem_sleep 2>/dev/null || echo unavailable)"
echo "Charge limit setting: $(settings get global battery_charge_limit)"
dumpsys battery | awk '/^  (AC powered|USB powered|Wireless powered|level|temperature|Charge counter):/'
dumpsys batterystats --power-profile | awk '/^ *battery.capacity=/'
dumpsys batterystats --charged | awk '
function seconds(value,    i,a,n,x,total) {
    n=split(value,a,/ +/)
    for(i=1;i<=n;i++) {
        x=a[i]
        if(x~/^[0-9]+ms$/)total+=x/1000
        else if(x~/^[0-9]+s$/)total+=x+0
        else if(x~/^[0-9]+m$/)total+=x*60
        else if(x~/^[0-9]+h$/)total+=x*3600
        else if(x~/^[0-9]+d$/)total+=x*86400
    }
    return total
}
/^  (Start clock time:|Time on battery:|Estimated battery capacity:|Last learned battery capacity:|Screen off discharge:|Screen on discharge:|Device deep doze discharge:|Total partial wakelock time:|Idle mode full time:)/ {print}
/^    Amount discharged while screen (off|on):/ {print}
/^  Time on battery screen off:/ {
    print
    split($0,parts,"realtime,")
    elapsed=seconds(parts[1])
    awake=seconds(parts[2])
    valid=($0~/realtime,.*uptime/ && parts[2]~/[0-9]m?s /)
}
/^  Kernel Wake lock (PowerManagerService.WakeLocks|qcom_rx_wakelock|gauge|SuspendControl.FailedSuspendDelay|alarmtimer.1.auto|\[timerfd\]):/ {print}
/^  Wakeup reason Abort: (Pending Wakeup Sources: \[timerfd\]:|Device alarmtimer\.1\.auto failed to suspend:)/ {print}
END {
    if(!valid || elapsed<=0 || awake>elapsed) {
        print "No usable screen-off interval"
        exit 1
    }
    printf "Screen off on battery: %.1f min, suspended %.1f min (%.2f%%)\n", elapsed/60,(elapsed-awake)/60,100*(elapsed-awake)/elapsed
}'
