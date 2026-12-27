# Validation

日期：2026-12-27

## 已实际执行

| 命令 | 结果 |
| --- | --- |
| `cargo fmt --all` | 通过，使用临时安装的 Rust stable 工具链 |
| `RUSTFLAGS=-Clinker=rust-lld cargo check --all-targets` | 通过，5 个测试目标完成类型检查 |
| 初次 `cargo test --all-targets` | 未启动，原始容器没有 `cargo` |
| `RUSTFLAGS='-Clinker=rust-lld -Lnative=.linker-libs' cargo test --all-targets` | 编译完成，但容器没有完整 C 运行库启动对象，测试二进制以 SIGSEGV 退出，不能计为测试通过 |
| `apt-get` / Rust 工具链临时下载 | 仅用于验证环境，已从工作区删除并加入 `.gitignore` |

`cargo check` 通过只证明代码和测试目标可以编译到链接前阶段。没有把本地链接失败写成单元测试成功。下一次云端 CI 结果会补在下方。

## CI 验证记录

工作流：`.github/workflows/ci.yml`

- 分支：由 `github_ci` 托管的隔离分支 `ci/localsend-easytier`
- 推送结果：待 `ci_push_branch` 返回
- 运行 ID 与结论：待 `ci_wait_for_run` 返回
- Job 结果：待云端运行完成
- 产物清单：待 `ci_list_artifacts` 返回

CI job 预期执行真实的 `cargo fmt --check`、主机单元/回环测试、七个 Rust target 的 `cargo check`，并生成遵循 `localsend-easytier-版本号-平台.扩展名` 的核心源代码归档。Android、iOS 真机，跨设备 EasyTier 路由和 LocalSend 线上互操作仍属于待验证项。

## 测试覆盖

- SHA-256 标准向量
- TCP 回环二进制传输，核对发送端和接收端元数据及内容
- TCP 回环 UTF-8 文本传输
- 未配对设备拒绝
- `../escape`、目录分隔符和空文件名拒绝

## 未验证项

- LocalSend 线上协议互操作
- EasyTier 真实虚拟网络、多节点和重连
- Linux/macOS/Windows 桌面 UI
- Android/iOS 模拟器和真机权限、分享面板、后台行为
- 签名安装包、升级、断点续传、性能和压力测试
