# LocalSend EasyTier

LocalSend EasyTier 计划把 LocalSend 的局域网直传体验与 EasyTier 的异地虚拟组网结合起来。项目当前处于第一阶段，仓库提供一个不依赖第三方 crate 的 Rust 核心库。平台 UI、LocalSend 发现适配器和 EasyTier 适配器会在后续阶段接入。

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
  └─ Android/iOS: Kotlin/Swift 壳层，通过 UniFFI 或 C ABI 调用 Rust 核心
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

需要 Rust stable。核心没有外部 crate，因此联网只用于获取 Rust 工具链和 GitHub Actions runner 自身依赖。

```bash
cargo fmt --all -- --check
cargo test --all-targets
bash scripts/package-core.sh linux-x86_64 tar.gz
```

当前打包脚本产生核心源代码包，用于验证命名和可复现输入。它不是带 UI 的桌面安装包，也不是 Android APK 或 iOS IPA。平台安装包会在第二、三阶段加入平台壳层后启用。

GitHub Actions 草案在 `.github/workflows/ci.yml`，包括 Ubuntu、macOS、Windows 主机测试，Linux/Apple/Windows/Android/iOS 目标的 `cargo check`，以及五个平台标签的命名归档。工作流不调用任何 AI API。

## 当前状态

已执行命令和限制见 [`VALIDATION.md`](VALIDATION.md)。交接信息见 [`HANDOFF.md`](HANDOFF.md)。
