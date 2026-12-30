#!/usr/bin/env python3
"""Offline unit tests for style-editor MCP schema, any-length humanization, and semantic/style guards."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server  # noqa: E402


class TestMCPSchema(unittest.TestCase):
    def test_expected_tools_registered_without_ctx_leak(self) -> None:
        tools = asyncio.run(server.mcp.list_tools())
        names = {t.name for t in tools}
        self.assertEqual(
            names,
            {"polish_style", "check_ai_score", "check_humanizer_status"},
        )
        polish = next(t for t in tools if t.name == "polish_style")
        props = polish.input_schema.get("properties", {})
        self.assertIn("text", props)
        self.assertNotIn("ctx", props)


class TestAnyLengthHumanization(unittest.TestCase):
    def test_short_ru_is_humanized_not_bypassed(self) -> None:
        orig = "Набор правил ставится за 2 минуты."
        rewritten = "Правила устанавливаются за 2 минуты без лишних шагов."
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_ollama_chat", return_value=rewritten) as m_chat,
            mock.patch.object(server, "_unload_model"),
            mock.patch.object(
                server,
                "_analyze_ai_score",
                return_value={"score_pct": 0, "issues": [], "flagged_sentences": []},
            ),
        ):
            res = server._polish_style_sync(orig, language="ru", mode="max")

        m_chat.assert_called()
        self.assertEqual(res["text"], rewritten)
        self.assertIn("2", res["text"])
        self.assertEqual(res["status"], "READY")

    def test_short_en_is_humanized_not_bypassed(self) -> None:
        orig = "The setup script finishes in 2 minutes and keeps settings safe."
        variants = [
            "The setup script runs in 2 minutes and keeps your settings safe.",
            "Your settings remain safe while this setup script finishes in 2 minutes.",
            "In 2 minutes, the setup script finishes and keeps all settings safe.",
            "This setup script wraps up in 2 minutes and keeps settings safe.",
            "The setup script finishes in just 2 minutes, keeping settings safe.",
        ]
        rewritten = variants[-1]
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_rewrite_en_hip", side_effect=variants) as m_hip,
            mock.patch.object(server, "_unload_model"),
            mock.patch.object(server, "_desklib_ai_score_en", return_value=0),
            mock.patch.object(
                server,
                "_analyze_ai_score",
                return_value={
                    "score_pct": 0,
                    "issues": [],
                    "flagged_sentences": [],
                    "raid_mage_ai_pct": 0,
                    "mage_ai_pct": 0,
                    "modernbert_ai_pct": 0,
                    "radar_paraphrase_pct": 0,
                    "roberta_ai_pct": 0,
                    "desklib_ai_pct": 0,
                },
            ),
        ):
            res = server._polish_style_sync(orig, language="en", mode="max")

        self.assertGreaterEqual(m_hip.call_count, 5)
        self.assertEqual(res["text"], rewritten)
        self.assertIn("2", res["text"])
        self.assertEqual(res["status"], "READY")

    def test_en_rhythm_ok_handles_short_and_long_differently(self) -> None:
        short = "Setup wraps up in 2 minutes. Your config stays untouched."
        ok_short, _, _, _, n_short = server._en_rhythm_ok(short, accepted_rounds=5, target_accepted=5)
        self.assertEqual(n_short, 2)
        self.assertTrue(ok_short)

        # 3+ sentences / >=35 words with flat uniform lengths must fail CV check
        flat = (
            "The system checks each input sentence carefully during every single processing cycle before output. "
            "The engine rewrites each input paragraph carefully during every single processing cycle before output. "
            "The server audits each input passage carefully during every single processing cycle before output."
        )
        ok_flat, cv_flat, _, _, n_flat = server._en_rhythm_ok(flat, accepted_rounds=5, target_accepted=5)
        self.assertGreaterEqual(n_flat, 3)
        self.assertGreaterEqual(len(flat.split()), 35)
        self.assertLess(cv_flat, server.EN_TARGET_CV)
        self.assertFalse(ok_flat)

    def test_prose_list_humanized_while_short_checklist_passthrough(self) -> None:
        prose_list = (
            "- Automated local checks preserve exact numbers and technical identifiers across every rewrite.\n"
            "- Isolated code blocks remain completely untouched during iterative language model passes."
        )
        self.assertFalse(server._is_passthrough_block(prose_list))
        items = server._split_prose_list(prose_list)
        self.assertIsNotNone(items)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0][0], "- ")

        short_checklist = "- Install Python\n- Start Ollama\n- Run tests"
        self.assertTrue(server._is_passthrough_block(short_checklist))


class TestFactProtection(unittest.TestCase):
    def test_blocks_dropped_digit_two_to_couple(self) -> None:
        orig = "Набор правил ставится за 2 минуты без сложной настройки."
        rew = "Набор правил ставится за пару минут без сложной настройки."
        problem = server._fact_problem(orig, rew)
        self.assertIsNotNone(problem)
        self.assertIn("2", problem)

    def test_allows_exact_spelled_out_number(self) -> None:
        orig = "Набор правил ставится за 2 минуты без сложной настройки."
        rew = "Набор правил ставится за две минуты без сложной настройки."
        self.assertIsNone(server._fact_problem(orig, rew))

    def test_blocks_changed_percentage(self) -> None:
        orig = "Manual updates dropped by 14% after deployment."
        rew = "Manual updates dropped by 15% after deployment."
        self.assertIsNotNone(server._fact_problem(orig, rew))

    def test_blocks_added_emojis_and_emoticons(self) -> None:
        orig = "The pipeline keeps every figure accurate and readable."
        self.assertIsNotNone(server._fact_problem(orig, orig + " 🔥"))
        self.assertIsNotNone(server._fact_problem(orig, orig + " :)"))


class TestOutputSanityGuards(unittest.TestCase):
    def test_blocks_hallucinated_first_person_en(self) -> None:
        orig = "Automated checks protect exact numbers and keep technical documentation consistent across releases."
        rew = "I think automated checks protect exact numbers and keep my technical documentation consistent across releases."
        ok, reason = server._is_output_sane(orig, rew, "en")
        self.assertFalse(ok)
        self.assertIn("первого лица", reason)

    def test_blocks_hallucinated_first_person_plural_we_en(self) -> None:
        orig = "Store owners spend half the workweek checking supplier invoices and answering delivery emails."
        rew = "We all know store owners spend half our workweek checking supplier invoices and answering delivery emails."
        ok, reason = server._is_output_sane(orig, rew, "en")
        self.assertFalse(ok)
        self.assertIn("первого лица", reason)

    def test_allows_first_person_when_present_in_original_en(self) -> None:
        orig = "I reviewed the budget report and verified every supplier invoice before approval."
        rew = "I checked the budget report and confirmed each supplier invoice prior to approval."
        ok, reason = server._is_output_sane(orig, rew, "en")
        self.assertTrue(ok, reason)

    def test_blocks_hallucinated_first_person_cyr(self) -> None:
        orig = "Система проверяет числа и сохраняет структуру каждого абзаца без потери смысла."
        rew = "Я считаю, что система проверяет числа и сохраняет структуру каждого абзаца без потери смысла."
        ok, reason = server._is_output_sane(orig, rew, "ru")
        self.assertFalse(ok)
        self.assertIn("первого лица", reason)

    def test_blocks_duplicate_sentences(self) -> None:
        text = (
            "Local models process every paragraph on your machine without external API calls. "
            "Local models process every paragraph on your machine without external API calls."
        )
        self.assertTrue(server._has_duplicate_sentences(text))

    def test_blocks_ukrainian_slipping_to_russian(self) -> None:
        orig = "Локальний сервер перевіряє факти та зберігає структуру кожного документа без зайвих правок."
        rew = "Локальный сервер проверяет факты и сохраняет структуру каждого документа без лишних правок."
        ok, _ = server._is_output_sane(orig, rew, "uk")
        self.assertFalse(ok)

    def test_blocks_severe_semantic_drift_en(self) -> None:
        orig = "Quarterly warehouse audits reduced shipping errors across three regional distribution centers during winter."
        rew = "Fresh coffee beans arrived at the neighborhood bakery before sunrise with cinnamon pastries ready."
        ok, _ = server._is_output_sane(orig, rew, "en")
        self.assertFalse(ok)

    def test_blocks_dropped_mid_sentence_proper_nouns_en(self) -> None:
        orig = "Teams deployed PostgreSQL alongside Redis and Prometheus to monitor checkout latency across production clusters."
        rew = "Teams deployed databases alongside caching tools and dashboards to monitor checkout latency across production clusters."
        ok, reason = server._is_output_sane(orig, rew, "en")
        self.assertFalse(ok)
        self.assertIn("термины", reason)


class TestBlockSplittingRhythmAndRAM(unittest.TestCase):
    def test_passthrough_and_split_blocks(self) -> None:
        sample = "# Heading\n\nNormal prose paragraph here.\n\n```python\nx = 1\n```\n\n| A | B |\n|---|---|\n| 1 | 2 |"
        blocks = server._split_blocks(sample)
        self.assertEqual(len(blocks), 4)
        self.assertFalse(blocks[0][0])  # heading
        self.assertTrue(blocks[1][0])   # prose
        self.assertFalse(blocks[2][0])  # code fence
        self.assertFalse(blocks[3][0])  # markdown table

    def test_en_rhythm_stats(self) -> None:
        prose = "Short line. Here is a noticeably longer sentence with several extra concrete details inside it."
        cv, avg_w, max_w = server._en_rhythm_stats(prose)
        self.assertGreater(cv, 0.3)
        self.assertGreater(avg_w, 5.0)
        self.assertGreaterEqual(max_w, 10)

    def test_release_neural_detectors_clears_all_seven_caches(self) -> None:
        cache_attrs = [
            "_neural_detector_cache",
            "_desklib_detector_cache",
            "_modernbert_detector_cache",
            "_radar_detector_cache",
            "_raid_mage_detector_cache",
            "_mage_detector_cache",
            "_xlm_detector_cache",
        ]
        for attr in cache_attrs:
            setattr(server, attr, ("dummy", "dummy"))
        server._release_neural_detectors()
        for attr in cache_attrs:
            self.assertIsNone(getattr(server, attr), f"{attr} was not cleared")


if __name__ == "__main__":
    unittest.main()
