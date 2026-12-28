#!/system/bin/sh
# Read-only. Never print raw radio messages, cell IDs, phone numbers or URIs.
set -eu
[ "$(getprop ro.product.device)" = corvette ] || exit 2
echo "Build: $(getprop ro.build.version.incremental)"
echo "Baseband label: $(getprop gsm.version.baseband)"
echo "Slot suffix: $(getprop ro.boot.slot_suffix)"
echo "Device time: $(date '+%m-%d %T %z')"
echo "NICM running: $(if pidof nicmd >/dev/null; then echo yes; else echo unknown; fi)"
for family in 4 6; do
    if rules=$(ip "-$family" rule show 2>/dev/null); then
        printf '%s\n' "$rules" | awk -v family="$family" '
            $1=="21000:" && / iif wlan0( |$)/ {
                if ((family==4 && / to 255\.0\.1\.0(\/32)? /) ||
                    (family==6 && / to fd95:d1e:12::(\/128)? /)) host++
                else other++
            }
            END {print "IPv" family,"wlan0 priority 21000: NICM host",host+0,"other",other+0}'
    else
        echo "IPv$family rules unavailable"
    fi
done
echo "Cumulative counters since boot or interface creation (all slots):"
awk '$1 ~ /^r_rmnet_data[0-9]+:$/ && NF >= 17 {
        print $1,"RX packets/errors/drops",$3,$4,$5,"TX packets/errors/drops",$11,$12,$13
        seen++
    }
    END {if(!seen) print "Reverse RMNET counters unavailable"}' /proc/net/dev 2>/dev/null ||
    echo "Cannot read /proc/net/dev"
awk '$1 ~ /^Xfrm[A-Za-z0-9]+$/ && $2 ~ /^[0-9]+$/ {
        seen++
        if ($2 != 0) print $1,$2
    }
    END {print "Global XFRM counters read:",seen+0}' /proc/net/xfrm_stat 2>/dev/null ||
    echo "Cannot read /proc/net/xfrm_stat"
echo "Qualcomm IWLAN service records (all slots):"
dumpsys activity services vendor.qti.iwlan | awk '
    /ServiceRecord.*vendor\.qti\.iwlan\/\.QualifiedNetworksServiceImpl / {q=1}
    /ServiceRecord.*vendor\.qti\.iwlan\/\.IWlanDataService / {d=1}
    /ServiceRecord.*vendor\.qti\.iwlan\/\.IWlanNetworkService / {n=1}
    END {print "QualifiedNetworks:",q+0,"Data:",d+0,"Network:",n+0}'
dumpsys connectivity | awk '
    /NetworkAgentInfo/ && /Transports: WIFI/ && /VALIDATED/ {wifi=1}
    /NetworkAgentInfo/ && /[ &:](IMS|MMTEL)[ &]/ {
        if (/LTE/) lte=1
        if (/IWLAN/) iwlan=1
    }
    END {print "Network markers (all slots): validated Wi-Fi:",wifi+0,"IMS LTE:",lte+0,"IMS IWLAN:",iwlan+0}'
echo "Airplane mode: $(settings get global airplane_mode_on)"
echo "Location enabled (user 0): $(cmd location is-location-enabled --user 0)"
dumpsys telephony.registry | awk '
    /^ *Phone Id=[0-9]+ *$/ {slot=$0; sub(/.*=/,"",slot); current=1}
    current && /^ *mServiceState=/ {
        current=0; seen++
        n=split($0,records,"NetworkRegistrationInfo\\{")
        status="unknown"
        for(i=2;i<=n;i++) {
            r=records[i]
            if (r !~ /domain=PS transportType=WWAN /) continue
            status="not LTE or no LTE VoPS field"
            if (r !~ /accessNetworkTechnology=LTE /) continue
            if (r ~ /mVopsSupport = 3/) status="unsupported"
            if (r ~ /mVopsSupport = 2/) status="supported"
            if (r ~ /mVopsSupport = 1/) status="unavailable"
        }
        print "Slot",slot,"current LTE VoPS:",status
    }
    END {if(!seen) {print "No service state available"; exit 1}}'
logcat -b radio -d -v tag | awk '
    /ImsManager(IM)? \[0\]: updateVoiceCellFeatureValue:/ {lte=flag("voLteFeatureOn")}
    /ImsManager(IM)? \[0\]: updateWfcFeatureAndProvisionedValues:/ {wifi=flag("isFeatureOn")}
    /Phone-0 .*isImsRegistered *=/ {reg=flag("isImsRegistered")}
    function flag(name) {
        if ($0 ~ name " *= *true") return "true"
        if ($0 ~ name " *= *false") return "false"
        return "unknown"
    }
    END {
        print "Slot 0 last retained radio messages (may be stale):"
        print "VoLTE requested:",lte?lte:"unknown","Wi-Fi calling requested:",wifi?wifi:"unknown","IMS registered:",reg?reg:"unknown"
    }'

# Both slots. Only emit fixed event names and timestamps, never the message.
echo "Last retained IMS transitions (all slots):"
logcat -b radio -b main -b system -d -v threadtime | awk '
    $1 ~ /^[0-9][0-9]-[0-9][0-9]$/ && $2 ~ /^[0-9:.]+$/ {
        event=""
        if (/IWLAN host rule caller rejected/) event="IWLAN caller rejected"
        if (/IWLAN host rule operation failed:|IWLAN rule rollback failed|IWLAN rule cleanup failed/)
            event="IWLAN host rule error"
        if (/IWLAN probe: Wi-Fi to reverse RMNET rejected by interface ownership check/)
            event="IWLAN forwarding pair rejected by netd policy (diagnostic build)"
        if (/IWLAN probe: Wi-Fi to reverse RMNET route rule failed:/)
            event="IWLAN forwarding rule failed after policy check (diagnostic build)"
        if ($6 == "cnss-daemon:") {
            if (/Invalid mac address/) event="CNSS invalid MAC"
            if (/failed to update gateway/) event="CNSS gateway update failed"
        }
        if ($6 ~ /^LOWI-/ && /RTM_NEWLINK/ && match($0,/r_rmnet_data[0-9]+, flags /)) {
            iface=substr($0,RSTART,RLENGTH-8)
            if (/\[UP\]\[RUNNING\]/) event=iface " UP RUNNING"
            if (/flags 0x0 /) event=iface " flags cleared"
        }
        if ($6 ~ /^ANM-[01]:?$/ && /apnTypes = \[ims\]/) {
            if (/networks = \[IWLAN\]/) event="IMS preference: IWLAN"
            if (/networks = \[EUTRAN\]/) event="IMS preference: EUTRAN"
        }
        if ($6 ~ /^ImsManager(IM)?:?$/ && /updateWfcFeatureAndProvisionedValues:/) {
            if (/isFeatureOn = true/) event="WFC on"
            if (/isFeatureOn = false/) event="WFC off"
        }
        if ($6 ~ /^imsd:?$/) {
            if (/QMI_IMS_DCM_PDP_DEACTIVATE_REQ_V01/) event="QMI deactivate"
            if (/QMI_IMS_DCM_PDP_ACTIVATE_REQ_V01/) event="QMI activate"
            if (/ImsCneNetworkReqClient : stopService called/) event="IMS requests CNE stop"
        }
        if ($6 == "QCNEJ/DataCallAgent:") {
            if (/StopDataCall command/) event="CNE stop"
            if (/StartDataCall command/) event="CNE start"
        }
        if ($6 ~ /^DNC-[01]:?$/ && /, ims,/) {
            if (/Start handover.*to WLAN/) event="IMS handover to WLAN"
            if (/Handover failed.*HANDOFF_PREFERENCE_CHANGED/) event="IMS handover preference changed"
            if (/Handover failed.*DRB_RELEASED_BY_RRC/) event="IMS handover failed: DRB_RELEASED_BY_RRC"
            if (/onDataNetworkDisconnected.*CONNECTIVITY_SERVICE_UNWANTED/) event="IMS network released"
        }
        if ($6 == "ImsPhone:" && /handleImsRegistered/) event="IMS registered"
        if ($6 == "ImsPhone:" && /handleImsUnregistered/) event="IMS unregistered"
        if ($6 == "QImsService:" && /radioTech: 18([^0-9]|$)/) {
            if (/errorCode: 81 / && /WiFi_Error07/) event="IWLAN error 81 (WiFi_Error07)"
            if (/errorCode: 82 / && /WiFi_Error08/) event="IWLAN error 82 (WiFi_Error08)"
        }
        if ($6 == "ImsPhoneCallTracker:") {
            if (/isVolteEnabled=true/) event="VoLTE available"
            if (/isVowifiEnabled=true/) event="VoWiFi available"
        }
        if (event != "") print $1,$2,event
    }' | tail -48
