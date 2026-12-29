# Handoff

## Session 5 · Turn 2 本地交接

已补齐 Android arm64-v8a Release 工程、Java 原生界面、Rust JNI 四个入口和独立 CI job。保留原 15 个 job。此阶段没有推送、触发 CI 或操作分支租约。

- Rust 和忽略规则涉及 `Cargo.toml`、`src/{lib,main,transport,android}.rs`、`.gitignore`。复用 CLI 端点校验和回环自检，新增 SHA-256 已知向量检查以及可选接收等待超时。
- 工程涉及 `android/settings.gradle.kts`、`android/build.gradle.kts`、`android/app/build.gradle.kts`、`android/app/src/main/AndroidManifest.xml` 和 `android/app/src/main/java/dev/localsend/easytier/app/MainActivity.java`。AGP 8.8.2、Gradle 8.10.2、Java 17，使用 SDK 35 和 NDK 27.2.12479018。
- 打包与记录涉及 `.github/workflows/ci.yml`、`scripts/package_android.py`、`README.md`、`VALIDATION.md`、`HANDOFF.md`。本地通过 Rust 16 项测试、7 目标类型检查、Linux CLI 集成、宿主 JVM JNI 测试、Python 编译、YAML/XML 解析和模拟打包。命令与范围见 `VALIDATION.md`。

下一阶段按 Android job 在完整工具链中编译并暂存真实 .so，组装未签名 APK，运行打包脚本并核对两份产物。离线签名后验证安装、自检和与 CLI 的双向文本传输。只有用户明确要求启动 CI 后才通过 github_ci 操作受管分支 `ci/localsend-easytier`，复核全部 16 个 job，按会话计划释放租约。下方旧 run 仅供回归参考。

## Session 4 完成状态

已完成跨平台组网传输测试套件和 CI 矩阵。核心没有引入第三方 Rust crate。EasyTier 保持外部进程/可插拔边界，LGPL-3.0 组件未被捆绑、链接或依赖。

已修复 Windows UDP 发现收到超长数据报时的 Winsock `WSAEMSGSIZE` 10040 处理，并在测试脚本中统一 `localhost` 为 `127.0.0.1`，增加阶段进度、截断诊断和资源清理。

## 最终 CI

- 分支：`ci/localsend-easytier`
- run：52091720961
- 状态：completed / success
- 结果：15/15 jobs 通过
- Ubuntu、macOS-15-intel、Windows 原生全量 integration：通过
- 7 个 Linux/macOS/Windows/Android/iOS cargo check：通过
- isolated two-node integration：通过
- isolated dual-container bridge：通过
- 三平台 release 打包与冒烟：通过

产物大小：Linux 258274 字节，macOS universal 385909 字节，Windows 174362 字节。三份 artifact 均未过期。

## 本地验证

`cargo fmt --all -- --check`、`cargo test --all-targets`（13/13）、release 构建、两个 Python 脚本的 `py_compile` 和完整 `scripts/integration.py` 均已通过宿主机裁判。

## 覆盖范围

测试覆盖 UDP 发现、畸形/超长包、载荷矩阵、路径拒绝、防覆盖、双向和连续传输、并发连接、会话码和 sender 策略、超限、截断、摘要失配、超时、跨平台黄金向量，以及双隔离容器真实 IP 的内部 bridge 互联。测试不使用真实网络名、密钥、节点地址、邮箱或外部中继。

## 诚实边界

Android APK、iOS IPA、桌面 GUI 安装器、代码签名、自动更新、LocalSend 线上线协议、EasyTier 控制面、Android/iOS/桌面真机、公网跨网 EasyTier 和真实移动后台权限仍未覆盖。当前 CLI 明文 TCP 仅适用于回环或受保护网络。

本交接完成后释放 CI 分支租约。
