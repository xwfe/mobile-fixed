# Pixel 9 Pro 回国双卡日常增强：实现机制与功能清单

更新日期：2026-12-26

## 背景：为什么有了 Shevery + Carrier IMS 还能做更多事？

在未 Root 的 Pixel 9 Pro（Android 17）上，普通第三方 App 被沙箱严格隔离；但一旦配合 **Shevery**（基于无线调试/ADB 常驻 `UID 2000` `shell` 进程）与 `IActivityManager.startDelegateShellPermissionIdentity(Os.getuid(), null)`，定制版 `Carrier IMS` 在执行特权 `Instrumentation` 的瞬间会合法继承 `com.android.shell` 拥有的全部系统级权限，包括：

- `MODIFY_PHONE_STATE` / `READ_PRIVILEGED_PHONE_STATE`：覆写 `CarrierConfig`、安全热重载 QNS、重置指定卡槽 IMS、写入运营商 APN、同步 `ProvisioningManager` 与 `ImsMmTelManager` 用户态开关；
- `WRITE_SECURE_SETTINGS`：读写 `Settings.Global`（国内 `generate_204` 联网校验地址、系统 `ntp_server` 授时服务器等）；
- `NETWORK_SETTINGS` / `NETWORK_AIRPLANE_MODE`：直接调用 `ConnectivityManager.setAirplaneMode(boolean)` 与 `WifiManager.setWifiEnabled(boolean)`，突破 Android 10+ 禁止普通 App 开关飞行模式与 Wi-Fi 的限制。

围绕**回国后「国内 5G 主力卡 + 英国 VOXI eSIM」**的真实痛点，`apply_voxi_qns_patch.py` 集成了以下四大模块。

## 模块 1：开机自动恢复配置（`BootAutoReapplier`）

- **界面对应**：`IMS` 页的 **`漫游飞行 VoWiFi`** 开关 + `附加` 页的 **`开机自动恢复配置`** 卡片（含 `立即恢复配置` 按钮）。
- **解决痛点**：Android 17 `user` 正式版上非系统内置 App 只能调用 `overrideConfig(subId, bundle, persistent = false)`（内存级覆写，重启后清空）。上游原版把恢复逻辑写在界面 `MainViewModel` 中，重启后不点开 App 就不会生效；且若无脑对所有卡执行 QNS 的 `CarrierId` 切换，会导致国内 5G 卡白白断流数秒。
- **实现机制**：
  1. **进程级 Sticky 监听**：在 `Application.onCreate()` 注册 `BootAutoReapplier.install(this)`（基于 `Shizuku.addBinderReceivedListenerSticky`）。手机重启后一旦 Shevery 自启并向 `ShizukuProvider` 投递 Binder，无需打开 App 界面即在后台自动唤醒。
  2. **单次开机幂等与双卡等待**：结合内核 `/proc/sys/kernel/random/boot_id` 与 `Settings.Global.BOOT_COUNT` 记录开机幂等标记，每个开机周期仅执行一次；若本地保存了双卡配置而开机初期 eSIM 尚未初始化完毕，会自动等待双卡全部就绪后再一并刷入。
  3. **国内卡防断流优化**：在 `ImsModifier.reloadQnsCarrierIdSafely` 中自动识别 `MCC 460` 且未处于国际漫游状态的国内 SIM 卡，直接跳过 `23410 -> null` 切换，使国内卡 5G/VoLTE/VoNR 毫秒级生效且不断网；仅对 VOXI 等海外/漫游卡执行一次全 `null` 安全 QNS 热重载。

## 模块 2：下拉快捷磁贴「漫游飞行通话」（`RoamingVoWiFiTileService`）

- **界面对应**：`附加` 页 → `快捷开关` → **`漫游飞行通话`** 一键添加按钮。
- **解决痛点**：Vodafone UK 核心网只要检测到 SIM 卡挂在境外漫游基站上就会返回 `ERR: 16377` 拒建 VoWiFi 隧道，以往打电话需要手工执行「开飞行 → 重开 Wi-Fi → 等重连 → 进 App 重启 IMS → 打完关飞行」一长串步骤。
- **实现机制**：
  - **点亮磁贴（进入通话模式）**：
    1. 自动选中机内海外卡（优先匹配非 `460`/`8986` 卡，如英国 VOXI），检查并确保 `qns.block_iwlan_in_international_roaming_without_wwan_bool = false` 已生效；
    2. 通过特权 `AirplaneWfcController` 调用 `ConnectivityManager.setAirplaneMode(true)` 断开漫游基站，并双次确认调用 `WifiManager.setWifiEnabled(true)` 确保 Wi-Fi 保持开启；
    3. 等待 Wi-Fi 连接；若检测到国内 Wi-Fi 因访问不到默认校验地址而处于未验证（`!`）状态，自动补写 `.cn` `generate_204` 地址使其通过 `NET_CAPABILITY_VALIDATED`；
    4. 先给予 3.6 秒自然收敛窗口（不打断 Wi-Fi 校验通过后自动发起的 ePDG 握手），若仍未注册再调用 `ITelephony.resetIms(slotIndex)` 并轮询最长 15 秒，注册完成后将磁贴副标题更新为 **`VoWiFi 已就绪`**。
  - **关闭磁贴（回到日常模式）**：一键调用 `ConnectivityManager.setAirplaneMode(false)` 关闭飞行模式，国内卡自动恢复 5G 流量，VOXI 恢复漫游驻网免费收短信，副标题恢复为 **`双卡待机`**。

## 模块 3：国内授时修复（`CaptivePortalFixer` 扩展）

- **界面对应**：`附加` 页 → **`国内授时修复`** 卡片（`一键切换国内授时` / `一键恢复默认`）。
- **解决痛点**：Pixel 默认授时服务器 `time.android.com` 在国内无全局 UDP 代理时容易超时；一旦重启后系统时钟漂移，HTTPS 网页及 VOXI 的 IKEv2 / EAP-AKA 证书有效期校验都会失败。
- **实现机制**：复用 `CaptivePortalFixer` 的 `WRITE_SECURE_SETTINGS` 借壳通道，一键将 `Settings.Global` 中的 `ntp_server` 切换为 `ntp.aliyun.com`（持久化保存在系统设置数据库中，重启后依然有效），出国时可一键清空恢复系统默认。

## 模块 4：室内弱信号与双卡 IMS 注册稳定性增强（根治「IMS 暂未注册成功」与国内卡「始终不成功」）

- **解决痛点**：上游原版在室内弱信号或双卡跨网环境下点按 `IMS 注册状态` 时，经常随机弹出 **`IMS 暂未注册成功`**；且对于中国电信等 `460` 内地卡，在室内连着满格 Wi-Fi、蜂窝只有 1–2 格弱信号时甚至会出现 **`subId=1 registered=false` 始终不成功**。
- **五大原版缺陷与根治方案**：
  1. **禁止国内 `460` 卡强开 `VoWiFi` 触发 QNS 死胡同 `IWLAN` 劫持**：中国电信/移动/联通等 `460` 内地卡不提供公网 3GPP ePDG 服务器，但原版点注册时无脑强开 `VoWiFi = true`。一旦系统写入 `wfc_ims_enabled = 1`，在室内蜂窝弱信号且连着满格 Wi-Fi 时，Pixel `QNS` 会把电信卡的 `IMS` 通道从蜂窝切到永远连不上的 `IWLAN`，彻底堵死蜂窝 VoLTE。现对 `460` 国内卡点注册时自动套用最佳蜂窝组合（`VoLTE = ON`、`VoWiFi = OFF`、`VoNR = OFF`），并通过 `ImsMmTelManager.setVoWiFiSettingEnabled(false)` 双向彻底清除系统数据库残留态。
  2. **两阶段无损注册状态机（消除 `0ms` 双重重置冲撞 + 国内卡 15s 收敛窗口）**：原版点注册时在 `overrideConfig` 后 **`0ms` 无等待**立即调用 `ITelephony.resetIms(slotIndex)` 腰斩基带正在进行的握手。现对国内 `460` 卡提供**第一阶段 15 秒无损收敛等待**（适配 Android 17 上电信 `460/11` 15–60 秒的注册周期；海外卡为 3.6 秒），**第二阶段仅在未收敛时才调用单次 `resetIms` 并轮询 15 秒**。
  3. **修复 `PersistableBundle.putAll` 合并漏洞与上游推荐 APN 污染**：所有布尔开关在 `buildBundle` 中显式写入 `true/false`；同时修复上游「写入推荐 APN」对 `460` 卡错误附加 `ims` 类型（`apn=ctnet` 写为 `default,supl,ims` 会将专用 `ims` 信令劫持到公网 `ctnet`）的严重 Bug，自动剥离数据 APN 中的 `ims` 并独立补齐专用 `apn=ims`（`type=ims`、`IPV4V6`）记录。
  4. **旁路 Provisioning 激活门控并双向同步系统级用户开关（`syncImsUserSettingsSafely`）**：显式写入免 Provisioning 门控键值，并在特权委托期内双向同步 `ProvisioningManager` 与 `ImsMmTelManager` 用户开关（含 `true` 与 `false` 回写）。
  5. **前台 `5 秒` 实时状态自刷新与分场景精准提示**：`MainActivity` 在前台 `RESUMED` 态且停留在 `IMS` 页时每 5 秒静默刷新注册状态（后台零轮询）；海外卡未开飞行模式时提示点亮「漫游飞行通话」磁贴，国内卡超过 30 秒仍在与核心网握手时提示勿反复连点重置。
