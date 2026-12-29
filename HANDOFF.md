# HANDOFF.md

## 已完成

- `core-protocol-policy` 已交付纯 Kotlin JVM 的 `core/` 和 `docs/security/security-model.md`。覆盖虚拟 CIDR、命令分级、受控路径、短期令牌、审计脱敏与 EasyTier 配置。上轮用缓存 Kotlin 1.9.24 编译器和 TestNG 6.3.1 离线执行 30/30 通过。宿主机已用 Kotlin 2.0.21 与 TestNG 7.10.2 通过标准 Gradle 测试。
- `mcp-server-skill` 已交付 `mcp/` 的 stdio JSON-RPC 服务、10 个工具、策略和 Mock 执行器，以及 `skill/easytier-wireless-adb/SKILL.md` 与 `tests/mcp/`。本轮新增技能和 `tests/mcp/test_server.py`，服务源码未改动。技能文件头经 SnakeYAML 解析，仅含 `name` 和 `description`，正文覆盖全部 10 个工具。

## MCP 阶段验证

在仓库根目录用 Python 3.11.2 运行 `python3 -m unittest discover -s tests/mcp -v`，共 **41/41 通过**。其中策略 10 项、服务与执行器 19 项、协议及子进程 12 项。覆盖握手与通知、工具发现和参数契约、调用与拒绝、非法帧恢复、stdout 与 stderr 隔离。

`python3 -m mcp --mock` 和 `python3 mcp/server.py --mock` 均通过真实子进程 stdio 冒烟测试。ADB 操作由 Mock 模拟，实际组网、真机授权、控制终端人工确认与急停仍需实测。

## Android 与发布交付

- `android-shizuku-easytier-app` 已交付根 Gradle 工程、`app/`、Shizuku 状态与授权、隧道适配、端口控制抽象、审计、配置导出以及 Compose 界面。宿主机使用 JDK 17、Gradle 8.10.2 与 Android SDK 35 完成构建。核心测试 30/30、应用测试 16/16，已核对两组 XML 报告。
- `release-packaging-ci` 新增 `scripts/package_release.py`、`.github/workflows/build-and-package.yml`、`README.md`、`VALIDATION.md` 并同步本文件。复跑 MCP 41/41 通过，SnakeYAML 解析初版工作流通过。
- `dist/` 含宿主机真实调试包 `EasyTierADB-0.1.0-universal.apk`、14 个文件的 MCP 与技能 ZIP、SHA-256 清单。两次打包逐字节一致，校验与解压后的 Mock stdio 测试通过。完整文件清单、摘要和验证环境见 [VALIDATION.md](VALIDATION.md)。
- 新增 `verification/` 纯 JVM Gradle 子工程、`tests/validation/` Android/打包契约测试与 `scripts/verify.py` 统一验证入口。容器用 `python3 scripts/verify.py --offline` 通过 MCP 41 项、Android 契约 6 项、Core 30 项与应用 JVM 16 项。
- `.github/workflows/build-and-package.yml` 现在在 Ubuntu 与 macOS 矩阵执行统一入口，且监听受管 `ci/*` 分支，便于隔离分支触发真实 Actions。

- 受管分支检出改用支持 SHA-256 提交的 `actions/checkout@v7`。已核对 [跨平台基线 52057353709](https://github.com/sprains-totem/android-hdr-crop/actions/runs/52057353709)，Ubuntu 与 macOS 15 Intel 均成功并上传了产物。

## Core 收尾与工作区核对

- `AccessTokenManager.kt` 通过 `@ConsistentCopyVisibility` 将 `TokenRecord.copy()` 收至 Kotlin 模块内。缓存 Kotlin 2.0.21 以 `-Werror` 编译生产源码通过，独立模块可读取记录，复制调用按预期编译失败。没有升级 Kotlin。
- `AuditRedactor.kt` 与 MCP 对齐，含 `@` 的详情整条遮蔽。`AuditRedactorTest.kt` 新增审计事件回归，`docs/security/security-model.md` 同步现有实现。
- 复用工作区已有的 `scripts/verify.py`、`tests/validation/`、`verification/`、Gradle 配置和矩阵工作流。`python3 scripts/verify.py --offline` 通过 **94/94**，含 MCP 41、工程及打包契约 6、Core 31、应用 JVM 16。报告位于 `build/verification/`。
- 容器缺少 Android SDK 与 adb。更新安全文档后两次重打包，ZIP 全部 14 项与源码一致，`sha256sum -c dist/SHA256SUMS.txt` 通过。本地 APK 沿用此前宿主机构建，不包含本轮修改。摘要与待真机复验项见 [VALIDATION.md](VALIDATION.md)。

- [收尾 CI 52058929532](https://github.com/sprains-totem/android-hdr-crop/actions/runs/52058929532) 对受管分支 `ci/repair-core-1` 的提交 `bc7ab05dea0a` 执行了 `python3 scripts/verify.py --release`。Ubuntu 与 macOS 15 Intel 均成功，已核对两份产物记录。真机复验请使用该次运行中的调试 APK 与同包校验清单。最终运行结果仅补记到本地交接文档，未再次触发构建。

## Release 流水线改造（本轮本地）

- 修改 `app/build.gradle.kts`、`scripts/verify.py`、`scripts/package_release.py`、`tests/validation/test_android.py`、`tests/validation/test_bundle.py` 和 `.github/workflows/build-and-package.yml`。同步 `README.md`、`VALIDATION.md` 和本文件。
- Release 按四个环境变量和已有密钥库文件选择签名配置，保持关闭压缩。验证入口运行两种 Android 单测并构建 Release，优先收集本次生成的 `app-release.apk`，回退到 `app-release-unsigned.apk` 时报告标注 `unsigned`。未使用调试签名替代。
- 本轮 `python3 scripts/verify.py --offline` 通过 **98/98**，含 MCP 41、工程和发布契约 10、Core 31、应用 JVM 16。另核对无签名配置的 Gradle 模型与工作流 YAML。容器无 SDK 或 adb，未执行 Android 构建、签名、验签或真机测试。未推送、未触发 CI，`dist/` 现有同名 APK 仍是旧调试包。

## 后续工作

1. 宿主机或后续受控 CI 运行 `python3 scripts/verify.py --release`，核对 `dist/EasyTierADB-0.1.0-universal.apk`、ZIP、`dist/SHA256SUMS.txt` 及报告。未签名包交隔离宿主机长期签名、验签并重新生成清单。
2. 使用已验签的 Release 包复验真机授权、外部 VPN、演示急停与审计。
3. 真实隔离监听和内置 EasyTier 引擎仍待接入，当前应用拒绝开启未经隔离的监听。接入后再验证实际无线 ADB、来源限制和会话撤销。
