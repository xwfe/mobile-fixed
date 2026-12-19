#!/usr/bin/env python3
"""Inject QNS international-roaming Airplane Mode VoWiFi override via Carrier IMS + Shevery/Shizuku."""
import hashlib, os, re, shutil, subprocess as sp, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
ADB = os.environ.get("ADB") or shutil.which("adb") or "/opt/homebrew/share/android-commandlinetools/platform-tools/adb"
PHONE = "/data/local/tmp/voxi-wfc-trial"
PATCH_JAR = next(
    (p for p in (HERE / "qnspatch.jar", REPO_ROOT / "dist/qnspatch.jar") if p.exists()),
    REPO_ROOT / "dist/qnspatch.jar",
)
JAVA_PATCH = f"CLASSPATH={PHONE}/qnspatch.jar app_process /system/bin QnsPatch"
MARKER = f"{PHONE}/qns-mcc-reloaded-v3"
SUB_ID = int(os.environ.get("VOXI_SUB_ID", "9"))
WFC = f"service call phone 128 i32 {SUB_ID}"
CN_HTTP = "http://connectivitycheck.gstatic.cn/generate_204"
CN_HTTPS = "https://www.google.cn/generate_204"


def guard(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def pick_adb_target():
    p = sp.run([ADB, "devices"], stdout=sp.PIPE, stderr=sp.PIPE, text=True, timeout=8)
    guard(p.returncode == 0, f"adb devices failed: {p.stderr.strip()}")
    devs = []
    for line in p.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            devs.append(parts[0])
    guard(devs, "未检测到已连接的 Pixel 设备，请检查 USB 线连接并确认已开启 USB 调试")
    usb = [d for d in devs if ":" not in d]
    if usb:
        return ["-s", usb[0]]
    guard(len(devs) == 1, f"检测到多个无线 ADB 设备 {devs}，请插上 USB 线或指定单个设备")
    return ["-s", devs[0]]


def adb_sh(target, cmd, seconds=25):
    p = sp.run(
        [ADB, *target, "shell", cmd],
        stdout=sp.PIPE, stderr=sp.PIPE, text=True, timeout=seconds
    )
    guard(
        p.returncode == 0,
        f"adb shell failed (code {p.returncode}): {(p.stderr or p.stdout).strip()}"
    )
    return p.stdout.strip()


def ensure_patch_jar(target):
    guard(PATCH_JAR.exists(), f"missing qnspatch.jar at {PATCH_JAR}")
    expected_hash = hashlib.sha256(PATCH_JAR.read_bytes()).hexdigest()
    adb_sh(target, f"mkdir -p -m 700 {PHONE} && chmod 600 {PHONE}/qnspatch.jar 2>/dev/null || true")
    cur = adb_sh(target, f"sha256sum {PHONE}/qnspatch.jar 2>/dev/null | cut -d' ' -f1 || true")
    if cur != expected_hash:
        p = sp.run([ADB, *target, "push", str(PATCH_JAR), f"{PHONE}/qnspatch.jar"],
                   stdout=sp.PIPE, stderr=sp.PIPE, text=True, timeout=15)
        guard(p.returncode == 0, f"adb push failed: {p.stderr.strip()}")
    adb_sh(target, f"chmod 400 {PHONE}/qnspatch.jar && test \"$(sha256sum {PHONE}/qnspatch.jar | cut -d' ' -f1)\" = {expected_hash}")


def wait_voxi_sub_ready(target, timeout_sec=25):
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        sub = adb_sh(target, "dumpsys isub | grep -E 'mcc=234.*mnc=15' || true", 10)
        if f"id={SUB_ID}" in sub or ("mcc=234" in sub and "mnc=15" in sub):
            return
        time.sleep(1.0)
    raise RuntimeError(f"VOXI SIM (subId={SUB_ID}) 未在预期时间内恢复就绪")


def is_qns_override_active(target):
    out = adb_sh(target, "dumpsys carrier_config | grep -F 'qns.block_iwlan_in_international_roaming_without_wwan_bool' || true", 12)
    reloaded = adb_sh(target, f"test -f {MARKER} && echo YES || echo NO", 8)
    return ("false" in out) and reloaded == "YES"


def apply_and_reload(target=None, force_reload=True):
    if target is None:
        target = pick_adb_target()
    ensure_patch_jar(target)
    wait_voxi_sub_ready(target)
    print(f"1) 通过 Carrier IMS + Shevery 注入 QNS 飞行模式漫游放行键值 (subId={SUB_ID})...", flush=True)
    applied = adb_sh(target, f"{JAVA_PATCH} apply", 25)
    guard("PATCH_APPLIED_OK" in applied, "QNS 键值注入未确认成功")

    if force_reload:
        print("2) 瞬时切换 CarrierId (23410 -> 全 null 清理还原真实 IMSI 与 23415) 以重载 QNS...", flush=True)
        rel_out = adb_sh(target, f"{JAVA_PATCH} reload-esim", 35)
        print(rel_out, flush=True)
        wait_voxi_sub_ready(target, 30)
        reapplied = adb_sh(target, f"{JAVA_PATCH} apply && {JAVA_PATCH} reset-ims && touch {MARKER}", 30)
        guard("PATCH_APPLIED_OK" in reapplied, "刷新后重校验失败")

    chk = adb_sh(target, "dumpsys carrier_config | grep -F 'qns.block_iwlan_in_international_roaming_without_wwan_bool' || true", 12)
    guard("false" in chk, "mOverrideConfigs 中未检出 qns.block_iwlan...=false")
    print("QNS_OVERRIDE_VERIFIED: QNS 放行已生效且真实 SIM IMSI 已还原", flush=True)
    return target


def detect_active_ssid(target):
    env_ssid = os.environ.get("WIFI_SSID", "").strip()
    if env_ssid:
        return env_ssid
    w = adb_sh(target, "cmd wifi status", 8)
    m = re.search(r'SSID: "([^"]+)"', w)
    guard(m, "请先将手机连接到可用的 Wi-Fi 网络（或通过 WIFI_SSID 环境变量指定）")
    return m.group(1)


def wait_wifi_connected(target, expected_ssid, timeout_sec=25):
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        w = adb_sh(target, "cmd wifi status", 8)
        if f'SSID: "{expected_ssid}"' in w and re.search(r"IP: /[0-9.]+", w):
            return w
        time.sleep(1.0)
    raise RuntimeError(f"飞行模式下 Wi-Fi 未在 {timeout_sec} 秒内重连上 {expected_ssid}")


def test_direct_airplane(keep_on_success=False):
    target = pick_adb_target()
    ssid = detect_active_ssid(target)
    if not is_qns_override_active(target):
        apply_and_reload(target, force_reload=True)
    else:
        print("检测到 QNS 放行配置与真实 IMSI 已就绪，直接进入飞行模式直连测试...", flush=True)
        ensure_patch_jar(target)
        adb_sh(target, f"{JAVA_PATCH} clear-test-override && {JAVA_PATCH} apply", 25)

    orig_apm = adb_sh(target, "settings get global airplane_mode_on", 8).strip()
    orig_http = adb_sh(target, "settings get global captive_portal_http_url", 8).strip()
    orig_https = adb_sh(target, "settings get global captive_portal_https_url", 8).strip()
    phone_ts = adb_sh(target, "date '+%m-%d %H:%M:%S.000'", 8)
    succeeded = False

    try:
        adb_sh(target, f"settings put global captive_portal_http_url '{CN_HTTP}' && settings put global captive_portal_https_url '{CN_HTTPS}'", 10)
        print("开启飞行模式以彻底断开境外漫游基站，并重连当前 Wi-Fi...", flush=True)
        adb_sh(target, "cmd connectivity airplane-mode enable", 12)
        time.sleep(2.5)
        adb_sh(target, "cmd wifi set-wifi-enabled disabled && sleep 2.2 && cmd wifi set-wifi-enabled enabled", 15)
        wait_wifi_connected(target, ssid, 25)
        adb_sh(target, f"{JAVA_PATCH} reset-ims || true", 20)

        deadline = time.monotonic() + 50
        while time.monotonic() < deadline:
            res = adb_sh(
                target,
                f"{WFC}; "
                "dumpsys activity service com.google.android.iwlan/.IwlanDataService | "
                "awk '/Has ePDG connected for normal session: true/{print \"EPDG_OK\"}'; "
                f'logcat -b main -b radio -d -v time -T "{phone_ts}" | '
                'grep -E " [VDIWE]/(IKE|EAP|EpdgTunnelManager|QNS_)" | '
                'grep -Eo "isBlockIwlanInInternationalRoamWithoutWwan:(true|false)|Selected first ePDG address /[0-9.]+|Decoded message: EAP-(SUCCESS|FAILURE)|Tunnel opened!|Closing tunnel: error: TYPE: [A-Z_]+( ERR: [0-9]+)?" | tail -2 || true',
                10
            )
            wfc_ready = "00000000 00000001" in res
            epdg_ok = "EPDG_OK" in res
            tail_lines = [ln.strip() for ln in res.splitlines() if any(k in ln for k in ("isBlockIwlan", "ePDG", "EAP-", "Tunnel", "Closing"))]
            print(
                f"Direct Airplane | WFC={'READY' if wfc_ready else 'waiting'} "
                f"ePDG={'OK' if epdg_ok else 'pending'}"
                f"{(' | ' + ' / '.join(tail_lines)) if tail_lines else ''}",
                flush=True
            )
            if wfc_ready and epdg_ok:
                succeeded = True
                print("DIRECT_AIRPLANE_WFC_SUCCESS: 飞行模式 + 当前 Wi-Fi 直连已成功拉起 VOXI Wi-Fi Calling！", flush=True)
                break
            time.sleep(3)

        logs = adb_sh(
            target,
            f'logcat -b main -b radio -d -v time -T "{phone_ts}" | '
            'grep -E " [VDIWE]/(IKE|EAP|EpdgTunnelManager|IwlanDataService|QNS_)" | '
            'grep -Eo "evaluate isAllowed for transportType:WLAN.*|availability Iwlan:[a-z]+ Cellular:[a-z]+|Selected first ePDG address /[0-9.]+|Decoded message: EAP-(SUCCESS|FAILURE)|IKE Session fatal error in [A-Za-z]+|Tunnel opened!|Closing tunnel: error: TYPE: [A-Z_]+( ERR: [0-9]+)?" | tail -30 || true',
            12
        )
        if logs:
            print("=== 关键日志 ===", flush=True)
            print(logs, flush=True)
    finally:
        for key, old_val in (("captive_portal_http_url", orig_http), ("captive_portal_https_url", orig_https)):
            if old_val in ("", "null"):
                adb_sh(target, f"settings delete global {key}", 8)
            else:
                adb_sh(target, f"settings put global {key} '{old_val}'", 8)
        if not (succeeded and keep_on_success):
            if orig_apm == "0":
                adb_sh(target, "cmd connectivity airplane-mode disable", 12)
                print("AIRPLANE_MODE_RESTORED: 已恢复关闭飞行模式与默认连通性检测", flush=True)
        else:
            print("KEEPING_AIRPLANE_MODE: Wi-Fi Calling 已在线，按请求保持飞行模式 + Wi-Fi 状态", flush=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "--apply"
    guard(mode in ("--apply", "--test-direct", "--test-direct-keep"),
          "用法: python3 qns_patch.py [--apply | --test-direct | --test-direct-keep]")
    if mode == "--apply":
        apply_and_reload(force_reload=True)
    elif mode == "--test-direct":
        test_direct_airplane(keep_on_success=False)
    elif mode == "--test-direct-keep":
        test_direct_airplane(keep_on_success=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("STOP:", e)
        sys.exit(1)
