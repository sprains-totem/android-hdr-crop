# 发布验收记录

第 2 节记录本轮容器测试和此前宿主机构建。第 3 节的摘要和第 4 节的历史 CI 成绩仅对应调试构建。本轮没有生成 Release APK，未推送或触发 CI。APK 需通过 GitHub Actions 或本地 Android Studio 构建并真机复验。

## 1. 验证环境

| 环境 | 工具与用途 |
| --- | --- |
| 宿主机构建 | 显式使用缓存 JDK 17、Gradle 8.10.2。宿主机默认版本为 JDK 21.0.13.0.3、Gradle 8.8，本次构建没有使用这组默认版本。 |
| 宿主机 Android 工具 | SDK 位于 `/opt/android-sdk`，Platform `android-35`、Build Tools `35.0.0`。已安装 `/opt/android-sdk/platform-tools/adb`，未提供 adb 的版本号。 |
| 工作区容器 | Python 3.11.2，缓存 JDK 17.0.21.1、Gradle 8.10.2。没有本地 Android SDK 或 adb。本轮在此复跑 MCP 测试、检查构建报告、打包和验证产物。 |
| 工程 | Kotlin 2.0.21、AGP 8.7.3、TestNG 7.10.2、Shizuku API 与 Provider 13.1.5。Android 最低 API 26，编译与目标 API 35。 |

`app/VALIDATION.md` 记录的是宿主机构建前的容器检查。下列宿主机结果补充了该阶段因缺少 SDK 未能完成的验证。

## 2. 自动化测试与构建

容器内运行 `python3 scripts/verify.py --offline`，共 **98/98 通过**。报告写入 `build/verification/report.md` 和 `build/verification/report.json`。本地没有 Android SDK 或 adb。

| 容器检查 | 结果 |
| --- | --- |
| MCP 单元与 stdio | **41/41 通过** |
| Android 工程、Manifest、资源和发布包契约 | **10/10 通过** |
| Core Gradle JVM | **31/31 通过** |
| 应用纯 JVM Gradle 验证子工程 | **16/16 通过** |

`verification/` 只编译不依赖 `android.*` 的应用源码和测试替身。Gradle 重新执行测试，脚本检查 XML 的生成时间、用例数量、失败、错误和跳过数。离线确认 Android 插件注册了 `testDebugUnitTest`、`testReleaseUnitTest` 和 `assembleRelease`，本轮未执行这三项 Android 任务。

### Release 流水线离线检查

- 通过临时 Gradle 初始化脚本检查实际配置。未提供签名变量时，Release 的 `signingConfig` 为空，压缩关闭。使用缓存的 SnakeYAML 解析工作流并核对矩阵、检出、验证入口和上传步骤。
- 契约测试使用临时 ZIP 样本核对 Release 选包顺序、旧文件排除、`unsigned` 提示、ABI 与 `universal` 命名、文件内容和 SHA-256 清单。未生成密钥，未测试实际签名或验签。
- 待宿主机或 CI 运行 `python3 scripts/verify.py --release`，检查真实 APK、ZIP 与同包清单。未签名产物需在隔离宿主机完成长期签名、验签和签名身份核对，随后按最终文件更新并复核清单，再进行真机测试。

### Core 收尾回归

在 Kotlin 2.0.21 上用 `gradle --offline --rerun-tasks --no-build-cache :core:compileKotlin` 复现了 `TokenRecord` 的公开 `copy()` 告警。加上 `@ConsistentCopyVisibility` 后，用缓存的 Kotlin 2.0.21 编译器开启 `-Werror` 编译全部 Core 生产源码通过。临时独立 Kotlin 模块能读取 `tokenId`，尝试调用 `copy()` 则因其为 `internal` 被拒绝。工程版本未升级，未运行 Kotlin 2.1。

新增审计用例验证 `AuditEvent` 在构造时整条遮蔽含 `@` 的详情，并核对 MCP 对同类输入的结果。两端均保留普通诊断文本。

### 此前的宿主机构建

从仓库根目录运行以下命令。Android 命令要求上表的 JDK、Gradle 与 Android SDK。

```sh
python3 -m unittest discover -s tests/mcp -v
gradle :core:test :app:testDebugUnitTest :app:assembleDebug
```

| 检查 | 结果 | 证据 |
| --- | --- | --- |
| Python MCP | **41/41 通过** | 宿主机报告通过，容器复跑通过。覆盖策略、工具契约、执行器和 stdio 协议。 |
| `:core:test` | **30/30 通过** | `core/build/test-results/test/` 下 6 份 XML，失败、错误、跳过均为 0。 |
| `:app:testDebugUnitTest` | **16/16 通过** | `app/build/test-results/testDebugUnitTest/` 下 4 份 XML，失败、错误、跳过均为 0。 |
| `:app:assembleDebug` | **成功** | 宿主机报告 `BUILD SUCCESSFUL in 2m 1s`，47 个任务全部执行。实际文件位于 `app/build/outputs/apk/debug/app-debug.apk`。 |

上表和下列本地 APK 对应此前的宿主机构建，早于本次 Core 修订。第 4 节的收尾 CI 已构建包含本次变更的调试 APK，仍待真机复验。

已复核原 APK 的字节数、SHA-256、ZIP 条目 CRC，以及 AndroidManifest.xml、classes.dex 和 resources.arsc 的存在性。打包后的 APK 与原文件逐字节相同。上述检查不覆盖安装、设备授权和真实连接。

## 3. 此前的本地调试文件与校验

此前更新安全模型文档后，使用工作区已有的宿主机调试 APK 重新打包两次。下表是当时的本地结果。云端各平台的实际摘要以随包上传的 `dist/SHA256SUMS.txt` 为准。

发布名使用 `软件名-版本号-平台.apk`。本次取自 `app_name` 的名称为 `EasyTier ADB`，去掉空格得到 `EasyTierADB`。Gradle 输出元数据中对应条目的 `versionName` 为 `0.1.0`，无 ABI 过滤。原包包含 `arm64-v8a`、`armeabi-v7a`、`x86` 和 `x86_64` 四种 ABI，故用 `universal` 标识多 ABI 调试构建。

在仓库根目录执行以下命令。

```sh
python3 scripts/package_release.py
sha256sum -c dist/SHA256SUMS.txt
python3 -m zipfile -l dist/easytier-adb-mcp-skill.zip
```

| 发布文件 | 字节 | SHA-256 |
| --- | ---: | --- |
| `dist/EasyTierADB-0.1.0-universal.apk` | 8,840,154 | `5a110499ffa567147d44d5617e7efd452d30d5e1a62ba6b2b905721eb55077aa` |
| `dist/easytier-adb-mcp-skill.zip` | 25,663 | `65a0b6e9f706453beedd7e149f634bff836c44443ed73ec0d2825955e7611de5` |
| `dist/SHA256SUMS.txt` | 201 | `fc19af1674071fdb2ccdba7a3efc4863f9acc89e5a9b2911a5447ddba4fcdf98` |

清单记录相对仓库根目录的两个产物路径，自身的摘要单独列在上表。运行 `sha256sum -c dist/SHA256SUMS.txt`，APK 和 ZIP 均返回 `OK`。对相同输入连续打包两次，三个文件逐字节一致。此结果只覆盖重新打包，重新编译签名的调试 APK 可能有不同摘要。

### ZIP 内的 14 个文件

```text
README.md
docs/security/security-model.md
mcp/__init__.py
mcp/__main__.py
mcp/config.example.json
mcp/easytier_adb_mcp/__init__.py
mcp/easytier_adb_mcp/executor.py
mcp/easytier_adb_mcp/policy.py
mcp/easytier_adb_mcp/server.py
mcp/easytier_adb_mcp/service.py
mcp/easytier_adb_mcp/storage.py
mcp/easytier_adb_mcp/tools.py
mcp/server.py
skill/easytier-wireless-adb/SKILL.md
```

- 逐项对照源码字节、排序与 CRC。所有条目使用固定时间 1980-01-01 00:00:00、Unix 普通文件权限 0644。配置模板只出现一次。
- 在临时副本中改变文件权限和时间，加入缓存、字节码、环境文件、测试临时文件，生成的 ZIP 保持一致。输入文件、目录、父目录及输出符号链接均触发拒绝，外部文件保持不变。
- 核对发布目录与清单，旧默认文件名已移除。临时目录测试覆盖名称去空白、构建版本优先、Gradle 版本回退、单 ABI 元数据、非法名称拒绝及版本变更后的旧包清理。单 ABI 分支只验证了命名函数，未构建分包。
- 测试了跨工作目录启动、显式 `--apk`、缺少 APK、清理旧 APK 和附加产物校验。缺失 APK 时本地仅生成 ZIP 和相应清单，CI 会在上传前拒绝缺少 APK 的发布。
- 解析 README 中的 JSON 与 TOML。解压后分别通过 `python3 -m mcp` 与 `python3 mcp/server.py` 启动 Mock stdio 服务，完成握手、10 个工具发现、健康检查、模拟连接、状态检查、只读诊断及断开。

## 4. CI 验证范围

工作流配置 Python 3.11、Temurin 17、Android Platform 35、Build Tools 35.0.0 与 Gradle 8.10.2，在 `ubuntu-latest` 和 `macos-15-intel` 上调用 `python3 scripts/verify.py --release`。该模式执行本地测试集及 `:app:testDebugUnitTest`、`:app:testReleaseUnitTest` 和 `:app:assembleRelease`。同一组 JVM 用例不重复计算为新增用例。打包前检查 APK 的生成时间，上传前检查 APK 与编译输出逐字节相同、APK 和 ZIP 的 CRC 及清单两个摘要。以下为切换到 Release 前的 CI 记录。

[首次运行 52056469557](https://github.com/sprains-totem/android-hdr-crop/actions/runs/52056469557) 在两个系统上都止于检出步骤。`ci_get_run_logs` 返回 HTTP 401。公开检查注解显示 Git 无法找到对应的 64 位十六进制提交 ID。工作流改用支持 SHA-256 仓库的 `actions/checkout@v7`，保留只读权限并关闭凭据持久化。

[第二次运行 52056922219](https://github.com/sprains-totem/android-hdr-crop/actions/runs/52056922219) 的 Ubuntu 任务成功编译并上传了 `easytier-adb-ubuntu-latest`（8,447,309 字节）。GitHub 提示 macOS ARM 运行器容量紧张，后续矩阵改用托管的 macOS 15 Intel 运行器。

[跨平台基线 52057353709](https://github.com/sprains-totem/android-hdr-crop/actions/runs/52057353709) 的 Ubuntu 和 macOS 15 Intel 任务均成功。已通过受控 CI 工具核对两份产物记录，分别为 8,447,309 和 8,447,307 字节。

### Core 收尾构建

[运行 52058929532](https://github.com/sprains-totem/android-hdr-crop/actions/runs/52058929532) 对应受管分支 `ci/repair-core-1`、提交 `bc7ab05dea0a`。受控 CI 返回 `completed / success`，两个平台均通过测试、调试 APK 构建、打包校验和上传。

| 任务 | 结论 | 产物名 | 字节 |
| --- | --- | --- | ---: |
| `ubuntu-latest` | 成功 | `easytier-adb-ubuntu-latest` | 8,447,389 |
| `macos-15-intel` | 成功 | `easytier-adb-macos-15-intel` | 8,447,390 |

通过 `ci_list_artifacts` 核对了两份产物的名称、大小与未过期状态。未下载云端产物做独立复核。使用时请按同包的 `dist/SHA256SUMS.txt` 校验，勿套用第 3 节的本地摘要。

## 5. Android 真机待复验

### 现有版本

- [ ] 安装已签名且验签通过的 Release APK，逐项检查 Shizuku 未安装、未启动、拒绝授权、授权成功、权限撤销及 Binder 断开时的界面与审计记录。
- [ ] 在两台自有设备上使用外部 EasyTier 异地组网。检查匹配、越界、多个匹配地址、切换与断网。VPN 地址匹配无法证明对端身份或可达性。
- [ ] 核对演示状态、模拟 Peers、倒计时、急停及审计脱敏。检查剪贴板仅包含虚拟 IP、端口、只读标志和令牌占位符。
- [ ] 确认内置模式显示未接入引擎。缺少隔离监听后端时真实启动请求应被拒绝，不应打开系统 adbd 端口。

### 接入真实后端后

- [ ] 集成并核验 EasyTier 原生引擎许可后，复验内置隧道生命周期、实际 Peers 与延迟。
- [ ] 实现 `IsolatedAdbListener` 后，在已授权设备上验证无线 ADB 连接、隧道归属、真实来源 CIDR、会话认证、令牌过期和撤销。验证其他接口与未授权来源均无法访问。
- [ ] 复验只读白名单、高危命令拒绝、文件边界、写入人工确认及审计脱敏。高危拒绝用例应在策略层截获，避免在设备上执行。
- [ ] 复验一键急停、五分钟超时、失去授权、切换 VPN 和应用退出。确认已有会话终止、端口不再可达，关闭未确认时界面明确告警。
