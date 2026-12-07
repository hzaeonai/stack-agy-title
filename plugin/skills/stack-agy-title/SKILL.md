---
name: stack-agy-title
description: >-
  个人定制版 Antigravity 对话标题管理与自动整理技能。支持：
  (1) 对话内零成本即时改名（主 Agent 拟定标题后热刷新侧边栏）；
  (2) 历史对话批量扫描与整理（先预览确认再写回）；
  (3) 配置和排查 DeepSeek / OpenAI 兼容后台 Stop Hook 自动命名、锁定/解锁、暂停/恢复与用量统计。
  当用户说"整理标题"、"给当前会话改名"、"批量整理历史对话"、"配置 DeepSeek 标题 API"或排查 stack-agy-title 状态时使用。
---

# Stack AGY Title

管理 Antigravity 个人化会话标题，统一采用「`emoji 对象｜目标`」结构，并支持后台 `Stop` Hook 自动整理与对话内零成本手动/批量整理。

## 入口脚本

统一通过本 Skill 内的 `scripts/run.py` 执行（下文 `<RUN>` 表示该 `scripts/run.py` 的绝对路径，位于插件的 `skills/stack-agy-title/scripts/run.py`）。

默认会话 ID 自动读取 `$ANTIGRAVITY_CONVERSATION_ID`；仅在需要操作其他会话时传入明确 UUID。

---

## 一、标题格式与 11 类 emoji 规范

- **格式**：`emoji 对象｜目标`
  - 开头为以下 11 个分类 emoji 之一 + **1 个半角空格**；
  - 中间恰好 **1 个全角竖线「｜」**，两侧不能为空且无空格（禁用半角 `|`）；
  - 单行简体中文（产品名、工具名、仓库名、模型名、代码标识符保留英文），最长 60 个 Unicode 字符；
  - 禁止出现路径（`/Users/`、`C:\`）、URL（`http://`/`https://`）、邮箱（`@`）、密钥（`sk-`）、反引号或多余 emoji。
- **11 类分类**：
  - `🏗️` 架构：系统架构、模块边界、技术选型、接口契约与方案设计
  - `🧪` 预研：技术预研、PoC 验证、可行性探索与实验验证
  - `💻` 开发：功能开发、Bug 排查修复、重构、插件 / Skill / 脚本实现
  - `📚` 学习：原理学习、源码研读、概念理解与工具上手
  - `📊` 汇报：汇报材料、PPT、绩效整理、方案宣讲与复盘总结
  - `🔍` 调研：模型/工具/竞品对比、资料检索分析与评估决策
  - `📝` 文档：README、规范文档、接口说明、操作手册与文章写作
  - `⚙️` 环境配置：安装部署、插件/CLI/代理/账号/权限与本地运行环境配置
  - `🗂️` 知识整理：知识库沉淀、笔记归档、方法论提炼与历史会话整理
  - `🎨` 设计原型：UI/UX 页面设计、交互原型、视觉样式与架构图绘制
  - `💬` 讨论：有明确对象但不属于以上 10 类的一般讨论与思路对齐

---

## 二、常用工作流

### 1. 当前会话零成本改名（推荐在对话中直接使用）
用户说“给当前会话改名 / 整理标题”时，**无需再花外部 API 费用**：
1. 主 Agent 直接根据当前对话主线拟定符合规范的标题（过程性动作如“测试、提交、继续”不作主题；已有准确合规标题时优先保留）。
2. 调用脚本直接写入并热刷新侧边栏：
   ```bash
   python3 <RUN> set --title "💻 stack-agy-title｜自动标题插件开发"
   ```
   - 如用户希望顺便锁定（防止后台 Hook 以后再改），追加 `--lock`。
   - 若会话已被锁定且用户明确要求强制改名，追加 `--force`。
3. 核对输出中的 `"status": "renamed"` 与 `"write_backend": "conversation_service"` 后，简明回复：`已更新为：〈标题〉`。

### 2. 历史会话批量整理（先预览、后确认、再写回）
1. **零 API 费预览扫描**（列出未格式化、未归档、未锁定的历史会话及首末轮摘要）：
   ```bash
   python3 <RUN> batch --list-only --limit 20
   ```
   或使用配置的 DeepSeek API 生成候选预览（不写入）：
   ```bash
   python3 <RUN> batch --limit 20
   ```
2. 把「原标题 → 建议新标题」清单展示给用户确认（可让用户剔除或调整单条）。
3. 用户确认后，逐条用 `set <UUID> --title "..."`（主 Agent 拟定时，零费用）或 `batch --apply --limit 20`（使用外部 API 时）写回并热刷新。

### 3. 可视化设置面板与多模型预设（MCP App + Profiles）
- **在 Antigravity 客户端直接切换模型**：
  - 点击左侧边栏「**标题设置**」或右侧辅助面板 `+` 菜单打开设置面板，或让助手调用 MCP 工具 `open_title_settings`。
  - 支持多模型预设一键切换、新增/编辑预设（支持 `thinking_mode` 思考开关，推荐标题生成设为 `off` 以提速省 Token，兼容不支持该参数的网关自动回退）、一键连通性测试、全局后台自动命名开关以及最近记录与用量查看；面板中的 API Key 通过 `visibility: ["app"]` 工具直接读写本机 `0600` 文件，不经过对话模型。
- **CLI 管理多模型预设**：
  ```bash
  python3 <RUN> profiles list
  printf '%s' "$KEY" | python3 <RUN> profiles save official --name "DeepSeek 官方" --base-url "https://api.deepseek.com" --model "deepseek-chat" --thinking-mode off --api-key-stdin --activate
  python3 <RUN> profiles use official
  python3 <RUN> profiles delete official
  ```

### 4. DeepSeek / OpenAI 兼容后台 Hook 管理
- **配置当前预设的 `base_url` 与 `api_key`**（写入 `0600` 权限 `config.json`，输出自动脱敏；推荐通过 stdin 传入密钥避免命令行历史记录）：
  ```bash
  printf '%s' "$KEY" | python3 <RUN> configure --base-url "https://api.deepseek.com" --model "deepseek-chat" --api-key-stdin
  ```
- **环境检查与 API 连通性测试**：
  ```bash
  python3 <RUN> doctor --test-api
  ```
- **查看配置、跟踪数量与最近 10 条事件**：
  ```bash
  python3 <RUN> status
  ```
- **查看外部模型调用次数与 token 用量**：
  ```bash
  python3 <RUN> usage --days 30
  ```
- **锁定 / 解锁当前会话标题**：
  ```bash
  python3 <RUN> lock
  python3 <RUN> unlock
  ```
- **暂停 / 恢复后台自动命名**：
  ```bash
  python3 <RUN> pause
  python3 <RUN> resume
  ```
- **用外部模型强制预览 / 应用当前会话标题**：
  ```bash
  python3 <RUN> rename
  python3 <RUN> rename --apply
  ```

---

## 三、未配置外部 LLM API 时的行为（重要）

即使安装用户**没有配置**外部 LLM（`api_key` 为空且无环境变量）：

- **仍然可以正常使用的功能（零额外 API 费用）**：
  - **对话内手动改名**：主 Agent 直接按规范拟定标题，调用 `set --title "..."` 写入并热刷新侧边栏；**绝不能**因为 `api_key_configured` 为 `false` 而拒绝用户手动改名请求。
  - **历史会话批量整理**：调用 `batch --list-only` 扫描未格式化会话摘要，由主 Agent 逐条拟定标题预览，用户确认后逐条用 `set <UUID> --title "..."` 写回。
  - **本地管理与检查**：`lock`、`unlock`、`status`、`doctor`（不带 `--test-api`）均正常运行。
- **不生效的功能**：
  - **后台 `Stop` Hook 自动命名**：静默直接跳过（不派生后台子进程、不报错、不卡顿）。
  - **显式调用外部模型的命令**（`rename`、不带 `--list-only` 的 `batch`、`doctor --test-api`）：返回明确提示，引导先配置 `base_url` 与 `api_key`。

