# QNS 机制详解、完整破局过程与跨机型 / 跨 eSIM 可行性矩阵

更新日期：2026-12-21

本文档系统梳理三个核心问题：
1. Android / Pixel 系统里的 **QNS** 到底是什么？
2. 本项目从“双向死锁”到“免 Root、免代理 6 秒直连”的**完整技术突破链条**是怎样的？
3. 这套方案推广到**其他手机（Pixel 全系、小米/一加/三星等安卓、iPhone）**以及**其他国家/运营商的 eSIM（giffgaff、Ultra Mobile、Tello、港卡等）**是否可行？

## 一、QNS 到底是什么？（电话网络栈里的“交通调度裁判”）

**QNS** 全称 **`QualifiedNetworksService`（合格网络评估服务）**。在运行 Android 14–17 的 Google Pixel 手机上，它作为一个独立的系统特权服务进程 `com.android.qns` 运行（源码位于 AOSP `packages/modules/Telephony/services/QualifiedNetworksService`）。

### 1. 它在系统里扮演什么角色？
可以把手机的通话与短信子系统（**IMS**）想象成“准备打电话的人”，把**蜂窝移动网络（WWAN，4G/5G 基站）**和**Wi-Fi 语音隧道（IWLAN，连接运营商 ePDG 服务器）**想象成“两条路”：

- **`IWLAN`（`com.google.android.iwlan`）只是施工队**：它只负责向运营商 ePDG 服务器发起 `UDP 500 / 4500` 的 IKEv2 / IPSec 加密握手并建立语音隧道，**但它自己没有决定权**——没收到准许指令前，它一个数据包都不会发。
- **`QNS`（`com.android.qns`）才是路口唯一的交警/准入裁判**：早期安卓把“当前通话该走基站还是走 Wi-Fi”的逻辑塞在芯片商闭源组件里（如高通的 `CNE` 或三星猎户座早期的 `com.shannon.qualifiednetworksservice`）；Google 从 Android 14 起在 Pixel 上全面启用 AOSP 原生 `com.android.qns`。它的核心评估器 `AccessNetworkEvaluator` 会实时监测基站信号强度、Wi-Fi 质量、飞行模式状态、是否处于国际漫游，再对照 Google 为该运营商内置的配置文件（`QnsCarrierConfigManager` 读取的 `qns.*` 键值），决定是否放行 `WLAN` 通道。

### 2. 为什么海外卡开飞行模式会被 QNS 本地一票否决？
许多欧洲/海外运营商（如英国 Vodafone / VOXI）在商业规则上不希望用户在境外免费打 Wi-Fi Calling（或出于当地紧急呼叫定位合规要求），因此 Google 在该运营商的出厂配置里把下面这个开关设成了 `true`：

```text
qns.block_iwlan_in_international_roaming_without_wwan_bool = true
```

这句话直译就是：**“当判定手机处于国际漫游，且当前没有蜂窝网络（例如开启了飞行模式）时，严禁启动 Wi-Fi 通话”**。

哪怕你已经打开了飞行模式，QNS 内部的 `IwlanNetworkStatusTracker` 依然记着开飞行模式前最后一次识别到的基站国家码（例如中国的 `460` 与 SIM 卡归属国英国 `234` 不一致），依然判定 `isInternationalRoaming == true`，于是直接在手机本地把请求掐死（日志打印 `isBlockIwlanInInternationalRoamWithoutWwan:true`）。

## 二、整体突破成功的五步完整过程

整个破局过程是一次典型的“网络层实证排除 → 系统源码逐层拆锁”的闭环：

1. **现象死锁（进退两难）**
   - **不开飞行模式（挂着国内漫游信号连 Wi-Fi）**：手机能连上英国 Vodafone 的 3 台 ePDG 服务器（`148.252.188.96`、`88.82.11.221`、`88.82.11.208`）并顺利通过 SIM 卡鉴权（`Decoded message: EAP-SUCCESS`），但在建立隧道最后一步被服务端踢掉，报私有错误 `IWLAN_IKE_PROTOCOL_EXCEPTION ERR: 16377`。
   - **开飞行模式（断开国内基站只连 Wi-Fi）**：手机本地 0 发包，彻底沉默。

2. **第一步突破：零 PF 英国出口受控 A/B 实验，推翻“中国 IP 被封”假说**
   - 社区常见经验一旦连不上海外 VoWiFi 就归咎于“国内宽带 IP 被运营商墙了，必须挂归属国原生 UDP 节点”。
   - 我们在 Mac 上构建了 `utun199` + `/32` 精确主机路由的受控网关（见 `projects/pixel-voxi-wfc/tools/`），保持国内漫游驻网不变，仅把发往 3 台 ePDG 的 `UDP 500/4500` 流量送入已验证的英国本土 `loc=GB` 出口。
   - **实测结果**：6 个端点双向加密流量全部跑通，却依然在 `EAP-SUCCESS` 后一模一样返回 `ERR: 16377`。这直接证明 **Vodafone UK 根本没有封禁中国 IP**；`16377` 的真实触发条件是**“只要 SIM 卡还附着在境外漫游基站上，运营商核心网（HSS）查到漫游驻网记录就拒建隧道”**。因此，**开启飞行模式彻底断开境外基站是唯一解**。

3. **第二步突破：审计 Android 17 源码，揪出开源工具漏掉的 QNS 漫游锁**
   - 既然市面上现有的免 Root 工具（原版 `Pixel IMS`、`Carrier IMS`、`pixel-ims-apn-tuner`）打开 VoWiFi 后在飞行模式下依然 0 发包，我们直接检索 Android 17 AOSP 源码（`AccessNetworkEvaluator.java` 与 `CarrierConfigLoader.java`），定位到所有现成工具都漏写的 `qns.block_iwlan_in_international_roaming_without_wwan_bool`。
   - 同时确认了 Android 17 正式版（`user` build）的 `OVERRIDE_BLOCKLIST_ON_USER_BUILD` 黑名单里仅封禁了 2 个卫星通信键，完全允许通过 Shizuku 借壳 `startDelegateShellPermissionIdentity` 将该 QNS 键覆写为 `false`。

4. **第三步突破：攻克 QNS 同 `CarrierId` 不重载配置的惰性缓存机制**
   - 写入 `false` 后飞行模式仍不生效。继续深挖 `QnsCarrierConfigManager.java`（第 1068–1078 行）发现：QNS 收到配置刷新广播时，只有检测到 `mCurrCarrierId != newCarrierID` 才会重新执行 `loadQnsConfigurations()`；同一张卡原地改配置会被它直接忽略！
   - 由此设计出 **`CarrierId` 瞬时借道热重载**：通过 `ITelephony.setCarrierTestOverride` 将卡槽瞬时切到 `23410`（O2 UK，`CarrierId=1492`）停留约 2.2 秒，再切回真实的 `23415`（`CarrierId=28`），强制触发 QNS 重新加载内存配置，日志当场变为 `isBlockIwlanInInternationalRoamWithoutWwan:false`。

5. **第四步突破：修复上游空字符串清空真实 IMSI 的隐患（`ERR: 24` → 6 秒直连成功）**
   - QNS 放行并向外发出 IKEv2 握手包后，ePDG 返回了 `ERR: 24`（`AUTHENTICATION_FAILED`）。排查 AOSP `CarrierTestOverride.java` 发现：上游 `ImsModifier.kt` 在清理测试覆盖时传了空字符串 `""` 而非 `null`，导致 `isClearOverride()` 返回 `false`，把内存中的 SIM 卡真实 IMSI 抹成了空字符串！
   - 改为 10 参数全 `null` 调用后，100% 恢复真实 SIM 卡 IMSI 凭证，在**飞行模式 + 国内普通家用宽带直连 Wi-Fi（零代理）**下不到 6 秒直接打印 `Tunnel opened!`，并最终沉淀为开机自动恢复、下拉「漫游飞行通话」一键磁贴与 GitHub Actions 云端自动构建流水线。

## 三、其他手机与设备是否可行？（终端侧兼容性矩阵）

任何海外卡想在国内顺畅用上原生 VoWiFi，都需要**终端侧（手机放行）**与**服务端（运营商放行）**同时满足。从手机终端侧看，不同品牌系统的底层架构差异如下：

| 手机品牌 / 系统 | 底层网络评估架构 | 本仓库方案 / Shizuku 适用性 | 实操可行性与方法 |
| :--- | :--- | :--- | :--- |
| **Google Pixel 全系**<br>（Pixel 6 / 7 / 8 / 9 / 10 系列，Android 14–17，含 GrapheneOS） | AOSP 原生 `com.android.qns` + `com.google.android.iwlan` | **100% 直接适用** | 所有搭载 Android 14+ 的 Pixel 均受同一套 QNS 规则管控（例如社区反馈同样被拦的 Pixel 6a / 7 / 8 等），直接安装本仓库编译的 `Carrier IMS` + Shevery/Shizuku 即可完整复现。 |
| **类原生海外安卓**<br>（Nothing、Motorola、Sony、Asus、LineageOS 等） | 部分 Android 14+ 机型含 `com.android.qns`；部分采用高通原生 `QTI CNE / IWLAN` | **高度可行** | 含 `com.android.qns` 的机型可直接用本定制 APK 解锁；采用高通 `QTI IWLAN` 的机型本身没有 Google QNS 漫游禁令，用本 APK 开启基础 `VoWiFi` 后切飞行模式 + Wi-Fi 即可。 |
| **小米 / 澎湃 HyperOS** | 高通 / 联发科厂商私有 IMS 栈（**无 `com.android.qns` 拦截**；国行需配 5ber / eSTK / 9eSIM 等实体写卡器） | **无需改 QNS，自带官方暗码** | 甚至不需要 Shizuku：在原生拨号盘输入 `*#*#869434#*#*`（弹出 `VoWiFi carrier check was disabled`），即可强行调出隐藏的「WLAN 通话」开关并设为「首选 WLAN」；随后同样**开飞行模式 + 连 Wi-Fi** 即可直连 VOXI。 |
| **一加 / OPPO (ColorOS)、vivo (OriginOS)、三星 (OneUI)** | 厂商深度定制 IMS / MBN 配置文件（无 `com.android.qns`；国行大多无内置 eSIM） | **外版/港版直接可用；国行视固件锁死程度而定** | 外版/港版插海外卡通常原生显示 Wi-Fi Calling 开关，**开飞行模式 + 连 Wi-Fi** 即可绕过运营商漫游基站检测；部分国行固件在基带 MBN 层屏蔽了非白名单运营商且忽略 `overrideConfig`，免 Root 无法强开，需刷外版固件或 Root 替换 MBN。 |
| **iPhone（iOS）** | Apple 签名运营商配置文件（Carrier Bundle，无 QNS 本地锁） | **原生支持（无需第三方工具）** | 外版带 eSIM 的 iPhone（或国行双实体卡 iPhone 配合实体海外卡 / 实体 eSIM 卡贴）插 VOXI 等支持卡种原生即有「无线局域网通话」开关。在国内使用时规律完全相同：挂漫游基站会被拒，**开飞行模式再开 Wi-Fi** 即可直连。 |

## 四、其他国家 / 运营商的 eSIM 是否可行？（服务端 ePDG 三大流派）

本项目的定制版 APK 负责**彻底解开手机本地的所有限制**（调出隐藏开关 + 解除 QNS 飞行漫游拦截 + 全 `null` 保真 IMSI + 国内 204 连通性校验）。当手机把 `UDP 500/4500` 握手包发出去之后，在国内外其他 eSIM 上能否直连，取决于**目标运营商 ePDG 服务器的风控策略**，全球常见保号卡可分为三大类：

| 运营商分类 | 代表 SIM / eSIM 卡种 | 运营商 ePDG 服务端策略 | 在 Pixel + 本定制版 APK 下的可行性与用法 |
| :--- | :--- | :--- | :--- |
| **第一类：不锁出口 IP，但禁境外基站漫游态** | • 英国 **VOXI**<br>• 英国 **Vodafone UK**<br>• 英国 **Lebara UK**（租用 Vodafone 网）<br>• 部分欧洲 Vodafone 子品牌 | **不封中国宽带 IP**，但核心网检测到 SIM 卡附着在境外漫游基站上就拒建隧道（如 `ERR: 16377`）。 | **免代理 100% 直连可行**。<br>直接下拉点亮本 App 的 **「漫游飞行通话」** 磁贴（自动切飞行断开国内基站 + 重开 Wi-Fi），家里普通宽带直连秒通。 |
| **第二类：既不锁出口 IP，也不禁漫游驻网态（最宽松）** | • 美国 **T-Mobile 系**（**Ultra Mobile PayGo $3 卡**、**Tello**、**Red Pocket GSMT**）<br>• 香港 **Club Sim**、**3HK（DIY / SoSIM）**、**CMHK** | **最友好**：既允许全球任意国家宽带 IP 直连 ePDG，也不排斥漫游基站信号附着（注：美卡通常需先在网页填好 E911 地址，部分港卡需首次激活成功）。 | **免代理 100% 直连可行，且无需开飞行模式**。<br>用本定制版 APK 开启 `VoWiFi`（配合开机自动恢复）后，日常双卡蜂窝待机状态下连上国内 Wi-Fi 就能直接挂上 VoWiFi；开飞行模式同样可用且更省电防扣费。 |
| **第三类：强制校验归属国原生 IP（Geo-IP 锁区）** | • 英国 **giffgaff** / **O2 UK**（新 IMS 架构）<br>• 英国 **EE** / **Three UK**<br>• 部分美国 **AT&T / Verizon** 系及东南亚严控卡 | ePDG 防火墙直接按 Geo-IP 丢弃非归属国（如非英国本土）IP 发来的 `UDP 500/4500` 数据包。 | **手机端解锁完全通用，网络侧需加一条 UDP 分流**。<br>除使用本定制 APK 解锁 QNS 并开飞行模式外，需在路由器或手机 Clash / Mihomo（TUN 模式，节点需支持 **UDP 转发**）中将该运营商 ePDG 域名（如 `*.pub.3gppnetwork.org`）的 `UDP 500/4500` 分流至归属国原生 IP 节点即可拉起。 |

> **附：如何快速鉴别一张新买的海外 eSIM 属于哪一类？**
> 1. 装上本定制版 APK 开启该卡的 `VoWiFi` 与 `漫游飞行 VoWiFi`；
> 2. 点亮「漫游飞行通话」磁贴（飞行模式 + 国内直连 Wi-Fi）：若 10 秒内显示 `VoWiFi 已就绪`，说明属于**第一类或第二类（不锁 IP）**；
> 3. 若直连超时不成功，可运行本仓库 `projects/pixel-voxi-wfc/tools/trial.py` 把该卡对应的 ePDG `UDP 500/4500` 临时切到归属国出口做一次 A/B 测试——切过去立刻 `Tunnel opened!` 就说明 100% 属于**第三类（锁归属国 IP）**。
> 4. 特例提示：日本 **Rakuten Mobile（乐天最强套餐）** 在海外的免费通话与短信不走系统级原生 ePDG VoWiFi，而是通过安装官方 `Rakuten Link` App 走应用层 SIP 通道实现。
