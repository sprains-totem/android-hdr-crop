# Handoff

## 当前完成状态

已将第一阶段核心补成可运行的 localsend-easytier CLI。程序支持 self-test、一次一连接
的文件和 UTF-8 文本发送/接收，以及受限 UDP 节点发现和 announce。接收端使用显式
sender 白名单、运行时会话码、64 MiB 限制、SHA-256 校验和 create_new 文件写入。

工作流已改为真正编译 release 二进制并上传便携包。macOS job 使用 macos-15-intel，
避免 macos-latest 长时间排队。Linux integration job 使用随机临时配置和隔离 HOME，
启动独立 CLI 节点执行发现、文件、文本和摘要互联测试。

## 最终 CI

- 分支：ci/localsend-easytier
- run：52079300135
- URL：https://github.com/sprains-totem/android-hdr-crop/actions/runs/52079300135
- commit：61227081a16e
- 状态：completed / success
- ci_wait_for_run 已以单次服务端等待完成
- ci_list_artifacts 已核验三份未过期真实产物

## 产物

- localsend-easytier-0.1.0-linux-x86_64.tar.gz，260449 字节
- localsend-easytier-0.1.0-macos-universal.tar.gz，389403 字节
- localsend-easytier-0.1.0-windows-x86_64.zip，176264 字节

每份 artifact 包含对应真实 release 可执行文件、README、LICENSE 和 SHA-256 文件。
Linux 为 musl 静态构建，macOS 为 universal Mach-O，Windows 为便携 exe ZIP。

## 已验证

本地 cargo fmt、musl cargo test、release build、解包 smoke test 和两节点发现/文件/
文本/SHA-256 integration test 均通过。最终 CI 的 Ubuntu、macOS-15-intel、Windows
host tests、7 个 target-check、integration 和三平台 package job 均成功。

## 未完成边界

Android APK、iOS IPA、桌面 GUI、签名、自动更新、移动权限/后台传输和真机测试尚未
实现。Android/iOS 当前只有 cargo check。LocalSend 线上帧兼容、EasyTier 控制面和
真实 LAN/虚拟网络互操作也待后续适配器阶段。CLI 明文 TCP 仅适用于回环或受保护网络。

下一阶段应建立桌面和移动壳工程，接入 LocalSend 线上发现/HTTP 端点与 EasyTier
Transport，完成模拟器、真机、签名和安全审计，再考虑断点续传与批量任务。

分支租约将在本次交接完成后释放。
