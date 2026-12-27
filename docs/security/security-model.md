# EasyTier 无线 ADB 安全模型

`core/` 提供纯 JVM 策略，包名为 `dev.easytier.adb.core`。调用方负责在建立连接和每次执行前实施策略。Python 端在 `mcp/easytier_adb_mcp/policy.py` 中独立实现 CIDR、命令、路径与脱敏规则。下表是两端的命令契约，调整时需同时复核 `core/src/test/kotlin/dev/easytier/adb/core/` 和 `tests/mcp/test_policy.py`。

## 威胁与信任边界

- 同一局域网的设备、失陷的组网节点和持有过期令牌的客户端都可能请求访问。由网关从连接读取对端地址，验证隧道接口、来源 CIDR 和访问令牌。忽略客户端自报的来源和授权状态。
- MCP 输入和模型生成的参数均不可信。App 或 MCP 的可信配置决定只读模式。二次确认由可信交互产生，绑定本次设备、会话、操作和完整参数，参数改变后重新确认。拒绝模型自行传入的确认标记。
- 诊断输出、屏幕、文件路径和日志都可能含敏感数据。限制输出大小、保存目录、访问权限和保留时间。禁止把原始命令、输出、请求对象或异常全文放进审计日志。
- 本模块不监听端口、不操作防火墙、不实现 ADB 或 EasyTier 协议。直接访问裸 `adbd` 会绕过应用层令牌与命令策略。部署时隔离底层端口，仅暴露受控入口，保留 ADB 自身配对认证。隧道断开或无法保证隔离时停止对外服务。

## 来源与配置

1. `CidrAllowlist()` 默认仅配置 `10.144.144.0/24`。`isAllowedByDefault(ip)` 和实例 `allows(ip)` 判断可用主机。`ip in allowlist` 只表示数学上的网段成员关系，包含网络地址和广播地址。前缀不大于 30 时，主机检查排除这两个端点。`/31` 两端和 `/32` 单主机可用。
2. 每条 CIDR 必须完整落入 `10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16` 或 `100.64.0.0/10` 之一。要求网络地址的主机位为零。空列表、任意坏规则或 `/0` 使整份配置构造失败。来源地址解析失败直接返回 `false`。仅接收四个 ASCII 十进制八位组，拒绝前导零、符号、空白、IPv6、端口和主机名。MCP 应对 `adb_connect` 目标实施相同主机检查，并在执行前确认当前设备序列号与已授权目标一致。
3. `EasyTierConfig` 使用同一个 `allowlist` 校验虚拟 IPv4 与来源。网络名匹配 `[A-Za-z0-9][A-Za-z0-9_.-]{0,63}`。ADB 端口为 1024 至 65535，默认 5555。
4. Peer 可留空。每个已配置的 URI 必须由小写协议、`://`、主机和显式端口组成。协议限 `tcp`、`udp`、`wg`、`ws`、`wss`、`quic`。允许规范 IPv4（排除全零地址）或 ASCII DNS 主机名，末标签以字母开头。端口为 1 至 65535 的无前导零十进制数。拒绝用户信息、路径、查询和片段。这里只检查组网端点语法，Peer 不会获得 ADB 白名单权限。
5. `EasyTierConfig.exampleToml()` 只输出固定虚拟地址占位符、`EXAMPLE_NETWORK_NAME`、`CHANGE_ME_SECRET` 和 `example.invalid` 示例。模板独立于运行时配置。部署时须替换占位符并通过受保护渠道配置凭据。

## 命令策略与 MCP 对齐表

`adb_shell` 仅调用 `CommandPolicy.evaluateShell(command)`。文件工具用 `evaluateTransfer(arguments, readOnlyMode, confirmed)`，将固定动词和各路径分别传入。`evaluate` 可用于对单行命令做统一判定。仅执行允许结果中的 `arguments`，保持参数边界，按 `decision` 选择执行器，禁止回退到原始字符串或 `sh -c`。所有拒绝结果的参数列表为空。

单行输入限 1 至 4096 个字符，只接受 ASCII 字母、数字、下划线、点、斜杠、连字符和普通空格。普通空格可重复并可位于两端。大小写敏感，必须完整匹配。下表方括号表示可选参数。键名匹配 `[A-Za-z0-9_][A-Za-z0-9_.-]{0,126}`。

| 输入或条件 | 规则 ID | 结果 |
| --- | --- | --- |
| 空白命令、控制字符、引号、反斜杠、分号、逻辑连接、管道、反引号、命令替换、重定向及其他越界字符 | `deny.syntax` | `DENIED`，优先于动词分类 |
| `rm`、`dd`、`reboot`、`recovery`、`wipe`、`factory_reset`、`su`、`mount`、`umount`、`setprop`、`pm clear`、`pm uninstall` 的全部参数形式 | `deny.dangerous` | `DENIED`，确认无效 |
| `getprop [键名]` | `read.getprop` | `READ_ONLY` |
| `pm list`，可接 `packages`、`features`、`libraries`、`users` 或 `permissions`。仅 `packages` 可再带一个 `-3`、`-s` 或 `-f` | `read.pm_list` | `READ_ONLY` |
| `dumpsys battery`、`dumpsys deviceidle`、`dumpsys meminfo [包名或 PID]` | `read.battery`、`read.deviceidle`、`read.meminfo` | `READ_ONLY`，包名以字母开头，只含字母数字、点和下划线，最多 127 字符。PID 为 1 至 7 位无前导零正整数 |
| `logcat -d [-t 行数]` | `read.logcat` | `READ_ONLY`，行数 1 至 1000，无前导零 |
| `screencap [-p]` | `read.screencap` | `READ_ONLY`，仅标准输出 |
| `wm size`、`wm density` | `read.wm_size`、`read.wm_density` | `READ_ONLY`，不接受重置或赋值 |
| `settings get 命名空间 键名` | `read.settings_get` | `READ_ONLY`，命名空间限 `system`、`secure`、`global` |
| `id`、`uname [-a]` | `read.id`、`read.uname` | `READ_ONLY` |
| shell 请求 `install`、`push`、`pull` | `deny.shell` | `DENIED` |
| 专用文件工具的参数数量、路径或扩展名非法 | `deny.path` | `DENIED` |
| 文件操作合法，`readOnlyMode=true`（默认） | `deny.read_only` | `DENIED`，即使已确认 |
| 文件操作合法，可写，`confirmed=false`（默认） | `deny.confirmation` | `DENIED`，仅此情形 `requiresConfirmation=true` |
| `install 本地.apk`、`push 本地 远端`、`pull 远端 本地`，可写且已确认 | `write.install`、`write.push`、`write.pull` | `CONTROLLED_WRITE`，分别对应 `adb_install_apk`、`adb_push`、`adb_pull` |
| 其他动词、包装器或额外诊断参数 | `deny.unknown` | `DENIED` |

例如 `dumpsys battery set level 20`、`logcat -d -c` 和 `wm size reset` 均命中 `deny.unknown`。`id && uname` 命中 `deny.syntax`。`pull` 会在宿主机写文件，因此也需要确认。

## 文件与截图

- `AdbPaths.local` 只接受相对路径。`remote` 要求规范化后位于 `/sdcard/`、`/storage/emulated/0/` 或 `/data/local/tmp/` 的子路径，禁止仅指定根目录。`adb_screenshot` 用 `screencap -p` 获取字节，再用 `AdbPaths.screenshot` 校验本地 PNG 输出路径。返回 `null` 时停止操作。
- 路径长度 1 至 1024。先拒绝任意 `..`、双斜杠开头和目录结尾，再折叠内部重复斜杠与单点段。每段限 `[A-Za-z0-9_][A-Za-z0-9._-]{0,254}`，拒绝选项、控制字符、空字节、百分号编码和反斜杠。APK 与 PNG 后缀忽略大小写。
- 这些检查只覆盖路径文本。执行器须将本地路径固定在受控输入或输出目录，逐级防止符号链接与检查后替换，校验实际文件类型、大小、覆盖权限及远端最终位置。无法确认边界时拒绝，禁止递归传输和校验后再次解码。

## 令牌与审计

- `AccessTokenManager.issue()` 用 `SecureRandom` 生成 32 字节，拼接固定格式前缀和无填充 Base64URL 编码。明文只通过签发结果的 `value` 交给调用方，禁止持久化、序列化或记录该对象。存储仅在进程内，最多 128 个活动会话。默认 TTL 5 分钟，可注入 `Clock` 和大于零且不超过 1 小时的 `Duration`。
- 签发、校验、撤销时自动清理，`cleanupExpired()` 可主动清理。有效区间为签发时刻至过期时刻，左闭右开。时钟早于签发时刻时会话作废。`revoke(value)` 撤销单个令牌，急停时调用 `revokeAll()`。调用方需保证时钟可靠并限制请求频率。
- `verify(value)` 对长度正确的候选值计算 SHA-256，用 `MessageDigest.isEqual` 逐一比较全部活动会话的等长完整摘要。固定时间比较仅针对摘要比较步骤，整个请求耗时还受会话数、清理、输入长度和 JVM 影响。测试检查不同位置的错误输入，避免用计时阈值断言常量时间。
- `TokenRecord` 和成功校验结果只以 SHA-256 前 12 个十六进制字符标识令牌，失败校验无 ID。记录的构造函数和 `copy()` 在 Kotlin 中均为模块内部可见。短 ID 可能碰撞，禁止据此认证或撤销。`AuditEvent` 记录时间、枚举动作、结果、可选短 ID 和脱敏详情。命令详情优先使用 `ruleId` 与 `summary`。
- `AuditRedactor` 与 MCP 对超过 512 字符或包含 `@` 的审计详情整条遮蔽，防止保留分隔符之前的用户信息。遇到本模块的裸令牌、Token、Bearer、API Key、密码、网络密钥、URL、查询标记或控制字符时，从首个命中处遮蔽至末尾。无标签的任意外部秘密无法可靠识别，应在源头排除。

## 集成与许可

根 `settings.gradle.kts` 通过 `include(":core")` 引入模块，统一配置 Maven Central 和 Kotlin 插件仓库。模块声明 Kotlin JVM 2.0.21 和 JVM 17。根工程若集中管理插件版本，应保持 Kotlin 版本一致。Android 模块可使用 `implementation(project(":core"))`。

生产代码仅用 Kotlin 标准库（Apache-2.0）和 JVM 标准 API，测试直接依赖 `org.testng:testng:7.10.2`（Apache-2.0）。模块没有声明 GPL、AGPL、LGPL、EPL 或 Android 依赖。正式集成时复核解析出的传递依赖，只接受 MIT、Apache-2.0、BSD 等宽松许可。
