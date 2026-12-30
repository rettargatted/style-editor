#!/usr/bin/env python3
"""Offline unit and integration tests for standalone ui.py and cli.py."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cli  # noqa: E402
import server  # noqa: E402
import ui  # noqa: E402


class TestWebUI(unittest.TestCase):
    def setUp(self) -> None:
        self.httpd = ui.create_server("127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def _post(self, path: str, payload: dict) -> tuple[int, str]:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base + path,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8")

    def test_index_serves_dark_editorial_ui_with_accessible_copy(self) -> None:
        with urllib.request.urlopen(self.base + "/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
        self.assertIn("style-editor", html)
        self.assertIn('<meta name="color-scheme" content="light dark">', html)
        self.assertIn('id="settings-dialog"', html)
        self.assertIn('switch', html)
        self.assertIn('command', html)
        self.assertIn('--copy', html)
        self.assertIn('role="status"', html)

    def test_polish_stream_validation_errors(self) -> None:
        code, body = self._post("/api/polish-stream", {"text": "   ", "language": "auto"})
        self.assertEqual(code, 400)
        self.assertIn("empty", body.lower())

        code, body = self._post("/api/polish-stream", {"text": "a" * (ui.MAX_TEXT_CHARS + 1), "language": "en"})
        self.assertEqual(code, 413)

        code, _ = self._post("/api/polish-stream", {"text": "Hello world", "language": "de"})
        self.assertEqual(code, 400)

    def test_polish_stream_emits_progress_and_result_sse(self) -> None:
        def fake_polish(
            text: str,
            language: str = "auto",
            mode: str = "max",
            progress_cb=None,
            **kwargs,
        ) -> dict:
            if progress_cb:
                progress_cb(1, 5, "EN traj 1/5 round 1/5")
            return {
                "text": "Clean polished output.",
                "ai_score_before": 40,
                "ai_score_after": 0,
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

        with mock.patch.object(server, "_polish_style_sync", side_effect=fake_polish):
            code, raw = self._post("/api/polish-stream", {"text": "Raw draft text.", "language": "en"})
        self.assertEqual(code, 200)
        self.assertIn("event: progress", raw)
        self.assertIn("event: result", raw)
        self.assertIn("Clean polished output.", raw)

    def test_check_endpoint_and_concurrency_lock(self) -> None:
        fake_score = {"score_pct": 10, "issues": [], "desklib_ai_pct": 5}
        with (
            mock.patch.object(server, "_analyze_ai_score", return_value=fake_score),
            mock.patch.object(server, "_release_neural_detectors") as m_rel,
        ):
            code, raw = self._post("/api/check", {"text": "Sample English sentence.", "language": "en"})
        self.assertEqual(code, 200)
        parsed = json.loads(raw)
        self.assertEqual(parsed["score_pct"], 10)
        self.assertTrue(parsed["passed"])
        m_rel.assert_called_once()

        # While another job holds _job_lock, /api/check must fail fast with 409
        ui._job_lock.acquire()
        try:
            code, raw = self._post("/api/check", {"text": "Sample sentence.", "language": "en"})
            self.assertEqual(code, 409)
            self.assertIn("already running", raw.lower())
        finally:
            ui._job_lock.release()


class TestCLI(unittest.TestCase):
    def test_direct_text_arg(self) -> None:
        fake_res = {
            "text": "Rewritten cleanly.",
            "status": "READY",
            "passes_used": 5,
            "ai_score_after": 0,
            "detector_notes": [],
        }
        buf = io.StringIO()
        with (
            mock.patch.object(server, "_polish_style_sync", return_value=fake_res),
            redirect_stdout(buf),
        ):
            rc = cli.main(["Sample draft", "--lang", "en"])
        self.assertEqual(rc, 0)
        self.assertEqual(buf.getvalue().strip(), "Rewritten cleanly.")

    def test_file_input_and_output(self) -> None:
        fake_res = {
            "text": "Polished from file.",
            "status": "READY",
            "passes_used": 3,
            "ai_score_after": 0,
            "detector_notes": [],
        }
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "draft.md"
            out = Path(td) / "clean.md"
            inp.write_text("Original draft content.", encoding="utf-8")
            with mock.patch.object(server, "_polish_style_sync", return_value=fake_res):
                rc = cli.main(["-f", str(inp), "-o", str(out), "--lang", "en"])
            self.assertEqual(rc, 0)
            self.assertEqual(out.read_text(encoding="utf-8").strip(), "Polished from file.")

    def test_check_flag(self) -> None:
        fake_score = {"score_pct": 12, "issues": [], "desklib_ai_pct": 8}
        buf = io.StringIO()
        with (
            mock.patch.object(server, "_analyze_ai_score", return_value=fake_score),
            mock.patch.object(server, "_release_neural_detectors"),
            redirect_stdout(buf),
        ):
            rc = cli.main(["Sample English text.", "--check", "--lang", "en"])
        self.assertEqual(rc, 0)
        self.assertIn("12%", buf.getvalue())

    def test_missing_file_returns_nonzero(self) -> None:
        rc = cli.main(["-f", "/nonexistent/path/draft.txt"])
        self.assertNotEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
