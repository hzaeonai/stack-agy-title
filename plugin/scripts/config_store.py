"""配置持久化、向后兼容迁移、脱敏与多模型预设（Profiles）管理。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import tempfile

from llm_client import DEFAULT_BASE_URL, DEFAULT_MODEL, DEFAULT_PROVIDER, resolve_api_key

THINKING_MODES = ("default", "off", "low", "medium", "high")

PROFILE_FIELDS = (
    "provider",
    "base_url",
    "api_key",
    "model",
    "thinking_mode",
    "temperature",
    "max_tokens",
    "model_timeout_seconds",
    "use_env_proxy",
)

DEFAULTS = {
    "enabled": True,
    "provider": DEFAULT_PROVIDER,
    "base_url": DEFAULT_BASE_URL,
    "api_key": "",
    "model": DEFAULT_MODEL,
    "thinking_mode": "default",
    "temperature": 0.2,
    "max_tokens": 256,
    "use_env_proxy": True,
    "recent_turns": 5,
    "max_context_chars": 14000,
    "model_timeout_seconds": 30,
    "max_parallel_workers": 2,
    "allow_pbtxt_fallback": True,
    "extra_emojis": [],
}

PROVIDER_TEMPLATES = [
    {
        "id": "deepseek",
        "label": "DeepSeek 官方",
        "provider": "deepseek",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "use_env_proxy": True,
        "requires_api_key": True,
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "provider": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "use_env_proxy": True,
        "requires_api_key": True,
    },
    {
        "id": "openrouter",
        "label": "OpenRouter",
        "provider": "openrouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "deepseek/deepseek-chat",
        "use_env_proxy": True,
        "requires_api_key": True,
    },
    {
        "id": "ollama",
        "label": "本地 Ollama",
        "provider": "ollama",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "use_env_proxy": False,
        "requires_api_key": False,
    },
    {
        "id": "custom",
        "label": "自定义兼容网关",
        "provider": "custom",
        "base_url": "",
        "model": "",
        "use_env_proxy": True,
        "requires_api_key": True,
    },
]


def read_json(path: Path, default=None) -> dict:
    if not path.exists():
        return {} if default is None else default
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("JSON 文件必须是对象")
    return value


def atomic_json(path: Path, value: dict, *, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, filename = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if mode is not None and sys.platform != "win32":
            os.chmod(filename, mode)
        os.replace(filename, path)
    finally:
        if os.path.exists(filename):
            os.unlink(filename)


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "***"
    return f"{value[:3]}***{value[-4:]}"


def normalize_profile_id(raw_id: str | None, fallback_name: str = "", existing_ids: set[str] | None = None) -> str:
    """将预设 ID 规范化为允许字符（字母数字及 -_，最长 48 字符），并在缺省时自动生成唯一 ID。"""
    existing = existing_ids or set()
    candidate = (raw_id or "").strip().lower()
    if candidate:
        slug = re.sub(r"[^a-z0-9_-]+", "-", candidate).strip("-_")
        if not slug:
            slug = "profile"
        return slug[:48]

    base = re.sub(r"[^a-z0-9_-]+", "-", (fallback_name or "").strip().lower()).strip("-_")
    if not base:
        base = "profile"
    base = base[:40]
    if base not in existing:
        return base
    index = 2
    while True:
        cand = f"{base[:36]}-{index}"
        if cand not in existing:
            return cand
        index += 1


def _validate_profile_fields(profile: dict, *, label: str = "预设") -> dict:
    merged = {field: DEFAULTS[field] for field in PROFILE_FIELDS}
    merged.update({k: v for k, v in profile.items() if k in PROFILE_FIELDS and v is not None})

    if not isinstance(merged["use_env_proxy"], bool):
        raise ValueError(f"{label}的 use_env_proxy 必须是布尔值")
    if type(merged["max_tokens"]) is not int or not 64 <= merged["max_tokens"] <= 4096:
        raise ValueError(f"{label}的 max_tokens 必须在 64～4096 之间")
    if type(merged["model_timeout_seconds"]) is not int or not 10 <= merged["model_timeout_seconds"] <= 180:
        raise ValueError(f"{label}的 model_timeout_seconds 必须在 10～180 之间")
    temp = merged["temperature"]
    if not isinstance(temp, (int, float)) or isinstance(temp, bool) or not 0.0 <= float(temp) <= 1.5:
        raise ValueError(f"{label}的 temperature 必须在 0.0～1.5 之间")
    merged["temperature"] = float(temp)

    thinking_mode = merged.get("thinking_mode", "default")
    if not isinstance(thinking_mode, str) or thinking_mode.strip() not in THINKING_MODES:
        raise ValueError(f"{label}的 thinking_mode 必须是 {', '.join(THINKING_MODES)} 之一")
    merged["thinking_mode"] = thinking_mode.strip()

    if not isinstance(merged["provider"], str) or not merged["provider"].strip():
        merged["provider"] = DEFAULT_PROVIDER
    else:
        merged["provider"] = merged["provider"].strip()

    if not isinstance(merged["model"], str) or not merged["model"].strip():
        raise ValueError(f"{label}的 model 不能为空")
    merged["model"] = merged["model"].strip()

    if not isinstance(merged["base_url"], str) or not merged["base_url"].strip():
        raise ValueError(f"{label}的 base_url 不能为空")
    merged["base_url"] = merged["base_url"].strip().rstrip("/")

    if not isinstance(merged.get("api_key"), str):
        raise ValueError(f"{label}的 api_key 必须是字符串")
    merged["api_key"] = merged["api_key"].strip()
    return merged


def _validate_global_fields(config: dict) -> None:
    for bool_key in ("enabled", "allow_pbtxt_fallback", "use_env_proxy"):
        if not isinstance(config[bool_key], bool):
            raise ValueError(f"{bool_key} 必须是布尔值")
    for key, lower, upper in (
        ("recent_turns", 3, 10),
        ("max_context_chars", 3000, 20000),
        ("model_timeout_seconds", 10, 180),
        ("max_parallel_workers", 1, 8),
        ("max_tokens", 64, 4096),
    ):
        if type(config[key]) is not int or not lower <= config[key] <= upper:
            raise ValueError(f"{key} 必须在 {lower}～{upper} 之间")
    temp = config["temperature"]
    if not isinstance(temp, (int, float)) or isinstance(temp, bool) or not 0.0 <= float(temp) <= 1.5:
        raise ValueError("temperature 必须在 0.0～1.5 之间")
    config["temperature"] = float(temp)
    thinking_mode = config.get("thinking_mode", "default")
    if not isinstance(thinking_mode, str) or thinking_mode.strip() not in THINKING_MODES:
        raise ValueError(f"thinking_mode 必须是 {', '.join(THINKING_MODES)} 之一")
    config["thinking_mode"] = thinking_mode.strip()
    if not isinstance(config["model"], str) or not config["model"].strip():
        raise ValueError("model 不能为空")
    if not isinstance(config["base_url"], str) or not config["base_url"].strip():
        raise ValueError("base_url 不能为空")
    if not isinstance(config.get("api_key"), str):
        raise ValueError("api_key 必须是字符串")
    if not isinstance(config.get("extra_emojis"), list) or not all(
        isinstance(item, str) for item in config["extra_emojis"]
    ):
        raise ValueError("extra_emojis 必须是字符串列表")


def _extract_top_profile(raw_config: dict) -> dict:
    validated = _validate_profile_fields(raw_config, label="顶层配置")
    return {
        "id": "default",
        "name": "默认配置",
        **validated,
    }


def _normalize_profiles_map(raw_profiles: object, top_config: dict) -> tuple[dict[str, dict], str]:
    if raw_profiles is None:
        return {"default": _extract_top_profile(top_config)}, "default"

    if not isinstance(raw_profiles, dict):
        raise ValueError("profiles 必须是对象")
    if not raw_profiles:
        return {"default": _extract_top_profile(top_config)}, "default"

    profiles: dict[str, dict] = {}
    for pid, item in raw_profiles.items():
        if not isinstance(pid, str) or not pid.strip() or not isinstance(item, dict):
            raise ValueError("profiles 条目格式无效")
        clean_id = normalize_profile_id(pid)
        fields = _validate_profile_fields(item, label=f"预设 {clean_id}")
        display_name = item.get("name")
        if not isinstance(display_name, str) or not display_name.strip():
            display_name = clean_id
        profiles[clean_id] = {
            "id": clean_id,
            "name": display_name.strip()[:60],
            **fields,
        }

    active = top_config.get("active_profile")
    if not isinstance(active, str) or active not in profiles:
        active = next(iter(profiles))
    return profiles, active


def load_config(root: Path) -> dict:
    """读取并校验配置；旧版单配置会在内存中平滑映射为 default 预设而不改动原文件。"""
    raw = read_json(root / "config.json")
    config = DEFAULTS | raw
    _validate_global_fields(config)
    profiles, active_id = _normalize_profiles_map(raw.get("profiles"), config)
    active_prof = profiles[active_id]
    for field in PROFILE_FIELDS:
        config[field] = active_prof[field]
    config["active_profile"] = active_id
    config["profiles"] = profiles
    return config


def redact_profile(profile: dict, *, is_active: bool = False) -> dict:
    key_in_profile = str(profile.get("api_key") or "").strip()
    effective_key = key_in_profile or (resolve_api_key({"api_key": ""}) if is_active else "")
    source = "profile" if key_in_profile else ("env" if effective_key else "none")
    redacted = {k: v for k, v in profile.items() if k != "api_key"}
    redacted["is_active"] = bool(is_active)
    redacted["api_key_configured"] = bool(effective_key)
    redacted["api_key_source"] = source
    redacted["api_key_masked"] = mask_secret(effective_key)
    return redacted


def redact_config(config: dict) -> dict:
    key_in_cfg = str(config.get("api_key") or "").strip()
    effective_key = resolve_api_key(config)
    source = "config" if key_in_cfg else ("env" if effective_key else "none")
    active_id = str(config.get("active_profile") or "default")
    raw_profiles = config.get("profiles") or {}

    redacted = {k: v for k, v in config.items() if k not in ("api_key", "profiles")}
    redacted["api_key_configured"] = bool(effective_key)
    redacted["api_key_source"] = source
    redacted["api_key_masked"] = mask_secret(effective_key)
    redacted["active_profile"] = active_id
    if isinstance(raw_profiles, dict):
        redacted["profiles"] = [
            redact_profile(prof, is_active=(pid == active_id))
            for pid, prof in raw_profiles.items()
            if isinstance(prof, dict)
        ]
    else:
        redacted["profiles"] = []
    return redacted


def _sync_active_to_top(raw_state: dict, profiles: dict[str, dict], active_id: str) -> dict:
    active_prof = profiles[active_id]
    out = dict(raw_state)
    out["active_profile"] = active_id
    out["profiles"] = profiles
    for field in PROFILE_FIELDS:
        out[field] = active_prof[field]
    return out


def _prepare_mutable_state(root: Path) -> dict:
    """加载当前配置文件为可写结构；若为旧版单配置则迁移生成 default 预设。"""
    current = load_config(root)
    raw = read_json(root / "config.json")
    state = dict(raw)
    for k in ("enabled", "recent_turns", "max_context_chars", "max_parallel_workers", "allow_pbtxt_fallback", "extra_emojis"):
        state.setdefault(k, current[k])
    profiles_copy = {pid: dict(prof) for pid, prof in current["profiles"].items()}
    return _sync_active_to_top(state, profiles_copy, current["active_profile"])


def _persist_state(root: Path, state: dict) -> dict:
    atomic_json(root / "config.json", state, mode=0o600)
    return load_config(root)


def save_profile(root: Path, data: dict, *, activate: bool = False) -> tuple[dict, str]:
    """新增或更新预设；编辑已有预设且未传新 api_key 时保留原密钥。"""
    state = _prepare_mutable_state(root)
    profiles: dict[str, dict] = state["profiles"]
    raw_id = data.get("id") or data.get("profile_id")
    raw_name = str(data.get("name") or "").strip()
    pid = normalize_profile_id(
        str(raw_id) if raw_id else None,
        fallback_name=raw_name,
        existing_ids=set(profiles.keys()),
    )
    existing = profiles.get(pid)

    merged = dict(existing) if existing else {field: DEFAULTS[field] for field in PROFILE_FIELDS}
    merged["id"] = pid
    merged["name"] = (raw_name or (existing.get("name") if existing else "") or pid)[:60]

    for field in ("provider", "base_url", "model", "thinking_mode", "temperature", "max_tokens", "model_timeout_seconds", "use_env_proxy"):
        if field in data and data[field] is not None:
            merged[field] = data[field]

    if data.get("clear_api_key"):
        merged["api_key"] = ""
    elif "api_key" in data and data["api_key"] is not None:
        key_str = str(data["api_key"]).strip()
        if key_str or not existing:
            merged["api_key"] = key_str

    validated = _validate_profile_fields(merged, label=f"预设 {merged['name']}")
    profiles[pid] = {
        "id": pid,
        "name": merged["name"],
        **validated,
    }
    target_active = pid if (activate or state["active_profile"] == pid) else state["active_profile"]
    next_state = _sync_active_to_top(state, profiles, target_active)
    return _persist_state(root, next_state), pid


def switch_profile(root: Path, profile_id: str) -> dict:
    """切换当前激活预设并同步顶层生效字段。"""
    state = _prepare_mutable_state(root)
    profiles: dict[str, dict] = state["profiles"]
    pid = normalize_profile_id(profile_id)
    if pid not in profiles:
        raise ValueError(f"未找到模型预设：{profile_id}")
    next_state = _sync_active_to_top(state, profiles, pid)
    return _persist_state(root, next_state)


def delete_profile(root: Path, profile_id: str) -> dict:
    """删除预设；至少保留一个预设，删除当前激活预设时自动切到剩余第一个。"""
    state = _prepare_mutable_state(root)
    profiles: dict[str, dict] = state["profiles"]
    pid = normalize_profile_id(profile_id)
    if pid not in profiles:
        raise ValueError(f"未找到模型预设：{profile_id}")
    if len(profiles) <= 1:
        raise ValueError("至少需要保留一个模型预设")
    del profiles[pid]
    next_active = state["active_profile"] if state["active_profile"] in profiles else next(iter(profiles))
    next_state = _sync_active_to_top(state, profiles, next_active)
    return _persist_state(root, next_state)


def set_enabled(root: Path, enabled: bool) -> dict:
    if not isinstance(enabled, bool):
        raise ValueError("enabled 必须是布尔值")
    state = _prepare_mutable_state(root)
    state["enabled"] = enabled
    return _persist_state(root, state)


def update_advanced(root: Path, updates: dict) -> dict:
    state = _prepare_mutable_state(root)
    for key in ("recent_turns", "max_context_chars", "max_parallel_workers", "allow_pbtxt_fallback"):
        if key in updates and updates[key] is not None:
            state[key] = updates[key]
    _validate_global_fields(DEFAULTS | state)
    return _persist_state(root, state)


def update_legacy_configure(root: Path, updates: dict) -> dict:
    """兼容旧版 configure 命令：同时更新顶层字段与当前激活预设。"""
    state = _prepare_mutable_state(root)
    active_id = state["active_profile"]
    profiles: dict[str, dict] = state["profiles"]
    active_prof = dict(profiles[active_id])

    for field in ("provider", "base_url", "model", "thinking_mode", "temperature", "max_tokens", "model_timeout_seconds", "use_env_proxy"):
        if field in updates and updates[field] is not None:
            active_prof[field] = updates[field]

    if updates.get("clear_api_key"):
        active_prof["api_key"] = ""
    elif "api_key" in updates and updates["api_key"] is not None:
        active_prof["api_key"] = str(updates["api_key"]).strip()

    if "allow_pbtxt_fallback" in updates and updates["allow_pbtxt_fallback"] is not None:
        state["allow_pbtxt_fallback"] = updates["allow_pbtxt_fallback"]

    validated = _validate_profile_fields(active_prof, label=f"预设 {active_prof.get('name', active_id)}")
    profiles[active_id] = {
        "id": active_id,
        "name": active_prof.get("name") or active_id,
        **validated,
    }
    next_state = _sync_active_to_top(state, profiles, active_id)
    _validate_global_fields(DEFAULTS | next_state)
    return _persist_state(root, next_state)


def build_test_config(root: Path, draft: dict | None = None) -> dict:
    """构造用于连通性测试的配置；表单草稿未传新 Key 时安全复用已有预设密钥。"""
    current = load_config(root)
    profiles = current["profiles"]
    data = draft or {}

    profile_id = data.get("profile_id") or data.get("profileId")
    if isinstance(profile_id, str) and profile_id.strip():
        pid = normalize_profile_id(profile_id)
        if pid not in profiles:
            raise ValueError(f"未找到模型预设：{profile_id}")
        target = dict(profiles[pid])
        return {**current, **target}

    fallback_id = data.get("fallback_profile_id") or data.get("fallbackProfileId") or current["active_profile"]
    fallback_pid = normalize_profile_id(str(fallback_id)) if fallback_id else current["active_profile"]
    base_prof = dict(profiles.get(fallback_pid) or profiles[current["active_profile"]])

    for field in ("provider", "base_url", "model", "thinking_mode", "use_env_proxy", "temperature", "max_tokens", "model_timeout_seconds"):
        if field in data and data[field] is not None:
            base_prof[field] = data[field]

    if data.get("clear_api_key"):
        base_prof["api_key"] = ""
    elif isinstance(data.get("api_key"), str) and data["api_key"].strip():
        base_prof["api_key"] = data["api_key"].strip()

    validated = _validate_profile_fields(base_prof, label="测试配置")
    return {**current, **validated}
