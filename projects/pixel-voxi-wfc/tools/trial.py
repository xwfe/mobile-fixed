#!/usr/bin/env python3
"""Bounded UK UDP 500/4500 exit A/B test runner: python3 trial.py --dry-run, --recover, --run, or --airplane-run."""
import contextlib, hashlib, ipaddress, json, os, re, shutil
import socket, subprocess as sp, sys, tempfile, time
from pathlib import Path
import yaml

import qns_patch

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
ADB = os.environ.get("ADB") or shutil.which("adb") or "/opt/homebrew/share/android-commandlinetools/platform-tools/adb"
CORE = os.environ.get("MIHOMO_BIN", "/Applications/Clash Party.app/Contents/Resources/sidecar/mihomo")
MP_DIR = Path(os.environ.get("MIHOMO_PARTY_DIR", str(Path.home() / "Library/Application Support/mihomo-party")))
PHONE = "/data/local/tmp/voxi-wfc-trial"
GATEWAY = HERE / "gateway.sh"
JAR = next(
    (p for p in (HERE / "trial.jar", REPO_ROOT / "dist/trial.jar") if p.exists()),
    REPO_ROOT / "dist/trial.jar",
)
DEST = ("88.82.11.208", "88.82.11.221", "148.252.188.96")
JAVA = "CLASSPATH=$PWD/trial.jar app_process /system/bin WifiTrial"
SUB_ID = int(os.environ.get("VOXI_SUB_ID", "9"))
WFC = f"service call phone 128 i32 {SUB_ID}"


def guard(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def run(cmd, seconds=10):
    p = sp.run(cmd, stdout=sp.PIPE, stderr=sp.PIPE, timeout=seconds, text=True)
    guard(
        p.returncode == 0,
        Path(cmd[0]).name + " failed; code " + str(p.returncode) + (": " + p.stderr.strip() if p.stderr.strip() else "")
    )
    return p.stdout.strip()


def adb_raw(cmd, seconds=12):
    return run([ADB, "-d", "shell", cmd], seconds)


def ensure_phone_jar():
    guard(JAR.exists(), f"missing trial.jar at {JAR}")
    jar_hash = hashlib.sha256(JAR.read_bytes()).hexdigest()
    adb_raw(f"mkdir -p -m 700 {PHONE} && chmod 600 {PHONE}/trial.jar 2>/dev/null || true")
    cur = adb_raw(f"sha256sum {PHONE}/trial.jar 2>/dev/null | cut -d' ' -f1 || true")
    if cur != jar_hash:
        run([ADB, "-d", "push", str(JAR), f"{PHONE}/trial.jar"], 12)
    adb_raw(f"chmod 400 {PHONE}/trial.jar && test \"$(sha256sum {PHONE}/trial.jar | cut -d' ' -f1)\" = {jar_hash}")
    has_state = adb_raw(f"test -d {PHONE} && (test -f {PHONE}/before || test -f {PHONE}/probe-owned) && echo YES || echo NO")
    if has_state == "YES":
        adb_raw(f"cd {PHONE} && {JAVA} restore", 25)
    return jar_hash


def adb(cmd, seconds=10):
    return run([ADB, "-d", "shell", f"cd {PHONE} && " + cmd], seconds)


def validate(client, expected_ssid, allow_airplane=False):
    w = adb("cmd wifi status")
    guard(f'SSID: "{expected_ssid}",' in w and "IP: /" + client + "," in w, "WiFi changed")
    sub = adb("dumpsys isub | grep -E 'mcc=234.*mnc=15' | head -n1")
    guard(all(f in sub for f in [f"id={SUB_ID}", "mcc=234", "mnc=15", "isWifiCallingEnabled=1"]), "VOXI SIM changed")
    guard(adb("dumpsys telephony.registry | grep -c mCallState=0") >= "1", "ongoing call")
    if not allow_airplane:
        guard(adb("settings get global airplane_mode_on") == "0", "airplane mode")
    guard("00000000 00000000" in adb(WFC), "WFC already available or status unknown")


def preflight(allow_airplane=False):
    guard(os.geteuid() != 0, "run as yourself, not with sudo")
    ensure_phone_jar()
    w = adb("cmd wifi status")
    ssid_m = re.search(r'SSID: "([^"]+)",', w)
    guard(ssid_m, "no active Wi-Fi SSID")
    expected_ssid = os.environ.get("WIFI_SSID", ssid_m.group(1))
    client = str(ipaddress.IPv4Address(re.search(r"IP: /([0-9.]+)", w)[1]))
    mac = str(ipaddress.IPv4Address(run(["/usr/sbin/ipconfig", "getifaddr", "en0"])))
    guard(
        ipaddress.ip_address(mac).is_private and mac != client and mac.rsplit(".", 1)[0] == client.rsplit(".", 1)[0],
        "not on same LAN"
    )
    validate(client, expected_ssid, allow_airplane=allow_airplane)
    chk = adb(f"{JAVA} check && settings get global captive_portal_https_url", 14)
    guard("DHCP proxy=NONE" in chk and chk.splitlines()[-1].strip() == "null", "phone not in clean DHCP baseline")
    adb("rm -f before orig-router trial-ip probe-owned active-net-id done stop trial.log rescue.log")
    res = adb(f"{JAVA} dry {mac} {client}", 16)
    guard("DRY_RUN:" in res and set(re.findall(r"ePDG=([0-9.]+)", res)) == set(DEST), "unexpected ePDG or backup failed")
    print("PIXEL_PREFLIGHT_OK: DHCP, IP backup, 3 ePDGs", flush=True)
    guard("ROUTE_PREFLIGHT_OK" in run(["/bin/bash", str(GATEWAY), client, "dry"]), "Mac route preflight failed")
    print("ROUTE_PREFLIGHT_OK (zero-PF utun199 mode)", flush=True)
    return client, mac, expected_ssid


def proxy():
    cfg = yaml.safe_load((MP_DIR / "work/config.yaml").read_text())
    candidates = [
        p for p in cfg["proxies"]
        if ("英国" in p.get("name", "") or "UK" in p.get("name", "").upper())
        and p.get("udp") is True and not p.get("skip-cert-verify") and not p.get("dialer-proxy")
    ]
    guard(len(candidates) >= 1, "no UK node with TLS verification and UDP found in config.yaml")
    n = dict(candidates[0], name="verified", **{"skip-cert-verify": False})
    return n


def seed_geodata(d):
    for sub in (MP_DIR, MP_DIR / "work"):
        if not sub.is_dir():
            continue
        for item in sub.iterdir():
            if item.is_file() and item.suffix.lower() in (".mmdb", ".metadb", ".dat", ".mrs"):
                dst = Path(d) / item.name
                if not dst.exists():
                    shutil.copyfile(item, dst)


def prepare_and_verify_core(d, client):
    exe = shutil.copyfile(CORE, d + "/mihomo")
    os.chmod(exe, 0o700)
    seed_geodata(d)
    node = proxy()

    with contextlib.ExitStack() as locks:
        s_udp = locks.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        s_udp.bind(("127.0.0.1", 45216))
        s_tcp = locks.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        s_tcp.bind(("127.0.0.1", 45217))

    pre_cfg = {
        "log-level": "error",
        "allow-lan": False,
        "ipv6": False,
        "mode": "rule",
        "rules": ["MATCH,REJECT"],
        "external-controller-unix": d + "/pre-api.sock",
        "tunnels": [
            "udp,127.0.0.1:45216,1.1.1.1:53,verified",
            "tcp,127.0.0.1:45217,www.cloudflare.com:443,verified",
        ],
        "proxies": [node],
    }
    p = sp.Popen(
        [exe, "-d", d, "-f", "-"],
        cwd=d,
        env={"HOME": d, "PATH": "/usr/bin:/bin"},
        stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL
    )
    try:
        p.stdin.write(json.dumps(pre_cfg).encode())
        p.stdin.close()
        for _ in range(30):
            if os.path.exists(d + "/pre-api.sock"):
                break
            time.sleep(0.1)
        guard(p.poll() is None and os.path.exists(d + "/pre-api.sock"), "preflight core not ready")
        trace = run([
            "/usr/bin/curl", "-q", "-fsS", "--noproxy", "*", "-m", "12", "--connect-to",
            "www.cloudflare.com:443:127.0.0.1:45217", "https://www.cloudflare.com/cdn-cgi/trace"
        ], 14)
        guard("loc=GB" in trace.splitlines(), "not confirmed GB")
        print("GB_HTTPS_OK", end=" ", flush=True)
        result = run(["/usr/bin/dig", "@127.0.0.1", "-p", "45216", "example.com", "A", "+time=4", "+tries=2", "+notcp", "+ignore", "+short"], 11)
        guard(any(ipaddress.IPv4Address(x).is_global for x in result.splitlines() if re.fullmatch("[0-9.]+", x)), "UDP test failed")
        print("UDP_DNS_OK;", end=" ", flush=True)
    finally:
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=3)
            except sp.TimeoutExpired:
                p.kill()
                p.wait()

    tun_rules = [
        f"AND,((SRC-IP-CIDR,{client}/32),(IP-CIDR,{ip}/32,no-resolve),(NETWORK,udp),(DST-PORT,{port})),verified"
        for ip in DEST for port in (500, 4500)
    ]
    tun_rules.append("MATCH,REJECT")
    tun_cfg = {
        "log-level": "info",
        "allow-lan": False,
        "ipv6": False,
        "mode": "rule",
        "external-controller-unix": d + "/tun-api.sock",
        "dns": {
            "enable": True,
            "ipv6": False,
            "enhanced-mode": "fake-ip",
            "fake-ip-range": "198.19.249.1/24",
            "nameserver": ["1.1.1.1"],
        },
        "tun": {
            "enable": True,
            "device": "utun199",
            "stack": "gvisor",
            "auto-route": False,
            "auto-detect-interface": False,
            "inet4-address": ["198.19.249.1/30"],
        },
        "proxies": [node],
        "rules": tun_rules,
    }
    tun_path = Path(d) / "tun-config.json"
    tun_path.write_text(json.dumps(tun_cfg))
    os.chmod(tun_path, 0o600)
    run([exe, "-t", "-d", d, "-f", str(tun_path)], 8)
    print("isolated utun199 config validated (zero PF)", flush=True)


def flows(sock_path):
    records = json.loads(run([
        "/usr/bin/curl", "-q", "-sf", "--max-time", "2", "--noproxy", "*",
        "--unix-socket", sock_path, "http://localhost/connections"
    ], 4))
    return [
        c for c in (records.get("connections") or [])
        if c["metadata"]["destinationIP"] in DEST
        and str(c["metadata"]["destinationPort"]) in ("500", "4500")
        and "verified" in c["chains"]
    ]


def trial(client, mac, expected_ssid, d, airplane_mode=False):
    orig_apm = adb("settings get global airplane_mode_on")
    apm_changed = False
    try:
        if airplane_mode and orig_apm == "0":
            print("AIRPLANE_MODE_ENABLING: 开启飞行模式断开境外基站并重连当前 Wi-Fi...", flush=True)
            adb("cmd connectivity airplane-mode enable && sleep 2 && cmd wifi set-wifi-enabled enabled", 15)
            apm_changed = True
            for _ in range(25):
                w = adb("cmd wifi status")
                if f'SSID: "{expected_ssid}",' in w and f"IP: /{client}," in w:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("飞行模式下 Wi-Fi 未能恢复原 IP 连接")

        validate(client, expected_ssid, allow_airplane=airplane_mode)
        guard(run(["/usr/sbin/ipconfig", "getifaddr", "en0"]) == mac, "LAN changed")
        if sp.run(["/usr/bin/sudo", "-v"]).returncode:
            raise RuntimeError("sudo not authorized")
        validate(client, expected_ssid, allow_airplane=airplane_mode)
        phone_ts = adb("date '+%m-%d %H:%M:%S.000'")
        root = sp.Popen(
            ["/usr/bin/sudo", "-n", "/bin/bash", str(GATEWAY), client, "run", d, str(os.getuid())],
            stdin=sp.PIPE, stdout=sp.PIPE, text=True
        )
        phone_started = False
        seen = False
        max_tx = 0
        max_rx = 0
        seen_targets = set()
        sock_path = d + "/tun-api.sock"
        startup_err = None
        try:
            ready = root.stdout.readline().strip()
            if ready != "MAC_READY":
                log_tail = ""
                log_file = Path(d) / "tun.log"
                if log_file.exists():
                    log_tail = "\n" + "\n".join(log_file.read_text(errors="replace").splitlines()[-12:])
                startup_err = f"Mac TUN startup failed ({ready}){log_tail}"
                raise RuntimeError(startup_err)
            print(ready, flush=True)
            deadline = time.monotonic() + 125
            phone_started = True
            adb(
                "umask 077; export CLASSPATH=$PWD/trial.jar; "
                "nohup setsid sh -c 'sleep 102; test -f done || timeout 24 app_process /system/bin WifiTrial restore' "
                ">rescue.log 2>&1 </dev/null & "
                f"nohup setsid timeout 96 app_process /system/bin WifiTrial run {mac} {client} >trial.log 2>&1 </dev/null & echo started"
            )
            lost = 0
            while time.monotonic() < deadline:
                guard(root.poll() is None, "gateway stopped")
                try:
                    res = adb(
                        "test ! -f done || echo FINISHED; "
                        'grep -Eo "TEMPORARY_IP_CONFIGURED|[A-Za-z]+Exception|DHCP restored" trial.log 2>/dev/null || true; '
                        + WFC + "; "
                        "dumpsys activity service com.google.android.iwlan/.IwlanDataService | awk '/Has ePDG connected for normal session: true/{print \"EPDG_OK\"}'; "
                        "dumpsys telephony.registry | grep mPreciseDataConnectionStates | grep -oE 'network type: IWLAN|fail cause: IWLAN_[A-Z_]+' | tail -2",
                        8
                    )
                    lost = 0
                except (RuntimeError, sp.TimeoutExpired):
                    lost += 1
                    if lost > 5:
                        raise RuntimeError("USB unstable; phone watchdog armed")
                    time.sleep(1)
                    continue
                active = flows(sock_path)
                tx = sum(x["upload"] for x in active)
                rx = sum(x["download"] for x in active)
                max_tx = max(max_tx, tx)
                max_rx = max(max_rx, rx)
                for x in active:
                    if x["upload"] > 0 or x["download"] > 0:
                        seen_targets.add(f"{x['metadata']['destinationIP']}:{x['metadata']['destinationPort']}")
                ports = sorted({str(x["metadata"]["destinationPort"]) for x in active if x["upload"] > 0})
                seen = seen or bool(ports) or max_tx > 0
                status = ("WFC_READY" if "00000000 00000001" in res else "waiting")
                print(
                    "Pixel IP:", "trial" if "TEMPORARY_IP_CONFIGURED" in res else "pending",
                    "UDP:", ",".join(ports) or "none",
                    "Tx:", tx, "Rx:", rx, status,
                    flush=True
                )
                if "Exception" in res:
                    err_detail = adb("tail -n 12 trial.log 2>/dev/null || true", 5)
                    raise RuntimeError("phone rejected network change:\n" + err_detail)
                if status == "WFC_READY" and "EPDG_OK" in res and ("network type: IWLAN" in res or airplane_mode) and seen:
                    print("REGISTERED_OVER_IWLAN", flush=True)
                    break
                if "FINISHED" in res:
                    break
                time.sleep(3)
            else:
                raise RuntimeError("deadline; check USB")
            if not seen:
                print("NO_RELAY_TRAFFIC: inconclusive", flush=True)
            else:
                print(f"RELAY_SUMMARY: targets={sorted(seen_targets)} max_tx={max_tx} max_rx={max_rx}", flush=True)
        finally:
            try:
                if phone_started:
                    try:
                        adb("touch stop", 4)
                    except Exception:
                        pass
                    for _ in range(22):
                        try:
                            if "DONE" in adb("test ! -f done || echo DONE", 4):
                                break
                        except Exception:
                            pass
                        time.sleep(1)
            finally:
                try:
                    root.stdin.close()
                except Exception:
                    pass
                try:
                    root.wait(timeout=10)
                except sp.TimeoutExpired:
                    print("Mac timer running: check after 147s")
                output = root.stdout.read()
                if output.strip():
                    print(output.strip(), flush=True)
                guard("MAC_RESTORED" in output and (startup_err is not None or root.returncode == 0), "MAC ROLLBACK CHECK REQUIRED")
        guard("DONE" in adb("test ! -f done || echo DONE"), "phone watchdog pending: check after 115s")
        guard(
            "DHCP" in adb(JAVA + " check", 14) and adb("settings get global captive_portal_https_url") == "null",
            "check WiFi recovery"
        )
        print("PIXEL_RESTORED: DHCP, default network probe", flush=True)
        report = adb(
            'grep -Eo "TEMPORARY_IP_CONFIGURED|[A-Za-z]+Exception|DHCP restored" trial.log; '
            f'logcat -b main -b radio -d -v time -T "{phone_ts}" | '
            'grep -E " [VDIWE]/(IKE|EAP|EpdgTunnelManager|IwlanDataService|ErrorPolicyManager|QNS_)" | '
            'grep -Eo "evaluate isAllowed for transportType:WLAN.*|availability Iwlan:[a-z]+ Cellular:[a-z]+|Unthrottling.*|Selected first ePDG address /[0-9.]+|Decoded message: EAP-(SUCCESS|FAILURE)|IKE Session fatal error in [A-Za-z]+|Tunnel opened!|Closing tunnel: error: TYPE: [A-Z_]+( ERR: [0-9]+)?" | tail -20 || true'
        )
        print(report)
    finally:
        if apm_changed:
            try:
                adb("cmd connectivity airplane-mode disable", 12)
                print("AIRPLANE_MODE_RESTORED: off", flush=True)
            except Exception as e:
                print(f"WARN: failed to disable airplane mode automatically: {e}", flush=True)


def main():
    guard(len(sys.argv) == 2 and sys.argv[1] in ("--dry-run", "--recover", "--run", "--airplane-run"),
          "choose --dry-run, --recover, --run, or --airplane-run")
    if sys.argv[1] == "--recover":
        ensure_phone_jar()
        chk = adb(f"{JAVA} check && settings get global captive_portal_https_url", 14)
        print(chk)
        print("RECOVER_OK: Pixel is on DHCP and clean probe")
        return
    airplane_mode = (sys.argv[1] == "--airplane-run")
    if airplane_mode:
        target = ["-d"]
        if not qns_patch.is_qns_override_active(target):
            qns_patch.apply_and_reload(target=target, force_reload=True)
        else:
            qns_patch.ensure_patch_jar(target)
            qns_patch.adb_sh(target, f"{qns_patch.JAVA_PATCH} clear-test-override && {qns_patch.JAVA_PATCH} apply", 25)
            print("QNS_OVERRIDE_VERIFIED: existing override active", flush=True)
    client, mac, expected_ssid = preflight(allow_airplane=airplane_mode)
    with tempfile.TemporaryDirectory(prefix="wfc-run-", dir="/private/tmp") as d:
        os.chmod(d, 0o700)
        prepare_and_verify_core(d, client)
        if sys.argv[1] in ("--run", "--airplane-run"):
            trial(client, mac, expected_ssid, d, airplane_mode=airplane_mode)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as e:
        print("STOP:", e)
        sys.exit(1)
    except Exception as e:
        print("STOP:", type(e).__name__, e)
        sys.exit(1)
