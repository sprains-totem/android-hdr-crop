# Validation

## Session 5 · Turn 1–2 · 2026-12-28

仅本地验证，未推送、未触发 CI。下方 15/15 是 Session 4 历史结果。

- Turn 1 宿主机只读裁判确认 `cargo fmt --all -- --check`、`cargo test --all-targets` 通过，共 16/16（库 12、CLI 4）。
- Turn 1 临时 Rust 工具链下，`cargo test --locked --all-targets`、`cargo build --locked --release --bin localsend-easytier`、`python3 scripts/integration.py target/release/localsend-easytier` 和现有矩阵 7 个 `cargo check --locked --target <target> --all-targets` 通过。Windows GNU 检查提示已有的未使用导入。静态 musl 构建提示跳过不支持的 cdylib，CLI 构建与自检通过。
- Turn 1 用 JDK 17 和 Android 35 API 声明编译 Activity，临时 Linux 副本启用 JNI 模块后以 `java -Xcheck:jni` 验证四个导出、回环自检、UTF-8 往返与错误会话码拒绝。该测试未使用 Android 运行时。
- Turn 2 通过 `python3 -m py_compile scripts/package_android.py`、工作流 YAML 解析（15 个原 job 和 1 个 Android job）、Manifest XML 解析、应用 ID、JNI 名称及参数、库路径和上传输出的静态核对。`git check-ignore` 确认 Gradle 缓存、构建目录和暂存的原生库均被忽略。
- 临时 ZIP 样本验证了两种文件名的选择顺序、损坏 ZIP、缺失或空库、与暂存库不符时拒绝、SHA-256 和 `GITHUB_OUTPUT`。用替身程序验证 PATH 和 SDK 工具查找及失败退出。

尚未确认 Android NDK 链接、Gradle Release 组装、真实 APK 的 zipalign 和 aapt2、签名、安装或设备运行。尚未复跑云端矩阵。

## Session 4 历史记录

日期：2026-12-27

## 本地验证

宿主机裁判已验证：

- `cargo fmt --all -- --check` 通过。
- `cargo test --all-targets` 通过，库 9 项、CLI 4 项，共 13/13。
- `cargo build --locked --release --bin localsend-easytier` 通过。
- `python3 -m py_compile scripts/integration.py scripts/container_bridge_test.py` 通过。
- `scripts/integration.py target/release/localsend-easytier` 通过全部 12 个阶段。

套件覆盖 UDP 发现和畸形包容错、空文件、UTF-8/中文/emoji 文本、多分片二进制、Unicode 文件名、路径安全、防覆盖、双向与连续传输、并发连接、会话码边界、sender 白名单、通配符拒绝、超限帧、中途截断、摘要失配、超时和 LSET v1 黄金向量。`localhost` 在测试端统一使用 `127.0.0.1`。Windows UDP 超长包的 `WSAEMSGSIZE` 10040 已改为忽略并继续接收。

## GitHub Actions

托管分支：`ci/localsend-easytier`

最终 run：52091720961

- 状态：completed / success
- jobs：15/15 通过
- Ubuntu、macOS-15-intel、Windows 原生 host tests：通过
- Linux、macOS、Windows、Android、iOS 的 7 个 cargo check：通过
- isolated two-node integration：通过
- isolated dual-container bridge：通过。使用自定义 `--internal` Docker bridge、两个隔离容器和不同容器 IP，完成 UDP 发现、双向传输、摘要校验和策略拒绝。
- 三平台 release 打包与冒烟：通过

真实产物（均未过期）：

| 产物 | 大小（字节） |
| --- | ---: |
| `localsend-easytier-0.1.0-linux-x86_64.tar.gz` | 258274 |
| `localsend-easytier-0.1.0-macos-universal.tar.gz` | 385909 |
| `localsend-easytier-0.1.0-windows-x86_64.zip` | 174362 |

## 依赖和安全边界

核心保持零第三方 Rust crate。EasyTier 上游为 LGPL-3.0，本仓库不捆绑、不静态链接、不依赖 EasyTier，也不包含真实节点地址、密钥或控制面配置。EasyTier 仅保留外部进程或可插拔传输边界。

当前 CLI 使用明文 TCP，应只在回环或受保护网络中使用。测试使用运行时随机会话码、临时端口和隔离临时目录。

## 尚未覆盖

本轮没有产出 Android APK、iOS IPA、桌面 GUI 或图形安装器，也没有代码签名、自动更新、移动权限和后台传输验证。尚未进行 Android/iOS 真机、桌面真机、公网跨网 EasyTier、EasyTier 控制面互操作或 LocalSend 线上线协议互操作。上述目标需要后续平台壳层、受控签名环境、真实设备和外部 overlay 适配器。
