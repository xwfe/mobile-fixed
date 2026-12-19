# Pixel 9 Pro (Android 17) 回国必备：Shizuku / Shevery 免 Root 开源工具生态精选

更新日期：2026-12-19

当未 Root 的 Google Pixel 手机已经为了 `Carrier IMS` 常驻运行了 **Shevery**（或 **Shizuku**）后，相当于手机里随时有一个合法的 `UID 2000`（ADB Shell）特权通道。直接复用这套通道，就能用社区成熟的开源工具把 Pixel 原生系统在国内水土不服的几大短板（国产 App 后台耗电、无通话录音、开屏摇一摇广告、诱导安装全家桶、残留垃圾清理）一次性补齐。

## 核心推荐速查表

| 痛点场景 | 开源项目 | 开源协议 | 借用 Shizuku 解决的核心问题 |
| :--- | :--- | :--- | :--- |
| **国产 App 后台狂掉电** | [Hail（雹）](https://github.com/aistra0528/Hail) | GPL-3.0 | 免 Root 一键冻结（停用 / 隐藏 / 暂停）低频外卖、网盘、电商、银行 App；支持锁屏自动冻结，桌面快捷方式点按即解冻秒开。 |
| **Pixel 原生无双向通话录音** | [cally](https://github.com/LyoSU/cally) | GPL-3.0 | 专为未解锁 BL、未 Root 的 Pixel 6+ 设计：借 `com.android.shell` 音频归属权限直录 `VOICE_UPLINK + DOWNLINK` 双向独立清晰内录轨，无强制提示音，支持自建接口转写。 |
| **开屏摇一摇广告 & 扫码确认** | [GKD](https://github.com/gkd-kit/gkd) | GPL-3.0 | 基于高级选择器与规则订阅自动跳过开屏广告、自动点电脑微信登录确认；接入 Shizuku 后拥有特权窗口监听与特权点击，比纯无障碍模式更稳。 |
| **流氓浏览器诱导安装全家桶** | [InstallerX Revived](https://github.com/wxxsfxyzm/InstallerX-Revived) | GPL-3.0 | 已适配 Android 14–17（SDK 34–37）：接管系统安装器，支持静默安装、权限与签名比对、包名黑名单拦截恶意拉起安装、伪装 Play 商店安装来源（轻量替代可选 [InstallWithOptions](https://github.com/zacharee/InstallWithOptions)）。 |
| **权限精细管控与组件审计** | [AppManager](https://github.com/MuntashirAkon/AppManager) | GPL-3.0 | 开源全能应用管理器：精细开关国产 App 的 `App Ops` 隐蔽权限（后台读剪贴板、传感器、弹窗）、扫描追踪器 SDK、查看四大组件与实时日志。 |
| **`Android/data` 深度垃圾清理** | [SD Maid SE](https://github.com/d4rken-org/sdmaid-se) | GPL-3.0 | Android 11+ 收紧目录权限后普通清理工具无法触达 `Android/data`；借 Shizuku 深度清理国内社交与短视频 App 堆积的数十 GB 缓存及卸载残留。 |
| **GitHub 开源应用自动静默追新** | [Obtainium](https://github.com/ImranR98/Obtainium) / [ShizuStore](https://github.com/timschneeb/ShizuStore) | GPL-3.0 | 直接订阅开发者官方 GitHub Releases 或 [awesome-shizuku](https://github.com/timschneeb/awesome-shizuku) 精选目录，有新版时通过 Shizuku 后台静默下载覆盖升级，无需依赖国内受限的 Play 商店。 |
| **系统预装精简 / 隐私隐藏 / 本机终端** | [Canta](https://github.com/samolego/Canta) / [Amarok](https://github.com/deltazefiro/Amarok-Hider) / [aShell You](https://github.com/DP-Hridayan/aShellYou) | GPL-3.0 / Apache-2.0 | `Canta` 集成通用精简建议列表免 Root 卸载/恢复冗余预装包；`Amarok` 一键隐藏私密文件与应用；`aShell You` 在手机端直接运行本地 `adb shell` 命令排障。 |

## 按国内高频痛点的搭配建议

### 1. 续航与流畅度组合：`Hail（雹）` + `GKD`
Pixel 原生系统默认信任所有应用遵守 Google Play 后台规范，没有国产系统的“墓碑机制”和链式唤醒拦截。
- **平时不常用的国产 App**（各种银行、航旅、购物、网盘）全部拖进 **Hail（雹）**，工作模式选 `Shizuku - 停用` 或 `Shizuku - 隐藏`，平时在后台 0 进程、0 唤醒、0 耗电；需要用时点 Hail 生成的桌面快捷方式会自动解冻打开，锁屏后自动重新冻上。
- **必须常驻的高频 App**（如微信等）交给 **GKD** 订阅规则，在 GKD 设置里打开 Shizuku 增强，自动秒跳各应用开屏广告、自动点微信电脑端登录确认。

### 2. 通话与办公补全：`cally` + `Carrier IMS`
Pixel 原生拨号盘在国内等地区默认屏蔽了通话录音入口，普通无障碍录音又只能录麦克风漏音、听不清对方声音。
- **cally** 利用 Shizuku 在 `UID 2000` 进程下以 `com.android.shell` 身份构造 `AudioRecord`，合法通过系统 `AudioFlinger` 的通话音源权限校验，直接把己方与对方录成两条干净独立的音轨（支持 M4A / WAV 立体声导出，零遥测联网，可自选配置自己的语音转写 API）。

### 3. 安全防护与日常维护：`InstallerX Revived` + `AppManager` + `Obtainium`
- 把 **InstallerX Revived** 设为默认 APK 安装器并授权 Shizuku：既能在看到不明来源 APK 被浏览器拉起时直观看到它申请的敏感权限和目标 SDK，又能对需要保留的应用开启静默更新或声明 `com.android.vending`（Google Play）安装来源。
- 用 **Obtainium** 把上面装的这些 GitHub 开源工具（包括你自己仓库 GitHub Releases 里发布的 `Carrier IMS`）全部加进订阅，开启「通过 Shizuku 安装」，从此所有开源工具都能像应用商店一样一键静默保持最新稳定版。

## 更多生态索引

完整且持续更新的 Shizuku 兼容应用大全可查阅社区维护索引：
- [timschneeb/awesome-shizuku](https://github.com/timschneeb/awesome-shizuku)
