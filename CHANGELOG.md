# 更新记录 (Changelog)

所有日期均采用 `YYYY-MM-DD` 格式。

## 2026-12-26

### `projects/pixel-voxi-wfc` — 室内弱信号与双卡 IMS 注册稳定性重构
- **两阶段无损注册状态机（消除 `0ms` 双重重置冲撞）**：修复上游点按「IMS 注册状态」及快捷磁贴时在 `overrideConfig` 广播 `ACTION_CARRIER_CONFIG_CHANGED` 后 `0ms` 立即调用 `ITelephony.resetIms(slotIndex)` 掐断基带正在建立的 `ims` PDN / ePDG 握手、触发 T3396/SIP 退避定时器的缺陷。改为**第一阶段 3.6 秒自然收敛等待**（已自动注册则直接完成，不打断基带），**第二阶段仅在未收敛时执行 `resetIms` 并轮询最长 15 秒**，适配室内弱信号蜂窝承载建立（8–14s）与跨国 ePDG 隧道握手（8–13s）。
- **修复 `PersistableBundle.putAll` 合并导致室内关不掉 `VoNR` 的缺陷**：上游 `ImsModifier.buildBundle` 仅在 `if (enableXxx)` 为真时写入布尔项、关闭时漏写 `false`，导致 AOSP `CarrierConfigLoader.overrideConfig` 内存合并保留旧 `true`。现对 `VoLTE`、`VoWiFi`、`VoNR`、`VT`、`UT`、`CrossSIM`、`漫游飞行 VoWiFi` 等所有开关显式写入 `true/false`，使室内 5G SA（`n78`）边缘信号下关闭 `VoNR` 后能真正回落并稳定锚定低频 4G LTE `VoLTE`。
- **旁路 Provisioning 门控并同步系统级用户开关（`syncImsUserSettingsSafely`）**：补齐 `KEY_CARRIER_VOLTE_PROVISIONING_REQUIRED_BOOL = false`、`KEY_CARRIER_UT_PROVISIONING_REQUIRED_BOOL = false` 与默认开关项，并在特权委托期内同步 `ProvisioningManager`（`LTE`/`IWLAN`/`NR` 语音能力激活态）与 `ImsMmTelManager`（`setAdvancedCallingSettingEnabled`、`setVoWiFiSettingEnabled`、`setVoWiFiRoamingSettingEnabled`、`setVoNRSettingEnabled`）。
- **前台实时状态自动回写与漫游未开飞行精准提示**：在 `IMS` 页新增前台 `RESUMED` 态每 5 秒自动刷新注册状态，避免后台延后 2–3 秒注册成功后界面开关仍卡在关闭；海外卡在未开启飞行模式时注册失败则精准提示开启「漫游飞行通话」磁贴，并补充第 4 项单元测试（`DualSimChinaHelperTest`）。

### `ci` — 修复 GitHub Actions `sdkmanager` 废弃 `tools` 包构建报错
- **移除过时的 `android-actions/setup-android@v3`**：Ubuntu 24.04 Runner 预装 `cmdline-tools 16.0` 已彻底移除古早 `tools` 包名，导致 `setup-android@v3` 报错退出。现改为直接使用预装 `$ANDROID_SDK_ROOT` 搭配 `sdkmanager` 按需安装 `platforms;android-36` 与 `build-tools;35.0.0`。

## 2026-12-21

### `docs` — QNS 机制详解、完整突破复盘与跨机型 / 跨 eSIM 可行性矩阵
- **新增全景参考文档 `docs/qns-and-device-esim-compatibility.md`**：系统梳理 AOSP `QualifiedNetworksService` (`com.android.qns`) 在电话网络栈中的准入裁判机制、从 `ERR: 16377` 与本地 0 发包死锁到 6 秒免代理直连的五步完整破局链条，以及推广至其他手机（Pixel 全系、类原生安卓、小米 HyperOS、一加/OPPO/vivo/三星、iPhone）与其他国家/运营商 eSIM（Vodafone/Lebara 系、美卡 T-Mobile/Ultra/Tello 与港卡、giffgaff/EE/Three 锁归属国 IP 系）的二维可行性矩阵与自测鉴别方法。

## 2026-12-19

### `projects/pixel-voxi-wfc` — 国内双卡增强与界面文案精简
- **开机静默恢复配置（`BootAutoReapplier`）**：将重启后恢复逻辑升级至 `Application.onCreate()` 进程级 `Shizuku` Sticky 监听。手机重启且 Shevery/Shizuku 就绪后无需打开 App 界面即可在后台自动恢复双卡配置；自动跳过国内 `460` 非漫游卡的 `CarrierId` 瞬时切换，避免国内主力卡 5G 数据断流。
- **下拉快捷磁贴「漫游飞行通话」（`RoamingVoWiFiTileService`）**：新增一键切换磁贴与特权 `AirplaneWfcController`。点亮时自动完成海外卡 QNS 解锁校验、开启飞行模式、保持/重开 Wi-Fi、国内 Wi-Fi 未过校验时自动补写 `.cn` `generate_204`、触发 `resetIms` 并实时轮询显示 `VoWiFi 已就绪`；关闭时一键退出飞行模式回到 `双卡待机`。
- **国内授时修复（`ntp.aliyun.com`）**：在「附加」页新增一键切换阿里云 NTP 授时与一键恢复系统默认授时，解决国内重启后 `time.android.com` 同步超时导致时钟漂移及证书校验失败的问题。
- **界面文案全面精简**：将新增开关、卡片说明与磁贴按钮全部收敛为与上游一致的一句话简短文案（`漫游飞行 VoWiFi`、`开机自动恢复配置`、`国内授时修复`、`漫游飞行通话`）。
- **双变体 APK 说明与单元测试**：补充 `DualSimChinaHelperTest` 双卡识别单元测试，并在文档与 CI 发布说明中明确共存版与替换版两个 APK 的签名机制差异及选型建议。
- **Shizuku 免 Root 开源生态指南**：新增 `docs/shizuku-ecosystem-for-pixel-cn.md`，整理 Pixel 回国常用的免 Root 开源工具组合（后台冻结、双向内录通话录音、开屏跳过、安装器接管、App Ops 权限审计与开源应用静默追新）。

### `mobile-fixed` — 仓库初始化与 VOXI VoWiFi 免 Root 解锁方案归档
- **多子项目仓库架构**：建立 `mobile-fixed` Monorepo 目录规范（`projects/`、`docs/`、`dist/` 与 `.github/workflows/` 手动构建工作流）。
- **VOXI / Vodafone UK 免 Root 直连解锁**：完成英国出口零 PF `utun199` A/B 对照实测，确认 `ERR: 16377` 为漫游基站附着策略拦截而非出口 IP 限制；通过覆写 `qns.block_iwlan_in_international_roaming_without_wwan_bool = false` 及全 `null` 参数的 `setCarrierTestOverride` 安全热重载 QNS，实现飞行模式 + 普通宽带 Wi-Fi 下 6 秒直连拉起原生 Wi-Fi Calling。
