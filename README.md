<!-- stack-readme:masthead -->
<div align="center">

<h1>stack-agy-title</h1>

<p><strong>把 Antigravity 桌面端会话标题整理成「emoji 对象｜目标」结构；支持对话内零成本手动/批量整理，也可接入自带的 DeepSeek 或 OpenAI 兼容 API 在后台自动更新。</strong></p>

<p><a href="#quick-start"><strong>快速开始</strong></a> &nbsp;·&nbsp; <a href="plugin/skills/stack-agy-title/SKILL.md"><strong>技能说明与工作流</strong></a></p>

<!-- stack-readme:metadata -->
<p>
  <a href="LICENSE"><img src="https://img.shields.io/badge/%E8%AE%B8%E5%8F%AF%E8%AF%81-MIT-eab308?style=flat-square" alt="许可证 · MIT"></a>
  <img src="https://img.shields.io/badge/Python-3.9%2B-3776ab?style=flat-square" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/%E7%89%88%E6%9C%AC-0.2.0-16a34a?style=flat-square" alt="版本 · 0.2.0">
</p>

</div>
<!-- stack-readme:masthead:end -->

<!-- stack-readme:hero:start -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/stack-readme/hero-dark.svg">
    <img width="960" src="assets/stack-readme/hero.svg" alt="将 Antigravity 杂乱会话标题整理为「emoji 对象｜目标」结构的前后对比示意图">
  </picture>
</p>
<!-- stack-readme:hero:end -->

## 使用示例

对比 Antigravity 默认标题与整理后的效果：

| 整理前（默认或未格式化标题） | 整理后（`emoji 对象｜目标`） | 适用模式 |
| --- | --- | --- |
| `Fix login verification expiry` | `💻 登录模块｜验证码过期排查` | 后台自动 / `set` |
| `Local proxy setup` | `⚙️ 本地代理｜端口与证书配置` | 后台自动 / `set` |
| `Untitled / messy history threads` | `🗂️ 历史会话｜标题批量整理` | `batch --list-only` + `set` |

11 类固定分类与 emoji（单行简体中文，保留英文产品/工具/模型名，上限 60 字符）：

| emoji | 类别 | 适用场景 |
| :---: | --- | --- |
| 🏗️ | 架构 | 系统架构、模块边界、技术选型、接口契约与方案设计 |
| 🧪 | 预研 | PoC 验证、技术可行性探索、实验测试与原型验证 |
| 💻 | 开发 | 功能开发、缺陷排查修复、重构、插件 / Skill / 脚本实现 |
| 📚 | 学习 | 原理学习、源码研读、概念理解与新工具上手 |
| 📊 | 汇报 | 汇报材料、PPT、绩效整理、方案宣讲与复盘总结 |
| 🔍 | 调研 | 模型/工具/竞品对比、资料检索分析与评估决策 |
| 📝 | 文档 | README、操作手册、规范文档、接口说明与技术写作 |
| ⚙️ | 环境配置 | 安装部署、代理、证书、账号权限、CLI/插件运行环境配置 |
| 🗂️ | 知识整理 | 知识库沉淀、笔记归档、方法论提炼与历史会话整理 |
| 🎨 | 设计原型 | UI/UX 页面设计、交互原型、视觉样式与架构图绘制 |
| 💬 | 讨论 | 有明确对象但暂不属于以上 10 类的一般讨论与思路对齐 |

- **未配置外部 API Key**：对话内仍可零成本使用手动改名（`set`）与历史扫描（`batch --list-only`），后台 `Stop` Hook 直接跳过不派生进程。
- **已配置外部 API Key**：每轮对话结束触发后台 `Stop` Hook，自动判断是否需要更新并保留手动改名锁定。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/readme/workflow-dark.svg">
    <img width="960" src="assets/readme/workflow.svg" alt="stack-agy-title 工作流程：对话内 Skill 与后台 Stop Hook 两条入口经规范化与保护层后，通过 ConversationService 热刷新或 pbtxt 原子写入更新标题">
  </picture>
</p>

<a name="quick-start"></a>

## 快速开始

### 让 Agent 安装（推荐）

把下面这段话发给你的 Agent。

```text
请帮我安装这个项目到 Antigravity：stack-agy-title。
https://github.com/hzaeonai/stack-agy-title
先核对安装说明和我当前的环境，保留已有配置。安装后验证是否可用，告诉我在哪里打开或怎么调用。
```

### 手动安装与使用

运行前置条件：**Python 3.9+** 与 **Antigravity 桌面端**；无需安装 `agy` CLI 或任何第三方 Python 包。

1. 克隆或打开本仓库目录，执行安装脚本（将 `plugin/` 软链接到 `~/.gemini/config/plugins/stack-agy-title` 并运行自检）：

```bash
./install.sh
```

看到 `hooks_file_exists: true` 且 `prompt_file_exists: true` 即表示挂载成功；同时可在 Antigravity 的 Plugins 面板中看到 `stack-agy-title`。

2. 在 Antigravity 对话中发送第一条请求（**无需配置外部 API Key**）：

```text
帮我整理当前对话标题
```

当返回 `"status": "renamed"` 且 `"write_backend": "conversation_service"` 时，侧边栏会立即热刷新为规范标题。你也可以发送 `扫描并预览需要整理的历史对话标题` 批量整理旧会话。

3. **可选：开启后台 `Stop` Hook 自动整理或打开可视化设置面板**（传入你的 DeepSeek 或 OpenAI 兼容接口信息，推荐用 stdin 传密钥以避免命令行历史留痕）：

```bash
RUN="$HOME/.gemini/config/plugins/stack-agy-title/skills/stack-agy-title/scripts/run.py"
printf '%s' '你的API_KEY' | python3 "$RUN" configure --base-url "https://api.deepseek.com" --model "deepseek-chat" --api-key-stdin
python3 "$RUN" doctor --test-api
```

或者在 Antigravity 左侧边栏 / 辅助面板 `+` 菜单点击 **标题设置**（或在对话中说「打开 stack-agy-title 标题设置面板切换模型」），即可可视化新增多模型预设、一键切换模型与测试 API 连通性（首次启用 MCP App 时需重载插件或重启一次 Antigravity）。

从左栏打开标题设置后，用 Antigravity 左上角的后退箭头回到刚才的对话。

`doctor --test-api` 返回 `"ok": true` 后，新对话每轮结束都会在后台非阻塞触发更新；未注入本地服务变量的后台 Hook 会原子写入 `~/.gemini/antigravity/annotations/<id>.pbtxt`（桌面端重载或刷新会话后同步），对话内执行 `set` / `rename --apply` 则即时热刷新。

**你会得到** · 在 Antigravity 插件列表启用 stack-agy-title 后，可通过 MCP App 设置面板一键切换多模型预设，对话内改名可即时热刷新侧边栏；配置外部 API Key 后，每轮对话结束后台自动维护标题且不覆写手动标题。

## 亮点

- 11 类个人 emoji 规范：覆盖架构、预研、开发、学习、汇报、调研、文档、环境配置、知识整理、设计原型与讨论，自动规范化 emoji 变体并过滤路径与密钥前缀。
- 可视化设置面板与多模型预设：纯 Python 标准库 stdio MCP Server + 单文件 MCP App UI（零第三方运行时依赖，约 22 MB 内存占用），支持 `thinking_mode` 思考开关提速与 HTTP 400 自动回退；API Key 仅由 App-Only 工具保存于本机 0600 文件，不经过对话模型。
- 未配置外部 API 也可使用：对话内主 Agent 拟标题并调用 set 热刷新侧边栏，或用 batch --list-only 扫描历史会话后逐条写回，Stop Hook 零开销静默跳过。
- 自带 DeepSeek / OpenAI 兼容 API 后台自动整理：纯 Python 标准库直连 /chat/completions，不依赖 agy CLI，支持 response\_format 回退与瞬时错误自动重试。
- 防误改与并发保护：手动改名后自动锁定会话，跳过纯确认回复与同轮重复触发，内置文件锁、并发槽位与同项目防重名检测。
- 密钥隔离与用量账本：config.json 以 0600 权限保存在运行数据目录（独立于仓库），命令输出与日志全量脱敏，按天统计 token 用量。

## 常用命令

**1. 挂载插件并运行自检**

```sh
./install.sh
```

**2. 查看插件与当前会话自检状态**

```sh
python3 plugin/skills/stack-agy-title/scripts/run.py doctor
```

**3. 查看脱敏配置与最近 10 条事件**

```sh
python3 plugin/skills/stack-agy-title/scripts/run.py status
```

**4. 查看最近 30 天外部模型 token 用量**

```sh
python3 plugin/skills/stack-agy-title/scripts/run.py usage --days 30
```

**5. 扫描未格式化的历史会话（零外部 API 费）**

```sh
python3 plugin/skills/stack-agy-title/scripts/run.py batch --list-only --limit 20
```

**6. 查看或切换多模型预设**

```sh
python3 plugin/skills/stack-agy-title/scripts/run.py profiles list
python3 plugin/skills/stack-agy-title/scripts/run.py profiles use <预设ID>
```

**7. 运行全部单元测试**

```sh
python3 -m unittest discover -s tests -v
```

## 使用指南

[技能说明与工作流](plugin/skills/stack-agy-title/SKILL.md) · [命名提示词与分类细则](plugin/prompts/naming.md) · [插件清单](plugin/plugin.json) · [MCP 服务配置](plugin/mcp_config.json) · [Stop Hook 配置](plugin/hooks.json) · [单元测试套件](tests/test_stack_agy_title.py)

<a name="license"></a>

## 许可证

[MIT](LICENSE)
