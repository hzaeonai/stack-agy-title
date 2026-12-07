#!/usr/bin/env python3
"""纯标准库 MCP Server：为 stack-agy-title 提供可视化设置面板（MCP App）与多模型预设管理。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import threading
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from config_store import (
    PROVIDER_TEMPLATES,
    build_test_config,
    delete_profile,
    load_config,
    redact_config,
    save_profile,
    set_enabled,
    switch_profile,
    update_advanced,
)
from llm_client import test_api_connection
from rules import DEFAULT_CATEGORIES
from stack_agy_title import collect_status_snapshot, data_dir as default_data_dir
from usage_ledger import usage_report

APP_RESOURCE_URI = "ui://stack-agy-title/app.html"
APP_MIME_TYPE = "text/html;profile=mcp-app"
DEFAULT_HTML_PATH = PLUGIN_ROOT / "ui" / "app.html"
SERVER_INFO = {"name": "stack-agy-title", "version": "0.2.0"}
VALID_TABS = ("models", "activity", "advanced")


def resolve_data_dir(cli_data_dir: str | None = None) -> Path:
    raw = (cli_data_dir or "").strip()
    if raw:
        return Path(raw).expanduser()
    return default_data_dir()


def read_app_html() -> str:
    override = os.environ.get("STACK_AGY_TITLE_APP_HTML", "").strip()
    target = Path(override).expanduser() if override else DEFAULT_HTML_PATH
    if not target.is_file():
        return (
            "<!doctype html><html><body style=\"font-family:system-ui;padding:24px;\">"
            "<h3>stack-agy-title 设置面板尚未构建</h3>"
            "<p>请在仓库 web/ 目录执行 npm run build 生成 plugin/ui/app.html。</p>"
            "</body></html>"
        )
    return target.read_text(encoding="utf-8")


def get_server_capabilities() -> dict:
    return {
        "tools": {},
        "resources": {},
    }


def get_resources_list() -> list[dict]:
    return [
        {
            "uri": APP_RESOURCE_URI,
            "name": "stack-agy-title 设置面板",
            "description": "Antigravity 会话标题自动整理与多模型预设可视化设置界面",
            "mimeType": APP_MIME_TYPE,
            "_meta": {
                "ui": {
                    "prefersBorder": False,
                }
            },
        }
    ]


def get_tools_list() -> list[dict]:
    return [
        {
            "name": "open_title_settings",
            "title": "标题设置",
            "description": "打开 stack-agy-title 可视化设置面板，支持切换模型预设、测试接口连通性、启停后台自动命名及查看最近记录与用量。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "tab": {
                        "type": "string",
                        "description": "可选默认页签：models | activity | advanced",
                    }
                },
            },
            "_meta": {
                "ui": {"resourceUri": APP_RESOURCE_URI},
                "ui/resourceUri": APP_RESOURCE_URI,
                "com.google.antigravity/ui": {
                    "entrypoints": [
                        {"type": "aux_pane", "title": "标题设置"},
                        {"type": "global", "title": "标题设置"},
                    ]
                },
            },
        },
        {
            "name": "app_get_state",
            "title": "读取设置面板状态",
            "description": "仅供 UI 调用：读取脱敏配置、模型预设列表、最近记录、近 30 天用量与分类规范。",
            "inputSchema": {"type": "object", "properties": {}},
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "app_switch_profile",
            "title": "切换当前模型预设",
            "description": "仅供 UI 调用：切换当前生效的模型预设并同步到 Stop Hook。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "profileId": {"type": "string"},
                },
                "required": ["profileId"],
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "app_save_profile",
            "title": "保存模型预设",
            "description": "仅供 UI 调用：新增或更新模型预设（密钥仅保存于本机 0600 文件，绝不回传明文）。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string"},
                    "provider": {"type": "string"},
                    "base_url": {"type": "string"},
                    "model": {"type": "string"},
                    "thinking_mode": {"type": "string"},
                    "api_key": {"type": "string"},
                    "clear_api_key": {"type": "boolean"},
                    "temperature": {"type": "number"},
                    "max_tokens": {"type": "integer"},
                    "model_timeout_seconds": {"type": "integer"},
                    "use_env_proxy": {"type": "boolean"},
                    "activate": {"type": "boolean"},
                },
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "app_delete_profile",
            "title": "删除模型预设",
            "description": "仅供 UI 调用：删除指定模型预设（至少保留一个）。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "profileId": {"type": "string"},
                },
                "required": ["profileId"],
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "app_test_connection",
            "title": "测试模型 API 连通性",
            "description": "仅供 UI 调用：测试指定预设或当前表单草稿的 API 连通性与延迟。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "profileId": {"type": "string"},
                    "fallbackProfileId": {"type": "string"},
                    "provider": {"type": "string"},
                    "base_url": {"type": "string"},
                    "model": {"type": "string"},
                    "thinking_mode": {"type": "string"},
                    "api_key": {"type": "string"},
                    "clear_api_key": {"type": "boolean"},
                    "use_env_proxy": {"type": "boolean"},
                    "timeout": {"type": "number"},
                },
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "app_set_enabled",
            "title": "启停后台自动命名",
            "description": "仅供 UI 调用：开启或暂停 Stop Hook 后台自动整理标题。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "enabled": {"type": "boolean"},
                },
                "required": ["enabled"],
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
        {
            "name": "app_save_advanced",
            "title": "保存高级运行参数",
            "description": "仅供 UI 调用：更新上下文轮数、字符预算、并发上限与 pbtxt 回退开关。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "recent_turns": {"type": "integer"},
                    "max_context_chars": {"type": "integer"},
                    "max_parallel_workers": {"type": "integer"},
                    "allow_pbtxt_fallback": {"type": "boolean"},
                },
            },
            "_meta": {"ui": {"visibility": ["app"]}},
        },
    ]


def build_ui_state(root: Path, *, extra: dict | None = None) -> dict:
    config = load_config(root)
    snap = collect_status_snapshot(root, config, log_limit=20)
    payload = {
        "config": snap["config"],
        "data_dir": snap["data_dir"],
        "tracked_conversations": snap["tracked_conversations"],
        "recent_events": snap["recent_events"],
        "usage": usage_report(root, days=30),
        "provider_templates": PROVIDER_TEMPLATES,
        "categories": [{"emoji": e, "label": label} for e, label in DEFAULT_CATEGORIES],
    }
    if extra:
        payload.update(extra)
    return payload


class RpcError(RuntimeError):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def handle_tool_call(name: str, args: dict[str, Any] | None, root: Path, config_lock: threading.Lock) -> dict:
    params = args if isinstance(args, dict) else {}

    if name == "open_title_settings":
        raw_tab = str(params.get("tab") or "").strip()
        initial_tab = raw_tab if raw_tab in VALID_TABS else "models"
        with config_lock:
            state = build_ui_state(root)
        active = state["config"].get("active_profile", "default")
        model = state["config"].get("model", "")
        return {
            "content": [{"type": "text", "text": f"已打开 stack-agy-title 设置面板（当前模型：{model}，预设：{active}）。"}],
            "structuredContent": {
                "initialTab": initial_tab,
                **state,
            },
        }

    if name == "app_get_state":
        with config_lock:
            state = build_ui_state(root)
        return {
            "content": [{"type": "text", "text": f"已加载设置状态（当前预设：{state['config'].get('active_profile')}）"}],
            "structuredContent": state,
        }

    if name == "app_switch_profile":
        profile_id = str(params.get("profileId") or params.get("profile_id") or "").strip()
        if not profile_id:
            raise RpcError(-32602, "缺少 profileId 参数")
        with config_lock:
            try:
                switch_profile(root, profile_id)
            except ValueError as exc:
                raise RpcError(-32602, str(exc)) from exc
            state = build_ui_state(root)
        return {
            "content": [{"type": "text", "text": f"已切换至模型预设：{state['config'].get('active_profile')}"}],
            "structuredContent": state,
        }

    if name == "app_save_profile":
        with config_lock:
            try:
                _, saved_id = save_profile(root, params, activate=bool(params.get("activate", False)))
            except ValueError as exc:
                raise RpcError(-32602, str(exc)) from exc
            state = build_ui_state(root, extra={"saved_profile_id": saved_id})
        return {
            "content": [{"type": "text", "text": f"已保存模型预设：{saved_id}"}],
            "structuredContent": state,
        }

    if name == "app_delete_profile":
        profile_id = str(params.get("profileId") or params.get("profile_id") or "").strip()
        if not profile_id:
            raise RpcError(-32602, "缺少 profileId 参数")
        with config_lock:
            try:
                delete_profile(root, profile_id)
            except ValueError as exc:
                raise RpcError(-32602, str(exc)) from exc
            state = build_ui_state(root, extra={"deleted_profile_id": profile_id})
        return {
            "content": [{"type": "text", "text": f"已删除模型预设：{profile_id}"}],
            "structuredContent": state,
        }

    if name == "app_test_connection":
        with config_lock:
            try:
                test_cfg = build_test_config(root, params)
            except ValueError as exc:
                return {
                    "content": [{"type": "text", "text": f"连通性测试失败：{exc}"}],
                    "structuredContent": {
                        "ok": False,
                        "error": str(exc),
                        "model": str(params.get("model") or ""),
                        "url": str(params.get("base_url") or ""),
                    },
                }
        timeout = params.get("timeout")
        timeout_val = float(timeout) if isinstance(timeout, (int, float)) and not isinstance(timeout, bool) else 15.0
        timeout_val = max(5.0, min(60.0, timeout_val))
        try:
            res = test_api_connection(test_cfg, timeout=timeout_val)
            usage = res.get("usage") or {}
            result_payload = {
                "ok": True,
                "url": res["url"],
                "model": res["model"],
                "thinking_mode": res.get("thinking_mode") or test_cfg.get("thinking_mode", "default"),
                "thinking_tokens": int(usage.get("thinking_tokens", 0) or 0),
                "latency_ms": res["latency_ms"],
                "usage": usage,
            }
            return {
                "content": [{"type": "text", "text": f"连通性测试成功：{res['model']}（{res['latency_ms']} ms）"}],
                "structuredContent": result_payload,
            }
        except Exception as exc:
            err_msg = str(exc)[:300]
            return {
                "content": [{"type": "text", "text": f"连通性测试失败：{err_msg}"}],
                "structuredContent": {
                    "ok": False,
                    "url": str(test_cfg.get("base_url") or ""),
                    "model": str(test_cfg.get("model") or ""),
                    "thinking_mode": str(test_cfg.get("thinking_mode") or "default"),
                    "error": err_msg,
                },
            }

    if name == "app_set_enabled":
        enabled = params.get("enabled")
        if not isinstance(enabled, bool):
            raise RpcError(-32602, "enabled 必须是布尔值")
        with config_lock:
            set_enabled(root, enabled)
            state = build_ui_state(root)
        return {
            "content": [{"type": "text", "text": "已启用后台自动整理" if enabled else "已暂停后台自动整理"}],
            "structuredContent": state,
        }

    if name == "app_save_advanced":
        with config_lock:
            try:
                update_advanced(root, params)
            except ValueError as exc:
                raise RpcError(-32602, str(exc)) from exc
            state = build_ui_state(root)
        return {
            "content": [{"type": "text", "text": "高级运行参数已保存"}],
            "structuredContent": state,
        }

    raise RpcError(-32601, f"未知工具：{name}")


def create_dispatcher(root: Path):
    """创建可单测与可并发调用的 JSON-RPC 2.0 请求分发器。"""
    config_lock = threading.Lock()

    def dispatch(msg: Any) -> dict | None:
        if not isinstance(msg, dict):
            return None
        req_id = msg.get("id")
        method = msg.get("method")
        params = msg.get("params") or {}
        is_notification = "id" not in msg or req_id is None

        def reply(result: Any) -> dict | None:
            return None if is_notification else {"jsonrpc": "2.0", "id": req_id, "result": result}

        def reply_error(code: int, message: str) -> dict | None:
            return None if is_notification else {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

        try:
            if method == "initialize":
                proto = params.get("protocolVersion") if isinstance(params, dict) else None
                return reply({
                    "protocolVersion": proto if isinstance(proto, str) and proto else "2025-03-26",
                    "capabilities": get_server_capabilities(),
                    "serverInfo": SERVER_INFO,
                })
            if method == "notifications/initialized":
                return None
            if method == "ping":
                return reply({})
            if method == "resources/list":
                return reply({"resources": get_resources_list()})
            if method == "resources/templates/list":
                return reply({"resourceTemplates": []})
            if method == "prompts/list":
                return reply({"prompts": []})
            if method == "resources/read":
                uri = params.get("uri") if isinstance(params, dict) else None
                if uri != APP_RESOURCE_URI:
                    return reply_error(-32602, f"未知资源：{uri}")
                return reply({
                    "contents": [
                        {
                            "uri": APP_RESOURCE_URI,
                            "mimeType": APP_MIME_TYPE,
                            "text": read_app_html(),
                            "_meta": {
                                "ui": {
                                    "prefersBorder": False,
                                }
                            },
                        }
                    ]
                })
            if method == "tools/list":
                return reply({"tools": get_tools_list()})
            if method == "tools/call":
                if not isinstance(params, dict):
                    return reply_error(-32602, "tools/call params 必须是对象")
                tool_name = params.get("name")
                if not isinstance(tool_name, str) or not tool_name:
                    return reply_error(-32602, "缺少工具名称")
                tool_args = params.get("arguments") or {}
                return reply(handle_tool_call(tool_name, tool_args, root, config_lock))
            if is_notification:
                return None
            return reply_error(-32601, f"Method not found: {method}")
        except RpcError as exc:
            return reply_error(exc.code, exc.message)
        except Exception as exc:
            return reply_error(-32603, str(exc)[:300])

    return dispatch


def serve_stdio(root: Path) -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    dispatch = create_dispatcher(root)
    write_lock = threading.Lock()
    executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="mcp-worker")

    def write_response(payload: dict | None) -> None:
        if payload is None:
            return
        encoded = json.dumps(payload, ensure_ascii=False)
        with write_lock:
            sys.stdout.write(encoded + "\n")
            sys.stdout.flush()

    def process_line(line: str) -> None:
        try:
            msg = json.loads(line)
        except ValueError:
            write_response({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            return
        resp = dispatch(msg)
        write_response(resp)

    try:
        for raw_line in sys.stdin:
            trimmed = raw_line.strip()
            if not trimmed:
                continue
            try:
                peek = json.loads(trimmed)
            except ValueError:
                write_response({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
                continue

            is_network_test = (
                isinstance(peek, dict)
                and peek.get("method") == "tools/call"
                and isinstance(peek.get("params"), dict)
                and peek["params"].get("name") == "app_test_connection"
            )
            if is_network_test:
                executor.submit(lambda item=peek: write_response(dispatch(item)))
            else:
                write_response(dispatch(peek))
    finally:
        executor.shutdown(wait=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="stack-agy-title MCP Server")
    parser.add_argument("--data-dir", default="", help="插件持久数据目录（默认读取 STACK_AGY_TITLE_DATA 或 plugin_data）")
    args = parser.parse_args()
    return serve_stdio(resolve_data_dir(args.data_dir))


if __name__ == "__main__":
    raise SystemExit(main())
