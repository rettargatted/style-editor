#!/usr/bin/env python3
"""Safe GitHub auto-updater for Verba / style-editor (never overwrites local edits or .venv)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import py_compile
import shutil
import subprocess
import sys
import tempfile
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
MANIFEST_FILE = ".verba_manifest.json"
SKIP_TOP_LEVEL = {
    ".venv",
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".env",
    COMMIT_STAMP_FILE,
    MANIFEST_FILE,
}


def get_local_version(repo_dir: Path | None = None) -> str:
    base = repo_dir or ROOT_DIR
    ver_file = base / "VERSION"
    if ver_file.is_file():
        val = ver_file.read_text(encoding="utf-8").strip()
        if val:
            return val
    return "0.0.0"


def _run_git(
    args: list[str],
    cwd: Path,
    timeout: float = 10.0,
    *,
    strip_stdout: bool = True,
) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        out = proc.stdout.strip() if strip_stdout else proc.stdout
        return proc.returncode, out, proc.stderr.strip()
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
    manifest = _load_manifest(base)
    if manifest and isinstance(manifest.get("sha"), str) and manifest["sha"].strip():
        return manifest["sha"].strip()
    stamp = base / COMMIT_STAMP_FILE
    if stamp.is_file():
        return stamp.read_text(encoding="utf-8").strip()
    return ""


def _contains_commit(sha: str, base: Path) -> bool:
    """True when the local checkout already includes this commit (it is up to date or ahead)."""
    if not sha or not is_git_repo(base):
        return False
    code, _, _ = _run_git(["merge-base", "--is-ancestor", sha, "HEAD"], base, timeout=5.0)
    return code == 0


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


def _load_manifest(base: Path) -> dict[str, Any] | None:
    manifest_path = base / MANIFEST_FILE
    if not manifest_path.is_file():
        return None
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        return None
    return data


def _collect_tree_hashes(directory: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    root = directory.resolve()
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if not rel.parts or rel.parts[0] in SKIP_TOP_LEVEL:
            continue
        result[rel.as_posix()] = _sha256_file(path)
    return result


def _write_manifest(base: Path, sha: str, version: str, files: dict[str, str]) -> None:
    payload = {
        "sha": sha,
        "version": version,
        "files": dict(sorted(files.items())),
    }
    manifest_path = base / MANIFEST_FILE
    fd, tmp_name = tempfile.mkstemp(prefix=".verba_manifest_", suffix=".tmp", dir=str(base))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, manifest_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def find_local_modifications(repo_dir: Path | None = None) -> tuple[bool, list[str]]:
    """Return (is_dirty, modified_files) for both git checkouts and non-git installs."""
    base = repo_dir or ROOT_DIR
    if is_git_repo(base):
        code, out, _ = _run_git(["status", "--porcelain", "-z"], base, timeout=5.0, strip_stdout=False)
        if code != 0 or not out:
            return False, []
        files: list[str] = []
        parts = out.split("\0")
        i = 0
        while i < len(parts):
            entry = parts[i]
            i += 1
            if not entry or len(entry) < 4:
                continue
            status = entry[:2]
            files.append(entry[3:])
            if "R" in status or "C" in status:
                i += 1
        return bool(files), files

    manifest = _load_manifest(base)
    if manifest is None:
        return True, ["(no manifest — local install unverified)"]

    modified: list[str] = []
    tracked: dict[str, Any] = manifest["files"]
    for rel_str, expected_hash in sorted(tracked.items()):
        rel = Path(rel_str)
        if rel.is_absolute() or ".." in rel.parts:
            continue
        target = base / rel
        if not target.is_file():
            modified.append(rel_str)
            continue
        actual_hash = _sha256_file(target)
        if str(expected_hash) != actual_hash:
            modified.append(rel_str)
    return bool(modified), modified


def _validate_staging_dir(staging_dir: Path) -> str | None:
    """Validate extracted update before touching the live folder. Returns error message or None."""
    ver_file = staging_dir / "VERSION"
    if not ver_file.is_file():
        return "Downloaded archive is missing VERSION."
    if not ver_file.read_text(encoding="utf-8").strip():
        return "Downloaded archive has an empty VERSION."
    py_files = sorted(staging_dir.rglob("*.py"))
    if not py_files:
        return "Downloaded archive contains no Python files."
    for py_file in py_files:
        try:
            py_compile.compile(str(py_file), doraise=True)
        except py_compile.PyCompileError as exc:
            rel = py_file.relative_to(staging_dir).as_posix()
            return f"Syntax error in {rel}: {exc.msg}"
    return None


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


def _http_get_bytes(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"Verba-{REPO_NAME}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def check_for_updates(
    repo_dir: Path | None = None,
    timeout: float = 4.0,
) -> dict[str, Any]:
    base = repo_dir or ROOT_DIR
    current_ver = get_local_version(base)
    local_sha = get_local_sha(base)
    git_repo = is_git_repo(base)
    if git_repo:
        dirty = is_git_dirty(base)
        _, modified_files = find_local_modifications(base) if dirty else (False, [])
    else:
        dirty, modified_files = find_local_modifications(base)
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
        ver_ref = remote_sha or BRANCH
        try:
            remote_ver = _http_get_text(
                f"https://raw.githubusercontent.com/{REPO_OWNER}/{REPO_NAME}/{ver_ref}/VERSION",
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
            "modified_files": modified_files,
            "can_auto_update": False,
            "release_url": release_url,
        }

    already_contained = bool(remote_sha and git_repo and _contains_commit(remote_sha, base))
    ver_newer = _parse_version(remote_ver) > _parse_version(current_ver)
    update_available = bool(ver_newer and not already_contained)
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
        "modified_files": modified_files,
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
            # GitHub archives wrap everything inside "<repo>-<ref>/"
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


def _install_requirements(base: Path, timeout: float = 180.0) -> tuple[bool, str]:
    req_file = base / "requirements.txt"
    if not req_file.is_file():
        return True, ""
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-r", str(req_file)],
            cwd=str(base),
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f"pip exited with code {proc.returncode}").strip()
        return False, err[:400]
    return True, ""


def _rollback_non_git(
    base: Path,
    backup_dir: Path,
    backed_up_rels: set[str],
    created_rels: set[str],
) -> None:
    for rel_str in sorted(created_rels, reverse=True):
        if rel_str in backed_up_rels:
            continue
        target = base / rel_str
        try:
            if target.is_file() or target.is_symlink():
                target.unlink()
        except OSError:
            pass
    for rel_str in sorted(backed_up_rels):
        src = backup_dir / rel_str
        dst = base / rel_str
        if src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def _apply_copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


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

    prev_full_sha = get_local_sha(base)
    prev_sha = prev_full_sha[:7]
    req_before = _sha256_file(base / "requirements.txt")
    remote_sha_full = str(info.get("remote_sha_full") or "").strip()

    if is_git_repo(base):
        if is_git_dirty(base) and not allow_dirty:
            _, modified_files = find_local_modifications(base)
            return {
                "ok": False,
                "updated": False,
                "reason": "dirty_worktree",
                "modified_files": modified_files,
                "message": "Обнаружены локальные правки (dev mode). Автообновление пропущено, чтобы ничего не затереть.",
            }
        code, _, err = _run_git(["fetch", "origin", BRANCH], base, timeout=timeout)
        if code != 0:
            return {"ok": False, "updated": False, "reason": "git_fetch_failed", "message": err or "git fetch failed"}
        target_ref = remote_sha_full or f"origin/{BRANCH}"
        code, out, err = _run_git(["merge", "--ff-only", target_ref], base, timeout=timeout)
        if code != 0:
            code, out, err = _run_git(["pull", "--ff-only", "origin", BRANCH], base, timeout=timeout)
        if code != 0:
            return {"ok": False, "updated": False, "reason": "git_pull_failed", "message": err or out or "git pull failed"}

        req_after = _sha256_file(base / "requirements.txt")
        deps_updated = False
        if req_after and req_after != req_before and (base / "requirements.txt").is_file():
            pip_ok, pip_err = _install_requirements(base)
            if not pip_ok:
                rolled_back = False
                if prev_full_sha:
                    rb_code, _, _ = _run_git(["reset", "--hard", prev_full_sha], base, timeout=timeout)
                    rolled_back = rb_code == 0
                return {
                    "ok": False,
                    "updated": False,
                    "reason": "pip_install_failed",
                    "rolled_back": rolled_back,
                    "message": f"Ошибка установки зависимостей: {pip_err}",
                }
            deps_updated = True

        new_sha = get_local_sha(base)[:7]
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

    # Non-git install: verify manifest before touching anything, stage & validate, back up, rollback on failure.
    dirty, modified_files = find_local_modifications(base)
    if dirty and not allow_dirty:
        return {
            "ok": False,
            "updated": False,
            "reason": "dirty_worktree",
            "modified_files": modified_files,
            "message": "Обнаружены локальные правки. Автообновление пропущено, чтобы ничего не затереть.",
        }

    archive_ref = remote_sha_full or f"refs/heads/{BRANCH}"
    zip_url = f"https://codeload.github.com/{REPO_OWNER}/{REPO_NAME}/zip/{archive_ref}"
    old_manifest = _load_manifest(base)
    old_tracked = set(old_manifest["files"].keys()) if old_manifest else set()

    with tempfile.TemporaryDirectory(prefix="verba_update_") as td:
        td_path = Path(td)
        staging_dir = td_path / "staging"
        backup_dir = td_path / "backup"
        staging_dir.mkdir()
        backup_dir.mkdir()

        try:
            zip_bytes = _http_get_bytes(zip_url, timeout=timeout)
            _safe_extract_zip(zip_bytes, staging_dir)
        except Exception as exc:
            return {"ok": False, "updated": False, "reason": "zip_update_failed", "rolled_back": False, "message": str(exc)}

        validation_err = _validate_staging_dir(staging_dir)
        if validation_err is not None:
            return {
                "ok": False,
                "updated": False,
                "reason": "zip_validation_failed",
                "rolled_back": False,
                "message": validation_err,
            }

        new_files = _collect_tree_hashes(staging_dir)
        deleted_rels = [rel for rel in sorted(old_tracked) if rel not in new_files]
        rels_to_touch = set(new_files.keys()) | set(deleted_rels) | {MANIFEST_FILE, COMMIT_STAMP_FILE}
        backed_up_rels: set[str] = set()
        created_rels: set[str] = set()

        for rel_str in sorted(rels_to_touch):
            rel = Path(rel_str)
            if rel.is_absolute() or ".." in rel.parts:
                continue
            src = base / rel
            if src.is_file():
                dst = backup_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
                backed_up_rels.add(rel_str)

        try:
            for rel_str in sorted(new_files.keys()):
                rel = Path(rel_str)
                dst = base / rel
                if rel_str not in backed_up_rels:
                    created_rels.add(rel_str)
                _apply_copy_file(staging_dir / rel, dst)

            for rel_str in deleted_rels:
                rel = Path(rel_str)
                if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] in SKIP_TOP_LEVEL:
                    continue
                target = base / rel
                if target.is_file() or target.is_symlink():
                    target.unlink()

            new_ver = get_local_version(base)
            if MANIFEST_FILE not in backed_up_rels:
                created_rels.add(MANIFEST_FILE)
            _write_manifest(base, remote_sha_full, new_ver, new_files)
            if remote_sha_full:
                if COMMIT_STAMP_FILE not in backed_up_rels:
                    created_rels.add(COMMIT_STAMP_FILE)
                (base / COMMIT_STAMP_FILE).write_text(remote_sha_full + "\n", encoding="utf-8")
        except Exception as exc:
            _rollback_non_git(base, backup_dir, backed_up_rels, created_rels)
            return {
                "ok": False,
                "updated": False,
                "reason": "zip_update_failed",
                "rolled_back": True,
                "message": str(exc),
            }

        req_after = _sha256_file(base / "requirements.txt")
        deps_updated = False
        if req_after and req_after != req_before and (base / "requirements.txt").is_file():
            pip_ok, pip_err = _install_requirements(base)
            if not pip_ok:
                _rollback_non_git(base, backup_dir, backed_up_rels, created_rels)
                return {
                    "ok": False,
                    "updated": False,
                    "reason": "pip_install_failed",
                    "rolled_back": True,
                    "message": f"Ошибка установки зависимостей: {pip_err}",
                }
            deps_updated = True

    new_sha = remote_sha_full[:7]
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
