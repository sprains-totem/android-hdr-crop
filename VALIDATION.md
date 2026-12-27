# Validation

日期：2026-12-27

## 本地容器

| 命令 | 结果 |
| --- | --- |
| `cargo fmt --all` | 通过，使用临时 Rust stable 工具链 |
| `RUSTFLAGS=-Clinker=rust-lld cargo check --all-targets` | 通过，完成库和测试目标的类型检查 |
| 初次 `cargo test --all-targets` | 未启动，原始容器没有 `cargo` |
| 使用临时 `rust-lld` 和工作区运行库链接后执行 `cargo test --all-targets` | 测试二进制链接完成，但因容器缺少完整 C 启动对象，运行时 SIGSEGV，不能计为测试通过 |

临时 `.cargo/`、`.rustup/`、`apt/`、`.linker-libs/`、`rustup-init`、`target/` 和崩溃文件已经从工作区清理，工具链路径也已加入 `.gitignore`。没有把本地链接失败写成测试成功。

## GitHub Actions

工作流文件是 `.github/workflows/ci.yml`，使用 `github_ci` 托管分支 `ci/localsend-easytier`。

### Checkout 修复

受管仓库使用 Git SHA-256 对象格式。`actions/checkout@v4` 在本次 runner 上初始化 SHA-1 工作区，因此所有 checkout job 都以 `/usr/bin/git` exit code 1 失败。预先运行 `git init --object-format=sha256` 仍不足以让 v4 完成 fetch。工作流现已在每个 checkout 前保留 SHA-256 初始化，并将 `actions/checkout` 升级为 `v7`。这与同仓库在 `ubuntu-latest` 和 `macos-15-intel` 上已验证的 checkout v7 行为一致。

此前失败记录如下：

- `52071454354`，原始 checkout，所有 host/target job 失败，package skipped
- `52071694920`，固定 `github.sha`，所有 host/target job 失败，package skipped
- `52071846755`，传入 GitHub 提供的 checkout token，所有 host/target job 失败，package skipped
- `52072835061`，预初始化 SHA-256 后仍使用 checkout v4，9 个已运行 job 在 checkout 失败，剩余 macOS job 随后也未形成成功验证

这些失败运行没有被记录为云端编译或测试通过。

### 最终验证

最终 run URL：<https://github.com/sprains-totem/android-hdr-crop/actions/runs/52073308275>

最终 run `52073308275` 在 `ci/localsend-easytier`、提交 `11693d2fca4d` 上为 `completed` / `success`。`ci_wait_for_run` 使用一次服务端等待调用完成，没有用本地 sleep 轮询。

| 平台或检查 | job | 结果 |
| --- | --- | --- |
| Ubuntu host | `host tests (ubuntu-latest)` | 通过，格式检查和 `cargo test --all-targets` 通过 |
| macOS host | `host tests (macos-latest)` | 通过，格式检查和 `cargo test --all-targets` 通过 |
| Windows host | `host tests (windows-latest)` | 通过，格式检查和 `cargo test --all-targets` 通过 |
| Linux x86_64 | `cargo check (x86_64-unknown-linux-gnu)` | 通过 |
| Linux aarch64 | `cargo check (aarch64-unknown-linux-gnu)` | 通过 |
| Windows GNU x86_64 | `cargo check (x86_64-pc-windows-gnu)` | 通过 |
| macOS x86_64 | `cargo check (x86_64-apple-darwin)` | 通过 |
| macOS arm64 | `cargo check (aarch64-apple-darwin)` | 通过 |
| Android arm64 | `cargo check (aarch64-linux-android)` | 通过 |
| iOS arm64 | `cargo check (aarch64-apple-ios)` | 通过 |
| Linux x86_64 package | `package (linux-x86_64)` | 通过，归档上传成功 |
| macOS universal package | `package (macos-universal)` | 通过，归档上传成功 |
| Windows x86_64 package | `package (windows-x86_64)` | 通过，归档上传成功 |
| Android arm64 package | `package (android-arm64)` | 通过，归档上传成功 |
| iOS arm64 package | `package (ios-arm64)` | 通过，归档上传成功 |

### 产物清单

`ci_list_artifacts` 显示五个未过期 artifact。归档文件名由 `scripts/package-core.sh` 根据 crate 版本 `0.1.0` 生成，符合 `软件名-版本号-平台.<扩展名>` 规范。

| 平台 | 文件名 | artifact | 大小（字节） |
| --- | --- | --- | ---: |
| Linux x86_64 | `localsend-easytier-0.1.0-linux-x86_64.tar.gz` | `localsend-easytier-linux-x86_64` | 17422 |
| macOS universal | `localsend-easytier-0.1.0-macos-universal.tar.gz` | `localsend-easytier-macos-universal` | 17387 |
| Windows x86_64 | `localsend-easytier-0.1.0-windows-x86_64.zip` | `localsend-easytier-windows-x86_64` | 18736 |
| Android arm64 | `localsend-easytier-0.1.0-android-arm64.tar.gz` | `localsend-easytier-android-arm64` | 17429 |
| iOS arm64 | `localsend-easytier-0.1.0-ios-arm64.tar.gz` | `localsend-easytier-ios-arm64` | 17428 |

这些是核心源代码归档，不是带 UI 的桌面安装包、Android APK 或 iOS IPA。

## 后续待办

- 在真实 LAN 设备上验证 LocalSend discovery、协议协商、确认、取消和线上互操作。
- 接入 EasyTierTransport 生命周期和虚拟网路由状态，并使用外部安全存储管理配对信息。
- 完成桌面壳层与 Android/iOS 壳层、系统分享面板、后台权限和接收目录安全存储。
- 在 Android Emulator、iOS Simulator、Linux/macOS/Windows 真机或实际设备矩阵上验证权限、后台传输、路径安全和断线恢复。
- 后续再做断点续传、批量任务、速率控制、签名安装包和安全审计。

LocalSend 线上互操作、EasyTier 真实虚拟网络、桌面/移动端 UI 和真机验证仍未执行。依赖合规门禁通过，当前核心没有第三方 Rust crate，也没有调用 AI API。
