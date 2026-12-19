# Pixel (Android 17) 免 Root 解锁英国 VOXI / Vodafone UK 原生 Wi-Fi Calling

更新日期：2026-12-19

## 一句话结论

在**未 Root** 的 Google Pixel 系列手机（已实测 Pixel 9 Pro / Android 17 `CP3A.261005.005`）上，英国 VOXI（Vodafone UK，`MCC 234 / MNC 15`）在国内/海外漫游环境下拉起系统原生 Wi-Fi Calling（VoWiFi）**不需要刷机、不需要 Xposed，甚至不需要英国 VPN/代理节点**。只要同时满足以下两个条件，连家里普通宽带 Wi-Fi 6 秒内即可拉起：

1. **开启飞行模式彻底断开境外漫游基站**（避免 Vodafone 核心网检测到 SIM 卡附着在境外基站上而返回私有拒绝码 `16377`）。
2. **解除 Pixel 本地 QNS 的国际漫游无蜂窝拦截并安全热重载 QNS**（把 `qns.block_iwlan_in_international_roaming_without_wwan_bool` 覆写为 `false`，并通过全 `null` 清理的 `CarrierId` 瞬时切换触发 `QnsCarrierConfigManager` 重新加载配置，同时保留真实 SIM 卡 IMSI）。

## 子项目目录

- `docs/`
  - [排障复盘与根因拆解](./docs/root-cause-and-ab-test.md)：记录英国出口零 PF `utun199` A/B 对照实验、Vodafone `ERR: 16377` 与 `ERR: 24` 的真实含义、状态栏偶现漫游运营商名称的原因，以及 Android 17 QNS 源码中的三道机关。
  - [为什么依赖 Shizuku / Shevery](./docs/why-shizuku-and-architecture.md)：用通俗语言拆解 Android `MODIFY_PHONE_STATE` 与禁止 `shell` UID 直调的双重门禁、`startDelegateShellPermissionIdentity` 借壳原理，以及与同类开源方案的对比。
- `patches/`
  - [`apply_voxi_qns_patch.py`](./patches/apply_voxi_qns_patch.py)：面向 `ryfineZ/carrier-ims-for-pixel` 跨版本升级的幂等源码补丁脚本（供 GitHub Actions 云端自动构建与本地编译共用）。
  - [`voxi-qns-fix-v3.9.1.patch`](./patches/voxi-qns-fix-v3.9.1.patch)：针对上游 `3.9.1` 稳定版的基准 Git Diff 参考。
- `tools/`
  - [`QnsPatch.java`](./tools/QnsPatch.java) & [`qns_patch.py`](./tools/qns_patch.py)：无需重装 APK、直接通过 ADB 调用现有 Carrier IMS 接口完成 QNS 放行注入、全 `null` 安全重载与飞行模式直连验证的工具。
  - [`gateway.sh`](./tools/gateway.sh)、[`WifiTrial.java`](./tools/WifiTrial.java)、[`trial.py`](./tools/trial.py)：Mac 端零 PF（`utun199` + `/32` 主机路由）英国 `UDP 500/4500` 出口受控 A/B 测试套件（带双端看门狗自动回滚）。

## 日常最省心的两种场景

### 场景 1：日常 99% 的时间（免费收短信 / 2FA 验证码 + 保号）

- **不需要开启 Wi-Fi Calling**。
- VOXI 在中国大陆漫游驻网（联通/移动 `R` 信号）下**接收短信完全免费（£0）**，来电只响不接也不扣费。
- **防扣费设置**：关闭 VOXI 卡的「数据漫游」开关，默认上网数据卡保持选国内卡。
- **保号周期**：每 180 天内产生一次余额变动（例如充值 £5 或发一条付费短信）即可长期保号。

### 场景 2：需要免费接打英国电话 / 按英国本土资费发短信

#### 方式 A：安装定制版 Carrier IMS APK（推荐，彻底脱离电脑）

可直接在本仓库 **GitHub Actions → Build Pixel Carrier IMS (VOXI Edition)** 手动触发编译最新稳定版 APK（或使用本地 `dist/` 中已编译好的安装包）：

- **共存版** `carrier-ims-voxi-coexist-*.apk`（包名 `io.github.vvb2060.ims.voxi`，桌面名 **Carrier IMS VOXI**）：可与手机现有的原版 Carrier IMS 直接并存安装，无需卸载旧版。
- **替换版** `carrier-ims-mod-voxi-*.apk`（包名 `io.github.vvb2060.ims.mod`，桌面名 **Carrier IMS**）：卸载旧版后安装可只保留一个图标。

**手机端操作步骤（仅手机重启后需点一次）：**

1. 确保 **Shevery**（或 Shizuku）正在运行，并给定制版 Carrier IMS 授予权限。
2. 打开定制版 Carrier IMS，选中 **VOXI** 卡：
   - 确认 **VoWiFi** 与 **漫游飞行模式 VoWiFi 解锁 (QNS)** 开关均为开启（每次开机首次应用时会自动执行约 4.5 秒的 QNS 安全热重载，不会清空 IMSI；同一开机周期内后续切换均为毫秒级生效）。
   - 若在国内直连宽带 Wi-Fi 下使用，在「附加」页开启「修复网络连通性检测」（确保飞行模式下 Wi-Fi 能通过系统 `VALIDATED` 校验）。
3. **拉起通话**：开启**飞行模式** → 打开 **Wi-Fi** 连上宽带 → 等待 5～15 秒，状态栏出现 Wi-Fi Calling 标识即可按英国本土套餐接打电话与收发短信。
4. **状态栏名称小提示**：刚切飞行模式时若短暂显示 `中国联通 VoWiFi` 属正常文字缓存现象（由 `wfc_spn_format_idx_int=6` 套用刚断开的漫游网络名所致），等蜂窝驻网缓存清空后会自动变为 `Vodafone VoWiFi`；只要顶栏小飞机图标亮着，底层隧道 100% 直连英国 Vodafone ePDG，也可在 App 的「运营商名称」里固定填 `VOXI`。

#### 方式 B：使用电脑端脚本即时注入验证（免换装 APK）

如果手机上装的是上游原版 `Carrier IMS`，也可以连上 USB 直接通过 `tools/qns_patch.py` 注入并拉起：

```bash
# 仅注入 QNS 放行并完成全 null 安全重载
python3 projects/pixel-voxi-wfc/tools/qns_patch.py --apply

# 一键注入 + 切飞行模式直连拉起 VoWiFi 并保持在线
python3 projects/pixel-voxi-wfc/tools/qns_patch.py --test-direct-keep
```
