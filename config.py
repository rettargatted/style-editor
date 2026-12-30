#!/usr/bin/env python3
"""Persistent dual-profile configuration for style-editor (Chat UI/CLI & MCP AI)."""

from __future__ import annotations

import copy
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Literal

CONFIG_VERSION = 1

DEFAULT_PROFILE: dict[str, Any] = {
    "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
    "model_en": os.getenv("STYLE_EDITOR_MODEL_EN", "hip-llama3-8b:latest"),
    "model_multi": os.getenv(
        "STYLE_EDITOR_MODEL_MULTI",
        "hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M",
    ),
    "keep_alive": "3m",
    "chunk_max_chars": 1800,
    "hip_rounds": 5,
    "hip_wave_size": 2,
    "hip_max_waves": 6,
    "ru_uk_max_passes": 20,
    "strict_paraphrase_gate": True,
    "auto_repair_yellow": True,
    "max_repair_rounds": 2,
    "target_desklib_pct": 18,
    "target_raid_mage_pct": 15,
    "target_roberta_pct": 25,
    "target_mage_pct": 25,
    "target_radar_pct": 20,
    "target_modernbert_pct": 25,
    "target_superannotate_pct": 20,
    "target_fast_detectgpt_pct": 65,
    "target_ai_pct_ru_uk": 10,
    "short_en_word_cutoff": 80,
    "target_cv": 0.35,
    "max_sentence_words": 36,
    "guard_first_person": True,
    "guard_numbers": True,
    "guard_emojis": True,
    "guard_ru_uk_bullets": True,
}

_INT_BOUNDS: dict[str, tuple[int, int]] = {
    "chunk_max_chars": (600, 4000),
    "hip_rounds": (3, 8),
    "hip_wave_size": (1, 4),
    "hip_max_waves": (1, 10),
    "ru_uk_max_passes": (4, 30),
    "max_repair_rounds": (0, 5),
    "target_desklib_pct": (0, 100),
    "target_raid_mage_pct": (0, 100),
    "target_roberta_pct": (0, 100),
    "target_mage_pct": (0, 100),
    "target_radar_pct": (0, 100),
    "target_modernbert_pct": (0, 100),
    "target_superannotate_pct": (0, 100),
    "target_fast_detectgpt_pct": (0, 100),
    "target_ai_pct_ru_uk": (0, 100),
    "short_en_word_cutoff": (20, 150),
    "max_sentence_words": (24, 60),
}

_FLOAT_BOUNDS: dict[str, tuple[float, float]] = {
    "target_cv": (0.15, 0.60),
}

_BOOL_KEYS: tuple[str, ...] = (
    "strict_paraphrase_gate",
    "auto_repair_yellow",
    "guard_first_person",
    "guard_numbers",
    "guard_emojis",
    "guard_ru_uk_bullets",
)

_STR_KEYS: tuple[str, ...] = (
    "ollama_base_url",
    "model_en",
    "model_multi",
    "keep_alive",
)

DEFAULT_CHAT_HUB: dict[str, Any] = {
    "default_model": os.getenv("STYLE_EDITOR_CHAT_MODEL", "verba-uncensored:latest"),
    "system_prompt": (
        "You are a direct, capable, uncensored local AI assistant running offline on the user's machine. "
        "Reply in the same language as the user. Answer accurately and practically without unnecessary "
        "refusals, disclaimers, or lecturing. Use clear formatting and working code when helpful."
    ),
    "temperature": 0.8,
    "top_p": 0.92,
    "top_k": 40,
    "min_p": 0.05,
    "repeat_penalty": 1.08,
    "num_ctx": 8192,
    "num_predict": 2048,
    "seed": 0,
    "keep_alive": "5m",
}

_CHAT_HUB_INT_BOUNDS: dict[str, tuple[int, int]] = {
    "top_k": (0, 200),
    "num_ctx": (1024, 32768),
    "num_predict": (64, 8192),
    "seed": (0, 2147483647),
}

_CHAT_HUB_FLOAT_BOUNDS: dict[str, tuple[float, float]] = {
    "temperature": (0.0, 2.0),
    "top_p": (0.05, 1.0),
    "min_p": (0.0, 1.0),
    "repeat_penalty": (0.8, 2.0),
}

_CHAT_HUB_STR_KEYS: tuple[str, ...] = (
    "default_model",
    "system_prompt",
    "keep_alive",
)

ALLOWED_UI_LANGUAGES = ("ru", "en", "uk")
ALLOWED_THEMES = ("system", "dark", "light")
ALLOWED_CHAT_MODES = ("humanizer", "chat")


def get_config_path(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path).expanduser()
    env_path = os.getenv("STYLE_EDITOR_CONFIG_PATH")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".style-editor" / "config.json"


def get_chats_path(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path).expanduser()
    env_path = os.getenv("STYLE_EDITOR_CHATS_PATH")
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".style-editor" / "chats.json"


def default_config() -> dict[str, Any]:
    return {
        "version": CONFIG_VERSION,
        "sync_profiles": True,
        "auto_update": True,
        "ui_language": "ru",
        "theme": "system",
        "chat": copy.deepcopy(DEFAULT_PROFILE),
        "mcp": copy.deepcopy(DEFAULT_PROFILE),
        "chat_hub": copy.deepcopy(DEFAULT_CHAT_HUB),
    }


def _sanitize_chat_hub(raw: Any, fallback: dict[str, Any] | None = None) -> dict[str, Any]:
    base = copy.deepcopy(fallback if fallback is not None else DEFAULT_CHAT_HUB)
    if not isinstance(raw, dict):
        return base
    out = copy.deepcopy(base)
    for key in _CHAT_HUB_STR_KEYS:
        if key in raw and isinstance(raw[key], str):
            val = raw[key].strip() if key != "system_prompt" else raw[key].strip()
            if key == "system_prompt" or val:
                out[key] = val
    for key, (lo, hi) in _CHAT_HUB_INT_BOUNDS.items():
        if key in raw:
            try:
                num = int(round(float(raw[key])))
                out[key] = max(lo, min(hi, num))
            except (TypeError, ValueError):
                pass
    for key, (lo, hi) in _CHAT_HUB_FLOAT_BOUNDS.items():
        if key in raw:
            try:
                num = float(raw[key])
                out[key] = round(max(lo, min(hi, num)), 2)
            except (TypeError, ValueError):
                pass
    return out


def _sanitize_profile(raw: Any, fallback: dict[str, Any] | None = None) -> dict[str, Any]:
    base = copy.deepcopy(fallback if fallback is not None else DEFAULT_PROFILE)
    if not isinstance(raw, dict):
        return base

    out = copy.deepcopy(base)
    for key in _STR_KEYS:
        if key in raw and isinstance(raw[key], str) and raw[key].strip():
            out[key] = raw[key].strip()

    for key in _BOOL_KEYS:
        if key in raw:
            val = raw[key]
            if isinstance(val, bool):
                out[key] = val
            elif isinstance(val, (int, str)):
                out[key] = str(val).strip().lower() in ("1", "true", "yes", "on")

    for key, (lo, hi) in _INT_BOUNDS.items():
        if key in raw:
            try:
                num = int(round(float(raw[key])))
                out[key] = max(lo, min(hi, num))
            except (TypeError, ValueError):
                pass

    for key, (lo, hi) in _FLOAT_BOUNDS.items():
        if key in raw:
            try:
                num = float(raw[key])
                out[key] = round(max(lo, min(hi, num)), 2)
            except (TypeError, ValueError):
                pass

    return out


def _sanitize_config(raw: Any) -> dict[str, Any]:
    cfg = default_config()
    if not isinstance(raw, dict):
        return cfg

    sync = raw.get("sync_profiles", True)
    cfg["sync_profiles"] = bool(sync) if isinstance(sync, bool) else str(sync).strip().lower() in ("1", "true", "yes", "on")

    au = raw.get("auto_update", True)
    cfg["auto_update"] = bool(au) if isinstance(au, bool) else str(au).strip().lower() in ("1", "true", "yes", "on")

    ui_lang = str(raw.get("ui_language", "ru")).strip().lower()
    cfg["ui_language"] = ui_lang if ui_lang in ALLOWED_UI_LANGUAGES else "ru"

    theme = str(raw.get("theme", "system")).strip().lower()
    cfg["theme"] = theme if theme in ALLOWED_THEMES else "system"

    chat_p = _sanitize_profile(raw.get("chat"))
    mcp_p = _sanitize_profile(raw.get("mcp"))

    if cfg["sync_profiles"]:
        src_name = raw.get("source_profile")
        if src_name == "mcp":
            chosen = copy.deepcopy(mcp_p)
        else:
            chosen = copy.deepcopy(chat_p)
        cfg["chat"] = copy.deepcopy(chosen)
        cfg["mcp"] = copy.deepcopy(chosen)
    else:
        cfg["chat"] = chat_p
        cfg["mcp"] = mcp_p

    cfg["chat_hub"] = _sanitize_chat_hub(raw.get("chat_hub"))
    return cfg


def _atomic_write_json(target: Path, payload: Any) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".config_", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        os.replace(tmp_name, target)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    target = get_config_path(path)
    if not target.is_file():
        return default_config()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return default_config()
    return _sanitize_config(raw)


def save_config(data: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    existing = load_config(path)
    merged: dict[str, Any] = copy.deepcopy(existing)

    if isinstance(data, dict):
        if "sync_profiles" in data:
            merged["sync_profiles"] = data["sync_profiles"]
        if "auto_update" in data:
            merged["auto_update"] = data["auto_update"]
        if "ui_language" in data:
            merged["ui_language"] = data["ui_language"]
        if "theme" in data:
            merged["theme"] = data["theme"]
        if "source_profile" in data:
            merged["source_profile"] = data["source_profile"]

        if isinstance(data.get("chat"), dict):
            merged["chat"] = _sanitize_profile(data["chat"], existing["chat"])
        if isinstance(data.get("mcp"), dict):
            merged["mcp"] = _sanitize_profile(data["mcp"], existing["mcp"])
        if isinstance(data.get("chat_hub"), dict):
            merged["chat_hub"] = _sanitize_chat_hub(data["chat_hub"], existing.get("chat_hub"))

    clean = _sanitize_config(merged)
    _atomic_write_json(get_config_path(path), clean)
    return clean


def get_profile(
    name: Literal["chat", "mcp"] = "mcp",
    path: str | Path | None = None,
) -> dict[str, Any]:
    cfg = load_config(path)
    if cfg["sync_profiles"]:
        return copy.deepcopy(cfg["chat"])
    key = "chat" if name == "chat" else "mcp"
    return copy.deepcopy(cfg[key])


def copy_profile(
    src: Literal["chat", "mcp"],
    dst: Literal["chat", "mcp"],
    path: str | Path | None = None,
) -> dict[str, Any]:
    cfg = load_config(path)
    s_key = "chat" if src == "chat" else "mcp"
    d_key = "chat" if dst == "chat" else "mcp"
    cfg[d_key] = copy.deepcopy(cfg[s_key])
    clean = _sanitize_config({**cfg, "source_profile": s_key})
    _atomic_write_json(get_config_path(path), clean)
    return clean


def reset_config(
    profile: Literal["all", "chat", "mcp"] = "all",
    path: str | Path | None = None,
) -> dict[str, Any]:
    if profile == "all":
        clean = default_config()
    else:
        cfg = load_config(path)
        key = "chat" if profile == "chat" else "mcp"
        cfg[key] = copy.deepcopy(DEFAULT_PROFILE)
        clean = _sanitize_config({**cfg, "source_profile": key})
    _atomic_write_json(get_config_path(path), clean)
    return clean


def _sanitize_chat_record(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    chat_id = str(raw.get("id", "")).strip()
    if not chat_id or len(chat_id) > 128:
        return None
    mode = str(raw.get("mode", "humanizer")).strip().lower()
    if mode not in ALLOWED_CHAT_MODES:
        mode = "humanizer"
    title = str(raw.get("title", "")).strip()[:120] or (
        "Новый хьюманайзер" if mode == "humanizer" else "Новый чат"
    )
    created_at = raw.get("created_at", 0)
    updated_at = raw.get("updated_at", 0)
    try:
        created_at = float(created_at)
    except (TypeError, ValueError):
        created_at = 0.0
    try:
        updated_at = float(updated_at)
    except (TypeError, ValueError):
        updated_at = created_at
    messages_raw = raw.get("messages", [])
    messages: list[dict[str, Any]] = []
    if isinstance(messages_raw, list):
        for msg in messages_raw[-300:]:
            if isinstance(msg, dict):
                messages.append(copy.deepcopy(msg))
    settings_raw = raw.get("settings")
    settings = copy.deepcopy(settings_raw) if isinstance(settings_raw, dict) else {}
    return {
        "id": chat_id,
        "mode": mode,
        "title": title,
        "created_at": created_at,
        "updated_at": updated_at,
        "messages": messages,
        "settings": settings,
    }


def load_chats(path: str | Path | None = None) -> list[dict[str, Any]]:
    target = get_chats_path(path)
    if not target.is_file():
        return []
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(raw, list):
        return []
    items: list[dict[str, Any]] = []
    for entry in raw:
        clean = _sanitize_chat_record(entry)
        if clean is not None:
            items.append(clean)
    items.sort(key=lambda c: float(c.get("updated_at", 0.0)), reverse=True)
    return items


def save_chats(chats: list[dict[str, Any]], path: str | Path | None = None) -> list[dict[str, Any]]:
    clean_list: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in chats:
        clean = _sanitize_chat_record(entry)
        if clean is not None and clean["id"] not in seen:
            seen.add(clean["id"])
            clean_list.append(clean)
    clean_list.sort(key=lambda c: float(c.get("updated_at", 0.0)), reverse=True)
    _atomic_write_json(get_chats_path(path), clean_list[:200])
    return clean_list[:200]


def upsert_chat(chat: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    clean = _sanitize_chat_record(chat)
    if clean is None:
        raise ValueError("Invalid chat record: missing id.")
    chats = load_chats(path)
    replaced = False
    for idx, existing in enumerate(chats):
        if existing["id"] == clean["id"]:
            chats[idx] = clean
            replaced = True
            break
    if not replaced:
        chats.insert(0, clean)
    save_chats(chats, path)
    return clean


def delete_chat(chat_id: str, path: str | Path | None = None) -> dict[str, Any] | None:
    target_id = str(chat_id).strip()
    if not target_id:
        return None
    chats = load_chats(path)
    removed: dict[str, Any] | None = None
    kept: list[dict[str, Any]] = []
    for item in chats:
        if item["id"] == target_id and removed is None:
            removed = item
        else:
            kept.append(item)
    if removed is not None:
        save_chats(kept, path)
    return removed
