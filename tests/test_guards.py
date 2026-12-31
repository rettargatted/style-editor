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
        rewritten = "Правила устанавливаются за 2 минуты за пару шагов."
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
                return_value={"score_pct": 0, "issues": [], "flagged_sentences": [], "xlm_ai_pct": 0},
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
                    "superannotate_ai_pct": 0,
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
                "superannotate_ai_pct": 5,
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

    def test_missing_required_detectors_block_ready_and_green(self) -> None:
        self.assertFalse(server._en_is_all_green({}, short_en=False))
        self.assertFalse(server._en_is_all_green({}, short_en=True))

        full_ok = {
            "score_pct": 4,
            "desklib_ai_pct": 5,
            "raid_mage_ai_pct": 4,
            "roberta_ai_pct": 3,
            "superannotate_ai_pct": 6,
            "modernbert_ai_pct": 5,
            "radar_paraphrase_pct": 7,
        }
        long_en = " ".join(["example"] * 95) + "."
        self.assertTrue(server._en_is_all_green(full_ok, short_en=False, require_radar=True))

        for key, label in (
            ("desklib_ai_pct", "Desklib"),
            ("raid_mage_ai_pct", "RAID+MAGE"),
            ("roberta_ai_pct", "RoBERTa"),
            ("superannotate_ai_pct", "SuperAnnotate"),
            ("modernbert_ai_pct", "ModernBERT-8K"),
            ("radar_paraphrase_pct", "RADAR"),
        ):
            broken = {**full_ok, key: None}
            self.assertFalse(server._en_is_all_green(broken, short_en=False, require_radar=True), f"missing {key}")
            light, notes = server._evaluate_traffic_light(long_en, "en", broken, [], {})
            self.assertNotEqual(light, "green", f"missing {key} must not be green")
            self.assertTrue(any(label in n for n in notes), f"expected {label} in {notes}")

        # RU/UK without XLM-RoBERTa must never be green
        ru_light, ru_notes = server._evaluate_traffic_light("Простой текст для проверки.", "ru", {"score_pct": 0, "xlm_ai_pct": None}, [], {})
        self.assertNotEqual(ru_light, "green")
        self.assertTrue(any("XLM-RoBERTa" in n for n in ru_notes))

    def test_detector_loader_retries_after_transient_error(self) -> None:
        old_cache = server._neural_detector_cache
        old_failed = server._neural_detector_failed
        server._neural_detector_cache = None
        server._neural_detector_failed = False
        try:
            fake_torch = mock.MagicMock()
            fake_tok = mock.MagicMock()
            fake_mdl = mock.MagicMock()
            fake_transformers = mock.MagicMock()
            fake_transformers.AutoTokenizer.from_pretrained.side_effect = [RuntimeError("boom"), fake_tok]
            fake_transformers.AutoModelForSequenceClassification.from_pretrained.return_value = fake_mdl

            with mock.patch.dict(sys.modules, {"torch": fake_torch, "transformers": fake_transformers}):
                self.assertIsNone(server._load_neural_detector())
                self.assertTrue(server._neural_detector_failed)
                loaded = server._load_neural_detector()
                self.assertIsNotNone(loaded)
                self.assertFalse(server._neural_detector_failed)
        finally:
            server._neural_detector_cache = old_cache
            server._neural_detector_failed = old_failed

    def test_download_detectors_keeps_bin_for_bin_only_repos_and_pins_revisions(self) -> None:
        import fnmatch
        import importlib.util
        import re

        script_path = ROOT / "scripts" / "download_detectors.py"
        spec = importlib.util.spec_from_file_location("download_detectors", script_path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        self.assertEqual(len(mod.DETECTOR_SPECS), 9)
        for item in mod.DETECTOR_SPECS:
            self.assertRegex(item["revision"], r"^[0-9a-f]{40}$", f"invalid sha for {item['repo_id']}")
            repo_files = (
                ["config.json", "model.safetensors", "pytorch_model.bin"]
                if item["has_safetensors"]
                else ["config.json", "pytorch_model.bin"]
            )
            pats = mod.ignore_patterns_for(item)
            kept = [f for f in repo_files if not any(fnmatch.fnmatch(f, p) for p in pats)]
            weights = [f for f in kept if f.endswith((".safetensors", ".bin"))]
            self.assertGreaterEqual(len(weights), 1, f"no weights kept for {item['repo_id']}")
            if item["repo_id"] in ("TrustSafeAI/RADAR-Vicuna-7B", "yaful/MAGE"):
                self.assertIn("pytorch_model.bin", weights)
            else:
                self.assertIn("model.safetensors", weights)
                self.assertNotIn("pytorch_model.bin", weights)

    def test_load_seq_cls_from_bin_safe_uses_weights_only_true(self) -> None:
        fake_torch = mock.MagicMock()
        fake_torch.load.return_value = {"w": 1}
        fake_mdl = mock.MagicMock()
        fake_hf = mock.MagicMock()
        fake_hf.hf_hub_download.return_value = "/fake/pytorch_model.bin"
        fake_transformers = mock.MagicMock()
        fake_transformers.AutoConfig.from_pretrained.return_value = object()
        fake_transformers.AutoModelForSequenceClassification.from_config.return_value = fake_mdl

        with mock.patch.dict(sys.modules, {"huggingface_hub": fake_hf, "transformers": fake_transformers}):
            mdl = server._load_seq_cls_from_bin_safe("TrustSafeAI/RADAR-Vicuna-7B", fake_torch)

        self.assertIs(mdl, fake_mdl)
        fake_torch.load.assert_called_once_with("/fake/pytorch_model.bin", map_location="cpu", weights_only=True)
        fake_mdl.load_state_dict.assert_called_once_with({"w": 1}, strict=False)
        fake_mdl.eval.assert_called_once()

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
                    "superannotate_ai_pct": 3,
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
                    "superannotate_ai_pct": 5,
                    "roberta_ai_pct": 4,
                    "desklib_ai_pct": 11,
                    "modernbert_ai_pct": 4,
                    "radar_paraphrase_pct": 6,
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

    def test_surgical_radar_repair_preserves_three_paragraphs(self) -> None:
        doc = (
            "First paragraph explains how small teams track weekly shipments cleanly.\n\n"
            "Second paragraph notes that manual spreadsheets drop supplier updates fast.\n\n"
            "Third paragraph shows automated logs save managers time every afternoon."
        )
        init_ev = {
            "score_pct": 48,
            "desklib_ai_pct": 5,
            "raid_mage_ai_pct": 4,
            "roberta_ai_pct": 3,
            "superannotate_ai_pct": 6,
            "modernbert_ai_pct": 5,
            "radar_paraphrase_pct": 48,
            "heuristic_ai_pct": 10,
            "issues": [],
        }

        def fake_radar(text: str) -> int:
            if "automated logs" in text and "\n\n" not in text:
                return 62
            if "direct logs" in text:
                return 12
            return 10

        def fake_analyze(*args, **kwargs):
            return {
                "score_pct": 8,
                "desklib_ai_pct": 5,
                "raid_mage_ai_pct": 4,
                "roberta_ai_pct": 3,
                "superannotate_ai_pct": 6,
                "modernbert_ai_pct": 5,
                "radar_paraphrase_pct": 12,
                "neural_ai_pct": 10,
                "heuristic_ai_pct": 5,
                "issues": [],
            }

        with (
            mock.patch.object(server, "_radar_paraphrase_score_en", side_effect=fake_radar),
            mock.patch.object(
                server,
                "_rewrite_en_hip",
                return_value="Third paragraph shows direct logs save managers time each afternoon.",
            ),
            mock.patch.object(server, "_analyze_ai_score", side_effect=fake_analyze),
            mock.patch.object(server, "_unload_model"),
            mock.patch.object(server, "_unload_all_ollama_models"),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            out, out_ev = server._surgical_radar_repair_en(mock.MagicMock(), doc, doc, init_ev)

        self.assertEqual(server._paragraph_count(out), 3)
        self.assertEqual(len(out.split("\n\n")), 3)
        self.assertIn("direct logs", out)
        self.assertEqual(out_ev["radar_paraphrase_pct"], 12)

    def test_long_single_paragraph_splits_and_rejoins_as_one_paragraph(self) -> None:
        sent = "Managers review weekly warehouse numbers carefully before approving each vendor shipment. "
        long_para = (sent * 27).strip()  # ~2300 chars > 1800
        self.assertGreater(len(long_para), 2200)
        self.assertEqual(server._paragraph_count(long_para), 1)

        meta = server._group_prose_chunks_meta(server._split_blocks(long_para), max_chars=1800)
        self.assertGreaterEqual(len(meta), 2)
        self.assertFalse(meta[0][2])
        self.assertTrue(all(is_cont for _, _, is_cont in meta[1:]))

        rejoined = server._join_chunk_outputs([c for _, c, _ in meta], [ic for _, _, ic in meta])
        self.assertEqual(server._paragraph_count(rejoined), 1)
        self.assertNotIn("\n\n", rejoined)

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


class TestMeaningVerifier(unittest.TestCase):
    def test_meaning_guard_catches_all_eight_distorted_pairs(self) -> None:
        # 1. EN dropped negation
        ok, reason = server._is_output_sane(
            "The gym is not closed for classes on Monday and staff must sign in.",
            "The gym is closed for classes on Monday and staff must sign in.",
            "en",
        )
        self.assertFalse(ok)
        self.assertIn("отрицан", reason)

        # 2. RU dropped negation
        ok, reason = server._is_output_sane(
            "Файлы никуда не отправляются и хранятся на вашем компьютере.",
            "Файлы отправляются и хранятся на вашем компьютере.",
            "ru",
        )
        self.assertFalse(ok)
        self.assertIn("отрицан", reason)

        # 3. RU dropped restriction
        ok, reason = server._is_output_sane(
            "Доступ получат только сотрудники отдела продаж после проверки документов.",
            "Доступ получат сотрудники отдела продаж после проверки документов.",
            "ru",
        )
        self.assertFalse(ok)
        self.assertIn("ограничен", reason)

        # 4. EN swapped number order
        ok, reason = server._is_output_sane(
            "Sales grew from 40 to 90 units in the north region last year.",
            "Sales grew from 90 to 40 units in the north region last year.",
            "en",
        )
        self.assertFalse(ok)
        self.assertIn("порядок чисел", reason)

        # 5. EN invented small number ("3 years")
        ok, reason = server._is_output_sane(
            "The team rebuilt the schedule for the library staff this spring.",
            "The team rebuilt the schedule for the library staff over the last 3 years this spring.",
            "en",
        )
        self.assertFalse(ok)
        self.assertIn("числа", reason)

        # 6. RU invented sum ("4500 рублей")
        ok, reason = server._is_output_sane(
            "Команда обновила расписание библиотеки этой весной.",
            "Команда обновила расписание библиотеки этой весной за 4500 рублей.",
            "ru",
        )
        self.assertFalse(ok)
        self.assertIn("числа", reason)

        # 7. EN swapped roles (Tier 2 warning — must NOT be silently clean!)
        hard_err, warnings = server._audit_meaning(
            "Maria Lopez sent the report to Kevin Brown before lunch on Tuesday.",
            "Kevin Brown sent the report to Maria Lopez before lunch on Tuesday.",
            "en",
        )
        self.assertIsNone(hard_err)
        self.assertTrue(warnings, "Role swap must produce a meaning warning!")
        self.assertTrue(any("ролей" in w["reason"] or "порядок имён" in w["reason"] for w in warnings))

        # 8. RU replaced Cyrillic names
        ok, reason = server._is_output_sane(
            "Отчёт подготовил Иван Петров, а проверила его Мария Сидорова.",
            "Отчёт подготовил Олег Козлов, а проверила его Анна Белова.",
            "ru",
        )
        self.assertFalse(ok)
        self.assertIn("имена", reason)

    def test_meaning_guard_synonymous_negation_is_warning_not_hard_reject(self) -> None:
        hard_err, warnings = server._audit_meaning(
            "The library is not open on Sunday.",
            "The library is closed on Sunday.",
            "en",
        )
        self.assertIsNone(hard_err)
        self.assertTrue(warnings)
        self.assertTrue(any("синонимич" in w["reason"] for w in warnings))

    def test_meaning_warnings_block_ready_and_green_and_duplicate_in_notes(self) -> None:
        orig = "Maria Lopez sent the report to Kevin Brown before lunch on Tuesday."
        swapped = "Kevin Brown sent the report to Maria Lopez before lunch on Tuesday."
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        zero_ev = {
            "score_pct": 0,
            "issues": [],
            "flagged_sentences": [],
            "raid_mage_ai_pct": 0,
            "superannotate_ai_pct": 0,
            "roberta_ai_pct": 0,
            "desklib_ai_pct": 0,
            "modernbert_ai_pct": 0,
            "radar_paraphrase_pct": 0,
        }
        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_generate_hip_trajectory", return_value=(swapped, 5, 5, "")),
            mock.patch.object(server, "_repair_failed_sentences_en", side_effect=lambda c, o, t, ev, **kw: (t, ev, 0)),
            mock.patch.object(server, "_unload_model"),
            mock.patch.object(server, "_unload_all_ollama_models"),
            mock.patch.object(server, "_analyze_ai_score", return_value=zero_ev),
        ):
            res = server._polish_style_sync(orig, language="en", mode="max")

        self.assertEqual(res["status"], "NEEDS_REVIEW")
        self.assertNotEqual(res["traffic_light"], "green")
        self.assertTrue(res["meaning_warnings"])
        self.assertTrue(any("Смысл:" in n for n in res["detector_notes"]))

    def test_candidate_selection_prefers_meaning_clean_over_lower_detector(self) -> None:
        orig = "Maria Lopez sent the report to Kevin Brown before lunch on Tuesday."
        swapped = "Kevin Brown sent the report to Maria Lopez before lunch on Tuesday."
        clean = "Maria Lopez delivered the report to Kevin Brown before lunch on Tuesday."
        fake_client = mock.MagicMock()

        def fake_traj(client, orig_chunk, *, seed_base, **kwargs):
            return (swapped if (seed_base // 1000) % 2 == 1 else clean), 5, 5, ""

        def fake_score(text, *args, **kwargs):
            # Give the role-swapped text a LOWER detector score (0%) than the clean text (8%)!
            val = 0 if text.startswith("Kevin") else 8
            return {
                "score_pct": val,
                "issues": [],
                "flagged_sentences": [],
                "raid_mage_ai_pct": val,
                "superannotate_ai_pct": val,
                "roberta_ai_pct": val,
                "desklib_ai_pct": val,
                "modernbert_ai_pct": val,
                "radar_paraphrase_pct": val,
            }

        with (
            mock.patch.object(server, "_generate_hip_trajectory", side_effect=fake_traj),
            mock.patch.object(server, "_repair_failed_sentences_en", side_effect=lambda c, o, t, ev, **kw: (t, ev, 0)),
            mock.patch.object(server, "_analyze_ai_score", side_effect=fake_score),
            mock.patch.object(server, "_unload_model"),
            mock.patch.object(server, "_unload_all_ollama_models"),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            best_text, _, _, _ = server._run_en_batched_waves(
                fake_client, [(True, orig)], wave_size=2, max_waves=1, target_rounds=5
            )
        self.assertEqual(best_text, clean)

    def test_meaning_guard_accepts_24_valid_paraphrases_across_en_ru_uk(self) -> None:
        pairs = [
            # 8 EN
            ("en", "The setup script finishes in 2 minutes and keeps settings safe.", "Setup completes in two minutes while keeping your settings safe."),
            ("en", "Sales grew from 40 to 90 units in the north region last year.", "Last year in the north region, unit sales rose from 40 to 90."),
            ("en", "Only registered members can borrow reference books overnight.", "Solely registered members can check out reference books overnight."),
            ("en", "The gym is not closed for classes on Monday and staff must sign in.", "On Monday, the gym is not closed for classes, and staff must sign in."),
            ("en", "Maria Lopez sent the report to Kevin Brown before lunch on Tuesday.", "Maria Lopez delivered the report to Kevin Brown before Tuesday lunch."),
            ("en", "Teams expanded from one location to 3 stores without downtime.", "Teams grew from 1 location to three stores without any downtime."),
            ("en", "Shared logs cut weekly audit work by nearly 50 percent.", "Using shared logs trimmed weekly audit work by almost 50%."),
            ("en", "Backups stay on the local drive and never leave the office.", "Local drives hold all backups, which never leave the office."),
            # 8 RU
            ("ru", "Файлы никуда не отправляются и хранятся на вашем компьютере.", "Файлы не передаются наружу и остаются на вашем компьютере."),
            ("ru", "Доступ получат только сотрудники отдела продаж после проверки документов.", "Доступ предоставляется лишь сотрудникам отдела продаж после проверки документов."),
            ("ru", "Отчёт подготовил Иван Петров, а проверила его Мария Сидорова.", "Документ составлен Иваном Петровым и проверен Марией Сидоровой."),
            ("ru", "Команда обновила расписание библиотеки этой весной.", "Этой весной команда полностью пересмотрела график работы библиотеки."),
            ("ru", "Установка занимает 2 минуты и сохраняет прежние настройки.", "Процесс установки длится две минуты, сохраняя все прежние настройки."),
            ("ru", "За год продажи выросли с 40 до 90 единиц в северном регионе.", "В северном регионе за год продажи поднялись с 40 до 90 штук."),
            ("ru", "Архивы не удаляются автоматически без подтверждения администратора.", "Без подтверждения администратора архивы не удаляются автоматически."),
            ("ru", "Встреча начинается в 10 утра для 15 участников команды.", "Для пятнадцати участников команды встреча стартует в 10 утра."),
            # 8 UK
            ("uk", "Файли нікуди не надсилаються і зберігаються на вашому комп'ютері.", "Файли не передаються назовні та залишаються на вашому комп'ютері."),
            ("uk", "Доступ отримають лише працівники відділу продажу після перевірки документів.", "Доступ надається тільки працівникам відділу продажу після перевірки документів."),
            ("uk", "Звіт підготував Іван Петров, а перевірила його Марія Сидорова.", "Документ склав Іван Петров, а переглянула його Марія Сидорова."),
            ("uk", "Команда оновила розклад міської бібліотеки цієї весни.", "Цієї весни команда переглянула графік роботи міської бібліотеки."),
            ("uk", "Налаштування займає 2 хвилини та зберігає попередні параметри.", "Процес налаштування триває дві хвилини і зберігає попередні параметри."),
            ("uk", "За рік продажі зросли з 40 до 90 одиниць у північному регіоні.", "У північному регіоні за рік продажі збільшилися з 40 до 90 одиниць."),
            ("uk", "Резервні копії не видаляються без підтвердження адміністратора.", "Без підтвердження адміністратора резервні копії не видаляються."),
            ("uk", "Семінар проводиться у Києві для 12 учасників проєкту.", "Для дванадцяти учасників проєкту семінар проходить у Києві."),
        ]
        self.assertEqual(len(pairs), 24)
        rejected: list[tuple[str, str, str]] = []
        for lang, orig, rew in pairs:
            ok, reason = server._is_output_sane(orig, rew, lang)
            if not ok:
                rejected.append((lang, orig[:50], reason))
        self.assertLessEqual(len(rejected), 2, f"Too many valid paraphrases rejected ({len(rejected)}/24): {rejected}")


class TestStage2QualityAndScoring(unittest.TestCase):
    def test_protected_blocks_and_zwj_emoji_preserved_verbatim(self) -> None:
        family = "👨\u200d👩\u200d👧"
        self.assertEqual(server._clean_invisible(f"Team {family} ready"), f"Team {family} ready")

        fenced = "```html\n<p>Hi</p>\n\nline with trailing spaces   \n```"
        indented = "    def foo():\n        return 1"
        quote = "> Quoted guidance stays verbatim."
        doc = (
            "Dear Alex,\n\n"
            f"{fenced}\n\n"
            f"{indented}\n\n"
            f"{quote}\n\n"
            "Summary line before table.\n"
            "| Col A | Col B |\n"
            "| --- | --- |\n"
            "| 1 | 2 |\n\n"
            "- First item spans one line\n"
            "  and continues on the second line cleanly.\n"
            "- Second item also contains enough words for rewriting.\n\n"
            "Best regards,\nTeam"
        )
        blocks = server._split_blocks(doc)
        self.assertIn((False, fenced), blocks)
        self.assertIn((False, indented), blocks)
        self.assertIn((False, quote), blocks)
        self.assertIn((False, "Dear Alex,"), blocks)
        self.assertIn((False, "Best regards,\nTeam"), blocks)
        self.assertTrue(any(not rw and "| Col A | Col B |" in txt for rw, txt in blocks))
        self.assertTrue(any(rw and "Summary line before table." in txt for rw, txt in blocks))

        list_block = next(txt for rw, txt in blocks if rw and txt.startswith("- First item"))
        parsed_items = server._split_prose_list(list_block)
        self.assertIsNotNone(parsed_items)
        assert parsed_items is not None
        self.assertEqual(len(parsed_items), 2)
        self.assertIn("continues on the second line", parsed_items[0][1])

        # Verify EN list structure check rejects dropping a bullet from a pure list block
        ok_en, reason_en = server._is_output_sane(
            "- Shared inventory spreadsheets break down after opening more locations.\n- Automated checkout logging saves managers time during busy evenings.",
            "Shared inventory spreadsheets break down after opening more locations. Automated checkout logging saves managers time during busy evenings.",
            "en",
        )
        self.assertFalse(ok_en)
        self.assertIn("списка", reason_en)

    def test_preserve_punct_keeps_dotfiles_and_caps_ignores_abbreviations(self) -> None:
        self.assertEqual(
            server._preserve_terminal_punct("Open the .env file.", "Open the .env file."),
            "Open the .env file.",
        )
        self.assertEqual(
            server._preserve_terminal_punct("Hello, world.", "Hello , world ."),
            "Hello, world.",
        )
        self.assertEqual(
            server._fix_sentence_caps_en("approx. two hours vs. three; fig. two"),
            "approx. two hours vs. three; fig. two",
        )
        self.assertEqual(
            server._fix_sentence_caps_en("Dr. smith met Mr. jones in the U.S. economy, etc. The next day started. next step"),
            "Dr. smith met Mr. jones in the U.S. economy, etc. The next day started. Next step",
        )

    def test_guards_allow_normalized_quotes_original_ellipsis_and_quoted_ru_in_uk(self) -> None:
        # Curly apostrophe inside quote matches straight apostrophe after normalization
        ok_q, reason_q = server._is_output_sane(
            'The manager wrote "we won\u2019t delay" in the weekly status update.',
            'In the weekly status update, the manager wrote "we won\'t delay".',
            "en",
        )
        self.assertTrue(ok_q, reason_q)

        # Original ellipsis allowed; newly added ellipsis blocked
        ok_e1, reason_e1 = server._is_output_sane(
            "Wait... the weekly inventory sync finishes after lunch on Monday.",
            "Wait... after lunch on Monday, the weekly inventory sync finishes.",
            "en",
        )
        self.assertTrue(ok_e1, reason_e1)
        ok_e2, _ = server._is_output_sane(
            "The weekly inventory sync finishes after lunch on Monday.",
            "The weekly inventory sync... finishes after lunch on Monday.",
            "en",
        )
        self.assertFalse(ok_e2)

        # Quoted Russian word already present in UK source is allowed; new RU letter blocked
        uk_orig = "У звіті згадується термін «объём» для перевірки даних."
        uk_ok = "Для перевірки даних у звіті згадується термін «объём»."
        ok_u1, reason_u1 = server._is_output_sane(uk_orig, uk_ok, "uk")
        self.assertTrue(ok_u1, reason_u1)
        uk_bad = "Для проверки данных у звіті згадується термін «объём»."
        ok_u2, _ = server._is_output_sane(uk_orig, uk_bad, "uk")
        self.assertFalse(ok_u2)

    def test_detect_language_strips_urls_and_distinguishes_ru_from_uk(self) -> None:
        self.assertEqual(
            server._detect_language("Мы приехали в Київ вчера вечером, чтобы проверить отчёт и обсудить детали."),
            "ru",
        )
        self.assertEqual(
            server._detect_language("Открой ссылку https://example.com/very/long/english/documentation/path/for/testing?param=value"),
            "ru",
        )
        self.assertEqual(
            server._detect_language("Команда оновила розклад і підготувала звіт для всіх учасників."),
            "uk",
        )
        self.assertEqual(
            server._detect_language("Short note with email user@example.com and `inline_code_identifier`."),
            "en",
        )

    def test_auto_repair_clears_stale_kept_original_when_repair_succeeds(self) -> None:
        long_orig = (
            "Small teams often spend hours each week copying invoice data between disconnected spreadsheets. "
            "Store managers lose track of incoming supplier orders whenever weekend inventory updates fall behind schedule. "
            "Automated checkout logging connects warehouse counts directly to weekly accounting reviews without manual edits. "
            "Clear dashboards help owners decide restock quantities from cash flow rather than rough estimates. "
            "Better visibility reduces urgent shipping delays during peak seasonal retail weeks across every branch. "
            "Reliable records also simplify tax preparation and prevent duplicate payments to wholesale partners. "
            "Operations staff gain focus for customer service instead of fixing broken lookup formulas every morning."
        )
        repaired = (
            "Small teams lose hours weekly. "
            "Whenever weekend inventory updates slip behind schedule across multiple disconnected spreadsheets, store managers quickly lose track of incoming supplier orders and overdue invoices. "
            "Automated checkout logging links warehouse counts directly to weekly accounting reviews without manual edits. "
            "Clear dashboards help. "
            "Owners then base restock quantities on cash flow instead of rough estimates, cutting urgent shipping delays during peak seasonal retail weeks across every branch. "
            "Accurate records simplify tax preparation and stop duplicate payments to wholesale partners. "
            "Staff gain time for customer service instead of repairing broken lookup formulas each morning."
        )
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        yellow_ev = {
            "score_pct": 55,
            "issues": ["RADAR перефразирование: 45% AI"],
            "flagged_sentences": [],
            "raid_mage_ai_pct": 5,
            "superannotate_ai_pct": 6,
            "roberta_ai_pct": 4,
            "desklib_ai_pct": 5,
            "modernbert_ai_pct": 5,
            "radar_paraphrase_pct": 45,
        }
        green_ev = {
            "score_pct": 6,
            "issues": [],
            "flagged_sentences": [],
            "raid_mage_ai_pct": 4,
            "superannotate_ai_pct": 5,
            "roberta_ai_pct": 3,
            "desklib_ai_pct": 6,
            "modernbert_ai_pct": 4,
            "radar_paraphrase_pct": 7,
        }

        wave_calls = {"n": 0}

        def fake_waves(*args, **kwargs):
            wave_calls["n"] += 1
            if wave_calls["n"] == 1:
                return long_orig, 5, [{"starts": "Small teams", "reason": "stale fail"}], {"_all_units_done": False}
            return repaired, 5, [], {"_all_units_done": True}

        score_calls = {"n": 0}

        def fake_score(text, lang, use_neural=True, calibrated_en_only=False, **kwargs):
            if not use_neural:
                return {"score_pct": 10, "issues": [], "flagged_sentences": []}
            score_calls["n"] += 1
            return yellow_ev if score_calls["n"] == 1 else green_ev

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_run_en_batched_waves", side_effect=fake_waves),
            mock.patch.object(server, "_analyze_ai_score", side_effect=fake_score),
            mock.patch.object(server, "_build_sentence_audit", return_value=[]),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            res = server._polish_style_sync(long_orig, language="en", mode="max")

        self.assertEqual(wave_calls["n"], 2)
        self.assertEqual(res["text"], repaired)
        self.assertEqual(res["kept_original"], [])
        self.assertEqual(res["traffic_light"], "green")
        self.assertEqual(res["status"], "READY")

    def test_mage_and_fast_detectgpt_are_diagnostic_only_in_score_and_selection(self) -> None:
        long_en = (
            "Small teams often spend hours each week copying invoice data between disconnected spreadsheets. "
            "Store managers lose track of incoming supplier orders whenever weekend inventory updates fall behind schedule. "
            "Automated checkout logging connects warehouse counts directly to weekly accounting reviews without manual edits. "
            "Clear dashboards help owners decide restock quantities from cash flow rather than rough estimates. "
            "Better visibility reduces urgent shipping delays during peak seasonal retail weeks across every branch. "
            "Reliable records also simplify tax preparation and prevent duplicate payments to wholesale partners. "
            "Operations staff gain focus for customer service instead of fixing broken lookup formulas every morning."
        )
        # 1) _analyze_ai_score must exclude MAGE=100% and Fast-DetectGPT=95% from score_pct and blocking issues,
        # while keeping both diagnostic values present in the returned dict / all_detectors.
        with (
            mock.patch.object(server, "_neural_ai_score_en", return_value=3),
            mock.patch.object(server, "_desklib_ai_score_en", return_value=5),
            mock.patch.object(server, "_modernbert_ai_score_en", return_value=4),
            mock.patch.object(server, "_raid_mage_ai_score_en", return_value=4),
            mock.patch.object(server, "_superannotate_ai_score_en", return_value=6),
            mock.patch.object(server, "_radar_paraphrase_score_en", return_value=7),
            mock.patch.object(server, "_mage_ai_score_en", return_value=100),
            mock.patch.object(server, "_fast_detectgpt_score_en", return_value=95),
        ):
            ev = server._analyze_ai_score(long_en, "en", use_neural=True, calibrated_en_only=False)

        self.assertLessEqual(ev["score_pct"], 15)
        self.assertEqual(ev["mage_ai_pct"], 100)
        self.assertEqual(ev["fast_detectgpt_pct"], 95)
        self.assertFalse(any("MAGE Longformer" in x for x in ev["issues"]))
        self.assertFalse(any("Fast-DetectGPT" in x for x in ev["issues"]))
        det = server._all_detectors_dict(ev)
        self.assertEqual(det["mage"], 100)
        self.assertEqual(det["fast_detectgpt"], 95)
        self.assertTrue(server._en_is_all_green(ev, short_en=False, cfg=server.app_config.DEFAULT_PROFILE))

        # 2) _evaluate_traffic_light must NOT turn yellow solely because diagnostic MAGE is loaded.
        yellow_sents = [{"index": 1, "sentence": "Test sentence.", "ai_pct": 55, "grade": "yellow", "reasons": ["note"]}]
        ev_no_radar = {**ev, "radar_paraphrase_pct": None}
        light, _ = server._evaluate_traffic_light(
            long_en,
            "en",
            ev_no_radar,
            yellow_sents,
            {**server.app_config.DEFAULT_PROFILE, "strict_paraphrase_gate": True},
        )
        # Missing RADAR forces yellow via missing-detector check; disable strict gate check to isolate MAGE branch.
        light_no_strict, _ = server._evaluate_traffic_light(
            long_en,
            "en",
            ev_no_radar,
            yellow_sents,
            {**server.app_config.DEFAULT_PROFILE, "strict_paraphrase_gate": False},
        )
        self.assertEqual(light, "yellow")
        self.assertEqual(light_no_strict, "green")

        # 3) Auto-repair tie-breaker must choose lower blocking detectors over lower diagnostic MAGE.
        cand_a = (
            "Small teams lose hours weekly. "
            "Whenever weekend inventory updates slip behind schedule across disconnected spreadsheets, store managers lose track of incoming supplier orders. "
            "Automated checkout logging connects warehouse counts directly to weekly accounting reviews without manual edits. "
            "Clear dashboards help. "
            "Owners decide restock quantities from cash flow instead of rough estimates, reducing urgent shipping delays during peak seasonal retail weeks across every branch. "
            "Reliable records simplify tax preparation and prevent duplicate payments to wholesale partners. "
            "Operations staff gain focus for customer service instead of fixing broken lookup formulas every morning."
        )
        cand_b = (
            "Small teams waste hours weekly. "
            "Whenever weekend inventory updates fall behind schedule across disconnected spreadsheets, store managers lose track of incoming supplier orders. "
            "Automated checkout logging links warehouse counts directly to weekly accounting reviews without manual edits. "
            "Clear dashboards help. "
            "Owners base restock quantities on cash flow instead of rough estimates, cutting urgent shipping delays during peak seasonal retail weeks across every branch. "
            "Accurate records simplify tax preparation and prevent duplicate payments to wholesale partners. "
            "Operations staff gain time for customer service instead of repairing broken lookup formulas each morning."
        )
        ev_a = {
            "score_pct": 40,
            "issues": ["RADAR перефразирование: 40% AI"],
            "flagged_sentences": [],
            "raid_mage_ai_pct": 10,
            "superannotate_ai_pct": 15,
            "roberta_ai_pct": 10,
            "desklib_ai_pct": 12,
            "modernbert_ai_pct": 12,
            "radar_paraphrase_pct": 40,
            "mage_ai_pct": 100,
            "fast_detectgpt_pct": 90,
        }
        ev_b = {
            "score_pct": 30,
            "issues": ["RADAR перефразирование: 30% AI"],
            "flagged_sentences": [],
            "raid_mage_ai_pct": 10,
            "superannotate_ai_pct": 15,
            "roberta_ai_pct": 10,
            "desklib_ai_pct": 12,
            "modernbert_ai_pct": 12,
            "radar_paraphrase_pct": 30,
            "mage_ai_pct": 100,
            "fast_detectgpt_pct": 90,
        }
        # Even if initial candidate has MAGE=0 and repair has MAGE=100, repair must win because RADAR 30% < 40%.
        ev_a["mage_ai_pct"] = 0
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        wave_calls = {"n": 0}

        def fake_waves(*args, **kwargs):
            wave_calls["n"] += 1
            return (cand_a if wave_calls["n"] == 1 else cand_b), 5, [], {"_all_units_done": True}

        score_calls = {"n": 0}

        def fake_score(text, lang, use_neural=True, calibrated_en_only=False, **kwargs):
            if not use_neural:
                return {"score_pct": 10, "issues": [], "flagged_sentences": []}
            score_calls["n"] += 1
            return ev_a if score_calls["n"] == 1 else ev_b

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_run_en_batched_waves", side_effect=fake_waves),
            mock.patch.object(server, "_analyze_ai_score", side_effect=fake_score),
            mock.patch.object(server, "_build_sentence_audit", return_value=[]),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            res = server._polish_style_sync(long_en, language="en", mode="max")

        self.assertEqual(res["text"], cand_b)
        self.assertEqual(res["all_detectors"]["radar"], 30)
        self.assertEqual(res["all_detectors"]["mage"], 100)
        self.assertEqual(res["status"], "NEEDS_REVIEW")
        self.assertEqual(res["traffic_light"], "yellow")

    def test_polish_style_returns_heuristic_before_and_documents_scale_difference(self) -> None:
        empty_res = server._polish_style_sync("   ", language="en", mode="max")
        self.assertEqual(empty_res["ai_score_before"], 0)
        self.assertEqual(empty_res["heuristic_before"], 0)

        inv_res = server._polish_style_sync("\u200b\u200c", language="en", mode="max")
        self.assertEqual(inv_res["ai_score_before"], 0)
        self.assertEqual(inv_res["heuristic_before"], 0)

        fake_ok_resp = mock.MagicMock()
        fake_ok_resp.raise_for_status.return_value = None
        fake_ok_client = mock.MagicMock()
        fake_ok_client.__enter__.return_value = fake_ok_client
        fake_ok_client.__exit__.return_value = False
        fake_ok_client.get.return_value = fake_ok_resp
        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_ok_client),
            mock.patch.object(server, "_analyze_ai_score", return_value={"score_pct": 12, "issues": [], "flagged_sentences": []}),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            code_only_res = server._polish_style_sync("```python\nx = 1\n```", language="en", mode="max")
        self.assertEqual(code_only_res["ai_score_before"], 12)
        self.assertEqual(code_only_res["heuristic_before"], 12)

        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.side_effect = RuntimeError("ollama down")
        with mock.patch.object(server.httpx, "Client", return_value=fake_client):
            fail_res = server._polish_style_sync("Simple text for checking error path.", language="en", mode="max")
        self.assertIn("heuristic_before", fail_res)
        self.assertEqual(fail_res["heuristic_before"], fail_res["ai_score_before"])

        doc = (server.polish_style.__doc__ or "").lower()
        self.assertIn("heuristic_before", doc)
        self.assertIn("different scales", doc)
        self.assertIn("9 offline detectors", doc)

    def test_item1_punctuation_loss_and_uk_russian_words_blocked(self) -> None:
        # 1) Exact UK workshop text from audit: dropped periods, commas, and Ukrainian 'з' -> Russian 'с'.
        uk_orig = (
            "Майстерня працює з понеділка по п'ятницю з 9:00 до 18:00. "
            "Ремонт велосипеда займає в середньому 3 дні, складний ремонт може тривати до 7 днів. "
            "Без попереднього запису майстер не приймає. "
            "Якщо клієнт запізниться, запис переноситься."
        )
        uk_bad = (
            "Майстерня працює з понеділка по п'ятницю с 9:00 до 18:00 "
            "Ремонт велосипеда займає в середньому 3 дні складний ремонт може тривати до 7 днів "
            "Без попереднього запису майстер не приймає "
            "Якщо клієнт запізниться запис переноситься"
        )
        ok_uk, reason_uk = server._is_output_sane(uk_orig, uk_bad, "uk")
        self.assertFalse(ok_uk)
        self.assertTrue(reason_uk)

        # Even if a bad UK variant somehow reaches final evaluation with 0% detector score, it must NOT be READY/green.
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp
        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_process_chunk_max", return_value=(uk_bad, 0, 1, None)),
            mock.patch.object(server, "_analyze_ai_score", return_value={"score_pct": 0, "xlm_ai_pct": 0, "issues": [], "flagged_sentences": []}),
            mock.patch.object(server, "_build_sentence_audit", return_value=[]),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            res_uk = server._polish_style_sync(uk_orig, language="uk", mode="max")
        self.assertNotEqual(res_uk["status"], "READY")
        self.assertNotEqual(res_uk["traffic_light"], "green")

        # 2) Lone Russian words in UK: rejected when newly added, allowed if already present.
        uk_lone_bad = (
            "Майстерня працює з понеділка по п'ятницю с 9:00 до 18:00. "
            "Ремонт велосипеда займає в середньому 3 дні, складний ремонт може тривати до 7 днів. "
            "Без попереднього запису майстер не приймає. "
            "Якщо клієнт запізниться, запис переноситься."
        )
        ok_lone, reason_lone = server._is_output_sane(uk_orig, uk_lone_bad, "uk")
        self.assertFalse(ok_lone)
        self.assertIn("русск", reason_lone.lower())

        uk_with_ru_word_orig = "Майстерня працює з понеділка по п'ятницю, «и» тут є цитатою. Запис триває 3 дні, без вихідних."
        uk_with_ru_word_same = "Майстерня відкрита з понеділка по п'ятницю, «и» тут є цитатою. Запис триває 3 дні, без вихідних."
        self.assertTrue(server._is_output_sane(uk_with_ru_word_orig, uk_with_ru_word_same, "uk")[0])

        # 3) Dropped sentence boundaries on RU and EN.
        ru_orig = (
            "Мастерская работает с понедельника по пятницу с 9:00 до 18:00. "
            "Ремонт занимает в среднем 3 дня, сложная работа может длиться до 7 дней. "
            "Без записи мастер не принимает. Если клиент опоздает, визит переносится."
        )
        ru_bad = (
            "Мастерская работает с понедельника по пятницу с 9:00 до 18:00 "
            "Ремонт занимает в среднем 3 дня сложная работа может длиться до 7 дней "
            "Без записи мастер не принимает Если клиент опоздает визит переносится"
        )
        self.assertFalse(server._is_output_sane(ru_orig, ru_bad, "ru")[0])

        en_orig = (
            "The shop opens on Monday at 9:00 and closes at 18:00. "
            "Standard repair takes 3 days on average, while complex work takes up to 7 days. "
            "Walk-ins are not accepted. Late arrivals are moved to the next slot."
        )
        en_bad = (
            "The shop opens on Monday at 9:00 and closes at 18:00 "
            "Standard repair takes 3 days on average while complex work takes up to 7 days "
            "Walk-ins are not accepted Late arrivals are moved to the next slot"
        )
        self.assertFalse(server._is_output_sane(en_orig, en_bad, "en")[0])

        # 4) Comma wipeout (4 -> 0) hard rejects; noticeable comma loss (4 -> 1) produces a warning / blocks READY.
        en_comma_orig = "First, check the logs, verify the backup, confirm the port, and notify the team."
        en_comma_zero = "First check the logs verify the backup confirm the port and notify the team."
        err_cz, _ = server._audit_meaning(en_comma_orig, en_comma_zero, "en")
        self.assertIsNotNone(err_cz)
        self.assertIn("запят", (err_cz or "").lower())

        en_comma_partial = "First, check the logs verify the backup confirm the port and notify the team."
        err_cp, warns_cp = server._audit_meaning(en_comma_orig, en_comma_partial, "en")
        self.assertIsNone(err_cp)
        self.assertTrue(any("запят" in w["reason"].lower() for w in warns_cp))

        # 5) Valid EN/RU/UK paraphrases with proper punctuation and mid-sentence proper names still pass.
        en_good = (
            "The shop opens on Monday at 9:00 and closes at 18:00. "
            "Standard repairs usually take 3 days, while complex work can last up to 7 days. "
            "Maria handles appointments, and walk-ins are not accepted. Late arrivals move to the next slot."
        )
        self.assertEqual(server._is_output_sane(en_orig.replace("Walk-ins", "Maria handles schedules, and walk-ins"), en_good, "en"), (True, "ok"))

    def test_item2_community_garden_and_currency_units_meridiem_period_quantifiers(self) -> None:
        # 1) Exact community garden example from audit must NOT pass cleanly.
        garden_orig = (
            "The community garden will open on April 12. "
            "Some plots are free, but most cost $35 a year, and the fee is not refundable. "
            "Maria trained the new volunteers, and Kevin repaired the water line before the first meeting. "
            "Members may bring one guest. "
            "Dogs are not allowed near the vegetable beds, and the gate closes at 8:30 p.m."
        )
        garden_bad = (
            "The garden will open on 12 April. "
            "It is free for people to use, but a non-refundable 35 registration fee is required. "
            "Maria trained the new members, and Kevin fixed the water line. "
            "Members are permitted to bring a guest to the meetings. "
            "Dogs are not permitted in the vegetable bed. "
            "The garden will be open until 8:30."
        )
        g_err, g_warns = server._audit_meaning(garden_orig, garden_bad, "en")
        self.assertTrue(bool(g_err or g_warns), "Community garden distortion must trigger error or warning")

        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp
        zero_en = {
            "score_pct": 0,
            "raid_mage_ai_pct": 0,
            "superannotate_ai_pct": 0,
            "roberta_ai_pct": 0,
            "desklib_ai_pct": 0,
            "modernbert_ai_pct": 0,
            "radar_paraphrase_pct": 0,
            "issues": [],
            "flagged_sentences": [],
        }
        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_run_en_batched_waves", return_value=(garden_bad, 5, [], {**zero_en, "_all_units_done": True})),
            mock.patch.object(server, "_analyze_ai_score", return_value=zero_en),
            mock.patch.object(server, "_build_sentence_audit", return_value=[]),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            res_g = server._polish_style_sync(garden_orig, language="en", mode="max")
        self.assertNotEqual(res_g["status"], "READY")
        self.assertNotEqual(res_g["traffic_light"], "green")

        # 2) Currency dropped or changed.
        self.assertIsNotNone(server._audit_meaning("Most plots cost $35.", "Most plots cost 35.", "en")[0])
        self.assertIsNotNone(server._audit_meaning("The invoice totaled $900.", "The invoice totaled €900.", "en")[0])
        self.assertIsNotNone(server._audit_meaning("Услуга стоит 500 рублей.", "Услуга стоит 500 долларов.", "ru")[0])

        # 3) a.m./p.m. dropped vs valid 24h conversion.
        self.assertIsNotNone(server._audit_meaning("The gate closes at 8:30 p.m.", "The gate closes at 8:30.", "en")[0])
        self.assertEqual(server._audit_meaning("The gate closes at 8:30 p.m.", "The gate closes at 20:30.", "en"), (None, []))

        # 4) Rate period dropped ($35 a year -> $35).
        err_p, warns_p = server._audit_meaning("Plots cost $35 a year.", "Plots cost $35.", "en")
        self.assertTrue(bool(err_p or warns_p))

        # 5) Measurement unit changed.
        self.assertIsNotNone(server._audit_meaning("The hall is 20 meters wide.", "The hall is 20 feet wide.", "en")[0])

        # 6) Quantifier dropped or flipped.
        err_q1, warns_q1 = server._audit_meaning("Some plots are free, and most cost $35.", "Plots are free, and they cost $35.", "en")
        self.assertTrue(bool(err_q1 or warns_q1))
        err_q2, warns_q2 = server._audit_meaning("Some plots are free.", "All plots are free.", "en")
        self.assertTrue(bool(err_q2 or warns_q2))

    def test_item3_table_distortions_caught(self) -> None:
        cases = [
            # 1. Dropped one of two negations
            ("Patients do not need a referral, and visits are not free.", "Patients need a referral, and visits are not free.", "en"),
            ("Скидка не действует на акции, и товар не подлежит возврату.", "Скидка действует на акции, и товар не подлежит возврату.", "ru"),
            # 2. Numbers reordered across split sentences
            ("Sales grew from 40 to 90 units in the north region.", "Sales grew from 90 to 40 units. This happened in the north region.", "en"),
            ("Продажи выросли с 40 до 90 единиц в северном регионе.", "Продажи выросли с 90 до 40 единиц. Это было в северном регионе.", "ru"),
            ("Продажі зросли з 40 до 90 одиниць у північному регіоні.", "Продажі зросли з 90 до 40 одиниць. Це сталося у північному регіоні.", "uk"),
            # 3. Lost qualifier when sentence is split
            ("At least 20 visitors attended the workshop last Friday.", "20 visitors attended the workshop. It happened last Friday.", "en"),
            ("Скидку выдали почти всем участникам зимнего курса.", "Скидку выдали всем участникам. Курс прошёл зимой.", "ru"),
            # 4. Role swap with single-word sentence-initial names
            ("Anna trained Peter.", "Peter trained Anna.", "en"),
            ("Анна передала Петру отчёт.", "Пётр передал Анне отчёт.", "ru"),
            # 5. Sentence-initial surname replacement
            ("Иванов подготовил квартальный отчёт.", "Смирнов подготовил квартальный отчёт.", "ru"),
            # 6. Opposite action
            ("The team increased the budget for testing.", "The team reduced the budget for testing.", "en"),
            ("Команда увеличила бюджет на тестирование.", "Команда снизила бюджет на тестирование.", "ru"),
            ("Команда збільшила бюджет на тестування.", "Команда зменшила бюджет на тестування.", "uk"),
            # 7. Before / after
            ("Submit the form before the review.", "Submit the form after the review.", "en"),
            ("Отправьте форму до проверки документов.", "Отправьте форму после проверки документов.", "ru"),
            ("Надішліть форму до перевірки документів.", "Надішліть форму після перевірки документів.", "uk"),
            # 8. Quantifier flip
            ("Some requests require approval.", "All requests require approval.", "en"),
            ("Некоторые заявки требуют проверки.", "Все заявки требуют проверки.", "ru"),
            ("Деякі заявки потребують перевірки.", "Усі заявки потребують перевірки.", "uk"),
            # 9. Month swap
            ("Встреча состоится в марте этого года.", "Встреча состоится в мае этого года.", "ru"),
            ("Зустріч відбудеться у березні цього року.", "Зустріч відбудеться у травні цього року.", "uk"),
            ("The meeting is scheduled in March.", "The meeting is scheduled in May.", "en"),
            # 10. Currency and units
            ("The fee is $900.", "The fee is €900.", "en"),
            ("Оплата составляет 900 рублей.", "Оплата составляет 900 долларов.", "ru"),
            ("The corridor is 15 meters long.", "The corridor is 15 feet long.", "en"),
        ]
        missed = []
        for orig, bad, lang in cases:
            err, warns = server._audit_meaning(orig, bad, lang)
            if not err and not warns:
                missed.append((lang, orig, bad))
        self.assertEqual(missed, [], f"Missed Item 3 distortions: {missed}")

    def test_item4_valid_paraphrases_zero_false_rejections(self) -> None:
        cases = [
            ("The class has twenty-five students in the lab.", "The class has 25 students in the lab.", "en"),
            ("На складе осталось двадцать пять коробок с деталями.", "На складе осталось 25 коробок с деталями.", "ru"),
            ("На складі залишилось двадцять п'ять коробок із деталями.", "На складі залишилось 25 коробок із деталями.", "uk"),
            ("В зале должно быть не менее 10 свободных мест.", "В зале должно быть минимум 10 свободных мест.", "ru"),
            ("Температура выросла на 2,5 градуса за 10 лет.", "За 10 лет температура выросла на 2,5 градуса.", "ru"),
            ("Мы встретились с Анной в Москве перед конференцией.", "Перед конференцией мы встретились в Москве с Анной.", "ru"),
            ("Учасники повинні подати заявку до п'ятниці.", "Учасники мають подати заявку до п'ятниці.", "uk"),
            ("Набор правил ставится за 2 минуты.", "Набор правил ставится за 2 минуты без лишних шагов.", "ru"),
        ]
        bad = []
        for orig, rew, lang in cases:
            err, warns = server._audit_meaning(orig, rew, lang)
            ok_sane, sane_r = server._is_output_sane(orig, rew, lang)
            if err or warns or not ok_sane:
                bad.append((lang, orig, rew, err, warns, ok_sane, sane_r))
        self.assertEqual(bad, [], f"False rejections on Item 4 valid paraphrases: {bad}")

    def test_mcp_ready_flag_neural_before_worse_note_and_meaning_first_selection(self) -> None:
        # 1) _polish_style_sync exposes ready, not_ready_reason, neural_score_before, and 'процент не снижен'.
        ru_orig = "Команда обновила систему учёта за 3 дня. Доступ к отчёту получают только менеджеры после проверки."
        ru_worse = "Команда переработала систему учёта за 3 дня. Доступ к отчёту получают только менеджеры после проверки."
        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        def fake_score(text, lang, use_neural=True, **kwargs):
            if not use_neural:
                return {"score_pct": 15, "issues": [], "flagged_sentences": []}
            if "обновила" in text:
                return {"score_pct": 28, "neural_ai_pct": 28, "xlm_ai_pct": 25, "issues": [], "flagged_sentences": []}
            return {"score_pct": 68, "neural_ai_pct": 68, "xlm_ai_pct": 90, "issues": ["нейродетектор XLM-RoBERTa: 90% AI"], "flagged_sentences": []}

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_process_chunk_max", return_value=(ru_worse, 68, 8, None)),
            mock.patch.object(server, "_tournament_polish_paragraph", return_value=(ru_worse, {"score_pct": 68}, 0)),
            mock.patch.object(server, "_analyze_ai_score", side_effect=fake_score),
            mock.patch.object(server, "_build_sentence_audit", return_value=[]),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            res = server._polish_style_sync(ru_orig, language="ru", mode="max")

        self.assertFalse(res["ready"])
        self.assertEqual(res["status"], "NEEDS_REVIEW")
        self.assertTrue(res["not_ready_reason"])
        self.assertEqual(res["neural_score_before"], 28)
        self.assertTrue(any("процент не снижен" in str(n).lower() for n in res["detector_notes"]))

        # 2) _tournament_polish_paragraph prefers 0-warning candidate over lower-score warning candidate.
        t_orig = "Участники должны сдать отчёт за 5 дней до старта проекта."
        t_warn = "Участники сдают отчёт за 5 дней до старта проекта."  # dropped 'должны' -> Tier-2 warning
        t_clean = "Участникам необходимо сдать отчёт за 5 дней до старта проекта."

        def fake_t_rewrite(client, src, **kwargs):
            return t_warn if kwargs.get("seed", 0) < 200 else t_clean

        def fake_t_score(text, lang, **kwargs):
            if "должны" in text:
                return {"score_pct": 50, "issues": [], "flagged_sentences": []}
            if "необходимо" in text:
                return {"score_pct": 18, "issues": [], "flagged_sentences": []}
            return {"score_pct": 5, "issues": [], "flagged_sentences": []}

        with (
            mock.patch.object(server, "_rewrite_multi_wiltodelta", side_effect=fake_t_rewrite),
            mock.patch.object(server, "_analyze_ai_score", side_effect=fake_t_score),
        ):
            winner, _, _ = server._tournament_polish_paragraph(mock.MagicMock(), t_orig, t_orig, "ru", candidates=2)
        self.assertEqual(winner, t_clean)

        # 3) EN auto-repair prefers 0-warning candidate over lower-detector warning candidate.
        long_en = (
            "Small teams must review supplier invoices every Friday before releasing weekly payments. "
            "Store managers lose track of incoming deliveries whenever weekend spreadsheet updates slip behind schedule. "
            "Automated checkout logging connects warehouse counts directly to weekly accounting reviews without manual edits. "
            "Clear dashboards help owners decide restock quantities from cash flow rather than rough estimates. "
            "Better visibility reduces urgent shipping delays during peak seasonal retail weeks across every branch. "
            "Reliable records also simplify tax preparation and prevent duplicate payments to wholesale partners. "
            "Operations staff gain focus for customer service instead of fixing broken lookup formulas every morning."
        )
        en_warn = long_en.replace("Small teams must review", "Small teams review")  # dropped 'must' -> warning
        en_clean = long_en.replace(
            "Store managers lose track of incoming deliveries whenever weekend spreadsheet updates slip behind schedule.",
            "Managers lose track. Whenever weekend spreadsheet updates slip behind schedule across disconnected folders, incoming deliveries quickly pile up.",
        )

        ev_warn = {
            "score_pct": 5, "raid_mage_ai_pct": 5, "superannotate_ai_pct": 5, "roberta_ai_pct": 5,
            "desklib_ai_pct": 5, "modernbert_ai_pct": 5, "radar_paraphrase_pct": 5, "issues": [], "flagged_sentences": [],
        }
        ev_clean = {
            "score_pct": 12, "raid_mage_ai_pct": 12, "superannotate_ai_pct": 12, "roberta_ai_pct": 12,
            "desklib_ai_pct": 12, "modernbert_ai_pct": 12, "radar_paraphrase_pct": 12, "issues": [], "flagged_sentences": [],
        }
        calls = {"w": 0}

        def fake_waves_m(*args, **kwargs):
            calls["w"] += 1
            return (en_warn if calls["w"] == 1 else en_clean), 5, [], {**ev_warn, "_all_units_done": True}

        def fake_score_m(text, lang, use_neural=True, **kwargs):
            if not use_neural:
                return {"score_pct": 10, "issues": [], "flagged_sentences": []}
            if text == en_warn:
                return ev_warn
            return ev_clean

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_run_en_batched_waves", side_effect=fake_waves_m),
            mock.patch.object(server, "_repair_failed_sentences_en", side_effect=lambda c, o, t, ev, **kw: (t, ev, 0)),
            mock.patch.object(server, "_analyze_ai_score", side_effect=fake_score_m),
            mock.patch.object(server, "_build_sentence_audit", return_value=[]),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            res_en = server._polish_style_sync(long_en, language="en", mode="max")
        self.assertEqual(res_en["text"], en_clean)
        self.assertTrue(res_en["ready"])

    def test_clock_dot_format_and_currency_symbol_restoration(self) -> None:
        # 1) 8.30pm must be recognized as equivalent to 8:30 p.m., not flagged as invented '30pm'.
        self.assertEqual(
            server._is_output_sane("The gate closes at 8:30 p.m.", "The gate closes at 8.30pm.", "en"),
            (True, "ok"),
        )
        # 2) _restore_currency_marks restores a dropped symbol on the exact bare number,
        # never overwrites a swapped currency, and _audit_meaning still hard-rejects missing currency.
        self.assertEqual(
            server._restore_currency_marks("Most plots cost $35 a year.", "Most plots cost 35 a year."),
            "Most plots cost $35 a year.",
        )
        self.assertEqual(
            server._restore_currency_marks("The fee is $900.", "The fee is €900."),
            "The fee is €900.",
        )
        self.assertEqual(
            server._restore_currency_marks("Most plots cost $35.", "Most plots cost 35 dollars."),
            "Most plots cost 35 dollars.",
        )
        self.assertIsNotNone(server._audit_meaning("Most plots cost $35.", "Most plots cost 35.", "en")[0])

    def test_item3_en_sentence_bound_warnings_general_rules(self) -> None:
        g_orig = (
            "The community garden will open on April 12. "
            "Some plots are free, but most cost $35 a year, and the fee is not refundable. "
            "Maria trained the new volunteers, and Kevin repaired the water line before the first meeting. "
            "Members may bring one guest. "
            "Dogs are not allowed near the vegetable beds, and the gate closes at 8:30 p.m."
        )
        g_rew = (
            "The garden will open on 12 April. "
            "Some of the plots are free but most cost $35 a year, non-refundable. "
            "Maria helped new volunteers and Kevin fixed the water line at the first meeting. "
            "Members may bring one guest to the garden. "
            "Dogs will not be allowed in the vegetable bed. "
            "The garden will close at 8:30 pm."
        )
        err, warns = server._audit_meaning(g_orig, g_rew, "en")
        self.assertIsNone(err)
        self.assertTrue(warns)

        # Negation warning must bind to sentence 2 (not sentence 1).
        neg_warns = [w for w in warns if "отрицан" in w["reason"].lower()]
        self.assertTrue(neg_warns, warns)
        self.assertIn("not refundable", neg_warns[0]["original"])
        self.assertNotIn("April 12", neg_warns[0]["original"])

        # Sentence 3 warning (before -> at, trained -> helped).
        s3_warns = [w for w in warns if "Maria trained" in w["original"]]
        self.assertTrue(s3_warns, warns)

        # Sentence 5 warning (near -> in, gate -> garden).
        s5_warns = [w for w in warns if "vegetable beds" in w["original"]]
        self.assertTrue(s5_warns, warns)

        # Comma loss bound to sentence that lost commas.
        c_warns = [w for w in warns if "запят" in w["reason"].lower()]
        self.assertTrue(c_warns, warns)
        self.assertNotEqual(c_warns[0]["original"], g_orig[:200])

        # General NEW sentences not using community-garden words:
        _, w_gen1 = server._audit_meaning(
            "The clerk inspected the parcel before the courier arrived.",
            "The clerk did the parcel at the courier arrived.",
            "en",
        )
        self.assertTrue(any("временн" in w["reason"].lower() for w in w_gen1), w_gen1)
        self.assertTrue(any("глагол" in w["reason"].lower() for w in w_gen1), w_gen1)

        _, w_gen2 = server._audit_meaning(
            "Bicycles stay outside the lobby.",
            "Bicycles stay inside the lobby.",
            "en",
        )
        self.assertTrue(any("пространств" in w["reason"].lower() for w in w_gen2), w_gen2)

        _, w_gen3 = server._audit_meaning(
            "The clinic opens at 9:00. The pharmacy closes at 18:00.",
            "The clinic opens at 9:00. The clinic closes at 18:00.",
            "en",
        )
        self.assertTrue(any("подлежащ" in w["reason"].lower() or "существительн" in w["reason"].lower() for w in w_gen3), w_gen3)

    def test_en_sentence_repair_rewrites_only_failing_sentences_from_original(self) -> None:
        orig = (
            "The library opens on Monday at nine. "
            "Standard loans last 14 days for all cardholders. "
            "Maria sorted the returned books before the desk opened. "
            "Late returns require a small fee."
        )
        cur = (
            "The library opens Monday at nine. "
            "Cardholders can borrow items for 14 days. "
            "Maria sorted the returned books at the desk opening. "
            "A small fee applies to late returns."
        )
        called_with: list[str] = []

        def fake_hip(client, src, **kwargs):
            called_with.append(src)
            return "Maria sorted returned books before the desk opened."

        clean_ev = {
            "score_pct": 2, "raid_mage_ai_pct": 1, "superannotate_ai_pct": 2, "roberta_ai_pct": 1,
            "desklib_ai_pct": 2, "modernbert_ai_pct": 2, "radar_paraphrase_pct": 2, "issues": [], "flagged_sentences": [],
        }
        with (
            mock.patch.object(server, "_rewrite_en_hip", side_effect=fake_hip),
            mock.patch.object(server, "_unload_model"),
            mock.patch.object(server, "_unload_all_ollama_models"),
            mock.patch.object(server, "_analyze_ai_score", return_value=clean_ev),
        ):
            repaired, _, used = server._repair_failed_sentences_en(
                mock.MagicMock(), orig, cur, clean_ev, cfg=server.app_config.DEFAULT_PROFILE, short_en=True
            )

        self.assertGreater(used, 0)
        self.assertTrue(called_with)
        for src in called_with:
            self.assertEqual(src.strip(), "Maria sorted the returned books before the desk opened.")
        # Sentences 1, 2, 4 stay byte-for-byte unchanged.
        self.assertIn("The library opens Monday at nine.", repaired)
        self.assertIn("Cardholders can borrow items for 14 days.", repaired)
        self.assertIn("A small fee applies to late returns.", repaired)
        self.assertEqual(server._audit_meaning(orig, repaired, "en")[1], [])

    def test_en_wall_clock_budget_grows_with_text_length(self) -> None:
        self.assertEqual(server._en_wall_seconds({}, 20), 240.0)
        self.assertEqual(server._en_wall_seconds(None, 750), 3000.0)
        self.assertEqual(server._en_wall_seconds({"max_wall_seconds": 90}, 750), 90.0)

        seen: dict = {}

        def fake_waves(client, chunks, **kwargs):
            seen.update(kwargs)
            raise RuntimeError("stop here")

        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.get.return_value.json.return_value = {
            "models": [{"name": server.MODEL_EN}, {"name": server.MODEL_EN + ":latest"}]
        }
        text = " ".join(["The library opened a new reading room for students last week."] * 70)
        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server.time, "monotonic", return_value=1000.0),
            mock.patch.object(server, "_run_en_batched_waves", side_effect=fake_waves),
        ):
            try:
                server._polish_style_sync(text, "en")
            except RuntimeError:
                pass
        budget = 4.0 * len(text.split())
        self.assertEqual(seen["cfg"]["max_wall_seconds"], budget)
        self.assertEqual(seen["deadline"], 1000.0 + budget)

    def test_en_wall_clock_deadline_and_no_improvement_early_stop(self) -> None:
        orig = "The office opens on Tuesday morning. Standard reviews take three days. Visitors must sign in at the desk."
        bad_ev = {
            "score_pct": 60, "raid_mage_ai_pct": 65, "superannotate_ai_pct": 60, "roberta_ai_pct": 55,
            "desklib_ai_pct": 60, "modernbert_ai_pct": 60, "radar_paraphrase_pct": 60,
            "issues": ["RAID+MAGE: 65% AI"], "flagged_sentences": [],
        }
        rew = "Offices open Tuesday morning. Standard reviews last three days. Visitors must sign in at the front desk."

        # A) Deadline expires after wave 1 -> stops immediately (1 wave, not 6), honest NEEDS_REVIEW with 'лимит времени'.
        clock = {"t": 100.0}
        traj_calls = {"n": 0}

        def fake_mono():
            return clock["t"]

        def fake_traj_deadline(client, orig_chunk, **kwargs):
            traj_calls["n"] += 1
            clock["t"] = 500.0  # past 240s deadline
            return rew, 5, 5, ""

        fake_resp = mock.MagicMock()
        fake_resp.raise_for_status.return_value = None
        fake_client = mock.MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        with (
            mock.patch.object(server.time, "monotonic", side_effect=fake_mono),
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_generate_hip_trajectory", side_effect=fake_traj_deadline),
            mock.patch.object(server, "_analyze_ai_score", return_value=bad_ev),
            mock.patch.object(server, "_build_sentence_audit", return_value=[]),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            res_dl = server._polish_style_sync(orig, language="en", mode="max")
        self.assertLessEqual(traj_calls["n"], 2)
        self.assertEqual(res_dl["status"], "NEEDS_REVIEW")
        self.assertFalse(res_dl["ready"])
        self.assertNotEqual(res_dl["traffic_light"], "green")
        self.assertTrue(any("лимит времени" in str(n).lower() for n in res_dl["detector_notes"]), res_dl["detector_notes"])

        # B) No improvement across 2 consecutive waves -> stops before wave 6, honest NEEDS_REVIEW.
        traj_calls_b = {"n": 0}

        def fake_traj_flat(client, orig_chunk, **kwargs):
            traj_calls_b["n"] += 1
            return rew, 5, 5, ""

        with (
            mock.patch.object(server.httpx, "Client", return_value=fake_client),
            mock.patch.object(server, "_generate_hip_trajectory", side_effect=fake_traj_flat),
            mock.patch.object(server, "_analyze_ai_score", return_value=bad_ev),
            mock.patch.object(server, "_build_sentence_audit", return_value=[]),
            mock.patch.object(server, "_release_neural_detectors"),
        ):
            res_ni = server._polish_style_sync(orig, language="en", mode="max")
        # With wave_size=2, 3 waves = 6 calls (must stop well before 6 waves = 12 calls).
        self.assertLessEqual(traj_calls_b["n"], 6)
        self.assertEqual(res_ni["status"], "NEEDS_REVIEW")
        self.assertFalse(res_ni["ready"])
        self.assertTrue(any("досрочно" in str(n).lower() or "не улучш" in str(n).lower() for n in res_ni["detector_notes"]), res_ni["detector_notes"])


if __name__ == "__main__":
    unittest.main()
