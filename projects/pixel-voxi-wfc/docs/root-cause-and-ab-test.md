# 排障复盘与根因拆解：从 `ERR: 16377` 到免 Root 直连 `Tunnel opened!`

更新日期：2026-12-19

## 1. 现象回顾：为什么一开始怎么调都连不上？

最初在未 Root 的 Pixel 9 Pro（Android 17 `CP3A.261005.005`）上使用英国 VOXI eSIM（`MCC 234 / MNC 15`）漫游驻网国内基站时，遇到了进退两难的死锁：

- **不开飞行模式（挂着国内漫游信号连 Wi-Fi）**：手机能向 Vodafone UK 的 3 台 ePDG 服务器（`148.252.188.96`、`88.82.11.221`、`88.82.11.208`）发起 UDP `500/4500` 握手，且 SIM 卡鉴权已经通过（`Decoded message: EAP-SUCCESS`），但在最后建立 IPsec 隧道的 `CreateIkeLocalIkeAuthPostEap` 阶段，服务器立刻断开并返回私有错误码：
  `IWLAN_IKE_PROTOCOL_EXCEPTION ERR: 16377`
- **开飞行模式（想断开国内基站只连 Wi-Fi）**：Pixel 系统内部的 QNS（`com.android.qns`）直接在手机本地把 Wi-Fi Calling 拦死，连一个 UDP 数据包都不往外发。

## 2. 第一步实证：英国出口 A/B 测试 100% 排除本地网络与 IP 拦截

为了验证 `ERR: 16377` 到底是因为“国内 IP 被英国 Vodafone 拦截 / 家里路由器拦了 IPSec”，还是“运营商核心网策略拦截”，我们在 Mac 上搭建了零 PF（避开 macOS 26 XNU `pfctl route-to` 内核崩溃问题）、基于独立 `utun199` + 3 条 `/32` 主机路由的英国出口测试环境，只把 Pixel 发往 3 台 Vodafone ePDG 的 `UDP 500/4500` 流量送进已验证的英国 `loc=GB` 节点。

**实测数据（保持国内漫游信号不变，仅把出口换成英国 IP）：**

- 6 个目标端点（3 台 ePDG 的 `500` 和 `4500` 端口）全部产生双向加密流量，峰值 `Tx 14,568 字节`、`Rx 5,679 字节`。
- 3 台 ePDG 依然全部跑完 `Decoded message: EAP-SUCCESS`，随后**一模一样地在 `CreateIkeLocalIkeAuthPostEap` 返回 `ERR: 16377`**。

**结论一锤定音**：`16377`（落在 IKEv2 私有错误码范围 `8192–16383`）与出口 IP 在不在英国毫无关系。真正原因是 **VOXI / Vodafone UK 官方禁止国际漫游态下使用 Wi-Fi Calling**——只要这张 SIM 卡当前附着在境外蜂窝基站上，运营商核心网（HSS）记录到漫游驻网状态，ePDG 就会在 SIM 卡鉴权通过后直接拒建隧道。

## 3. 第二步深挖：Android 17 QNS 源码里的三道机关

既然必须开飞行模式断开国内基站才能避开 `16377`，那为什么开了飞行模式且装了 `Carrier IMS` 后，Pixel 还是发不出包？核对 Android 17（`android17-qpr2-release`）AOSP 源码与 `ryfineZ/carrier-ims-for-pixel` 源码后，定位到了三个环环相扣的问题：

### 机关一：原版开源工具漏掉了 QNS 飞行模式漫游拦截键

在 AOSP `AccessNetworkEvaluator.java` 中，QNS 判断是否允许走 WLAN 时有一段专门针对国际漫游 + 无蜂窝网络（飞行模式）的检查：

```java
if (mNetCapability == NetworkCapabilities.NET_CAPABILITY_IMS
        && (mQnsEventDispatcher.isAirplaneModeToggleOn() || !isCellularAvailable())
        && mIwlanNetworkStatusTracker.isInternationalRoaming(mSlotIndex)) {
    boolean isBlockIwlan = mConfigManager.blockIwlanInInternationalRoamWithoutWwan();
    if (isBlockIwlan) {
        return false;
    }
}
```

Google 给英国 Vodafone（`234-15`）内置的配置默认把 `qns.block_iwlan_in_international_roaming_without_wwan_bool` 设成了 `true`。而原版 `carrier-ims-for-pixel`（以及 `pixel-ims-apn-tuner`、`PixelCarrierSettings`）在开启 VoWiFi 时只写了 `carrier_wfc_ims_available_bool` 等常规键，漏掉了这条 `qns.*` 键。

核对 Android 17 的 `CarrierConfigLoader.java` 后确认：正式版系统（`user` build）的 `OVERRIDE_BLOCKLIST_ON_USER_BUILD` 黑名单里**只有 2 个卫星通信键**，完全允许通过 `overrideConfig()` 把 `qns.block_iwlan_in_international_roaming_without_wwan_bool` 覆写成 `false`；而且 `QnsUtils.getConfig()` 会**优先读取 `CarrierConfigManager` 中的覆写值**。

### 机关二：QNS 收到配置广播后默认不刷新该字段

直接调用 `overrideConfig()` 写入 `false` 后，飞行模式下依然会被拦（日志仍打印 `isBlockIwlanInInternationalRoamWithoutWwan:true`）。查看 `QnsCarrierConfigManager.java` 第 1068～1078 行找到了原因：

```java
if (mCurrCarrierId != newCarrierID) {
    mCurrCarrierId = newCarrierID;
    loadQnsConfigurations(); // 只有 CarrierId 变化时才会重新读取 mIsBlockIwlan...
} else {
    if (isQnsConfigChanged()) { // 同一个 CarrierId 下只检查信号阈值和切换规则！
        notifyQnsConfigurationsChanged();
    }
}
```

甚至连短暂关闭再打开 eSIM，因为卡槽对应的 `QnsCarrierConfigManager` 实例未销毁、`mCurrCarrierId` 依然等于 `28`（Vodafone UK），`loadQnsConfigurations()` 都不会重跑。

**破解方法**：利用 `ITelephony.setCarrierTestOverride` 把该卡的运营商标识瞬时切到 `23410`（O2 UK，`CarrierId=1492`）停留约 2.2 秒，让 `mCurrCarrierId` 变成 `1492`，随后立即清理恢复回真实的 `23415`（`CarrierId=28`）。因为 `1492 != 28`（且 `CarrierConfigLoader` 里的 `mOverrideConfigs` 不会被清空），QNS 立刻重跑 `loadQnsConfigurations()`，日志当场变为：
`isBlockIwlanInInternationalRoamWithoutWwan:false`！

### 机关三：上游 `ImsModifier.kt` 传空字符串导致真实 IMSI 被清空（`ERR: 24`）

第一次完成 `CarrierId` 切换重载后，QNS 顺利放行并在飞行模式下连上了 ePDG，但却在 EAP 之前报了 `IWLAN_IKE_PROTOCOL_EXCEPTION ERR: 24`（IKEv2 标准错误码 `AUTHENTICATION_FAILED`）。

核对 AOSP `IwlanHelper.java` 与 `CarrierTestOverride.java` 抓到了真凶：
- 上游 `carrier-ims-for-pixel` 的 `ImsModifier.kt` 在调用 `telephony.setCarrierTestOverride` 时，给 `imsi`、`iccid`、`gid1` 等参数传了**空字符串 `""`** 而不是 `null`。
- 而 AOSP `CarrierTestOverride.isClearOverride()` 明确规定：**只有全部 7 个字符串参数都为 `null` 时才算退出测试模式（`isInTestMode="false"`）**；只要传了 `""`，系统就认为你要把 SIM 卡的 IMSI 强行改成空字符串 `""`！
- 结果 IWLAN 拼出来的鉴权身份变成了没有卡号的 `0@nai.epc.mnc015.mcc234.3gppnetwork.org`，被 Vodafone 当场以 `ERR: 24` 踢回。

**修复方法**：切回时向 `setCarrierTestOverride(subId, null, null, null, null, null, null, null, null, null)` 传入**全 `null`**，彻底退出测试覆盖模式，100% 还原真实 eSIM 的 IMSI 与卡内凭证。

## 4. 最终验证与状态栏显示现象说明

修复全 `null` 还原并开启飞行模式 + 重连家里普通宽带 Wi-Fi（未挂任何英国代理）后，不到 6 秒一次握手成功：

```text
isBlockIwlanInInternationalRoamWithoutWwan:false
Selected first ePDG address /88.82.11.208
Decoded message: EAP-SUCCESS
Tunnel opened!
Direct Airplane | WFC=READY ePDG=OK
```

补充说明——**为什么刚拉起时有时显示 `中国联通 VoWiFi`，过一会变成 `Vodafone VoWiFi`？**
这是因为 `wfc_spn_format_idx_int = 6` 对应的 Android 状态栏格式模板是 `%s VoWiFi`（在当前缓存的网络名后拼上 `VoWiFi`）。刚切飞行模式时，系统状态栏可能还残留着上一秒漫游驻网的 `中国联通` 名称缓存；等飞行模式彻底清空蜂窝驻网状态后，系统回退读取 eSIM 卡内的归属名称（SPN `Vodafone`），就会变成 `Vodafone VoWiFi`。无论前缀显示哪个，只要飞行模式开着，底层 IPsec 隧道都 100% 直连英国 Vodafone ePDG。
