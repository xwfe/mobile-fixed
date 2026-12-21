# mobile-fixed

手机系统疑难杂症修复、运营商配置解锁、网络排障工具与自动化构建合集仓库。

更新日期：2026-12-19

## 仓库定位

`mobile-fixed` 采用多子项目（Monorepo）结构，专门归档各类手机（Pixel、Android 各厂商、iOS 等）在日常跨区使用、漫游通信、系统限制绕过、自动化调试中沉淀下来的**可复现方案、源码补丁、排障脚本与云端自动编译流水线**。

核心原则：
- **源码与补丁入库，二进制走云端构建**：仓库只保留干净的补丁脚本、辅助工具源码与排障文档，不把编译后的 `.apk` / `.jar` 塞进 Git 历史。
- **追随上游最新稳定版**：依赖第三方开源 App 的定制方案统一通过手动触发的 GitHub Actions 自动拉取上游最新稳定版 Release Tag 打补丁编译，避免手工维护陈旧分支。
- **隐私脱敏**：所有入库脚本与文档均不含私人 Wi-Fi 名称、节点密码或设备序列号。

## 子项目索引

| 子项目目录 | 适用设备 / 系统 | 解决的问题 | 云端自动构建 |
| :--- | :--- | :--- | :--- |
| [`projects/pixel-voxi-wfc`](./projects/pixel-voxi-wfc/README.md) | Google Pixel 系列（已验证 Pixel 9 Pro / Android 17） | **免 Root、免 Xposed、免英国代理**在国内/海外双卡环境下解锁英国 VOXI（Vodafone UK `234-15`）原生 Wi-Fi Calling，支持开机配合 Shevery 静默恢复双卡配置、下拉磁贴一键切换「漫游飞行通话 / 双卡待机」以及国内授时与 204 校验修复 | [`.github/workflows/pixel-carrier-ims-voxi.yml`](./.github/workflows/pixel-carrier-ims-voxi.yml) |

## 目录结构

```text
mobile-fixed/
├── .github/
│   └── workflows/                     # 按子项目拆分的 GitHub Actions 手动构建流水线
├── CHANGELOG.md                       # 仓库与各子项目版本更新记录
├── dist/                              # 本地编译产物暂存目录（已被 .gitignore 忽略）
├── docs/
│   └── project-structure.md           # 新增手机修复子项目的目录约定与补丁编写规范
└── projects/
    └── pixel-voxi-wfc/                # Google Pixel 免 Root 解锁英国 VOXI Wi-Fi Calling 与国内双卡增强
        ├── README.md                  # 子项目快速上手、双 APK 选型与日常操作手册
        ├── docs/                      # 根因复盘、A/B 对照实验数据、权限原理与国内双卡增强说明
        ├── patches/                   # 上游源码自适应补丁脚本与基准 diff
        └── tools/                     # 本地 ADB 即时注入脚本与零 PF 英国出口对照测试工具
```

## 云端手动构建 APK（GitHub Actions）

需要基于上游最新稳定版重新编译定制 APK 时：

1. 打开本仓库 GitHub 页面的 **Actions** 标签页。
2. 选择对应的工作流（例如 **Build Pixel Carrier IMS (VOXI Edition)**），点击右上角 **Run workflow**：
   - `upstream_ref`：默认填 `latest`，会自动查询上游 GitHub Releases 最新稳定版（排除 Draft 与 Pre-release）；也可指定具体 Tag（如 `3.9.1.r107.4312b5a9`）或分支。
   - `build_variant`：默认 `both`，一次同时产出**共存版**（`io.github.vvb2060.ims.voxi`，无需卸载原版直接并存）和**原包名替换版**（`io.github.vvb2060.ims.mod`，卸载原版后只留一个图标）；也可按需单选 `coexist` 或 `replace`。
   - `publish_release`：勾选后除了上传 Workflow Artifacts 外，还会自动发布到本仓库的 GitHub Releases 页面供手机直接下载。
3. 构建完成后，直接在当次 Action 运行页面底部的 **Artifacts** 下载签名好的 APK 安装即可。

### 可选：配置固定签名密钥（方便后续覆盖升级）

如果不配置任何 Secret，流水线会自动生成临时发布签名密钥完成编译，开箱即用；如果希望以后每次云端编译出的新版 APK 都能在手机上直接覆盖安装（无需先卸载旧版），可在仓库 **Settings → Secrets and variables → Actions** 中添加以下 4 个可选 Secret：

- `SIGN_KEY_STORE_BASE64`：PKCS12/JKS 签名文件的 Base64 字符串（`base64 -i release.p12 | tr -d '\n'`）
- `SIGN_KEY_STORE_PASSWORD`：密钥库密码
- `SIGN_KEY_ALIAS`：密钥别名
- `SIGN_KEY_PASSWORD`：密钥密码

## 扩展阅读

- [更新记录 (CHANGELOG.md)](./CHANGELOG.md)
- [QNS 机制详解、完整破局过程与跨机型 / 跨 eSIM 可行性矩阵](./docs/qns-and-device-esim-compatibility.md)
- [Pixel 回国必备：Shizuku / Shevery 免 Root 开源工具生态精选](./docs/shizuku-ecosystem-for-pixel-cn.md)
- [新增子项目与目录规范](./docs/project-structure.md)
- [Pixel 9 Pro 免 Root 拉起英国 VOXI Wi-Fi Calling 与国内双卡完整指南](./projects/pixel-voxi-wfc/README.md)
