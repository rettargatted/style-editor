#!/usr/bin/env python3
"""Persistent dual-profile configuration and chat history for Verba / style-editor."""

from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Literal
from urllib.parse import urlparse

try:
    import fcntl  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

CONFIG_VERSION = 1
MAX_CHATS = 200
MAX_MESSAGES_PER_CHAT = 300

_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[str, threading.RLock] = {}
_LOCK_DEPTH: dict[tuple[int, str], int] = {}

DEFAULT_PROFILE: dict[str, Any] = {
    "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
    "model_en": os.getenv("STYLE_EDITOR_MODEL_EN", "hip-llama3-8b:latest"),
    "model_multi": os.getenv(
        "STYLE_EDITOR_MODEL_MULTI",
        "hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M",
    ),
    "keep_alive": "2m",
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
    "temperature": 0.7,
    "top_p": 0.8,
    "top_k": 20,
    "min_p": 0.05,
    "repeat_penalty": 1.05,
    "num_ctx": 8192,
    "num_predict": 4096,
    "seed": 0,
    "keep_alive": "2m",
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


def is_loopback_url(url: str) -> bool:
    """Return True iff url is an http(s) URL pointing strictly to localhost / loopback."""
    try:
        parsed = urlparse(str(url).strip())
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    return host in ("127.0.0.1", "localhost", "::1")


def _get_thread_lock(canonical_key: str) -> threading.RLock:
    with _LOCKS_GUARD:
        lock = _PATH_LOCKS.get(canonical_key)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[canonical_key] = lock
        return lock


@contextmanager
def _file_lock(target: Path) -> Iterator[None]:
    """Re-entrant thread + cross-process exclusive lock for target JSON file."""
    canonical = str(target.resolve())
    tlock = _get_thread_lock(canonical)
    depth_key = (threading.get_ident(), canonical)
    with tlock:
        depth = _LOCK_DEPTH.get(depth_key, 0)
        if depth > 0:
            _LOCK_DEPTH[depth_key] = depth + 1
            try:
                yield
            finally:
                _LOCK_DEPTH[depth_key] = depth
            return

        target.parent.mkdir(parents=True, exist_ok=True)
        lock_path = target.with_name(f"{target.name}.lock")
        fh = open(lock_path, "a+b")
        os_locked = False
        try:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
                os_locked = True
            elif msvcrt is not None:  # pragma: no cover - Windows
                fh.seek(0)
                if fh.tell() == 0:
                    fh.write(b"\0")
                    fh.flush()
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                os_locked = True
            _LOCK_DEPTH[depth_key] = 1
            yield
        finally:
            _LOCK_DEPTH.pop(depth_key, None)
            if os_locked:
                try:
                    if fcntl is not None:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    elif msvcrt is not None:  # pragma: no cover - Windows
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            try:
                fh.close()
            except OSError:
                pass


def _quarantine_corrupt_file(target: Path) -> str:
    """Rename corrupt JSON file so it is never silently overwritten. Returns backup filename."""
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    base_name = f"{target.stem}.повреждён-{stamp}{target.suffix}"
    candidate = target.with_name(base_name)
    counter = 1
    while candidate.exists():
        candidate = target.with_name(f"{target.stem}.повреждён-{stamp}-{counter}{target.suffix}")
        counter += 1
    os.replace(target, candidate)
    return candidate.name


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
            val = raw[key].strip()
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
    if target.is_file():
        bak_path = target.with_name(f"{target.name}.bak")
        try:
            shutil.copy2(target, bak_path)
        except OSError:
            pass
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


def _load_config_unlocked(target: Path) -> tuple[dict[str, Any], str | None]:
    if not target.is_file():
        return default_config(), None
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("config root is not an object")
    except Exception:
        backup = _quarantine_corrupt_file(target)
        return default_config(), backup
    return _sanitize_config(raw), None


def load_config_with_meta(path: str | Path | None = None) -> dict[str, Any]:
    target = get_config_path(path)
    with _file_lock(target):
        cfg, backup = _load_config_unlocked(target)
    return {"config": cfg, "corrupted_backup": backup}


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    return load_config_with_meta(path)["config"]


def save_config(data: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    target = get_config_path(path)
    with _file_lock(target):
        existing, _ = _load_config_unlocked(target)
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
        _atomic_write_json(target, clean)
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
    target = get_config_path(path)
    with _file_lock(target):
        cfg, _ = _load_config_unlocked(target)
        s_key = "chat" if src == "chat" else "mcp"
        d_key = "chat" if dst == "chat" else "mcp"
        cfg[d_key] = copy.deepcopy(cfg[s_key])
        clean = _sanitize_config({**cfg, "source_profile": s_key})
        _atomic_write_json(target, clean)
        return clean


def reset_config(
    profile: Literal["all", "chat", "mcp"] = "all",
    path: str | Path | None = None,
) -> dict[str, Any]:
    target = get_config_path(path)
    with _file_lock(target):
        if profile == "all":
            clean = default_config()
        else:
            cfg, _ = _load_config_unlocked(target)
            key = "chat" if profile == "chat" else "mcp"
            cfg[key] = copy.deepcopy(DEFAULT_PROFILE)
            clean = _sanitize_config({**cfg, "source_profile": key})
        _atomic_write_json(target, clean)
        return clean


def _sanitize_chat_record(raw: Any, warnings: list[str] | None = None) -> dict[str, Any] | None:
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
        valid_msgs = [msg for msg in messages_raw if isinstance(msg, dict)]
        if len(valid_msgs) > MAX_MESSAGES_PER_CHAT and warnings is not None:
            dropped = len(valid_msgs) - MAX_MESSAGES_PER_CHAT
            warnings.append(
                f"Чат «{title}» превысил лимит {MAX_MESSAGES_PER_CHAT} сообщений: старые ({dropped}) обрезаны."
            )
        for msg in valid_msgs[-MAX_MESSAGES_PER_CHAT:]:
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


def _load_chats_unlocked(target: Path) -> tuple[list[dict[str, Any]], str | None, list[str]]:
    if not target.is_file():
        return [], None, []
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("chats root is not a list")
    except Exception:
        backup = _quarantine_corrupt_file(target)
        return [], backup, [f"Повреждённый файл чатов сохранён как {backup}."]
    warnings: list[str] = []
    items: list[dict[str, Any]] = []
    for entry in raw:
        clean = _sanitize_chat_record(entry, warnings=warnings)
        if clean is not None:
            items.append(clean)
    items.sort(key=lambda c: float(c.get("updated_at", 0.0)), reverse=True)
    return items, None, warnings


def _save_chats_unlocked(
    target: Path,
    chats: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    clean_list: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in chats:
        clean = _sanitize_chat_record(entry, warnings=warnings)
        if clean is not None and clean["id"] not in seen:
            seen.add(clean["id"])
            clean_list.append(clean)
    clean_list.sort(key=lambda c: float(c.get("updated_at", 0.0)), reverse=True)
    if len(clean_list) > MAX_CHATS:
        dropped = len(clean_list) - MAX_CHATS
        warnings.append(
            f"Превышен лимит {MAX_CHATS} чатов: самые старые ({dropped}) удалены из истории."
        )
    trimmed = clean_list[:MAX_CHATS]
    _atomic_write_json(target, trimmed)
    return trimmed, warnings


def load_chats_with_meta(path: str | Path | None = None) -> dict[str, Any]:
    target = get_chats_path(path)
    with _file_lock(target):
        items, backup, warnings = _load_chats_unlocked(target)
    return {"chats": items, "corrupted_backup": backup, "warnings": warnings}


def load_chats(path: str | Path | None = None) -> list[dict[str, Any]]:
    return load_chats_with_meta(path)["chats"]


def save_chats_with_meta(
    chats: list[dict[str, Any]],
    path: str | Path | None = None,
) -> dict[str, Any]:
    target = get_chats_path(path)
    with _file_lock(target):
        saved, warnings = _save_chats_unlocked(target, chats)
    return {"chats": saved, "warnings": warnings}


def save_chats(chats: list[dict[str, Any]], path: str | Path | None = None) -> list[dict[str, Any]]:
    return save_chats_with_meta(chats, path)["chats"]


def upsert_chat_with_meta(chat: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    target = get_chats_path(path)
    msg_warnings: list[str] = []
    clean = _sanitize_chat_record(chat, warnings=msg_warnings)
    if clean is None:
        raise ValueError("Invalid chat record: missing id.")
    with _file_lock(target):
        chats, backup, load_warnings = _load_chats_unlocked(target)
        replaced = False
        for idx, existing in enumerate(chats):
            if existing["id"] == clean["id"]:
                chats[idx] = clean
                replaced = True
                break
        if not replaced:
            chats.insert(0, clean)
        _, save_warnings = _save_chats_unlocked(target, chats)
    warnings = list(dict.fromkeys([*load_warnings, *msg_warnings, *save_warnings]))
    return {"chat": clean, "warnings": warnings, "corrupted_backup": backup}


def upsert_chat(chat: dict[str, Any], path: str | Path | None = None) -> dict[str, Any]:
    return upsert_chat_with_meta(chat, path)["chat"]


def delete_chat(chat_id: str, path: str | Path | None = None) -> dict[str, Any] | None:
    target_id = str(chat_id).strip()
    if not target_id:
        return None
    target = get_chats_path(path)
    with _file_lock(target):
        chats, _, _ = _load_chats_unlocked(target)
        removed: dict[str, Any] | None = None
        kept: list[dict[str, Any]] = []
        for item in chats:
            if item["id"] == target_id and removed is None:
                removed = item
            else:
                kept.append(item)
        if removed is not None:
            _save_chats_unlocked(target, kept)
        return removed
