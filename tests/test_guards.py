#!/usr/bin/env python3
"""Offline unit tests for style-editor MCP schema, any-length humanization, and semantic/style guards."""

from __future__ import annotations

import asyncio
import itertools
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
            mock.patch.object(server, "_rewrite_en_hip", side_effect=itertools.cycle(variants)) as m_hip,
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

    def test_en_wave_retries_until_ready_instead_of_returning_needs_review(self) -> None:
        orig = "The setup script finishes in 2 minutes and keeps settings safe."
        variants_w1 = [
            "The setup script runs in 2 minutes and keeps your settings safe.",
            "Your settings remain safe while this setup script finishes in 2 minutes.",
            "In 2 minutes, the setup script finishes and keeps all settings safe.",
            "This setup script wraps up in 2 minutes and keeps settings safe.",
            "The setup script finishes in just 2 minutes, keeping settings safe.",
        ]
        variants_w2 = [
            "Setup runs in 2 minutes while every setting stays safe and intact.",
            "Your settings stay safe as the setup script completes in 2 minutes.",
            "In 2 minutes the setup script completes and preserves all settings safely.",
            "This setup script finishes in 2 minutes, keeping every setting safe.",
            "Settings stay safe because the setup script finishes in 2 minutes.",
        ]
        # Each wave runs 2 trajectories x 5 rounds = 10 calls; use cycle/list across wave 1 & wave 2
        call_counter = {"n": 0}

        def fake_hip(client, chunk, **kwargs):
            i = call_counter["n"]
            call_counter["n"] += 1
            pool = variants_w1 if i < 10 else variants_w2
            return pool[i % len(pool)]

        eval_counter = {"n": 0}

        def fake_score(
            text,
            lang,
            use_neural=True,
            fast_en_only=False,
            calibrated_en_only=False,
            skip_desklib=False,
        ):
            if not use_neural:
                return {"score_pct": 10, "issues": [], "flagged_sentences": []}
            eval_counter["n"] += 1
            # Wave 1 candidates fail calibrated detectors; Wave 2 passes green!
            if eval_counter["n"] <= 2:
                return {
                    "score_pct": 65,
                    "issues": ["high"],
                    "flagged_sentences": [],
                    "raid_mage_ai_pct": 70,
                    "roberta_ai_pct": 60,
                    "desklib_ai_pct": 65,
                }
            return {
                "score_pct": 5,
                "issues": [],
                "flagged_sentences": [],
                "raid_mage_ai_pct": 4,
                "roberta_ai_pct": 6,
                "desklib_ai_pct": 5,
            }

        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_rewrite_en_hip", side_effect=fake_hip),
            mock.patch.object(server, "_unload_model"),
            mock.patch.object(server, "_analyze_ai_score", side_effect=fake_score),
        ):
            res = server._polish_style_sync(orig, language="en", mode="max")

        self.assertGreater(call_counter["n"], 10, "Wave 2 must run automatically after Wave 1 fails!")
        self.assertEqual(res["status"], "READY")

    def test_short_en_skips_desklib_in_calibrated_audit(self) -> None:
        short = "This workflow saves remote teams time and preserves every key metric in 2 minutes."
        with (
            mock.patch.object(server, "_neural_ai_score_en", return_value=10),
            mock.patch.object(server, "_raid_mage_ai_score_en", return_value=18),
            mock.patch.object(server, "_superannotate_ai_score_en", return_value=12),
            mock.patch.object(server, "_desklib_ai_score_en", return_value=95) as m_desk,
        ):
            ev = server._analyze_ai_score(
                short,
                "en",
                use_neural=True,
                calibrated_en_only=True,
                skip_desklib=True,
            )

        m_desk.assert_not_called()
        self.assertIsNone(ev["desklib_ai_pct"])
        self.assertEqual(ev["raid_mage_ai_pct"], 18)
        self.assertEqual(ev["roberta_ai_pct"], 10)
        self.assertTrue(server._en_is_all_green(ev, short_en=True))
        self.assertLess(ev["score_pct"], 30)

    def test_all_green_en_not_rejected_by_avg_sentence_length(self) -> None:
        # 55-word 3-sentence paragraph with varied CV (~0.52) but high avg_w (>19.5)
        orig = (
            "Short teams run faster. "
            "Careful local automation handles repetitive invoice checks and tracks warehouse stock levels reliably across expanding retail stores. "
            "Managers keep accurate cash flow numbers ready before placing large seasonal supplier orders every single week without manual spreadsheet updates."
        )
        variants = [
            "Small teams work faster. Careful local automation runs repetitive invoice checks and monitors warehouse stock levels accurately across growing retail locations. Managers retain reliable cash flow numbers before submitting large seasonal supplier orders each week without constant spreadsheet updates.",
            "Small teams move faster. Careful local automation runs repetitive invoice checks and tracks warehouse stock levels reliably across growing retail stores. Managers keep accurate cash flow numbers ready before placing large seasonal supplier orders each week without manual spreadsheet edits.",
            "Small teams act faster. Careful local automation handles repetitive invoice checks and tracks warehouse stock levels steadily across expanding retail shops. Managers hold reliable cash flow numbers before issuing large seasonal supplier orders each week without manual spreadsheet changes.",
            "Small teams run better. Careful local automation completes repetitive invoice checks and monitors warehouse stock levels cleanly across expanding retail stores. Managers keep solid cash flow numbers ready before sending large seasonal supplier orders each week without manual spreadsheet edits.",
            "Small teams move smoothly. Careful local automation handles repetitive invoice checks and tracks warehouse stock levels accurately across expanding retail shops. Managers hold clear cash flow numbers ready before placing large seasonal supplier orders each week without manual spreadsheet updates.",
        ]
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_rewrite_en_hip", side_effect=itertools.cycle(variants)) as m_hip,
            mock.patch.object(server, "_unload_model"),
            mock.patch.object(
                server,
                "_analyze_ai_score",
                return_value={
                    "score_pct": 10,
                    "issues": [],
                    "flagged_sentences": [],
                    "raid_mage_ai_pct": 2,
                    "roberta_ai_pct": 1,
                    "desklib_ai_pct": 13,
                },
            ),
        ):
            res = server._polish_style_sync(orig, language="en", mode="max")

        self.assertEqual(res["status"], "READY")
        self.assertLessEqual(m_hip.call_count, 10, "Should finish in Wave 1 without extra waves")

    def test_preserve_terminal_punct_restores_missing_period(self) -> None:
        orig = "This workflow helps remote teams prepare consistent reports in 2 minutes."
        self.assertEqual(
            server._preserve_terminal_punct(orig, "Remote teams prepare consistent reports in 2 minutes"),
            "Remote teams prepare consistent reports in 2 minutes.",
        )
        self.assertEqual(
            server._preserve_terminal_punct(orig, "Remote teams prepare consistent reports in 2 minutes."),
            "Remote teams prepare consistent reports in 2 minutes.",
        )
        self.assertEqual(
            server._preserve_terminal_punct(orig, "Can remote teams prepare reports in 2 minutes?"),
            "Can remote teams prepare reports in 2 minutes?",
        )

    def test_full_doc_green_exits_wave_early_even_if_short_bullet_noisy(self) -> None:
        orig = (
            "Small retail shops lose management time to repetitive back-office tasks every week. "
            "Store managers spend hours matching supplier invoices against bank statements and replying to buyer messages.\n\n"
            "## Key Risks\n\n"
            "- Shared inventory spreadsheets break down quickly once a retailer expands past 2 locations.\n"
            "- Delayed stock counts cause warehouses to run out of top items before Thursday afternoon."
        )
        para_rew = [
            "Retail shops waste time. Store managers spend hours each week matching supplier invoices against bank statements and replying to buyer messages.",
            "Small stores lose hours. Store managers spend long afternoons matching supplier invoices against bank statements and answering buyer emails.",
            "Local shops waste hours. Managers spend much of each week checking supplier invoices against bank records and replying to buyers.",
            "Retail teams lose time. Managers spend half their workweek reconciling supplier invoices against bank statements and replying to buyer messages.",
            "Small shops lose time. Store managers spend hours every week comparing supplier invoices against bank statements and answering buyer emails.",
        ]
        b1_rew = [
            "Shared inventory spreadsheets fail quickly after a retailer opens more than 2 locations.",
            "Shared stock spreadsheets break fast once a retailer grows past 2 store locations.",
            "Inventory spreadsheets shared by teams break quickly past 2 retail store locations.",
        ]
        b2_rew = [
            "Slow stock counts leave warehouses short of popular items before Thursday afternoon.",
            "Delayed inventory counts make warehouses run low on top goods before Thursday afternoon.",
            "Late stock counts cause warehouses to miss top items before Thursday afternoon.",
        ]
        counters = {"p": 0, "b1": 0, "b2": 0}

        def fake_hip(client, chunk, **kwargs):
            if "spreadsheets" in chunk.lower() or "spreadsheet" in chunk.lower():
                v = b1_rew[counters["b1"] % len(b1_rew)]
                counters["b1"] += 1
                return v
            if "stock counts" in chunk.lower() or "inventory counts" in chunk.lower():
                v = b2_rew[counters["b2"] % len(b2_rew)]
                counters["b2"] += 1
                return v
            v = para_rew[counters["p"] % len(para_rew)]
            counters["p"] += 1
            return v

        def fake_score(
            text,
            lang,
            use_neural=True,
            fast_en_only=False,
            calibrated_en_only=False,
            skip_desklib=False,
        ):
            if not use_neural:
                return {"score_pct": 12, "issues": [], "flagged_sentences": []}
            # Combined document passes ALL calibrated detectors cleanly; individual short units score noisy.
            if "\n\n" in text:
                return {
                    "score_pct": 8,
                    "issues": [],
                    "flagged_sentences": [],
                    "raid_mage_ai_pct": 6,
                    "roberta_ai_pct": 4,
                    "desklib_ai_pct": 11,
                }
            return {
                "score_pct": 70,
                "issues": ["noisy short unit"],
                "flagged_sentences": [],
                "raid_mage_ai_pct": 80,
                "roberta_ai_pct": 65,
                "desklib_ai_pct": None if skip_desklib else 85,
            }

        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_rewrite_en_hip", side_effect=fake_hip) as m_hip,
            mock.patch.object(server, "_unload_model"),
            mock.patch.object(server, "_analyze_ai_score", side_effect=fake_score),
        ):
            res = server._polish_style_sync(orig, language="en", mode="max")

        self.assertEqual(res["status"], "READY")
        self.assertLessEqual(counters["b1"], 6, "Short bullets should run 3 rounds x 2 traj in Wave 1")
        self.assertLessEqual(counters["b2"], 6, "Short bullets should run 3 rounds x 2 traj in Wave 1")
        self.assertLessEqual(m_hip.call_count, 22, "Full-doc green should exit cleanly after Wave 1")

    def test_prose_list_merges_with_adjacent_paragraphs_and_preserves_bullets(self) -> None:
        doc = (
            "Small retail businesses lose time to repetitive back-office tasks nearly half the workweek.\n\n"
            "- Shared inventory spreadsheets break down past 2 locations.\n"
            "- Delayed stock counts empty warehouses before Thursday afternoon.\n\n"
            "Connecting checkout logs directly to accounting removes manual copying for managers."
        )
        chunks = server._group_prose_chunks(server._split_blocks(doc))
        # Keep prose paragraphs and Markdown bullet lists separate so HIP never collapses bullets into a run-on wall.
        self.assertEqual(len(chunks), 3)
        self.assertTrue(all(flag for flag, _ in chunks))
        self.assertIn("- Shared inventory", chunks[1][1])

        flattened = (
            "Small retail businesses lose time to repetitive back-office tasks nearly half the workweek. "
            "Shared inventory spreadsheets break down past 2 locations. "
            "Delayed stock counts empty warehouses before Thursday afternoon. "
            "Connecting checkout logs directly to accounting removes manual copying for managers."
        )
        # Base-model EN HIP may smoothly absorb bullets into cohesive prose.
        ok_en_flat, reason_en_flat = server._is_output_sane(doc, flattened, "en")
        self.assertTrue(ok_en_flat, reason_en_flat)

        # Instruction-tuned RU/UK models must keep bullet structure intact.
        doc_ru = (
            "Небольшие магазины тратят почти половину рабочей недели на повторяющиеся задачи.\n\n"
            "- Общие таблицы учёта быстро ломаются после открытия 2 точек.\n"
            "- Задержки пересчёта остатков приводят к нехватке товаров к четвергу."
        )
        flat_ru = (
            "Небольшие магазины тратят почти половину рабочей недели на повторяющиеся задачи. "
            "Общие таблицы учёта быстро ломаются после открытия 2 точек. "
            "Задержки пересчёта остатков приводят к нехватке товаров к четвергу."
        )
        ok_ru_flat, reason_ru_flat = server._is_output_sane(doc_ru, flat_ru, "ru")
        self.assertFalse(ok_ru_flat)
        self.assertIn("списка", reason_ru_flat)

        kept_ru = (
            "Небольшие магазины теряют почти половину рабочей недели на рутинные задачи.\n\n"
            "- Общие таблицы учёта перестают справляться после 2 точек.\n"
            "- Поздний пересчёт остатков ведёт к пустым полкам к четвергу."
        )
        ok_ru_kept, reason_ru_kept = server._is_output_sane(doc_ru, kept_ru, "ru")
        self.assertTrue(ok_ru_kept, reason_ru_kept)

    def test_blocks_invented_number_45_in_en(self) -> None:
        orig = (
            "Small retail teams lose nearly half the workweek to repetitive back-office tasks "
            "while answering ten separate buyer messages each afternoon."
        )
        bad = (
            "Small retail teams lose 45 of their workweek to repetitive back-office tasks "
            "while answering 10 separate buyer messages each afternoon."
        )
        ok_bad, reason_bad = server._is_output_sane(orig, bad, "en")
        self.assertFalse(ok_bad)
        self.assertIn("45", reason_bad)

        good = (
            "Small retail teams lose nearly half the workweek to routine back-office tasks "
            "while answering 10 separate buyer messages each afternoon."
        )
        ok_good, reason_good = server._is_output_sane(orig, good, "en")
        self.assertTrue(ok_good, reason_good)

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
            "_superannotate_detector_cache",
            "_fast_detectgpt_cache",
        ]
        for attr in cache_attrs:
            setattr(server, attr, ("dummy", "dummy"))
        server._release_neural_detectors()
        for attr in cache_attrs:
            self.assertIsNone(getattr(server, attr), f"{attr} was not cleared")

    def test_clock_time_guard_and_stray_punctuation_space(self) -> None:
        orig = "On Tuesday morning the manager checks invoices and emails ten buyers."
        bad = "At 10am on Tuesday morning the manager checks invoices and emails ten buyers by 3pm."
        ok, reason = server._is_output_sane(orig, bad, "en")
        self.assertFalse(ok)
        self.assertIn("время", reason)
        self.assertEqual(
            server._preserve_terminal_punct("Shared spreadsheets fail.", "Shared spreadsheets fail with inventory ."),
            "Shared spreadsheets fail with inventory.",
        )


class TestCrossPlatformSupport(unittest.TestCase):
    def test_build_script_uses_httpx_not_curl(self) -> None:
        src = (ROOT / "scripts" / "build_hip_llama3_8b.py").read_text(encoding="utf-8")
        self.assertIn("httpx.Client", src)
        self.assertIn('.stream("GET"', src)
        self.assertNotIn('["curl"', src)
        self.assertIn("merged_dir.as_posix()", src)

    def test_windows_installer_present_and_clean(self) -> None:
        ps1_path = ROOT / "scripts" / "install.ps1"
        self.assertTrue(ps1_path.is_file(), "scripts/install.ps1 missing")
        ps1 = ps1_path.read_text(encoding="utf-8")
        self.assertIn(r"Scripts\python.exe", ps1)
        self.assertIn("HF_HUB_DISABLE_XET", ps1)
        self.assertIn("HF_HUB_OFFLINE", ps1)
        self.assertNotIn(".venv/bin/python", ps1)


if __name__ == "__main__":
    unittest.main()
