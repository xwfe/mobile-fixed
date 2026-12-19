# 为什么 `carrier-ims-for-pixel` 必须依赖 Shizuku（或 Shevery）？

更新日期：2026-12-19

很多第一次用 Pixel 改 VoLTE / Wi-Fi Calling 的人都会好奇：**一个改运营商开关的 App，为什么不能装上直接用，非得先配一个 Shizuku 或 Shevery？甚至为什么连电脑直接敲 `adb shell` 都没法直接改？**

用大白话讲，这是因为 Android 在未 Root 的正式版系统（`user` build）里设了**两道背靠背的门禁**，普通 App 自己过不去第一道，而单纯的 `adb shell` 又被第二道专门拦住了——必须靠普通 App 和 Shizuku「借壳配合」才能同时迈过去。

## 第一道门禁：普通 App 没有 `MODIFY_PHONE_STATE` 系统特权

`Carrier IMS` 真正干活的核心系统接口只有一个：`CarrierConfigManager.overrideConfig(subId, bundle, persistent)`（以及重置 IMS 用的 `ITelephony.resetIms`）。

在 Android 源码（`CarrierConfigLoader.java`）里，这个接口头顶上写着强制权限校验：
`@EnforcePermission(android.Manifest.permission.MODIFY_PHONE_STATE)`

`MODIFY_PHONE_STATE` 属于 `signature|privileged` 级别权限：
- 普通安装的第三方 APK 就算在 `AndroidManifest.xml` 里写了这行权限，系统安装时也直接无视，运行时一调就会抛 `SecurityException`。
- 在没 Root 的手机上，全机只有**系统预装特权应用**和 **`com.android.shell`（也就是 ADB 调试进程，`UID = 2000`）** 天生拥有 `MODIFY_PHONE_STATE` 权限。

## 第二道门禁：Google 专门禁止了 `shell`（UID 2000）直接调 `overrideConfig`

既然 ADB Shell（`UID = 2000`）天生有 `MODIFY_PHONE_STATE` 权限，那为什么不能直接由 Shizuku 自己在 `UID 2000` 进程里改配置？

看一眼 Android 17 `CarrierConfigLoader.java` 第 1502～1507 行的源码就全明白了：

```java
private void secureOverrideConfig(@Nullable PersistableBundle overrides, boolean persistent) {
    // 明确禁止 shell UID 直接覆写运营商配置！
    if (TelephonyPermissions.isShell(getBinderCallingUid())) {
        throw new SecurityException("overrideConfig cannot be invoked by shell");
    }
    ...
}
```

Google 为了防止用户随便连个电脑敲一行 shell 命令就篡改基带配置，专门加了一句：**“谁调我，我就查谁的身份证号（Calling UID）；只要身份证号是 `2000`（Shell），当场拒之门外！”**

## Shizuku / Shevery 是怎么配合绕过这两道门禁的？

这就造就了一个特别巧妙的「借壳授权」配合（原本是 Google 留给 CTS 自动化测试框架用的官方机制）：

1. **Shizuku / Shevery 驻留在 `UID 2000`（Shell 身份）**：当你开无线调试或连电脑启动 Shevery 时，它在后台跑起一个拥有 `UID 2000` 身份的服务。它自己不能直接调 `overrideConfig`（会被第二道门禁拦住），但它手里有另一把官方钥匙——`IActivityManager.startDelegateShellPermissionIdentity(targetAppUid, null)`。
2. **把 Shell 的权限“临时借给” Carrier IMS 自己的 UID**：当你在 `Carrier IMS`（它的身份是普通应用，比如 `UID 103xx`，**不是 `2000`**！）里点击开关时，它通过 Shizuku 通道让系统把 `Shell` 名下的所有特权（包括 `MODIFY_PHONE_STATE`）临时委托给 `UID 103xx`。
3. **两道门禁同时放行**：接着 `Carrier IMS` 用**自己的进程（`UID 103xx`）**去调用 `CarrierConfigManager.overrideConfig()`：
   - 查权限：它此刻借来了 `MODIFY_PHONE_STATE` → **第一道门禁通过**；
   - 查身份证号：它的 UID 是 `103xx`，不是 `2000`（`isShell` 为 `false`） → **第二道门禁通过**；
   - 写完配置后立刻调用 `stopDelegateShellPermissionIdentity` 归还权限，干净利落。

这就是为什么 `carrier-ims-for-pixel` 必须依赖 Shizuku / Shevery：没有 Shizuku 的 `UID 2000`，普通 App 借不到 `MODIFY_PHONE_STATE`；而没有普通 App 自己的非 `2000` 壳子，光有 ADB Shell 也会被 `isShell()` 拦住。

## 为什么重启手机后还需要再点一次？（`persistent=false` 的限制）

同样在 `secureOverrideConfig()` 第 1531 行，还有第三条规则：

```java
if (persistent && isUserBuild() && !isSystemApp()) {
    throw new SecurityException("overrideConfig with persistent=true only can be invoked by system app");
}
```

在未 Root 的正式版系统上，只有装在 `/system`、`/product` 等系统分区里的预装应用才能传 `persistent = true`（写入磁盘永久保存）；普通用户安装的 APK 只能传 `persistent = false`（保存在系统服务 `CarrierConfigLoader` 的内存数组 `mOverrideConfigs` 里）。只要手机不重启，怎么切飞行模式、怎么开关 SIM 卡它都一直在；而一旦手机重启，内存清空，原本需要手动打开 App 再点一次——现在我们在定制版 APK 的 `Application.onCreate()` 中集成了 `BootAutoReapplier`，只要重启后 Shevery 自启连上，后台就会自动静默把双卡配置重刷回去，无需再手工操作。

## 社区里另外两类免 Root 开源方案有什么区别？

1. **内置无线调试配对类（代表项目：`4plashy-disprized/pixel-ims-apn-tuner`）**
   - **原理完全一样**，底层照样是借 `UID 2000` 做 `startDelegateShellPermissionIdentity` + `Instrumentation`。区别只是它把无线调试（`kadb`）客户端直接塞进了自己的 APK 里，省去了单独装 Shizuku/Shevery 的步骤；如果手机上已经常驻了 Shevery，直接用基于 Shizuku 接口的定制版 `Carrier IMS` 反而更轻量、不用维护两套无线调试连接。
2. **完全绕开系统电话栈的独立客户端（代表项目：`pccr10001/VoAny`）**
   - 它借 Shizuku 权限不是为了改 `CarrierConfig`，而是直接调用 `TelephonyManager.getIccAuthentication()` 让 SIM 卡算 EAP-AKA 鉴权响应，自己在 App 里实现了一整套 IKEv2 ePDG 隧道和 SIP 电话/短信客户端。适合连 `CarrierConfig` 都被彻底锁死的魔改系统；在 Pixel 上既然原生电话栈已经能免 Root 解锁，用系统原生拨号盘和短信显然体验更好。
