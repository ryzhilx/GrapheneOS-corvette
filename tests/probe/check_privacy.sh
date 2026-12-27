#!/system/bin/sh
# Read-only PJX110 snapshot. Keep addresses, SSIDs, log payloads and unrelated UIDs off the host.
set -eu
[ "$(getprop ro.product.device)" = corvette ] || exit 2
echo "Build $(getprop ro.build.version.incremental), SELinux $(getenforce)"
echo "Auto reboot override (ms): $(settings get global settings_reboot_after_timeout)"
echo "XTRA consent: $(settings get global corvette_xtra)"
for service in touchDaemon qcc-vendor qccsyshal@1.2-service qwesd qms xtra-daemon edgnss-daemon; do
    if pidof "$service" >/dev/null; then echo "$service: running"; else echo "$service: not seen"; fi
done
ls -lZ /dev/tcm_hbp0
logcat -b main -b system -d -v tag -s OplusTouchDaemon:V OplusAF:V \
    vendor.qti.camera.provider-service_64:V vendor.oplus.hardware.charger-V10-service:V |
    awk '
    /^[A-Z]\/OplusTouchDaemon[ :]/ {
        touch++
        if (/[Dd]own:|[Uu]p:/ && /\([0-9]+ [0-9]+ [0-9]+ /) tuples++
    }
    /^[A-Z]\/OplusAF[ :]/ {af++}
    /^[A-Z]\/vendor.qti.camera.provider-service_64[ :]/ && /dol_switch/ {dol++}
    /^[A-Z]\/vendor.oplus.hardware.charger-V10-service[ :]/ {charger++}
    END {printf "Retained logs: touch=%d numeric_touch_tuples=%d AF=%d DOL=%d charger=%d\n",
                touch,tuples,af,dol,charger}'

# System, radio and GPS are shared UIDs. Package UIDs are resolved on every run.
targets="1000 1001 1021"
for pkg in com.qualcomm.qti.cne com.qualcomm.timeservice com.qualcomm.qcrilmsgtunnel \
           com.qualcomm.uimremoteclient com.qualcomm.uimremoteserver; do
    id=$(pm list packages --user 0 -U "$pkg" | awk -v p="package:$pkg" '
        $1==p && $2~/^uid:[0-9]+$/ {sub(/^uid:/,"",$2);print $2}')
    case "$id" in ""|*[!0-9]*) echo "$pkg: UID unavailable"; continue ;; esac
    echo "$pkg: uid=$id"
    targets="$targets $id"
done
for table in /proc/net/tcp /proc/net/tcp6 /proc/net/udp /proc/net/udp6; do
    if ! awk -v ids="$targets" '
        BEGIN {n=split(ids,a," "); for(i=1;i<=n;i++) wanted[a[i]]=1}
        # Queue and timer pairs share columns in data rows but not in the header.
        NR==1 {if ($10!="uid") {invalid=1; exit 2}; next}
        $8 in wanted {total[$8]++; if ($4=="01") connected[$8]++}
        END {
            if (invalid || NR==0) exit 2
            for(u in total) printf "%s uid=%s sockets=%d state01=%d\n",FILENAME,u,total[u],connected[u]
            if (!length(total)) print FILENAME, "no matching sockets"
        }' "$table"; then echo "$table unavailable or unexpected format"; fi
done
# Skip partially pre-boot buckets; netstats history may lag behind live traffic.
boot=$(($(date +%s) - $(cut -d. -f1 /proc/uptime)))
dumpsys netstats --full --uid | awk -v ids="$targets" -v start="$boot" '
    BEGIN {n=split(ids,a," "); for(i=1;i<=n;i++) wanted[a[i]]=1}
    /^  mAppUidStatsMap:$/ {bpf=1; next}
    bpf==1 && $0~/^ +uid rxBytes rxPackets txBytes txPackets *$/ {bpf=2; next}
    bpf==2 && NF==5 && $0~/^[ 0-9]+$/ {
        rows++
        if ($1 in wanted) {liveRx[$1]=$2; liveTx[$1]=$4}
        next
    }
    {bpf=0}
    /^UID stats:/ {section=1; next}
    section && /^[^ ]/ {section=0}
    section && /uid=[0-9]+ set=/ {
        sub(/^.*uid=/,""); uid=$1
        selected=(uid in wanted && $2~/^set=(DEFAULT|FOREGROUND)$/ && $3=="tag=0x0")
    }
    section && $1~/^st=[0-9]+$/ && $2~/^rb=/ && $4~/^tb=/ {
        parsed++
        if (substr($1,4)+0 < start) next
        recent++
        if (selected) {rx[uid]+=substr($2,4);tx[uid]+=substr($4,4);seen[uid]++}
    }
    END {
        if (!rows) print "BPF counters unavailable or unexpected format"
        else for(u in wanted) {
            if(u in liveRx) printf "BPF uid=%s rx=%s tx=%s bytes\n",u,liveRx[u],liveTx[u]
            else printf "BPF uid=%s no entry\n",u
        }
        if (!parsed) {print "Netstats unavailable or unexpected format"; exit 1}
        printf "Netstats rows starting after boot (all UIDs): %d\n",recent
        for(u in wanted) {
            if(seen[u]) printf "uid=%s rx=%.0f tx=%.0f bytes\n",u,rx[u],tx[u]
            else printf "uid=%s no eligible history rows\n",u
        }
    }'
