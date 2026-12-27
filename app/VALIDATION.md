# Android 客户端验证记录

## 本地结果

本轮使用缓存的 JDK 17.0.21.1、Gradle 8.10.2、Kotlin 2.0.21 与 TestNG 7.10.2。环境有 Python 3.11.2，未检测到 Android SDK 或 adb。没有下载 SDK、生成 APK 或连接真机。

| 检查 | 结果 |
| --- | --- |
| Gradle 离线执行 `:core:test` | 30 项通过，0 失败，0 跳过 |
| Gradle `:app:tasks --all` | 配置成功，已注册 `assembleDebug` 与 `testDebugUnitTest` |
| 应用纯 JVM 测试 | Kotlin 编译器直接编译 4 个测试类及对应业务源码，TestNG 运行 16 项全部通过。临时 Gradle Test 任务离线复跑同一组测试，结果一致 |
| Compose 与 Android 适配层 | 用实际 AndroidX、Compose 编译器和 Shizuku 库做 Kotlin 静态类型检查。缺少的平台与生成类型使用临时签名声明，未验证 Android 框架行为 |
| 源码和资源 | 5 个 XML 解析成功，71 个资源定义与引用全部匹配。检查了入口、Provider 访问保护、包名、版本目录和敏感字面量 |
| 依赖 | 解析调试运行时依赖图与缓存许可元数据，未发现不符合项目要求的许可。listenablefuture 1.0 从父项目继承 Apache-2.0 |
| 标准 `:app:testDebugUnitTest` | 因缺少 Android SDK 停在任务准备阶段，未执行 Android 插件管理的测试 |

## 宿主机或 CI

APK 需通过 GitHub Actions 或本地 Android Studio 构建并真机复验。在有 Android SDK 35、JDK 17 和 Gradle 8.10.2 的仓库根目录运行以下命令。

```sh
gradle :core:test :app:assembleDebug
gradle :app:testDebugUnitTest
```

构建成功后检查 `app/build/outputs/apk/debug/app-debug.apk`。真机复验应覆盖 Shizuku 未安装、未运行、拒绝、授权和 Binder 断开，外部 VPN 切换与地址越界，演示会话超时、急停、审计脱敏和剪贴板四字段。

## 功能边界

- 外部模式只检测当前 VPN 接口及白名单内的虚拟地址，无法证明 VPN 所有者或远端可达。内置模式尚未集成 EasyTier 引擎。调试构建的演示模式不会监听端口。
- Shizuku 已接入状态检查和授权回调。真实设备尚未接入能隔离底层 adbd 并校验来源、会话和命令的 `IsolatedAdbListener`。此时开启请求会被拒绝。超时、失去授权或隧道变更、急停和关闭失败通过 JVM 测试替身验证。接入后还需真机检查端口可达性、未授权来源拒绝、危险命令拦截及停止后的连接销毁。
- 复制的 JSON 是连接参数片段。仅将 ip 和 port 用于 adb_connect，在 MCP 服务端单独配置 CIDR 和只读策略。占位符不提供认证。当前审计覆盖本地操作和演示事件。
