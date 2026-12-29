# LocalSend EasyTier

LocalSend EasyTier 计划把 LocalSend 的局域网直传体验与 EasyTier 的异地虚拟组网结合起来。仓库提供零第三方 crate 的 Rust 核心库、桌面 CLI 和 Android 原生应用壳。LocalSend 发现适配器和 EasyTier 适配器仍待接入。

## 当前可运行交付

仓库现在包含 localsend-easytier CLI。它是一个轻量、无第三方运行时依赖的
Rust 程序，提供一次一连接的文件或 UTF-8 文本传输。

    localsend-easytier self-test
    localsend-easytier receive   localhost:0 sender received.bin
    localsend-easytier send-file localhost:PORT sender ./photo.jpg
    printf 'hello' | localsend-easytier send-text localhost:PORT sender

接收端会输出实际端口，要求 LSET_SESSION_CODE 在两端相同且长度为 8 到 256 字节。
接收端只接受显式允许的 sender，限制 64 MiB，验证 SHA-256，并且不会覆盖已有文件。
监听地址拒绝通配符。程序使用明文 TCP，请只在回环或受保护的网络中使用。
self-test 不需要会话码。

cargo run -- self-test 可在开发机运行。预构建包包含可执行文件、MIT 许可证和本说明。
每个包在 CI 中解包后执行版本、帮助、自检、文件传输、文本传输、拒绝错误会话和
防覆盖测试，并附带 .sha256 文件。

## 第一阶段交付范围

已落地的核心库位于 `src/`。

- `OverlayTransport` 抽象出连接、监听和字节流，`LoopbackTransport` 提供 TCP 回环实现
- `DeviceId`、`PeerPolicy`、`SessionCode` 和传输元数据构成组网与安全策略边界
- `LSET` v1 帧包含认证握手、文本或文件 offer、分片数据和完成标记
- 认证使用运行时提供的会话码、随机 nonce、设备白名单和常量时间比较
- 接收端限制帧大小、传输大小和文件名路径组件，并用 SHA-256 校验完整性
- 单元测试覆盖 SHA-256 向量、文本回环传输、二进制文件回环传输、未配对设备和路径穿越输入

MVP 的 `LSET` 帧是内部核心协议，尚未宣称与 LocalSend 的现有线上帧逐字节兼容。LocalSend 兼容由上层适配器负责。这样可以先稳定传输与安全边界，再把发现、能力协商和 HTTP 数据端点接入，不把 EasyTier 控制面耦合进核心库。

## 产品需求

### 功能需求

1. 在 Linux、macOS、Windows、Android 和 iOS 上提供文本与文件发送、接收、取消和结果反馈。
2. LAN 模式沿用 LocalSend 的设备发现、设备名称、传输确认和用户体验，并实现对应版本的协议适配。
3. Overlay 模式把 EasyTier 提供的虚拟地址当成普通 `Endpoint`，不让核心库保存网络密钥、节点私钥或控制面 Token。
4. 同一发送任务可以在 LAN 与 Overlay 路由之间选择，失败时给出可诊断的路由、认证、策略和完整性错误。
5. 配对信息由用户或系统安全存储提供，支持撤销设备、大小限制和接收目录选择。

### 非功能需求

- 默认拒绝未配对设备，所有跨网络传输必须经过明确的设备策略。
- 传输内容需要长度和摘要校验，接收文件名不得逃逸到目标目录之外。
- 平台 UI 与网络实现解耦，核心库不依赖桌面窗口、移动端权限或 EasyTier SDK。
- 依赖只接受 MIT、Apache-2.0、BSD 等宽松许可证。当前核心没有第三方 Rust crate。
- 发布文件使用 `localsend-easytier-版本号-平台.扩展名`，例如 `localsend-easytier-0.1.0-linux-x86_64.tar.gz`。

## 架构和整合边界

```text
平台壳层
  ├─ Linux/macOS/Windows: Tauri 或原生壳层，调用 Rust 核心
  └─ Android: Java Activity 通过 JNI 调用 Rust 核心，iOS 壳层待实现
        │
会话协调器
  ├─ LocalSend 适配器：局域网发现、协议版本协商、设备展示和 LocalSend 端点映射
  ├─ EasyTier 适配器：加入/离开虚拟网络、解析虚拟地址、报告路由状态
  └─ 核心传输：认证、策略、帧解析、分片、摘要和错误分类
        │
OverlayTransport
  ├─ LoopbackTransport（当前测试实现）
  ├─ LAN TCP/LocalSendTransport（第二阶段）
  └─ EasyTierTransport（第二阶段，依赖外部 EasyTier 控制面）
```

LocalSend 适配器负责兼容 LocalSend 的发现与用户体验。它把已发现的设备标识、地址和能力转换为核心的 `DeviceId`、`Endpoint` 与传输任务。EasyTier 适配器只负责虚拟网络生命周期和路由，核心不读取或生成 EasyTier 密钥，也不硬编码任何地址。两种适配器都通过 `OverlayTransport` 进入相同的安全校验和传输流水线。

### 安全模型和当前边界

- 认证握手把会话码、设备标识和 nonce 绑定到挑战响应。设备必须先出现在接收端白名单中。
- 接收端拒绝超限帧、超限任务、非法 UTF-8 元数据、控制字符和包含分隔符的文件名。
- 完成标记后再次核对实际长度与 SHA-256。摘要错误不会返回可用内容。
- 核心 MVP 没有自行提供端到端加密。生产模式需要由 EasyTier 加密链路或后续 Noise/TLS 适配器提供机密性，并需要经过安全评审的 KDF/HMAC 实现。当前挑战响应只作为阶段一的认证与测试抽象。
- 日志层必须只记录设备显示名、任务 ID 和错误类别，不能记录会话码、网络密钥、私钥、Token 或用户隐私。

## 分阶段路线图

| 阶段 | 交付物 | 验证方式 |
| --- | --- | --- |
| 1 当前 | Rust 核心、LoopbackTransport、认证/策略/完整性 MVP | 本地 `cargo check` 与 CI 回环测试 |
| 2 | LocalSend 发现和线上协议适配，EasyTierTransport，桌面壳层 | LAN 多设备、虚拟网多节点和协议互操作测试 |
| 3 | Android/iOS 壳层、系统分享面板、后台权限、接收目录安全存储 | Android Emulator、iOS Simulator、真机矩阵 |
| 4 | 断点续传、批量任务、速率控制、可观测性和发布签名 | 故障注入、性能基准、签名安装包和安全审计 |

## 构建与打包

桌面构建需要 Rust stable。核心没有外部 crate。

```bash
cargo fmt --all -- --check
cargo test --all-targets
cargo build --release --bin localsend-easytier
cargo run --release -- self-test
```

GitHub Actions 会在 Ubuntu、macOS 和 Windows runner 上编译并上传以下真实便携包：

- localsend-easytier-0.1.0-linux-x86_64.tar.gz
- localsend-easytier-0.1.0-macos-universal.tar.gz
- localsend-easytier-0.1.0-windows-x86_64.zip

Linux 包是静态 musl 构建，macOS 包是 Intel/Apple Silicon universal Mach-O，
Windows 包是带 .exe 的便携 ZIP。它们是可运行便携包，不是图形安装向导。

GitHub Actions 还会在 Linux runner 上使用随机临时会话码和两个隔离 HOME 启动独立
CLI 节点，完成发现、文件、文本和 SHA-256 校验的跨进程互联测试。工作流不调用
任何 AI API。

### Android Release（arm64-v8a）

应用支持 API 26 起的设备，目标 API 35。自检执行 LSET v1 TCP 回环和 SHA-256 校验。发送时填对端 IP 和端口，接收时填本机具体 IP 和非零端口。先启动接收，两端使用相同的发送端 ID 和会话码。每次最多 64 KiB UTF-8 文本，接收等待连接 30 秒。仅在受保护网络中使用明文 TCP。

Linux x86_64 需要 JDK 17、Gradle 8.10.2、Android SDK 35、Build Tools 35.0.0 和 NDK 27.2.12479018。设置好 `ANDROID_HOME` 后从仓库根目录执行。

```bash
rustup target add aarch64-linux-android
export CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER="$ANDROID_HOME/ndk/27.2.12479018/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android26-clang"
export CARGO_TARGET_AARCH64_LINUX_ANDROID_RUSTFLAGS="-C link-arg=-Wl,-z,max-page-size=16384"
cargo build --locked --release --lib --target aarch64-linux-android
install -Dm644 target/aarch64-linux-android/release/liblocalsend_easytier_core.so \
  android/app/src/main/jniLibs/arm64-v8a/liblocalsend_easytier_core.so
gradle -p android --no-daemon --no-configuration-cache :app:assembleRelease
python3 scripts/package_android.py
```

仅当环境变量 `RELEASE_KEYSTORE_PATH`、`RELEASE_KEYSTORE_PASSWORD`、`RELEASE_KEY_ALIAS`、`RELEASE_KEY_PASSWORD` 全部非空且密钥库文件存在时，Gradle 才启用 Release 签名。默认输出 `app-release-unsigned.apk`，需在宿主机离线签名后安装。打包脚本优先选取 `app-release.apk`，切换签名模式前请清理旧构建产物。输出为 `dist/localsend-easytier-0.1.0-android-arm64-v8a.apk` 及其 `.sha256`。离线签名会改变摘要。

## 当前状态

已执行命令和限制见 [`VALIDATION.md`](VALIDATION.md)。交接信息见 [`HANDOFF.md`](HANDOFF.md)。
