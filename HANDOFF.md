# Handoff

## 当前进度

第一阶段核心 MVP 已完成。仓库现在包含一个 MIT 许可、标准库优先的 Rust crate，名称为 `localsend-easytier-core`，版本 `0.1.0`。

## 已改文件

- `Cargo.toml`、`Cargo.lock`、`LICENSE`
- `src/lib.rs`、`src/protocol.rs`、`src/sha256.rs`、`src/transport.rs`
- `.github/workflows/ci.yml`
- `scripts/package-core.sh`
- `README.md`、`VALIDATION.md`、`HANDOFF.md`
- `.gitignore` 忽略了本地工具链、临时 apt 文件和崩溃转储

## 核心 API

- `OverlayTransport` 是 EasyTier/LAN/回环实现的替换边界
- `send_transfer` 与 `receive_transfer` 实现一次认证后文本或文件传输
- `PeerPolicy` 管理会话码、设备白名单和最大传输大小
- `TransferPayload::text` 与 `TransferPayload::file` 生成带 SHA-256 元数据的任务

## 实际验证

- `cargo fmt --all` 通过
- `RUSTFLAGS=-Clinker=rust-lld cargo check --all-targets` 通过
- 本容器的测试二进制链接缺少完整 C 运行库，曾以 SIGSEGV 退出，不能当作通过
- `github_ci` 云端结果和产物需要在本轮调用 `ci_gate_check`、`ci_push_branch`、`ci_list_runs`、`ci_wait_for_run` 后填入 `VALIDATION.md`

## 下一步

1. 取得云端 host-test、target-check 和 package-core 的真实结论，更新 `VALIDATION.md`。
2. 将 LocalSend discovery/HTTP 适配器接入 `OverlayTransport`，补 LAN 互操作测试。
3. 实现 EasyTier 生命周期适配器，补真实虚拟网回环和多节点测试。
4. 选择桌面和移动端壳层，补权限、分享面板、安装包签名和真机矩阵。
5. 在引入加密库前逐项核对 MIT/Apache-2.0/BSD 许可证，并进行安全评审。
