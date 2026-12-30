#!/usr/bin/env python3
"""Safe GitHub auto-updater for Verba / style-editor (never overwrites local dev edits or .venv)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

REPO_OWNER = "rettargatted"
REPO_NAME = "style-editor"
BRANCH = "main"
ROOT_DIR = Path(__file__).resolve().parent
COMMIT_STAMP_FILE = ".verba_commit"
SKIP_TOP_LEVEL = {".venv", ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".env"}


def get_local_version(repo_dir: Path | None = None) -> str:
    base = repo_dir or ROOT_DIR
    ver_file = base / "VERSION"
    if ver_file.is_file():
        val = ver_file.read_text(encoding="utf-8").strip()
        if val:
            return val
    return "0.0.0"


def _run_git(args: list[str], cwd: Path, timeout: float = 10.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def is_git_repo(repo_dir: Path | None = None) -> bool:
    base = repo_dir or ROOT_DIR
    return (base / ".git").exists()


def is_git_dirty(repo_dir: Path | None = None) -> bool:
    base = repo_dir or ROOT_DIR
    if not is_git_repo(base):
        return False
    code, out, _ = _run_git(["status", "--porcelain"], base, timeout=5.0)
    return code == 0 and bool(out.strip())


def get_local_sha(repo_dir: Path | None = None) -> str:
    base = repo_dir or ROOT_DIR
    if is_git_repo(base):
        code, out, _ = _run_git(["rev-parse", "HEAD"], base, timeout=5.0)
        if code == 0 and out:
            return out
    stamp = base / COMMIT_STAMP_FILE
    if stamp.is_file():
        return stamp.read_text(encoding="utf-8").strip()
    return ""


def _parse_version(v: str) -> tuple[int, ...]:
    nums: list[int] = []
    for part in str(v).strip().lstrip("v").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        nums.append(int(digits) if digits else 0)
    return tuple(nums) if nums else (0,)


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _http_get_json(url: str, timeout: float = 4.0) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"Verba-{REPO_NAME}",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_get_text(url: str, timeout: float = 4.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": f"Verba-{REPO_NAME}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8").strip()


def check_for_updates(
    repo_dir: Path | None = None,
    timeout: float = 4.0,
) -> dict[str, Any]:
    base = repo_dir or ROOT_DIR
    current_ver = get_local_version(base)
    local_sha = get_local_sha(base)
    git_repo = is_git_repo(base)
    dirty = is_git_dirty(base)
    release_url = f"https://github.com/{REPO_OWNER}/{REPO_NAME}/commits/{BRANCH}"

    try:
        commit_data = _http_get_json(
            f"https://api.github.com/repos/{REPO_OWNER}/{REPO_NAME}/commits/{BRANCH}",
            timeout=timeout,
        )
        remote_sha = str(commit_data.get("sha", "")).strip()
        commit_obj = commit_data.get("commit") or {}
        commit_msg = str(commit_obj.get("message", "")).splitlines()[0][:140]
        commit_date = str(((commit_obj.get("committer") or {}).get("date")) or "")
        try:
            remote_ver = _http_get_text(
                f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{BRANCH}/VERSION",
                timeout=timeout,
            ) or current_ver
        except Exception:
            remote_ver = current_ver
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return {
            "ok": False,
            "offline": True,
            "error": str(exc),
            "current_version": current_ver,
            "remote_version": current_ver,
            "local_sha": local_sha[:7],
            "remote_sha": "",
            "commit_message": "",
            "commit_date": "",
            "update_available": False,
            "is_git_repo": git_repo,
            "is_dirty": dirty,
            "can_auto_update": False,
            "release_url": release_url,
        }

    sha_diff = bool(remote_sha and local_sha and remote_sha != local_sha)
    ver_newer = _parse_version(remote_ver) > _parse_version(current_ver)
    update_available = bool(ver_newer or sha_diff or (remote_sha and not local_sha))
    can_auto = update_available and (not dirty)

    return {
        "ok": True,
        "offline": False,
        "current_version": current_ver,
        "remote_version": remote_ver,
        "local_sha": local_sha[:7],
        "remote_sha": remote_sha[:7],
        "remote_sha_full": remote_sha,
        "commit_message": commit_msg,
        "commit_date": commit_date,
        "update_available": update_available,
        "is_git_repo": git_repo,
        "is_dirty": dirty,
        "can_auto_update": can_auto,
        "release_url": release_url,
    }


def _safe_extract_zip(zip_bytes: bytes, dest_dir: Path) -> int:
    """Safely extract GitHub codeload ZIP archive into dest_dir with anti-zip-slip protection."""
    root_resolved = dest_dir.resolve()
    copied = 0
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            parts = Path(info.filename).parts
            # GitHub archives wrap everything inside "<repo>-<branch>/"
            if len(parts) < 2:
                continue
            rel_parts = parts[1:]
            if not rel_parts or rel_parts[0] in SKIP_TOP_LEVEL:
                continue
            rel_path = Path(*rel_parts)
            target = (root_resolved / rel_path).resolve()
            if root_resolved not in target.parents and target != root_resolved:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            copied += 1
    return copied


def apply_update(
    repo_dir: Path | None = None,
    *,
    allow_dirty: bool = False,
    timeout: float = 30.0,
) -> dict[str, Any]:
    base = repo_dir or ROOT_DIR
    info = check_for_updates(base, timeout=min(timeout, 8.0))
    if not info.get("ok"):
        return {
            "ok": False,
            "updated": False,
            "reason": "offline",
            "message": f"Нет соединения с GitHub: {info.get('error', 'offline')}",
        }
    if not info.get("update_available"):
        return {
            "ok": True,
            "updated": False,
            "reason": "up_to_date",
            "new_version": info["current_version"],
            "new_sha": info["local_sha"],
            "restart_required": False,
            "message": "Установлена последняя версия.",
        }

    prev_sha = get_local_sha(base)[:7]
    req_before = _sha256_file(base / "requirements.txt")
    remote_sha_full = str(info.get("remote_sha_full") or "")

    if is_git_repo(base):
        if is_git_dirty(base) and not allow_dirty:
            return {
                "ok": False,
                "updated": False,
                "reason": "dirty_worktree",
                "message": "Обнаружены локальные правки (dev mode). Автообновление пропущено, чтобы ничего не затереть.",
            }
        code, _, err = _run_git(["fetch", "origin", BRANCH], base, timeout=timeout)
        if code != 0:
            return {"ok": False, "updated": False, "reason": "git_fetch_failed", "message": err or "git fetch failed"}
        code, out, err = _run_git(["pull", "--ff-only", "origin", BRANCH], base, timeout=timeout)
        if code != 0:
            return {"ok": False, "updated": False, "reason": "git_pull_failed", "message": err or out or "git pull failed"}
        new_sha = get_local_sha(base)[:7]
    else:
        zip_url = f"https://codeload.github.com/{REPO_OWNER}/{REPO_NAME}/zip/refs/heads/{BRANCH}"
        try:
            req = urllib.request.Request(zip_url, headers={"User-Agent": f"Verba-{REPO_NAME}"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                zip_bytes = resp.read()
            _safe_extract_zip(zip_bytes, base)
            if remote_sha_full:
                (base / COMMIT_STAMP_FILE).write_text(remote_sha_full + "\n", encoding="utf-8")
            new_sha = remote_sha_full[:7]
        except Exception as exc:
            return {"ok": False, "updated": False, "reason": "zip_update_failed", "message": str(exc)}

    req_after = _sha256_file(base / "requirements.txt")
    deps_updated = False
    if req_after and req_after != req_before and (base / "requirements.txt").is_file():
        try:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-r", str(base / "requirements.txt")],
                cwd=str(base),
                check=False,
                timeout=180.0,
            )
            deps_updated = True
        except Exception:
            pass

    return {
        "ok": True,
        "updated": True,
        "previous_sha": prev_sha,
        "new_sha": new_sha,
        "new_version": get_local_version(base),
        "deps_updated": deps_updated,
        "restart_required": True,
        "message": f"Обновлено до v{get_local_version(base)} ({new_sha}). Перезапустите Verba.",
    }
