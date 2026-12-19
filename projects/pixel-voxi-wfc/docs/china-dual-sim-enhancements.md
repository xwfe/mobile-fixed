# Pixel 9 Pro 回国双卡日常增强：实现机制与功能清单

更新日期：2026-12-19

## 背景：为什么有了 Shevery + Carrier IMS 还能做更多事？

在未 Root 的 Pixel 9 Pro（Android 17）上，普通第三方 App 被沙箱严格隔离；但一旦配合 **Shevery**（基于无线调试/ADB 常驻 `UID 2000` `shell` 进程）与 `IActivityManager.startDelegateShellPermissionIdentity(Os.getuid(), null)`，我们的定制版 `Carrier IMS` 在执行特权 `Instrumentation` 的瞬间会合法继承 `com.android.shell` 拥有的全部系统级权限，包括：

- `MODIFY_PHONE_STATE` / `READ_PRIVILEGED_PHONE_STATE`：覆写 `CarrierConfig`、安全热重载 QNS、重置指定卡槽 IMS、写入运营商 APN；
- `WRITE_SECURE_SETTINGS`：读写 `Settings.Global`（国内 `generate_204` 联网校验地址、系统 `ntp_server` 授时服务器等）；
- `NETWORK_SETTINGS` / `NETWORK_AIRPLANE_MODE`：直接调用 `ConnectivityManager.setAirplaneMode(boolean)` 与 `WifiManager.setWifiEnabled(boolean)`，突破 Android 10+ 禁止普通 App 开关飞行模式与 Wi-Fi 的限制。

围绕**回国后「国内 5G 主力卡 + 英国 VOXI eSIM」**的真实痛点，我们在 `apply_voxi_qns_patch.py` 中新增了三大实用模块。

## 模块 1：开机配合 Shevery 后台静默恢复双卡配置（`BootAutoReapplier`）

### 痛点
Android 17 `user` 正式版上非系统内置 App 只能调用 `overrideConfig(subId, bundle, persistent = false)`（内存级覆写，重启手机后清空）。上游原版把重启恢复逻辑写在了 `MainViewModel` 里，必须每次开机后**手动点开 App 界面**才会触发；而且如果无脑对所有卡执行 QNS 的 `CarrierId` 瞬时切换，还会导致国内 5G 卡白白断网几秒钟。

### 解决方案
1. **进程级 Sticky 监听**：在 `Application.onCreate()` 中注册 `BootAutoReapplier.install(this)`（基于 `Shizuku.addBinderReceivedListenerSticky`）。手机重启后一旦 Shevery 后台自启并向 `ShizukuProvider` 投递 Binder，哪怕用户从未打开 App 界面，`BootAutoReapplier` 也会立即在后台唤醒。
2. **开机幂等锁与双卡就绪等待**：结合内核 `/proc/sys/kernel/random/boot_id` 与 `Settings.Global.BOOT_COUNT` 记录单次开机幂等标记，每个开机周期只执行一次，并与 `MainViewModel` 共享状态防止重复执行；若检测到本地存有 2 张 SIM 卡的配置而开机初期 eSIM 尚未初始化完，会自动等待双卡全部就绪后再一并刷入。
3. **智能区分国内卡与海外漫游卡**：在 `ImsModifier.reloadQnsCarrierIdSafely` 中自动识别 `MCC 460` 且未处于国际漫游状态的国内 SIM 卡，直接跳过 `23410 -> null` 抖动，使国内卡 5G/VoLTE/VoNR 毫秒级无感生效、不掉数据连接；仅对 VOXI 等海外/漫游 SIM 卡执行一次全 `null` 安全 QNS 热重载。

## 模块 2：下拉快捷设置「漫游飞行通话」一键磁贴（`RoamingVoWiFiTileService`）

### 痛点
由于 Vodafone UK 核心网只要检测到 SIM 卡还挂在境外漫游基站上就会返回 `ERR: 16377` 拒绝建立 VoWiFi 隧道，日常在国内想打英国电话时必须手工做一连串动作：「开飞行模式 → 重新点开 Wi-Fi → 等 Wi-Fi 连上 → 进 App 点重启 IMS → 打完电话再关飞行模式」。

### 解决方案
新增 `RoamingVoWiFiTileService` 快捷磁贴与特权 `AirplaneWfcController`（可在 App「附加 → 快捷开关」里一键弹窗添加到系统控制中心）：

- **点亮磁贴（进入 VOXI 语音通话模式）**：
  1. 自动识别机内海外卡（优先匹配非 `460`/`8986` 的漫游卡，如英国 VOXI）；
  2. 检查该卡 QNS `qns.block_iwlan_in_international_roaming_without_wwan_bool` 是否已解锁，若未解锁则先自动补刷解锁；
  3. 通过借壳权限调用 `ConnectivityManager.setAirplaneMode(true)` 断开漫游基站，并双次确认调用 `WifiManager.setWifiEnabled(true)` 确保 Wi-Fi 保持开启；
  4. 等待 Wi-Fi 连接就绪；若检测到国内 Wi-Fi 已连上但因访问不到 Google 默认校验地址而处于未验证（`!`）状态，自动补写国内 `.cn` `generate_204` 地址使其立刻通过系统 `NET_CAPABILITY_VALIDATED`（否则 `IwlanNetworkStatusTracker` 不会发起 ePDG 拨号）；
  5. 调用 `ITelephony.resetIms(slotIndex)` 立即触发注册，并轮询 IMS 状态将磁贴副标题实时更新为 **「VoWiFi 已就绪」**。
- **关闭磁贴（回到双卡蜂窝待机）**：
  - 一键调用 `ConnectivityManager.setAirplaneMode(false)` 关闭飞行模式，国内卡自动恢复 5G 数据，VOXI 自动恢复漫游驻网免费收短信，磁贴副标题恢复为 **「双卡蜂窝待机」**。

## 模块 3：国内阿里云 NTP 授时一键切换（`CaptivePortalFixer` 扩展）

### 痛点
Pixel 原生系统的默认 NTP 授时服务器是 `time.android.com`。在国内不挂全局 UDP 代理的环境下重启手机或飞行模式重连后，系统时间同步会一直超时；一旦手机时钟出现偏差，不仅常规 HTTPS 网页会报证书异常，VOXI 的 IKEv2 / EAP-AKA 安全隧道校验证书有效期时也会直接失败。

### 解决方案
复用 `CaptivePortalFixer` 的 `WRITE_SECURE_SETTINGS` 借壳通道，在 App「附加」页新增 **「国内 NTP 授时修复」** 卡片：
- 一键将 `Settings.Global` 中的 `ntp_server` 写为国内三大运营商均毫秒级可达的 `ntp.aliyun.com`；
- 出国旅行时可随时在同卡片点击「一键恢复系统默认授时」清空覆写回到 `time.android.com`（该设置存储在 `Settings.Global` 数据库中，手机重启后依然持久生效）。
