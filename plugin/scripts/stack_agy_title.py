#!/usr/bin/env python3
"""Antigravity 个人化会话标题管理入口：支持 Stop Hook 后台自动命名、零成本手动改名与历史批量整理。"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from agy_backend import AntigravityBackend, BackendError, app_data_dir
from config_store import (
    DEFAULTS,
    PROVIDER_TEMPLATES,
    atomic_json,
    delete_profile,
    load_config,
    mask_secret,
    read_json,
    redact_config,
    save_profile,
    set_enabled,
    switch_profile,
)
from config_store import update_legacy_configure
import file_lock
from llm_client import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    DEFAULT_PROVIDER,
    ModelSkipped,
    generate_title,
    resolve_api_key,
    test_api_connection,
)
from rules import (
    DEFAULT_CATEGORIES,
    is_formatted_title,
    validate_candidate,
    validate_title_text,
)
from usage_ledger import usage_report

PLUGIN_ROOT = SCRIPT_DIR.parent
POLICY_VERSION = 1


def data_dir() -> Path:
    override = os.environ.get("STACK_AGY_TITLE_DATA")
    if override:
        return Path(override).expanduser()
    return app_data_dir() / "plugin_data" / "stack-agy-title"


def valid_id(value: str) -> str:
    return str(uuid.UUID(value))


@contextmanager
def conversation_lock(root: Path, conversation_id: str, wait_seconds: float = 0):
    path = root / "locks" / f"{conversation_id}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                file_lock.acquire(stream)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    yield False
                    return
                time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
        try:
            yield True
        finally:
            file_lock.release(stream)


@contextmanager
def worker_slot(root: Path, limit: int, wait_seconds: float):
    deadline = time.monotonic() + wait_seconds
    while True:
        for index in range(limit):
            with conversation_lock(root / "worker-pool", str(index)) as acquired:
                if acquired:
                    yield True
                    return
        if time.monotonic() >= deadline:
            yield False
            return
        time.sleep(min(0.15, max(0.0, deadline - time.monotonic())))


def state_path(root: Path, conversation_id: str) -> Path:
    return root / "threads" / f"{conversation_id}.json"


def audit(root: Path, conversation_id: str, result: dict) -> None:
    path = root / "logs" / f"{conversation_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 256 * 1024:
        os.replace(path, path.with_suffix(".previous.jsonl"))
    entry = {"time": int(time.time()), **result}
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(entry, ensure_ascii=False) + "\n")


def project_hint(conversation: dict) -> str:
    cwd = conversation.get("cwd") or ""
    if not cwd:
        return ""
    path = Path(cwd)
    if path == Path.home() or path.parent.name.lower() in ("users", "home"):
        return ""
    name = path.name
    if name.lower() in ("desktop", "documents", "downloads", "tmp", "project", "projects"):
        return ""
    return name[:64] if re.fullmatch(r"[\w .-]{1,64}", name) else ""


def snapshot(conversation: dict, config: dict) -> dict:
    turns = conversation.get("turns", [])
    effective = [
        t for t in turns if any(m.get("role") == "user" and m.get("text") for m in t.get("messages", []))
    ]
    title = conversation.get("name") or ""
    selected = effective[-config["recent_turns"]:]
    budget = config["max_context_chars"]
    msg_count = max(1, sum(len(t["messages"]) for t in selected))
    per_message = max(200, (budget - 2000) // msg_count)
    recent = [
        {
            "id": t["id"],
            "messages": [
                {
                    "role": m["role"],
                    "text": m["text"][:min(per_message, 1200 if m["role"] == "user" else 500)],
                }
                for m in t["messages"]
            ],
        }
        for t in selected
    ]
    original = ""
    if effective:
        original = next(m["text"] for m in effective[0]["messages"] if m["role"] == "user")[:800]
    latest_id = effective[-1]["id"] if effective else None
    context = {
        "current_title": title,
        "project_hint": project_hint(conversation),
        "original_goal": original,
        "recent_turns": recent,
    }
    signature = json.dumps(
        {
            "policy_version": POLICY_VERSION,
            "project_hint": context["project_hint"],
            "latest_id": latest_id,
            "effective": [{"id": t["id"], "messages": t["messages"]} for t in selected],
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    fingerprint = hashlib.sha256(signature.encode("utf-8")).hexdigest()
    scope_basis = conversation.get("project_id") or conversation.get("cwd") or ""
    scope_key = hashlib.sha256(scope_basis.encode("utf-8")).hexdigest() if scope_basis else ""
    return {
        "title": title,
        "latest_id": latest_id,
        "fingerprint": fingerprint,
        "context": context,
        "has_messages": bool(effective),
        "turn_count": len(effective),
        "scope_key": scope_key,
    }


def confirmation_only(conversation: dict, state: dict, config: dict) -> int:
    """基线一致时跳过最多两轮纯确认；附件、遗漏轮次或规则升级均重新判断。"""
    if state.get("policy_version") != POLICY_VERSION or not state.get("last_fingerprint"):
        return 0
    current = conversation.get("name") or ""
    if not is_formatted_title(current, extra_emojis=config.get("extra_emojis")):
        return 0
    turns = [t for t in conversation.get("turns", []) if any(m.get("role") == "user" for m in t.get("messages", []))]
    index = next((i for i, t in enumerate(turns) if t["id"] == state.get("last_turn_id")), None)
    if index is None:
        return 0
    pending = turns[index + 1:]
    if not pending or len(pending) + state.get("confirmation_skips", 0) > 2:
        return 0
    if snapshot({**conversation, "turns": turns[:index + 1]}, config)["fingerprint"] != state["last_fingerprint"]:
        return 0
    allowed = {"好", "好的", "可以", "收到", "谢谢", "继续", "ok", "okay", "thanks", "thank you", "continue", "嗯", "行"}
    for turn in pending:
        if turn.get("has_attachments"):
            return 0
        raw = turn.get("raw_user_text") or ""
        if raw.strip(" \t\r\n.!。！").casefold() not in allowed:
            return 0
    return len(pending)


def conflicting_titles(
    backend: AntigravityBackend,
    root: Path,
    conversation_id: str,
    candidate: str,
    scope_key: str,
    project_id: str,
) -> list[str]:
    conflicts: set[str] = set()
    for title in backend.list_titles(project_id, exclude_id=conversation_id):
        if title == candidate:
            conflicts.add(title)
    threads_dir = root / "threads"
    if threads_dir.is_dir():
        for path in threads_dir.glob("*.json"):
            if path.stem == conversation_id:
                continue
            try:
                st = read_json(path)
            except (ValueError, OSError):
                continue
            if scope_key and st.get("scope_key", "") != scope_key:
                continue
            if st.get("last_seen_title") == candidate:
                conflicts.add(candidate)
    return sorted(conflicts)


def ensure_title_active(backend: AntigravityBackend, conversation_id: str, root: Path, *, ignore_lock: bool = False) -> None:
    if not load_config(root)["enabled"]:
        raise ModelSkipped("disabled")
    if not ignore_lock and read_json(state_path(root, conversation_id)).get("locked"):
        raise ModelSkipped("locked")
    conv = backend.read(conversation_id)
    if conv.get("archived"):
        raise ModelSkipped("archived")


def limited_title(root: Path, conversation_id: str, config: dict, context: dict, *, before_model=None):
    deadline = time.monotonic() + config["model_timeout_seconds"]
    with worker_slot(root, config["max_parallel_workers"], config["model_timeout_seconds"]) as acquired:
        remaining = deadline - time.monotonic()
        if not acquired or remaining <= 0:
            raise BackendError("后台命名并发已满；本次保留原标题")
        return generate_title(
            root,
            conversation_id,
            {**config, "model_timeout_seconds": remaining},
            context,
            PLUGIN_ROOT,
            before_model=before_model,
        )


def process_conversation(
    backend: AntigravityBackend,
    generator,
    conversation_id: str,
    root: Path,
    config: dict,
    *,
    apply: bool = False,
    from_hook: bool = False,
    force: bool = False,
    transcript_path: str | None = None,
    workspace_paths: list[str] | None = None,
    cwd: str | None = None,
) -> dict:
    conversation_id = valid_id(conversation_id)
    if from_hook and not config["enabled"]:
        return {"status": "disabled"}

    wait_sec = config["model_timeout_seconds"] * 2 + 15 if from_hook else 0
    with conversation_lock(root, conversation_id, wait_sec) as acquired:
        if not acquired:
            return {"status": "busy"}

        if from_hook:
            time.sleep(1.2)

        path = state_path(root, conversation_id)
        state = read_json(path)
        conv = backend.read(
            conversation_id, transcript_path=transcript_path,
            workspace_paths=workspace_paths, cwd=cwd,
        )
        if conv.get("is_subagent"):
            return {"status": "subagent_skipped"}
        if conv.get("archived"):
            return {"status": "archived"}
        if from_hook and not conv.get("name") and len(conv.get("turns", [])) <= 1:
            time.sleep(1.5)
            conv = backend.read(
                conversation_id, transcript_path=transcript_path,
                workspace_paths=workspace_paths, cwd=cwd,
            )

        before = snapshot(conv, config)
        if not before["has_messages"]:
            return {"status": "empty"}

        if state.get("pending_title") == before["title"] and before["title"]:
            state.update(last_seen_title=before["title"], last_generated_title=before["title"])
            state.pop("pending_title", None)
            if apply:
                atomic_json(path, state)

        established = bool(state.get("last_fingerprint") or state.get("last_generated_title"))
        if state.get("locked") and state.get("lock_reason") == "检测到外部改名" and not established:
            state.update(locked=False, lock_reason="首次标题尚未建立稳定基线")
            if apply:
                atomic_json(path, state)
                audit(root, conversation_id, {"status": "initial_baseline_recovered"})
        if not force:
            if state.get("locked"):
                return {"status": "locked", "title": before["title"]}
            if established and "last_seen_title" in state and state["last_seen_title"] != before["title"]:
                if apply:
                    state.update(locked=True, lock_reason="检测到外部改名", last_seen_title=before["title"])
                    atomic_json(path, state)
                return {"status": "manual_title", "title": before["title"]}
            if state.get("last_fingerprint") == before["fingerprint"]:
                return {"status": "unchanged", "title": before["title"]}
            if (
                from_hook
                and state.get("policy_version") == POLICY_VERSION
                and state.get("last_turn_id") == before["latest_id"]
                and is_formatted_title(before["title"], extra_emojis=config.get("extra_emojis"))
            ):
                state["last_fingerprint"] = before["fingerprint"]
                atomic_json(path, state)
                return {"status": "unchanged", "title": before["title"], "skip_reason": "same_user_turn"}

        skipped = 0 if force else confirmation_only(conv, state, config)
        try:
            if from_hook:
                ensure_title_active(backend, conversation_id, root, ignore_lock=force)
            if skipped:
                candidate = {"action": "keep", "title": before["title"], "reason": "新增内容仅为确认，保留稳定标题"}
                usage = {}
            else:
                candidate, usage = generator(before["context"])
        except ModelSkipped as exc:
            return {"status": exc.status}

        extra_emojis = config.get("extra_emojis")
        candidate = validate_candidate(candidate, before["title"], extra_emojis=extra_emojis)
        conflicts = conflicting_titles(
            backend, root, conversation_id, candidate["title"],
            before["scope_key"], conv.get("project_id", ""),
        )
        if candidate["action"] == "rename" and conflicts:
            try:
                if from_hook:
                    ensure_title_active(backend, conversation_id, root, ignore_lock=force)
                candidate, retry_usage = generator({
                    **before["context"],
                    "conflicting_titles": conflicts,
                    "naming_feedback": "候选与已有会话重名。请用对话里真实的项目、模块或具体目标区分；无法区分就 keep，不编造编号。",
                })
            except ModelSkipped as exc:
                return {"status": exc.status, "usage": usage}
            candidate = validate_candidate(candidate, before["title"], extra_emojis=extra_emojis)
            usage = {
                k: int(usage.get(k, 0)) + int(retry_usage.get(k, 0))
                for k in usage.keys() | retry_usage.keys()
            }
            if candidate["action"] == "rename" and conflicting_titles(
                backend, root, conversation_id, candidate["title"], before["scope_key"], conv.get("project_id", ""),
            ):
                return {"status": "ambiguous_title", "title": before["title"], "usage": usage}

        result = {
            "status": "preview",
            "conversation_id": conversation_id,
            **candidate,
            "previous_title": before["title"],
            "read_backend": conv.get("read_backend", ""),
            "usage": usage,
        }
        if skipped:
            result["skip_reason"] = "confirmation_only"
        if not apply:
            return result

        if from_hook and not load_config(root)["enabled"]:
            return {"status": "disabled"}
        if not force and read_json(path).get("locked"):
            return {"status": "locked"}
        after_conv = backend.read(
            conversation_id, transcript_path=transcript_path,
            workspace_paths=workspace_paths, cwd=cwd,
        )
        if after_conv.get("archived"):
            return {"status": "archived"}
        after = snapshot(after_conv, config)
        if after["title"] != before["title"] or after["fingerprint"] != before["fingerprint"]:
            return {"status": "stale_result", "title": after["title"]}

        state.update(
            last_seen_title=before["title"],
            last_turn_id=before["latest_id"],
            scope_key=before["scope_key"],
            updated_at=int(time.time()),
            policy_version=POLICY_VERSION,
            confirmation_skips=state.get("confirmation_skips", 0) + skipped if skipped else 0,
        )
        if candidate["action"] == "rename" and candidate["title"] != before["title"]:
            state["pending_title"] = candidate["title"]
            atomic_json(path, state)
            write_backend = backend.rename(
                conversation_id,
                candidate["title"],
                allow_pbtxt_fallback=config["allow_pbtxt_fallback"],
            )
            verified = backend.read(
                conversation_id, transcript_path=transcript_path,
                workspace_paths=workspace_paths, cwd=cwd,
            )
            if verified.get("name") != candidate["title"]:
                raise BackendError("标题写入后读回核验不一致")
            state.update(last_seen_title=candidate["title"], last_generated_title=candidate["title"])
            state.pop("pending_title", None)
            result["status"] = "renamed"
            result["write_backend"] = write_backend
        else:
            result["status"] = "kept"
        state["last_fingerprint"] = before["fingerprint"]
        atomic_json(path, state)
        audit(root, conversation_id, result)
        return result


def set_manual_title(
    backend: AntigravityBackend,
    conversation_id: str,
    new_title: str,
    root: Path,
    config: dict,
    *,
    lock: bool = False,
    force: bool = False,
) -> dict:
    """零外部模型费用：由主 Agent 拟好标题后直接校验并写入当前会话。"""
    conversation_id = valid_id(conversation_id)
    clean_title = validate_title_text(new_title, extra_emojis=config.get("extra_emojis"))
    with conversation_lock(root, conversation_id) as acquired:
        if not acquired:
            raise BackendError("该会话正在整理标题，请稍后再试")
        path = state_path(root, conversation_id)
        state = read_json(path)
        conv = backend.read(conversation_id)
        if conv.get("archived"):
            return {"status": "archived", "conversation_id": conversation_id}
        if state.get("locked") and not force:
            return {"status": "locked", "conversation_id": conversation_id, "title": conv.get("name") or ""}

        snap = snapshot(conv, config)
        previous = conv.get("name") or ""
        write_backend = "unchanged"
        if previous != clean_title:
            state["pending_title"] = clean_title
            atomic_json(path, state)
            write_backend = backend.rename(
                conversation_id,
                clean_title,
                allow_pbtxt_fallback=config["allow_pbtxt_fallback"],
            )
            verified = backend.read(conversation_id)
            if verified.get("name") != clean_title:
                raise BackendError("标题写入后读回核验不一致")

        state.update(
            last_seen_title=clean_title,
            last_generated_title=clean_title,
            last_turn_id=snap["latest_id"],
            last_fingerprint=snap["fingerprint"],
            scope_key=snap["scope_key"],
            updated_at=int(time.time()),
            policy_version=POLICY_VERSION,
            confirmation_skips=0,
        )
        state.pop("pending_title", None)
        if lock:
            state.update(locked=True, lock_reason="用户手动固定")
        atomic_json(path, state)
        result = {
            "status": "renamed" if previous != clean_title else "unchanged",
            "conversation_id": conversation_id,
            "previous_title": previous,
            "title": clean_title,
            "locked": bool(state.get("locked")),
            "write_backend": write_backend,
        }
        audit(root, conversation_id, result)
        return result


def run_batch(
    backend: AntigravityBackend,
    root: Path,
    config: dict,
    *,
    filter_mode: str = "unformatted",
    project_id: str = "",
    limit: int = 20,
    apply: bool = False,
    list_only: bool = False,
    force: bool = False,
) -> dict:
    """扫描历史会话并支持仅列表、预览或批量应用。"""
    convs = backend.list_conversations(project_id, limit=max(limit * 3, 60), include_archived=False)
    items: list[dict] = []
    skipped_counts = {"locked": 0, "formatted": 0, "empty": 0, "subagent": 0, "archived": 0}
    extra_emojis = config.get("extra_emojis")

    for entry in convs:
        if len(items) >= limit:
            break
        cid = entry.get("id") or ""
        if not cid:
            continue
        try:
            cid = valid_id(cid)
        except ValueError:
            continue
        if entry.get("is_subagent"):
            skipped_counts["subagent"] += 1
            continue
        if entry.get("archived"):
            skipped_counts["archived"] += 1
            continue
        state = read_json(state_path(root, cid))
        if state.get("locked") and not force:
            skipped_counts["locked"] += 1
            continue
        current_title = entry.get("title") or ""
        formatted = is_formatted_title(current_title, extra_emojis=extra_emojis)
        if filter_mode == "unformatted" and formatted and not force:
            skipped_counts["formatted"] += 1
            continue

        conv = backend.read(cid)
        if conv.get("is_subagent"):
            skipped_counts["subagent"] += 1
            continue
        if conv.get("archived"):
            skipped_counts["archived"] += 1
            continue
        snap = snapshot(conv, config)
        if not snap["has_messages"]:
            skipped_counts["empty"] += 1
            continue

        if list_only:
            recent = snap["context"]["recent_turns"]
            last_user = ""
            for t in reversed(recent):
                u = next((m["text"] for m in t["messages"] if m["role"] == "user"), "")
                if u:
                    last_user = u[:200]
                    break
            items.append({
                "conversation_id": cid,
                "current_title": conv.get("name") or "",
                "summary": conv.get("summary") or "",
                "project_id": conv.get("project_id") or "",
                "project_hint": snap["context"]["project_hint"],
                "formatted": formatted,
                "turn_count": snap["turn_count"],
                "original_goal": snap["context"]["original_goal"][:200],
                "latest_user_text": last_user,
            })
            continue

        res = process_conversation(
            backend,
            lambda ctx: limited_title(root, cid, config, ctx),
            cid,
            root,
            config,
            apply=apply,
            from_hook=False,
            force=force,
        )
        items.append(res)

    return {
        "mode": "list_only" if list_only else ("apply" if apply else "preview"),
        "filter": filter_mode,
        "count": len(items),
        "skipped": skipped_counts,
        "items": items,
    }


def is_desktop_hook_event(event: dict) -> bool:
    for key in ("transcriptPath", "artifactDirectoryPath"):
        val = str(event.get(key) or "")
        if "antigravity-cli" in val or "antigravity-ide" in val:
            return False
        if "/.gemini/antigravity/" in val.replace("\\", "/"):
            return True
    cid = event.get("conversationId") or ""
    if cid:
        return (app_data_dir() / "brain" / cid).is_dir()
    return False


def dispatch_hook(root: Path, config: dict) -> None:
    if os.environ.get("STACK_AGY_TITLE_WORKER") == "1" or not config["enabled"]:
        return
    if not resolve_api_key(config):
        return
    raw = sys.stdin.read(1024 * 1024)
    if not raw.strip():
        return
    event = json.loads(raw)
    if event.get("hookEventName") and event.get("hookEventName") != "Stop":
        return
    if event.get("continuationActive"):
        return
    if event.get("fullyIdle") is False:
        return
    reason = str(event.get("terminationReason") or "")
    if reason in ("USER_CANCELED", "ERROR", "TERMINAL_CUSTOM_HOOK"):
        return
    if not is_desktop_hook_event(event):
        return
    cid = valid_id(event["conversationId"])
    payload = {
        "conversationId": cid,
        "transcriptPath": event.get("transcriptPath") or "",
        "workspacePaths": event.get("workspacePaths") or [],
        "cwd": event.get("cwd") or "",
        "terminationReason": reason,
        "has_ls_env": bool(os.environ.get("ANTIGRAVITY_LS_ADDRESS") and os.environ.get("ANTIGRAVITY_CSRF_TOKEN")),
    }
    child_env = os.environ.copy()
    child_env["STACK_AGY_TITLE_WORKER"] = "1"
    popen_kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
        "env": child_env,
    }
    if sys.platform == "win32":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "worker", "--payload-json", json.dumps(payload, ensure_ascii=False)],
        **popen_kwargs,
    )


def collect_status_snapshot(root: Path, config: dict, *, log_limit: int = 20) -> dict:
    threads_dir = root / "threads"
    tracked = len(list(threads_dir.glob("*.json"))) if threads_dir.is_dir() else 0
    logs_dir = root / "logs"
    recent_logs = []
    if logs_dir.is_dir():
        for lp in sorted(logs_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:max(1, log_limit)]:
            lines = [ln for ln in lp.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
            if lines:
                try:
                    recent_logs.append({"conversation_id": lp.stem, **json.loads(lines[-1])})
                except ValueError:
                    pass
    return {
        "config": redact_config(config),
        "data_dir": str(root),
        "tracked_conversations": tracked,
        "recent_events": recent_logs,
    }


def doctor(
    backend: AntigravityBackend,
    root: Path,
    config: dict,
    conversation_id: str | None = None,
    *,
    run_api_test: bool = False,
) -> dict:
    output: dict = {
        "python": sys.version.split()[0],
        "plugin_root": str(PLUGIN_ROOT),
        "data_dir": str(root),
        "app_data_dir": str(backend.app_dir),
        "config": redact_config(config),
        "categories": [f"{e} {label}" for e, label in DEFAULT_CATEGORIES],
        "rpc_env_present": backend.has_rpc,
        "hooks_file_exists": (PLUGIN_ROOT / "hooks.json").is_file(),
        "prompt_file_exists": (PLUGIN_ROOT / "prompts" / "naming.md").is_file(),
    }
    if conversation_id:
        cid = valid_id(conversation_id)
        conv = backend.read(cid)
        snap = snapshot(conv, config)
        output["conversation"] = {
            "id": cid,
            "title": conv.get("name"),
            "formatted": is_formatted_title(conv.get("name") or "", extra_emojis=config.get("extra_emojis")),
            "archived": conv.get("archived"),
            "is_subagent": conv.get("is_subagent"),
            "read_backend": conv.get("read_backend"),
            "turn_count": snap["turn_count"],
            "has_messages": snap["has_messages"],
            "project_hint": snap["context"]["project_hint"],
        }
    if run_api_test:
        output["api_test"] = test_api_connection(config)
    return output


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Antigravity 个人化会话标题整理工具")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("hook", help="Stop Hook 入口：快速派生后台 worker 并返回 {}")

    p = sub.add_parser("worker", help="后台 worker（由 hook 内部派生）")
    p.add_argument("--payload-json", required=True)

    p = sub.add_parser("doctor", help="检查运行环境、接口、配置与可选 API 连通性")
    p.add_argument("--conversation", help="会话 ID（默认读取 ANTIGRAVITY_CONVERSATION_ID）")
    p.add_argument("--test-api", action="store_true", help="发送极简请求测试配置的外部模型 API")

    sub.add_parser("status", help="显示脱敏配置、跟踪数量与最近日志")
    p = sub.add_parser("usage", help="汇总模型调用与 token 用量")
    p.add_argument("--days", type=int, default=30)
    sub.add_parser("pause", help="暂停后台自动命名")
    sub.add_parser("resume", help="恢复后台自动命名")

    p = sub.add_parser("configure", help="配置 DeepSeek/OpenAI 兼容 API 与运行参数")
    p.add_argument("--base-url")
    p.add_argument("--api-key")
    p.add_argument("--api-key-stdin", action="store_true", help="从标准输入读取 api_key（避免命令行历史留痕）")
    p.add_argument("--clear-api-key", action="store_true")
    p.add_argument("--model")
    p.add_argument("--provider")
    p.add_argument("--thinking-mode", choices=("default", "off", "low", "medium", "high"))
    p.add_argument("--temperature", type=float)
    p.add_argument("--max-tokens", type=int)
    p.add_argument("--timeout", type=int)
    p.add_argument("--allow-pbtxt-fallback", action=argparse.BooleanOptionalAction, default=None)
    p.add_argument("--use-env-proxy", action=argparse.BooleanOptionalAction, default=None)

    p_profiles = sub.add_parser("profiles", help="管理多模型预设（list / save / use / delete）")
    prof_sub = p_profiles.add_subparsers(dest="profile_action", required=True)
    prof_sub.add_parser("list", help="列出所有模型预设与当前激活项")

    ps = prof_sub.add_parser("save", help="新增或更新指定 ID 的模型预设")
    ps.add_argument("profile_id", help="预设唯一 ID（字母、数字、连字符或下划线）")
    ps.add_argument("--name", help="预设显示名称")
    ps.add_argument("--base-url")
    ps.add_argument("--api-key")
    ps.add_argument("--api-key-stdin", action="store_true", help="从标准输入读取 api_key")
    ps.add_argument("--clear-api-key", action="store_true")
    ps.add_argument("--model")
    ps.add_argument("--provider")
    ps.add_argument("--thinking-mode", choices=("default", "off", "low", "medium", "high"))
    ps.add_argument("--temperature", type=float)
    ps.add_argument("--max-tokens", type=int)
    ps.add_argument("--timeout", type=int)
    ps.add_argument("--use-env-proxy", action=argparse.BooleanOptionalAction, default=None)
    ps.add_argument("--activate", action="store_true", help="保存后立即切换为当前模型")

    pu = prof_sub.add_parser("use", help="切换当前使用的模型预设")
    pu.add_argument("profile_id")

    pd = prof_sub.add_parser("delete", help="删除指定模型预设")
    pd.add_argument("profile_id")

    p = sub.add_parser("set", help="零外部模型费用：直接按规范写入指定标题")
    p.add_argument("conversation_id", nargs="?", help="会话 ID（默认 ANTIGRAVITY_CONVERSATION_ID）")
    p.add_argument("--title", required=True, help="符合「emoji 对象｜目标」规范的标题")
    p.add_argument("--lock", action="store_true", help="写入后顺便锁定该会话标题")
    p.add_argument("--force", action="store_true", help="即使会话已锁定也强制更新")

    p = sub.add_parser("batch", help="扫描历史未归档会话并预览或批量整理标题")
    p.add_argument("--filter", choices=("unformatted", "all"), default="unformatted")
    p.add_argument("--project-id", default="")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--apply", action="store_true", help="真正写入；省略时仅预览")
    p.add_argument("--list-only", action="store_true", help="仅列出待整理会话与摘要，不调用外部 API")
    p.add_argument("--force", action="store_true")

    for name in ("rename", "lock", "unlock"):
        p = sub.add_parser(name)
        p.add_argument("conversation_id", nargs="?", help="会话 ID（默认 ANTIGRAVITY_CONVERSATION_ID）")
        if name == "rename":
            p.add_argument("--apply", action="store_true", help="真正写入；省略时仅预览")
            p.add_argument("--force", action="store_true", help="忽略锁定和指纹缓存强制重新生成")

    args = parser.parse_args()
    root = data_dir()
    is_hook = args.command == "hook"
    is_worker = args.command == "worker"
    cid = None
    try:
        if sys.version_info < (3, 9):
            raise BackendError("需要 Python 3.9 或更新版本")
        config = load_config(root)

        if is_hook:
            dispatch_hook(root, config)
            return 0

        if is_worker:
            payload = json.loads(args.payload_json)
            cid = valid_id(payload["conversationId"])
            if not resolve_api_key(config):
                audit(root, cid, {"status": "unconfigured_api_key"})
                return 0
            backend = AntigravityBackend()
            result = process_conversation(
                backend,
                lambda ctx: limited_title(
                    root, cid, config, ctx,
                    before_model=lambda: ensure_title_active(backend, cid, root),
                ),
                cid,
                root,
                config,
                apply=True,
                from_hook=True,
                transcript_path=payload.get("transcriptPath") or None,
                workspace_paths=payload.get("workspacePaths") or None,
                cwd=payload.get("cwd") or None,
            )
            if result["status"] not in ("renamed", "kept"):
                audit(root, cid, {**result, "has_ls_env": payload.get("has_ls_env")})
            return 0

        if args.command in ("pause", "resume"):
            next_cfg = set_enabled(root, args.command == "resume")
            print(json.dumps(redact_config(next_cfg), ensure_ascii=False, indent=2))
            return 0

        if args.command == "configure":
            updates: dict = {}
            if args.base_url:
                updates["base_url"] = args.base_url.strip().rstrip("/")
            if args.clear_api_key:
                updates["clear_api_key"] = True
            elif args.api_key_stdin:
                updates["api_key"] = sys.stdin.read().strip()
            elif args.api_key is not None:
                updates["api_key"] = args.api_key.strip()
            if args.model:
                updates["model"] = args.model.strip()
            if args.provider:
                updates["provider"] = args.provider.strip()
            if args.thinking_mode:
                updates["thinking_mode"] = args.thinking_mode
            if args.temperature is not None:
                updates["temperature"] = args.temperature
            if args.max_tokens is not None:
                updates["max_tokens"] = args.max_tokens
            if args.timeout is not None:
                updates["model_timeout_seconds"] = args.timeout
            if args.allow_pbtxt_fallback is not None:
                updates["allow_pbtxt_fallback"] = args.allow_pbtxt_fallback
            if args.use_env_proxy is not None:
                updates["use_env_proxy"] = args.use_env_proxy
            next_cfg = update_legacy_configure(root, updates)
            print(json.dumps(redact_config(next_cfg), ensure_ascii=False, indent=2))
            return 0

        if args.command == "profiles":
            action = args.profile_action
            if action == "list":
                redacted = redact_config(config)
                print(json.dumps({
                    "active_profile": redacted["active_profile"],
                    "profiles": redacted["profiles"],
                    "provider_templates": PROVIDER_TEMPLATES,
                }, ensure_ascii=False, indent=2))
                return 0
            if action == "save":
                payload: dict = {"id": args.profile_id}
                if args.name:
                    payload["name"] = args.name.strip()
                if args.base_url:
                    payload["base_url"] = args.base_url.strip().rstrip("/")
                if args.clear_api_key:
                    payload["clear_api_key"] = True
                elif args.api_key_stdin:
                    payload["api_key"] = sys.stdin.read().strip()
                elif args.api_key is not None:
                    payload["api_key"] = args.api_key.strip()
                if args.model:
                    payload["model"] = args.model.strip()
                if args.provider:
                    payload["provider"] = args.provider.strip()
                if args.thinking_mode:
                    payload["thinking_mode"] = args.thinking_mode
                if args.temperature is not None:
                    payload["temperature"] = args.temperature
                if args.max_tokens is not None:
                    payload["max_tokens"] = args.max_tokens
                if args.timeout is not None:
                    payload["model_timeout_seconds"] = args.timeout
                if args.use_env_proxy is not None:
                    payload["use_env_proxy"] = args.use_env_proxy
                next_cfg, saved_id = save_profile(root, payload, activate=args.activate)
                redacted = redact_config(next_cfg)
                print(json.dumps({
                    "saved_profile_id": saved_id,
                    "active_profile": redacted["active_profile"],
                    "profiles": redacted["profiles"],
                }, ensure_ascii=False, indent=2))
                return 0
            if action == "use":
                next_cfg = switch_profile(root, args.profile_id)
                redacted = redact_config(next_cfg)
                print(json.dumps({
                    "active_profile": redacted["active_profile"],
                    "config": redacted,
                }, ensure_ascii=False, indent=2))
                return 0
            if action == "delete":
                next_cfg = delete_profile(root, args.profile_id)
                redacted = redact_config(next_cfg)
                print(json.dumps({
                    "deleted_profile_id": args.profile_id,
                    "active_profile": redacted["active_profile"],
                    "profiles": redacted["profiles"],
                }, ensure_ascii=False, indent=2))
                return 0

        if args.command == "status":
            print(json.dumps(collect_status_snapshot(root, config, log_limit=10), ensure_ascii=False, indent=2))
            return 0

        if args.command == "usage":
            print(json.dumps(usage_report(root, days=args.days), ensure_ascii=False, indent=2))
            return 0

        backend = AntigravityBackend()
        if args.command == "doctor":
            target = args.conversation or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or None
            print(json.dumps(
                doctor(backend, root, config, target, run_api_test=args.test_api),
                ensure_ascii=False,
                indent=2,
            ))
            return 0

        if args.command == "batch":
            res = run_batch(
                backend,
                root,
                config,
                filter_mode=args.filter,
                project_id=args.project_id,
                limit=max(1, args.limit),
                apply=args.apply,
                list_only=args.list_only,
                force=args.force,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        cid = valid_id(args.conversation_id or os.environ.get("ANTIGRAVITY_CONVERSATION_ID") or "")
        if args.command == "set":
            res = set_manual_title(
                backend,
                cid,
                args.title,
                root,
                config,
                lock=args.lock,
                force=args.force,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.command in ("lock", "unlock"):
            with conversation_lock(root, cid) as acquired:
                if not acquired:
                    raise BackendError("该会话正在命名，稍后再试")
                path = state_path(root, cid)
                state = read_json(path)
                current = backend.read(cid).get("name") or ""
                state.update(locked=args.command == "lock", lock_reason="用户设置", last_seen_title=current)
                state.pop("last_fingerprint", None)
                state.pop("pending_title", None)
                atomic_json(path, state)
                print(json.dumps({"status": args.command, "conversation_id": cid, "title": current}, ensure_ascii=False))
                return 0

        result = process_conversation(
            backend,
            lambda ctx: limited_title(
                root, cid, config, ctx,
                before_model=lambda: ensure_title_active(backend, cid, root, ignore_lock=args.force),
            ),
            cid,
            root,
            config,
            apply=args.apply,
            from_hook=False,
            force=args.force,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        err = {"status": "error", "error_type": type(exc).__name__, "message": str(exc)[:300]}
        if is_hook or is_worker:
            try:
                audit(root, cid or args.command, err)
            except Exception:
                pass
            return 0
        print(json.dumps(err, ensure_ascii=False, indent=2))
        return 1
    finally:
        if is_hook:
            print("{}")


if __name__ == "__main__":
    raise SystemExit(main())
