"""个人标题分类与格式校验规则。"""
from __future__ import annotations

import re
import unicodedata

DEFAULT_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("🏗️", "架构"),
    ("🧪", "预研"),
    ("💻", "开发"),
    ("📚", "学习"),
    ("📊", "汇报"),
    ("🔍", "调研"),
    ("📝", "文档"),
    ("⚙️", "环境配置"),
    ("🗂️", "知识整理"),
    ("🎨", "设计原型"),
    ("💬", "讨论"),
)
DEFAULT_EMOJIS: tuple[str, ...] = tuple(emoji for emoji, _ in DEFAULT_CATEGORIES)
MAX_TITLE_LENGTH = 60


def build_emoji_aliases(extra_emojis: list[str] | tuple[str, ...] | None = None) -> tuple[tuple[str, ...], dict[str, str]]:
    """返回规范 emoji 列表及变体映射（支持省略 U+FE0F 的匹配）。"""
    ordered: list[str] = []
    aliases: dict[str, str] = {}
    for raw in [*DEFAULT_EMOJIS, *(extra_emojis or ())]:
        emoji = str(raw or "").strip()
        if not emoji:
            continue
        if emoji not in ordered:
            ordered.append(emoji)
        aliases.setdefault(emoji, emoji)
        stripped = emoji.replace("\uFE0F", "")
        if stripped:
            aliases.setdefault(stripped, emoji)
    return tuple(ordered), aliases


def canonicalize_leading_emoji(title: str, extra_emojis: list[str] | tuple[str, ...] | None = None) -> tuple[str, bool]:
    """若标题以合法分类 emoji + 空格开头，规范化变体选择符并返回 (新标题, 是否合法)。"""
    if " " not in title:
        return title, False
    prefix, rest = title.split(" ", 1)
    _, aliases = build_emoji_aliases(extra_emojis)
    canonical = aliases.get(prefix) or aliases.get(prefix.replace("\uFE0F", ""))
    if not canonical:
        return title, False
    return f"{canonical} {rest}", True


def validate_title_text(title: str, extra_emojis: list[str] | tuple[str, ...] | None = None) -> str:
    """严格校验并返回规范化后的单行标题，不合格抛出 ValueError。"""
    if not isinstance(title, str):
        raise ValueError("标题必须是字符串")
    if title != title.strip():
        raise ValueError("标题首尾不能有空白")
    normalized, ok_emoji = canonicalize_leading_emoji(title, extra_emojis)
    if not ok_emoji:
        raise ValueError("标题缺少允许的类别 emoji")
    if not 4 <= len(normalized) <= MAX_TITLE_LENGTH:
        raise ValueError(f"标题长度必须在 4～{MAX_TITLE_LENGTH} 字符之间")
    body = normalized.split(" ", 1)[1]
    if body.count("｜") != 1 or "|" in body:
        raise ValueError("标题必须采用「对象｜目标」结构（恰好一个全角｜，禁用半角|）")
    if any(not part or part != part.strip() for part in body.split("｜")):
        raise ValueError("标题的对象和目标均不能为空，且｜两侧不能有空格")
    allowed, _ = build_emoji_aliases(extra_emojis)
    if (
        not body.strip()
        or any(e in body or e.replace("\uFE0F", "") in body for e in allowed)
        or any(0x1F000 <= ord(c) <= 0x1FAFF or 0x2600 <= ord(c) <= 0x27BF or ord(c) == 0xFE0F for c in body)
    ):
        raise ValueError("标题正文不能包含额外 emoji")
    if any(unicodedata.category(c).startswith("C") for c in normalized):
        raise ValueError("标题包含控制字符")
    if re.search(r"[A-Za-z]:[\\/]|\\\\", normalized):
        raise ValueError("标题不能包含 Windows 绝对路径")
    if any(token in normalized for token in ("\n", "\r", "`", "https://", "http://", "@", "/Users/", "/home/")):
        raise ValueError("标题不能包含换行、反引号、链接或绝对路径")
    lowered = normalized.lower()
    if any(secret in lowered for secret in ("sk-", "apikey-", "api_key=", "bearer ", "ghp_", "github_pat_", "xoxb-")):
        raise ValueError("标题不能包含凭据或密钥前缀")
    return normalized


def validate_candidate(candidate: dict, current_title: str, extra_emojis: list[str] | tuple[str, ...] | None = None) -> dict:
    if not isinstance(candidate, dict) or set(candidate) != {"action", "title", "reason"}:
        raise ValueError("模型输出字段必须恰好为 action/title/reason")
    if candidate["action"] not in ("rename", "keep") or not all(
        isinstance(candidate[k], str) for k in ("title", "reason")
    ):
        raise ValueError("模型输出字段类型无效")
    if candidate["action"] == "keep":
        return {"action": "keep", "title": current_title, "reason": candidate["reason"][:300]}
    clean_title = validate_title_text(candidate["title"], extra_emojis=extra_emojis)
    return {"action": "rename", "title": clean_title, "reason": candidate["reason"][:300]}


def is_formatted_title(title: str, extra_emojis: list[str] | tuple[str, ...] | None = None) -> bool:
    try:
        validate_title_text(title, extra_emojis=extra_emojis)
        return True
    except ValueError:
        return False


def normalize_project_prefix(candidate: dict, context: dict) -> dict:
    """去掉与外层目录精确等价的重复前缀，避免冗余。"""
    hint = re.sub(r"[\W_]+", "", context.get("project_hint", ""))
    if candidate.get("action") != "rename" or not hint or " " not in candidate.get("title", ""):
        return candidate
    emoji, body = candidate["title"].split(" ", 1)
    pattern = r"^" + r"[\s._-]*".join(re.escape(c) for c in hint) + r"\s+(.+)$"
    match = re.match(pattern, body, re.IGNORECASE)
    if not match:
        return candidate
    remaining = match.group(1).strip()
    if len(remaining) < 2 or re.match(r"^(与|和|到|及|→|->|vs\b|to\b)", remaining, re.IGNORECASE):
        return candidate
    return {**candidate, "title": f"{emoji} {remaining}"}
