# Stack AGY Title

个人定制版 **Antigravity 桌面端** 会话标题自动整理插件与技能，支持：

- **后台自动整理（`Stop` Hook）**：每轮对话结束后非阻塞派生后台 worker，调用你配置的 **DeepSeek / OpenAI 兼容 API**（纯 Python 标准库，无需安装 `agy` CLI），按个人 11 类 `emoji 对象｜目标` 规范维护标题。
- **对话内零成本手动改名（`set`）**：在对话中由主 Agent 直接复用上下文拟标题，调用 `ConversationService/UpdateConversation` 秒级热刷新侧边栏，不额外花 API 费。
- **历史会话批量整理（`batch`）**：支持扫描未格式化且未归档的历史会话，先预览确认、再批量写回。
- **安全与保护机制**：手动改名自动锁定防覆盖、纯确认回复（“好的/继续/ok”）免模型跳过、同项目防重名、`config.json` 以 `0600` 权限落盘且日志与命令输出全量脱敏。

## 目录结构

- `plugin/`：标准 Antigravity 插件目录（通过软链接挂到 `~/.gemini/config/plugins/stack-agy-title`）
- `install.sh`：一键创建（或切换复制）全局插件挂载
- `tests/`：纯标准库单元测试

## 快速安装

```bash
./install.sh
```

## 常用命令（通过 Skill 或终端运行）

```bash
RUN="$HOME/.gemini/config/plugins/stack-agy-title/skills/stack-agy-title/scripts/run.py"

# 1. 配置 DeepSeek（推荐用 stdin 传 key）
printf '%s' '你的API_KEY' | python3 "$RUN" configure --base-url "https://api.deepseek.com" --model "deepseek-chat" --api-key-stdin

# 2. 检查环境与测试 API 连通性
python3 "$RUN" doctor --test-api

# 3. 查看状态与模型用量
python3 "$RUN" status
python3 "$RUN" usage

# 4. 扫描历史未整理会话（仅列表 / 预览 / 应用）
python3 "$RUN" batch --list-only --limit 20
python3 "$RUN" batch --limit 20
python3 "$RUN" batch --limit 20 --apply

# 5. 锁定 / 解锁 / 暂停 / 恢复
python3 "$RUN" lock <会话UUID>
python3 "$RUN" unlock <会话UUID>
python3 "$RUN" pause
python3 "$RUN" resume
```
