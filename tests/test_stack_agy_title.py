"""stack-agy-title 单元测试（纯标准库，不发起真实外网请求，不改动真实用户数据）。"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error

REPO_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = REPO_ROOT / "plugin"
SCRIPTS = PLUGIN_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import agy_backend
import config_store
import llm_client
import mcp_server
import rules
import stack_agy_title
import usage_ledger


class FakeBackend:
    def __init__(self, convs: dict[str, dict]):
        self.convs = {cid: json.loads(json.dumps(c)) for cid, c in convs.items()}
        self.renamed: list[tuple[str, str]] = []

    def read(self, conversation_id: str, **kwargs) -> dict:
        if conversation_id not in self.convs:
            raise agy_backend.BackendError(f"missing {conversation_id}")
        return json.loads(json.dumps(self.convs[conversation_id]))

    def list_conversations(self, project_id: str = "", *, limit: int = 50, include_archived: bool = False) -> list[dict]:
        out = []
        for cid, conv in self.convs.items():
            if project_id and conv.get("project_id") != project_id:
                continue
            if conv.get("archived") and not include_archived:
                continue
            out.append({
                "id": cid,
                "title": conv.get("name") or "",
                "summary": conv.get("summary") or "",
                "project_id": conv.get("project_id") or "",
                "archived": bool(conv.get("archived", False)),
                "pinned": bool(conv.get("pinned", False)),
                "is_subagent": bool(conv.get("is_subagent", False)),
            })
            if len(out) >= limit:
                break
        return out

    def list_titles(self, project_id: str = "", *, exclude_id: str = "") -> set[str]:
        return {
            c.get("name") or ""
            for cid, c in self.convs.items()
            if cid != exclude_id
            and (not project_id or c.get("project_id") == project_id)
            and not c.get("archived")
            and (c.get("name") or "")
        }

    def rename(self, conversation_id: str, title: str, *, allow_pbtxt_fallback: bool = True) -> str:
        self.convs[conversation_id]["name"] = title
        self.renamed.append((conversation_id, title))
        return "conversation_service"


class StackAgyTitleTests(unittest.TestCase):
    def test_all_11_categories_and_variation_selector_normalization(self):
        for emoji, label in rules.DEFAULT_CATEGORIES:
            cand = rules.validate_candidate(
                {"action": "rename", "title": f"{emoji} {label}模块｜验证规范", "reason": "ok"},
                "",
            )
            self.assertEqual(cand["title"], f"{emoji} {label}模块｜验证规范")

        # 省略 U+FE0F 时应自动规范化，不误杀
        for stripped, canonical in (("🏗", "🏗️"), ("⚙", "⚙️"), ("🗂", "🗂️")):
            res = rules.validate_candidate(
                {"action": "rename", "title": f"{stripped} 系统｜自动规范化", "reason": "ok"},
                "",
            )
            self.assertEqual(res["title"], f"{canonical} 系统｜自动规范化")

    def test_validate_candidate_rejections(self):
        too_long = "💻 " + ("测" * 28) + "｜" + ("长" * 30)
        self.assertGreater(len(too_long), 60)
        for bad in (
            "💻 缺少竖线",
            "💻 半角|分隔",
            "🔥 不允许的图标｜测试",
            "💻 对象｜目标 🚀",
            "💻 路径｜/Users/test",
            "💻 Windows｜C:\\work",
            "💻 链接｜https://example.com",
            "💻 密钥｜sk-123456",
            "💻 密钥｜apikey-1234",
            "💻 密钥｜Bearer abc",
            "💻 密钥｜ghp_xxxx",
            "💻 边缘空格 ｜目标",
            too_long,
        ):
            with self.assertRaises(ValueError, msg=bad):
                rules.validate_candidate({"action": "rename", "title": bad, "reason": "bad"}, "")

    def test_build_chat_completions_url(self):
        self.assertEqual(
            llm_client.build_chat_completions_url("https://api.deepseek.com"),
            "https://api.deepseek.com/chat/completions",
        )
        self.assertEqual(
            llm_client.build_chat_completions_url("https://api.deepseek.com/"),
            "https://api.deepseek.com/chat/completions",
        )
        self.assertEqual(
            llm_client.build_chat_completions_url("https://api.deepseek.com/v1"),
            "https://api.deepseek.com/v1/chat/completions",
        )
        self.assertEqual(
            llm_client.build_chat_completions_url("https://proxy.example.com/v1/chat/completions"),
            "https://proxy.example.com/v1/chat/completions",
        )

    def test_mocked_llm_response_400_fallback_and_usage_ledger(self):
        calls = []

        def fake_post(url, api_key, payload, *, timeout, use_env_proxy):
            calls.append(json.loads(json.dumps(payload)))
            if len(calls) == 1:
                raise urllib.error.HTTPError(
                    url, 400, "Bad Request", {},
                    io.BytesIO(b'{"error":{"message":"response_format is not supported"}}'),
                )
            return {
                "choices": [
                    {
                        "message": {
                            "content": '```json\n{"action":"rename","title":"💻 DeepSeek 客户端｜接入自动命名","reason":"明确目标"}\n```'
                        }
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 30,
                    "total_tokens": 150,
                    "prompt_cache_hit_tokens": 40,
                },
            }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = {
                **stack_agy_title.DEFAULTS,
                "base_url": "https://api.deepseek.com/v1",
                "api_key": "sk-test-secret-key",
            }
            ctx = {
                "current_title": "New Chat",
                "project_hint": "",
                "original_goal": "接入 DeepSeek 自动命名",
                "recent_turns": [{"id": "0", "messages": [{"role": "user", "text": "接入 DeepSeek 自动命名"}]}],
            }
            with mock.patch.object(llm_client, "_post_json", side_effect=fake_post):
                cand, usage = llm_client.generate_title(root, "11111111-2222-4333-8444-555555555555", cfg, ctx, PLUGIN_ROOT)
            self.assertEqual(len(calls), 2)
            self.assertIn("response_format", calls[0])
            self.assertNotIn("response_format", calls[1])
            self.assertEqual(cand["title"], "💻 DeepSeek 客户端｜接入自动命名")
            self.assertEqual(usage["total_tokens"], 150)
            self.assertEqual(usage["cache_read_tokens"], 40)

            report = usage_ledger.usage_report(root)
            self.assertEqual(report["totals"]["completed"], 1)
            self.assertEqual(report["totals"]["total_tokens"], 150)

    def test_configure_0600_and_redaction(self):
        run_py = PLUGIN_ROOT / "skills" / "stack-agy-title" / "scripts" / "run.py"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {**os.environ, "STACK_AGY_TITLE_DATA": str(root)}
            proc = subprocess.run(
                [
                    sys.executable, str(run_py), "configure",
                    "--base-url", "https://api.deepseek.com/",
                    "--model", "deepseek-chat",
                    "--api-key-stdin",
                ],
                input="sk-very-secret-123456\n",
                capture_output=True, text=True, encoding="utf-8", env=env, check=True,
            )
            out = json.loads(proc.stdout)
            self.assertNotIn("sk-very-secret-123456", proc.stdout)
            self.assertTrue(out["api_key_configured"])
            self.assertEqual(out["api_key_source"], "config")
            self.assertEqual(out["api_key_masked"], "sk-***3456")
            self.assertEqual(out["base_url"], "https://api.deepseek.com")

            cfg_file = root / "config.json"
            self.assertEqual(stat.S_IMODE(cfg_file.stat().st_mode), 0o600)

            status_proc = subprocess.run(
                [sys.executable, str(run_py), "status"],
                capture_output=True, text=True, encoding="utf-8", env=env, check=True,
            )
            self.assertNotIn("sk-very-secret-123456", status_proc.stdout)

            doctor_proc = subprocess.run(
                [sys.executable, str(run_py), "doctor"],
                capture_output=True, text=True, encoding="utf-8", env=env, check=True,
            )
            self.assertNotIn("sk-very-secret-123456", doctor_proc.stdout)

    def test_manual_set_updates_baseline_and_supports_lock(self):
        cid = "11111111-2222-4333-8444-555555555555"
        conv = {
            "id": cid,
            "name": "Untidy English Title",
            "archived": False,
            "is_subagent": False,
            "project_id": "proj-1",
            "cwd": "/Users/example/work",
            "read_backend": "conversation_service",
            "turns": [{"id": "0", "raw_user_text": "整理架构设计", "messages": [{"role": "user", "text": "整理架构设计"}]}],
        }
        backend = FakeBackend({cid: conv})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = stack_agy_title.load_config(root)
            res = stack_agy_title.set_manual_title(
                backend, cid, "🏗 网关系统｜架构边界梳理", root, cfg, lock=True,
            )
            self.assertEqual(res["status"], "renamed")
            self.assertEqual(res["title"], "🏗️ 网关系统｜架构边界梳理")
            self.assertTrue(res["locked"])
            self.assertEqual(backend.convs[cid]["name"], "🏗️ 网关系统｜架构边界梳理")

            # 已锁定时再次 set 不带 --force 应保持 locked
            res2 = stack_agy_title.set_manual_title(
                backend, cid, "💻 网关系统｜修改标题", root, cfg,
            )
            self.assertEqual(res2["status"], "locked")

    def test_batch_list_only_and_apply_filters(self):
        c_unformatted = "11111111-2222-4333-8444-555555555501"
        c_formatted = "11111111-2222-4333-8444-555555555502"
        c_locked = "11111111-2222-4333-8444-555555555503"
        c_archived = "11111111-2222-4333-8444-555555555504"
        c_subagent = "11111111-2222-4333-8444-555555555505"
        convs = {
            c_unformatted: {
                "id": c_unformatted, "name": "Fix login bug", "summary": "Fix login",
                "archived": False, "is_subagent": False, "project_id": "p1",
                "turns": [{"id": "0", "raw_user_text": "排查登录验证码过期问题", "messages": [{"role": "user", "text": "排查登录验证码过期问题"}]}],
            },
            c_formatted: {
                "id": c_formatted, "name": "💻 支付模块｜单元测试", "summary": "",
                "archived": False, "is_subagent": False, "project_id": "p1",
                "turns": [{"id": "0", "raw_user_text": "补充支付单测", "messages": [{"role": "user", "text": "补充支付单测"}]}],
            },
            c_locked: {
                "id": c_locked, "name": "Old manual title", "summary": "",
                "archived": False, "is_subagent": False, "project_id": "p1",
                "turns": [{"id": "0", "raw_user_text": "随便聊聊", "messages": [{"role": "user", "text": "随便聊聊"}]}],
            },
            c_archived: {
                "id": c_archived, "name": "Archived", "archived": True, "is_subagent": False, "project_id": "p1",
                "turns": [{"id": "0", "raw_user_text": "旧需求", "messages": [{"role": "user", "text": "旧需求"}]}],
            },
            c_subagent: {
                "id": c_subagent, "name": "Subagent", "archived": False, "is_subagent": True, "project_id": "p1",
                "turns": [{"id": "0", "raw_user_text": "子任务", "messages": [{"role": "user", "text": "子任务"}]}],
            },
        }
        backend = FakeBackend(convs)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stack_agy_title.atomic_json(stack_agy_title.state_path(root, c_locked), {"locked": True})
            cfg = stack_agy_title.load_config(root)

            listed = stack_agy_title.run_batch(backend, root, cfg, filter_mode="unformatted", list_only=True)
            self.assertEqual(listed["mode"], "list_only")
            self.assertEqual(listed["count"], 1)
            self.assertEqual(listed["items"][0]["conversation_id"], c_unformatted)
            self.assertEqual(listed["skipped"]["formatted"], 1)
            self.assertEqual(listed["skipped"]["locked"], 1)
            self.assertEqual(listed["skipped"]["subagent"], 1)
            self.assertNotIn(c_archived, [x["conversation_id"] for x in listed["items"]])

            with mock.patch.object(
                stack_agy_title,
                "limited_title",
                return_value=({"action": "rename", "title": "💻 登录模块｜验证码过期排查", "reason": "明确目标"}, {"total_tokens": 50}),
            ):
                applied = stack_agy_title.run_batch(backend, root, cfg, filter_mode="unformatted", apply=True)
            self.assertEqual(applied["count"], 1)
            self.assertEqual(applied["items"][0]["status"], "renamed")
            self.assertEqual(backend.convs[c_unformatted]["name"], "💻 登录模块｜验证码过期排查")

    def test_manual_protection_confirmation_skip_same_turn_and_stale_result(self):
        cid = "22222222-3333-4444-8555-666666666666"
        conv = {
            "id": cid,
            "name": "Initial",
            "archived": False,
            "is_subagent": False,
            "project_id": "p1",
            "cwd": "/Users/example/Desktop",
            "read_backend": "pbtxt_fallback",
            "turns": [
                {"id": "0", "raw_user_text": "整理本地代理配置笔记", "has_attachments": False,
                 "messages": [{"role": "user", "text": "整理本地代理配置笔记"}, {"role": "assistant", "text": "初稿"}]},
            ],
        }
        backend = FakeBackend({cid: conv})
        calls = []

        def fake_gen(ctx):
            calls.append(ctx)
            return {"action": "rename", "title": "⚙️ 本地代理｜端口与证书配置", "reason": "配置环境"}, {}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = stack_agy_title.load_config(root)

            r1 = stack_agy_title.process_conversation(backend, fake_gen, cid, root, cfg, apply=True)
            self.assertEqual(r1["status"], "renamed")
            self.assertEqual(len(calls), 1)

            # 同用户轮次刷新回复应跳过
            backend.convs[cid]["turns"][0]["messages"][1]["text"] = "补充完成"
            r_same = stack_agy_title.process_conversation(backend, fake_gen, cid, root, cfg, apply=True, from_hook=True)
            self.assertEqual(r_same["status"], "unchanged")
            self.assertEqual(r_same["skip_reason"], "same_user_turn")
            self.assertEqual(len(calls), 1)

            # 纯确认跳过
            backend.convs[cid]["turns"].append(
                {"id": "2", "raw_user_text": "好的！", "has_attachments": False, "messages": [{"role": "user", "text": "好的！"}]}
            )
            r_conf = stack_agy_title.process_conversation(backend, fake_gen, cid, root, cfg, apply=True)
            self.assertEqual(r_conf["status"], "kept")
            self.assertEqual(r_conf["skip_reason"], "confirmation_only")
            self.assertEqual(len(calls), 1)

            # 手动改名自动锁定
            backend.convs[cid]["name"] = "手工固定名称"
            backend.convs[cid]["turns"].append(
                {"id": "4", "raw_user_text": "顺便看下知识库分类", "has_attachments": False, "messages": [{"role": "user", "text": "顺便看下知识库分类"}]}
            )
            r_manual = stack_agy_title.process_conversation(backend, fake_gen, cid, root, cfg, apply=True)
            self.assertEqual(r_manual["status"], "manual_title")
            r_locked = stack_agy_title.process_conversation(backend, fake_gen, cid, root, cfg, apply=True)
            self.assertEqual(r_locked["status"], "locked")

        # 模型执行期间会话变化触发 stale_result
        cid2 = "33333333-4444-4555-8666-777777777777"
        backend2 = FakeBackend({
            cid2: {
                "id": cid2, "name": "Old", "archived": False, "is_subagent": False, "project_id": "p1",
                "turns": [{"id": "0", "raw_user_text": "做个 PoC 验证", "messages": [{"role": "user", "text": "做个 PoC 验证"}]}],
            }
        })

        def mutating_gen(ctx):
            backend2.convs[cid2]["turns"].append(
                {"id": "1", "raw_user_text": "新加需求", "messages": [{"role": "user", "text": "新加需求"}]}
            )
            return {"action": "rename", "title": "🧪 协议验证｜PoC 原型测试", "reason": "预研"}, {}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = stack_agy_title.load_config(root)
            r_stale = stack_agy_title.process_conversation(backend2, mutating_gen, cid2, root, cfg, apply=True)
            self.assertEqual(r_stale["status"], "stale_result")
            self.assertEqual(backend2.convs[cid2]["name"], "Old")

    def test_worker_skips_gracefully_when_api_key_missing(self):
        cid = "44444444-5555-4666-8777-888888888888"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {
                **os.environ,
                "STACK_AGY_TITLE_DATA": str(root),
                "STACK_AGY_TITLE_API_KEY": "",
                "DEEPSEEK_API_KEY": "",
            }
            payload = json.dumps({"conversationId": cid})
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "stack_agy_title.py"), "worker", "--payload-json", payload],
                capture_output=True, text=True, encoding="utf-8", env=env, check=True,
            )
            self.assertEqual(proc.returncode, 0)
            log_file = root / "logs" / f"{cid}.jsonl"
            self.assertTrue(log_file.is_file())
            self.assertIn("unconfigured_api_key", log_file.read_text(encoding="utf-8"))

    def test_pbtxt_parse_replace_and_hooks_json(self):
        orig = 'title:"Old \\"Title\\"" pinned:true'
        parsed = agy_backend.parse_pbtxt_annotation(orig)
        self.assertEqual(parsed["title"], 'Old "Title"')
        self.assertTrue(parsed["pinned"])
        updated = agy_backend.replace_pbtxt_title(orig, "🗂️ 笔记系统｜归档整理")
        self.assertIn('title:"🗂️ 笔记系统｜归档整理"', updated)
        self.assertIn("pinned:true", updated)

        hooks_data = json.loads((PLUGIN_ROOT / "hooks.json").read_text(encoding="utf-8"))
        cmd = hooks_data["stack-agy-title"]["Stop"][0]["command"]
        self.assertIn("./scripts/stack_agy_title.py hook", cmd)

    def test_transient_non_json_and_502_auto_retry(self):
        cfg = {
            **stack_agy_title.DEFAULTS,
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-test-retry",
        }
        msgs = [{"role": "user", "content": "test"}]

        # 第 1 次返回非 JSON，第 2 次自动重试成功
        responses = [
            {"choices": [{"message": {"content": "这里不是合法JSON"}}]},
            {"choices": [{"message": {"content": '{"action":"keep","title":"","reason":"ok"}'}}], "usage": {"total_tokens": 12}},
        ]
        with mock.patch.object(llm_client, "_post_json", side_effect=responses) as patched:
            parsed, usage = llm_client.call_chat_completion(cfg, msgs, timeout=15.0, retry_delay=0.0)
        self.assertEqual(patched.call_count, 2)
        self.assertEqual(parsed["action"], "keep")
        self.assertEqual(usage["total_tokens"], 12)

        # 第 1 次 HTTP 502，第 2 次自动重试成功
        err_502 = urllib.error.HTTPError("https://api.deepseek.com/chat/completions", 502, "Bad Gateway", {}, io.BytesIO(b"bad gateway"))
        ok_resp = {"choices": [{"message": {"content": '{"action":"keep","title":"","reason":"recovered"}'}}]}
        with mock.patch.object(llm_client, "_post_json", side_effect=[err_502, ok_resp]) as patched2:
            parsed2, _ = llm_client.call_chat_completion(cfg, msgs, timeout=15.0, retry_delay=0.0)
        self.assertEqual(patched2.call_count, 2)
        self.assertEqual(parsed2["reason"], "recovered")

    def test_auth_401_fails_fast_without_retry(self):
        cfg = {
            **stack_agy_title.DEFAULTS,
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-bad-key",
        }
        msgs = [{"role": "user", "content": "test"}]
        err_401 = urllib.error.HTTPError("https://api.deepseek.com/chat/completions", 401, "Unauthorized", {}, io.BytesIO(b"invalid key"))
        with mock.patch.object(llm_client, "_post_json", side_effect=[err_401]) as patched:
            with self.assertRaises(llm_client.LLMError) as ctx:
                llm_client.call_chat_completion(cfg, msgs, timeout=15.0, retry_delay=0.0)
        self.assertEqual(patched.call_count, 1)
        self.assertIn("401", str(ctx.exception))

    def test_dispatch_hook_skips_popen_without_api_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = stack_agy_title.load_config(root)
            with mock.patch.dict(os.environ, {"STACK_AGY_TITLE_API_KEY": "", "DEEPSEEK_API_KEY": ""}, clear=False):
                with mock.patch.object(stack_agy_title.subprocess, "Popen") as popen_mock:
                    stack_agy_title.dispatch_hook(root, cfg)
            popen_mock.assert_not_called()

    def test_profiles_migration_crud_and_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            # 模拟旧版无 profiles 的配置文件
            config_store.atomic_json(
                cfg_path,
                {
                    "enabled": True,
                    "provider": "deepseek",
                    "base_url": "https://legacy.example.com/v1",
                    "api_key": "sk-legacy-secret-1111",
                    "model": "legacy-model",
                },
                mode=0o600,
            )
            loaded = config_store.load_config(root)
            self.assertEqual(loaded["active_profile"], "default")
            self.assertIn("default", loaded["profiles"])
            self.assertEqual(loaded["model"], "legacy-model")
            # load_config 不主动重写旧文件
            self.assertNotIn("profiles", json.loads(cfg_path.read_text(encoding="utf-8")))

            # 新增第二套预设并激活，旧 default 应被完整保留且顶层同步更新
            cfg2, saved_id = config_store.save_profile(
                root,
                {
                    "id": "openai-mini",
                    "name": "OpenAI Mini",
                    "provider": "openai",
                    "base_url": "https://api.openai.com/v1/",
                    "model": "gpt-4o-mini",
                    "api_key": "sk-openai-secret-2222",
                },
                activate=True,
            )
            self.assertEqual(saved_id, "openai-mini")
            self.assertEqual(cfg2["active_profile"], "openai-mini")
            self.assertEqual(cfg2["model"], "gpt-4o-mini")
            self.assertEqual(cfg2["base_url"], "https://api.openai.com/v1")
            self.assertIn("default", cfg2["profiles"])
            self.assertEqual(cfg2["profiles"]["default"]["api_key"], "sk-legacy-secret-1111")
            self.assertEqual(stat.S_IMODE(cfg_path.stat().st_mode), 0o600)

            # 编辑已存在预设不传 api_key 时保留原密钥
            cfg3, _ = config_store.save_profile(
                root,
                {"id": "openai-mini", "name": "GPT-4o Mini", "model": "gpt-4o-mini"},
                activate=False,
            )
            self.assertEqual(cfg3["profiles"]["openai-mini"]["name"], "GPT-4o Mini")
            self.assertEqual(cfg3["profiles"]["openai-mini"]["api_key"], "sk-openai-secret-2222")

            # 切回 default 预设应同步顶层字段
            cfg4 = config_store.switch_profile(root, "default")
            self.assertEqual(cfg4["active_profile"], "default")
            self.assertEqual(cfg4["model"], "legacy-model")
            self.assertEqual(cfg4["api_key"], "sk-legacy-secret-1111")

            # 脱敏输出绝不含明文密钥
            redacted_dump = json.dumps(config_store.redact_config(cfg4), ensure_ascii=False)
            self.assertNotIn("sk-legacy-secret-1111", redacted_dump)
            self.assertNotIn("sk-openai-secret-2222", redacted_dump)

            # 删除当前激活预设自动回退到剩余预设
            cfg5 = config_store.delete_profile(root, "default")
            self.assertEqual(cfg5["active_profile"], "openai-mini")
            self.assertEqual(cfg5["model"], "gpt-4o-mini")

            # 禁止删除最后一个预设
            with self.assertRaises(ValueError):
                config_store.delete_profile(root, "openai-mini")

    def test_cli_profiles_commands(self):
        run_py = PLUGIN_ROOT / "skills" / "stack-agy-title" / "scripts" / "run.py"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {**os.environ, "STACK_AGY_TITLE_DATA": str(root)}

            save_proc = subprocess.run(
                [
                    sys.executable, str(run_py), "profiles", "save", "backup",
                    "--name", "备用 DeepSeek",
                    "--base-url", "https://api.deepseek.com/",
                    "--model", "deepseek-chat",
                    "--provider", "deepseek",
                    "--api-key-stdin",
                    "--activate",
                ],
                input="sk-cli-profile-secret-9999\n",
                capture_output=True, text=True, encoding="utf-8", env=env, check=True,
            )
            self.assertNotIn("sk-cli-profile-secret-9999", save_proc.stdout)
            saved_out = json.loads(save_proc.stdout)
            self.assertEqual(saved_out["saved_profile_id"], "backup")
            self.assertEqual(saved_out["active_profile"], "backup")

            list_proc = subprocess.run(
                [sys.executable, str(run_py), "profiles", "list"],
                capture_output=True, text=True, encoding="utf-8", env=env, check=True,
            )
            self.assertNotIn("sk-cli-profile-secret-9999", list_proc.stdout)
            list_out = json.loads(list_proc.stdout)
            self.assertEqual(list_out["active_profile"], "backup")
            self.assertEqual(len(list_out["profiles"]), 2)

            use_proc = subprocess.run(
                [sys.executable, str(run_py), "profiles", "use", "default"],
                capture_output=True, text=True, encoding="utf-8", env=env, check=True,
            )
            use_out = json.loads(use_proc.stdout)
            self.assertEqual(use_out["active_profile"], "default")

            del_proc = subprocess.run(
                [sys.executable, str(run_py), "profiles", "delete", "backup"],
                capture_output=True, text=True, encoding="utf-8", env=env, check=True,
            )
            del_out = json.loads(del_proc.stdout)
            self.assertEqual(del_out["deleted_profile_id"], "backup")
            self.assertEqual(len(del_out["profiles"]), 1)

    def test_mcp_server_stdio_protocol_and_app_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "ping"},
                {"jsonrpc": "2.0", "id": 3, "method": "resources/list"},
                {"jsonrpc": "2.0", "id": 4, "method": "resources/read", "params": {"uri": mcp_server.APP_RESOURCE_URI}},
                {"jsonrpc": "2.0", "id": 5, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "open_title_settings", "arguments": {}}},
                {
                    "jsonrpc": "2.0", "id": 7, "method": "tools/call",
                    "params": {
                        "name": "app_save_profile",
                        "arguments": {
                            "name": "自定义网关",
                            "provider": "custom",
                            "base_url": "https://gateway.example.com/v1/",
                            "model": "qwen-max",
                            "thinking_mode": "off",
                            "api_key": "sk-mcp-ultra-secret-8888",
                            "activate": True,
                        },
                    },
                },
                {
                    "jsonrpc": "2.0", "id": 8, "method": "tools/call",
                    "params": {"name": "app_set_enabled", "arguments": {"enabled": False}},
                },
                {
                    "jsonrpc": "2.0", "id": 9, "method": "tools/call",
                    "params": {
                        "name": "app_save_advanced",
                        "arguments": {"recent_turns": 6, "max_context_chars": 12000, "max_parallel_workers": 3, "allow_pbtxt_fallback": False},
                    },
                },
                {
                    "jsonrpc": "2.0", "id": 10, "method": "tools/call",
                    "params": {"name": "app_switch_profile", "arguments": {"profileId": "default"}},
                },
                {
                    "jsonrpc": "2.0", "id": 11, "method": "tools/call",
                    "params": {"name": "app_get_state", "arguments": {}},
                },
            ]
            stdin_payload = "\n".join(json.dumps(req, ensure_ascii=False) for req in requests) + "\n"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "mcp_server.py"), f"--data-dir={root}"],
                input=stdin_payload,
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            self.assertNotIn("sk-mcp-ultra-secret-8888", proc.stdout)
            lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
            by_id = {item["id"]: item["result"] for item in lines}
            self.assertEqual(len(lines), 11)  # notification 无返回

            self.assertEqual(by_id[1]["serverInfo"]["name"], "stack-agy-title")
            self.assertEqual(by_id[2], {})
            self.assertEqual(by_id[3]["resources"][0]["uri"], mcp_server.APP_RESOURCE_URI)
            html_content = by_id[4]["contents"][0]
            self.assertEqual(html_content["mimeType"], "text/html;profile=mcp-app")
            self.assertTrue(len(html_content["text"]) > 500)

            tools = {t["name"]: t for t in by_id[5]["tools"]}
            open_meta = tools["open_title_settings"]["_meta"]
            self.assertEqual(open_meta["ui"]["resourceUri"], mcp_server.APP_RESOURCE_URI)
            ep_types = {ep["type"] for ep in open_meta["com.google.antigravity/ui"]["entrypoints"]}
            self.assertEqual(ep_types, {"aux_pane", "global"})
            for app_tool in (
                "app_get_state", "app_switch_profile", "app_save_profile",
                "app_delete_profile", "app_test_connection", "app_set_enabled", "app_save_advanced",
            ):
                self.assertEqual(tools[app_tool]["_meta"]["ui"]["visibility"], ["app"])

            saved_id = by_id[7]["structuredContent"]["saved_profile_id"]
            self.assertEqual(by_id[7]["structuredContent"]["config"]["model"], "qwen-max")
            self.assertEqual(by_id[7]["structuredContent"]["config"]["thinking_mode"], "off")
            self.assertFalse(by_id[8]["structuredContent"]["config"]["enabled"])
            self.assertEqual(by_id[9]["structuredContent"]["config"]["recent_turns"], 6)
            self.assertFalse(by_id[9]["structuredContent"]["config"]["allow_pbtxt_fallback"])
            self.assertEqual(by_id[10]["structuredContent"]["config"]["active_profile"], "default")
            self.assertEqual(len(by_id[11]["structuredContent"]["config"]["profiles"]), 2)

            # 再测一次删除刚刚创建的预设
            del_dispatch = mcp_server.create_dispatcher(root)
            del_resp = del_dispatch({
                "jsonrpc": "2.0", "id": 12, "method": "tools/call",
                "params": {"name": "app_delete_profile", "arguments": {"profileId": saved_id}},
            })
            self.assertEqual(len(del_resp["result"]["structuredContent"]["config"]["profiles"]), 1)

    def test_mcp_app_test_connection_uses_fallback_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config_store.save_profile(
                root,
                {
                    "id": "work",
                    "name": "Work Gateway",
                    "provider": "custom",
                    "base_url": "https://work.example.com/v1",
                    "model": "deepseek-v4",
                    "api_key": "sk-fallback-secret-5555",
                },
                activate=True,
            )
            seen_keys = []

            def fake_post(url, api_key, payload, *, timeout, use_env_proxy):
                seen_keys.append(api_key)
                return {
                    "choices": [{"message": {"content": '{"ok": true}'}}],
                    "usage": {"total_tokens": 9},
                }

            dispatch = mcp_server.create_dispatcher(root)
            with mock.patch.object(llm_client, "_post_json", side_effect=fake_post):
                resp = dispatch({
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {
                        "name": "app_test_connection",
                        "arguments": {
                            "fallbackProfileId": "work",
                            "base_url": "https://work.example.com/v1",
                            "model": "deepseek-v4-flash",
                            "thinking_mode": "off",
                            "api_key": "",
                        },
                    },
                })
            self.assertEqual(seen_keys, ["sk-fallback-secret-5555"])
            sc = resp["result"]["structuredContent"]
            self.assertTrue(sc["ok"])
            self.assertEqual(sc["model"], "deepseek-v4-flash")
            self.assertEqual(sc["thinking_mode"], "off")
            self.assertEqual(sc["thinking_tokens"], 0)
            self.assertNotIn("sk-fallback-secret-5555", json.dumps(resp))

    def test_thinking_mode_config_and_400_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_off, pid = config_store.save_profile(
                root,
                {
                    "id": "fast-off",
                    "name": "关闭思考极速",
                    "provider": "deepseek",
                    "base_url": "https://api.deepseek.com",
                    "model": "deepseek-chat",
                    "thinking_mode": "off",
                    "api_key": "sk-think-test-1234",
                },
                activate=True,
            )
            self.assertEqual(pid, "fast-off")
            self.assertEqual(cfg_off["thinking_mode"], "off")

            with self.assertRaises(ValueError):
                config_store.save_profile(
                    root,
                    {"id": "bad", "base_url": "https://api.deepseek.com", "model": "deepseek-chat", "thinking_mode": "ultra"},
                )

            # 模拟前 3 个 thinking 变体依次被网关以 400 拒绝，第 4 次标准请求成功
            seen_payloads = []

            def fake_post(url, api_key, payload, *, timeout, use_env_proxy):
                seen_payloads.append(json.loads(json.dumps(payload)))
                if len(seen_payloads) <= 3:
                    raise urllib.error.HTTPError(
                        url, 400, "Bad Request", {},
                        io.BytesIO(b'{"error":{"message":"unknown parameter thinking / reasoning_effort / enable_thinking"}}'),
                    )
                return {
                    "choices": [{"message": {"content": '{"action":"keep","title":"","reason":"ok"}'}}],
                    "usage": {"total_tokens": 20},
                }

            with mock.patch.object(llm_client, "_post_json", side_effect=fake_post):
                parsed, _ = llm_client.call_chat_completion(
                    cfg_off, [{"role": "user", "content": "hi"}], timeout=15.0, retry_delay=0.0
                )
            self.assertEqual(parsed["action"], "keep")
            self.assertEqual(len(seen_payloads), 4)
            self.assertEqual(seen_payloads[0].get("thinking"), {"type": "disabled"})
            self.assertEqual(seen_payloads[1].get("reasoning_effort"), "none")
            self.assertIs(seen_payloads[2].get("enable_thinking"), False)
            self.assertNotIn("thinking", seen_payloads[3])
            self.assertNotIn("reasoning_effort", seen_payloads[3])
            self.assertNotIn("enable_thinking", seen_payloads[3])

            # 验证 low/medium/high 且 max_tokens=256 时自动提升 max_tokens >= 1024
            cfg_low, _ = config_store.save_profile(
                root,
                {
                    "id": "think-low",
                    "name": "低思考",
                    "provider": "openai",
                    "base_url": "https://api.openai.com/v1",
                    "model": "gpt-5-mini",
                    "thinking_mode": "low",
                    "max_tokens": 256,
                    "api_key": "sk-think-test-1234",
                },
                activate=True,
            )
            low_payloads = []

            def fake_low_post(url, api_key, payload, *, timeout, use_env_proxy):
                low_payloads.append(json.loads(json.dumps(payload)))
                return {
                    "choices": [{"message": {"content": '{"action":"keep","title":"","reason":"ok"}'}}],
                    "usage": {"total_tokens": 45, "completion_tokens_details": {"reasoning_tokens": 18}},
                }

            with mock.patch.object(llm_client, "_post_json", side_effect=fake_low_post):
                res = llm_client.test_api_connection(cfg_low)
            self.assertTrue(res["ok"])
            self.assertEqual(low_payloads[0]["reasoning_effort"], "low")
            self.assertGreaterEqual(low_payloads[0]["max_tokens"], 1024)
            self.assertEqual(res["usage"]["thinking_tokens"], 18)


if __name__ == "__main__":
    unittest.main()
