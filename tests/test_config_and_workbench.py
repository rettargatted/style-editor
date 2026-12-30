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
    def test_evaluate_traffic_light_catches_mage_and_radar_yellow(self) -> None:
        text = " ".join(["Word"] * 100) + "."
        ev = {
            "score_pct": 87,
            "desklib_ai_pct": 4,
            "raid_mage_ai_pct": 1,
            "roberta_ai_pct": 0,
            "modernbert_ai_pct": 0,
            "mage_ai_pct": 100,
            "radar_paraphrase_pct": 41,
        }
        sents = [
            {
                "index": 1,
                "sentence": "A manager matches invoices on Tuesday morning.",
                "ai_pct": 100,
                "grade": "red",
                "reasons": ["MAGE: 100%"],
            }
        ]
        light, repair = server._evaluate_traffic_light(text, "en", ev, sents, app_config.DEFAULT_PROFILE)
        self.assertEqual(light, "yellow")
        self.assertTrue(any("MAGE Longformer" in r for r in repair))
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


if __name__ == "__main__":
    unittest.main()
