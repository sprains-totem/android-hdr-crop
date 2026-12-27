# AGENTS.md — shizuku-easytier-adb

## 必读顺序
1. `REQUIREMENTS.md`（产品边界、安全策略与最终产物）
2. `HANDOFF.md`（交付记录要求）
3. 若存在 `TASK_BRIEF.md`，严格遵守其中 `allowed_paths` 白名单

## 执行约束
- **先核后壳**：优先写好并测通纯 Python `mcp/` 和纯 Kotlin `core/`，再搭建 Android `app/` 与发布打包/CI 工作流。
- **安全底线**：默认仅允许 EasyTier 虚拟 CIDR；所有 `adb_shell` 经命令白名单/黑名单过滤；`adb_pull`/`adb_push`/`adb_screenshot` 防路径穿越；日志脱敏。
- **依赖许可**：仅使用 MIT / Apache-2.0 / BSD 等宽松许可依赖，严禁 GPL/AGPL/LGPL。
- **诚实边界**：若当前容器没有 Android SDK 或真机，不得伪造 APK 或真机连接成功截图；在 `VALIDATION.md` 中如实写明已完成项与待 CI/真机复验项。
- **受控 GitHub 工具**：如需触发构建 APK / 跑测，向 `.orchestrator/github_request.json` 写入 JSON 意图（`gate_check` / `ci_push_and_check` / `ci_status`），读取同级 `.orchestrator/ci_feedback.json` 回执。

## 会话节奏与安全补充约定
- 本工作区仅用于个人、非涉密、可公开的小项目；严禁写入或输出真实 API Key、口令、证书、隐私、雇主/客户代码或 GPL/AGPL/LGPL 依赖。
- 每个会话聚焦一个独立子任务，将助手轮次控制在 18~80 轮内（单会话硬上限 100 轮，至少 2 轮用户交互并含工具调用）。
- 接近 60~75 轮或上下文较大时，先跑完当前验证，再更新 `HANDOFF.md`（当前进度、已改文件、验证结果、下一步清单），便于续接或新开会话。
- **防隐私误拦**：禁止向终端直接打印原始 Maven `.pom`、网页源码、`git log` 默认作者邮箱或任何包含第三方邮箱/联系方式的元数据。若需核验依赖许可证，务必用 XML/JSON 解析后仅输出 `artifactId`、`version` 与 `license.name`。
