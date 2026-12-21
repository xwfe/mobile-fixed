# Pixel (Android 17) 免 Root 解锁英国 VOXI / Vodafone UK 原生 Wi-Fi Calling 与国内双卡增强

更新日期：2026-12-19

## 一句话结论

在**未 Root** 的 Google Pixel 系列手机（已实测 Pixel 9 Pro / Android 17 `CP3A.261005.005`）上，配合 **Shevery**（或 Shizuku）与本仓库定制版 **Carrier IMS**，**不需要刷机、不需要 Xposed、不需要英国 VPN/代理节点**即可在家里普通宽带 Wi-Fi 下 6 秒拉起英国 VOXI（Vodafone UK，`MCC 234 / MNC 15`）原生 Wi-Fi Calling，并针对**中国大陆主力卡 + 英国 VOXI 保号卡**双卡日常使用集成了三项无感增强：

1. **开机自动恢复配置**：手机重启后一旦 Shevery 就绪，无需打开 App 界面，后台自动恢复国内卡 `5G NR / 5GA / VoLTE / VoNR`（智能跳过国内 `460` 非漫游卡的 CarrierId 切换，不断 5G 流量）与 VOXI 卡的 `漫游飞行 VoWiFi` 解锁。
2. **下拉控制中心「漫游飞行通话」一键磁贴**：点亮磁贴自动完成「QNS 解锁校验 → 切飞行模式 → 重开 Wi-Fi → 国内未过校验时自动补写 `.cn` `generate_204` → 触发 IMS 注册并显示 `VoWiFi 已就绪`」；打完电话再点一下磁贴，一键关闭飞行模式回到 `双卡待机`。
3. **国内授时修复**：在「附加」页一键将系统默认 `time.android.com` 切换为阿里云 `ntp.aliyun.com`（支持一键恢复默认），消除国内重启后时间同步超时引发的 TLS 与 VoWiFi 隧道证书校验失败。

## 为什么构建产物会有两个 APK？（如何选择）

两个安装包里的**功能代码 100% 一模一样**，唯一区别只有 **Android 包名（`applicationId`）和桌面图标名称**。原因是 Android 签名校验机制规定：**同包名的 App 若签名密钥与原作者发布密钥不同，系统禁止直接覆盖安装（必须先卸载旧版）**。因此提供两种变体按需选用其一即可：

| 安装包文件名 | 包名 (`applicationId`) | 桌面名称 | 适用场景 |
| :--- | :--- | :--- | :--- |
| `carrier-ims-voxi-coexist-*.apk` | `io.github.vvb2060.ims.voxi` | **Carrier IMS VOXI** | **推荐测试/过渡使用**：换了独立包名，无需卸载手机里原有的上游 `Carrier IMS`，两者可直接并存对照。 |
| `carrier-ims-mod-*-voxi.apk` | `io.github.vvb2060.ims.mod` | **Carrier IMS** | **推荐长期主力使用**：与上游原版同包名；卸载原版后安装此包，桌面上只保留一个干净图标。 |

## 子项目目录

- `docs/`
  - [QNS 机制详解、完整破局过程与跨机型 / 跨 eSIM 可行性矩阵](../../docs/qns-and-device-esim-compatibility.md)：通俗拆解 QNS 到底是什么、五步完整破局链条，以及不同手机品牌与全球主流海外 eSIM 的适用性对照表。
  - [排障复盘与根因拆解](./docs/root-cause-and-ab-test.md)：记录英国出口零 PF `utun199` A/B 对照实验、Vodafone `ERR: 16377` 与 `ERR: 24` 的真实含义、状态栏偶现漫游运营商名称的原因，以及 Android 17 QNS 源码中的三道机关。
  - [为什么依赖 Shizuku / Shevery](./docs/why-shizuku-and-architecture.md)：用通俗语言拆解 Android `MODIFY_PHONE_STATE` 与禁止 `shell` UID 直调的双重门禁、`startDelegateShellPermissionIdentity` 借壳原理，以及与同类开源方案的对比。
  - [国内双卡日常增强设计与使用指南](./docs/china-dual-sim-enhancements.md)：详解开机自动恢复配置、下拉「漫游飞行通话」磁贴与国内授时修复的实现机制。
  - [Pixel 回国 Shizuku 免 Root 开源工具生态精选](../../docs/shizuku-ecosystem-for-pixel-cn.md)：复用现有 Shevery 特权通道解决国产 App 后台压制、原生双向通话录音、开屏广告跳过与静默安装追新。
- `patches/`
  - [`apply_voxi_qns_patch.py`](./patches/apply_voxi_qns_patch.py)：面向 `ryfineZ/carrier-ims-for-pixel` 跨版本升级的幂等源码补丁脚本（供 GitHub Actions 云端自动构建与本地编译共用）。
  - [`voxi-qns-fix-v3.9.1.patch`](./patches/voxi-qns-fix-v3.9.1.patch)：针对上游 `3.9.1` 稳定版的完整基准 Git Diff。
- `tools/`
  - [`QnsPatch.java`](./tools/QnsPatch.java) & [`qns_patch.py`](./tools/qns_patch.py)：无需重装 APK、直接通过 ADB 调用现有 Carrier IMS 接口完成 QNS 放行注入、全 `null` 安全重载与飞行模式直连验证的工具。
  - [`gateway.sh`](./tools/gateway.sh)、[`WifiTrial.java`](./tools/WifiTrial.java)、[`trial.py`](./tools/trial.py)：Mac 端零 PF（`utun199` + `/32` 主机路由）英国 `UDP 500/4500` 出口受控 A/B 测试套件（带双端看门狗自动回滚）。

## 回国后双卡最省心的配置与日常用法

### 1. 首次一次性设置（设置好后重启也无需再管）

1. 安装任一变体 APK，并在 **Shevery** 中勾选授权（建议在 Shevery 中开启无线调试开机自启）。
2. 打开 App **「IMS」** 页：
   - 选中 **国内主力卡（SIM 1）**：确认 `5G NR`、`5GA/5G+ 图标显示`、`5G信号强度调整`、`VoLTE`、`VoNR` 已开启（切换任一开关即自动保存该卡配置）。
   - 选中 **英国 VOXI（SIM 2）**：确认 `VoWiFi` 与 **`漫游飞行 VoWiFi`** 已开启（关闭 VOXI 的系统「数据漫游」开关防止走漫游流量）。
3. 打开 App **「附加」** 页：
   - **网络验证修复**：点击「一键修复网络」（写入 `.cn` `generate_204` 校验地址，消除国内 Wi-Fi 感叹号）。
   - **国内授时修复**：点击「一键切换国内授时」（切换为 `ntp.aliyun.com`）。
   - **开机自动恢复配置**：保持开关开启（默认已开启）。
   - **快捷开关**：点击 **「漫游飞行通话」**，在系统弹窗中点「添加」，将磁贴加入下拉快捷控制中心。

### 2. 日常两种状态秒切

- **平时 99% 时间（磁贴关闭 · 显示「双卡待机」）**：
  - 国内卡正常用 5G 流量与 VoLTE/VoNR 电话；
  - VOXI 卡驻留国内联通/移动漫游信号，**免费秒收英国银行 / 2FA 验证码短信（£0）**，零额外耗电。
- **需要接打英国电话 / 发英国套餐内短信时（下拉点亮「漫游飞行通话」磁贴）**：
  - 磁贴自动切飞行模式切断漫游基站、自动重开并校验 Wi-Fi、自动触发 VOXI IMS 注册；
  - 约 5～8 秒磁贴副标题变为 **「VoWiFi 已就绪」**，直接打开系统电话/短信即可按英国本土套餐免费拨打英国号码；
  - 通话结束后，再点一下磁贴即可关闭飞行模式，自动回到「双卡待机」。

### 3. 电脑端脚本即时验证（可选）

```bash
# 仅注入 QNS 放行并完成全 null 安全重载
python3 projects/pixel-voxi-wfc/tools/qns_patch.py --apply

# 一键注入 + 切飞行模式直连拉起 VoWiFi 并保持在线
python3 projects/pixel-voxi-wfc/tools/qns_patch.py --test-direct-keep
```
