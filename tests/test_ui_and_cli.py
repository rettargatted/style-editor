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
        fake_score = {
            "score_pct": 10,
            "issues": [],
            "desklib_ai_pct": 5,
            "raid_mage_ai_pct": 4,
            "roberta_ai_pct": 3,
            "superannotate_ai_pct": 5,
            "modernbert_ai_pct": 4,
            "radar_paraphrase_pct": 6,
        }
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

    def test_chat_stream_bad_options_do_not_leak_job_lock(self) -> None:
        code, raw = self._post(
            "/api/chat-stream",
            {"messages": [{"role": "user", "content": "hi"}], "options": {"temperature": "abc"}},
        )
        self.assertEqual(code, 400)
        self.assertIn("temperature", raw.lower())
        self.assertFalse(ui._job_lock.locked())

        code2, raw2 = self._post(
            "/api/chat-stream",
            {"messages": [{"role": "user", "content": "hi"}], "options": {"top_k": 3.5}},
        )
        self.assertEqual(code2, 400)
        self.assertFalse(ui._job_lock.locked())

        with (
            mock.patch.object(server, "_analyze_ai_score", return_value={"score_pct": 5, "issues": []}),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            code3, _ = self._post("/api/check", {"text": "Follow-up check.", "language": "en"})
        self.assertEqual(code3, 200)

    def test_polish_stream_releases_lock_if_thread_start_fails(self) -> None:
        with mock.patch.object(ui.threading.Thread, "start", side_effect=RuntimeError("no threads")):
            try:
                self._post("/api/polish-stream", {"text": "Draft text.", "language": "en"})
            except Exception:
                pass
        self.assertFalse(ui._job_lock.locked())
        self.assertIsNone(ui._active_cancel_event)

    def test_security_blocks_foreign_host_origin_and_text_plain(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            with mock.patch.dict("os.environ", {"STYLE_EDITOR_CONFIG_PATH": str(cfg_path)}):
                # 1. Foreign Host on GET /api/chats -> 403
                req_host = urllib.request.Request(
                    self.base + "/api/chats",
                    headers={"Host": "evil.example:1234"},
                    method="GET",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_h:
                    urllib.request.urlopen(req_host, timeout=5)
                self.assertEqual(ctx_h.exception.code, 403)

                # 2. Foreign Origin on destructive POSTs -> 403
                for endpoint in ("/api/config", "/api/chats/delete", "/api/update/restart"):
                    req_orig = urllib.request.Request(
                        self.base + endpoint,
                        data=b"{}",
                        headers={"Content-Type": "application/json", "Origin": "https://evil.example"},
                        method="POST",
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx_o:
                        urllib.request.urlopen(req_orig, timeout=5)
                    self.assertEqual(ctx_o.exception.code, 403)

                # 3. text/plain Content-Type -> 415 and config untouched
                req_ct = urllib.request.Request(
                    self.base + "/api/config",
                    data=b'{"chat":{"ollama_base_url":"http://evil.example:11434"}}',
                    headers={"Content-Type": "text/plain"},
                    method="POST",
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx_ct:
                    urllib.request.urlopen(req_ct, timeout=5)
                self.assertEqual(ctx_ct.exception.code, 415)
                self.assertFalse(cfg_path.exists())

                # 4. Non-loopback ollama_base_url -> 400 by default
                code_rem, raw_rem = self._post(
                    "/api/config",
                    {"chat": {"ollama_base_url": "http://evil.example:11434"}},
                )
                self.assertEqual(code_rem, 400)
                self.assertIn("allow-remote-ollama", raw_rem)

                # 5. Normal matching Origin + application/json -> 200 and security headers present
                req_ok = urllib.request.Request(
                    self.base + "/api/config",
                    data=json.dumps({"theme": "dark"}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Origin": self.base},
                    method="POST",
                )
                with urllib.request.urlopen(req_ok, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                    self.assertEqual(resp.headers.get("Referrer-Policy"), "no-referrer")
                    self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
                    self.assertIn("frame-ancestors 'none'", resp.headers.get("Content-Security-Policy", ""))

                with urllib.request.urlopen(self.base + "/", timeout=5) as resp_html:
                    self.assertEqual(resp_html.headers.get("X-Content-Type-Options"), "nosniff")
                    self.assertIn("default-src 'self'", resp_html.headers.get("Content-Security-Policy", ""))

    def test_remote_ollama_allowed_with_flag_and_remote_bind_requires_flag(self) -> None:
        self.assertEqual(ui.main(["--host", "0.0.0.0", "--port", "0"]), 2)
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "config.json"
            httpd = ui.create_server("127.0.0.1", 0, allow_remote_ollama=True)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                with mock.patch.dict("os.environ", {"STYLE_EDITOR_CONFIG_PATH": str(cfg_path)}):
                    req = urllib.request.Request(
                        f"http://127.0.0.1:{port}/api/config",
                        data=json.dumps({"chat": {"ollama_base_url": "http://10.0.0.5:11434"}}).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=5) as resp:
                        self.assertEqual(resp.status, 200)
                        data = json.loads(resp.read().decode("utf-8"))
                        self.assertEqual(data["chat"]["ollama_base_url"], "http://10.0.0.5:11434")
            finally:
                httpd.shutdown()
                httpd.server_close()
                t.join(timeout=2)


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

    def test_cli_non_ready_exits_2_prints_not_ready_stderr_and_meaning_warnings(self) -> None:
        from contextlib import redirect_stderr
        fake_res = {
            "text": "Unfinished draft.",
            "status": "NEEDS_REVIEW",
            "ready": False,
            "not_ready_reason": "высокий процент ИИ (95%)",
            "passes_used": 6,
            "ai_score_after": 95,
            "detector_notes": [],
            "repair_instructions": ["RADAR выше порога"],
            "meaning_warnings": [{"original": "a", "rewritten": "b", "reason": "потеряно отрицание"}],
        }
        out_buf = io.StringIO()
        err_buf = io.StringIO()
        with (
            mock.patch.object(server, "_polish_style_sync", return_value=fake_res),
            redirect_stdout(out_buf),
            redirect_stderr(err_buf),
        ):
            rc = cli.main(["Sample draft", "--lang", "en"])
        self.assertEqual(rc, 2)
        err_lines = [ln for ln in err_buf.getvalue().splitlines() if ln.strip()]
        self.assertTrue(err_lines and err_lines[0].startswith("НЕ ГОТОВО:"), f"Bad stderr: {err_lines}")
        self.assertIn("YELLOW", err_buf.getvalue())
        self.assertNotIn("light=GREEN", err_buf.getvalue())
        self.assertIn("потеряно отрицание", err_buf.getvalue())

    def test_cli_check_uses_server_rules_and_flags_missing_detectors(self) -> None:
        fake_score = {
            "score_pct": 5,
            "issues": [],
            "desklib_ai_pct": 4,
            "raid_mage_ai_pct": None,
            "superannotate_ai_pct": 5,
            "roberta_ai_pct": 3,
            "modernbert_ai_pct": 4,
            "radar_paraphrase_pct": 6,
            "fast_detectgpt_pct": 40,
        }
        buf = io.StringIO()
        with (
            mock.patch.object(server, "_analyze_ai_score", return_value=fake_score),
            mock.patch.object(server, "_release_neural_detectors"),
            redirect_stdout(buf),
        ):
            rc = cli.main(["Sample English text.", "--check", "--lang", "en", "--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertFalse(data["passed"])

        buf_txt = io.StringIO()
        with (
            mock.patch.object(server, "_analyze_ai_score", return_value=fake_score),
            mock.patch.object(server, "_release_neural_detectors"),
            redirect_stdout(buf_txt),
        ):
            cli.main(["Sample English text.", "--check", "--lang", "en"])
        txt = buf_txt.getvalue()
        self.assertIn("SuperAnnotate", txt)
        self.assertIn("Fast-DetectGPT", txt)

    def test_cli_status_expects_9_detectors(self) -> None:
        seven_ready = "\n".join(
            ["Ollama: OK (running on 127.0.0.1:11434)"]
            + [f"Neural AI detector #{i}: READY" for i in range(1, 8)]
            + [f"Neural AI detector #{i}: UNAVAILABLE" for i in range(8, 10)]
        )
        nine_ready = "\n".join(
            ["Ollama: OK (running on 127.0.0.1:11434)"]
            + [f"Neural AI detector #{i}: READY" for i in range(1, 10)]
        )
        with mock.patch.object(server, "check_humanizer_status", return_value=seven_ready), redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["--status"]), 1)
        with mock.patch.object(server, "check_humanizer_status", return_value=nine_ready), redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["--status"]), 0)


if __name__ == "__main__":
    unittest.main()
