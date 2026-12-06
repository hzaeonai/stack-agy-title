"""Antigravity 桌面端会话读写适配器（优先 ConversationService，后台兜底 pbtxt）。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import urllib.error
import urllib.parse
import urllib.request


class BackendError(RuntimeError):
    pass


def app_data_dir() -> Path:
    override = os.environ.get("STACK_AGY_APP_DATA_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".gemini" / "antigravity"


def _pbtxt_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")


def _pbtxt_unescape(value: str) -> str:
    return re.sub(r'\\(["\\])', r"\1", value)


def parse_pbtxt_annotation(text: str) -> dict:
    title_match = re.search(r'(?:^|\s)title:"((?:\\.|[^"\\])*)"', text)
    archived = bool(re.search(r'(?:^|\s)archived:\s*true\b', text))
    pinned = bool(re.search(r'(?:^|\s)pinned:\s*true\b', text))
    return {
        "title": _pbtxt_unescape(title_match.group(1)) if title_match else "",
        "archived": archived,
        "pinned": pinned,
    }


def replace_pbtxt_title(text: str, new_title: str) -> str:
    escaped = _pbtxt_escape(new_title)
    pattern = re.compile(r'(^|\s)title:"(?:\\.|[^"\\])*"')
    if pattern.search(text):
        return pattern.sub(lambda m: f'{m.group(1)}title:"{escaped}"', text, count=1)
    stripped = text.strip()
    return f'title:"{escaped}" {stripped}' if stripped else f'title:"{escaped}"'


def extract_user_text(raw: str) -> str:
    if not raw:
        return ""
    match = re.search(r"<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>", raw)
    text = match.group(1) if match else raw
    for tag in (
        "ADDITIONAL_METADATA",
        "USER_SETTINGS_CHANGE",
        "SYSTEM_MESSAGE",
        "in-app-browser-context",
        "environment_context",
        "recommended_plugins",
        "skills_instructions",
        "app-context",
    ):
        text = re.sub(rf"<{tag}\b[^>]*>[\s\S]*?</{tag}>", "", text)
    return text.strip()


def clean_assistant_text(raw: str) -> str:
    if not raw:
        return ""
    text = re.sub(r"<SYSTEM_MESSAGE>[\s\S]*?</SYSTEM_MESSAGE>", "", raw)
    return text.strip()


def read_transcript_turns(transcript_path: Path) -> list[dict]:
    """解析 Antigravity transcript.jsonl，仅提取用户显式输入与模型最终回复。"""
    if not transcript_path.is_file():
        return []
    turns: list[dict] = []
    current: dict | None = None
    try:
        lines = transcript_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines:
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        etype = entry.get("type")
        source = entry.get("source")
        step_idx = entry.get("step_index")
        if etype == "USER_INPUT" and source in ("USER_EXPLICIT", None, "USER"):
            raw_content = entry.get("content") or ""
            cleaned = extract_user_text(raw_content)
            current = {
                "id": str(step_idx) if step_idx is not None else str(len(turns)),
                "step_index": step_idx if isinstance(step_idx, int) else len(turns),
                "status": entry.get("status") or "DONE",
                "raw_user_text": cleaned,
                "has_attachments": "<attached_" in raw_content.lower() or "image" in str(entry.get("attachments", "")).lower(),
                "messages": [{"role": "user", "text": cleaned}] if cleaned else [],
            }
            turns.append(current)
        elif etype == "PLANNER_RESPONSE" and current is not None:
            content = entry.get("content")
            if isinstance(content, str) and content.strip() and not entry.get("tool_calls"):
                cleaned = clean_assistant_text(content)
                if cleaned:
                    current["messages"] = [m for m in current["messages"] if m["role"] == "user"]
                    current["messages"].append({"role": "assistant", "text": cleaned})
                    current["assistant_step_index"] = step_idx
    return turns


def _decode_workspace_uris(raw_uris: str) -> list[str]:
    workspaces: list[str] = []
    try:
        parsed = json.loads(raw_uris or "[]")
    except ValueError:
        return workspaces
    if not isinstance(parsed, list):
        return workspaces
    for item in parsed:
        if not isinstance(item, str):
            continue
        if item.startswith("file://"):
            u = urllib.parse.urlparse(item)
            p = urllib.parse.unquote(u.path or "")
            if u.netloc and u.netloc not in ("", "localhost"):
                p = f"//{u.netloc}{p}"
            elif re.match(r"^/[A-Za-z]:[\\/]", p):
                p = p[1:]
            workspaces.append(p)
        else:
            workspaces.append(item)
    return workspaces


class AntigravityBackend:
    """优先走官方本地 ConversationService HTTP+JSON（实时刷新 UI），不可用时降级写 pbtxt。"""

    def __init__(self, data_root: Path | None = None, *, timeout: float = 8.0):
        self.app_dir = data_root or app_data_dir()
        self.ls_address = (os.environ.get("ANTIGRAVITY_LS_ADDRESS") or "").strip()
        self.csrf_token = (os.environ.get("ANTIGRAVITY_CSRF_TOKEN") or "").strip()
        self.timeout = timeout
        self.last_write_backend = "none"

    @property
    def has_rpc(self) -> bool:
        return bool(self.ls_address and self.csrf_token)

    def _rpc(self, method: str, payload: dict) -> dict:
        if not self.has_rpc:
            raise BackendError("缺少 ANTIGRAVITY_LS_ADDRESS 或 ANTIGRAVITY_CSRF_TOKEN")
        url = f"http://{self.ls_address}/product.v1.ConversationService/{method}"
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
                "x-antigravity-csrf-token": self.csrf_token,
            },
        )
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:200]
            raise BackendError(f"ConversationService/{method} HTTP {exc.code}: {detail}") from exc
        except (OSError, ValueError) as exc:
            raise BackendError(f"ConversationService/{method} 连接失败：{exc}") from exc

    def _pbtxt_path(self, conversation_id: str) -> Path:
        return self.app_dir / "annotations" / f"{conversation_id}.pbtxt"

    def _transcript_path(self, conversation_id: str, explicit: str | None = None) -> Path:
        if explicit:
            p = Path(explicit).expanduser()
            if p.is_file():
                return p
        return self.app_dir / "brain" / conversation_id / ".system_generated" / "logs" / "transcript.jsonl"

    def _read_db_meta(self, conversation_id: str) -> dict:
        db_path = self.app_dir / "conversation_summaries.db"
        if not db_path.is_file():
            return {}
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
            try:
                row = conn.execute(
                    "SELECT title, workspace_uris, project_id, parent_conversation_id, nesting_depth "
                    "FROM conversation_summaries WHERE conversation_id = ?",
                    (conversation_id,),
                ).fetchone()
            finally:
                conn.close()
        except sqlite3.Error:
            return {}
        if not row:
            return {}
        return {
            "db_title": row[0] or "",
            "workspaces": _decode_workspace_uris(row[1] or "[]"),
            "project_id": row[2] or "",
            "parent_id": row[3] or "",
            "nesting_depth": int(row[4] or 0),
        }

    def read(
        self,
        conversation_id: str,
        *,
        transcript_path: str | None = None,
        workspace_paths: list[str] | None = None,
        cwd: str | None = None,
    ) -> dict:
        db_meta = self._read_db_meta(conversation_id)
        rpc_conv = None
        read_backend = "pbtxt_fallback"
        if self.has_rpc:
            try:
                rpc_conv = self._rpc("GetConversation", {"conversationId": conversation_id})
                read_backend = "conversation_service"
            except BackendError:
                rpc_conv = None

        anno_path = self._pbtxt_path(conversation_id)
        pbtxt_info = (
            parse_pbtxt_annotation(anno_path.read_text(encoding="utf-8", errors="replace"))
            if anno_path.is_file()
            else {}
        )

        if rpc_conv:
            annotations = rpc_conv.get("annotations") or {}
            metadata = rpc_conv.get("metadata") or {}
            state = rpc_conv.get("state") or {}
            title = annotations.get("title") or ""
            summary = state.get("summary") or ""
            archived = bool(annotations.get("archived", False))
            pinned = bool(annotations.get("pinned", False))
            parent_id = metadata.get("parentConversationId") or db_meta.get("parent_id", "")
            project_id = metadata.get("projectId") or db_meta.get("project_id", "")
            run_state = state.get("runState") or ""
        else:
            title = pbtxt_info.get("title") or db_meta.get("db_title") or ""
            summary = db_meta.get("db_title") or ""
            archived = bool(pbtxt_info.get("archived", False))
            pinned = bool(pbtxt_info.get("pinned", False))
            parent_id = db_meta.get("parent_id", "")
            project_id = db_meta.get("project_id", "")
            run_state = ""

        tpath = self._transcript_path(conversation_id, transcript_path)
        turns = read_transcript_turns(tpath)
        ws = [p for p in (workspace_paths or []) if p] or db_meta.get("workspaces") or ([cwd] if cwd else [])
        return {
            "id": conversation_id,
            "name": title,
            "summary": summary,
            "archived": archived,
            "pinned": pinned,
            "parent_id": parent_id,
            "is_subagent": bool(parent_id) or db_meta.get("nesting_depth", 0) > 0,
            "project_id": project_id,
            "run_state": run_state,
            "cwd": ws[0] if ws else "",
            "workspaces": ws,
            "transcript_path": str(tpath),
            "turns": turns,
            "read_backend": read_backend,
        }

    def list_conversations(
        self,
        project_id: str = "",
        *,
        limit: int = 50,
        include_archived: bool = False,
    ) -> list[dict]:
        items: list[dict] = []
        if self.has_rpc:
            try:
                page_token = ""
                while len(items) < limit:
                    payload: dict = {
                        "pageSize": min(100, max(1, limit - len(items))),
                        "includeArchived": include_archived,
                        "parentConversationId": "",
                    }
                    if project_id:
                        payload["projectId"] = project_id
                    if page_token:
                        payload["pageToken"] = page_token
                    resp = self._rpc("ListConversations", payload)
                    for conv in resp.get("conversations") or []:
                        annotations = conv.get("annotations") or {}
                        metadata = conv.get("metadata") or {}
                        state = conv.get("state") or {}
                        items.append({
                            "id": conv.get("id") or "",
                            "title": annotations.get("title") or "",
                            "summary": state.get("summary") or "",
                            "project_id": metadata.get("projectId") or "",
                            "archived": bool(annotations.get("archived", False)),
                            "pinned": bool(annotations.get("pinned", False)),
                            "update_time": state.get("updateTime") or "",
                            "is_subagent": bool(metadata.get("parentConversationId")),
                        })
                        if len(items) >= limit:
                            break
                    page_token = resp.get("nextPageToken") or ""
                    if not page_token:
                        break
                return items
            except BackendError:
                items = []

        db_path = self.app_dir / "conversation_summaries.db"
        if not db_path.is_file():
            return []
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
            try:
                fetch_limit = max(limit * 2, 100)
                if project_id:
                    rows = conn.execute(
                        "SELECT conversation_id, title, project_id FROM conversation_summaries "
                        "WHERE project_id = ? AND nesting_depth = 0 ORDER BY last_modified_time DESC LIMIT ?",
                        (project_id, fetch_limit),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT conversation_id, title, project_id FROM conversation_summaries "
                        "WHERE nesting_depth = 0 ORDER BY last_modified_time DESC LIMIT ?",
                        (fetch_limit,),
                    ).fetchall()
            finally:
                conn.close()
        except sqlite3.Error:
            return []

        for cid, db_title, pid in rows:
            anno_path = self._pbtxt_path(cid)
            pbtxt_info = (
                parse_pbtxt_annotation(anno_path.read_text(encoding="utf-8", errors="replace"))
                if anno_path.is_file()
                else {}
            )
            archived = bool(pbtxt_info.get("archived", False))
            if archived and not include_archived:
                continue
            items.append({
                "id": cid,
                "title": pbtxt_info.get("title") or db_title or "",
                "summary": db_title or "",
                "project_id": pid or "",
                "archived": archived,
                "pinned": bool(pbtxt_info.get("pinned", False)),
                "update_time": "",
                "is_subagent": False,
            })
            if len(items) >= limit:
                break
        return items

    def list_titles(self, project_id: str = "", *, exclude_id: str = "") -> set[str]:
        titles: set[str] = set()
        for conv in self.list_conversations(project_id, limit=200, include_archived=False):
            if conv.get("id") == exclude_id:
                continue
            title = conv.get("title") or ""
            if title:
                titles.add(title)
        return titles

    def rename(self, conversation_id: str, title: str, *, allow_pbtxt_fallback: bool = True) -> str:
        rpc_error = None
        if self.has_rpc:
            try:
                updated = self._rpc("UpdateConversation", {
                    "conversationId": conversation_id,
                    "annotations": {"title": title},
                })
                got = (updated.get("annotations") or {}).get("title")
                if got == title:
                    self.last_write_backend = "conversation_service"
                    return "conversation_service"
                rpc_error = f"UpdateConversation 返回标题不一致：{got!r}"
            except BackendError as exc:
                rpc_error = str(exc)

        if not allow_pbtxt_fallback:
            raise BackendError(rpc_error or "ConversationService 不可用且已禁用 pbtxt 回退")

        anno_path = self._pbtxt_path(conversation_id)
        anno_path.parent.mkdir(parents=True, exist_ok=True)
        existing = anno_path.read_text(encoding="utf-8", errors="replace") if anno_path.is_file() else ""
        updated_text = replace_pbtxt_title(existing, title)
        fd, tmp_name = tempfile.mkstemp(prefix=".stack-agy-title-", dir=anno_path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(updated_text)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_name, anno_path)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        self.last_write_backend = "pbtxt_fallback"
        return "pbtxt_fallback"
