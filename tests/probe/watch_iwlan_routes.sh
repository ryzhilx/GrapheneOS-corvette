#!/system/bin/sh
# Read-only. Filter netlink events on the phone; never print IP/MAC addresses.
set -eu
[ "$(getprop ro.product.device)" = corvette ] || exit 2
gw=$(ip -4 route show default dev wlan0 table all |
    awk '$1=="default" && $2=="via" && $3~/^[0-9.]+$/ {print $3; exit}')
[ -n "$gw" ] || { echo "No IPv4 gateway on wlan0"; exit 1; }

gateway() {
    ip -4 neigh show dev wlan0 | awk -v gw="$gw" '
        $1==gw {found=1; mac=($0~/lladdr/ && $0!~/00:00:00:00:00:00/)}
        END {print "Gateway entry:",found+0,"nonzero MAC:",mac+0}'
}

events() {
    awk -v gw="$gw" '
    /^\[[0-9-]+T[0-9:.]+\] / {
        time=substr($1,13,15)
        if (time !~ /^[0-9:.]+$/) next
        sub(/^[^ ]+ /,"")
        kind=""
        if (/^\[ROUTE\]/) kind="route"
        if (/^\[ADDR\]/) kind="address"
        if (/^\[RULE\]/) kind="rule"
        if (/^\[NEIGH\]/) kind="neighbor"
        if (!kind) next
        sub(/^\[[A-Z]+\] */,"")
        op=($1=="Deleted" ? "delete" : "update")
        sub(/^Deleted +/,"")
        iface=""
        if (match($0,/(^| )r_rmnet_data[0-9]+( |$)/)) {
            iface=substr($0,RSTART,RLENGTH)
            gsub(/ /,"",iface)
        } else if (/(^| )wlan0( |$)/) iface="wlan0"
        else if (kind=="rule") iface="global"
        else next
        detail=""
        if (kind=="rule" && $1~/^(11000|16000|17000|21000|23000):$/)
            detail="priority " substr($1,1,5)
        if (kind=="rule" && $1=="21000:" && iface=="wlan0") {
            if (/ to 255\.0\.1\.0(\/32)? /) detail=detail " NICM-v4"
            else if (/ to fd95:d1e:12::(\/128)? /) detail=detail " NICM-v6"
            else detail=detail " other"
        }
        if (kind=="neighbor") {
            if (iface=="wlan0" && $1!=gw) next
            detail=($0!~/lladdr/ ? "no-MAC" : ($0~/00:00:00:00:00:00/ ? "zero-MAC" : "nonzero-MAC"))
            if ($NF~/^(REACHABLE|STALE|DELAY|PROBE|FAILED|INCOMPLETE|PERMANENT|NOARP)$/)
                detail=detail " " $NF
        }
        if (kind=="route") {
            detail=($1=="default" ? "default" : ($1=="local" ? "local" : "other"))
            # Fixed local multicast route from RouteController.h and host
            # routes from libnicm_modemproxy.so. ip may omit /32 or /128.
            if ($1=="224.0.0.0/24") detail="fixed-multicast"
            if ($1=="255.0.1.0" || $1=="255.0.1.0/32") detail="NICM-v4"
            if ($1=="fd95:d1e:12::" || $1=="fd95:d1e:12::/128") detail="NICM-v6"
            if (/ via /) detail=detail " via"
            if (/ proto kernel/) detail=detail " kernel"
        }
        print time,kind,op,iface,detail
    }'
}

case "${1:-}" in
    --test) events ;;
    "")
        date +%T
        gateway
        timeout 960 ip -ts monitor label route neigh rule address | events
        date +%T
        gateway ;;
    *) exit 2 ;;
esac
