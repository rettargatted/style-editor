#!/usr/bin/env python3
"""Offline tests for config.py dual-profile sync, traffic-light gate, auto-repair, cancel, and Studio UI APIs."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config as app_config  # noqa: E402
import server  # noqa: E402
import ui  # noqa: E402
import updater  # noqa: E402


class TestDualProfileConfig(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.cfg_path = Path(self._td.name) / "config.json"

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_sync_profiles_mirrors_edits_to_both_chat_and_mcp(self) -> None:
        saved = app_config.save_config(
            {
                "sync_profiles": True,
                "source_profile": "chat",
                "chat": {"hip_rounds": 7, "target_mage_pct": 22},
            },
            path=self.cfg_path,
        )
        self.assertTrue(saved["sync_profiles"])
        self.assertEqual(saved["chat"]["hip_rounds"], 7)
        self.assertEqual(saved["mcp"]["hip_rounds"], 7)
        self.assertEqual(saved["mcp"]["target_mage_pct"], 22)

    def test_unsynced_profiles_stay_independent_and_copy_works(self) -> None:
        app_config.save_config(
            {
                "sync_profiles": False,
                "chat": {"hip_rounds": 4, "max_repair_rounds": 1},
                "mcp": {"hip_rounds": 7, "max_repair_rounds": 4},
            },
            path=self.cfg_path,
        )
        self.assertEqual(app_config.get_profile("chat", path=self.cfg_path)["hip_rounds"], 4)
        self.assertEqual(app_config.get_profile("mcp", path=self.cfg_path)["hip_rounds"], 7)

        copied = app_config.copy_profile("mcp", "chat", path=self.cfg_path)
        self.assertEqual(copied["chat"]["hip_rounds"], 7)
        self.assertEqual(copied["chat"]["max_repair_rounds"], 4)

    def test_clamps_bounds_and_recovers_from_corrupt_json(self) -> None:
        saved = app_config.save_config(
            {"chat": {"hip_rounds": 999, "target_cv": 9.9, "target_mage_pct": -50}},
            path=self.cfg_path,
        )
        self.assertEqual(saved["chat"]["hip_rounds"], 8)
        self.assertEqual(saved["chat"]["target_cv"], 0.60)
        self.assertEqual(saved["chat"]["target_mage_pct"], 0)

        self.cfg_path.write_text("{corrupt json!!!", encoding="utf-8")
        meta = app_config.load_config_with_meta(path=self.cfg_path)
        self.assertEqual(meta["config"]["version"], app_config.CONFIG_VERSION)
        self.assertTrue(meta["config"]["sync_profiles"])
        self.assertIsNotNone(meta["corrupted_backup"])
        backup_path = self.cfg_path.parent / meta["corrupted_backup"]
        self.assertTrue(backup_path.is_file())
        self.assertEqual(backup_path.read_text(encoding="utf-8"), "{corrupt json!!!")

    def test_corrupt_chats_quarantined_and_bak_created(self) -> None:
        chats_path = Path(self._td.name) / "chats.json"
        chats_path.write_text("{broken chats!!!", encoding="utf-8")

        meta = app_config.load_chats_with_meta(path=chats_path)
        self.assertEqual(meta["chats"], [])
        self.assertIsNotNone(meta["corrupted_backup"])
        self.assertIn("повреждён", meta["corrupted_backup"])
        quarantined = chats_path.parent / meta["corrupted_backup"]
        self.assertTrue(quarantined.is_file())
        self.assertEqual(quarantined.read_text(encoding="utf-8"), "{broken chats!!!")

        # Saving new chats afterwards must keep quarantined file and create rolling .bak
        app_config.upsert_chat({"id": "c1", "mode": "chat", "title": "First", "updated_at": 1}, path=chats_path)
        app_config.upsert_chat({"id": "c2", "mode": "chat", "title": "Second", "updated_at": 2}, path=chats_path)
        self.assertTrue(quarantined.is_file())
        self.assertTrue((chats_path.parent / "chats.json.bak").is_file())
        bak_data = json.loads((chats_path.parent / "chats.json.bak").read_text(encoding="utf-8"))
        self.assertEqual(len(bak_data), 1)
        self.assertEqual(bak_data[0]["id"], "c1")

    def test_concurrent_20_upsert_chats_all_preserved(self) -> None:
        chats_path = Path(self._td.name) / "chats.json"
        barrier = threading.Barrier(20)
        errors: list[Exception] = []

        def worker(idx: int) -> None:
            try:
                barrier.wait(timeout=5)
                app_config.upsert_chat(
                    {"id": f"chat_{idx}", "mode": "chat", "title": f"Chat {idx}", "updated_at": float(idx)},
                    path=chats_path,
                )
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)

        self.assertEqual(errors, [])
        loaded = app_config.load_chats(path=chats_path)
        self.assertEqual(len(loaded), 20)
        self.assertEqual({c["id"] for c in loaded}, {f"chat_{i}" for i in range(20)})

    def test_chat_and_message_limit_warnings(self) -> None:
        chats_path = Path(self._td.name) / "chats.json"
        many_msgs = [{"role": "user", "content": f"m{i}"} for i in range(305)]
        res = app_config.upsert_chat_with_meta(
            {"id": "big", "mode": "chat", "title": "Big Chat", "messages": many_msgs, "updated_at": 100},
            path=chats_path,
        )
        self.assertEqual(len(res["chat"]["messages"]), app_config.MAX_MESSAGES_PER_CHAT)
        self.assertTrue(any("300" in w for w in res["warnings"]))

        many_chats = [{"id": f"c_{i}", "mode": "chat", "title": f"C{i}", "updated_at": float(i)} for i in range(205)]
        saved_meta = app_config.save_chats_with_meta(many_chats, path=chats_path)
        self.assertEqual(len(saved_meta["chats"]), app_config.MAX_CHATS)
        self.assertTrue(any("200" in w for w in saved_meta["warnings"]))


class TestTrafficLightAndJobControls(unittest.TestCase):
    def test_evaluate_traffic_light_catches_radar_and_superannotate_yellow(self) -> None:
        text = " ".join(["Word"] * 100) + "."
        ev = {
            "score_pct": 87,
            "desklib_ai_pct": 4,
            "raid_mage_ai_pct": 1,
            "superannotate_ai_pct": 48,
            "roberta_ai_pct": 0,
            "modernbert_ai_pct": 0,
            "mage_ai_pct": 100,
            "radar_paraphrase_pct": 41,
        }
        sents = [
            {
                "index": 1,
                "sentence": "A manager matches invoices on Tuesday morning.",
                "ai_pct": 80,
                "grade": "red",
                "reasons": ["RADAR: 41%"],
            }
        ]
        light, repair = server._evaluate_traffic_light(text, "en", ev, sents, app_config.DEFAULT_PROFILE)
        self.assertEqual(light, "yellow")
        self.assertTrue(any("SuperAnnotate" in r for r in repair))
        self.assertTrue(any("RADAR" in r for r in repair))
        self.assertTrue(any("#1" in r for r in repair))

    def test_capture_job_logs_receives_worker_messages(self) -> None:
        seen: list[dict] = []
        with server.capture_job_logs(seen.append):
            server.log.warning("diagnostic test warning")
        self.assertTrue(any("diagnostic test warning" in x["message"] and x["level"] == "WARNING" for x in seen))

    def test_cancel_event_returns_cancelled_status(self) -> None:
        ev = threading.Event()
        ev.set()
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_unload_model"),
        ):
            res = server._polish_style_sync(
                "A simple test sentence in English for cancellation check.",
                language="en",
                cancel_event=ev,
            )
        self.assertEqual(res["status"], "CANCELLED")


class TestStudioWorkbenchAPI(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self._old_env = os.environ.get("STYLE_EDITOR_CONFIG_PATH")
        os.environ["STYLE_EDITOR_CONFIG_PATH"] = str(Path(self._td.name) / "config.json")
        self.httpd = ui.create_server("127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        if self._old_env is None:
            os.environ.pop("STYLE_EDITOR_CONFIG_PATH", None)
        else:
            os.environ["STYLE_EDITOR_CONFIG_PATH"] = self._old_env
        self._td.cleanup()

    def _req(self, method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            headers={"Content-Type": "application/json"} if data else {},
            method=method,
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_config_endpoints_roundtrip_copy_and_reset(self) -> None:
        code, cfg = self._req("GET", "/api/config")
        self.assertEqual(code, 200)
        self.assertTrue(cfg["sync_profiles"])

        code, saved = self._req(
            "POST",
            "/api/config",
            {"sync_profiles": False, "theme": "light", "chat": {"hip_rounds": 4}, "mcp": {"hip_rounds": 6}},
        )
        self.assertEqual(code, 200)
        self.assertFalse(saved["sync_profiles"])
        self.assertEqual(saved["theme"], "light")
        self.assertEqual(saved["chat"]["hip_rounds"], 4)
        self.assertEqual(saved["mcp"]["hip_rounds"], 6)

        code, copied = self._req("POST", "/api/config/copy", {"from": "mcp", "to": "chat"})
        self.assertEqual(code, 200)
        self.assertEqual(copied["chat"]["hip_rounds"], 6)

        code, reset = self._req("POST", "/api/config/reset", {"profile": "all"})
        self.assertEqual(code, 200)
        self.assertTrue(reset["sync_profiles"])
        self.assertEqual(reset["chat"]["hip_rounds"], 5)

    def test_cancel_endpoint_when_idle(self) -> None:
        code, body = self._req("POST", "/api/cancel", {})
        self.assertEqual(code, 200)
        self.assertFalse(body["cancelled"])

    def test_chat_hub_config_and_chats_crud(self) -> None:
        saved = app_config.save_config(
            {
                "chat_hub": {
                    "default_model": "dolphin3:8b",
                    "temperature": 9.9,
                    "top_k": 500,
                    "num_ctx": 512,
                }
            },
            path=Path(self._td.name) / "config.json",
        )
        hub = saved["chat_hub"]
        self.assertEqual(hub["default_model"], "dolphin3:8b")
        self.assertEqual(hub["temperature"], 2.0)
        self.assertEqual(hub["top_k"], 200)
        self.assertEqual(hub["num_ctx"], 1024)

        chats_file = Path(self._td.name) / "chats.json"
        old_chats = os.environ.get("STYLE_EDITOR_CHATS_PATH")
        os.environ["STYLE_EDITOR_CHATS_PATH"] = str(chats_file)
        try:
            chat_obj = {
                "id": "c_test_1",
                "mode": "chat",
                "title": "Test Local Chat",
                "messages": [{"role": "user", "content": "Hello"}],
                "settings": {"model": "dolphin3:8b"},
            }
            code, res = self._req("POST", "/api/chats/save", chat_obj)
            self.assertEqual(code, 200)
            self.assertEqual(res["chat"]["id"], "c_test_1")

            code, listed = self._req("GET", "/api/chats")
            self.assertEqual(code, 200)
            self.assertEqual(len(listed["chats"]), 1)

            code, deleted = self._req("POST", "/api/chats/delete", {"id": "c_test_1"})
            self.assertEqual(code, 200)
            self.assertEqual(deleted["deleted"]["title"], "Test Local Chat")

            code, listed2 = self._req("GET", "/api/chats")
            self.assertEqual(len(listed2["chats"]), 0)

            code, restored = self._req("POST", "/api/chats/restore", deleted["deleted"])
            self.assertEqual(code, 200)
            self.assertEqual(restored["chat"]["id"], "c_test_1")
        finally:
            if old_chats is None:
                os.environ.pop("STYLE_EDITOR_CHATS_PATH", None)
            else:
                os.environ["STYLE_EDITOR_CHATS_PATH"] = old_chats

    def test_models_endpoint_and_chat_stream_sse(self) -> None:
        fake_tags = {
            "models": [
                {
                    "name": "hip-llama3-8b:latest",
                    "size": 9 * 1024 ** 3,
                    "details": {"family": "llama", "parameter_size": "8B", "quantization_level": "Q8_0"},
                },
                {
                    "name": "dolphin3:8b",
                    "size": 5 * 1024 ** 3,
                    "details": {"family": "llama", "parameter_size": "8B", "quantization_level": "Q4_K_M"},
                },
            ]
        }
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value = fake_resp
        fake_resp.__exit__.return_value = False
        fake_resp.read.return_value = json.dumps(fake_tags).encode("utf-8")
        real_urlopen = urllib.request.urlopen
        with mock.patch.object(ui.urllib.request, "urlopen", side_effect=lambda req, timeout=3.0: fake_resp if "11434" in str(getattr(req, "full_url", req)) else real_urlopen(req, timeout=timeout)):
            code, mdata = self._req("GET", "/api/models")
        self.assertEqual(code, 200)
        self.assertEqual(mdata["models"][0]["name"], "dolphin3:8b")
        self.assertTrue(mdata["models"][0]["is_uncensored_hint"])

        stream_lines = [
            json.dumps({"message": {"content": "Hi "}}),
            json.dumps({"message": {"content": "there!"}}),
            json.dumps({"done": True, "eval_count": 10, "eval_duration": 500_000_000, "prompt_eval_count": 5}),
        ]
        fake_stream_resp = mock.MagicMock()
        fake_stream_resp.__enter__.return_value = fake_stream_resp
        fake_stream_resp.__exit__.return_value = False
        fake_stream_resp.raise_for_status.return_value = None
        fake_stream_resp.iter_lines.return_value = iter(stream_lines)

        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.stream.return_value = fake_stream_resp

        data = json.dumps({"model": "dolphin3:8b", "messages": [{"role": "user", "content": "Say hi"}]}).encode("utf-8")
        req = urllib.request.Request(
            self.base + "/api/chat-stream",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with (
            mock.patch.object(ui.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_release_neural_detectors") as m_rel,
        ):
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read().decode("utf-8")
        m_rel.assert_called_once()
        self.assertIn("event: token", raw)
        self.assertIn("there!", raw)
        self.assertIn("event: done", raw)
        self.assertIn('"tok_per_sec": 20.0', raw)

    def test_en_is_all_green_blocks_superannotate_modernbert_and_radar(self) -> None:
        base = {
            "desklib_ai_pct": 4,
            "raid_mage_ai_pct": 1,
            "superannotate_ai_pct": 5,
            "roberta_ai_pct": 0,
            "mage_ai_pct": 100,
            "modernbert_ai_pct": 5,
            "radar_paraphrase_pct": 15,
            "fast_detectgpt_pct": 87,
        }
        # MAGE Longformer and Fast-DetectGPT are diagnostic-only (do NOT block green/READY)
        self.assertTrue(server._en_is_all_green(base, short_en=False, cfg=app_config.DEFAULT_PROFILE))
        self.assertFalse(server._en_is_all_green({**base, "modernbert_ai_pct": 50}, short_en=False, cfg=app_config.DEFAULT_PROFILE))
        self.assertFalse(server._en_is_all_green({**base, "radar_paraphrase_pct": 41}, short_en=False, cfg=app_config.DEFAULT_PROFILE))
        self.assertFalse(server._en_is_all_green({**base, "superannotate_ai_pct": 60}, short_en=False, cfg=app_config.DEFAULT_PROFILE))

    def test_polish_stream_emits_live_console_logs(self) -> None:
        def fake_polish(text, language="auto", mode="max", progress_cb=None, **kwargs):
            server.log.info("SSE live log probe")
            if progress_cb:
                progress_cb(1, 2, "Wave 1/2")
            return {
                "text": "Clean text.",
                "ai_score_before": 50,
                "ai_score_after": 2,
                "passes_used": 5,
                "paragraph_scores": [],
                "detector_notes": [],
                "flagged_sentences": [],
                "sentence_audit": [],
                "all_detectors": {},
                "traffic_light": "green",
                "repair_instructions": [],
                "profile_used": "chat",
                "synced": True,
                "kept_original": [],
                "status": "READY",
            }

        data = json.dumps({"text": "Draft text.", "language": "en"}).encode("utf-8")
        req = urllib.request.Request(
            self.base + "/api/polish-stream",
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with mock.patch.object(server, "_polish_style_sync", side_effect=fake_polish):
            with urllib.request.urlopen(req, timeout=5) as resp:
                raw = resp.read().decode("utf-8")
        self.assertIn("event: log", raw)
        self.assertIn("SSE live log probe", raw)
        self.assertIn("event: result", raw)


class TestGitHubAutoUpdater(unittest.TestCase):
    def test_check_for_updates_offline_is_graceful(self) -> None:
        with mock.patch.object(updater, "_http_get_json", side_effect=OSError("network down")):
            info = updater.check_for_updates()
        self.assertFalse(info["ok"])
        self.assertTrue(info["offline"])
        self.assertFalse(info["update_available"])

    def test_check_for_updates_detects_new_commit_and_protects_dirty_repo(self) -> None:
        fake_commit = {
            "sha": "deadbeef1234567890",
            "commit": {"message": "Release v2.2.0\n\nDetails", "committer": {"date": "2026-12-30T12:00:00Z"}},
        }
        with (
            mock.patch.object(updater, "_http_get_json", return_value=fake_commit),
            mock.patch.object(updater, "_http_get_text", return_value="2.2.0"),
            mock.patch.object(updater, "get_local_version", return_value="2.1.0"),
            mock.patch.object(updater, "get_local_sha", return_value="1111111111111111"),
            mock.patch.object(updater, "is_git_repo", return_value=True),
            mock.patch.object(updater, "is_git_dirty", return_value=True),
        ):
            info = updater.check_for_updates()
            self.assertTrue(info["ok"])
            self.assertTrue(info["update_available"])
            self.assertTrue(info["is_dirty"])
            self.assertFalse(info["can_auto_update"])

            res = updater.apply_update()
            self.assertFalse(res["ok"])
            self.assertEqual(res["reason"], "dirty_worktree")

    def test_no_update_when_local_copy_is_ahead_of_github(self) -> None:
        fake_commit = {"sha": "deadbeef1234567890", "commit": {"message": "Older commit"}}
        with (
            mock.patch.object(updater, "_http_get_json", return_value=fake_commit),
            mock.patch.object(updater, "_http_get_text", return_value="2.1.0"),
            mock.patch.object(updater, "get_local_version", return_value="2.1.0"),
            mock.patch.object(updater, "get_local_sha", return_value="1111111111111111"),
            mock.patch.object(updater, "is_git_repo", return_value=True),
            mock.patch.object(updater, "is_git_dirty", return_value=False),
            mock.patch.object(updater, "_run_git", return_value=(0, "", "")) as run_git,
        ):
            info = updater.check_for_updates()
        self.assertTrue(info["ok"])
        self.assertFalse(info["update_available"])
        self.assertFalse(info["can_auto_update"])
        self.assertIn("--is-ancestor", run_git.call_args.args[0])

    def test_safe_extract_zip_skips_venv_and_blocks_traversal(self) -> None:
        import io as _io
        import zipfile as _zip

        buf = _io.BytesIO()
        with _zip.ZipFile(buf, "w") as zf:
            zf.writestr("style-editor-main/VERSION", "2.9.0\n")
            zf.writestr("style-editor-main/.venv/bad.txt", "skip me")
            zf.writestr("style-editor-main/../../escape.txt", "evil")
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td)
            count = updater._safe_extract_zip(buf.getvalue(), dest)
            self.assertEqual(count, 1)
            self.assertTrue((dest / "VERSION").is_file())
            self.assertFalse((dest / ".venv" / "bad.txt").exists())

    def test_no_update_when_same_version_new_commit(self) -> None:
        fake_commit = {"sha": "deadbeef1234567890", "commit": {"message": "Docs tweak"}}
        with (
            mock.patch.object(updater, "_http_get_json", return_value=fake_commit),
            mock.patch.object(updater, "_http_get_text", return_value="2.1.0"),
            mock.patch.object(updater, "get_local_version", return_value="2.1.0"),
            mock.patch.object(updater, "get_local_sha", return_value="1111111111111111"),
            mock.patch.object(updater, "is_git_repo", return_value=True),
            mock.patch.object(updater, "is_git_dirty", return_value=False),
            mock.patch.object(updater, "_contains_commit", return_value=False),
        ):
            info = updater.check_for_updates()
        self.assertTrue(info["ok"])
        self.assertFalse(info["update_available"])
        self.assertFalse(info["can_auto_update"])

    def _build_zip(self, files: dict[str, str], prefix: str = "style-editor-abc123") -> bytes:
        import io as _io
        import zipfile as _zip

        buf = _io.BytesIO()
        with _zip.ZipFile(buf, "w") as zf:
            for rel, content in files.items():
                zf.writestr(f"{prefix}/{rel}", content)
        return buf.getvalue()

    def test_non_git_dirty_and_legacy_without_manifest_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "VERSION").write_text("2.1.0\n", encoding="utf-8")
            (base / "server.py").write_text("print('local edit')\n", encoding="utf-8")
            fake_commit = {"sha": "abcdef1234567890", "commit": {"message": "Release v2.2.0"}}
            with (
                mock.patch.object(updater, "_http_get_json", return_value=fake_commit),
                mock.patch.object(updater, "_http_get_text", return_value="2.2.0"),
            ):
                # Legacy folder without manifest must be treated as dirty
                info = updater.check_for_updates(base)
                self.assertTrue(info["is_dirty"])
                self.assertFalse(info["can_auto_update"])
                res = updater.apply_update(base)
                self.assertFalse(res["ok"])
                self.assertEqual(res["reason"], "dirty_worktree")
                self.assertEqual((base / "server.py").read_text(encoding="utf-8"), "print('local edit')\n")

                # Folder with manifest and local edit must report exact modified file
                updater._write_manifest(
                    base,
                    "1111111111111111",
                    "2.1.0",
                    {
                        "VERSION": updater._sha256_file(base / "VERSION"),
                        "server.py": "0" * 64,
                    },
                )
                info2 = updater.check_for_updates(base)
                self.assertTrue(info2["is_dirty"])
                self.assertIn("server.py", info2["modified_files"])
                res2 = updater.apply_update(base)
                self.assertFalse(res2["ok"])
                self.assertEqual(res2["reason"], "dirty_worktree")
                self.assertIn("server.py", res2["modified_files"])
                self.assertEqual((base / "server.py").read_text(encoding="utf-8"), "print('local edit')\n")

    def test_non_git_clean_update_exact_sha_deletes_removed_and_keeps_untracked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "VERSION").write_text("2.1.0\n", encoding="utf-8")
            (base / "server.py").write_text("V = 1\n", encoding="utf-8")
            (base / "old_module.py").write_text("OLD = True\n", encoding="utf-8")
            (base / ".venv").mkdir()
            (base / ".venv" / "keep.txt").write_text("venv", encoding="utf-8")
            updater._write_manifest(
                base,
                "1111111111111111",
                "2.1.0",
                updater._collect_tree_hashes(base),
            )
            (base / "notes.txt").write_text("user note", encoding="utf-8")
            remote_sha = "abcdef1234567890"
            new_zip = self._build_zip(
                {
                    "VERSION": "2.2.0\n",
                    "server.py": "V = 2\n",
                    "new_helper.py": "NEW = True\n",
                },
                prefix=f"style-editor-{remote_sha}",
            )
            fake_commit = {"sha": remote_sha, "commit": {"message": "Release v2.2.0"}}
            seen_urls: list[str] = []

            def fake_get_bytes(url: str, timeout: float = 30.0) -> bytes:
                seen_urls.append(url)
                return new_zip

            with (
                mock.patch.object(updater, "_http_get_json", return_value=fake_commit),
                mock.patch.object(updater, "_http_get_text", return_value="2.2.0"),
                mock.patch.object(updater, "_http_get_bytes", side_effect=fake_get_bytes),
            ):
                res = updater.apply_update(base)

            self.assertTrue(res["ok"])
            self.assertTrue(res["updated"])
            self.assertEqual(seen_urls, [f"https://codeload.github.com/{updater.REPO_OWNER}/{updater.REPO_NAME}/zip/{remote_sha}"])
            self.assertEqual((base / "VERSION").read_text(encoding="utf-8").strip(), "2.2.0")
            self.assertEqual((base / "server.py").read_text(encoding="utf-8"), "V = 2\n")
            self.assertTrue((base / "new_helper.py").is_file())
            self.assertFalse((base / "old_module.py").exists())
            self.assertTrue((base / ".venv" / "keep.txt").is_file())
            self.assertTrue((base / "notes.txt").is_file())
            self.assertTrue((base / updater.MANIFEST_FILE).is_file())
            self.assertEqual((base / updater.COMMIT_STAMP_FILE).read_text(encoding="utf-8").strip(), remote_sha)

    def test_non_git_bad_syntax_rejected_before_touching_live_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "VERSION").write_text("2.1.0\n", encoding="utf-8")
            (base / "server.py").write_text("GOOD = 1\n", encoding="utf-8")
            updater._write_manifest(base, "1111111111111111", "2.1.0", updater._collect_tree_hashes(base))
            bad_zip = self._build_zip({"VERSION": "2.2.0\n", "server.py": "def broken(:\n"})
            with (
                mock.patch.object(updater, "_http_get_json", return_value={"sha": "deadbeef1234", "commit": {"message": "bad"}}),
                mock.patch.object(updater, "_http_get_text", return_value="2.2.0"),
                mock.patch.object(updater, "_http_get_bytes", return_value=bad_zip),
            ):
                res = updater.apply_update(base)
            self.assertFalse(res["ok"])
            self.assertEqual(res["reason"], "zip_validation_failed")
            self.assertEqual((base / "server.py").read_text(encoding="utf-8"), "GOOD = 1\n")

    def test_non_git_copy_failure_and_pip_failure_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            (base / "VERSION").write_text("2.1.0\n", encoding="utf-8")
            (base / "server.py").write_text("ORIG = 1\n", encoding="utf-8")
            (base / "requirements.txt").write_text("httpx==0.27.0\n", encoding="utf-8")
            updater._write_manifest(base, "1111111111111111", "2.1.0", updater._collect_tree_hashes(base))
            new_zip = self._build_zip({
                "VERSION": "2.2.0\n",
                "server.py": "NEW = 2\n",
                "extra.py": "X = 3\n",
                "requirements.txt": "httpx==99.0.0\n",
            })

            # 1. Mid-copy failure rolls back completely
            real_copy = updater._apply_copy_file
            calls = {"n": 0}

            def flaky_copy(src: Path, dst: Path) -> None:
                calls["n"] += 1
                if calls["n"] == 2:
                    raise OSError("disk full")
                real_copy(src, dst)

            with (
                mock.patch.object(updater, "_http_get_json", return_value={"sha": "aaaa1111", "commit": {"message": "v2.2.0"}}),
                mock.patch.object(updater, "_http_get_text", return_value="2.2.0"),
                mock.patch.object(updater, "_http_get_bytes", return_value=new_zip),
                mock.patch.object(updater, "_apply_copy_file", side_effect=flaky_copy),
            ):
                res_copy = updater.apply_update(base)
            self.assertFalse(res_copy["ok"])
            self.assertTrue(res_copy["rolled_back"])
            self.assertEqual((base / "VERSION").read_text(encoding="utf-8"), "2.1.0\n")
            self.assertEqual((base / "server.py").read_text(encoding="utf-8"), "ORIG = 1\n")
            self.assertFalse((base / "extra.py").exists())

            # 2. pip failure rolls back completely and does not report deps_updated
            with (
                mock.patch.object(updater, "_http_get_json", return_value={"sha": "bbbb2222", "commit": {"message": "v2.2.0"}}),
                mock.patch.object(updater, "_http_get_text", return_value="2.2.0"),
                mock.patch.object(updater, "_http_get_bytes", return_value=new_zip),
                mock.patch.object(updater, "_install_requirements", return_value=(False, "pip boom")),
            ):
                res_pip = updater.apply_update(base)
            self.assertFalse(res_pip["ok"])
            self.assertEqual(res_pip["reason"], "pip_install_failed")
            self.assertTrue(res_pip["rolled_back"])
            self.assertEqual((base / "VERSION").read_text(encoding="utf-8"), "2.1.0\n")
            self.assertEqual((base / "server.py").read_text(encoding="utf-8"), "ORIG = 1\n")
            self.assertFalse((base / "extra.py").exists())

    def test_restart_endpoint_blocked_while_job_running(self) -> None:
        httpd = ui.create_server("127.0.0.1", 0)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        ui._job_lock.acquire()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/update/restart",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                urllib.request.urlopen(req, timeout=5)
                self.fail("Expected 409 Conflict")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 409)
                self.assertIn("Another job is already running", exc.read().decode("utf-8"))
        finally:
            ui._job_lock.release()
            httpd.shutdown()
            httpd.server_close()
            t.join(timeout=2)

    def test_api_update_check_endpoint(self) -> None:
        httpd = ui.create_server("127.0.0.1", 0)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            with mock.patch.object(
                updater,
                "check_for_updates",
                return_value={"ok": True, "current_version": "2.1.0", "update_available": False},
            ):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/update/check", timeout=5) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(data["ok"])
            self.assertEqual(data["current_version"], "2.1.0")
        finally:
            httpd.shutdown()
            httpd.server_close()
            t.join(timeout=2)

    def test_find_local_modifications_preserves_first_filename_without_truncation(self) -> None:
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td)
            subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=str(repo), check=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=str(repo), check=True)
            (repo / "cli.py").write_text("print('v1')\n", encoding="utf-8")
            (repo / "second file.txt").write_text("hello v1\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=str(repo), check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=str(repo), check=True)
            (repo / "cli.py").write_text("print('v2')\n", encoding="utf-8")
            (repo / "second file.txt").write_text("hello v2\n", encoding="utf-8")
            dirty, files = updater.find_local_modifications(repo)
            self.assertTrue(dirty)
            self.assertEqual(files, ["cli.py", "second file.txt"])


if __name__ == "__main__":
    unittest.main()
