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
        recovered = app_config.load_config(path=self.cfg_path)
        self.assertEqual(recovered["version"], app_config.CONFIG_VERSION)
        self.assertTrue(recovered["sync_profiles"])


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


if __name__ == "__main__":
    unittest.main()
