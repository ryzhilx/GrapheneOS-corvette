#!/system/bin/sh
# Read-only PJX110 snapshot. Keep addresses, SSIDs, log payloads and unrelated UIDs off the host.
set -eu
[ "$(getprop ro.product.device)" = corvette ] || exit 2
echo "Build $(getprop ro.build.version.incremental), SELinux $(getenforce)"
echo "Auto reboot override (ms): $(settings get global settings_reboot_after_timeout)"
echo "XTRA consent: $(settings get global corvette_xtra)"
dumpsys network_time_update_service | awk '
    /LastSuccessfulHttpsTimeUrl=.*https:\/\/time\.grapheneos\.org\// {g=1}
    END {print "Last successful HTTPS time URL:", (g ? "GrapheneOS" : "other or unavailable")}'
for lib in libqcc libqccdme libqccfileservice; do
    if [ -f "/system_ext/lib64/$lib.so" ]; then echo "$lib: present"; else echo "$lib: not seen"; fi
done
for part in vendor odm; do
    awk -v part="$part" -F= '
        /^PROCESS_NAME=/ {name=$2}
        /^PROCESS_STATE=/ && name ~ /^(xtwifi-client|xtwifi-inet-agent|xtra-daemon|lowi-server)$/ {
            print part, name, $2
        }' "/$part/etc/izat.conf"
done
case "$(getprop persist.sys.connectivity_checks)" in
    0) echo "Connectivity checks: GrapheneOS" ;;
    1) echo "Connectivity checks: standard" ;;
    2) echo "Connectivity checks: disabled" ;;
    *) echo "Connectivity checks: unset or unavailable" ;;
esac
case "$(settings get global force_disable_supl)" in
    0) echo "SUPL: standard" ;;
    1) echo "SUPL: disabled" ;;
    2) echo "SUPL: GrapheneOS proxy" ;;
    *) echo "SUPL: unset or unavailable" ;;
esac
case "$(settings get global private_dns_mode)" in
    off) echo "Private DNS: off" ;;
    opportunistic) echo "Private DNS: automatic" ;;
    hostname) echo "Private DNS: specified provider" ;;
    *) echo "Private DNS: unset or unavailable" ;;
esac
for key in attest_remote_provisioner_server cert_transparency_downloader network_location geocoder; do
    mode=$(settings get global "$key")
    case "$mode" in
        0|1|2|3) echo "$key: $mode" ;;
        *) echo "$key: unset or unavailable" ;;
    esac
done
case "$(getprop persist.sys.widevine_provisioning_server)" in
    0) echo "Widevine provisioning: GrapheneOS proxy" ;;
    1) echo "Widevine provisioning: standard" ;;
    *) echo "Widevine provisioning: unset or unavailable" ;;
esac
case "$(getprop persist.vendor.mwqem.enable)" in
    "") echo "MWQEM: unset or unreadable by shell" ;;
    0) echo "MWQEM: disabled by property" ;;
    *) echo "MWQEM: review non-default property" ;;
esac
cmd appops get --user 0 com.qualcomm.qti.cne GET_USAGE_STATS 2>/dev/null |
    awk '/GET_USAGE_STATS:/ {if(match($0, /: (allow|deny|ignore|default|foreground)/)) {
        print "CNE usage AppOp (user 0)" substr($0,RSTART,RLENGTH); seen=1}}
        /^Default mode: default/ {print "CNE usage AppOp: default"; seen=1}
        END {if(!seen) print "CNE usage AppOp: no explicit result"}'
dumpsys package com.qualcomm.qti.cne | awk '
    /android.permission.(MAINLINE_NETWORK_STACK|PACKAGE_USAGE_STATS|QUERY_ALL_PACKAGES): granted=/ {
        sub(/,.*/, ""); if(!seen[$1]++) print "CNE shared UID:", $1, $2
    }'
for service in touchDaemon vendor-oplus-hardware-touch-V2-service qcc-vendor qccsyshal@1.2-service \
               qwesd qms cnd dpmd vendor.dpmd dpmQmiMgr xtra-daemon edgnss-daemon \
               loc_launcher xtwifi-inet-agent xtwifi-client lowi-server; do
    if pidof "$service" >/dev/null; then echo "$service: running"; else echo "$service: not seen"; fi
done
logcat -d -b all -v tag -s auditd:V kernel:V | awk '
    /avc: *denied/ && /scontext=u:r:vendor_qccvendor:s0/ && /tcontext=u:object_r:logdr_socket:s0/ {n++}
    END {printf "Retained QCC logdr denials: %d\n",n}'
ls -lZ /dev/tcm_hbp0
echo "Touch log priority: $(getprop log.tag.OplusTouchDaemon unset)"
echo "Persistent touch log override: $(getprop persist.log.tag.OplusTouchDaemon unset)"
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

# A filter count alone cannot identify the loaded seccomp rules.
for daemon in qwesd qms cnd dpmd vendor.dpmd dpmQmiMgr; do
    qpid=$(pidof "$daemon" || true)
    case "$qpid" in
        ""|*[!0-9]*) echo "$daemon thread status unavailable" ;;
        *) awk -v name="$daemon" '/^Seccomp:/ {total++; if ($2==2) filtered++; if ($2==0) off++}
                END {if(total) printf "%s seccomp filter mode: %d/%d threads, mode 0: %d\n",name,filtered,total,off
                     else print name,"seccomp status unavailable"}' /proc/"$qpid"/task/*/status 2>/dev/null ||
                echo "$daemon thread list changed or inaccessible" ;;
    esac
done
service check vendor.qti.data.txpwrservice.ITxPwrService/default
service check vendor.qti.qhcp.IQHDC/default
logcat -d -b all -v tag | awk '
    /QSDService|qsd\.qualcomm\.com/ {qsd++}
    /libqccdme\.so|libqcc\.so|libqccfileservice\.so|DMEFacade|qdma-awsmtp\.qualcomm\.com/ {dme++}
    /izatcloud\.(net|cn)|xtracloud\.(net|cn)/ {loc++}
    /avc: *denied/ && /scontext=u:r:vendor_dpmd(_vndr)?:s0/ {
        if (/tcontext=u:r:untrusted_app(_[0-9]+)?:s0/) apps++
        else dpm++
    }
    /avc: *denied/ && /scontext=u:r:vendor_cnd:s0/ {cnd++}
    /avc: *denied/ && /scontext=u:r:vendor_qms:s0/ {
        if (/tcontext=u:r:vendor_qms_app:s0/ && /tclass=(tcp_socket|udp_socket)/) app++
        else qms++
    }
    /avc: *denied/ && /scontext=u:r:vendor_qwesd:s0/ {
        if (/tclass=(tcp_socket|udp_socket|rawip_socket|icmp_socket)|tcontext=u:object_r:(dnsproxyd|fwmarkd)_socket:/) ip++
        else other++
    }
    END {printf "Retained log matches (not connections): QSD=%d QCC DME=%d IZat/XTRA hosts=%d\n",qsd,dme,loc
         printf "Retained QWES denials: IP or netd=%d other=%d\n",ip,other
         printf "Retained QMS denials: companion sockets=%d other=%d\n",app,qms
         printf "Retained denials: DPM untrusted_app=%d DPM other=%d CND=%d\n",apps,dpm,cnd}'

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
