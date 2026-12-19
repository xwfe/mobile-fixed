# `mobile-fixed` 子项目目录与工程规范

更新日期：2026-12-19

为了方便后续不断往仓库里添加不同手机（Pixel、小米、一加、三星、iPhone 等）的修复方案与小工具，所有新增内容统一遵循以下轻量约定。

## 1. 子项目目录划分

每个独立问题或独立工具放在 `projects/<device-or-topic>/` 下，命名使用小写字母加连字符（例如 `pixel-voxi-wfc`、`miui-gms-keepalive`、`ios-wloc-profiles`）：

```text
projects/<project-slug>/
├── README.md          # 必选：一句话结论、适用机型/系统版本、操作步骤
├── docs/              # 可选：深度排障复盘、协议抓包分析、系统源码拆解
├── patches/           # 可选：针对上游开源项目的幂等补丁脚本 (.py) 与参考 .patch
└── tools/             # 可选：配套的 Python / Shell / Java / Rust 辅助脚本源码
```

## 2. 上游补丁与 GitHub Actions 构建规范

当某个修复方案需要修改现有开源 Android / iOS 项目并编译安装包时：

1. **优先写锚点式幂等补丁脚本（而非纯行号 diff）**
   - 上游发新版时行号经常漂移，单纯 `git apply` 很容易断。
   - 在 `patches/` 下用 Python 按稳定的代码结构锚点做精确替换与幂等检查；一旦上游重构导致锚点找不到，脚本应立即抛出明确错误并终止流水线，绝不静默产出残缺包。
2. **保留完整 Git 提交历史拉取上游**
   - 许多 Android 项目（如 `carrier-ims-for-pixel`）使用 `git rev-list HEAD --count` 计算 `versionCode`。在 GitHub Actions 里克隆上游时不要加 `--depth 1`，保证编译出的版本号与上游一致。
3. **工作流命名**
   - 工作流统一放在 `.github/workflows/<project-slug>.yml`，默认采用 `on: workflow_dispatch` 手动触发，避免无人值守定时跑任务浪费额度。

## 3. 文档与提交卫生

- **日期格式**：所有文档日期统一使用 `YYYY-MM-DD`（如 `2026-12-19`），不带任何时区后缀。
- **隐私检查**：提交前确认不含个人 Wi-Fi SSID、代理订阅地址、密码、手机号、IMSI/ICCID 或签名私钥（二进制产物统一放入本地 `dist/`，由 `.gitignore` 排除）。
- **表达风格**：技术文档先给结论与可操作步骤，再用通俗直白的语言把底层机制讲透。
