---
name: easytier-wireless-adb
description: 通过 EasyTier 无线 ADB 的 MCP 工具连接已授权 Android 设备，执行只读巡检、排障、截图和需人工确认的 APK 安装或单文件传输。
---

# EasyTier 无线 ADB

## 连接与只读巡检

1. 确认设备归用户授权、两端已加入预期的 EasyTier 网络、设备已授权 ADB 且仅通过受控入口开放端口。让操作者在设备端核对虚拟 IPv4 和端口。不得扫描网段或尝试公网地址。
2. 从项目或解压目录用 Python 3.10+ 启动 stdio 服务，默认使用 `python3 -m mcp --readonly`。真实连接需要本机 `adb`。`--mock` 仅用于演练，结果须标注模拟。
3. 调用 `health_check` 核对 `mock`、`adb_available`、`readonly`、`cidrs` 和文件限额。只连接已配置虚拟 CIDR 内的可用 IPv4 主机。传给 `adb_connect` 的 `ip` 用规范点分十进制，`port` 为 1024 至 65535 的整数，默认 5555。
4. 用 `adb_devices` 和 `easytier_status` 复核选中目标与 `adb_connected`。后者只检查 ADB 状态，无法证明隧道身份。目标不符或隧道中断时停止操作。
5. 每次 `adb_shell` 的 `command` 只传一条诊断命令，例如 `dumpsys battery`、`wm size` 或 `logcat -d -t 50`。省略 `adb shell` 前缀，禁止拼接、重定向和包装器。只汇报必要的脱敏结果，标明输出是否截断。按需且经授权调用 `adb_screenshot`，`path` 使用输出目录下未占用的相对 PNG 路径。

## 受控操作

`install`、`push` 和 `pull` 都需要人工二次确认。仅在用户明确要求写操作时，由操作者启用 `--allow-write` 并重新核对连接。逐次展示目标、操作、文件来源、去向和影响。用户同意后才向专用工具传 `confirmed: true`，由操作者在服务端控制终端核对提示并手动输入 `YES`。无终端、拒绝或参数变化时停止。禁止代答、借用上次确认或改走 shell。

| 工具 | 参数与方向 |
| --- | --- |
| `adb_install_apk` | `path` 指向输入目录内用户认可的调试 APK |
| `adb_push` | 输入目录内的 `local_path` 到设备上新的 `remote_path` |
| `adb_pull` | 设备上的单个普通文件 `remote_path` 到输出目录内新的 `local_path` |

本地路径相对配置的根目录，默认分别为 `adb-input` 和 `adb-output`。远端只允许 `/sdcard/`、`/storage/emulated/0/` 或 `/data/local/tmp/` 下的文件。拒绝 `..`、符号链接、覆盖和超限文件。截图与传输需要支持安全目录访问的 POSIX 宿主机。

## 排障与收尾

- `adb_available` 为假时检查平台工具与服务进程的 PATH。`deny.cidr` 时核对虚拟地址、路由和配置，禁止放宽白名单绕过拒绝。
- `device.not_connected` 时检查设备端授权、监听端口与隧道。`device.disconnect_first` 时先用 `adb_disconnect` 释放旧目标。`deny.read_only` 或 `deny.confirmation` 时停止并告知操作者，禁止自动重试。
- 正常结束时调用 `adb_disconnect`，用 `easytier_status` 确认目标已清空，关闭临时写权限。断开会话不会关闭设备监听。
- 如发现异常连接或误操作，立即停止调用，优先让操作者在设备端执行一键急停。若该功能不可用，手动关闭无线 ADB 并隔离隧道。随后断开会话，核实端口已关闭并检查脱敏审计记录。
