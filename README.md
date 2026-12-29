# Shizuku + EasyTier 无线 ADB

用 Android 应用查看 Shizuku 授权与 VPN 状态，用电脑上的 MCP 服务对已授权的 Android 设备做只读巡检。发布包包含 Release APK、可独立运行的 Python 服务、技能说明和校验清单。

**当前版本可以构建安装，尚不能从应用开启真实的无线 ADB 监听。** Shizuku 隔离监听后端和内置 EasyTier 引擎仍待接入。建议先用 Mock 验证客户端配置。有独立受控入口的环境可使用电脑端 MCP 服务。

## 快速上手

1. 将三份发布文件放在同一个 `dist/` 目录，在它的上级目录执行以下命令。需要 Python 3.10 或更高版本。

   ```sh
   sha256sum -c dist/SHA256SUMS.txt
   python3 -m zipfile -e dist/easytier-adb-mcp-skill.zip easytier-adb
   cd easytier-adb
   python3 -m mcp --mock --readonly --config mcp/config.example.json
   ```

   服务通过标准输入输出传递 JSON-RPC，启动后会等待客户端请求。按 Ctrl+C 可退出手动启动的进程。使用 MCP 客户端时由客户端启动服务。
2. 在 MCP 客户端配置 stdio 服务，先调用 `health_check` 确认 `mock` 和 `readonly` 均为真。用示例地址调用 `adb_connect`，再调用 `easytier_status` 和 `adb_shell`，诊断命令可用 `dumpsys battery`。最后调用 `adb_disconnect`。
3. 仅在签名校验通过后，才可在自有测试机安装 `dist/EasyTierADB-0.1.0-universal.apk`。若报告显示选用 `app-release-unsigned.apk`，请先在隔离宿主机签名。打开应用后刷新 Shizuku 状态。选择“演示”可查看虚拟地址、模拟延迟、五分钟倒计时、策略审计和急停。演示不会申请授权、打开端口或执行诊断命令。电脑和手机上的 Mock 彼此独立。
4. 需要技能说明时，使用 [EasyTier 无线 ADB 技能](skill/easytier-wireless-adb/SKILL.md)。它列出了只读巡检、受控写入与排障步骤。

## 接入 MCP 客户端

将下面的 `/absolute/path/easytier-adb` 替换成解压目录或仓库的绝对路径。客户端与 MCP 子进程需要能在 PATH 中找到 Python。直接指向 `mcp/server.py` 可避免受到同名 Python 包的影响。

**Codex** 可在配置文件中添加以下 TOML 段。

```toml
[mcp_servers.easytier_adb]
command = "python3"
args = ["/absolute/path/easytier-adb/mcp/server.py", "--mock", "--readonly", "--config", "/absolute/path/easytier-adb/mcp/config.example.json"]
```

**Claude Code 和 Gemini CLI** 可将下面的服务项合并到各自的 MCP JSON 配置中。保留已有的其他服务。

```json
{
  "mcpServers": {
    "easytier_adb": {
      "command": "python3",
      "args": [
        "/absolute/path/easytier-adb/mcp/server.py",
        "--mock", "--readonly",
        "--config", "/absolute/path/easytier-adb/mcp/config.example.json"
      ]
    }
  }
}
```

**应用复制的连接片段**用于核对地址、端口和只读意图。

```json
{
  "ip": "10.144.144.2",
  "port": 5555,
  "readonly": true,
  "token": "REPLACE_WITH_SHORT_LIVED_TOKEN"
}
```

- 仅把 `ip` 和 `port` 传给 `adb_connect`。默认端口 5555，可选范围 1024 至 65535。
- `--config` 使用 [服务端配置示例](mcp/config.example.json)。其中 `cidrs` 默认为 `["10.144.144.0/24"]`，`readonly` 默认为真。手机上的开关改变导出字段，服务端按自己的可信配置执行。
- 当前 stdio 服务不接收或验证这段占位令牌。请勿把真实凭据写入配置、剪贴板或日志，也不要把整个连接片段当作 `--config` 文件。

## 架构与安全边界

| 组件 | 当前职责和限制 |
| --- | --- |
| `app/` | Kotlin、Compose、Material 3。检查 Shizuku 安装、Binder 和授权，观察当前 VPN 接口。只有唯一符合白名单的 IPv4 才会显示。无法据此确认 VPN 归属或远端连通性。 |
| `ShizukuBridge` | 管理端口请求、会话到期、权限或网络变化和停止结果。真实 `IsolatedAdbListener` 尚未接入，默认拒绝开启。急停只处理本应用会话，不关闭外部 VPN 或其他工具开启的系统监听。 |
| `TunnelProvider` | 外部模式观察 VPN，内置模式预留 EasyTier JNI 与 `.so` 的生命周期接口，调试构建提供本地 Mock。 |
| `core/` | 纯 Kotlin 的 CIDR、命令、路径、短期令牌和审计脱敏策略。应用只在内存中保留最近 100 条本地审计事件。 |
| `mcp/` | Python 标准库 stdio 服务，在电脑上调用本地 adb。提供状态与健康检查、设备连接管理、命令、截图、安装和文件传输共 10 个工具。 |
| `skill/` | 面向操作人员与 MCP 客户端的工作步骤和确认规则。 |

真实连接需要控制端安装 Android Platform Tools，两端加入预期的 EasyTier 网络，设备已授权 ADB，并具备可验证的隔离入口。核对这些条件后才能移除客户端配置中的 `--mock`。保留 `--readonly`，用 `adb_devices` 和 `easytier_status` 复核当前目标。不要将裸 adbd 暴露到公网或所有网卡。MCP 的目标地址检查不能替代设备端的来源过滤。

- `adb_shell` 只接收白名单中的单条诊断命令。危险操作、拼接与重定向均会被拒绝。
- `adb_install_apk`、`adb_push`、`adb_pull` 默认禁用。授权操作需由操作者显式启用 `--allow-write`，逐次核对请求，在控制终端人工确认。无可用控制终端时拒绝执行。
- 截图与文件操作需要支持安全目录访问的 POSIX 宿主机。相对目录以服务进程的工作目录为基准，默认从 `adb-input/` 读取，向 `adb-output/` 写入。拒绝路径穿越、符号链接和覆盖。默认文件上限 32 MiB，命令输出上限 16 KiB。
- `adb_disconnect` 只断开选中的目标。结束真实操作时还需由设备操作者关闭监听并核验端口。更多约束见 [安全模型](docs/security/security-model.md)。

## 从源码构建和打包

Android 工程使用 JDK 17、Gradle 8.10.2、AGP 8.7.3 和 Kotlin 2.0.21。最低 Android API 26，编译和目标 API 35。仓库使用系统 `gradle` 命令。先准备 Android SDK Platform 35 与 Build Tools 35.0.0，在仓库根目录依次执行以下命令。

```sh
python3 scripts/verify.py --release
sha256sum -c dist/SHA256SUMS.txt
```

`--release` 运行 Python、Core、应用 JVM 及 Android Debug 和 Release 单元测试，执行 `:app:assembleRelease` 并打包。脚本只接受本次构建的 APK，优先选择 `app-release.apk`，其次选择 `app-release-unsigned.apk`。

Gradle 仅在 `RELEASE_KEYSTORE_PATH`、`RELEASE_KEYSTORE_PASSWORD`、`RELEASE_KEY_ALIAS`、`RELEASE_KEY_PASSWORD` 四个环境变量均非空且指定文件存在时启用签名。默认输出未签名 APK。请在隔离宿主机完成长期签名，用 `apksigner verify` 验签并核对签名身份。签名会改变 APK 摘要，签名后需用最终文件重新打包并校验清单。

无 Android SDK 时可运行统一的容器验证入口。它执行 MCP、Android 工程契约、发布 ZIP、核心 Kotlin 和应用纯 JVM 测试，并写入 `build/verification/report.md` 与 `report.json`。

```sh
python3 scripts/verify.py --offline
```

| 文件 | 说明 |
| --- | --- |
| `dist/easytier-adb-mcp-skill.zip` | 源码、技能、配置示例、安全模型和本说明。文件顺序、时间戳与 Unix 权限固定。 |
| `dist/EasyTierADB-0.1.0-universal.apk` | 从 `app/build/outputs/apk/release/` 原样复制的 Release APK。文件名不区分签名状态。 |
| `dist/SHA256SUMS.txt` | 路径相对仓库根目录，包含发布文件的 SHA-256，清单自身除外。 |

发布文件名使用 `软件名-版本号-平台.apk`。重命名只发生在打包阶段，Gradle 的输出路径保持不变。

- 软件名取自 `app/src/main/res/values/strings.xml` 中的 `app_name`，去除空白后为 `EasyTierADB`。
- 版本号优先取 APK 同目录 `output-metadata.json` 中与文件名匹配的 `versionName`。没有匹配记录时使用 `app/build.gradle.kts` 中的 `versionName`。
- 平台优先取构建元数据中的 ABI。没有 ABI 过滤信息时，脚本检查 APK 内的原生库目录，单一 ABI 沿用其名称，例如 `arm64-v8a`。多 ABI 或无原生库时标记为 `universal`。

可用 `python3 scripts/package_release.py --apk /path/to/build.apk` 指定本项目已有的 APK。若没有随附的构建元数据，请先确认 APK 与当前项目版本一致。仅打包 Python 服务与技能无需 Android SDK。若输入 APK 缺失，脚本会报告跳过，并清理旧的默认文件名和本应用先前的发布 APK。请将需要保留的历史版本存放在 `dist/` 之外。

GitHub Actions 在推送到 main 或受管 `ci/*` 分支、面向 main 的拉取请求及手动触发时运行统一验证入口。Ubuntu 和 macOS 矩阵上传 Release APK、ZIP、SHA-256 清单和验证报告。拉取请求使用未签名构建。其他构建可通过同名 Secrets 注入上述环境变量，密钥库须已在运行器上可用。工作流不会生成签名密钥。

## 依赖许可

应用和服务仅接受 MIT、Apache-2.0、BSD 等宽松许可依赖，禁止引入 GPL、AGPL、LGPL。Shizuku API 与 Provider 使用 MIT，Kotlin、AndroidX、Compose、Material 3 和 TestNG 使用 Apache-2.0。Python 服务与打包脚本仅用标准库。当前未分发 EasyTier 原生二进制，后续集成须单独核验其许可与传递依赖。以上为依赖许可说明，仓库尚未声明项目自身的发布许可证。
