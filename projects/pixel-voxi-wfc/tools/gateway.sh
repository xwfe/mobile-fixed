#!/bin/bash
# Zero-PF bounded gateway: uses an isolated mihomo utun + 3 /32 host routes only.
# Avoids macOS 26 XNU pfctl (dlil_input_en0 Bounds safety trap).
set -euo pipefail
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH

client=$1
mode=$2
[[ "$client" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || exit 2
mac=$(ipconfig getifaddr en0)
[[ "$client" != "$mac" && "${client%.*}" == "${mac%.*}" ]] || exit 3
[[ $(ipconfig getoption en0 subnet_mask) == 255.255.255.0 ]] || exit 4
router=$(ipconfig getoption en0 router)
[[ -n "$router" && "$router" != "$client" && "$router" != "$mac" && "${router%.*}" == "${mac%.*}" ]] || exit 5

TUN_DEV="utun199"
TUN_GW="198.19.249.1"
TUN_PEER="198.19.249.2"
EPDGS=("88.82.11.208" "88.82.11.221" "148.252.188.96")

! ifconfig "$TUN_DEV" >/dev/null 2>&1 || { echo "TUN_BUSY"; exit 6; }
for ip in "${EPDGS[@]}"; do
    ! netstat -rn -f inet | awk '{print $1}' | grep -Fxq "${ip}/32" || { echo "ROUTE_EXISTS:$ip"; exit 7; }
    ! netstat -rn -f inet | awk '{print $1}' | grep -Fxq "${ip}" || { echo "ROUTE_EXISTS:$ip"; exit 7; }
done

if [[ "$mode" == dry ]]; then
    echo ROUTE_PREFLIGHT_OK
    exit 0
fi

[[ "$mode" == run && "$EUID" == 0 && $# -eq 4 ]] || exit 8
workdir=$3
owner_uid=$4
[[ "$owner_uid" =~ ^[0-9]+$ && -d "$workdir" && -x "$workdir/mihomo" && -f "$workdir/tun-config.json" ]] || exit 9
[[ $(sysctl -n net.inet.ip.forwarding) == 0 ]] || exit 10
old_redirect=$(sysctl -n net.inet.ip.redirect)
[[ "$old_redirect" == 0 || "$old_redirect" == 1 ]] || exit 11

mihomo_pid=
routes_added=0
forwarding=0
redirect=0

restore() {
    local exit_code=$?
    trap - EXIT
    trap '' INT TERM HUP PIPE
    set +e
    rc=0
    if [[ $forwarding == 1 ]]; then sysctl -w net.inet.ip.forwarding=0 >/dev/null || rc=1; fi
    if [[ $redirect == 1 ]]; then sysctl -w net.inet.ip.redirect="$old_redirect" >/dev/null || rc=1; fi
    if [[ $routes_added == 1 ]]; then
        for ip in "${EPDGS[@]}"; do
            route -n delete -inet "${ip}/32" "$TUN_GW" >/dev/null 2>&1 || route -n delete -host "$ip" >/dev/null 2>&1 || true
        done
    fi
    if [[ -n "$mihomo_pid" ]]; then
        kill -TERM "$mihomo_pid" >/dev/null 2>&1 || true
        for _ in {1..20}; do
            kill -0 "$mihomo_pid" >/dev/null 2>&1 || break
            sleep 0.1
        done
        kill -KILL "$mihomo_pid" >/dev/null 2>&1 || true
        wait "$mihomo_pid" >/dev/null 2>&1 || true
    fi
    for _ in {1..15}; do
        ! ifconfig "$TUN_DEV" >/dev/null 2>&1 && break
        sleep 0.1
    done
    ! ifconfig "$TUN_DEV" >/dev/null 2>&1 || rc=1
    [[ $(sysctl -n net.inet.ip.forwarding) == 0 && $(sysctl -n net.inet.ip.redirect) == "$old_redirect" ]] || rc=1
    if [[ $rc == 0 ]]; then echo MAC_RESTORED; else echo MAC_ROLLBACK_ERROR >&2; exit 21; fi
    exit "$exit_code"
}
trap restore EXIT
trap 'exit 20' INT TERM HUP PIPE

HOME="$workdir" "$workdir/mihomo" -d "$workdir" -f "$workdir/tun-config.json" >"$workdir/tun.log" 2>&1 &
mihomo_pid=$!
chown "$owner_uid" "$workdir/tun.log" 2>/dev/null || true

for _ in {1..100}; do
    if ifconfig "$TUN_DEV" >/dev/null 2>&1 && [[ -S "$workdir/tun-api.sock" ]]; then
        break
    fi
    if ! kill -0 "$mihomo_pid" >/dev/null 2>&1; then
        echo "TUN_CORE_EXITED"
        exit 12
    fi
    sleep 0.1
done

if ! (ifconfig "$TUN_DEV" >/dev/null 2>&1 && [[ -S "$workdir/tun-api.sock" ]]); then
    echo "TUN_NOT_READY"
    exit 13
fi

if ! ifconfig "$TUN_DEV" 2>/dev/null | grep -Fq "inet "; then
    ifconfig "$TUN_DEV" inet "$TUN_GW" "$TUN_PEER" netmask 255.255.255.252 up
fi
tun_ip=$(ifconfig "$TUN_DEV" | awk '/inet / {print $2; exit}')
[[ -n "$tun_ip" ]] || { echo "TUN_NO_IPV4"; exit 13; }
TUN_GW="$tun_ip"

chown "$owner_uid" "$workdir/tun-api.sock"
chmod 600 "$workdir/tun-api.sock"

routes_added=1
for ip in "${EPDGS[@]}"; do
    route -n add -inet "${ip}/32" "$TUN_GW" >/dev/null
    if ! route -n get "$ip" | grep -Fq "interface: $TUN_DEV"; then
        echo "ROUTE_VERIFY_FAILED:$ip"
        exit 14
    fi
done

redirect=1; sysctl -w net.inet.ip.redirect=0 >/dev/null
forwarding=1; sysctl -w net.inet.ip.forwarding=1 >/dev/null
echo MAC_READY
read -r -t 147 _ || true
