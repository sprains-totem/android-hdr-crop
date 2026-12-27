# Handoff

## 当前进度

第一阶段产品架构、协议/组网抽象、安全校验 MVP、打包草案和文档已经落地。仓库包含 MIT 许可、标准库优先的 Rust crate `localsend-easytier-core`，版本 `0.1.0`。当前没有第三方 Rust crate。

## 已创建文件

- `Cargo.toml`、`Cargo.lock`、`LICENSE`
- `src/lib.rs`、`src/protocol.rs`、`src/sha256.rs`、`src/transport.rs`
- `.github/workflows/ci.yml`
- `scripts/package-core.sh`
- `README.md`、`VALIDATION.md`、`HANDOFF.md`
- `.gitignore`，已忽略临时工具链、apt 文件、构建目录和崩溃转储

核心 API 是 `OverlayTransport`、`LoopbackTransport`、`send_transfer`、`receive_transfer`、`PeerPolicy`、`SessionCode` 和 `TransferPayload`。MVP 明确把 `LSET` v1 作为内部帧协议，LocalSend 线上互操作和 EasyTier 适配器仍在后续阶段。

## 已核验结果

- 本地 `cargo fmt --all` 通过。
- 本地 `RUSTFLAGS=-Clinker=rust-lld cargo check --all-targets` 通过。
- 本地测试二进制曾因容器缺少 C 启动对象而 SIGSEGV，不能计为测试通过。
- `github_ci` 门禁通过，未发现工作流违规、密钥模式、强 copyleft 清单或邮箱。
- Actions run `52071846755` 在 `ci/localsend-easytier` 上已完成。全部 10 个矩阵 job 都在 `Run actions/checkout@v4` 失败，`package-core` skipped。GitHub annotation 是 `/usr/bin/git` exit code 1，日志接口返回 HTTP 401。

## 下一会话优先事项

1. 先修复 CI runner 的源码取得步骤。三次 `actions/checkout@v4` 尝试都失败，最后一次已显式设置 `ref: ${{ github.sha }}`、`fetch-depth: 1` 和 `token: ${{ github.token }}`，仍未解决。可在不改变核心代码的前提下改用受控的 GitHub API/codeload 下载或诊断 runner checkout 权限，并重新运行一次。
2. 只有 checkout 成功后，才读取 `ci_wait_for_run` 的真实 host-test、target-check 和 package-core 结果，再更新 `VALIDATION.md`。
3. 用 `ci_list_artifacts` 核实命名归档。当前没有产物，不要把核心源代码包写成已生成。
4. 若云端测试暴露 Rust 编译问题，再修复 `src/`。目前本地 check 已通过，尚无云端编译结论。
5. 后续阶段实现 LocalSend discovery/HTTP 适配器、EasyTier 生命周期适配器、桌面与移动端壳层，并补 LAN、虚拟网、模拟器和真机验证。

不要提交或推送临时 `.cargo/`、`.rustup/`、`apt/`、`.linker-libs/`、`rustup-init`、`target/` 或崩溃文件。结束下一会话前按需释放 `github_ci` 分支租约。
