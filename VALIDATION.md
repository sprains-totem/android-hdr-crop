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

已推送并等待过三次运行。三次运行都在全部编译步骤之前失败：

- `52071454354`，checkout 失败，所有 host/target job 失败，package skipped
- `52071694920`，显式固定 `github.sha` 后仍在 checkout 失败
- `52071846755`，显式传入 GitHub 提供的 checkout token 后仍在 checkout 失败

当前验收状态以 `52071846755` 为准。它的 10 个矩阵 job 均在 `Run actions/checkout@v4` 步骤失败，`package-core` 被 needs 依赖跳过，因此没有云端编译、单元测试、回环测试或产物。GitHub job annotation 只返回 `/usr/bin/git` exit code 1，日志接口返回 HTTP 401。Node.js 20 deprecation 是 warning，不是本次失败的根因。

这意味着 Actions 云端验证仍未执行，不能声称跨平台编译、测试或打包已通过。LocalSend 线上互操作、EasyTier 真实虚拟网络、桌面/移动端 UI 和真机验证均未执行。

## 已写入的测试覆盖

代码包含 SHA-256 标准向量、TCP 回环二进制传输、TCP 回环 UTF-8 文本传输、未配对设备拒绝，以及路径穿越和非法文件名拒绝测试。它们需要下一会话修复 CI checkout 后在真实 runner 上运行。
