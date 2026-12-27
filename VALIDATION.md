# Validation

日期：2026-12-27

## 本地容器

已使用临时 Rust stable 1.101.0 工具链和 x86_64-unknown-linux-musl 目标执行：

- cargo fmt --all -- --check 通过。
- cargo test --locked --target x86_64-unknown-linux-musl --all-targets 通过，库 5 项、CLI 2 项测试通过。
- cargo build --locked --release --bin localsend-easytier --target x86_64-unknown-linux-musl 通过。
- scripts/integration.py 通过。它用随机临时会话码、两个临时 HOME 和两个独立 CLI
  节点验证 UDP 发现、文件传输、UTF-8 文本传输和两次 SHA-256 比较。
- scripts/package.py linux-x86_64 通过。解包后的真实二进制完成版本、帮助、自检、
  文件、文本、错误会话和防覆盖检查。
- 本地 clippy 未执行，因为临时工具链没有安装 clippy 组件。没有把它记为通过。

## GitHub Actions

工作流为 .github/workflows/ci.yml，托管分支为 ci/localsend-easytier。
最终 run URL：
https://github.com/sprains-totem/android-hdr-crop/actions/runs/52079300135

最终 run ID：52079300135
提交：61227081a16e
状态：completed / success

通过的 job 包括 Ubuntu、macOS-15-Intel、Windows 主机测试，7 个跨目标 cargo check，
isolated two-node integration，以及 Linux、macOS universal、Windows 三个平台的
build and smoke-test。

isolated two-node integration 使用运行时随机会话码和隔离 HOME，不写入真实节点地址、
密钥或隐私。它启动真实 release CLI 进程，完成发现、文件、文本和 SHA-256 校验。

## 真实产物

ci_list_artifacts 对最终 run 返回以下未过期 artifact。大小是 GitHub artifact 下载包
大小，内部包含可执行文件和 README、LICENSE：

| 文件名 | artifact 大小（字节） |
| --- | ---: |
| localsend-easytier-0.1.0-linux-x86_64.tar.gz | 260449 |
| localsend-easytier-0.1.0-macos-universal.tar.gz | 389403 |
| localsend-easytier-0.1.0-windows-x86_64.zip | 176264 |

Linux 是 x86_64 musl 静态 CLI。macOS 包由 x86_64 和 arm64 Mach-O 合成为
universal 二进制。Windows 包包含 localsend-easytier.exe。每个 artifact 另带同名
.sha256 文件。它们是可运行便携包，尚未提供图形安装向导或签名。

## 移动端和真机边界

Android APK 与 iOS IPA 本轮没有产出。仓库当前没有 Android/iOS 壳工程、签名配置、
后台权限实现或移动端 UI。aarch64 Android/iOS 仅做 cargo check，不能视作 APK、IPA
或真机验证。后续需建立平台壳工程，在模拟器和真机上验证权限、后台传输、接收目录，
再在受控签名环境产出安装包。

LocalSend 线上协议互操作、EasyTier 真实控制面、桌面 GUI、代码签名、自动更新和
真机矩阵也仍是后续工作。当前 CLI 使用明文 TCP，应只在回环或受保护网络使用。
依赖门禁通过，核心没有第三方 Rust crate，CI 没有调用 AI API。
