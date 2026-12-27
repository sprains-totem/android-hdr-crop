# 基于 Shizuku 与 EasyTier 的无线 ADB 工具及 AI MCP/Skill 套件

## 1. 目标与最终产物
交付一套可通过 EasyTier 组网安全访问 Android 无线 ADB 的完整工具链，最终发布包含两类核心产物：
1. **Android 客户端 APK（`app-debug.apk` / 可签名 `release` 工程）**：基于 Shizuku + EasyTier 的无线 ADB 控制与安全网关 App（Kotlin + Jetpack Compose，minSdk 26 / targetSdk 35）。
2. **配套 AI MCP / Skill 工具压缩包（`easytier-adb-mcp-skill.zip`）**：包含可直接挂载到 Codex / Claude Code / Gemini 的 **MCP Server（stdio JSON-RPC）** + **`SKILL.md` 技能说明** + 打包/校验脚本。

## 2. 架构与核心模块

### A. `core/` — 纯 Kotlin 协议、安全策略与配置核心（JVM 可直接单测）
不依赖 `android.*`，便于在无真机的 Linux 容器内完整测通：
- **EasyTier 虚拟网段校验**：仅允许指定 CIDR（如 `10.144.144.0/24`）内的来源 IP 访问 ADB 端口，默认拒绝 `0.0.0.0` 公网暴露。
- **ADB 命令安全策略引擎（CommandPolicy）**：
  - 区分只读白名单命令（`getprop`、`pm list`、`dumpsys battery`、`logcat -d`、`screencap` 等）、受控写操作（`install`、`push`、`pull`）与高危拦截命令（`rm -rf /`、`dd`、`reboot bootloader`、恢复出厂等）。
  - 支持 `readonly` 模式和二次确认标记。
- **配对与访问令牌**：生成/校验短期访问 Token（常量时间比较）、过期清理、审计日志脱敏。
- **EasyTier 配置模型与参数校验**：网络名、虚拟 IPv4、Peer URI 格式校验、生成不含真实私钥的示例配置模板。

### B. `app/` — Android 客户端（Kotlin + Jetpack Compose + Material 3）
- **Shizuku 状态与桥接（`ShizukuBridge`）**：
  - 使用官方 Shizuku API（`dev.rikka.shizuku:api` / `provider`，注意依赖许可必须为 MIT/Apache-2.0/BSD，**严禁 GPL/AGPL/LGPL**）。
  - 检测 Shizuku 安装/运行/授权状态，引导授权并展示权限结果。
  - 通过 Shizuku 控制无线 ADB 开关与端口（默认 `5555` 或用户自定义高位端口），支持一键停止与超时自动关闭。
- **EasyTier 组网抽象（`TunnelProvider`）**：
  - 定义统一接口：启动/停止、虚拟 IPv4 读取、Peers 列表与延迟状态、健康检查。
  - 提供内置适配接口（支持后续放入真实 EasyTier Android 二进制/JNI `.so`）以及外部 EasyTier App/VPN 协同检测模式。
  - 提供用于开发和测试的本地 Mock `TunnelProvider`，严禁在源码中硬编码任何真实节点/秘钥。
- **安全与观测 UI**：
  - 首页看板：Shizuku 状态、EasyTier 虚拟 IP 与连通状态、当前 ADB 监听端口、来源 CIDR 白名单、一键开启/一键急停。
  - 审计日志页：展示近期被允许/拒绝的连接与命令（Token 自动脱敏）。
  - 复制 MCP 连接配置：一键导出仅包含虚拟 IP + 端口 + 占位 Token 的连接片段。
- **无真机诚实边界**：Gradle 工程须结构完整（`settings.gradle.kts`、`build.gradle.kts`、`app/build.gradle.kts`、`AndroidManifest.xml`、Compose UI、ViewModel、Shizuku/EasyTier 桥接）。若容器内有 Android SDK 则编译并产出 APK；若无 Android SDK，必须在 `VALIDATION.md` 如实标注“APK 需通过 GitHub Actions 或本地 Android Studio 构建并真机复验”。

### C. `mcp/` + `skill/` — 配套 AI MCP Server 与 Skill 工具
- **`mcp/`（Python 3.10+ 纯标准库优先，无重型/GPL 依赖）**：
  - 实现标准 MCP stdio JSON-RPC 服务（`initialize`、`tools/list`、`tools/call`），并提供完整单元测试（使用 Mock ADB 执行器，无需真机）。
  - 暴露工具：
    - `easytier_status`：查询组网状态与当前目标虚拟 IP 连通性。
    - `adb_devices` / `adb_connect` / `adb_disconnect`：管理 EasyTier 虚拟 IP 上的 ADB 连接（强制校验目标 IP 属于允许的虚拟网段）。
    - `adb_shell`：经安全策略引擎过滤后执行命令（支持 `--readonly` 只读模式、高危命令硬拦截）。
    - `adb_screenshot`：抓取截图并保存到受控输出目录（防路径穿越）。
    - `adb_install_apk` / `adb_pull` / `adb_push`：路径安全校验与文件大小限制。
    - `health_check`：检查本机 `adb` 可用性与策略配置。
- **`skill/easytier-wireless-adb/SKILL.md`**：
  - 标准 YAML frontmatter（`name`、`description`）+ 连接/排障/只读巡检/安装调试 APK 的安全操作流程。

### D. 发布打包与纯编译测试 CI
- **`scripts/package_release.py`**：
  - 将 `mcp/` + `skill/` + 示例配置 + `README.md` 打包为 `dist/easytier-adb-mcp-skill.zip`，如存在已构建的 APK 则一并收集并生成 `SHA256SUMS.txt`。
- **`.github/workflows/build-and-package.yml`**：
  - **严禁调用任何 Pirten / DeepSeek API**。
  - 仅执行：Python `mcp/` 单测 → Android `testDebugUnitTest` + `assembleDebug` 产出 APK → 运行 `package_release.py` 产出 `.zip` → 上传 GitHub Actions Artifacts（APK + ZIP + SHA-256）。

## 3. 验收标准与合规红线
- **禁止**引入 GPL/AGPL/LGPL 依赖，**禁止**硬编码真实 EasyTier 节点、私钥、Token 或个人设备信息。
- **诚实汇报**：区分“纯 JVM/Python 单元测试已通过”、“GitHub Actions CI 构建产出”与“Android 真机 Shizuku + EasyTier 实测待人工复验”。
