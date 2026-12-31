#!/usr/bin/env python3
"""Local MCP server for private max-quality text rewriting with local AI-style scoring and auto-refinement."""

from __future__ import annotations

import asyncio
import gc
import json
import logging
import math
import os
import re
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Literal

import httpx

# Cross-platform CPU thread cap so PyTorch/OpenMP detectors never starve the desktop UI
_CPU_THREAD_CAP = str(min(4, max(2, (os.cpu_count() or 4) // 2)))
for _env_key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_env_key, _CPU_THREAD_CAP)
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
_torch_threads_configured = False


def _configure_torch_threads(torch_module) -> None:
    global _torch_threads_configured
    if _torch_threads_configured:
        return
    try:
        torch_module.set_num_threads(int(_CPU_THREAD_CAP))
        _torch_threads_configured = True
    except Exception:
        pass


from mcp.server.mcpserver import Context, MCPServer

import config as app_config

if hasattr(sys.stderr, "reconfigure"):
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

logging.basicConfig(
    level=logging.INFO,
    stream=sys.stderr,
    format="%(asctime)s [style-editor] %(levelname)s: %(message)s",
)
log = logging.getLogger("style-editor")


class _JobLogHandler(logging.Handler):
    """Forwards log records emitted by a specific worker thread to a live UI callback."""

    def __init__(self, thread_id: int, callback: Callable[[dict], None]) -> None:
        super().__init__(level=logging.INFO)
        self._thread_id = thread_id
        self._callback = callback

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread != self._thread_id:
            return
        try:
            self._callback(
                {
                    "ts": time.strftime("%H:%M:%S", time.localtime(record.created)),
                    "level": record.levelname,
                    "message": record.getMessage(),
                }
            )
        except Exception:
            pass


@contextmanager
def capture_job_logs(callback: Callable[[dict], None] | None):
    if callback is None:
        yield
        return
    handler = _JobLogHandler(threading.get_ident(), callback)
    log.addHandler(handler)
    try:
        yield
    finally:
        log.removeHandler(handler)


BASE_DIR = Path(__file__).resolve().parent

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
MODEL_EN = os.getenv("STYLE_EDITOR_MODEL_EN", "hip-llama3-8b:latest")
HIP_EN_ROUNDS = int(os.getenv("STYLE_EDITOR_HIP_ROUNDS", "5"))
HIP_WAVE_SIZE = int(os.getenv("STYLE_EDITOR_WAVE_SIZE", "2"))
HIP_MAX_WAVES = int(os.getenv("STYLE_EDITOR_MAX_WAVES", "6"))
HIP_MAX_TRAJECTORIES = int(
    os.getenv("STYLE_EDITOR_MAX_TRAJECTORIES", str(HIP_WAVE_SIZE * HIP_MAX_WAVES))
)
RU_UK_WAVE_SIZE = 4
RU_UK_MAX_WAVES = int(os.getenv("STYLE_EDITOR_MULTI_WAVES", "5"))
RU_UK_MAX_PASSES = int(
    os.getenv("STYLE_EDITOR_MULTI_PASSES", str(RU_UK_WAVE_SIZE * RU_UK_MAX_WAVES))
)
EN_TARGET_CV = 0.35
EN_TARGET_AVG_W = 18.5
EN_TARGET_MAX_W = 36
EN_TARGET_DESKLIB = 18
MODEL_MULTI = os.getenv(
    "STYLE_EDITOR_MODEL_MULTI",
    "hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M",
)
DETECTOR_MODEL_ID = "fakespot-ai/roberta-base-ai-text-detection-v1"
DESKLIB_MODEL_ID = "desklib/ai-text-detector-v1.01"
MODERNBERT_MODEL_ID = "rasbt/ai-text-detector-modernbert"
RADAR_MODEL_ID = "TrustSafeAI/RADAR-Vicuna-7B"
RAID_MAGE_MODEL_ID = "GeorgeDrayson/modernbert-ai-detection-raid-mage"
MAGE_MODEL_ID = "yaful/MAGE"
XLM_DETECTOR_MODEL_ID = "yaya36095/xlm-roberta-text-detector"
SUPERANNOTATE_MODEL_ID = "SuperAnnotate/ai-detector"
FAST_DETECTGPT_MODEL_ID = "openai-community/gpt2-medium"

KEEP_ALIVE = "2m"  # keep model hot across a full wave; explicitly unloaded before detectors and at exit
CHUNK_MAX_CHARS = 1800
REQUEST_TIMEOUT = 300.0
EXPECTED_DETECTOR_COUNT = 9
EN_MAX_WALL_SECONDS = 240.0
EN_WALL_SECONDS_PER_WORD = 4.0


def _en_wall_seconds(cfg: dict | None, word_count: int) -> float:
    """Time budget for an EN rewrite: the configured value, or one that grows with the text."""
    configured = (cfg or {}).get("max_wall_seconds")
    if configured is not None:
        return float(configured)
    return max(EN_MAX_WALL_SECONDS, EN_WALL_SECONDS_PER_WORD * word_count)

TARGET_AI_PCT = 10  # Relentless zero-AI target across all local detectors
MIN_REWRITE_WORDS = 0
MIN_REWRITE_CHARS = 0

EN_FORMAL_SYSTEM_PROMPT = (
    "You are an experienced human editor polishing English prose into plain, direct, educated "
    "style suitable for college essays, reports, and professional business writing (think George Orwell's clarity). "
    "Strict rules:\n"
    "1. ZERO slang, profanity, ellipses (...), exclamation marks, added rhetorical questions, or broken sentence fragments.\n"
    "2. ZERO stuffy bureaucratic filler (never use 'inquiries', 'commence', 'utilize', 'replicate', "
    "'assessment', 'obligations', 'truncated', 'vacant', 'supplementary', 'endeavor', 'furthermore', "
    "'moreover', 'additionally', 'consequently', 'ultimately').\n"
    "3. Avoid all common AI writing patterns: no lists of three ('A, B, and C'), no 'not just X, but Y', "
    "no 'delve/leverage/foster/underscore/pivotal/tapestry/seamless/transformative', no trailing '-ing' commentary clauses.\n"
    "4. Keep sentences clear and varied in length (mostly 8 to 32 words; never glue clauses into 50+ word run-ons).\n"
    "5. Preserve EVERY fact, number, time, unit (hours, minutes, %), date, URL, inline code, quotation, "
    "and Markdown structure with 100% fidelity. Do NOT invent new facts or weekdays.\n"
    "6. Output ONLY the rewritten text, with no preamble, notes, or markdown wrappers."
)

RAIW_PROMPT = (
    "Rewrite the user's passage into natural, clear, direct prose in the exact same language. "
    "Vary sentence length gently and remove AI clichés, while keeping the exact meaning of every sentence. "
    "Preserve every concrete fact, number, unit (minutes, hours, %), date, technical term, name, URL, "
    "inline code, quotation, and Markdown structure with 100% fidelity. "
    "Keep proper punctuation (all periods between sentences, commas, colons) and NEVER switch languages "
    "(e.g. never mix Russian words like 'с', 'и', 'только' into Ukrainian text). "
    "NEVER add first-person voice (I/my/я/мій) if absent in the original, NEVER add emojis or emoticons, "
    "NEVER invent new facts or examples, and do not include preamble."
)

mcp = MCPServer("style-editor")

_last_loaded_model: str | None = None
_neural_detector_cache: tuple | None = None
_neural_detector_failed: bool = False
_desklib_detector_cache: tuple | None = None
_desklib_detector_failed: bool = False
_modernbert_detector_cache: tuple | None = None
_modernbert_detector_failed: bool = False
_radar_detector_cache: tuple | None = None
_radar_detector_failed: bool = False
_raid_mage_detector_cache: tuple | None = None
_raid_mage_detector_failed: bool = False
_mage_detector_cache: tuple | None = None
_mage_detector_failed: bool = False
_xlm_detector_cache: tuple | None = None
_xlm_detector_failed: bool = False
_superannotate_detector_cache: tuple | None = None
_superannotate_detector_failed: bool = False
_fast_detectgpt_cache: tuple | None = None
_fast_detectgpt_failed: bool = False

_INVISIBLE_RE = re.compile(r"[\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff\u00ad]")
_WEIRD_SPACES_RE = re.compile(r"[\u00a0\u2000-\u200a\u202f\u205f\u3000]")
_UK_CHARS_RE = re.compile(r"[іїєґІЇЄҐ]")
_RU_ONLY_CHARS_RE = re.compile(r"[ыэъёЫЭЪЁ]")
_CYRILLIC_RE = re.compile(r"[а-яА-ЯёЁіїєґІЇЄҐ]")
_LATIN_RE = re.compile(r"[a-zA-Z]")

_URL_RE = re.compile(r"https?://[^\s)>\]]+")
_CODE_RE = re.compile(r"`[^`\n]+`")
_NUM_RE = re.compile(r"\d+(?:[.,:]\d+)*")
_QUOTE_RE = re.compile(r"«([^»]+)»|“([^”]+)”|\"([^\"\n]+)\"")
_ODD_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\U0001F000-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\uFE0F]")
_EMOJI_EMOTICON_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\uFE0F]"
    r"|(?:^|\s)(?:[:;=]-?[)D(P/\\]|<3)(?=\s|$|[.,!?])"
)
_FIRST_PERSON_EN_I_RE = re.compile(r"\bI(?:'m|'ve|'d|'ll)?\b")
_FIRST_PERSON_EN_MY_RE = re.compile(r"\b(?:my|mine|myself)\b", re.I)
_FIRST_PERSON_EN_WE_RE = re.compile(r"\b(?:we|our|ours|we're|we've|we'll)\b", re.I)
_FIRST_PERSON_CYR_RE = re.compile(
    r"\b(?:я|мой|моя|моё|мои|мне|меня|мной|мій|моє|мої|мені|мене|мною)\b", re.I
)
_NUM_WORDS_2_12: dict[str, tuple[str, ...]] = {
    "2": ("two", "два", "две", "дві", "двох", "двух"),
    "3": ("three", "три", "трёх", "трех", "трьох"),
    "4": ("four", "четыре", "чотири", "четырёх", "четырех", "чотирьох"),
    "5": ("five", "пять", "п'ять", "п’ять", "пяти", "п'яти"),
    "6": ("six", "шесть", "шість", "шести"),
    "7": ("seven", "семь", "сім", "семи"),
    "8": ("eight", "восемь", "вісім", "восьми"),
    "9": ("nine", "девять", "дев'ять", "дев’ять", "девяти"),
    "10": ("ten", "десять", "десяти"),
    "11": ("eleven", "одиннадцать", "одинадцять"),
    "12": ("twelve", "двенадцать", "дванадцять"),
}
_CONTENT_STOPWORDS = frozenset({
    "about", "after", "again", "their", "there", "these", "those", "which", "while", "where",
    "would", "could", "should", "other", "being", "through", "between", "because", "before",
    "every", "under", "still", "never", "might", "often", "really", "actually", "people",
    "который", "которая", "которые", "которых", "потому", "чтобы", "когда", "более", "менее",
    "только", "также", "очень", "может", "можно", "нужно", "будет", "через", "между", "после",
    "перед", "около", "этого", "этой", "этих", "быть", "того", "всего", "своей", "своих",
    "який", "яка", "які", "яких", "тому", "щоби", "коли", "більш", "менш", "тільки", "також",
    "дуже", "може", "можна", "треба", "через", "після", "перед", "близько", "цього", "цієї",
})
_STUTTER_RE = re.compile(r"\b(\w+(?:\s+\w+)?)(?:\s+\1){2,}\b", re.I)
_LATIN_WORD_RE = re.compile(r"\b[A-Za-z]{3,}\b")
_SLANG_PROFANITY_RE = re.compile(
    r"\b(?:shit|shitty|fuck|fucking|damn|crap|crappy|sucks|btw|gonna|wanna|idk|tbh|lol|lmao|cuz|folks|"
    r"mins|hrs|ton of|tons of|pretty awesome|stalker-mode)\b"
    r"|\betc\s+etc\b|\bhere's the deal\b|\.{3,}",
    re.I,
)
_STUFFY_EN_RE = re.compile(
    r"\b(?:inquiries|commence|commences|utilize|utilizing|replicate|obligations|"
    r"truncated|supplementary|endeavor|inaugurat\w*|demarcated|milieu)\b",
    re.I,
)
_EN_WEEKDAYS = {"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}
_FRAGMENT_START_RE = re.compile(r"(?:^|[.!?]\s+)Like\s+[a-z]", re.M)
_AI_OPENERS_EN_RE = re.compile(
    r"^(?:however|moreover|furthermore|additionally|ultimately|overall|consequently|"
    r"therefore|in addition|on the other hand|in conclusion|notably|importantly|"
    r"interestingly|significantly)\b",
    re.I,
)
_AI_PASSIVE_EN_RE = re.compile(
    r"\b(?:has become increasingly|can be seen as|is designed to|serves as a|"
    r"plays a (?:crucial|key|vital|pivotal) role|it is (?:important|crucial|essential|worth) to)\b",
    re.I,
)
# Official GPTZero 5.0b 10 AI Patterns + AI Vocab (2025-2026 taxonomy)
_NOT_JUST_BUT_RE = re.compile(
    r"\bnot\s+(?:just|only|merely|simply)\b[^.!?]{2,80}\bbut\b"
    r"|\bне\s+(?:просто|только|лишь)\b[^.!?]{2,80}\bа\b"
    r"|\bне\s+(?:просто|тільки|лише)\b[^.!?]{2,80}\bа\s+(?:й|і|також)?\b",
    re.I,
)
_PHANTOM_EXPERTS_RE = re.compile(
    r"\b(?:experts argue|experts say|studies show|researchers suggest|critics point out|"
    r"many people believe|analysts note|эксперты считают|исследования показывают|"
    r"учёные отмечают|експерти вважають|дослідження показують)\b",
    re.I,
)
_EMPTY_COMMENTARY_RE = re.compile(
    r"\b(?:only time will tell|time will only tell|remains to be seen|in the grand scheme of things|"
    r"it goes without saying|at the end of the day|время покажет|час покаже)\b",
    re.I,
)
_SALES_OVERBLOWN_RE = re.compile(
    r"\b(?:game-?changer|game-?changing|cutting-?edge|next-?level|seamless(?:ly)?|"
    r"unlock the potential|reshaping the future|marking a pivotal|fundamental transformation|"
    r"revolutioniz(?:e|ing)|transformative|empower(?:ing)?)\b",
    re.I,
)
_FORMULAIC_METAPHOR_RE = re.compile(
    r"\b(?:tapestry of|beacon of|double-?edged sword|silver bullet|uncharted waters|"
    r"linchpin|cornerstone of|палка о двух концах|палиця з двома кінцями)\b",
    re.I,
)
_DRESSED_VERBS_VOCAB_RE = re.compile(
    r"\b(?:delve(?:s|d|ing)?|leverag(?:e|es|ed|ing)|facilitat(?:e|es|ed|ing)|"
    r"bolster(?:s|ed|ing)?|spearhead(?:s|ed|ing)?|underscor(?:e|es|ed|ing)|"
    r"showcas(?:e|es|ed|ing)|foster(?:s|ed|ing)?|cultivat(?:e|es|ed|ing)|"
    r"streamlin(?:e|es|ed|ing)|harness(?:es|ed|ing)?|embark(?:s|ed|ing)?|"
    r"illuminat(?:e|es|ed|ing)|pivotal|paramount|nuanced|testament|tapestry)\b",
    re.I,
)
_UNNECESSARY_CAVEAT_RE = re.compile(
    r"\b(?:it is important to remember|while there are challenges|no system is perfect|"
    r"of course,?\s+there are|стоит помнить,?\s+что|варто пам['’]ятати,?\s+що)\b",
    re.I,
)
# Wikipedia:Signs of AI writing (WP:AISIGNS) + Turnitin/Copyleaks tell: trailing -ing commentary
_TRAILING_PARTICIPIAL_RE = re.compile(
    r",\s+(?:thereby\s+)?(?:marking|underscoring|highlighting|ensuring|reflecting|fostering|"
    r"paving the way|demonstrating|illustrating|showcasing|emphasizing|reinforcing|"
    r"signaling|shaping)\b[^.!?]{3,90}[.!?]",
    re.I,
)
_PREAMBLE_LINE_RE = re.compile(
    r"^(?:(?:sure|certainly|of course)[,!.]?\s+)?"
    r"(?:here(?:'s| is) (?:the |a |your )?(?:rewritten|revised|humanized|updated|edited) (?:text|version|passage|draft)|"
    r"rewritten (?:text|version)|вот (?:переписанный|готовый|обновлённый) текст|"
    r"ось переписаний текст)\s*:\s*\n+",
    re.I,
)

_CLICHES: dict[str, tuple[str, ...]] = {
    "en": (
        "in today's fast-paced",
        "in today's digital",
        "in the ever-evolving",
        "it is crucial to",
        "it is important to note",
        "it is worth noting",
        "it is essential to",
        "delve into",
        "tapestry",
        "cornerstone",
        "a testament to",
        "underscores the",
        "pivotal role",
        "plays a crucial role",
        "digital landscape",
        "furthermore,",
        "moreover,",
        "in conclusion,",
        "ultimately,",
        "navigating the",
        "robust ",
        "comprehensive ",
        "serves as a",
        "not only",
        "foster ",
        "leverage ",
        "realm of",
        "paramount",
        "indispensable",
        "the rise of",
        "there is also a",
        "the best solution",
        "in the end,",
        "the problem is that",
        "neither ",
        " nor ",
        "on one hand",
        "on the other hand",
        "serves as a reminder",
        "at the end of the day",
        "it is worth mentioning",
        "plays a vital role",
        "a wide range of",
    ),
    "ru": (
        "в современном мире",
        "важно отметить",
        "стоит отметить",
        "необходимо отметить",
        "необходимо подчеркнуть",
        "кроме того,",
        "более того,",
        "таким образом,",
        "в заключение",
        "подводя итог",
        "ключевую роль",
        "значительное влияние",
        "существенное влияние",
        "на сегодняшний день",
        "неотъемлемой частью",
        "в условиях стремительного",
        "является важнейшим",
        "широкий спектр",
    ),
    "uk": (
        "у сучасному світі",
        "в сучасному світі",
        "важливо зазначити",
        "варто зазначити",
        "необхідно зазначити",
        "необхідно підкреслити",
        "крім того,",
        "окрім того,",
        "більш того,",
        "таким чином,",
        "підсумовуючи",
        "на завершення",
        "ключову роль",
        "значний вплив",
        "суттєвий вплив",
        "на сьогоднішній день",
        "невід'ємною частиною",
        "невід’ємною частиною",
    ),
}


def _clean_invisible(text: str, *, normalize_en_quotes: bool = False) -> str:
    text = re.sub(r"<\|channel>thought[\s\S]*?<channel\|>\s*", "", text)
    text = _PREAMBLE_LINE_RE.sub("", text.lstrip())
    text = re.sub(r"\s*</?p>\s*", "\n\n", text, flags=re.I)
    text = re.sub(r"\s*<br\s*/?>\s*", "\n", text, flags=re.I)
    text = _INVISIBLE_RE.sub("", text)
    text = _WEIRD_SPACES_RE.sub(" ", text)
    if normalize_en_quotes:
        text = (
            text.replace("\u201c", '"')
            .replace("\u201d", '"')
            .replace("\u2018", "'")
            .replace("\u2019", "'")
            .replace("\u2026", "...")
        )
        # Soften LLM em-dash overuse: replace em-dashes with natural spaced hyphens when overused
        if text.count("\u2014") >= 2:
            text = re.sub(r"\s*\u2014\s*", " - ", text)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def _load_neural_detector():
    """Lazy-load local RoBERTa AI-text detector on CPU (never competes with Ollama Metal GPU)."""
    global _neural_detector_cache, _neural_detector_failed
    if _neural_detector_cache is not None:
        return _neural_detector_cache
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        logging.getLogger("transformers").setLevel(logging.ERROR)

        tok = AutoTokenizer.from_pretrained(DETECTOR_MODEL_ID, local_files_only=True)
        mdl = AutoModelForSequenceClassification.from_pretrained(
            DETECTOR_MODEL_ID, local_files_only=True
        )
        mdl.eval()
        _neural_detector_cache = (tok, mdl, torch)
        _neural_detector_failed = False
        log.info("Loaded local neural AI detector: %s", DETECTOR_MODEL_ID)
        return _neural_detector_cache
    except Exception as exc:
        _neural_detector_failed = True
        log.warning("Neural detector unavailable, falling back to heuristics: %s", exc)
        return None


def _neural_ai_score_en(text: str) -> int | None:
    """Return neural AI probability 0..100% for English text using sliding 450-token windows."""
    loaded = _load_neural_detector()
    if loaded is None:
        return None
    tok, mdl, torch = loaded
    ids = tok.encode(text, add_special_tokens=False)
    if not ids:
        return 0
    win = 450
    stride = 380
    probs: list[float] = []
    with torch.no_grad():
        for start in range(0, len(ids), stride):
            chunk_ids = ids[start : start + win]
            if len(chunk_ids) < 12 and probs:
                break
            input_ids = torch.tensor(
                [[tok.cls_token_id] + chunk_ids + [tok.sep_token_id]], dtype=torch.long
            )
            logits = mdl(input_ids=input_ids).logits
            ai_prob = torch.softmax(logits, dim=-1)[0, 1].item()
            probs.append(ai_prob)
            if start + win >= len(ids):
                break
    return int(round((sum(probs) / len(probs)) * 100.0))


def _load_desklib_detector():
    """Lazy-load Desklib DeBERTa-v3-large AI detector on CPU directly from safetensors."""
    global _desklib_detector_cache, _desklib_detector_failed
    if _desklib_detector_cache is not None:
        return _desklib_detector_cache
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        import torch.nn as nn
        from huggingface_hub import hf_hub_download
        from safetensors.torch import load_file
        from transformers import AutoConfig, AutoModel, AutoTokenizer
        logging.getLogger("transformers").setLevel(logging.ERROR)

        class DesklibNet(nn.Module):
            def __init__(self, config):
                super().__init__()
                self.model = AutoModel.from_config(config)
                self.classifier = nn.Linear(config.hidden_size, 1)

            def forward(self, input_ids, attention_mask=None):
                outputs = self.model(input_ids, attention_mask=attention_mask)
                last_hidden_state = outputs[0]
                mask = attention_mask.unsqueeze(-1).expand(last_hidden_state.size()).float()
                pooled = torch.sum(last_hidden_state * mask, dim=1) / torch.clamp(
                    mask.sum(dim=1), min=1e-9
                )
                return self.classifier(pooled)

        cfg = AutoConfig.from_pretrained(DESKLIB_MODEL_ID, local_files_only=True)
        tok = AutoTokenizer.from_pretrained(DESKLIB_MODEL_ID, local_files_only=True)
        weights_path = hf_hub_download(
            DESKLIB_MODEL_ID, filename="model.safetensors", local_files_only=True
        )
        mdl = DesklibNet(cfg)
        mdl.load_state_dict(load_file(weights_path), strict=True)
        mdl.eval()
        _desklib_detector_cache = (tok, mdl, torch)
        log.info("Loaded Desklib DeBERTa-v3-large detector: %s", DESKLIB_MODEL_ID)
        return _desklib_detector_cache
    except Exception as exc:
        _desklib_detector_failed = True
        log.warning("Desklib detector unavailable: %s", exc)
        return None


def _desklib_ai_score_en(text: str) -> int | None:
    """Return Desklib DeBERTa-v3-large AI probability 0..100% for English text."""
    loaded = _load_desklib_detector()
    if loaded is None:
        return None
    tok, mdl, torch = loaded
    enc = tok(text, padding=True, truncation=True, max_length=768, return_tensors="pt")
    with torch.no_grad():
        logits = mdl(input_ids=enc["input_ids"], attention_mask=enc["attention_mask"])
        prob = torch.sigmoid(logits).squeeze().item()
    return int(round(prob * 100.0))


def _load_modernbert_detector():
    """Lazy-load ModernBERT 8192-token full-document AI detector on CPU (299 MB)."""
    global _modernbert_detector_cache, _modernbert_detector_failed
    if _modernbert_detector_cache is not None:
        return _modernbert_detector_cache
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        logging.getLogger("transformers").setLevel(logging.ERROR)

        tok = AutoTokenizer.from_pretrained(MODERNBERT_MODEL_ID, local_files_only=True)
        mdl = AutoModelForSequenceClassification.from_pretrained(
            MODERNBERT_MODEL_ID, local_files_only=True
        )
        mdl.eval()
        _modernbert_detector_cache = (tok, mdl, torch)
        log.info("Loaded ModernBERT 8K detector: %s", MODERNBERT_MODEL_ID)
        return _modernbert_detector_cache
    except Exception as exc:
        _modernbert_detector_failed = True
        log.warning("ModernBERT detector unavailable: %s", exc)
        return None


def _modernbert_ai_score_en(text: str) -> int | None:
    """Full-document AI score using ModernBERT (up to 4096 tokens in one pass)."""
    loaded = _load_modernbert_detector()
    if loaded is None:
        return None
    tok, mdl, torch = loaded
    enc = tok(text, truncation=True, max_length=4096, return_tensors="pt")
    with torch.no_grad():
        logits = mdl(**enc).logits
        prob = torch.softmax(logits, dim=-1)[0, 1].item()
    return int(round(prob * 100.0))


def _load_seq_cls_from_bin_safe(model_id: str, torch_mod, *, dtype=None):
    """Safely load a sequence-classification model whose weights are only in pytorch_model.bin."""
    from huggingface_hub import hf_hub_download
    from transformers import AutoConfig, AutoModelForSequenceClassification

    cfg = AutoConfig.from_pretrained(model_id, local_files_only=True)
    bin_path = hf_hub_download(repo_id=model_id, filename="pytorch_model.bin", local_files_only=True)
    state = torch_mod.load(bin_path, map_location="cpu", weights_only=True)
    mdl = AutoModelForSequenceClassification.from_config(cfg)
    mdl.load_state_dict(state, strict=False)
    if dtype is not None:
        mdl = mdl.to(dtype=dtype)
    mdl.eval()
    return mdl


def _load_radar_detector():
    """Lazy-load RADAR adversarial paraphrase detector on CPU (label 0 = AI, label 1 = Human)."""
    global _radar_detector_cache, _radar_detector_failed
    if _radar_detector_cache is not None:
        return _radar_detector_cache
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        from transformers import AutoTokenizer
        logging.getLogger("transformers").setLevel(logging.ERROR)

        tok = AutoTokenizer.from_pretrained(RADAR_MODEL_ID, local_files_only=True)
        mdl = _load_seq_cls_from_bin_safe(RADAR_MODEL_ID, torch, dtype=torch.bfloat16)
        _radar_detector_cache = (tok, mdl, torch)
        _radar_detector_failed = False
        log.info("Loaded RADAR paraphrase detector: %s", RADAR_MODEL_ID)
        return _radar_detector_cache
    except Exception as exc:
        _radar_detector_failed = True
        log.warning("RADAR paraphrase detector unavailable: %s", exc)
        return None


def _radar_paraphrase_score_en(text: str) -> int | None:
    """Return RADAR AI/paraphrase probability 0..100% (calibrated: label 0 = AI)."""
    loaded = _load_radar_detector()
    if loaded is None:
        return None
    tok, mdl, torch = loaded
    ids = tok.encode(text, add_special_tokens=False)
    if not ids:
        return 0
    win = 450
    stride = 380
    probs: list[float] = []
    with torch.no_grad():
        for start in range(0, len(ids), stride):
            chunk_ids = ids[start : start + win]
            if len(chunk_ids) < 12 and probs:
                break
            input_ids = torch.tensor(
                [[tok.cls_token_id] + chunk_ids + [tok.sep_token_id]], dtype=torch.long
            )
            logits = mdl(input_ids=input_ids).logits.float()
            ai_prob = torch.softmax(logits, dim=-1)[0, 0].item()  # RADAR: index 0 = AI
            probs.append(ai_prob)
            if start + win >= len(ids):
                break
    return int(round((sum(probs) / len(probs)) * 100.0))


def _load_raid_mage_detector():
    """Lazy-load GeorgeDrayson ModernBERT trained on RAID + MAGE (calibrated: index 1 = AI)."""
    global _raid_mage_detector_cache, _raid_mage_detector_failed
    if _raid_mage_detector_cache is not None:
        return _raid_mage_detector_cache
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        logging.getLogger("transformers").setLevel(logging.ERROR)

        tok = AutoTokenizer.from_pretrained(RAID_MAGE_MODEL_ID, local_files_only=True)
        mdl = AutoModelForSequenceClassification.from_pretrained(
            RAID_MAGE_MODEL_ID, local_files_only=True
        )
        mdl.eval()
        _raid_mage_detector_cache = (tok, mdl, torch)
        log.info("Loaded RAID+MAGE ModernBERT detector: %s", RAID_MAGE_MODEL_ID)
        return _raid_mage_detector_cache
    except Exception as exc:
        _raid_mage_detector_failed = True
        log.warning("RAID+MAGE ModernBERT detector unavailable: %s", exc)
        return None


def _raid_mage_ai_score_en(text: str) -> int | None:
    """Return RAID+MAGE ModernBERT AI probability 0..100% (Orwell 1946 = 2.5%, Claude = 99.8%)."""
    loaded = _load_raid_mage_detector()
    if loaded is None:
        return None
    tok, mdl, torch = loaded
    enc = tok(text, truncation=True, max_length=1024, return_tensors="pt")
    with torch.no_grad():
        logits = mdl(**enc).logits
        prob = torch.softmax(logits, dim=-1)[0, 1].item()
    return int(round(prob * 100.0))


def _load_mage_detector():
    """Lazy-load yaful/MAGE Longformer AI detector (calibrated: index 1 = AI)."""
    global _mage_detector_cache, _mage_detector_failed
    if _mage_detector_cache is not None:
        return _mage_detector_cache
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        logging.getLogger("transformers").setLevel(logging.ERROR)

        tok = AutoTokenizer.from_pretrained(MAGE_MODEL_ID, local_files_only=True)
        mdl = _load_seq_cls_from_bin_safe(MAGE_MODEL_ID, torch)
        _mage_detector_cache = (tok, mdl, torch)
        _mage_detector_failed = False
        log.info("Loaded MAGE Longformer detector: %s", MAGE_MODEL_ID)
        return _mage_detector_cache
    except Exception as exc:
        _mage_detector_failed = True
        log.warning("MAGE Longformer detector unavailable: %s", exc)
        return None


def _mage_ai_score_en(text: str) -> int | None:
    """Return MAGE Longformer AI probability 0..100% (Orwell 1946 = 0.5%, Claude = 100%)."""
    loaded = _load_mage_detector()
    if loaded is None:
        return None
    tok, mdl, torch = loaded
    enc = tok(text, truncation=True, max_length=1024, return_tensors="pt")
    with torch.no_grad():
        logits = mdl(**enc).logits
        prob = torch.softmax(logits, dim=-1)[0, 1].item()
    return int(round(prob * 100.0))


def _load_xlm_detector():
    """Lazy-load multilingual XLM-RoBERTa AI detector on CPU (for RU/UK)."""
    global _xlm_detector_cache, _xlm_detector_failed
    if _xlm_detector_cache is not None:
        return _xlm_detector_cache
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        logging.getLogger("transformers").setLevel(logging.ERROR)

        tok = AutoTokenizer.from_pretrained(XLM_DETECTOR_MODEL_ID, local_files_only=True)
        mdl = AutoModelForSequenceClassification.from_pretrained(
            XLM_DETECTOR_MODEL_ID, local_files_only=True
        )
        mdl.eval()
        _xlm_detector_cache = (tok, mdl, torch)
        log.info("Loaded multilingual XLM-RoBERTa detector: %s", XLM_DETECTOR_MODEL_ID)
        return _xlm_detector_cache
    except Exception as exc:
        _xlm_detector_failed = True
        log.warning("Multilingual XLM-RoBERTa detector unavailable: %s", exc)
        return None


def _xlm_ai_score_multi(text: str) -> int | None:
    """Return multilingual XLM-RoBERTa AI probability 0..100% for RU/UK text."""
    loaded = _load_xlm_detector()
    if loaded is None:
        return None
    tok, mdl, torch = loaded
    ids = tok.encode(text, add_special_tokens=False)
    if not ids:
        return 0
    win = 450
    stride = 380
    probs: list[float] = []
    with torch.no_grad():
        for start in range(0, len(ids), stride):
            chunk_ids = ids[start : start + win]
            if len(chunk_ids) < 12 and probs:
                break
            input_ids = torch.tensor(
                [[tok.cls_token_id] + chunk_ids + [tok.sep_token_id]], dtype=torch.long
            )
            logits = mdl(input_ids=input_ids).logits
            ai_prob = torch.softmax(logits, dim=-1)[0, 1].item()
            probs.append(ai_prob)
            if start + win >= len(ids):
                break
    return int(round((sum(probs) / len(probs)) * 100.0))


def _sentence_level_audit_multi(text: str, top_k: int = 4) -> list[dict]:
    """Sentence-level neural audit for RU/UK using XLM-RoBERTa."""
    loaded = _load_xlm_detector()
    if loaded is None:
        return []
    tok, mdl, torch = loaded
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if len(s.strip()) > 15]
    if len(sentences) < 2:
        return []
    scored: list[dict] = []
    with torch.no_grad():
        for i, sent in enumerate(sentences):
            window = sent if len(sent) >= 90 else (
                f"{sentences[i - 1]} {sent}" if i > 0 else f"{sent} {sentences[i + 1]}"
            )
            enc = tok(window, truncation=True, max_length=256, return_tensors="pt")
            logits = mdl(**enc).logits
            ai_pct = int(round(torch.softmax(logits, dim=-1)[0, 1].item() * 100.0))
            if ai_pct >= 55:
                scored.append({"sentence": sent[:160], "ai_pct": ai_pct})
    scored.sort(key=lambda x: x["ai_pct"], reverse=True)
    return scored[:top_k]


def _sentence_pattern_reasons(sent: str, lang: Literal["en", "ru", "uk"], max_w: int = 36) -> list[str]:
    reasons: list[str] = []
    words = len(re.findall(r"\w+", sent))
    if words > max_w:
        reasons.append(f"Длинное предложение ({words} слов > {max_w})")
    low = sent.lower()
    cliches = [c for c in _CLICHES.get(lang, ()) if c in low]
    if cliches:
        reasons.append(f"AI-клише: {', '.join(cliches[:2])}")
    if lang == "en":
        if re.search(
            r"[A-Za-z0-9'-]{2,}(?:\s+[A-Za-z0-9'-]+){0,6},\s+"
            r"[A-Za-z0-9'-]{2,}(?:\s+[A-Za-z0-9'-]+){0,6},?\s+and\s+"
            r"[A-Za-z0-9'-]{2,}(?:\s+[A-Za-z0-9'-]+){0,6}",
            sent,
            re.I,
        ):
            reasons.append("Everything in threes (A, B, and C)")
        vocab = _DRESSED_VERBS_VOCAB_RE.findall(sent)
        if vocab:
            reasons.append(f"AI Vocab: {', '.join(dict.fromkeys(w.lower() for w in vocab))}")
        if _TRAILING_PARTICIPIAL_RE.search(sent):
            reasons.append("Хвост -ing с оценкой (WP:AISIGNS)")
        if _AI_OPENERS_EN_RE.search(sent):
            reasons.append("Шаблонный AI-зачин")
    for label, rx in (
        ("Not just X, but Y", _NOT_JUST_BUT_RE),
        ("Phantom Experts", _PHANTOM_EXPERTS_RE),
        ("Empty Commentary", _EMPTY_COMMENTARY_RE),
        ("Sales-Pitch", _SALES_OVERBLOWN_RE),
        ("Formulaic Metaphor", _FORMULAIC_METAPHOR_RE),
    ):
        if rx.search(sent):
            reasons.append(label)
    return reasons


def _load_superannotate_detector():
    """Lazy-load SuperAnnotate/ai-detector (custom RoBERTa-large + single-logit CLS head trained on RAID + 14 LLMs)."""
    global _superannotate_detector_cache, _superannotate_detector_failed
    if _superannotate_detector_cache is not None:
        return _superannotate_detector_cache
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        import torch.nn as nn
        from huggingface_hub import snapshot_download
        from safetensors.torch import load_file
        from transformers import AutoTokenizer, RobertaConfig, RobertaModel
        logging.getLogger("transformers").setLevel(logging.ERROR)

        sa_dir = snapshot_download(SUPERANNOTATE_MODEL_ID, local_files_only=True)
        sd = load_file(os.path.join(sa_dir, "model.safetensors"))
        cfg = RobertaConfig(
            vocab_size=50265,
            hidden_size=1024,
            num_hidden_layers=24,
            num_attention_heads=16,
            intermediate_size=4096,
            max_position_embeddings=514,
            type_vocab_size=1,
            pad_token_id=1,
            bos_token_id=0,
            eos_token_id=2,
            layer_norm_eps=1e-5,
        )
        roberta = RobertaModel(cfg, add_pooling_layer=False)
        rob_sd = {k[len("roberta."):]: v for k, v in sd.items() if k.startswith("roberta.")}
        roberta.load_state_dict(rob_sd, strict=True)
        dense = nn.Linear(1024, 1)
        dense.load_state_dict({"weight": sd["dense.weight"], "bias": sd["dense.bias"]})
        roberta.eval()
        dense.eval()
        tok = AutoTokenizer.from_pretrained(sa_dir, local_files_only=True)
        _superannotate_detector_cache = (tok, roberta, dense, torch)
        log.info("Loaded SuperAnnotate RAID detector: %s", SUPERANNOTATE_MODEL_ID)
        return _superannotate_detector_cache
    except Exception as exc:
        _superannotate_detector_failed = True
        log.warning("SuperAnnotate RAID detector unavailable: %s", exc)
        return None


def _superannotate_ai_score_en(text: str) -> int | None:
    """Return SuperAnnotate RoBERTa-large AI probability 0..100% (Orwell=1.3%, News=2.7%, Claude=71%, Short AI=74%)."""
    loaded = _load_superannotate_detector()
    if loaded is None:
        return None
    tok, roberta, dense, torch = loaded
    ids = tok.encode(text, add_special_tokens=False)
    if not ids:
        return 0
    win = 480
    stride = 400
    probs: list[float] = []
    with torch.no_grad():
        for start in range(0, len(ids), stride):
            chunk_ids = ids[start : start + win]
            if len(chunk_ids) < 10 and probs:
                break
            input_ids = torch.tensor([[0] + chunk_ids + [2]], dtype=torch.long)
            h = roberta(input_ids=input_ids).last_hidden_state
            prob = torch.sigmoid(dense(h[:, 0, :])).item()
            probs.append(prob)
            if start + win >= len(ids):
                break
    return int(round((sum(probs) / len(probs)) * 100.0))


def _load_fast_detectgpt_detector():
    """Lazy-load GPT-2 medium for ICLR 2024 Fast-DetectGPT conditional probability curvature scoring."""
    global _fast_detectgpt_cache, _fast_detectgpt_failed
    if _fast_detectgpt_cache is not None:
        return _fast_detectgpt_cache
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        from transformers import AutoModelForCausalLM, AutoTokenizer
        logging.getLogger("transformers").setLevel(logging.ERROR)

        tok = AutoTokenizer.from_pretrained(FAST_DETECTGPT_MODEL_ID, local_files_only=True)
        mdl = AutoModelForCausalLM.from_pretrained(FAST_DETECTGPT_MODEL_ID, local_files_only=True)
        mdl.eval()
        _fast_detectgpt_cache = (tok, mdl, torch)
        log.info("Loaded Fast-DetectGPT curvature model: %s", FAST_DETECTGPT_MODEL_ID)
        return _fast_detectgpt_cache
    except Exception as exc:
        _fast_detectgpt_failed = True
        log.warning("Fast-DetectGPT model unavailable: %s", exc)
        return None


def _fast_detectgpt_score_en(text: str) -> int | None:
    """Return zero-shot Fast-DetectGPT curvature mapped to 0..100% (diagnostic token-smoothness signal)."""
    loaded = _load_fast_detectgpt_detector()
    if loaded is None:
        return None
    tok, mdl, torch = loaded
    enc = tok(text, truncation=True, max_length=512, return_tensors="pt")
    input_ids = enc["input_ids"]
    if input_ids.shape[1] < 8:
        return None
    with torch.no_grad():
        logits = mdl(input_ids).logits[:, :-1, :].float()
        labels = input_ids[:, 1:].unsqueeze(-1)
        lprobs = torch.log_softmax(logits, dim=-1)
        p = torch.exp(lprobs)
        log_p_tok = lprobs.gather(dim=-1, index=labels).squeeze(-1)
        mu = (p * lprobs).sum(dim=-1)
        var = (p * (lprobs - mu.unsqueeze(-1)).pow(2)).sum(dim=-1)
        curv = (log_p_tok - mu).sum().item() / math.sqrt(max(var.sum().item(), 1e-6))
    # Calibrated logistic mapping (positive high curvature = unusually predictable/smooth tokens)
    prob = 100.0 / (1.0 + math.exp(-0.9 * (curv - 0.8)))
    return int(round(max(0.0, min(100.0, prob))))


def _all_detectors_dict(ev: dict) -> dict[str, int | None]:
    return {
        "desklib": ev.get("desklib_ai_pct"),
        "raid_mage": ev.get("raid_mage_ai_pct"),
        "superannotate": ev.get("superannotate_ai_pct"),
        "roberta": ev.get("roberta_ai_pct"),
        "modernbert": ev.get("modernbert_ai_pct"),
        "mage": ev.get("mage_ai_pct"),
        "radar": ev.get("radar_paraphrase_pct"),
        "fast_detectgpt": ev.get("fast_detectgpt_pct"),
        "xlm": ev.get("xlm_ai_pct"),
    }


def _build_sentence_audit(
    text: str,
    lang: Literal["en", "ru", "uk"],
    ev: dict,
    cfg: dict | None = None,
    *,
    score_loaded_neural: bool = False,
) -> list[dict]:
    """
    Grade every sentence green/yellow/red with exact reasons.
    When `score_loaded_neural=True`, uses already-cached PyTorch detectors (zero heavy cold-load)
    plus per-sentence AI pattern rules and `ev["flagged_sentences"]`.
    """
    cleaned = _clean_invisible(text).strip()
    if not cleaned:
        return []
    max_w = int((cfg or {}).get("max_sentence_words", EN_TARGET_MAX_W))
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n{2,}", cleaned) if len(s.strip()) > 3]
    if not sentences:
        return []

    flagged_map: list[tuple[str, int]] = []
    for item in ev.get("flagged_sentences") or []:
        if isinstance(item, dict) and item.get("sentence"):
            flagged_map.append((str(item["sentence"]).lower().strip(), int(item.get("ai_pct", 60))))

    audit: list[dict] = []
    rm_pair = _raid_mage_detector_cache if (score_loaded_neural and lang == "en") else None
    rob_pair = _neural_detector_cache if (score_loaded_neural and lang == "en") else None
    rad_pair = _radar_detector_cache if (score_loaded_neural and lang == "en") else None
    xlm_pair = _xlm_detector_cache if (score_loaded_neural and lang in ("ru", "uk")) else None

    for idx, sent in enumerate(sentences, 1):
        reasons = _sentence_pattern_reasons(sent, lang, max_w=max_w)
        pct = 0
        sent_low = sent.lower()

        # Inherit neural flagged sentence scores when matching prefix
        for f_txt, f_pct in flagged_map:
            probe = f_txt[:40]
            if probe and (probe in sent_low or sent_low[:40] in f_txt):
                if f_pct > pct:
                    pct = f_pct
                    reasons.insert(0, f"Нейродетектор флаганул предложение ({f_pct}%)")
                break

        if score_loaded_neural and len(sent) > 15:
            window = sent if len(sent) >= 90 else (
                f"{sentences[idx - 2]} {sent}" if idx > 1 else (
                    f"{sent} {sentences[idx]}" if idx < len(sentences) else sent
                )
            )
            det_scores: list[tuple[str, int]] = []
            try:
                if rm_pair is not None:
                    tok, mdl, torch = rm_pair
                    with torch.no_grad():
                        enc = tok(window, truncation=True, max_length=256, return_tensors="pt")
                        det_scores.append(("RAID+MAGE", int(round(torch.softmax(mdl(**enc).logits, dim=-1)[0, 1].item() * 100.0))))
                if rob_pair is not None:
                    tok, mdl, torch = rob_pair
                    with torch.no_grad():
                        enc = tok(window, truncation=True, max_length=256, return_tensors="pt")
                        det_scores.append(("RoBERTa", int(round(torch.softmax(mdl(**enc).logits, dim=-1)[0, 1].item() * 100.0))))
                if rad_pair is not None:
                    tok, mdl, torch = rad_pair
                    with torch.no_grad():
                        enc = tok(window, truncation=True, max_length=256, return_tensors="pt")
                        logits = mdl(**enc).logits.float()
                        det_scores.append(("RADAR", int(round(torch.softmax(logits, dim=-1)[0, 0].item() * 100.0))))
                if xlm_pair is not None:
                    tok, mdl, torch = xlm_pair
                    with torch.no_grad():
                        enc = tok(window, truncation=True, max_length=256, return_tensors="pt")
                        det_scores.append(("XLM-RoBERTa", int(round(torch.softmax(mdl(**enc).logits, dim=-1)[0, 1].item() * 100.0))))
            except Exception:
                det_scores = []

            for d_name, d_pct in det_scores:
                if d_pct > pct:
                    pct = d_pct
                if d_pct >= 35:
                    tag = f"{d_name}: {d_pct}%"
                    if not any(tag in r for r in reasons):
                        reasons.append(tag)

        # Heuristic floor if explicit AI patterns were found in the sentence
        pat_only = [r for r in reasons if "Нейродетектор" not in r and ":" not in r[:14]]
        if pat_only and pct < 35:
            pct = max(pct, min(60, 20 + len(pat_only) * 18))

        grade = "red" if pct >= 65 else ("yellow" if pct >= 35 else "green")
        audit.append(
            {
                "index": idx,
                "sentence": sent,
                "ai_pct": pct,
                "grade": grade,
                "reasons": reasons,
            }
        )
    return audit


def _missing_required_detectors(
    analysis: dict,
    lang: str,
    *,
    short_en: bool = False,
    cfg: dict | None = None,
    require_paraphrase: bool = True,
) -> list[str]:
    """Return human-readable names of required detectors missing from analysis."""
    if not isinstance(analysis, dict):
        return ["all"]
    p = cfg or app_config.DEFAULT_PROFILE
    if lang == "en":
        checks: list[tuple[str, str]] = [
            ("raid_mage_ai_pct", "RAID+MAGE"),
            ("roberta_ai_pct", "RoBERTa"),
            ("superannotate_ai_pct", "SuperAnnotate"),
        ]
        if not short_en:
            checks.extend(
                [
                    ("desklib_ai_pct", "Desklib"),
                    ("modernbert_ai_pct", "ModernBERT-8K"),
                ]
            )
            if require_paraphrase and bool(p.get("strict_paraphrase_gate", True)):
                checks.append(("radar_paraphrase_pct", "RADAR"))
        return [label for key, label in checks if analysis.get(key) is None]
    if lang in ("ru", "uk"):
        return ["XLM-RoBERTa"] if analysis.get("xlm_ai_pct") is None else []
    return []


def _evaluate_traffic_light(
    text: str,
    lang: Literal["en", "ru", "uk"],
    ev: dict,
    sentence_audit: list[dict],
    cfg: dict | None = None,
) -> tuple[str, list[str]]:
    """
    Compute overall green / yellow / red traffic light and actionable repair instructions
    for both the built-in auto-repair loop and connected MCP AI assistants.
    """
    p = cfg or app_config.DEFAULT_PROFILE
    repair: list[str] = []
    words = len(text.split())
    short_cutoff = int(p.get("short_en_word_cutoff", 80))
    short_en = lang == "en" and (words < short_cutoff or len(text) < short_cutoff * 6)
    strict_gate = bool(p.get("strict_paraphrase_gate", True))

    if lang == "en":
        desk = ev.get("desklib_ai_pct")
        rm = ev.get("raid_mage_ai_pct")
        rob = ev.get("roberta_ai_pct")
        radar = ev.get("radar_paraphrase_pct")
        mb = ev.get("modernbert_ai_pct")
        sa = ev.get("superannotate_ai_pct")

        primary_fail: list[str] = []
        paraphrase_fail: list[str] = []

        if not short_en and desk is not None and desk > int(p.get("target_desklib_pct", EN_TARGET_DESKLIB)):
            primary_fail.append(f"Desklib {desk}% > {p.get('target_desklib_pct', EN_TARGET_DESKLIB)}%")
        rm_thr = 20 if short_en else int(p.get("target_raid_mage_pct", 15))
        if rm is not None and rm > rm_thr:
            primary_fail.append(f"RAID+MAGE {rm}% > {rm_thr}%")
        if rob is not None and rob > int(p.get("target_roberta_pct", 25)):
            primary_fail.append(f"RoBERTa {rob}% > {p.get('target_roberta_pct', 25)}%")
        sa_thr = int(p.get("target_superannotate_pct", 20))
        if sa is not None and sa > sa_thr:
            primary_fail.append(f"SuperAnnotate {sa}% > {sa_thr}%")

        if strict_gate and not short_en:
            # MAGE Longformer & Fast-DetectGPT remain diagnostic-only (false-positived GPTZERO_HUMAN_89 & Orwell).
            if radar is not None and radar > int(p.get("target_radar_pct", 20)):
                paraphrase_fail.append(f"RADAR Paraphrase {radar}% > {p.get('target_radar_pct', 20)}%")
            if mb is not None and mb > int(p.get("target_modernbert_pct", 25)):
                paraphrase_fail.append(f"ModernBERT-8K {mb}% > {p.get('target_modernbert_pct', 25)}%")

        yellow_sents = [s for s in sentence_audit if s["grade"] == "yellow"]
        red_sents = [s for s in sentence_audit if s["grade"] == "red"]
        missing = _missing_required_detectors(ev, "en", short_en=short_en, cfg=p, require_paraphrase=strict_gate)
        total_required = 3 if short_en else (6 if strict_gate else 5)

        max_primary = max([x for x in (desk if not short_en else None, rm, rob, sa) if x is not None] or [0])
        if primary_fail and (max_primary >= 65 or len(red_sents) >= 2):
            light = "red"
        elif len(missing) >= total_required:
            light = "red"
        elif primary_fail or paraphrase_fail or missing:
            light = "yellow"
        elif strict_gate and not short_en and (red_sents or yellow_sents) and (radar is not None):
            light = "yellow"
        else:
            light = "green"

        if missing:
            repair.append(
                "Обязательные детекторы недоступны (" + ", ".join(missing) + "): проверка неполная, READY запрещён."
            )
        if primary_fail:
            repair.append(
                "Основные детекторы выше порога (" + ", ".join(primary_fail) + "): перепиши слабые места с более естественным, неровным ритмом предложений."
            )
        if paraphrase_fail:
            repair.append(
                "Детекторы перефразирования (GPTZero-аналоги: " + ", ".join(paraphrase_fail) + ") видят след ИИ/рерайта: избегай симметричных оборотов и искусственных синонимов, разбей длинные предложения и начни с конкретного факта."
            )
        for s in (red_sents + yellow_sents)[:4]:
            why = "; ".join(s["reasons"][:3]) if s["reasons"] else f"{s['ai_pct']}% AI"
            repair.append(f"Предложение #{s['index']} [{s['grade'].upper()}, {s['ai_pct']}%]: «{s['sentence'][:120]}» — {why}.")
        return light, repair

    # RU / UK
    thr = int(p.get("target_ai_pct_ru_uk", TARGET_AI_PCT))
    score = int(ev.get("score_pct", 0))
    xlm = ev.get("xlm_ai_pct")
    if xlm is None:
        light = "red" if score >= 65 else "yellow"
        repair.append("Обязательный детектор недоступен (XLM-RoBERTa): проверка неполная, READY запрещён.")
    elif score >= 65 or xlm >= 70:
        light = "red"
    elif score > thr or xlm > max(20, thr + 10):
        light = "yellow"
    else:
        light = "green"

    if light != "green":
        repair.append(
            f"Локальный скор {score}% (порог {thr}%)"
            + (f", XLM-RoBERTa {xlm}%" if xlm is not None else "")
            + ": убери канцелярит, поменяй порядок слов и разной длины предложения без потери цифр и смысла."
        )
        for s in [x for x in sentence_audit if x["grade"] in ("red", "yellow")][:4]:
            why = "; ".join(s["reasons"][:3]) if s["reasons"] else f"{s['ai_pct']}% AI"
            repair.append(f"Предложение #{s['index']} [{s['grade'].upper()}, {s['ai_pct']}%]: «{s['sentence'][:120]}» — {why}.")
    return light, repair


def _sentence_level_audit_en(text: str, top_k: int = 4) -> list[dict]:
    """
    GPTZero-style sentence-level neural audit on CPU using max(RAID+MAGE ModernBERT, RoBERTa, RADAR).
    Scores sliding 2-sentence context windows so short sentences keep discourse context,
    returning the top_k sentences with AI/paraphrase probability >= 55%.
    """
    rm = _load_raid_mage_detector()
    rob = _load_neural_detector()
    rad = _load_radar_detector()
    if rm is None and rob is None and rad is None:
        return []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if len(s.strip()) > 15]
    if len(sentences) < 2:
        return []

    scored: list[dict] = []
    for i, sent in enumerate(sentences):
        window = sent if len(sent) >= 90 else (
            f"{sentences[i - 1]} {sent}" if i > 0 else f"{sent} {sentences[i + 1]}"
        )
        probs: list[int] = []
        if rm is not None:
            tok, mdl, torch = rm
            with torch.no_grad():
                enc = tok(window, truncation=True, max_length=256, return_tensors="pt")
                probs.append(int(round(torch.softmax(mdl(**enc).logits, dim=-1)[0, 1].item() * 100.0)))
        if rob is not None:
            tok, mdl, torch = rob
            with torch.no_grad():
                enc = tok(window, truncation=True, max_length=256, return_tensors="pt")
                probs.append(int(round(torch.softmax(mdl(**enc).logits, dim=-1)[0, 1].item() * 100.0)))
        if rad is not None:
            tok, mdl, torch = rad
            with torch.no_grad():
                enc = tok(window, truncation=True, max_length=256, return_tensors="pt")
                logits = mdl(**enc).logits.float()
                probs.append(int(round(torch.softmax(logits, dim=-1)[0, 0].item() * 100.0)))
        ai_pct = max(probs) if probs else 0
        if ai_pct >= 55:
            scored.append({"sentence": sent[:160], "ai_pct": ai_pct})

    scored.sort(key=lambda x: x["ai_pct"], reverse=True)
    return scored[:top_k]


def _normalize_language(language: str | None, text: str) -> Literal["en", "ru", "uk"]:
    val = (language or "auto").strip().lower()
    aliases = {
        "en": "en", "eng": "en", "english": "en",
        "ru": "ru", "rus": "ru", "russian": "ru",
        "uk": "uk", "ua": "uk", "ukr": "uk", "ukrainian": "uk",
    }
    if val in aliases:
        return aliases[val]  # type: ignore[return-value]
    return _detect_language(text)


_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_RU_COMMON_WORDS = frozenset(
    {
        "и", "что", "это", "как", "из", "при", "после", "только", "также",
        "или", "но", "все", "уже", "быть", "которые", "если", "этого",
        "был", "была", "были", "чтобы", "вчера", "сегодня", "очень", "нет",
        "здесь", "там", "ещё", "еще", "отчёт", "отчет", "мы", "вы", "он", "она",
    }
)
_UK_COMMON_WORDS = frozenset(
    {
        "і", "що", "це", "як", "після", "лише", "тільки", "також", "або",
        "але", "всі", "вже", "бути", "які", "якщо", "та", "чи", "цього",
        "був", "була", "були", "щоб", "вчора", "сьогодні", "дуже", "немає",
        "тут", "там", "ще", "від", "про", "звіт", "ми", "ви", "він", "вона",
    }
)


def _detect_language(text: str) -> Literal["en", "ru", "uk"]:
    cleaned = re.sub(r"```[\s\S]*?```|~~~[\s\S]*?~~~", " ", text)
    cleaned = _CODE_RE.sub(" ", cleaned)
    cleaned = _URL_RE.sub(" ", cleaned)
    cleaned = _EMAIL_RE.sub(" ", cleaned)
    cyr_count = len(_CYRILLIC_RE.findall(cleaned))
    lat_count = len(_LATIN_RE.findall(cleaned))
    if cyr_count == 0 and lat_count == 0:
        return "en"
    if cyr_count >= lat_count:
        uk_chars = len(_UK_CHARS_RE.findall(cleaned))
        ru_chars = len(_RU_ONLY_CHARS_RE.findall(cleaned))
        words = re.findall(r"[А-Яа-яЁёІіЇїЄєҐґ]+", cleaned.lower())
        uk_words = sum(1 for w in words if w in _UK_COMMON_WORDS)
        ru_words = sum(1 for w in words if w in _RU_COMMON_WORDS)
        uk_score = uk_words * 2 + uk_chars
        ru_score = ru_words * 2 + ru_chars
        if uk_score > ru_score:
            return "uk"
        if ru_score > uk_score:
            return "ru"
        return "uk" if uk_chars > ru_chars else "ru"
    return "en"


def _release_neural_detectors() -> None:
    """Drop all cached PyTorch neural detectors from unified RAM before running Ollama 8B/12B."""
    global _neural_detector_cache, _desklib_detector_cache, _modernbert_detector_cache
    global _radar_detector_cache, _raid_mage_detector_cache, _mage_detector_cache, _xlm_detector_cache
    global _superannotate_detector_cache, _fast_detectgpt_cache
    had_any = any(
        x is not None
        for x in (
            _neural_detector_cache,
            _desklib_detector_cache,
            _modernbert_detector_cache,
            _radar_detector_cache,
            _raid_mage_detector_cache,
            _mage_detector_cache,
            _xlm_detector_cache,
            _superannotate_detector_cache,
            _fast_detectgpt_cache,
        )
    )
    if not had_any:
        return
    _neural_detector_cache = None
    _desklib_detector_cache = None
    _modernbert_detector_cache = None
    _radar_detector_cache = None
    _raid_mage_detector_cache = None
    _mage_detector_cache = None
    _xlm_detector_cache = None
    _superannotate_detector_cache = None
    _fast_detectgpt_cache = None
    gc.collect()
    try:
        import torch
        if hasattr(torch, "mps") and torch.backends.mps.is_available():
            torch.mps.empty_cache()
        if hasattr(torch, "cuda") and torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass
    log.info("Released cached neural detectors from RAM for Ollama.")


def _en_rhythm_stats(text: str) -> tuple[float, float, int]:
    """Return (sentence_length_CV, avg_sentence_words, max_sentence_words) for English prose."""
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text.strip()) if len(s.strip()) > 3]
    if not sents:
        return 0.0, 0.0, 0
    lens = [len(re.findall(r"\w+", s)) for s in sents]
    mean = sum(lens) / len(lens)
    if mean <= 0:
        return 0.0, 0.0, 0
    var = sum((x - mean) ** 2 for x in lens) / len(lens)
    return math.sqrt(var) / mean, mean, max(lens)


def _en_rhythm_ok(
    text: str, accepted_rounds: int, target_accepted: int
) -> tuple[bool, float, float, int, int]:
    """
    Check English rhythm targets. Multi-sentence prose (>=3 sentences and >=35 words)
    must hit CV >= EN_TARGET_CV; shorter 1-2 sentence texts skip impossible CV variance
    while still requiring accepted_rounds >= target_accepted and sane sentence lengths.
    """
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if len(s.strip()) > 3]
    n_sents = len(sents)
    n_words = len(text.split())
    cv, avg_w, max_w = _en_rhythm_stats(text)
    if n_sents >= 3 and n_words >= 35:
        ok = (
            accepted_rounds >= target_accepted
            and cv >= EN_TARGET_CV
            and avg_w <= EN_TARGET_AVG_W
            and max_w <= EN_TARGET_MAX_W
        )
    else:
        ok = (
            accepted_rounds >= target_accepted
            and avg_w <= EN_TARGET_AVG_W + 4.0
            and max_w <= EN_TARGET_MAX_W
        )
    return ok, cv, avg_w, max_w, n_sents


def _analyze_ai_score(
    text: str,
    language: Literal["en", "ru", "uk"],
    use_neural: bool = True,
    fast_en_only: bool = False,
    calibrated_en_only: bool = False,
    skip_desklib: bool = False,
) -> dict:
    """
    Local multi-signal AI-likeness estimator (0..100%).
    Measures burstiness (sentence length variance), cliché density, repetitive openings,
    em-dash density, and lexical diversity.
    """
    cleaned = _clean_invisible(text).strip()
    if not cleaned:
        return {
            "score_pct": 0,
            "neural_ai_pct": None,
            "roberta_ai_pct": None,
            "desklib_ai_pct": None,
            "modernbert_ai_pct": None,
            "radar_paraphrase_pct": None,
            "xlm_ai_pct": None,
            "heuristic_ai_pct": 0,
            "issues": [],
            "flagged_sentences": [],
            "words": 0,
            "sentences": 0,
        }

    low = cleaned.lower()
    words = re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9'-]+", cleaned)
    word_count = max(len(words), 1)

    # Split into sentences
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if len(s.strip()) > 3]
    sent_lengths = [len(re.findall(r"\w+", s)) for s in sentences]

    score = 0.0
    issues: list[str] = []

    # 1. AI Cliché & transition density (up to 45 pts)
    matched_cliches = [c for c in _CLICHES.get(language, ()) if c in low]
    if matched_cliches:
        cliche_pts = min(45.0, len(matched_cliches) * 16.0)
        score += cliche_pts
        issues.append(f"AI-клише ({len(matched_cliches)}): {', '.join(matched_cliches[:4])}")

    # 2. Burstiness / sentence-length variance (up to 28 pts)
    if len(sent_lengths) >= 3:
        mean_len = sum(sent_lengths) / len(sent_lengths)
        var = sum((x - mean_len) ** 2 for x in sent_lengths) / len(sent_lengths)
        cv = math.sqrt(var) / max(mean_len, 1.0)
        if cv < 0.22:
            score += 28.0
            issues.append(f"очень ровная длина предложений (CV={cv:.2f})")
        elif cv < 0.35:
            score += 15.0
            issues.append(f"низкая вариативность ритма (CV={cv:.2f})")
        elif cv < 0.43:
            score += 6.0
    elif len(sent_lengths) == 2:
        diff = abs(sent_lengths[0] - sent_lengths[1]) / max(max(sent_lengths), 1)
        if diff < 0.15:
            score += 12.0
            issues.append("почти одинаковая длина предложений")

    # 3. Repetitive sentence openers (up to 15 pts)
    if len(sentences) >= 3:
        openers = []
        for s in sentences:
            w = re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ]+", s.lower())
            if w:
                openers.append(w[0])
        consec_dups = sum(1 for i in range(1, len(openers)) if openers[i] == openers[i - 1])
        if consec_dups > 0:
            score += min(15.0, consec_dups * 8.0)
            issues.append(f"повторы начал предложений ({consec_dups})")

    # 4. Em-dash overuse (up to 12 pts)
    em_dashes = cleaned.count("—") + cleaned.count(" -- ")
    em_per_100 = (em_dashes / word_count) * 100.0
    if em_per_100 > 2.2:
        score += min(12.0, (em_per_100 - 1.5) * 4.0)
        issues.append(f"много длинных тире ({em_dashes})")

    # 5. Low lexical diversity on medium/long prose (up to 10 pts)
    if word_count >= 50:
        ttr = len(set(w.lower() for w in words)) / word_count
        if ttr < 0.52:
            score += 10.0
            issues.append(f"повторяющаяся лексика (TTR={ttr:.2f})")

    # 6. GPTZero "Everything in threes" — single-word AND multi-word phrase triples (EN/RU/UK)
    if sentences:
        if language == "en":
            triple_rx = (
                r"[A-Za-z0-9'-]{2,}(?:\s+[A-Za-z0-9'-]+){0,6},\s+"
                r"[A-Za-z0-9'-]{2,}(?:\s+[A-Za-z0-9'-]+){0,6},?\s+and\s+"
                r"[A-Za-z0-9'-]{2,}(?:\s+[A-Za-z0-9'-]+){0,6}"
            )
        else:
            triple_rx = (
                r"[А-Яа-яЁёІіЇїЄєҐґ0-9'-]{2,}(?:\s+[А-Яа-яЁёІіЇїЄєҐґ0-9'-]+){0,5},\s+"
                r"[А-Яа-яЁёІіЇїЄєҐґ0-9'-]{2,}(?:\s+[А-Яа-яЁёІіЇїЄєҐґ0-9'-]+){0,5}\s+(?:и|та|і|й)\s+"
                r"[А-Яа-яЁёІіЇїЄєҐґ0-9'-]{2,}(?:\s+[А-Яа-яЁёІіЇїЄєҐґ0-9'-]+){0,5}"
            )
        triple_sents = [s for s in sentences if re.search(triple_rx, s, re.I)]
        if triple_sents:
            score += min(24.0, len(triple_sents) * 12.0)
            issues.append(f"Everything in threes ({len(triple_sents)} предл.)")

    # 7. GPTZero discourse-marker sentence openers & passive/hedging phrases (up to 18 pts)
    if language == "en" and sentences:
        ai_openers = sum(1 for s in sentences if _AI_OPENERS_EN_RE.search(s))
        if ai_openers >= 2:
            score += min(12.0, ai_openers * 5.0)
            issues.append(f"шаблонные вводные в начале предложений ({ai_openers})")
        passive_hits = len(_AI_PASSIVE_EN_RE.findall(cleaned))
        if passive_hits >= 1:
            score += min(10.0, passive_hits * 5.0)
            issues.append(f"канцелярские/пассивные AI-связки ({passive_hits})")

    # 8. Uniform paragraph lengths on multi-paragraph texts (up to 8 pts)
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", cleaned) if len(p.strip()) > 30]
    if len(paragraphs) >= 4:
        p_lens = [len(p.split()) for p in paragraphs]
        p_mean = sum(p_lens) / len(p_lens)
        p_cv = math.sqrt(sum((x - p_mean) ** 2 for x in p_lens) / len(p_lens)) / max(p_mean, 1.0)
        if p_cv < 0.18:
            score += 8.0
            issues.append(f"слишком одинаковая длина абзацев (CV={p_cv:.2f})")

    # 9. Artificial staccato paraphrase cadence (2+ consecutive ultra-short sentences <= 6 words)
    if language == "en" and len(sent_lengths) >= 3:
        staccato_runs = sum(
            1 for i in range(1, len(sent_lengths)) if sent_lengths[i] <= 6 and sent_lengths[i - 1] <= 6
        )
        if staccato_runs >= 1:
            score += min(12.0, staccato_runs * 10.0)
            issues.append(f"искусственный рубленый ритм ({staccato_runs})")

    # 10. Remaining GPTZero 5.0b AI Patterns & AI Vocab (patterns 2..9)
    for label, rx, pts in (
        ("Not just X, but Y", _NOT_JUST_BUT_RE, 12.0),
        ("Phantom Experts", _PHANTOM_EXPERTS_RE, 10.0),
        ("Empty Commentary", _EMPTY_COMMENTARY_RE, 10.0),
        ("Sales-Pitch / Overblown", _SALES_OVERBLOWN_RE, 12.0),
        ("Formulaic Metaphors", _FORMULAIC_METAPHOR_RE, 10.0),
        ("Unnecessary Caveats", _UNNECESSARY_CAVEAT_RE, 8.0),
    ):
        hits = rx.findall(cleaned)
        if hits:
            score += min(18.0, len(hits) * pts)
            issues.append(f"AI Pattern [{label}] ({len(hits)})")

    if language == "en":
        vocab_hits = _DRESSED_VERBS_VOCAB_RE.findall(cleaned)
        if vocab_hits:
            score += min(20.0, len(vocab_hits) * 8.0)
            uniq_v = list(dict.fromkeys(w.lower() for w in vocab_hits))[:4]
            issues.append(f"AI Vocab ({len(vocab_hits)}): {', '.join(uniq_v)}")
        participle_hits = _TRAILING_PARTICIPIAL_RE.findall(cleaned)
        if participle_hits:
            score += min(18.0, len(participle_hits) * 10.0)
            issues.append(f"AI Pattern [Trailing -ing commentary] ({len(participle_hits)})")

    heuristic_pct = int(round(min(100.0, max(0.0, score))))
    roberta_pct: int | None = None
    desklib_pct: int | None = None
    modernbert_pct: int | None = None
    raid_mage_pct: int | None = None
    mage_pct: int | None = None
    radar_pct: int | None = None
    superannotate_pct: int | None = None
    fast_detectgpt_pct: int | None = None
    xlm_pct: int | None = None
    neural_pct: int | None = None
    flagged_sentences: list[dict] = []
    if use_neural and language == "en" and (word_count >= 25 or (calibrated_en_only and word_count >= 10)):
        if fast_en_only:
            desklib_pct = _desklib_ai_score_en(cleaned)
            if desklib_pct is not None:
                neural_pct = desklib_pct
                if desklib_pct > 20:
                    issues.insert(0, f"нейродетектор Desklib DeBERTa: {desklib_pct}% AI")
                combined = int(round(0.80 * desklib_pct + 0.20 * heuristic_pct))
            else:
                combined = heuristic_pct
        elif calibrated_en_only:
            # Fast calibrated EN pass: skips noisy MAGE/Fast-DetectGPT inside wave loop
            # (both still run once in the final full 9-detector diagnostic audit).
            # SuperAnnotate RAID runs even on short EN (>=10 words) — catches short AI prose reliably!
            roberta_pct = _neural_ai_score_en(cleaned)
            desklib_pct = None if skip_desklib else _desklib_ai_score_en(cleaned)
            raid_mage_pct = _raid_mage_ai_score_en(cleaned)
            superannotate_pct = _superannotate_ai_score_en(cleaned)
            if not skip_desklib:
                modernbert_pct = _modernbert_ai_score_en(cleaned)
            cal_vals = [
                x
                for x in (desklib_pct, raid_mage_pct, roberta_pct, superannotate_pct, modernbert_pct)
                if x is not None
            ]
            if cal_vals:
                neural_pct = max(cal_vals)
                if desklib_pct is not None and desklib_pct > EN_TARGET_DESKLIB:
                    issues.insert(0, f"нейродетектор Desklib DeBERTa: {desklib_pct}% AI")
                if raid_mage_pct is not None and raid_mage_pct > (20 if skip_desklib else 15):
                    issues.insert(0, f"нейродетектор RAID+MAGE ModernBERT: {raid_mage_pct}% AI")
                if superannotate_pct is not None and superannotate_pct > 20:
                    issues.insert(0, f"нейродетектор SuperAnnotate RAID: {superannotate_pct}% AI")
                if roberta_pct is not None and roberta_pct > 25:
                    issues.insert(0, f"нейродетектор RoBERTa: {roberta_pct}% AI")
                if modernbert_pct is not None and modernbert_pct > 25:
                    issues.insert(0, f"нейродетектор ModernBERT-8K: {modernbert_pct}% AI")
                combined = int(round(0.80 * neural_pct + 0.20 * heuristic_pct))
            else:
                combined = heuristic_pct
        else:
            roberta_pct = _neural_ai_score_en(cleaned)
            desklib_pct = _desklib_ai_score_en(cleaned)
            modernbert_pct = _modernbert_ai_score_en(cleaned)
            raid_mage_pct = _raid_mage_ai_score_en(cleaned)
            superannotate_pct = _superannotate_ai_score_en(cleaned)
            mage_pct = _mage_ai_score_en(cleaned)
            radar_pct = _radar_paraphrase_score_en(cleaned)
            fast_detectgpt_pct = _fast_detectgpt_score_en(cleaned)
            valid_neural = [
                x for x in (roberta_pct, desklib_pct, modernbert_pct, raid_mage_pct, superannotate_pct, radar_pct)
                if x is not None
            ]
            if valid_neural:
                base_vals = sorted(
                    x for x in (roberta_pct, desklib_pct, modernbert_pct, raid_mage_pct, superannotate_pct)
                    if x is not None
                )
                base_score = base_vals[len(base_vals) // 2] if base_vals else 0
                strong_checks = [x for x in (raid_mage_pct, superannotate_pct, radar_pct) if x is not None]
                if roberta_pct is not None and roberta_pct > 45:
                    strong_checks.append(roberta_pct)
                if modernbert_pct is not None and modernbert_pct > 25:
                    strong_checks.append(modernbert_pct)
                neural_pct = max([base_score] + strong_checks) if strong_checks else base_score
                if superannotate_pct is not None and superannotate_pct > 25:
                    issues.insert(0, f"нейродетектор SuperAnnotate RAID: {superannotate_pct}% AI")
                if raid_mage_pct is not None and raid_mage_pct > 25:
                    issues.insert(0, f"нейродетектор RAID+MAGE ModernBERT: {raid_mage_pct}% AI")
                if radar_pct is not None and radar_pct > 30:
                    issues.insert(0, f"RADAR перефразирование: {radar_pct}% AI")
                if desklib_pct is not None and desklib_pct > 20:
                    issues.insert(0, f"нейродетектор Desklib DeBERTa: {desklib_pct}% AI")
                if modernbert_pct is not None and modernbert_pct > 20:
                    issues.insert(0, f"нейродетектор ModernBERT-8K: {modernbert_pct}% AI")
                if roberta_pct is not None and roberta_pct > 20:
                    issues.insert(0, f"нейродетектор RoBERTa: {roberta_pct}% AI")
                if neural_pct > 20:
                    flagged_sentences = _sentence_level_audit_en(cleaned, top_k=4)
                combined = int(round(0.80 * neural_pct + 0.20 * heuristic_pct))
            else:
                combined = heuristic_pct
    elif use_neural and language in ("ru", "uk") and word_count >= 20:
        xlm_pct = _xlm_ai_score_multi(cleaned)
        if xlm_pct is not None:
            neural_pct = xlm_pct
            if xlm_pct > 20:
                issues.insert(0, f"нейродетектор XLM-RoBERTa: {xlm_pct}% AI")
                flagged_sentences = _sentence_level_audit_multi(cleaned, top_k=4)
            combined = int(round(0.70 * xlm_pct + 0.30 * heuristic_pct))
        else:
            combined = heuristic_pct
    else:
        combined = heuristic_pct

    return {
        "score_pct": combined,
        "neural_ai_pct": neural_pct,
        "raid_mage_ai_pct": raid_mage_pct,
        "superannotate_ai_pct": superannotate_pct,
        "mage_ai_pct": mage_pct,
        "roberta_ai_pct": roberta_pct,
        "desklib_ai_pct": desklib_pct,
        "modernbert_ai_pct": modernbert_pct,
        "radar_paraphrase_pct": radar_pct,
        "fast_detectgpt_pct": fast_detectgpt_pct,
        "xlm_ai_pct": xlm_pct,
        "heuristic_ai_pct": heuristic_pct,
        "issues": issues,
        "flagged_sentences": flagged_sentences,
        "words": word_count,
        "sentences": len(sentences),
    }


_LIST_ITEM_RE = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+)(.+)$")


_EMAIL_GREETING_RE = re.compile(
    r"^\s*(?:dear|hello|hi|good (?:morning|afternoon|evening)|"
    r"уважаем\w*|здравствуйте|добрый (?:день|вечер)|доброе утро|"
    r"шановн\w*|вітаю|добрий (?:день|вечір)|доброго ранку)\b[^\n]{0,80}[,:!]\s*$",
    re.I,
)
_EMAIL_SIGNOFF_RE = re.compile(
    r"^\s*(?:best regards|kind regards|warm regards|regards|sincerely|yours truly|"
    r"many thanks|thanks again|thank you|cheers|best|"
    r"с уважением|всего доброго|спасибо|"
    r"з повагою|щиро дякую|дякую)\b",
    re.I,
)


def _split_prose_list(block: str) -> list[tuple[str, str]] | None:
    """
    If `block` is a Markdown bullet or numbered list (including indented/wrapped continuation lines),
    return list of (prefix, body) pairs; otherwise return None.
    """
    lines = [ln for ln in block.splitlines() if ln.strip()]
    if not lines:
        return None
    items: list[tuple[str, str]] = []
    for ln in lines:
        m = _LIST_ITEM_RE.match(ln)
        if m:
            items.append((m.group(1), m.group(2).strip()))
        elif items and (ln.startswith(("  ", "\t")) or not ln.lstrip().startswith(("#", "|", ">", "```", "~~~"))):
            prev_prefix, prev_body = items[-1]
            items[-1] = (prev_prefix, f"{prev_body} {ln.strip()}".strip())
        else:
            return None
    return items


def _is_indented_code_block(block: str) -> bool:
    lines = [ln for ln in block.splitlines() if ln.strip()]
    return bool(lines) and all(ln.startswith("    ") or ln.startswith("\t") for ln in lines)


def _is_blockquote_block(block: str) -> bool:
    lines = [ln for ln in block.splitlines() if ln.strip()]
    return bool(lines) and all(ln.lstrip().startswith(">") for ln in lines)


def _is_table_line(line: str) -> bool:
    s = line.strip()
    return bool(s) and s.startswith("|") and s.endswith("|")


def _is_email_greeting_or_signoff(block: str) -> bool:
    stripped = block.strip()
    lines = [ln for ln in stripped.splitlines() if ln.strip()]
    if not lines:
        return False
    if len(lines) == 1 and _EMAIL_GREETING_RE.match(lines[0]):
        return True
    if len(lines) <= 4 and _EMAIL_SIGNOFF_RE.match(lines[0]) and all(len(ln.split()) <= 6 for ln in lines):
        return True
    return False


def _is_passthrough_block(block: str) -> bool:
    stripped = block.strip()
    if not stripped:
        return True
    if stripped.startswith("```") or stripped.startswith("~~~"):
        return True
    if re.fullmatch(r"[-*_]{3,}", stripped):
        return True
    if re.fullmatch(r"#{1,6}\s+[^\n]+", stripped):
        return True
    if re.fullmatch(r"https?://\S+", stripped):
        return True
    if _is_indented_code_block(block):
        return True
    if _is_blockquote_block(block):
        return True
    if _is_email_greeting_or_signoff(block):
        return True
    lines = stripped.splitlines()
    if all(_is_table_line(line) for line in lines):
        return True
    list_items = _split_prose_list(stripped)
    if list_items is not None:
        # Short checklists / link lists (<6 words per item) stay untouched; prose lists are humanized.
        has_prose_item = any(
            len(body.split()) >= 6 and not re.fullmatch(r"https?://\S+", body)
            for _, body in list_items
        )
        return not has_prose_item
    return False


def _split_subblock_segments(sub: str) -> list[tuple[bool, str]]:
    """Split a non-fenced paragraph chunk when tables, blockquotes, greetings, or indented code touch prose."""
    if _is_passthrough_block(sub):
        return [(False, sub)]
    lines = sub.splitlines()
    if len(lines) <= 1:
        return [(True, sub.strip())]

    segments: list[tuple[bool, str]] = []
    cur_kind: bool | None = None  # True = rewrite, False = passthrough
    cur_lines: list[str] = []

    def flush() -> None:
        nonlocal cur_kind, cur_lines
        if cur_lines and cur_kind is not None:
            chunk = "\n".join(cur_lines)
            if cur_kind:
                chunk_s = chunk.strip()
                if chunk_s:
                    segments.append((not _is_passthrough_block(chunk_s), chunk_s))
            else:
                segments.append((False, chunk))
        cur_kind = None
        cur_lines = []

    for idx, ln in enumerate(lines):
        is_tbl = _is_table_line(ln)
        is_bq = ln.lstrip().startswith(">")
        is_greet = idx == 0 and bool(_EMAIL_GREETING_RE.match(ln))
        is_ind_code = (ln.startswith("    ") or ln.startswith("\t")) and (cur_kind is not True or not _LIST_ITEM_RE.match("\n".join(cur_lines)))
        ln_rewrite = not (is_tbl or is_bq or is_greet or is_ind_code)
        if cur_kind is None:
            cur_kind = ln_rewrite
            cur_lines = [ln]
        elif cur_kind == ln_rewrite:
            cur_lines.append(ln)
        else:
            flush()
            cur_kind = ln_rewrite
            cur_lines = [ln]
    flush()
    return segments


def _split_blocks(text: str) -> list[tuple[bool, str]]:
    fence_pattern = re.compile(r"(```[\s\S]*?```|~~~[\s\S]*?~~~)")
    parts = fence_pattern.split(text)
    raw_blocks: list[tuple[bool, str]] = []
    for part in parts:
        if not part:
            continue
        if part.startswith("```") or part.startswith("~~~"):
            raw_blocks.append((False, part))
        else:
            part = re.sub(r"(?m)^(#{1,6}\s[^\n]+)\n(?=\S)", r"\1\n\n", part)
            for sub in re.split(r"\n{2,}", part):
                if not sub.strip():
                    continue
                raw_blocks.extend(_split_subblock_segments(sub))
    return raw_blocks


def _paragraph_count(text: str) -> int:
    """Count non-empty paragraph blocks separated by blank lines."""
    return len([p for p in re.split(r"\n{2,}", text.strip()) if p.strip()])


def _split_sentences_with_seps(text: str) -> tuple[list[str], list[str]]:
    """Split text into (segments, trailing_separators) so segments joined with seps reconstruct text exactly."""
    parts = re.split(r"(\n+|(?<=[.!?])[ \t]+)", text)
    sents = parts[0::2]
    seps = parts[1::2] + [""]
    if sents and sents[-1] == "" and seps[-1] == "":
        sents.pop()
        seps.pop()
    return sents, seps


def _join_chunk_outputs(parts: list[str], continuations: list[bool]) -> str:
    """Join processed chunks using a space for split-paragraph continuations and blank line otherwise."""
    if not parts:
        return ""
    out: list[str] = [parts[0]]
    for idx in range(1, len(parts)):
        is_cont = continuations[idx] if idx < len(continuations) else False
        sep = " " if is_cont else "\n\n"
        out.append(sep + parts[idx])
    return "".join(out).strip()


def _group_prose_chunks_meta(
    blocks: list[tuple[bool, str]], max_chars: int = CHUNK_MAX_CHARS
) -> list[tuple[bool, str, bool]]:
    """Group blocks into (should_rewrite, content, is_continuation_of_prev_paragraph)."""
    grouped: list[tuple[bool, str, bool]] = []
    buf: list[str] = []
    buf_len = 0

    def flush() -> None:
        nonlocal buf, buf_len
        if buf:
            grouped.append((True, "\n\n".join(buf), False))
            buf = []
            buf_len = 0

    for rewrite, content in blocks:
        if not rewrite:
            flush()
            grouped.append((False, content, False))
            continue

        # Never glue Markdown prose lists onto adjacent prose paragraphs so paragraph breaks stay intact.
        if _split_prose_list(content) is not None:
            flush()
            grouped.append((True, content, False))
            continue

        if len(content) > max_chars:
            flush()
            sentences = re.split(r"(?<=[.!?])\s+", content)
            cur = ""
            part_idx = 0
            for sent in sentences:
                if cur and len(cur) + 1 + len(sent) > max_chars:
                    grouped.append((True, cur.strip(), part_idx > 0))
                    part_idx += 1
                    cur = sent
                else:
                    cur = f"{cur} {sent}".strip() if cur else sent
            if cur:
                grouped.append((True, cur.strip(), part_idx > 0))
            continue

        added = len(content) + (2 if buf else 0)
        if buf and buf_len + added > max_chars:
            flush()
        buf.append(content)
        buf_len += len(content) + (2 if len(buf) > 1 else 0)

    flush()
    return grouped


def _group_prose_chunks(
    blocks: list[tuple[bool, str]], max_chars: int = CHUNK_MAX_CHARS
) -> list[tuple[bool, str]]:
    return [(rewrite, content) for rewrite, content, _ in _group_prose_chunks_meta(blocks, max_chars=max_chars)]


def _unload_model(client: httpx.Client, model: str) -> None:
    global _last_loaded_model
    try:
        client.post(
            f"{OLLAMA_BASE_URL}/api/generate",
            json={"model": model, "prompt": "", "keep_alive": 0, "stream": False},
            timeout=15.0,
        )
        if _last_loaded_model == model:
            _last_loaded_model = None
        log.info("Unloaded model from RAM: %s", model)
    except Exception as exc:
        log.warning("Could not unload model %s: %s", model, exc)


def _unload_all_ollama_models(client: httpx.Client) -> None:
    """Unload every currently loaded Ollama model (e.g. a chat model) before detectors load."""
    try:
        resp = client.get(f"{OLLAMA_BASE_URL}/api/ps", timeout=5.0)
        if resp.status_code != 200:
            return
        models = resp.json().get("models") or []
        for m in models:
            name = m.get("name") or m.get("model")
            if name:
                _unload_model(client, str(name))
    except Exception:
        pass


def _ollama_generate(
    client: httpx.Client,
    *,
    model: str,
    prompt: str,
    options: dict,
    raw: bool = False,
) -> str:
    global _last_loaded_model
    if _last_loaded_model and _last_loaded_model != model:
        _unload_model(client, _last_loaded_model)

    payload: dict = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "raw": raw,
        "keep_alive": KEEP_ALIVE,
        "options": options,
    }
    resp = client.post(
        f"{OLLAMA_BASE_URL}/api/generate",
        json=payload,
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json()
    _last_loaded_model = model
    return data.get("response", "").strip()


def _ollama_chat(
    client: httpx.Client,
    *,
    model: str,
    messages: list[dict[str, str]],
    options: dict,
) -> str:
    global _last_loaded_model
    if _last_loaded_model and _last_loaded_model != model:
        _unload_model(client, _last_loaded_model)

    payload: dict = {
        "model": model,
        "messages": messages,
        "think": False,
        "stream": False,
        "keep_alive": KEEP_ALIVE,
        "options": options,
    }
    resp = client.post(
        f"{OLLAMA_BASE_URL}/api/chat",
        json=payload,
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json()
    _last_loaded_model = model
    return data.get("message", {}).get("content", "").strip()


def _rewrite_en_hip(
    client: httpx.Client,
    chunk: str,
    *,
    temperature: float = 0.95,
    top_p: float = 0.95,
    seed: int | None = None,
) -> str:
    """Official CMU HIP (arXiv:2605.19516) raw <source_text>/<target_text> format."""
    prompt = f"<source_text>\n{chunk.strip()}\n</source_text>\n\n<target_text>\n"
    est_tokens = max(64, int(len(chunk.split()) * 1.6) + 80)
    num_ctx = min(4096, max(768, est_tokens * 3))
    num_predict = min(1536, max(256, int(est_tokens * 2.2)))
    options: dict = {
        "temperature": temperature,
        "top_p": top_p,
        "stop": ["</target_text>"],
        "num_ctx": num_ctx,
        "num_predict": num_predict,
    }
    if seed is not None:
        options["seed"] = seed
    raw = _ollama_generate(
        client,
        model=MODEL_EN,
        prompt=prompt,
        options=options,
        raw=True,
    )
    cleaned = raw.strip()
    if cleaned.startswith("<target_text>"):
        cleaned = cleaned[len("<target_text>") :].lstrip()
    if "</target_text>" in cleaned:
        cleaned = cleaned.split("</target_text>", 1)[0].rstrip()
    return cleaned.strip()


def _rewrite_multi_wiltodelta(
    client: httpx.Client,
    chunk: str,
    *,
    temperature: float = 0.85,
    top_p: float = 0.92,
    extra_hint: str | None = None,
    seed: int | None = None,
) -> str:
    instruction = RAIW_PROMPT if not extra_hint else f"{RAIW_PROMPT}\n{extra_hint}"
    est_tokens = max(128, int(len(chunk.split()) * 2.3) + 180)
    num_ctx = min(4096, max(1024, est_tokens * 3))
    num_predict = min(2048, max(320, int(est_tokens * 2.2)))
    options: dict = {
        "temperature": temperature,
        "top_p": top_p,
        "repeat_penalty": 1.08,
        "num_ctx": num_ctx,
        "num_predict": num_predict,
    }
    if seed is not None:
        options["seed"] = seed
    return _ollama_chat(
        client,
        model=MODEL_MULTI,
        messages=[{"role": "user", "content": f"{instruction}\n\n{chunk.strip()}"}],
        options=options,
    )


def _restore_code_marks(original: str, rewritten: str) -> str:
    for span in set(_CODE_RE.findall(original)):
        inner = span.strip("`")
        if span not in rewritten and rewritten.count(inner) == original.count(span):
            rewritten = rewritten.replace(inner, span)
    return rewritten


_CURR_NUM_RE = re.compile(r"([\$€£₴₽])(\d+(?:[.,]\d+)?)")
_CURR_WORD_AFTER_RE = re.compile(
    r"^\s*(?:usd|dollars?|eur|euros?|gbp|pounds?|uah|гривн\w*|грн\b|rub|rubles?|roubles?|рубл\w*|руб\b)",
    re.I,
)


def _restore_currency_marks(original: str, rewritten: str) -> str:
    """Restore a dropped currency symbol (e.g. '$35' -> '35') only when the number is bare with no other currency."""
    orig_pairs = _CURR_NUM_RE.findall(original)
    if not orig_pairs:
        return rewritten
    orig_counts = Counter(orig_pairs)
    rew_counts = Counter(_CURR_NUM_RE.findall(rewritten))
    out = rewritten
    for (sym, num), o_cnt in orig_counts.items():
        missing = o_cnt - rew_counts.get((sym, num), 0)
        if missing <= 0:
            continue
        pat = re.compile(rf"(?<![\$€£₴₽\d])({re.escape(num)})(?![\d])")
        restored = 0

        def _repl(m: re.Match[str]) -> str:
            nonlocal restored
            if restored >= missing:
                return m.group(0)
            after = out[m.end() : m.end() + 20]
            if _CURR_WORD_AFTER_RE.match(after):
                return m.group(0)
            restored += 1
            return f"{sym}{m.group(1)}"

        out = pat.sub(_repl, out)
    return out


def _fix_sentence_caps_en(text: str) -> str:
    """Capitalize sentence-initial lowercase letters after '. ', ignoring common abbreviations."""
    def _cap(m: re.Match[str]) -> str:
        prefix = m.group(1)
        ch = m.group(2)
        left = text[: m.start()].rstrip()
        last_tok = left.split()[-1].lower() if left.split() else ""
        if f"{last_tok}." in _EN_SENT_ABBREVS or last_tok.lstrip("([\"'") + "." in _EN_SENT_ABBREVS:
            return m.group(0)
        return f"{prefix}{ch.upper()}"
    return re.sub(r"(\.\s+)([a-z])", _cap, text)


def _preserve_terminal_punct(original: str, rewritten: str) -> str:
    """Fix stray spaces before punctuation (without breaking dotfiles like .env) and restore a trailing period."""
    cleaned = re.sub(r"[ \t]+([.,;:])(?=\s|$)", r"\1", rewritten)
    orig_s = original.rstrip()
    rew_s = cleaned.rstrip()
    if (
        orig_s.endswith(".")
        and not orig_s.endswith("...")
        and rew_s
        and rew_s[-1] not in ".!?:;\"»”)"
    ):
        return f"{rew_s}."
    return cleaned


def _content_stems(text: str) -> set[str]:
    words = re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ]{5,}", text.lower())
    return {w[:4] for w in words if w not in _CONTENT_STOPWORDS}


def _has_duplicate_sentences(text: str) -> bool:
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if len(s.split()) >= 6]
    sets: list[set[str]] = []
    for s in sents:
        toks = set(re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9]{4,}", s.lower()))
        if len(toks) < 4:
            continue
        for prev in sets:
            union = len(toks | prev)
            if union > 0 and (len(toks & prev) / union) >= 0.62:
                return True
        sets.append(toks)
    return False


def _mid_sentence_proper_nouns(text: str) -> set[str]:
    found: set[str] = set()
    for s in re.split(r"(?<=[.!?])\s+", text.strip()):
        tokens = re.findall(r"\b[A-Za-z][A-Za-z0-9-]{2,}\b", s)
        for tok in tokens[1:]:
            if tok[0].isupper() and tok.lower() not in _EN_WEEKDAYS:
                found.add(tok.lower())
    return found


_EN_SENT_ABBREVS = (
    "e.g.", "i.e.", "a.m.", "p.m.", "vs.", "approx.", "fig.", "no.", "etc.",
    "dr.", "mr.", "mrs.", "ms.", "prof.", "st.", "inc.", "ltd.", "u.s.", "u.k.",
    "т.д.", "т.п.", "т.е.", "г.", "р.", "см.", "др.", "ул.", "проф.",
)

_NUMBER_WORD_MAP: dict[str, str] = {
    # English
    "zero": "0", "one": "1", "single": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14", "fifteen": "15",
    "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19",
    "twenty": "20", "thirty": "30", "forty": "40", "fifty": "50",
    "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90", "hundred": "100",
    # Russian
    "ноль": "0", "нуль": "0",
    "один": "1", "одна": "1", "одно": "1", "одного": "1", "одну": "1", "одной": "1",
    "два": "2", "две": "2", "двух": "2",
    "три": "3", "трёх": "3", "трех": "3",
    "четыре": "4", "четырёх": "4", "четырех": "4",
    "пять": "5", "пяти": "5", "шесть": "6", "шести": "6",
    "семь": "7", "семи": "7", "восемь": "8", "восьми": "8",
    "девять": "9", "девяти": "9", "десять": "10", "десяти": "10",
    "одиннадцать": "11", "одиннадцати": "11", "двенадцать": "12", "двенадцати": "12",
    "тринадцать": "13", "тринадцати": "13", "четырнадцать": "14", "четырнадцати": "14",
    "пятнадцать": "15", "пятнадцати": "15", "шестнадцать": "16", "шестнадцати": "16",
    "семнадцать": "17", "семнадцати": "17", "восемнадцать": "18", "восемнадцати": "18",
    "девятнадцать": "19", "девятнадцати": "19", "двадцать": "20", "двадцати": "20",
    "тридцать": "30", "тридцати": "30", "сорок": "40", "сорока": "40",
    "пятьдесят": "50", "пятидесяти": "50", "шестьдесят": "60", "шестидесяти": "60",
    "семьдесят": "70", "семидесяти": "70", "восемьдесят": "80", "восьмидесяти": "80",
    "девяносто": "90", "девяноста": "90", "сто": "100", "ста": "100",
    # Ukrainian
    "одне": "1", "одної": "1", "дві": "2", "двох": "2", "трьох": "3",
    "чотири": "4", "чотирьох": "4", "п'ять": "5", "п’ять": "5", "п'яти": "5",
    "шість": "6", "шести": "6", "сім": "7", "семи": "7", "вісім": "8", "восьми": "8",
    "дев'ять": "9", "дев’ять": "9", "десять": "10", "десяти": "10",
    "одинадцять": "11", "одинадцяти": "11", "дванадцять": "12", "дванадцяти": "12",
    "тринадцять": "13", "тринадцяти": "13", "чотирнадцять": "14", "чотирнадцяти": "14",
    "п'ятнадцять": "15", "п'ятнадцяти": "15", "шістнадцять": "16", "шістнадцяти": "16",
    "сімнадцять": "17", "сімнадцяти": "17", "вісімнадцять": "18", "вісімнадцяти": "18",
    "дев'ятнадцять": "19", "дев'ятнадцяти": "19", "двадцять": "20", "двадцяти": "20",
    "тридцять": "30", "тридцяти": "30", "п'ятдесят": "50", "п'ятдесяти": "50",
    "шістдесят": "60", "шістдесяти": "60", "сімдесят": "70", "сімдесяти": "70",
    "вісімдесят": "80", "вісімдесяти": "80", "дев'яносто": "90", "дев'яноста": "90",
}

_EN_MONTHS = {
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
}

_NAME_SKIP_WORDS = (
    _EN_WEEKDAYS
    | _EN_MONTHS
    | {
        "the", "this", "that", "these", "those", "in", "on", "at", "if", "when",
        "for", "after", "before", "during", "while", "since", "because", "although",
        "however", "moreover", "furthermore", "additionally", "therefore", "then",
        "first", "second", "third", "finally", "overall", "meanwhile", "instead",
        "sales", "small", "short", "most", "many", "some", "every", "each", "both",
        "our", "your", "their", "his", "her", "its", "we", "they", "you", "he", "she",
        "managers", "manager", "setup", "settings", "team", "teams", "staff", "files",
        "access", "orders", "inventory", "accounting", "shared", "automated", "manual",
        "delayed", "connecting", "software", "retail", "store", "stores", "warehouse",
        "sku", "api", "cli", "mcp", "url", "http", "https", "json", "css", "html", "pdf",
        "ai", "llm", "ram", "cpu", "gpu", "ssd", "os", "ui", "ux",
        "понедельник", "вторник", "среда", "среду", "четверг", "пятница", "пятницу", "суббота", "субботу", "воскресенье",
        "понеділок", "вівторок", "середа", "середу", "четвер", "п'ятниця", "п'ятницю", "субота", "суботу", "неділя", "неділю",
        "январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
        "січень", "лютий", "березень", "квітень", "травень", "червень", "липень", "серпень", "вересень", "жовтень", "листопад", "грудень",
        "команда", "файлы", "файли", "доступ", "отчёт", "отчет", "звіт", "правила", "набор", "набір",
        "небольшие", "невеликі", "многие", "багато", "после", "після", "перед", "если", "якщо",
        "когда", "коли", "через", "тогда", "тоді", "также", "також", "однако", "однак",
        "поэтому", "тому", "затем", "потім", "сначала", "спочатку", "сейчас", "зараз",
        "теперь", "тепер", "обычно", "зазвичай", "часто", "каждый", "кожен", "каждая", "кожна",
        "данные", "дані", "система", "проект", "проєкт", "отдел", "відділ", "пользователи", "користувачі",
    }
)

_SYNONYM_ANTONYM_PAIRS: tuple[tuple[set[str], set[str]], ...] = (
    ({"open", "opened"}, {"closed", "shut"}),
    ({"valid", "correct"}, {"invalid", "incorrect", "wrong"}),
    ({"possible", "able"}, {"impossible", "unable"}),
    ({"available", "accessible"}, {"unavailable", "inaccessible"}),
    ({"allowed", "permitted"}, {"forbidden", "prohibited", "blocked", "banned", "disallowed"}),
    ({"include", "included", "includes"}, {"exclude", "excluded", "excludes", "omit", "omitted"}),
    ({"enough", "sufficient"}, {"insufficient", "short"}),
    ({"online"}, {"offline"}),
    ({"present"}, {"absent", "missing"}),
    ({"longer"}, {"stopped", "ceased", "ended"}),
    ({"открыт", "открыта", "открыты", "открыто"}, {"закрыт", "закрыта", "закрыты", "закрыто"}),
    ({"разрешен", "разрешена", "разрешено", "разрешены", "разрешён"}, {"запрещен", "запрещена", "запрещено", "запрещены", "запрещён"}),
    ({"доступен", "доступна", "доступно", "доступны"}, {"недоступен", "недоступна", "недоступно", "недоступны"}),
    ({"возможен", "возможна", "возможно"}, {"невозможен", "невозможна", "невозможно"}),
    ({"відкритий", "відкрита", "відкрито", "відкриті"}, {"закритий", "закрита", "закрито", "закриті"}),
    ({"дозволений", "дозволена", "дозволено", "дозволені"}, {"заборонений", "заборонена", "заборонено", "заборонені"}),
    ({"доступний", "доступна", "доступно", "доступні"}, {"недоступний", "недоступна", "недоступно", "недоступні"}),
)

_CYR_SUFFIXES: tuple[str, ...] = (
    "ого", "его", "ому", "ему", "ыми", "ими", "ами", "ями",
    "ой", "ей", "ом", "ем", "им", "ым", "ам", "ям", "ах", "ях",
    "ую", "юю", "ий", "ый", "ая", "яя", "ое", "ее", "ие", "ые",
    "а", "я", "у", "ю", "е", "и", "і", "ї", "о", "ы", "є",
)


def _split_meaning_sentences(text: str) -> list[str]:
    """Split text into sentences while respecting common abbreviations."""
    raw_lines = [ln.strip() for ln in re.split(r"\n+", text.strip()) if ln.strip()]
    out: list[str] = []
    for line in raw_lines:
        if _is_passthrough_block(line):
            continue
        cur = ""
        parts = re.split(r"(?<=[.!?])\s+", line)
        for p in parts:
            if not cur:
                cur = p
                continue
            tail = cur.lower().split()[-1] if cur.split() else ""
            if tail in _EN_SENT_ABBREVS:
                cur = f"{cur} {p}"
            else:
                out.append(cur.strip())
                cur = p
        if cur.strip():
            out.append(cur.strip())
    return out


def _strip_urls_and_code(text: str) -> str:
    cleaned = _URL_RE.sub(" ", text)
    cleaned = _CODE_RE.sub(" ", cleaned)
    return cleaned


_TENS_VALUES = frozenset({"20", "30", "40", "50", "60", "70", "80", "90"})
_UNITS_VALUES = frozenset({"1", "2", "3", "4", "5", "6", "7", "8", "9"})


def _extract_ordered_numbers(text: str, language: str = "en") -> list[str]:
    """Extract canonical ordered numbers (digits, decimal commas, and compound words across EN/RU/UK)."""
    cleaned = _strip_urls_and_code(text)
    tok_rx = re.compile(
        r"\d{1,3}(?:,\d{3})+(?:\.\d+)?%?"
        r"|\d+,\d+(?!\d)%?"
        r"|\d+(?:\.\d+)?(?:k\b|%|(?:\s*percent\b))?"
        r"|[A-Za-zА-Яа-яЁёІіЇїЄєҐґ'’]+",
        re.I,
    )
    raw_nums: list[tuple[str, bool]] = []
    for m in tok_rx.finditer(cleaned):
        raw = m.group(0).strip()
        low = raw.lower().replace("’", "'")
        if low[0].isdigit():
            if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?%?", low):
                val = low.replace(",", "")
            else:
                val = low.replace(",", ".")
            if val.endswith("percent"):
                val = val[:-7].strip() + "%"
            elif val.endswith("k") and val[:-1].replace(".", "", 1).isdigit():
                try:
                    val = str(int(float(val[:-1]) * 1000))
                except ValueError:
                    pass
            raw_nums.append((val, False))
        elif low in _NUMBER_WORD_MAP:
            raw_nums.append((_NUMBER_WORD_MAP[low], True))

    # Combine compound spoken numbers: e.g. twenty-five -> 25, двадцать пять -> 25, сто двадцать пять -> 125
    nums: list[str] = []
    i = 0
    while i < len(raw_nums):
        val, is_word = raw_nums[i]
        if is_word and val == "100" and i + 1 < len(raw_nums) and raw_nums[i + 1][1]:
            nxt = raw_nums[i + 1][0]
            if nxt in _TENS_VALUES and i + 2 < len(raw_nums) and raw_nums[i + 2][1] and raw_nums[i + 2][0] in _UNITS_VALUES:
                nums.append(str(100 + int(nxt) + int(raw_nums[i + 2][0])))
                i += 3
                continue
            if nxt.isdigit() and int(nxt) < 100:
                nums.append(str(100 + int(nxt)))
                i += 2
                continue
        if is_word and val in _TENS_VALUES and i + 1 < len(raw_nums):
            nxt, nxt_word = raw_nums[i + 1]
            if nxt_word and nxt in _UNITS_VALUES:
                nums.append(str(int(val) + int(nxt)))
                i += 2
                continue
        nums.append(val)
        i += 1
    return nums


def _count_negation_groups(sent: str, language: str = "en") -> int:
    """Count logical negation groups, collapsing negative concord and masking bound/idiom phrases."""
    low = _strip_urls_and_code(sent).lower().replace("’", "'")
    # Mask bound idioms (already tracked by _qualifier_flags) so 'не менее 10' -> 'минимум 10' is not a lost negation.
    low = re.sub(
        r"\bне\s+(?:менее|более|меньше|больше|менше|більше|раньше|позже|раніше|пізніше|ниже|выше|нижче|вище)\b",
        "__bound__",
        low,
    )
    # Mask non-propositional idiomatic modifiers (e.g. 'без лишних шагов', 'without hassle', 'not only').
    low = re.sub(
        r"\bбез\s+(?:лишн\w*|особ\w*|проблем|труда|зайв\w*|зусиль)\b"
        r"|\bwithout\s+(?:extra|unnecessary|trouble|hassle|effort)\b"
        r"|\b(?:не\s+только|не\s+лише|not\s+only)\b",
        "__idiom__",
        low,
    )
    low = re.sub(
        r"\b(?:никогда|никуда|ничего|никто|нигде|ніколи|нікуди|нічого|ніхто|ніде)\s+не\b",
        "__negpair__",
        low,
    )
    low = re.sub(
        r"\bне\s+(?:никогда|никуда|ничего|никто|нигде|ніколи|нікуди|нічого|ніхто|ніде)\b",
        "__negpair__",
        low,
    )
    if language == "en":
        rx = re.compile(
            r"\b(?:__negpair__|not|no|never|without|unless|neither|nor|none|nobody|nothing|nowhere|cannot)\b"
            r"|[a-z]+n't\b"
        )
    elif language == "uk":
        rx = re.compile(r"\b(?:__negpair__|не|немає|нема|ні|ніколи|нікуди|нічого|ніхто|ніде|без)\b|\bне\s+можна\b")
    elif language == "ru":
        rx = re.compile(r"\b(?:__negpair__|не|нет|ни|никогда|никуда|ничего|никто|нигде|без|нельзя)\b")
    else:
        rx = re.compile(
            r"\b(?:__negpair__|not|no|never|without|unless|neither|nor|none|nobody|nothing|nowhere|cannot"
            r"|не|нет|ни|никогда|никуда|ничего|никто|нигде|без|нельзя"
            r"|немає|нема|ні|ніколи|нікуди|нічого|ніхто|ніде)\b|[a-z]+n't\b"
        )
    return len(rx.findall(low))


def _is_synonymous_negation_swap(orig_sent: str, rew_sent: str) -> bool:
    """Return True only when an antonym or negated prefix genuinely swapped (e.g. 'not open' <-> 'closed', 'not refundable' <-> 'non-refundable')."""
    orig_toks = set(re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ-]+", orig_sent.lower()))
    rew_toks = set(re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ-]+", rew_sent.lower()))
    for left, right in _SYNONYM_ANTONYM_PAIRS:
        l_in_o, r_in_o = bool(orig_toks & left), bool(orig_toks & right)
        l_in_r, r_in_r = bool(rew_toks & left), bool(rew_toks & right)
        if (l_in_o and not r_in_o and r_in_r and not l_in_r) or (r_in_o and not l_in_o and l_in_r and not r_in_r):
            return True
    if ("no longer" in orig_sent.lower()) != ("no longer" in rew_sent.lower()):
        if any(w in rew_sent.lower() or w in orig_sent.lower() for w in ("stop", "cease", "end", "quit")):
            return True
    # Check morphological negation prefix swap (e.g. 'not refundable' <-> 'non-refundable', 'не доступен' <-> 'недоступен')
    orig_plain = orig_sent.lower().replace("’", "'")
    rew_plain = rew_sent.lower().replace("’", "'")
    for pfx in ("non-", "non", "un", "in", "im", "ir", "il", "dis", "не"):
        if pfx == "не":
            for m in re.finditer(r"\bне\s+([а-яёіїєґ]{4,})\b", orig_plain):
                if f"не{m.group(1)}" in rew_plain:
                    return True
            for m in re.finditer(r"\bне\s+([а-яёіїєґ]{4,})\b", rew_plain):
                if f"не{m.group(1)}" in orig_plain:
                    return True
        else:
            for m in re.finditer(r"\b(?:not|no)\s+([a-z]{4,})\b", orig_plain):
                if f"{pfx}{m.group(1)}" in rew_plain:
                    return True
            for m in re.finditer(r"\b(?:not|no)\s+([a-z]{4,})\b", rew_plain):
                if f"{pfx}{m.group(1)}" in orig_plain:
                    return True
    return False


def _restriction_present(sent: str, language: str) -> bool:
    low = _strip_urls_and_code(sent).lower()
    if language == "en":
        return bool(re.search(r"\b(?:only|solely|exclusively|strictly)\b", low))
    if language == "uk":
        return bool(re.search(r"\b(?:лише|тільки|виключно)\b", low))
    return bool(re.search(r"\b(?:только|лишь|исключительно)\b", low))


def _qualifier_flags(sent: str, language: str) -> dict[str, bool]:
    low = _strip_urls_and_code(sent).lower().replace("’", "'")
    if language == "en":
        return {
            "approx": bool(re.search(r"\b(?:almost|nearly|roughly|approximately)\b|\babout\s+\d", low)),
            "lower": bool(re.search(r"\b(?:at least|minimum)\b", low)),
            "upper": bool(re.search(r"\b(?:up to|at most|maximum)\b", low)),
            "must": bool(re.search(r"\b(?:must|have to|has to|required|mandatory)\b", low)),
            "may": bool(re.search(r"\b(?:may|might)\b", low)),
        }
    if language == "uk":
        return {
            "approx": bool(re.search(r"\b(?:майже|приблизно|близько)\b", low)),
            "lower": bool(re.search(r"\b(?:щонайменше|принаймні|не менше|мінімум)\b", low)),
            "upper": bool(re.search(r"\b(?:не більше|максимум)\b|\bдо\s+\d", low)),
            "must": bool(re.search(r"\b(?:повинен|повинна|повинні|зобов'язан\w*|мусить|мусять|має|мають|маємо|маєте|слід|потрібно)\b", low)),
            "may": bool(re.search(r"\b(?:може|можуть)\b", low)),
        }
    return {
        "approx": bool(re.search(r"\b(?:почти|примерно|около)\b", low)),
        "lower": bool(re.search(r"\b(?:не менее|не меньше|как минимум|минимум)\b", low)),
        "upper": bool(re.search(r"\b(?:не более|не больше|максимум)\b|\bдо\s+\d", low)),
        "must": bool(re.search(r"\b(?:должен|должна|должны|обязан|обязана|обязаны|надо|необходимо|нужно|следует)\b", low)),
        "may": bool(re.search(r"\b(?:может|могут|вправе)\b", low)),
    }


def _name_stem(word: str) -> str:
    w = word.lower().replace("ё", "е").replace("є", "е").replace("ї", "и").replace("і", "и")
    if re.search(r"[а-я]", w):
        for suf in _CYR_SUFFIXES:
            if w.endswith(suf) and len(w) - len(suf) >= 3:
                return w[: -len(suf)]
    return w


_LOC_COM_PREPS = frozenset({
    "in", "at", "on", "with", "near", "from", "for", "by", "of", "under", "over", "during", "around", "about",
    "в", "во", "на", "с", "со", "у", "из", "от", "при", "о", "об", "за", "над", "под", "біля", "від", "про", "під", "з", "із", "зі",
})

_CYR_SURNAME_RE = re.compile(
    r"(?:ов|ова|овы|ев|ева|евы|ёв|ёва|ин|ина|ины|ын|ына|ский|ская|ський|ська|цкий|цкая|цький|цька|енко|чук|юк|вич)$",
    re.I,
)

_RANGE_RE = re.compile(
    r"(?:(?:from|between|от|с|від|з|между|між)\s+)?(\d+(?:[.,]\d+)?)\s*(?:to|and|до|и|і|та|->|→)\s*(\d+(?:[.,]\d+)?)",
    re.I,
)

_OPPOSITE_CONCEPT_PAIRS: tuple[tuple[str, re.Pattern[str], re.Pattern[str]], ...] = (
    (
        "increase/decrease",
        re.compile(r"\b(?:increas\w*|rais\w*|grew|grow\w*|expand\w*|увелич\w*|повыс\w*|повыш\w*|вырос\w*|збільш\w*|підвищ\w*|зрос\w*)", re.I),
        re.compile(r"\b(?:decreas\w*|reduc\w*|lower\w*|cut|shrink\w*|drop\w*|уменьш\w*|сниз\w*|сниж\w*|упал\w*|сократ\w*|зменш\w*|зниж\w*|скорот\w*)", re.I),
    ),
    (
        "open/close",
        re.compile(r"\b(?:open\w*|открыт\w*|открыл\w*|откро\w*|відкрит\w*|відкрил\w*|відкриє\w*)", re.I),
        re.compile(r"\b(?:clos\w*|shut|закрыт\w*|закрыл\w*|закро\w*|закрит\w*|закрил\w*|закриє\w*)", re.I),
    ),
    (
        "start/end",
        re.compile(r"\b(?:start\w*|begin\w*|began|launch\w*|начал\w*|начн\w*|запуст\w*|почал\w*|почн\w*)", re.I),
        re.compile(r"\b(?:finish\w*|end\w*|stop\w*|cancel\w*|законч\w*|заверш\w*|останов\w*|отмен\w*|закінч\w*|зупин\w*|скасу\w*)", re.I),
    ),
    (
        "approve/reject",
        re.compile(r"\b(?:approv\w*|accept\w*|confirm\w*|одобр\w*|принял\w*|принят\w*|подтверд\w*|схвал\w*|прийнял\w*|підтверд\w*)", re.I),
        re.compile(r"\b(?:reject\w*|deni\w*|deny|refus\w*|отклон\w*|отказ\w*|відхил\w*|відмов\w*)", re.I),
    ),
    (
        "buy/sell",
        re.compile(r"\b(?:buy\w*|bought|purchas\w*|куп\w*|покуп\w*|приобрет\w*|придб\w*)", re.I),
        re.compile(r"\b(?:sell\w*|sold|прод\w*)", re.I),
    ),
    (
        "add/remove",
        re.compile(r"\b(?:add\w*|includ\w*|добав\w*|включ\w*|дода\w*)", re.I),
        re.compile(r"\b(?:remov\w*|delet\w*|exclud\w*|удал\w*|убер\w*|исключ\w*|видал\w*|виключ\w*)", re.I),
    ),
    (
        "allow/forbid",
        re.compile(r"\b(?:allow\w*|permit\w*|разреш\w*|дозвол\w*)", re.I),
        re.compile(r"\b(?:forbid\w*|ban|banned|prohibit\w*|запрет\w*|запрещ\w*|заборон\w*)", re.I),
    ),
    (
        "enable/disable",
        re.compile(r"\b(?:enabl\w*|activat\w*|turn\s+on|включ\w*|увімкн\w*)", re.I),
        re.compile(r"\b(?:disabl\w*|deactivat\w*|turn\s+off|выключ\w*|отключ\w*|вимкн\w*)", re.I),
    ),
    (
        "public/private",
        re.compile(r"\b(?:public|публич\w*|публіч\w*|відкрит\w*)", re.I),
        re.compile(r"\b(?:private|приват\w*|частн\w*|закрит\w*)", re.I),
    ),
    (
        "free/paid",
        re.compile(r"\b(?:free|бесплат\w*|безкоштов\w*|безплат\w*)", re.I),
        re.compile(r"\b(?:paid|платн\w*|оплатн\w*)", re.I),
    ),
    (
        "mandatory/optional",
        re.compile(r"\b(?:mandatory|compulsory|obligatory|обязательн\w*|обов'язков\w*)", re.I),
        re.compile(r"\b(?:optional|необязательн\w*|необов'язков\w*)", re.I),
    ),
    (
        "early/late",
        re.compile(r"\b(?:earlier|early|раньше|раніше)", re.I),
        re.compile(r"\b(?:later|late|позже|пізніше)", re.I),
    ),
)

_MONTH_STEM_MAP: dict[str, int] = {
    # EN
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
    # RU
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "мае": 5, "май": 5, "мая": 5, "маем": 5, "маю": 5,
    "июн": 6, "июл": 7, "август": 8, "сентябр": 9, "октябр": 10, "ноябр": 11, "декабр": 12,
    # UK
    "січн": 1, "січен": 1, "лют": 2, "березн": 3, "березен": 3, "квітн": 4, "квітен": 4,
    "травн": 5, "травен": 5, "червн": 6, "червен": 6, "липн": 7, "липен": 7,
    "серпн": 8, "серпен": 8, "вересн": 9, "вересен": 9, "жовтн": 10, "жовтен": 10,
    "листопад": 11, "грудн": 12, "груден": 12,
}


def _extract_directed_ranges(text: str) -> list[tuple[str, str]]:
    cleaned = _strip_urls_and_code(text)
    out: list[tuple[str, str]] = []
    for m in _RANGE_RE.finditer(cleaned):
        a = m.group(1).replace(",", ".")
        b = m.group(2).replace(",", ".")
        if a != b:
            out.append((a, b))
    return out


def _extract_months(text: str) -> Counter[int]:
    cleaned = _strip_urls_and_code(text)
    found: Counter[int] = Counter()
    # Guard English 'may' so modal verb 'may bring' is NOT treated as month May.
    for m in re.finditer(r"\bMay\b|\b(?:in|on|of|by|before|after|until|since)\s+may\b|\b\d{1,2}\s+may\b|\bmay\s+\d{1,2}\b", cleaned):
        found[5] += 1
    for m in re.finditer(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ]+", cleaned):
        w = m.group(0).lower().replace("ё", "е")
        if w in _MONTH_STEM_MAP:
            found[_MONTH_STEM_MAP[w]] += 1
            continue
        if len(w) >= 4:
            matched = False
            for stem, idx in _MONTH_STEM_MAP.items():
                if len(stem) >= 4 and w.startswith(stem):
                    found[idx] += 1
                    matched = True
                    break
            if matched:
                continue
    return found


def _temporal_before_after_counts(text: str) -> tuple[int, int]:
    cleaned = _strip_urls_and_code(text).lower()
    # Exclude numeric ranges like 'до 7 дней' / 'с 40 до 90'
    cleaned_no_num_to = re.sub(r"\bдо\s+\d+", " ", cleaned)
    before_cnt = len(re.findall(r"\bbefore\b|\bдо\b", cleaned_no_num_to))
    after_cnt = len(re.findall(r"\bafter\b|\bпосле\b|\bпісля\b", cleaned_no_num_to))
    return before_cnt, after_cnt


def _extract_proper_entities(
    sent: str,
    known_stems: set[str] | None = None,
) -> tuple[list[tuple[str, str, bool]], list[tuple[str, str]]]:
    """Extract (entities=(stem, surface, has_loc_prep), single_stems=(stem, surface)) across Latin and Cyrillic."""
    cleaned = _strip_urls_and_code(sent)
    tok_rx = re.compile(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ][A-Za-zА-Яа-яЁёІіЇїЄєҐґ'-]*")
    tokens = list(tok_rx.finditer(cleaned))
    if not tokens:
        return [], []

    def is_title_name(m: re.Match[str]) -> bool:
        word = m.group(0)
        if len(word) < 2:
            return False
        if word.isupper() and len(word) <= 4:
            return False
        if not (word[0].isupper() and any(ch.islower() for ch in word[1:])):
            return False
        low = word.lower()
        if low in _NAME_SKIP_WORDS or _name_stem(low) in _NAME_SKIP_WORDS:
            return False
        return True

    entities: list[tuple[str, str, bool]] = []
    singles: list[tuple[str, str]] = []
    i = 0
    while i < len(tokens):
        m = tokens[i]
        if is_title_name(m):
            group = [m]
            j = i + 1
            while j < len(tokens):
                between = cleaned[group[-1].end() : tokens[j].start()]
                if between.strip() == "" and is_title_name(tokens[j]):
                    group.append(tokens[j])
                    j += 1
                else:
                    break
            first_word = group[0].group(0)
            first_stem = _name_stem(first_word)
            is_known_initial = (
                known_stems is not None and first_stem in known_stems
            ) or bool(_CYR_SURNAME_RE.search(first_word) and len(first_stem) >= 3)
            if i > 0 or len(group) >= 2 or is_known_initial:
                prev_word = tokens[i - 1].group(0).lower() if i > 0 else ""
                has_prep = prev_word in _LOC_COM_PREPS
                stems = [_name_stem(g.group(0)) for g in group]
                surface = " ".join(g.group(0) for g in group)
                entities.append((" ".join(stems), surface, has_prep))
                for st, g in zip(stems, group):
                    singles.append((st, g.group(0)))
            i = j
        else:
            i += 1
    return entities, singles


def _align_meaning_sentences(orig_sents: list[str], rew_sents: list[str]) -> tuple[list[tuple[str, str]], bool]:
    """Align original and rewritten sentences. Returns (pairs, is_exact_1to1)."""
    if not orig_sents or not rew_sents:
        return [], False
    if len(orig_sents) == len(rew_sents):
        return list(zip(orig_sents, rew_sents)), True
    pairs: list[tuple[str, str]] = []
    rew_sets = [set(re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9]{3,}", r.lower())) for r in rew_sents]
    for o in orig_sents:
        o_set = set(re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9]{3,}", o.lower()))
        best_idx = 0
        best_score = -1.0
        for idx, r_set in enumerate(rew_sets):
            union = len(o_set | r_set)
            sc = (len(o_set & r_set) / union) if union else 0.0
            if sc > best_score:
                best_score = sc
                best_idx = idx
        pairs.append((o, rew_sents[best_idx]))
    return pairs, False


def _filter_numbers_for_compare(nums: list[str], orig_low: str, rew_low: str) -> list[str]:
    out: list[str] = []
    for n in nums:
        if n == "1":
            continue
        if n in ("50", "50%") and "half" in orig_low and ("50" in rew_low or "50%" in rew_low):
            continue
        out.append(n)
    return out


_UK_FORBIDDEN_RU_WORDS = frozenset({
    "с", "и", "что", "чтобы", "чтоб", "как", "если", "или", "но", "где", "когда",
    "потому", "после", "только", "также", "очень", "можно", "нужно", "сейчас",
    "здесь", "это", "этот", "эта", "эти", "этого", "этой", "этих", "который",
    "которая", "которое", "которые", "которых", "всех", "всего", "более", "менее",
    "нет", "нельзя", "никогда", "работает", "работают", "занимает", "может", "могут",
    "принимает", "клиент", "мастер", "среднем", "сложный", "простой", "обычно",
    "время", "дней", "лет", "рублей", "должен", "должна", "должны", "почти",
    "около", "между", "ведь", "лишь", "хотя", "даже", "еще", "ещё", "всегда",
    "теперь", "сначала", "затем", "вообще", "конечно", "поэтому", "однако",
    "например", "именно", "тогда", "сюда", "туда", "почему", "зачем", "сколько",
    "несколько", "многие", "каждый", "каждая", "каждое", "любой", "любая",
    "другой", "другая", "другие", "самый", "самая", "самые", "такой", "такая",
    "такие", "какой", "какая", "какие",
})


def _find_uk_russian_words(text: str) -> Counter[str]:
    cleaned = _strip_urls_and_code(text)
    found: Counter[str] = Counter()
    for m in re.finditer(r"(?<![а-яёіїєґА-ЯЁІЇЄҐ])([а-яёіїєґА-ЯЁІЇЄҐ]+)(?![а-яёіїєґА-ЯЁІЇЄҐ])", cleaned):
        w = m.group(1).lower()
        if w == "с":
            end_pos = m.end()
            if end_pos < len(cleaned) and cleaned[end_pos] == ".":
                continue
            found["с"] += 1
        elif w in _UK_FORBIDDEN_RU_WORDS:
            found[w] += 1
    return found


def _count_sentence_terminators(text: str) -> int:
    cleaned = _strip_urls_and_code(text).strip()
    if not cleaned:
        return 0
    # Remove decimals, clocks, and known abbreviations so their periods don't inflate counts.
    tmp = re.sub(r"\d+[.,:]\d+", "0", cleaned)
    for abbr in sorted(_EN_SENT_ABBREVS, key=len, reverse=True):
        tmp = re.sub(rf"(?<!\w){re.escape(abbr)}", "abbr", tmp, flags=re.I)
    return len(re.findall(r"[.!?]+(?=\s|$|[”\"»)\]])", tmp))


def _mid_sentence_cap_words(text: str) -> set[str]:
    found: set[str] = set()
    cleaned = _strip_urls_and_code(text)
    for s in re.split(r"(?<=[.!?])\s+|\n+", cleaned.strip()):
        toks = re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ][A-Za-zА-Яа-яЁёІіЇїЄєҐґ'-]*", s)
        for tok in toks[1:]:
            if len(tok) >= 2 and tok[0].isupper():
                found.add(tok.lower())
    return found


def _punctuation_problem(
    original: str,
    rewritten: str,
    language: str,
) -> tuple[str | None, list[dict[str, str]]]:
    warnings: list[dict[str, str]] = []
    orig_c = _strip_urls_and_code(original).strip()
    rew_c = _strip_urls_and_code(rewritten).strip()
    if not orig_c or not rew_c:
        return None, warnings

    orig_words = len(orig_c.split())
    rew_words = len(rew_c.split())
    orig_ends = _count_sentence_terminators(orig_c)
    rew_ends = _count_sentence_terminators(rew_c)

    if orig_ends >= 2 and rew_ends == 0:
        return "пропали знаки конца предложения", warnings
    if orig_ends >= 3 and rew_ends <= max(1, int(orig_ends * 0.45)) and rew_words >= orig_words * 0.65:
        return f"потеряны границы предложений (было {orig_ends}, стало {rew_ends})", warnings

    # Check for dropped sentence boundaries: lowercase/digit followed by space + Capitalized word.
    orig_mid_caps = _mid_sentence_cap_words(orig_c)
    orig_all_caps = {
        m.group(0).lower()
        for m in re.finditer(r"\b[A-ZА-ЯЁІЇЄҐ][a-zа-яёіїєґ]{1,}\b", orig_c)
    }
    orig_sent_starts = {
        m.group(1).lower()
        for s in re.split(r"(?<=[.!?])\s+|\n+", orig_c)
        if (m := re.match(r"^\s*([A-ZА-ЯЁІЇЄҐ][a-zа-яёіїєґ]{1,})\b", s))
    }
    # Words that only appeared at sentence starts in orig (not mid-sentence proper nouns) are suspicious mid-sentence.
    for m in re.finditer(
        r"([a-zа-яёіїєґ0-9])[ \t]+([A-ZА-ЯЁІЇЄҐ][a-zа-яёіїєґ]{1,})",
        rew_c,
    ):
        left_start = max(0, m.start() - 12)
        left_ctx = rew_c[left_start : m.end(1)].rstrip()
        if left_ctx.endswith((".", "!", "?", ":", ";", "—", "–", "-", "\"", "«", "“", "(")):
            continue
        cap_word = m.group(2)
        low_cap = cap_word.lower()
        if cap_word == "I" or low_cap in _EN_WEEKDAYS or low_cap in _EN_MONTHS:
            continue
        if low_cap in orig_mid_caps:
            continue
        if low_cap in orig_sent_starts and low_cap not in orig_mid_caps and rew_ends < orig_ends:
            return f"пропала точка перед словом «{cap_word}»", warnings
        if low_cap not in orig_all_caps and rew_ends < orig_ends:
            return f"пропала граница предложения перед словом «{cap_word}»", warnings

    # Check comma loss (ignoring decimal/thousands commas between digits).
    orig_commas = len(re.findall(r"(?<!\d),|,(?!\d)", orig_c))
    rew_commas = len(re.findall(r"(?<!\d),|,(?!\d)", rew_c))
    if orig_commas >= 3 and rew_commas == 0:
        return f"пропали все запятые (было {orig_commas}, стало 0)", warnings
    if (orig_commas >= 2 and rew_commas == 0) or (orig_commas >= 4 and rew_commas < orig_commas * 0.4):
        warnings.append(
            {
                "original": orig_c[:200],
                "rewritten": rew_c[:200],
                "reason": f"заметная потеря запятых (было {orig_commas}, стало {rew_commas})",
            }
        )
    return None, warnings


_MERIDIEM_RE = re.compile(r"(?<!\d[:.])\b(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?=\b|[.,;:!?)]|\s|$)", re.I)

_CURRENCY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("USD", re.compile(r"\$|(?:\busd\b|\bdollars?\b|\bдоллар\w*|\bдолар\w*)", re.I)),
    ("EUR", re.compile(r"€|(?:\beur\b|\beuros?\b|\bевро\b|\bєвро\b)", re.I)),
    ("GBP", re.compile(r"£|(?:\bgbp\b|\bpounds?\b|\bфунт\w*)", re.I)),
    ("UAH", re.compile(r"₴|(?:\buah\b|\bгривн\w*|\bгрн\.?(?=\s|$|[.,;:!?]))", re.I)),
    ("RUB", re.compile(r"₽|(?:\brub\b|\brubles?\b|\broubles?\b|\bрубл\w*|\bруб\.?(?=\s|$|[.,;:!?]))", re.I)),
)

_UNIT_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("length", "meter", re.compile(r"\d\s*(?:m|meters?|metres?|метров|метра|метр|метрів|метри)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("length", "foot", re.compile(r"\d\s*(?:ft|foot|feet|футов|фута|фут|футів|фути)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("length", "km", re.compile(r"\d\s*(?:km|kilometers?|kilometres?|км|километров|километра|кілометрів|кілометра)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("length", "mile", re.compile(r"\d\s*(?:mi|miles?|миль|мили|миля|милі)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("mass", "kg", re.compile(r"\d\s*(?:kg|kilograms?|кг|килограмм\w*|кілограм\w*)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("mass", "lb", re.compile(r"\d\s*(?:lb|lbs|pounds?|фунтов|фунта|фунтів)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("time", "hour", re.compile(r"\d\s*(?:h|hr|hrs|hours?|часов|часа|час|годин|години|годину)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("time", "minute", re.compile(r"\d\s*(?:min|mins|minutes?|минут|минуты|минуту|хвилин|хвилини|хвилину)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("time", "day", re.compile(r"\d\s*(?:days?|дней|дня|день|днів|дні)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("time", "year", re.compile(r"\d\s*(?:years?|yrs?|лет|года|год|років|роки|рік)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("temp", "degree", re.compile(r"\d\s*(?:°|degrees?|градусов|градуса|градус|градусів|градуси)(?=\b|[.,;:!?]|\s|$)", re.I)),
    ("ratio", "percent", re.compile(r"\d\s*(?:%|percent\b|процент\w*|відсотк\w*)", re.I)),
)

_RATE_PERIOD_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("year", re.compile(r"\b(?:a|per|each|every)\s+year\b|\b(?:annually|yearly)\b|\b(?:в|за|на)\s+год\b|\bежегодно\b|\b(?:на|за)\s+рік\b|\bщороку\b", re.I)),
    ("month", re.compile(r"\b(?:a|per|each|every)\s+month\b|\bmonthly\b|\b(?:в|за|на)\s+месяц\b|\bежемесячно\b|\b(?:на|за)\s+місяць\b|\bщомісяця\b", re.I)),
    ("week", re.compile(r"\b(?:a|per|each|every)\s+week\b|\bweekly\b|\b(?:в|за|на)\s+неделю\b|\bеженедельно\b|\b(?:на|за)\s+тиждень\b|\bщотижня\b", re.I)),
    ("day", re.compile(r"\b(?:a|per|each|every)\s+day\b|\bdaily\b|\b(?:в|за|на)\s+день\b|\bежедневно\b|\b(?:на|за)\s+день\b|\bщодня\b", re.I)),
    ("hour", re.compile(r"\b(?:an|per|each|every)\s+hour\b|\bhourly\b|\b(?:в|за|на)\s+час\b|\bежечасно\b|\b(?:на|за)\s+годину\b|\bщогодини\b", re.I)),
)

_QUANTIFIER_BUCKETS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("partial", re.compile(r"\b(?:some|several|некоторые|некоторых|некоторым|некоторыми|деякі|деяких|деяким|деякими)\b", re.I)),
    ("majority", re.compile(r"\b(?:most|majority|большинство|большинству|большинстве|більшість|більшості)\b", re.I)),
    ("universal", re.compile(r"\b(?:all|every|everyone|everything|все|всех|всем|всеми|каждый|каждая|каждое|усі|всі|усіх|всіх|усім|всім|кожен|кожна|кожний|кожне)\b", re.I)),
)


def _extract_currencies(text: str) -> Counter[str]:
    cleaned = _strip_urls_and_code(text)
    out: Counter[str] = Counter()
    for code, rx in _CURRENCY_PATTERNS:
        cnt = len(rx.findall(cleaned))
        if cnt:
            out[code] += cnt
    return out


def _meridiem_to_24h(hour_s: str, min_s: str | None, mer_s: str) -> str:
    h = int(hour_s)
    m = int(min_s) if min_s is not None else 0
    is_pm = mer_s.lower().startswith("p")
    if is_pm and h < 12:
        h += 12
    elif (not is_pm) and h == 12:
        h = 0
    return f"{h:02d}:{m:02d}"


def _normalize_clock_tokens(text: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        return _meridiem_to_24h(m.group(1), m.group(2), m.group(3))

    return _MERIDIEM_RE.sub(_repl, text)


def _extract_meridiems(text: str) -> list[tuple[str, str]]:
    """Return list of (raw_match, canonical_24h) for all a.m./p.m. expressions."""
    cleaned = _strip_urls_and_code(text)
    out: list[tuple[str, str]] = []
    for m in _MERIDIEM_RE.finditer(cleaned):
        out.append((m.group(0), _meridiem_to_24h(m.group(1), m.group(2), m.group(3))))
    return out


def _extract_rate_periods(text: str) -> Counter[str]:
    cleaned = _strip_urls_and_code(text)
    out: Counter[str] = Counter()
    for bucket, rx in _RATE_PERIOD_PATTERNS:
        cnt = len(rx.findall(cleaned))
        if cnt:
            out[bucket] += cnt
    return out


def _extract_units(text: str) -> dict[str, Counter[str]]:
    cleaned = _strip_urls_and_code(text)
    by_dim: dict[str, Counter[str]] = {}
    for dim, unit, rx in _UNIT_PATTERNS:
        cnt = len(rx.findall(cleaned))
        if cnt:
            by_dim.setdefault(dim, Counter())[unit] += cnt
    return by_dim


def _extract_quantifiers(text: str) -> dict[str, int]:
    cleaned = _strip_urls_and_code(text)
    return {name: len(rx.findall(cleaned)) for name, rx in _QUANTIFIER_BUCKETS}


def _group_rew_sents_by_orig(orig_sents: list[str], rew_sents: list[str]) -> list[tuple[str, str]]:
    """Map every rewritten sentence to its best-matching original sentence, joining splits."""
    if not orig_sents or not rew_sents:
        return []
    if len(orig_sents) == len(rew_sents):
        return list(zip(orig_sents, rew_sents))
    orig_sets = [set(re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9]{3,}", o.lower())) for o in orig_sents]
    buckets: list[list[str]] = [[] for _ in orig_sents]
    for r in rew_sents:
        r_set = set(re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9]{3,}", r.lower()))
        best_i = 0
        best_sc = -1.0
        for i, o_set in enumerate(orig_sets):
            union = len(o_set | r_set)
            sc = (len(o_set & r_set) / union) if union else 0.0
            if sc > best_sc:
                best_sc = sc
                best_i = i
        buckets[best_i].append(r)
    return [(o, " ".join(b)) for o, b in zip(orig_sents, buckets) if b]


def _en_sentence_semantic_warnings(
    o_sent: str,
    r_sent: str,
    orig_all_nouns: set[str],
) -> list[dict[str, str]]:
    """General EN Tier-2 checks bound strictly to the aligned (orig, rew) sentence pair."""
    out: list[dict[str, str]] = []
    ol = o_sent.lower()
    rl = r_sent.lower()

    # 1. Temporal preposition fidelity (before / after / until / since).
    temp_equiv = {
        "before": r"\b(?:before|prior to|earlier than|ahead of)\b",
        "after": r"\b(?:after|following|once)\b",
        "until": r"\b(?:until|till|up to|through)\b",
        "since": r"\b(?:since|ever since|from)\b",
    }
    for kw, eq_rx in temp_equiv.items():
        if re.search(rf"\b{kw}\b", ol) and not re.search(eq_rx, rl):
            out.append({
                "original": o_sent,
                "rewritten": r_sent,
                "reason": f"изменилась временная связь ({kw})",
            })
            break

    # 2. Spatial exterior <-> interior shift.
    ext_rx = re.compile(r"\b(?:near|beside|outside|around|next to)\b")
    int_rx = re.compile(r"\b(?:in|inside|within)\b")
    if (ext_rx.search(ol) and not ext_rx.search(rl) and int_rx.search(rl) and not int_rx.search(ol)) or (
        int_rx.search(ol) and not int_rx.search(rl) and ext_rx.search(rl) and not ext_rx.search(ol)
    ):
        out.append({
            "original": o_sent,
            "rewritten": r_sent,
            "reason": "изменилась пространственная связь (near/outside ↔ in/inside)",
        })

    # 3. Generic light-verb weakening (specific past verb -> generic helped/did/made/got).
    gen_verbs = set(re.findall(r"\b(?:helped|help|did|do|does|made|make|got|get)\b", rl)) - set(
        re.findall(r"\b(?:helped|help|did|do|does|made|make|got|get)\b", ol)
    )
    if gen_verbs:
        stop_ed = {"allowed", "permitted", "required", "scheduled", "wanted", "needed", "called", "used", "based", "named", "owned", "asked", "tried", "moved"}
        orig_ed = {w for w in re.findall(r"\b[a-z]{5,}ed\b", ol) if w not in stop_ed}
        rew_words = set(re.findall(r"\b[a-z]{4,}\b", rl))
        lost_specific = [
            v for v in orig_ed
            if v not in rew_words and not any(rw[:4] == v[:4] for rw in rew_words)
        ]
        if lost_specific:
            out.append({
                "original": o_sent,
                "rewritten": r_sent,
                "reason": "глагол заменён на более общий (возможна потеря точного действия)",
            })

    # 4. Subject-noun cross-sentence substitution ('the gate closes' -> 'the garden will close').
    subj_rx = re.compile(r"\bthe\s+([a-z]{3,})\s+(?:will\s+)?([a-z]{3,})\b")
    skip_subj = {"first", "second", "third", "new", "old", "same", "next", "last", "other", "most", "some", "best", "main", "entire"}
    rew_subjs = [(m.group(1), m.group(2)) for m in subj_rx.finditer(rl) if m.group(1) not in skip_subj]
    for o_noun, o_verb in subj_rx.findall(ol):
        if o_noun in skip_subj or o_noun in {"are", "was", "were", "has", "have", "can", "may"}:
            continue
        if o_noun in re.findall(r"\b[a-z]{3,}\b", rl):
            continue
        o_vstem = o_verb[:4]
        for r_noun, r_verb in rew_subjs:
            if r_noun != o_noun and r_verb[:4] == o_vstem and r_noun in orig_all_nouns:
                out.append({
                    "original": o_sent,
                    "rewritten": r_sent,
                    "reason": f"подменено существительное-подлежащее ({o_noun} → {r_noun})",
                })
                break
        if out and "подменено существительное-подлежащее" in out[-1]["reason"]:
            break
    return out


def _audit_meaning(
    original: str,
    rewritten: str,
    language: str = "en",
) -> tuple[str | None, list[dict[str, str]]]:
    """
    Two-tier sentence-level meaning verifier across EN / RU / UK.
    Returns (hard_error_or_None, meaning_warnings).
    """
    warnings: list[dict[str, str]] = []
    punct_err, punct_warns = _punctuation_problem(original, rewritten, language)
    if punct_err:
        return punct_err, punct_warns
    orig_sents = _split_meaning_sentences(original)
    rew_sents = _split_meaning_sentences(rewritten)
    if not orig_sents or not rew_sents:
        warnings.extend(punct_warns)
        return None, warnings

    pairs, is_1to1 = _align_meaning_sentences(orig_sents, rew_sents)
    grouped_pairs = _group_rew_sents_by_orig(orig_sents, rew_sents)

    # Per-sentence comma loss bound to exact sentence (falls back to dropped-comma sentences when whole-text warns).
    sent_comma_warns: list[dict[str, str]] = []
    for o_s, r_s in grouped_pairs:
        oc_s = len(re.findall(r"(?<!\d),|,(?!\d)", _strip_urls_and_code(o_s)))
        rc_s = len(re.findall(r"(?<!\d),|,(?!\d)", _strip_urls_and_code(r_s)))
        if (oc_s >= 2 and rc_s == 0) or (oc_s >= 3 and rc_s <= oc_s - 2):
            sent_comma_warns.append({
                "original": o_s,
                "rewritten": r_s,
                "reason": f"потеря запятых в предложении (было {oc_s}, стало {rc_s})",
            })
    if not sent_comma_warns and punct_warns:
        for o_s, r_s in grouped_pairs:
            oc_s = len(re.findall(r"(?<!\d),|,(?!\d)", _strip_urls_and_code(o_s)))
            rc_s = len(re.findall(r"(?<!\d),|,(?!\d)", _strip_urls_and_code(r_s)))
            if oc_s >= 1 and rc_s < oc_s:
                sent_comma_warns.append({
                    "original": o_s,
                    "rewritten": r_s,
                    "reason": f"потеря запятых в предложении (было {oc_s}, стало {rc_s})",
                })
    if sent_comma_warns:
        warnings.extend(sent_comma_warns)
    else:
        warnings.extend(punct_warns)

    orig_low_all = original.lower()
    rew_low_all = rewritten.lower()

    # 1. Whole-chunk number multiset check (catches dropped & invented small/large numbers in ALL languages).
    orig_num_src = _normalize_clock_tokens(original)
    rew_num_src = _normalize_clock_tokens(rewritten)
    orig_nums_all = _filter_numbers_for_compare(_extract_ordered_numbers(orig_num_src, language), orig_low_all, rew_low_all)
    rew_nums_all = _filter_numbers_for_compare(_extract_ordered_numbers(rew_num_src, language), orig_low_all, rew_low_all)
    oc = Counter(orig_nums_all)
    rc = Counter(rew_nums_all)
    missing_nums = list((oc - rc).elements())
    extra_nums = list((rc - oc).elements())
    if missing_nums:
        return f"пропали числа: {', '.join(sorted(set(missing_nums))[:3])}", warnings
    if extra_nums:
        return f"появились лишние числа: {', '.join(sorted(set(extra_nums))[:3])}", warnings

    # 1b. Currency, a.m./p.m. meridiem, measurement units, rate periods, and quantifiers.
    orig_curr = _extract_currencies(original)
    rew_curr = _extract_currencies(rewritten)
    if orig_curr != rew_curr:
        if orig_curr and not rew_curr:
            return f"пропала валюта: {', '.join(sorted(orig_curr.keys()))}", warnings
        return (
            f"изменилась валюта: {', '.join(sorted(orig_curr.keys()) or ['—'])} -> "
            f"{', '.join(sorted(rew_curr.keys()) or ['—'])}",
            warnings,
        )

    orig_mers = _extract_meridiems(original)
    if orig_mers:
        rew_mers_24 = {c for _, c in _extract_meridiems(rewritten)}
        rew_plain_24 = {
            f"{int(h):02d}:{mm}"
            for h, mm in re.findall(r"\b(\d{1,2}):(\d{2})\b", _strip_urls_and_code(rewritten))
        }
        for raw_m, canon_24 in orig_mers:
            h24, mm24 = canon_24.split(":")
            short_24 = f"{int(h24):02d}"
            if canon_24 not in rew_mers_24 and canon_24 not in rew_plain_24:
                if not (mm24 == "00" and short_24 in rew_plain_24):
                    return f"пропало или изменилось время суток ({raw_m})", warnings

    orig_units = _extract_units(original)
    rew_units = _extract_units(rewritten)
    for dim, o_cnt in orig_units.items():
        r_cnt = rew_units.get(dim, Counter())
        if not r_cnt:
            warnings.append(
                {
                    "original": original[:200],
                    "rewritten": rewritten[:200],
                    "reason": f"пропала единица измерения ({', '.join(sorted(o_cnt.keys()))})",
                }
            )
        elif set(o_cnt.keys()) != set(r_cnt.keys()):
            return (
                f"изменилась единица измерения: {', '.join(sorted(o_cnt.keys()))} -> "
                f"{', '.join(sorted(r_cnt.keys()))}",
                warnings,
            )

    orig_rates = _extract_rate_periods(original)
    rew_rates = _extract_rate_periods(rewritten)
    if orig_rates and set(orig_rates.keys()) != set(rew_rates.keys()):
        warnings.append(
            {
                "original": original[:200],
                "rewritten": rewritten[:200],
                "reason": (
                    f"пропал или изменился период ({', '.join(sorted(orig_rates.keys()))} -> "
                    f"{', '.join(sorted(rew_rates.keys()) or ['—'])})"
                ),
            }
        )

    orig_q_b = _extract_quantifiers(original)
    rew_q_b = _extract_quantifiers(rewritten)
    o_non_univ = orig_q_b["partial"] + orig_q_b["majority"]
    r_non_univ = rew_q_b["partial"] + rew_q_b["majority"]
    if o_non_univ > 0 and rew_q_b["universal"] > orig_q_b["universal"]:
        return "изменился квантор (some/most -> all)", warnings
    if orig_q_b["universal"] > 0 and r_non_univ > o_non_univ and rew_q_b["universal"] < orig_q_b["universal"]:
        return "изменился квантор (all -> some/most)", warnings
    if o_non_univ > 0 and r_non_univ == 0:
        warnings.append(
            {
                "original": original[:200],
                "rewritten": rewritten[:200],
                "reason": "пропал квантор (some/most/некоторые/більшість)",
            }
        )

    # 2. Whole-chunk proper name stem check across Latin & Cyrillic scripts (with cross-text sentence-initial confirmation).
    all_rew_word_stems = {_name_stem(w) for w in re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ]{2,}", _strip_urls_and_code(rewritten))}
    all_orig_word_stems = {_name_stem(w) for w in re.findall(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ]{2,}", _strip_urls_and_code(original))}
    known_name_stems: set[str] = set()
    for s in orig_sents + rew_sents:
        _, s_singles = _extract_proper_entities(s)
        for st, _ in s_singles:
            known_name_stems.add(st)

    orig_name_map: dict[str, str] = {}
    rew_name_map: dict[str, str] = {}
    for s in orig_sents:
        _, singles = _extract_proper_entities(s, known_stems=known_name_stems)
        for st, surf in singles:
            orig_name_map.setdefault(st, surf)
    for s in rew_sents:
        _, singles = _extract_proper_entities(s, known_stems=known_name_stems)
        for st, surf in singles:
            rew_name_map.setdefault(st, surf)

    missing_names = [surf for st, surf in orig_name_map.items() if st not in rew_name_map and st not in all_rew_word_stems]
    invented_names = [surf for st, surf in rew_name_map.items() if st not in orig_name_map and st not in all_orig_word_stems]
    if missing_names:
        return f"пропали имена/названия: {', '.join(missing_names[:3])}", warnings
    if invented_names:
        return f"появились выдуманные имена/названия: {', '.join(invented_names[:3])}", warnings

    # 2b. Directed ranges across the whole text (catches 'from 40 to 90' -> 'from 90 to 40. ...' even when split).
    orig_ranges = _extract_directed_ranges(original)
    rew_ranges = _extract_directed_ranges(rewritten)
    if orig_ranges and rew_ranges:
        for a, b in orig_ranges:
            if (b, a) in rew_ranges and (a, b) not in rew_ranges:
                return f"изменился порядок чисел: {a}, {b} -> {b}, {a}", warnings

    # 2c. Whole-text negation count comparison (catches dropping 1 of 2 negations!) with exact sentence binding.
    o_neg_total = sum(_count_negation_groups(s, language) for s in orig_sents)
    r_neg_total = sum(_count_negation_groups(s, language) for s in rew_sents)
    emitted_neg_warn = False
    if o_neg_total != r_neg_total:
        if _is_synonymous_negation_swap(original, rewritten):
            bound_o, bound_r = orig_sents[0], rew_sents[0]
            for o_s, r_s in grouped_pairs:
                if _count_negation_groups(o_s, language) != _count_negation_groups(r_s, language) or _is_synonymous_negation_swap(o_s, r_s):
                    bound_o, bound_r = o_s, r_s
                    break
            warnings.append(
                {
                    "original": bound_o,
                    "rewritten": bound_r,
                    "reason": "возможна смена отрицания (синонимичная замена)",
                }
            )
            emitted_neg_warn = True
        elif o_neg_total > r_neg_total:
            return "потеряно отрицание", warnings
        else:
            return "появилось лишнее отрицание", warnings

    # 2d. Months (EN/RU/UK, with lowercase modal 'may' excluded).
    orig_months = _extract_months(original)
    rew_months = _extract_months(rewritten)
    if orig_months != rew_months:
        return "изменился месяц", warnings

    # 2e. Temporal before/after (до/после, до/після).
    o_bef, o_aft = _temporal_before_after_counts(original)
    r_bef, r_aft = _temporal_before_after_counts(rewritten)
    if (o_bef > r_bef and r_aft > o_aft) or (o_aft > r_aft and r_bef > o_bef):
        return "изменился порядок времени (before/after, до/после)", warnings

    # 2f. Opposite action/value pairs (when negation count stayed the same).
    if o_neg_total == r_neg_total:
        for pair_name, rx_a, rx_b in _OPPOSITE_CONCEPT_PAIRS:
            oa, ob = bool(rx_a.search(original)), bool(rx_b.search(original))
            ra, rb = bool(rx_a.search(rewritten)), bool(rx_b.search(rewritten))
            if (oa and not ob and rb and not ra) or (ob and not oa and ra and not rb):
                return f"противоположное действие/значение ({pair_name})", warnings

    # 3. Sentence-level checks: number order, role swap, negations, restrictions, qualifiers.
    if language == "en":
        orig_all_nouns = set(re.findall(r"\b[a-z]{3,}\b", orig_low_all))
        for o_s, r_s in grouped_pairs:
            warnings.extend(_en_sentence_semantic_warnings(o_s, r_s, orig_all_nouns))

    for o_sent, r_sent in pairs:
        if is_1to1:
            o_snums = _filter_numbers_for_compare(_extract_ordered_numbers(_normalize_clock_tokens(o_sent), language), orig_low_all, rew_low_all)
            r_snums = _filter_numbers_for_compare(_extract_ordered_numbers(_normalize_clock_tokens(r_sent), language), orig_low_all, rew_low_all)
            if len(o_snums) >= 2 and Counter(o_snums) == Counter(r_snums) and o_snums != r_snums:
                if len(_extract_units(o_sent)) < 2:
                    return f"изменился порядок чисел: {', '.join(o_snums[:3])} -> {', '.join(r_snums[:3])}", warnings

            o_ents, _ = _extract_proper_entities(o_sent, known_stems=known_name_stems)
            r_ents, _ = _extract_proper_entities(r_sent, known_stems=known_name_stems)
            o_keys = [k for k, _, _ in o_ents]
            r_keys = [k for k, _, _ in r_ents]
            all_prep = bool(o_ents) and all(hp for _, _, hp in o_ents) and all(hp for _, _, hp in r_ents)
            if not all_prep and len(set(o_keys)) >= 2 and Counter(o_keys) == Counter(r_keys) and o_keys != r_keys:
                warnings.append(
                    {
                        "original": o_sent,
                        "rewritten": r_sent,
                        "reason": "изменился порядок имён/участников (возможна перестановка ролей)",
                    }
                )

            o_neg = _count_negation_groups(o_sent, language)
            r_neg = _count_negation_groups(r_sent, language)
            if o_neg != r_neg and not emitted_neg_warn:
                if _is_synonymous_negation_swap(o_sent, r_sent):
                    warnings.append(
                        {
                            "original": o_sent,
                            "rewritten": r_sent,
                            "reason": "возможна смена отрицания (синонимичная замена)",
                        }
                    )
                elif o_neg > r_neg:
                    return "потеряно отрицание", warnings
                else:
                    return "появилось лишнее отрицание", warnings

            o_res = _restriction_present(o_sent, language)
            r_res = _restriction_present(r_sent, language)
            if o_res != r_res:
                if o_res:
                    return "потеряно ограничение (only/только/лише)", warnings
                return "появилось лишнее ограничение (only/только/лише)", warnings

            o_q = _qualifier_flags(o_sent, language)
            r_q = _qualifier_flags(r_sent, language)
            for qk, qlabel in (
                ("approx", "изменилось приближение (almost/почти/майже)"),
                ("lower", "изменилась нижняя граница (at least/не менее/щонайменше)"),
                ("upper", "изменилась верхняя граница (up to/не более/не більше)"),
                ("must", "изменилась обязательность (must/должен/повинен)"),
                ("may", "изменилась модальность возможности (may/может/може)"),
            ):
                if o_q[qk] != r_q[qk]:
                    warnings.append({"original": o_sent, "rewritten": r_sent, "reason": qlabel})
                    break

    if not is_1to1:
        o_res_all = any(_restriction_present(s, language) for s in orig_sents)
        r_res_all = any(_restriction_present(s, language) for s in rew_sents)
        if o_res_all != r_res_all:
            if o_res_all:
                return "потеряно ограничение (only/только/лише)", warnings
            return "появилось лишнее ограничение (only/только/лише)", warnings
        o_q_all = _qualifier_flags(original, language)
        r_q_all = _qualifier_flags(rewritten, language)
        for qk, qlabel in (
            ("approx", "изменилось приближение (almost/почти/майже)"),
            ("lower", "изменилась нижняя граница (at least/не менее/щонайменше)"),
            ("upper", "изменилась верхняя граница (up to/не более/не більше)"),
            ("must", "изменилась обязательность (must/должен/повинен)"),
            ("may", "изменилась модальность возможности (may/может/може)"),
        ):
            if o_q_all[qk] != r_q_all[qk]:
                warnings.append({"original": orig_sents[0], "rewritten": rew_sents[0], "reason": qlabel})
                break
        o_ents_all = [e for s in orig_sents for e in _extract_proper_entities(s, known_stems=known_name_stems)[0]]
        r_ents_all = [e for s in rew_sents for e in _extract_proper_entities(s, known_stems=known_name_stems)[0]]
        o_k_all = [k for k, _, _ in o_ents_all]
        r_k_all = [k for k, _, _ in r_ents_all]
        all_p = bool(o_ents_all) and all(hp for _, _, hp in o_ents_all) and all(hp for _, _, hp in r_ents_all)
        if not all_p and len(set(o_k_all)) >= 2 and Counter(o_k_all) == Counter(r_k_all) and o_k_all != r_k_all:
            warnings.append(
                {
                    "original": original[:200],
                    "rewritten": rewritten[:200],
                    "reason": "изменился порядок имён/участников (возможна перестановка ролей)",
                }
            )

    return None, warnings


def _fact_problem(original: str, rewritten: str) -> str | None:
    """Protect hard verifiable anchors (URLs, code, all digits >= 2, quotes, emojis)."""
    for name, rx in (("ссылка", _URL_RE), ("код", _CODE_RE)):
        if Counter(rx.findall(original)) != Counter(rx.findall(rewritten)):
            return f"изменилось: {name}"
    orig_nums = set(_NUM_RE.findall(_normalize_clock_tokens(original)))
    rew_nums = set(_NUM_RE.findall(_normalize_clock_tokens(rewritten)))
    rew_canon_nums = set(_extract_ordered_numbers(_normalize_clock_tokens(rewritten)))
    rew_low = rewritten.lower()
    missing_hard_nums = set()
    for n in orig_nums - rew_nums:
        n_norm = n.replace(",", ".") if not re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", n) else n.replace(",", "")
        if n_norm in rew_canon_nums:
            continue
        if n in _NUM_WORDS_2_12:
            if any(re.search(rf"\b{re.escape(w)}\b", rew_low) for w in _NUM_WORDS_2_12[n]):
                continue
        elif n == "1":
            continue
        clean_n = n.replace(",", "")
        if clean_n.isdigit() and clean_n.endswith("000") and f"{clean_n[:-3]}k" in rew_low:
            continue
        missing_hard_nums.add(n)
    if missing_hard_nums:
        return f"пропали числа: {', '.join(sorted(missing_hard_nums)[:3])}"
    def _norm_quotes(s: str) -> str:
        return (
            s.replace("\u2018", "'")
            .replace("\u2019", "'")
            .replace("\u201c", '"')
            .replace("\u201d", '"')
        )

    rew_norm_q = _norm_quotes(rewritten)
    for groups in _QUOTE_RE.findall(original):
        quote = next(g for g in groups if g)
        if len(quote) >= 6 and _norm_quotes(quote) not in rew_norm_q:
            return "изменилась цитата"
    if len(_ODD_RE.findall(rewritten)) > len(_ODD_RE.findall(original)):
        return "появились лишние символы/эмодзи"
    if len(_EMOJI_EMOTICON_RE.findall(rewritten)) > len(_EMOJI_EMOTICON_RE.findall(original)):
        return "появились лишние смайлики/эмодзи"
    return None


def _is_output_sane(original: str, rewritten: str, language: str) -> tuple[bool, str]:
    min_len = min(10, max(3, len(original.strip()) // 2))
    if not rewritten or len(rewritten.strip()) < min_len:
        return False, "пустой ответ"
    ratio = len(rewritten) / max(len(original), 1)
    min_ratio, max_ratio = (0.45, 2.30) if len(original) < 120 else (0.50, 1.85)
    if ratio < min_ratio:
        return False, f"слишком короткий ответ ({ratio:.2f}x)"
    if ratio > max_ratio:
        return False, f"слишком длинный ответ ({ratio:.2f}x)"
    if language == "uk":
        if _UK_CHARS_RE.search(original) and not _UK_CHARS_RE.search(rewritten):
            return False, "украинский скатился в русский"
        orig_ru_words = Counter(
            w.lower() for w in re.findall(r"[А-Яа-яЁёІіЇїЄєҐґ]+", original) if _RU_ONLY_CHARS_RE.search(w)
        )
        rew_ru_words = Counter(
            w.lower() for w in re.findall(r"[А-Яа-яЁёІіЇїЄєҐґ]+", rewritten) if _RU_ONLY_CHARS_RE.search(w)
        )
        if (rew_ru_words - orig_ru_words):
            return False, "в украинском тексте появились русские буквы (ы/э/ъ/ё)"
        extra_ru_lex = _find_uk_russian_words(rewritten) - _find_uk_russian_words(original)
        if extra_ru_lex:
            bad_words = ", ".join(sorted(extra_ru_lex.keys())[:4])
            return False, f"в украинском тексте появились русские слова: {bad_words}"
    if language in ("ru", "uk"):
        orig_lat = {w.lower() for w in _LATIN_WORD_RE.findall(original)}
        new_lat = {w.lower() for w in _LATIN_WORD_RE.findall(rewritten)} - orig_lat
        if new_lat:
            return False, f"в {language} текст попали лишние английские слова: {', '.join(sorted(new_lat)[:3])}"
        if _FIRST_PERSON_CYR_RE.search(rewritten) and not _FIRST_PERSON_CYR_RE.search(original):
            return False, "выдумка от первого лица"
    if _STUTTER_RE.search(rewritten):
        return False, "заикание/повтор слов"
    if _has_duplicate_sentences(rewritten):
        return False, "повтор одной и той же мысли"
    orig_stems = _content_stems(original)
    if len(orig_stems) >= 5:
        rew_stems = _content_stems(rewritten)
        overlap = len(orig_stems & rew_stems) / len(orig_stems)
        min_overlap = 0.35 if language == "en" else 0.45
        if overlap < min_overlap:
            return False, f"потерян исходный смысл (сходство={overlap:.2f})"
    if language == "en":
        orig_fp = bool(
            _FIRST_PERSON_EN_I_RE.search(original)
            or _FIRST_PERSON_EN_MY_RE.search(original)
        )
        rew_fp = bool(
            _FIRST_PERSON_EN_I_RE.search(rewritten)
            or _FIRST_PERSON_EN_MY_RE.search(rewritten)
        )
        if rew_fp and not orig_fp:
            return False, "выдумка от первого лица"
        if _FIRST_PERSON_EN_WE_RE.search(rewritten) and not _FIRST_PERSON_EN_WE_RE.search(original):
            return False, "выдумка от первого лица (we/our)"
        orig_props = _mid_sentence_proper_nouns(original)
        if len(orig_props) >= 2:
            rew_low_all = set(re.findall(r"\b[a-z][a-z0-9-]{2,}\b", rewritten.lower()))
            kept_ratio = len(orig_props & rew_low_all) / len(orig_props)
            if kept_ratio < 0.50:
                return False, "пропали ключевые термины/названия"
        if _SLANG_PROFANITY_RE.search(rewritten) and not _SLANG_PROFANITY_RE.search(original):
            return False, "появился сленг/разговорные сокращения/многоточия"
        if _STUFFY_EN_RE.search(rewritten) and not _STUFFY_EN_RE.search(original):
            return False, "появился тяжёлый канцелярит"
        if _FRAGMENT_START_RE.search(rewritten) and not _FRAGMENT_START_RE.search(original):
            return False, "появились рваные фразы-фрагменты"
        if "!" in rewritten and "!" not in original:
            return False, "появились лишние восклицательные знаки"
        if rewritten.count("?") > original.count("?"):
            return False, "появились лишние риторические вопросы"
        if "**" in rewritten and "**" not in original:
            return False, "появилась лишняя markdown-обёртка"
        if re.search(r":\s*,|\(Note:", rewritten, re.I):
            return False, "появились артефакты пунктуации или примечания"
        if len(re.findall(r"\.{2,}|…", rewritten)) > len(re.findall(r"\.{2,}|…", original)):
            return False, "появились артефакты пунктуации или примечания"
        orig_max_w = max((len(s.split()) for s in re.split(r"(?<=[.!?])\s+", original) if s.strip()), default=0)
        rew_max_w = max((len(s.split()) for s in re.split(r"(?<=[.!?])\s+", rewritten) if s.strip()), default=0)
        if rew_max_w > max(55, orig_max_w + 20):
            return False, f"появилось run-on предложение ({rew_max_w} слов)"
        orig_days = {w.lower() for w in re.findall(r"\b[A-Za-z]+\b", original)} & _EN_WEEKDAYS
        rew_days = {w.lower() for w in re.findall(r"\b[A-Za-z]+\b", rewritten)} & _EN_WEEKDAYS
        if rew_days - orig_days:
            return False, f"выдуманный день недели: {', '.join(sorted(rew_days - orig_days))}"
        clock_rx = re.compile(r"(?<!\d[:.])\b\d{1,2}(?:[:.]\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)\b", re.I)

        def _norm_clock_cmp(s: str) -> str:
            t = re.sub(r"(\d)\.(\d{2})", r"\1:\2", s.lower())
            return re.sub(r"[\s.]", "", t)

        orig_times = {_norm_clock_cmp(t) for t in clock_rx.findall(original)}
        rew_times = {_norm_clock_cmp(t) for t in clock_rx.findall(rewritten)}
        if rew_times - orig_times:
            return False, f"выдуманное время: {', '.join(sorted(rew_times - orig_times)[:3])}"
        if re.search(r"(?<![A-Za-z'])i(?![A-Za-z'])", rewritten) and not re.search(
            r"(?<![A-Za-z'])i(?![A-Za-z'])", original
        ):
            return False, "сломан регистр местоимения I"
        if re.search(r"\betc\.", rewritten, re.I) and not re.search(r"\betc\.", original, re.I):
            return False, "появилось сокращение etc."
        if "(" in rewritten and "(" not in original:
            return False, "появились лишние вставки в скобках"
        if re.search(r"\b50\s+of\b", rewritten, re.I) and not re.search(r"\b50\s+of\b", original, re.I):
            return False, "потерян знак % после 50"
    if language == "en" and _split_prose_list(original) is not None:
        orig_bullets_en = _split_prose_list(original) or []
        if len(orig_bullets_en) >= 2:
            rew_bullets_en = _split_prose_list(rewritten) or []
            if len(rew_bullets_en) != len(orig_bullets_en):
                return False, "потеряна структура списка"
    if language in ("ru", "uk"):
        orig_bullets = [ln for ln in original.splitlines() if _LIST_ITEM_RE.match(ln)]
        if len(orig_bullets) >= 2:
            rew_bullets = [ln for ln in rewritten.splitlines() if _LIST_ITEM_RE.match(ln)]
            if len(rew_bullets) != len(orig_bullets):
                return False, "потеряна структура списка"
    problem = _fact_problem(original, rewritten)
    if problem:
        return False, problem
    meaning_err, _ = _audit_meaning(original, rewritten, language)
    if meaning_err:
        return False, meaning_err
    return True, "ok"


def _structural_deparaphrase_en(
    client: httpx.Client,
    chunk: str,
    *,
    model: str = "dolphin3:8b",
    seed: int = 42,
) -> str:
    """
    Stage-0 structural de-paraphrase using local uncensored dolphin3:8b to break 1-to-1 AI essay
    symmetry (crushing GPTZero 5.0b 'Possible AI Paraphrasing' & RADAR) before HIP waves.
    Falls back cleanly to original `chunk` if sanity/fact guards reject the output.
    """
    prompt = (
        "Rewrite the passage below like a practical human editor restructuring the sentences for clarity "
        "and natural rhythm. Break rigid AI symmetry by mixing shorter direct sentences (6-12 words) "
        "with longer explanatory ones (20-28 words), and reorder clauses where it reads more naturally. "
        "Strict rules:\n"
        "- Preserve paragraph breaks.\n"
        "- Keep EVERY concrete fact, number, unit, time, day, URL, quote, and inline code EXACT.\n"
        "- Do NOT invent new numbers, weekdays, examples, or personal opinions (no 'I/my/we/our' unless present).\n"
        "- Do NOT add slang, ellipses (...), exclamation marks, rhetorical questions, parentheses, or markdown bold.\n"
        "- Do NOT use AI clichés (delve, leverage, seamless, pivotal, foster, furthermore, moreover, additionally).\n"
        "- Output ONLY the rewritten passage with no preamble or notes.\n\n"
        f"{chunk.strip()}"
    )
    try:
        raw = _ollama_chat(
            client,
            model=model,
            messages=[{"role": "user", "content": prompt}],
            options={
                "temperature": 0.85,
                "top_p": 0.92,
                "repeat_penalty": 1.06,
                "num_ctx": 2048,
                "num_predict": 1024,
                "seed": seed,
            },
        )
    except Exception as exc:
        log.warning("Stage-0 structural de-paraphrase skipped (%s)", exc)
        return chunk
    cleaned = _preserve_terminal_punct(
        chunk,
        _fix_sentence_caps_en(
            _restore_code_marks(chunk, _clean_invisible(raw, normalize_en_quotes=True))
        ),
    )
    if not cleaned or cleaned.strip().lower() == chunk.strip().lower():
        return chunk
    ok, reason = _is_output_sane(chunk, cleaned, "en")
    if not ok:
        log.warning("Stage-0 structural de-paraphrase rejected (%s); using original.", reason)
        return chunk
    log.info("Stage-0 structural de-paraphrase accepted via %s (seed=%d)", model, seed)
    return cleaned


def _en_candidate_key(analysis: dict) -> tuple[int, int, int, int]:
    """Rank EN candidates by the 6 empirically calibrated GPTZero/ZeroGPT predictors (MAGE/FDG diagnostic-only)."""
    rm = analysis.get("raid_mage_ai_pct")
    sa = analysis.get("superannotate_ai_pct")
    mb = analysis.get("modernbert_ai_pct")
    rad = analysis.get("radar_paraphrase_pct")
    rob = analysis.get("roberta_ai_pct")
    desk = analysis.get("desklib_ai_pct")
    score = analysis["score_pct"]
    vals = [x for x in (desk, rm, sa, rob, mb, rad) if x is not None]
    total = sum(vals)
    return (max(vals) if vals else score, total, rad or 0, score)


def _is_short_en(text: str) -> bool:
    """Short/isolated EN chunks (<80 words or <480 chars) trigger strong false-positive bias on Desklib DeBERTa."""
    return len(text.split()) < 80 or len(text) < 480


def _en_is_all_green(
    analysis: dict,
    *,
    short_en: bool = False,
    cfg: dict | None = None,
    require_radar: bool = False,
) -> bool:
    if not isinstance(analysis, dict) or not analysis:
        return False
    missing = _missing_required_detectors(
        analysis,
        "en",
        short_en=short_en,
        cfg=cfg,
        require_paraphrase=require_radar,
    )
    if missing:
        return False
    p = cfg or {}
    rm = analysis.get("raid_mage_ai_pct")
    rob = analysis.get("roberta_ai_pct")
    desk = analysis.get("desklib_ai_pct")
    sa = analysis.get("superannotate_ai_pct")
    mb = analysis.get("modernbert_ai_pct")
    radar = analysis.get("radar_paraphrase_pct")
    t_sa = int(p.get("target_superannotate_pct", 20))
    if short_en:
        # Short EN gate: Desklib is intentionally skipped (<80w bias). Require RAID+MAGE <= 20%, RoBERTa <= 25%, SuperAnnotate <= 20%.
        return bool(rm <= 20 and rob <= 25 and sa <= t_sa)
    # Empirical GPTZero 5.0b + ZeroGPT gate (MAGE Longformer & Fast-DetectGPT are diagnostic-only:
    # MAGE false-positived GPTZERO_HUMAN_89 at 100%, Fast-DetectGPT false-positived Orwell at 87%).
    t_desk = int(p.get("target_desklib_pct", EN_TARGET_DESKLIB))
    t_rm = int(p.get("target_raid_mage_pct", 15))
    t_rob = int(p.get("target_roberta_pct", 25))
    t_mb = int(p.get("target_modernbert_pct", 25))
    t_rad = int(p.get("target_radar_pct", 20))
    if not (desk <= t_desk and rm <= t_rm and rob <= t_rob and sa <= t_sa and mb <= t_mb):
        return False
    if radar is not None and radar > t_rad:
        return False
    return True


def _tournament_polish_paragraph(
    client: httpx.Client,
    orig_para: str,
    current_para: str,
    language: Literal["en", "ru", "uk"],
    candidates: int = 4,
) -> tuple[str, dict, int]:
    """
    Zero-cost local Best-of-N tournament for a single paragraph.
    Evaluates current_para plus up to `candidates` fresh rewrites (varied temp & seed)
    using the full neural ensemble + stylometrics, returning the lowest-risk fact-valid winner.
    """
    best_text = current_para
    best_eval = _analyze_ai_score(current_para, language)
    best_score = best_eval["score_pct"]
    _, init_mw = _audit_meaning(orig_para, current_para, language)
    init_base_k = _en_candidate_key(best_eval) if language == "en" else (best_score, best_score, best_score)
    best_key = (0 if not init_mw else 1, *init_base_k)
    runs = 0

    if not init_mw and ((language == "en" and _en_is_all_green(best_eval)) or (language != "en" and best_score <= TARGET_AI_PCT)):
        return best_text, best_eval, runs

    temp_schedule = [(1.02, 101), (1.06, 202), (0.98, 303), (1.09, 404)]
    multi_temps_uk = [0.58, 0.63, 0.68, 0.72]
    multi_temps_ru = [0.60, 0.65, 0.70, 0.75]
    for idx in range(min(candidates, len(temp_schedule))):
        runs += 1
        temp, seed = temp_schedule[idx]
        if language == "en":
            cand = _rewrite_en_hip(
                client,
                orig_para if idx < 2 else current_para,
                temperature=temp,
                top_p=0.95,
                seed=seed,
            )
        else:
            uk_guard = (
                " Strictly keep Ukrainian language (never switch to Russian)."
                if language == "uk"
                else ""
            )
            mt = multi_temps_uk[idx] if language == "uk" else multi_temps_ru[idx]
            cand = _rewrite_multi_wiltodelta(
                client,
                orig_para,
                temperature=mt,
                top_p=0.91,
                seed=seed + len(orig_para) % 37,
                extra_hint=(
                    "Use natural varied rhythm while strictly preserving exact meaning and terms." + uk_guard
                ),
            )
        cand = _restore_currency_marks(
            orig_para,
            _restore_code_marks(
                orig_para, _clean_invisible(cand, normalize_en_quotes=(language == "en"))
            ),
        )
        if cand.strip().lower() == orig_para.strip().lower():
            continue
        ok, _ = _is_output_sane(orig_para, cand, language)
        if not ok:
            continue
        ev = _analyze_ai_score(cand, language)
        _, cand_mw = _audit_meaning(orig_para, cand, language)
        base_k = _en_candidate_key(ev) if language == "en" else (ev["score_pct"], ev["score_pct"], ev["score_pct"])
        ev_key = (0 if not cand_mw else 1, *base_k)
        if ev_key < best_key:
            best_text = cand
            best_eval = ev
            best_score = ev["score_pct"]
            best_key = ev_key
            log.info(
                "Paragraph tournament #%d improved score -> %d%% (key=%s RoBERTa=%s Desklib=%s)",
                runs,
                best_score,
                best_key,
                ev.get("roberta_ai_pct"),
                ev.get("desklib_ai_pct"),
            )
        if (language == "en" and _en_is_all_green(best_eval)) or (language != "en" and best_score <= TARGET_AI_PCT):
            break

    return best_text, best_eval, runs


def _generate_hip_trajectory(
    client: httpx.Client,
    orig_chunk: str,
    *,
    temp: float,
    seed_base: int,
    target_accepted: int = HIP_EN_ROUNDS,
    max_attempts: int = 10,
    bonus_target: int = 1,
    progress_cb: Callable[[float, float, str], None] | None = None,
    label: str = "",
    prog_cur: float = 1.0,
    prog_total: float = 15.0,
    cancel_event: threading.Event | None = None,
    deadline: float | None = None,
) -> tuple[str | None, int, int, str]:
    """Run one hot sequential CMU HIP trajectory with zero detector reloads inside."""
    current = orig_chunk
    accepted_rounds = 0
    attempt = 0
    last_reason = ""

    while True:
        if cancel_event is not None and cancel_event.is_set():
            return (current if accepted_rounds > 0 else None), accepted_rounds, attempt, "CANCELLED"
        if deadline is not None and time.monotonic() >= deadline:
            return (current if accepted_rounds > 0 else None), accepted_rounds, attempt, "достигнут лимит времени"
        rhythm_now, _, _, _, _ = _en_rhythm_ok(current, accepted_rounds, target_accepted)
        if rhythm_now:
            break
        if accepted_rounds >= target_accepted + bonus_target:
            break
        if attempt >= max_attempts:
            break

        attempt += 1
        if progress_cb is not None:
            progress_cb(
                prog_cur,
                prog_total,
                f"{label} round {accepted_rounds + 1}/{target_accepted}" if label else f"round {accepted_rounds + 1}/{target_accepted}",
            )
        seed = seed_base + attempt * 137 + accepted_rounds * 29 + (len(orig_chunk) % 53)
        cand = _rewrite_en_hip(
            client,
            current,
            temperature=temp,
            top_p=0.95,
            seed=seed,
        )
        cand = _preserve_terminal_punct(
            orig_chunk,
            _fix_sentence_caps_en(
                _restore_currency_marks(
                    orig_chunk,
                    _restore_code_marks(
                        orig_chunk, _clean_invisible(cand, normalize_en_quotes=True)
                    ),
                )
            ),
        )
        if cand.strip().lower() == current.strip().lower():
            last_reason = "модель вернула текст без изменений"
            log.warning("%s attempt %d unchanged echo; retrying.", label or "HIP", attempt)
            continue
        ok, reason = _is_output_sane(orig_chunk, cand, "en")
        if ok:
            current = cand
            accepted_rounds += 1
            log.info(
                "%s attempt %d accepted (temp=%.2f accepted=%d/%d)",
                label or "HIP", attempt, temp, accepted_rounds, target_accepted,
            )
        else:
            last_reason = reason
            log.warning("%s attempt %d failed sanity (%s)", label or "HIP", attempt, reason)

    if accepted_rounds == 0:
        return None, 0, attempt, last_reason or "не прошёл проверку"
    return current, accepted_rounds, attempt, last_reason


def _repair_failed_sentences_en(
    client: httpx.Client,
    orig_text: str,
    cur_text: str,
    cur_ev: dict,
    *,
    cfg: dict | None = None,
    seed_base: int = 0,
    deadline: float | None = None,
    cancel_event: threading.Event | None = None,
    short_en: bool = False,
) -> tuple[str, dict, int]:
    """
    Rewrite ONLY failing EN sentences (meaning warnings or yellow/red detector flags),
    anchoring each rewrite strictly from the corresponding ORIGINAL sentence while keeping
    passing sentences byte-for-byte intact.
    """
    p = cfg or app_config.DEFAULT_PROFILE
    orig_sents, _ = _split_sentences_with_seps(orig_text)
    cur_sents, cur_seps = _split_sentences_with_seps(cur_text)
    if not orig_sents or not cur_sents:
        return cur_text, cur_ev, 0

    m_err, m_warns = _audit_meaning(orig_text, cur_text, "en")
    cur_warn_cnt = (1 if m_err else 0) + len(m_warns)
    sent_audit = _build_sentence_audit(cur_text, "en", cur_ev, p, score_loaded_neural=False)

    # Identify failing sentence indices in cur_sents + reason kind.
    meaning_fail_idxs: set[int] = set()
    det_fail_idxs: set[int] = set()
    for w in m_warns:
        w_rew = (w.get("rewritten") or "").strip().lower()
        w_orig = (w.get("original") or "").strip().lower()
        matched = False
        for i, cs in enumerate(cur_sents):
            cs_l = cs.strip().lower()
            if cs_l and (cs_l in w_rew or w_rew in cs_l):
                meaning_fail_idxs.add(i)
                matched = True
        if not matched and w_orig:
            w_toks = set(re.findall(r"[a-z0-9]{3,}", w_orig))
            best_i = max(
                range(len(cur_sents)),
                key=lambda idx: len(w_toks & set(re.findall(r"[a-z0-9]{3,}", cur_sents[idx].lower()))),
            )
            meaning_fail_idxs.add(best_i)
    for sa in sent_audit:
        if sa.get("grade") in ("yellow", "red"):
            idx = int(sa.get("index", 1)) - 1
            if 0 <= idx < len(cur_sents):
                det_fail_idxs.add(idx)

    fail_idxs = sorted(meaning_fail_idxs | det_fail_idxs)
    if not fail_idxs:
        return cur_text, cur_ev, 0

    # Map each failing cur_sent back to its ORIGINAL sentence.
    def _orig_for(c_idx: int) -> str:
        if len(orig_sents) == len(cur_sents):
            return orig_sents[c_idx]
        c_toks = set(re.findall(r"[a-z0-9]{3,}", cur_sents[c_idx].lower()))
        best_o = orig_sents[0]
        best_sc = -1.0
        for os_txt in orig_sents:
            o_toks = set(re.findall(r"[a-z0-9]{3,}", os_txt.lower()))
            union = len(c_toks | o_toks)
            sc = (len(c_toks & o_toks) / union) if union else 0.0
            if sc > best_sc:
                best_sc = sc
                best_o = os_txt
        return best_o

    def _join_cur(sents: list[str]) -> str:
        parts: list[str] = []
        for idx, s in enumerate(sents):
            parts.append(s)
            if idx < len(cur_seps):
                parts.append(cur_seps[idx])
        return "".join(parts)

    _release_neural_detectors()
    temps = [0.85, 0.92, 0.98]
    alts_by_idx: dict[int, list[str]] = {}
    calls = 0
    try:
        for idx in fail_idxs:
            if cancel_event is not None and cancel_event.is_set():
                break
            if deadline is not None and time.monotonic() >= deadline:
                break
            src = _orig_for(idx)
            alts: list[str] = []
            seen: set[str] = set()
            for t_i, temp in enumerate(temps):
                if cancel_event is not None and cancel_event.is_set():
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    break
                calls += 1
                rew = _rewrite_en_hip(
                    client,
                    src,
                    temperature=temp,
                    top_p=0.95,
                    seed=seed_base + idx * 197 + t_i * 41,
                )
                rew = _preserve_terminal_punct(
                    src,
                    _fix_sentence_caps_en(
                        _restore_currency_marks(
                            src,
                            _restore_code_marks(src, _clean_invisible(rew, normalize_en_quotes=True)),
                        )
                    ),
                ).strip()
                if not rew or rew.lower() in seen:
                    continue
                ok_s, _ = _is_output_sane(src, rew, "en")
                if not ok_s:
                    continue
                s_err, s_warns = _audit_meaning(src, rew, "en")
                if s_err or s_warns:
                    continue
                seen.add(rew.lower())
                alts.append(rew)
            # Last-resort clean fallback to original sentence ONLY for meaning-warning fixes.
            if idx in meaning_fail_idxs and idx not in det_fail_idxs and src.strip().lower() not in seen:
                alts.append(src.strip())
            if alts:
                alts_by_idx[idx] = alts
    finally:
        _unload_model(client, MODEL_EN)
        _unload_all_ollama_models(client)

    if not alts_by_idx:
        return cur_text, cur_ev, calls

    cur_green = _en_is_all_green(cur_ev, short_en=short_en, cfg=p)
    best_text = cur_text
    best_ev = cur_ev
    best_rank = (cur_warn_cnt, 0 if cur_green else 1, int(cur_ev.get("score_pct", 100)))

    # Build a small set of candidate documents changing only failing indices.
    trial_docs: list[str] = []
    # 1) All failing indices replaced with their first candidate.
    all_first = list(cur_sents)
    for idx, alts in alts_by_idx.items():
        all_first[idx] = alts[0]
    trial_docs.append(_join_cur(all_first))
    # 2) Individual alternatives per failing index (on top of all_first).
    for idx, alts in alts_by_idx.items():
        for alt in alts[1:3]:
            cand_s = list(all_first)
            cand_s[idx] = alt
            trial_docs.append(_join_cur(cand_s))

    seen_docs: set[str] = {cur_text.strip()}
    for trial in trial_docs:
        if trial.strip() in seen_docs:
            continue
        seen_docs.add(trial.strip())
        t_err, t_warns = _audit_meaning(orig_text, trial, "en")
        t_warn_cnt = (1 if t_err else 0) + len(t_warns)
        if t_warn_cnt > cur_warn_cnt:
            continue
        t_ev = _analyze_ai_score(
            trial,
            "en",
            use_neural=True,
            calibrated_en_only=(short_en or not bool(p.get("strict_paraphrase_gate", True))),
            skip_desklib=short_en,
        )
        t_green = _en_is_all_green(t_ev, short_en=short_en, cfg=p)
        t_rank = (t_warn_cnt, 0 if t_green else 1, int(t_ev.get("score_pct", 100)))
        if t_rank < best_rank:
            best_text = trial
            best_ev = t_ev
            best_rank = t_rank
            log.info(
                "Sentence-level EN repair improved warn=%d green=%s score=%d%% (calls=%d)",
                t_warn_cnt, t_green, t_ev.get("score_pct", 0), calls,
            )
            if t_warn_cnt == 0 and t_green:
                break
    return best_text, best_ev, calls


def _surgical_radar_repair_en(
    client: httpx.Client,
    orig_chunk: str,
    candidate: str,
    ev: dict,
    *,
    cfg: dict | None = None,
    seed_base: int = 900000,
) -> tuple[str, dict]:
    """
    Surgical sentence-level RADAR repair:
    When a candidate passes all 5 fast calibrated detectors (Desklib, RAID+MAGE, SuperAnnotate,
    RoBERTa, ModernBERT-8K) and fails ONLY RADAR > target_radar_pct, score every sentence with
    already-loaded RADAR (~0.3s), rewrite only the top 1-2 flagged sentences with HIP (up to 3
    quick tries each), and accept the repair if RADAR drops while all 5 fast gates stay green.
    """
    t_rad = int((cfg or {}).get("target_radar_pct", 20))
    sents, seps = _split_sentences_with_seps(candidate.strip())
    if len([s for s in sents if s.strip()]) < 2:
        return candidate, ev

    scored: list[tuple[int, int, str]] = []
    for i, s in enumerate(sents):
        if len(s.strip()) < 20:
            continue
        r = _radar_paraphrase_score_en(s)
        if r is not None and r >= 30:
            scored.append((r, i, s))
    if not scored:
        return candidate, ev

    scored.sort(key=lambda x: x[0], reverse=True)
    targets = scored[:2]
    log.info(
        "Surgical RADAR repair targeting %d sentence(s): %s",
        len(targets),
        [(idx + 1, sc) for sc, idx, _ in targets],
    )

    best_text = candidate
    best_ev = ev
    best_rad = int(ev.get("radar_paraphrase_pct") or 100)

    # Free detector caches while loading Ollama for quick single-sentence rewrites.
    _release_neural_detectors()
    replacements: dict[int, list[str]] = {}
    temps = (1.00, 1.05, 1.09)
    try:
        for r_score, idx, sent in targets:
            alts: list[str] = []
            for t_i, temp in enumerate(temps):
                rew = _rewrite_en_hip(
                    client,
                    sent,
                    temperature=temp,
                    top_p=0.95,
                    seed=seed_base + idx * 101 + t_i * 37,
                )
                rew = _preserve_terminal_punct(
                    sent,
                    _fix_sentence_caps_en(
                        _restore_currency_marks(
                            sent,
                            _restore_code_marks(sent, _clean_invisible(rew, normalize_en_quotes=True)),
                        )
                    ),
                )
                if rew and rew.strip().lower() != sent.strip().lower():
                    ok_s, _ = _is_output_sane(sent, rew, "en")
                    if ok_s:
                        alts.append(rew.strip())
            if alts:
                replacements[idx] = alts
    finally:
        _unload_model(client, MODEL_EN)
        _unload_all_ollama_models(client)

    if not replacements:
        return best_text, best_ev

    # Try replacing individual flagged sentences and combinations while preserving exact separators/paragraphs.
    expected_paras = _paragraph_count(orig_chunk)
    trial_texts: list[str] = []
    for idx, alts in replacements.items():
        for alt in alts:
            arr = list(sents)
            arr[idx] = alt
            trial_texts.append("".join(arr[i] + seps[i] for i in range(len(arr))))
    if len(replacements) == 2:
        (i1, a1), (i2, a2) = list(replacements.items())
        for alt1 in a1[:2]:
            for alt2 in a2[:2]:
                arr = list(sents)
                arr[i1] = alt1
                arr[i2] = alt2
                trial_texts.append("".join(arr[i] + seps[i] for i in range(len(arr))))

    for trial in trial_texts:
        if expected_paras > 0 and _paragraph_count(trial) != expected_paras:
            continue
        ok_full, _ = _is_output_sane(orig_chunk, trial, "en")
        if not ok_full:
            continue
        t_ev = _analyze_ai_score(trial, "en", use_neural=True, calibrated_en_only=True, skip_desklib=False)
        if not _en_is_all_green(t_ev, short_en=False, cfg=cfg):
            continue
        t_rad_score = _radar_paraphrase_score_en(trial)
        if t_rad_score is None:
            continue
        t_ev["radar_paraphrase_pct"] = t_rad_score
        t_ev["neural_ai_pct"] = max(t_ev.get("neural_ai_pct") or 0, t_rad_score)
        t_ev["score_pct"] = int(round(0.80 * t_ev["neural_ai_pct"] + 0.20 * t_ev["heuristic_ai_pct"]))
        if t_rad_score < best_rad:
            best_rad = t_rad_score
            best_text = trial
            best_ev = t_ev
            log.info("Surgical RADAR repair improved RADAR -> %d%% (target <= %d%%)", best_rad, t_rad)
            if best_rad <= t_rad:
                break
    return best_text, best_ev


def _run_en_batched_waves(
    client: httpx.Client,
    chunks: list[tuple[bool, str]],
    progress_cb: Callable[[float, float, str], None] | None = None,
    *,
    wave_size: int | None = None,
    max_waves: int | None = None,
    target_rounds: int | None = None,
    cancel_event: threading.Event | None = None,
    cfg: dict | None = None,
    seed_offset: int = 0,
    installed_models: set[str] | None = None,
    deadline: float | None = None,
) -> tuple[str, int, list[dict[str, str]], dict]:
    """
    Batched hot-Ollama wave engine for English:
    - Keeps hip-llama3-8b hot continuously across ALL pending units x trajectories in a wave.
    - Unloads Ollama ONCE per wave, then loads the 5 fast calibrated EN detectors (Desklib, RAID+MAGE,
      RoBERTa, MAGE Longformer, ModernBERT-8K) to audit all candidates; immediately runs RADAR-Vicuna-7B
      on candidates passing those 5 gates before allowing early wave exit.
    - Uses `seed_offset` so auto-repair rounds always explore fresh trajectories.
    """
    eff_wave_size = HIP_WAVE_SIZE if wave_size is None else max(1, wave_size)
    eff_max_waves = HIP_MAX_WAVES if max_waves is None else max(1, max_waves)
    eff_rounds = HIP_EN_ROUNDS if target_rounds is None else max(3, target_rounds)
    strict_gate = bool((cfg or app_config.DEFAULT_PROFILE).get("strict_paraphrase_gate", True))
    wave_temps = [
        [0.98, 1.04],
        [0.95, 1.08],
        [0.92, 1.06],
        [1.00, 1.10],
        [0.94, 1.05],
        [0.97, 1.09],
    ]

    # Build ordered output slots + mutable rewrite unit descriptors (preserving split-paragraph continuations).
    slots: list[dict] = []
    units: list[dict] = []
    for entry in chunks:
        if len(entry) == 3:
            should_rewrite, chunk, is_cont = entry
        else:
            should_rewrite, chunk = entry
            is_cont = False
        if not should_rewrite:
            slots.append({"kind": "fixed", "text": chunk, "continuation": is_cont})
            continue
        list_items = _split_prose_list(chunk)
        if list_items is not None:
            item_refs: list[dict] = []
            for prefix, body in list_items:
                if len(body.split()) < 6 or re.fullmatch(r"https?://\S+", body):
                    item_refs.append({"prefix": prefix, "fixed": body, "unit": None})
                else:
                    u = {
                        "orig": body,
                        "is_list_item": True,
                        "short_en": _is_short_en(body),
                        "done": False,
                        "best_text": None,
                        "best_accepted": 0,
                        "best_rank": (9, 9, 9, 9, 999, 999, 999, 999, 999.0, 999.0, 999),
                        "best_eval": None,
                        "last_reason": "",
                    }
                    units.append(u)
                    item_refs.append({"prefix": prefix, "fixed": None, "unit": u})
            slots.append({"kind": "list", "items": item_refs, "continuation": is_cont})
        else:
            u = {
                "orig": chunk,
                "is_list_item": False,
                "short_en": _is_short_en(chunk),
                "done": False,
                "best_text": None,
                "best_accepted": 0,
                "best_rank": (9, 9, 9, 9, 999, 999, 999, 999, 999.0, 999.0, 999),
                "best_eval": None,
                "last_reason": "",
            }
            units.append(u)
            slots.append({"kind": "unit", "unit": u, "continuation": is_cont})

    def _assemble_slots() -> tuple[str, list[dict[str, str]]]:
        out_blocks: list[str] = []
        cont_flags: list[bool] = []
        kept_local: list[dict[str, str]] = []
        for slot in slots:
            is_cont = bool(slot.get("continuation", False))
            if slot["kind"] == "fixed":
                out_blocks.append(slot["text"])
                cont_flags.append(is_cont)
            elif slot["kind"] == "list":
                lines: list[str] = []
                for item in slot["items"]:
                    if item["unit"] is None:
                        lines.append(f"{item['prefix']}{item['fixed']}")
                    else:
                        u_item = item["unit"]
                        chosen = u_item["best_text"] if u_item["best_text"] is not None else u_item["orig"]
                        if u_item["best_text"] is None:
                            kept_local.append({
                                "starts": u_item["orig"][:60],
                                "reason": u_item["last_reason"] or "не прошёл проверку",
                            })
                        lines.append(f"{item['prefix']}{chosen.replace(chr(10), ' ').strip()}")
                out_blocks.append("\n".join(lines))
                cont_flags.append(is_cont)
            else:
                u_item = slot["unit"]
                chosen = u_item["best_text"] if u_item["best_text"] is not None else u_item["orig"]
                if u_item["best_text"] is None:
                    kept_local.append({
                        "starts": u_item["orig"][:60],
                        "reason": u_item["last_reason"] or "не прошёл проверку",
                    })
                out_blocks.append(chosen)
                cont_flags.append(is_cont)
        return _join_chunk_outputs(out_blocks, cont_flags), kept_local

    total_passes = 0
    max_accepted = 0
    est_total = float(max(1, len(units)) * eff_wave_size * 2)
    step_counter = 0
    cached_final: tuple[str, dict] | None = None
    no_improve_waves = 0
    stop_reason = ""

    for wave in range(1, eff_max_waves + 1):
        if cancel_event is not None and cancel_event.is_set():
            break
        if deadline is not None and time.monotonic() >= deadline:
            stop_reason = f"достигнут лимит времени ({int((cfg or {}).get('max_wall_seconds', EN_MAX_WALL_SECONDS))} с)"
            log.warning("EN waves stopped: %s", stop_reason)
            break
        pending = [u for u in units if not u["done"]]
        if not pending:
            break
        prev_best_ranks = {id(u): u["best_rank"] for u in pending}

        # Free detector caches ONCE before loading Ollama for the entire hot wave.
        _release_neural_detectors()
        temps = wave_temps[(wave - 1) % len(wave_temps)]
        bonus_target = 0 if wave == 1 else 1
        max_attempts = 8 if wave == 1 else 9
        wave_cands: dict[int, list[tuple[str, int]]] = {}

        for u_idx, u in enumerate(pending, 1):
            if cancel_event is not None and cancel_event.is_set():
                break
            is_short_bullet = u["is_list_item"] and len(u["orig"].split()) < 25
            unit_target = 3 if is_short_bullet else eff_rounds
            unit_bonus = 0 if wave == 1 else 1
            unit_max_attempts = (6 if wave == 1 else 7) if is_short_bullet else max_attempts
            min_cand_acc = 2 if is_short_bullet else 3
            n_trajs = eff_wave_size
            seen_low: set[str] = set()
            cands: list[tuple[str, int]] = []
            for t_idx in range(n_trajs):
                if cancel_event is not None and cancel_event.is_set():
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    stop_reason = f"достигнут лимит времени ({int((cfg or {}).get('max_wall_seconds', EN_MAX_WALL_SECONDS))} с)"
                    break
                step_counter += 1
                temp = temps[(t_idx + wave - 1) % len(temps)]
                seed_base = seed_offset + wave * 100000 + u_idx * 10000 + (t_idx + 1) * 1000
                label = f"EN wave {wave}/{eff_max_waves} part {u_idx}/{len(pending)} traj {t_idx + 1}/{n_trajs}"
                cand, acc, used, reason = _generate_hip_trajectory(
                    client,
                    u["orig"],
                    temp=temp,
                    seed_base=seed_base,
                    target_accepted=unit_target,
                    max_attempts=unit_max_attempts,
                    bonus_target=unit_bonus,
                    progress_cb=progress_cb,
                    label=label,
                    prog_cur=float(min(step_counter, est_total)),
                    prog_total=max(est_total, float(step_counter)),
                    cancel_event=cancel_event,
                    deadline=deadline,
                )
                total_passes += used
                if cand is None:
                    u["last_reason"] = reason
                    continue
                max_accepted = max(max_accepted, acc)
                low = cand.strip().lower()
                if acc >= min_cand_acc and low not in seen_low:
                    seen_low.add(low)
                    cands.append((cand, acc))
            wave_cands[id(u)] = cands

        # Unload Ollama ONCE at the end of the wave before loading calibrated detectors.
        _unload_model(client, MODEL_EN)
        _unload_all_ollama_models(client)

        for u_idx, u in enumerate(pending, 1):
            is_short_bullet = u["is_list_item"] and len(u["orig"].split()) < 25
            min_acc_done = 3 if is_short_bullet else 4
            cands = wave_cands.get(id(u)) or []
            for cand, acc in cands:
                ev = _analyze_ai_score(
                    cand,
                    "en",
                    use_neural=True,
                    calibrated_en_only=True,
                    skip_desklib=u["short_en"],
                )
                all_green = _en_is_all_green(ev, short_en=u["short_en"], cfg=cfg)
                rhythm_ok, cv, avg_w, max_w, n_sents = _en_rhythm_ok(
                    cand, acc, 3 if is_short_bullet else eff_rounds
                )
                # Tighten burstiness on >=60w prose (GPTZero 5.0b flags flat CV ~0.26).
                if all_green:
                    word_cnt = len(cand.split())
                    if n_sents >= 4 and word_cnt >= 60:
                        rhythm_ok = acc >= min_acc_done and cv >= 0.28 and max_w <= 54
                    elif n_sents >= 3 and word_cnt >= 40:
                        rhythm_ok = acc >= min_acc_done and cv >= 0.25 and max_w <= 54
                    else:
                        rhythm_ok = acc >= min_acc_done and max_w <= 54
                if all_green and rhythm_ok and not u["short_en"] and strict_gate:
                    rad_pct = _radar_paraphrase_score_en(cand)
                    if rad_pct is not None:
                        ev["radar_paraphrase_pct"] = rad_pct
                        ev["neural_ai_pct"] = max(ev.get("neural_ai_pct") or 0, rad_pct)
                        ev["score_pct"] = int(round(0.80 * ev["neural_ai_pct"] + 0.20 * ev["heuristic_ai_pct"]))
                        t_rad_cfg = int((cfg or {}).get("target_radar_pct", 20))
                        if rad_pct > t_rad_cfg:
                            cand, ev = _surgical_radar_repair_en(
                                client,
                                u["orig"],
                                cand,
                                ev,
                                cfg=cfg,
                                seed_base=seed_offset + wave * 100000 + u_idx * 5000 + 777,
                            )
                            rad_pct = ev.get("radar_paraphrase_pct") or rad_pct
                            if rad_pct > t_rad_cfg:
                                ev["issues"].insert(0, f"RADAR перефразирование: {rad_pct}% AI")
                        all_green = _en_is_all_green(ev, short_en=False, cfg=cfg)
                _, cand_mw = _audit_meaning(u["orig"], cand, "en")
                if all_green and cand_mw and (cancel_event is None or not cancel_event.is_set()) and (deadline is None or time.monotonic() < deadline):
                    rep_txt, rep_ev, rep_calls = _repair_failed_sentences_en(
                        client,
                        u["orig"],
                        cand,
                        ev,
                        cfg=cfg,
                        seed_base=seed_offset + wave * 100000 + u_idx * 7000 + 333,
                        deadline=deadline,
                        cancel_event=cancel_event,
                        short_en=u["short_en"],
                    )
                    total_passes += rep_calls
                    if rep_txt != cand:
                        cand = rep_txt
                        ev = rep_ev
                        all_green = _en_is_all_green(ev, short_en=u["short_en"], cfg=cfg)
                        rhythm_ok, cv, avg_w, max_w, n_sents = _en_rhythm_ok(
                            cand, acc, 3 if is_short_bullet else eff_rounds
                        )
                        _, cand_mw = _audit_meaning(u["orig"], cand, "en")
                cand_key = _en_candidate_key(ev)
                rank = (
                    0 if not cand_mw else 1,
                    0 if (all_green and rhythm_ok) else 1,
                    0 if all_green else 1,
                    0 if rhythm_ok else 1,
                    cand_key[0],
                    cand_key[1],
                    cand_key[2],
                    cand_key[3],
                    round(max(0.0, avg_w - EN_TARGET_AVG_W), 2),
                    round(max(0.0, EN_TARGET_CV - cv), 3),
                    max(0, max_w - EN_TARGET_MAX_W),
                )
                if rank < u["best_rank"]:
                    u["best_text"] = cand
                    u["best_accepted"] = acc
                    u["best_rank"] = rank
                    u["best_eval"] = ev
                log.info(
                    "EN wave %d/%d part %d/%d AUDIT (short=%s acc=%d CV=%.2f max_w=%d desk=%s rm=%s sa=%s rob=%s mage=%s mb=%s radar=%s fdg=%s green=%s rhythm=%s warn=%d)",
                    wave, eff_max_waves, u_idx, len(pending), u["short_en"], acc, cv, max_w,
                    ev.get("desklib_ai_pct"), ev.get("raid_mage_ai_pct"), ev.get("superannotate_ai_pct"),
                    ev.get("roberta_ai_pct"), ev.get("mage_ai_pct"), ev.get("modernbert_ai_pct"),
                    ev.get("radar_paraphrase_pct"), ev.get("fast_detectgpt_pct"),
                    all_green, rhythm_ok, len(cand_mw),
                )
                if all_green and rhythm_ok and not cand_mw:
                    u["done"] = True
                    break

        # Track waves without any improvement to stop early instead of burning wall-clock time.
        if wave > 1 and not stop_reason:
            improved_any = any(u["best_rank"] < prev_best_ranks.get(id(u), u["best_rank"]) for u in pending)
            if improved_any:
                no_improve_waves = 0
            else:
                no_improve_waves += 1
                if no_improve_waves >= 2:
                    stop_reason = "остановлено досрочно: новые попытки не улучшили результат"
                    log.warning("EN waves stopped early after %d waves with no improvement.", wave)
                    break

        # Full-document exit gate: evaluate assembled document once every unit has a valid rewrite.
        if len(units) > 1 and all(u["best_text"] is not None for u in units):
            cand_doc, _ = _assemble_slots()
            doc_short = _is_short_en(cand_doc)
            doc_ev = _analyze_ai_score(
                cand_doc,
                "en",
                use_neural=True,
                calibrated_en_only=True,
                skip_desklib=doc_short,
            )
            doc_green = _en_is_all_green(doc_ev, short_en=doc_short, cfg=cfg)
            _, doc_cv, _, doc_max_w, doc_sents = _en_rhythm_ok(
                cand_doc, max(max_accepted, 3), 3
            )
            doc_words = len(cand_doc.split())
            if doc_sents >= 4 and doc_words >= 60:
                doc_rhythm = doc_cv >= 0.28 and doc_max_w <= 54
            elif doc_sents >= 3 and doc_words >= 40:
                doc_rhythm = doc_cv >= 0.25 and doc_max_w <= 54
            else:
                doc_rhythm = doc_max_w <= 54
            if doc_green and doc_rhythm and not doc_short and strict_gate:
                rad_doc = _radar_paraphrase_score_en(cand_doc)
                if rad_doc is not None:
                    doc_ev["radar_paraphrase_pct"] = rad_doc
                    doc_ev["neural_ai_pct"] = max(doc_ev.get("neural_ai_pct") or 0, rad_doc)
                    doc_ev["score_pct"] = int(round(0.80 * doc_ev["neural_ai_pct"] + 0.20 * doc_ev["heuristic_ai_pct"]))
                    if rad_doc > int((cfg or {}).get("target_radar_pct", 20)):
                        doc_ev["issues"].insert(0, f"RADAR перефразирование: {rad_doc}% AI")
                    doc_green = _en_is_all_green(doc_ev, short_en=False, cfg=cfg)
            log.info(
                "EN wave %d/%d FULL-DOC AUDIT (words=%d CV=%.2f desk=%s rm=%s sa=%s rob=%s mage=%s mb=%s radar=%s fdg=%s green=%s rhythm=%s)",
                wave, eff_max_waves, doc_words, doc_cv,
                doc_ev.get("desklib_ai_pct"), doc_ev.get("raid_mage_ai_pct"), doc_ev.get("superannotate_ai_pct"),
                doc_ev.get("roberta_ai_pct"), doc_ev.get("mage_ai_pct"), doc_ev.get("modernbert_ai_pct"),
                doc_ev.get("radar_paraphrase_pct"), doc_ev.get("fast_detectgpt_pct"),
                doc_green, doc_rhythm,
            )
            if doc_green and doc_rhythm:
                for u_done in units:
                    u_done["done"] = True
                cached_final = (cand_doc, doc_ev)
                break
            elif (
                all(u_chk["done"] for u_chk in units)
                or not any(not u_chk["is_list_item"] for u_chk in units if not u_chk["done"])
            ) and wave < eff_max_waves:
                reopen = max(units, key=lambda x: (not x["is_list_item"], len(x["orig"])))
                reopen["done"] = False

    # Assemble final text cleanly with exact list prefixes preserved.
    final_text, kept = _assemble_slots()
    if cached_final is not None:
        final_text, after = cached_final
    else:
        short_final = _is_short_en(final_text)
        after = _analyze_ai_score(
            final_text,
            "en",
            use_neural=True,
            calibrated_en_only=True,
            skip_desklib=short_final,
        )
    after["_all_units_done"] = bool(units) and all(u["done"] for u in units)
    after["_stop_reason"] = stop_reason
    return final_text, max(max_accepted, 1 if total_passes else 0), kept, after


def _process_chunk_max(
    client: httpx.Client,
    chunk: str,
    language: Literal["en", "ru", "uk"],
    max_passes: int | None = None,
    progress_cb: Callable[[float, float, str], None] | None = None,
) -> tuple[str, int, int, str | None]:
    """
    Relentless multi-wave RU/UK pipeline (up to RU_UK_MAX_PASSES = 20 across 5 waves x 4 passes).
    Keeps RAIW-12B hot in RAM while scoring with XLM-RoBERTa, and stops as soon as score <= TARGET_AI_PCT.
    """
    if language == "en":
        text_en, acc_en, kept_en, ev_en = _run_en_batched_waves(
            client, [(True, chunk)], progress_cb=progress_cb
        )
        return text_en, ev_en["score_pct"], acc_en, (kept_en[0]["reason"] if kept_en else None)

    best_text: str | None = None
    best_score = 101
    best_has_warn = True
    last_reason = ""
    passes_used = 0
    ru_uk_passes = RU_UK_MAX_PASSES if max_passes is None else max(1, max_passes)
    uk_temps = [0.55, 0.59, 0.63, 0.67, 0.71, 0.60, 0.74, 0.65, 0.76, 0.68]
    ru_temps = [0.58, 0.62, 0.66, 0.70, 0.74, 0.64, 0.77, 0.68, 0.78, 0.72]

    for step in range(ru_uk_passes):
        passes_used = step + 1
        wave_num = (step // RU_UK_WAVE_SIZE) + 1
        if progress_cb is not None:
            progress_cb(
                float(passes_used),
                float(ru_uk_passes),
                f"{language.upper()} wave {wave_num} pass {passes_used}/{ru_uk_passes}",
            )
        uk_guard = (
            " Strictly keep Ukrainian language (never switch to Russian)."
            if language == "uk"
            else ""
        )
        temp = uk_temps[step % len(uk_temps)] if language == "uk" else ru_temps[step % len(ru_temps)]
        seed = step * 173 + (len(chunk) % 47) + 11 + wave_num * 97
        source_text = chunk
        extra_hint = (
            uk_guard.strip() or None
            if step == 0
            else (
                "Vary sentence length naturally and remove robotic phrasing while keeping exact facts and technical terms."
                + uk_guard
            )
        )
        candidate = _rewrite_multi_wiltodelta(
            client,
            source_text,
            temperature=temp,
            top_p=0.90 if step < 3 else 0.92,
            extra_hint=extra_hint,
            seed=seed,
        )

        candidate = _restore_currency_marks(
            chunk,
            _restore_code_marks(
                chunk, _clean_invisible(candidate, normalize_en_quotes=False)
            ),
        )
        if candidate.strip().lower() == chunk.strip().lower():
            last_reason = "модель вернула текст без изменений"
            log.warning("Pass %d returned unchanged echo; retrying.", passes_used)
            continue
        ok, reason = _is_output_sane(chunk, candidate, language)
        if not ok:
            last_reason = reason
            log.warning("Pass %d failed sanity (%s); retrying.", passes_used, reason)
            continue

        analysis = _analyze_ai_score(candidate, language)
        score = analysis["score_pct"]
        _, cand_mw = _audit_meaning(chunk, candidate, language)
        log.info(
            "Wave %d pass %d OK (temp=%.2f): local AI score=%d%% warn=%d issues=%s",
            wave_num, passes_used, temp, score, len(cand_mw), analysis["issues"],
        )

        cand_rank = (0 if not cand_mw else 1, score)
        best_rank = (0 if not best_has_warn else 1, best_score)
        if cand_rank < best_rank:
            best_text = candidate
            best_score = score
            best_has_warn = bool(cand_mw)

        if not best_has_warn and best_score <= TARGET_AI_PCT:
            break

    if best_text is None:
        orig_score = _analyze_ai_score(chunk, language)["score_pct"]
        return chunk, orig_score, passes_used, last_reason or "не прошёл проверку"

    return best_text, best_score, passes_used, None


def _rewrite_list_block(
    client: httpx.Client,
    block: str,
    lang: Literal["en", "ru", "uk"],
    progress_cb: Callable[[float, float, str], None] | None = None,
) -> tuple[str, int, list[dict[str, str]]]:
    """Humanize prose items (>=6 words) inside a Markdown bullet/numbered list, preserving exact prefixes."""
    items = _split_prose_list(block)
    if items is None:
        out, _, passes, reason = _process_chunk_max(client, block, lang, progress_cb=progress_cb)
        return out, passes, ([{"starts": block[:60], "reason": reason}] if reason else [])
    rebuilt: list[str] = []
    max_p = 0
    kept: list[dict[str, str]] = []
    for prefix, body in items:
        if len(body.split()) < 6 or re.fullmatch(r"https?://\S+", body):
            rebuilt.append(f"{prefix}{body}")
            continue
        out, _, passes, reason = _process_chunk_max(
            client,
            body,
            lang,
            max_passes=2 if lang == "en" else 4,
            progress_cb=progress_cb,
        )
        max_p = max(max_p, passes)
        rebuilt.append(f"{prefix}{out.replace(chr(10), ' ').strip()}")
        if reason:
            kept.append({"starts": body[:60], "reason": reason})
    return "\n".join(rebuilt), max_p, kept


@mcp.tool()
def check_humanizer_status() -> str:
    """Check whether Ollama is running and both local models + all 9 neural detectors are ready."""
    lines = []
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(f"{OLLAMA_BASE_URL}/api/tags")
            resp.raise_for_status()
            models = {m["name"] for m in resp.json().get("models", [])}
        lines.append("Ollama: OK (running on 127.0.0.1:11434)")
        lines.append(f"EN model ({MODEL_EN}): {'INSTALLED' if MODEL_EN in models else 'MISSING'}")
        lines.append(
            f"RU/UK model ({MODEL_MULTI}): {'INSTALLED' if MODEL_MULTI in models else 'MISSING'}"
        )
    except Exception as exc:
        lines.append(f"Ollama: ERROR ({exc})")

    rm = _load_raid_mage_detector()
    lines.append(
        f"Neural AI detector #1 RAID+MAGE ({RAID_MAGE_MODEL_ID}): {'READY' if rm is not None else 'UNAVAILABLE'}"
    )
    mg = _load_mage_detector()
    lines.append(
        f"Neural AI detector #2 MAGE ({MAGE_MODEL_ID}): {'READY' if mg is not None else 'UNAVAILABLE'}"
    )
    det = _load_neural_detector()
    lines.append(
        f"Neural AI detector #3 ({DETECTOR_MODEL_ID}): {'READY' if det is not None else 'UNAVAILABLE'}"
    )
    desk = _load_desklib_detector()
    lines.append(
        f"Neural AI detector #4 ({DESKLIB_MODEL_ID}): {'READY' if desk is not None else 'UNAVAILABLE'}"
    )
    mb = _load_modernbert_detector()
    lines.append(
        f"Neural AI detector #5 8K ({MODERNBERT_MODEL_ID}): {'READY' if mb is not None else 'UNAVAILABLE'}"
    )
    rd = _load_radar_detector()
    lines.append(
        f"Neural AI detector #6 Paraphrase ({RADAR_MODEL_ID}): {'READY' if rd is not None else 'UNAVAILABLE'}"
    )
    xlm = _load_xlm_detector()
    lines.append(
        f"Neural AI detector #7 RU/UK ({XLM_DETECTOR_MODEL_ID}): {'READY' if xlm is not None else 'UNAVAILABLE'}"
    )
    sa = _load_superannotate_detector()
    lines.append(
        f"Neural AI detector #8 SuperAnnotate RAID ({SUPERANNOTATE_MODEL_ID}): {'READY' if sa is not None else 'UNAVAILABLE'}"
    )
    fdg = _load_fast_detectgpt_detector()
    lines.append(
        f"Neural AI detector #9 Fast-DetectGPT ({FAST_DETECTGPT_MODEL_ID}): {'READY' if fdg is not None else 'UNAVAILABLE'}"
    )
    # Do not pin PyTorch weights in the idle MCP process after a status check.
    _release_neural_detectors()

    return "\n".join(lines)


@mcp.tool()
def check_ai_score(
    text: str,
    language: str = "auto",
) -> dict:
    """
    Estimate local AI-likeness score (0-100%) and list detected AI patterns
    (all 10 GPTZero AI Patterns, WP:AISIGNS trailing -ing clauses, AI Vocab, burstiness,
    and 9 local neural detectors including SuperAnnotate RAID, MAGE Longformer, RADAR, and Fast-DetectGPT)
    without modifying the text.
    """
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    cleaned = _clean_invisible(text).strip()
    lang = _normalize_language(language, cleaned)
    cfg = app_config.get_profile("mcp")
    res = _analyze_ai_score(cleaned, lang)
    res["language"] = lang
    sent_audit = _build_sentence_audit(cleaned, lang, res, cfg, score_loaded_neural=True)
    traffic_light, repair = _evaluate_traffic_light(cleaned, lang, res, sent_audit, cfg)
    res["all_detectors"] = _all_detectors_dict(res)
    res["sentence_audit"] = sent_audit
    res["traffic_light"] = traffic_light
    res["repair_instructions"] = repair
    res["passed"] = traffic_light == "green" and res["score_pct"] <= int(cfg.get("target_ai_pct_ru_uk", TARGET_AI_PCT)) if lang != "en" else traffic_light == "green"
    _release_neural_detectors()
    return res


def _polish_style_sync(
    text: str,
    language: str = "auto",
    mode: str = "max",
    progress_cb: Callable[[float, float, str], None] | None = None,
    *,
    profile: Literal["mcp", "chat"] = "mcp",
    cancel_event: threading.Event | None = None,
) -> dict:
    _ = mode  # Single unified max-quality mode (parameter kept for backward compatibility)
    full_cfg = app_config.load_config()
    cfg = app_config.get_profile(profile)
    synced = bool(full_cfg.get("sync_profiles", True))
    if not isinstance(text, str):
        text = "" if text is None else str(text)
    if not text.strip():
        return {
            "ready": True,
            "not_ready_reason": "",
            "text": "",
            "ai_score_before": 0,
            "heuristic_before": 0,
            "neural_score_before": None,
            "all_detectors_before": _all_detectors_dict({}),
            "ai_score_after": 0,
            "passes_used": 0,
            "paragraph_scores": [],
            "detector_notes": [],
            "flagged_sentences": [],
            "sentence_audit": [],
            "all_detectors": _all_detectors_dict({}),
            "traffic_light": "green",
            "repair_instructions": [],
            "profile_used": profile,
            "synced": synced,
            "kept_original": [],
            "meaning_warnings": [],
            "status": "READY",
        }

    # Split protected blocks BEFORE cleaning invisible/HTML markers so code blocks stay verbatim.
    raw_blocks = _split_blocks(text)
    blocks: list[tuple[bool, str]] = []
    for should_rewrite, content in raw_blocks:
        if should_rewrite:
            c_part = _clean_invisible(content).strip()
            if c_part:
                blocks.append((True, c_part))
        else:
            blocks.append((False, content))
    cleaned = "\n\n".join(content for _, content in blocks).strip()
    if not cleaned:
        return {
            "ready": True,
            "not_ready_reason": "",
            "text": "",
            "ai_score_before": 0,
            "heuristic_before": 0,
            "neural_score_before": None,
            "all_detectors_before": _all_detectors_dict({}),
            "ai_score_after": 0,
            "passes_used": 0,
            "paragraph_scores": [],
            "detector_notes": [],
            "flagged_sentences": [],
            "sentence_audit": [],
            "all_detectors": _all_detectors_dict({}),
            "traffic_light": "green",
            "repair_instructions": [],
            "profile_used": profile,
            "synced": synced,
            "kept_original": [],
            "meaning_warnings": [],
            "status": "READY",
        }

    lang = _normalize_language(language, cleaned)
    # Zero-bypass policy: every prose text of ANY length goes through full local humanization.
    before = _analyze_ai_score(cleaned, lang, use_neural=False)
    log.info(
        "polish_style(max) called: profile=%s synced=%s lang=%s chars=%d words=%d score_before=%d%% (heur-only)",
        profile,
        synced,
        lang,
        len(cleaned),
        len(cleaned.split()),
        before["score_pct"],
    )

    chunk_limit = int(cfg.get("chunk_max_chars", CHUNK_MAX_CHARS))
    chunks = _group_prose_chunks_meta(blocks, max_chars=chunk_limit)
    expected_para_count = _paragraph_count(cleaned)

    results: list[str] = []
    orig_aligned: list[str] = []
    kept: list[dict[str, str]] = []
    max_passes = 0

    def fail(message: str, status_val: str = "NEEDS_REVIEW") -> dict:
        return {
            "ready": False,
            "not_ready_reason": message,
            "text": text,
            "ai_score_before": before["score_pct"],
            "heuristic_before": before["score_pct"],
            "neural_score_before": None,
            "all_detectors_before": _all_detectors_dict({}),
            "ai_score_after": before["score_pct"],
            "passes_used": max_passes,
            "paragraph_scores": [],
            "detector_notes": [f"ОШИБКА: {message}"] if status_val != "CANCELLED" else ["Задача отменена пользователем."],
            "flagged_sentences": before.get("flagged_sentences", []),
            "sentence_audit": [],
            "all_detectors": _all_detectors_dict({}),
            "traffic_light": "red" if status_val != "CANCELLED" else "yellow",
            "repair_instructions": [],
            "profile_used": profile,
            "synced": synced,
            "kept_original": [],
            "meaning_warnings": [],
            "status": status_val,
        }

    sentence_audit: list[dict] = []
    repair_instructions: list[str] = []
    traffic_light = "green"

    try:
        installed_models: set[str] = set()
        with httpx.Client() as client:
            try:
                tags_resp = client.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=5.0)
                tags_resp.raise_for_status()
                installed_models = {
                    str(m.get("name", "")) for m in (tags_resp.json().get("models") or [])
                }
            except Exception as exc:
                return fail(f"Ollama не отвечает на {OLLAMA_BASE_URL} ({exc}). Запусти Ollama.")

            if lang == "en":
                eff_wave_size = int(cfg.get("hip_wave_size", HIP_WAVE_SIZE))
                eff_max_waves = int(cfg.get("hip_max_waves", HIP_MAX_WAVES))
                eff_rounds = int(cfg.get("hip_rounds", HIP_EN_ROUNDS))
                max_wall = _en_wall_seconds(cfg, len(cleaned.split()))
                cfg = {**cfg, "max_wall_seconds": max_wall}
                deadline = time.monotonic() + max_wall
                final_text, max_passes, kept, after = _run_en_batched_waves(
                    client,
                    chunks,
                    progress_cb=progress_cb,
                    wave_size=eff_wave_size,
                    max_waves=eff_max_waves,
                    target_rounds=eff_rounds,
                    cancel_event=cancel_event,
                    cfg=cfg,
                    seed_offset=0,
                    installed_models=installed_models,
                    deadline=deadline,
                )
                stop_reason_en = str(after.get("_stop_reason") or "")
                if cancel_event is not None and cancel_event.is_set():
                    _unload_model(client, MODEL_EN)
                    _unload_all_ollama_models(client)
                    _release_neural_detectors()
                    return fail("cancelled", status_val="CANCELLED")

                # Built-in GPTZero-twin strict 6-detector final gate & automatic yellow repair loop
                short_en_final = len(final_text.split()) < int(cfg.get("short_en_word_cutoff", 80)) or len(final_text) < int(cfg.get("short_en_word_cutoff", 80)) * 6
                if bool(cfg.get("strict_paraphrase_gate", True)) and not short_en_final:
                    full_ev = _analyze_ai_score(final_text, "en", use_neural=True, calibrated_en_only=False)
                    if any(full_ev.get(k) is not None for k in ("radar_paraphrase_pct", "modernbert_ai_pct", "superannotate_ai_pct")):
                        after = {**full_ev, "_all_units_done": after.get("_all_units_done", False)}
                        sentence_audit = _build_sentence_audit(final_text, "en", after, cfg, score_loaded_neural=True)
                        traffic_light, repair_instructions = _evaluate_traffic_light(final_text, "en", after, sentence_audit, cfg)

                        def _meaning_warn_count(cand_txt: str) -> int:
                            m_err, m_warns = _audit_meaning(cleaned, cand_txt, "en")
                            return (1 if m_err else 0) + len(m_warns)

                        repair_budget = int(cfg.get("max_repair_rounds", 2)) if bool(cfg.get("auto_repair_yellow", True)) else 0
                        best_tuple = (
                            _meaning_warn_count(final_text),
                            0 if traffic_light == "green" else (1 if traffic_light == "yellow" else 2),
                            max(
                                int(after.get("radar_paraphrase_pct") or 0),
                                int(after.get("superannotate_ai_pct") or 0),
                                int(after.get("desklib_ai_pct") or 0),
                                int(after.get("raid_mage_ai_pct") or 0),
                                int(after.get("roberta_ai_pct") or 0),
                                int(after.get("modernbert_ai_pct") or 0),
                            ),
                            final_text,
                            after,
                            sentence_audit,
                            repair_instructions,
                            traffic_light,
                            kept,
                        )
                        for r_idx in range(1, repair_budget + 1):
                            if best_tuple[0] == 0 and best_tuple[1] == 0:
                                break
                            if cancel_event is not None and cancel_event.is_set():
                                break
                            if time.monotonic() >= deadline:
                                stop_reason_en = stop_reason_en or f"достигнут лимит времени ({int(max_wall)} с)"
                                break
                            log.warning(
                                "Strict 6-detector gate flagged %s (warn=%d RADAR=%s%% SA=%s%% Desklib=%s%% RAID+MAGE=%s%%; diag MAGE=%s%%). Auto-repair round %d/%d...",
                                best_tuple[7].upper(),
                                best_tuple[0],
                                best_tuple[4].get("radar_paraphrase_pct"),
                                best_tuple[4].get("superannotate_ai_pct"),
                                best_tuple[4].get("desklib_ai_pct"),
                                best_tuple[4].get("raid_mage_ai_pct"),
                                best_tuple[4].get("mage_ai_pct"),
                                r_idx,
                                repair_budget,
                            )
                            if progress_cb is not None:
                                progress_cb(float(r_idx), float(repair_budget), f"Auto-repair yellow/red {r_idx}/{repair_budget}")
                            if r_idx == 1:
                                sr_text, sr_ev, sr_calls = _repair_failed_sentences_en(
                                    client,
                                    cleaned,
                                    best_tuple[3],
                                    best_tuple[4],
                                    cfg=cfg,
                                    seed_base=r_idx * 500_000,
                                    deadline=deadline,
                                    cancel_event=cancel_event,
                                    short_en=short_en_final,
                                )
                                max_passes = max(max_passes, sr_calls)
                                if sr_text != best_tuple[3]:
                                    sr_sents = _build_sentence_audit(sr_text, "en", sr_ev, cfg, score_loaded_neural=True)
                                    sr_light, sr_repair = _evaluate_traffic_light(sr_text, "en", sr_ev, sr_sents, cfg)
                                    sr_tuple = (
                                        _meaning_warn_count(sr_text),
                                        0 if sr_light == "green" else (1 if sr_light == "yellow" else 2),
                                        max(
                                            int(sr_ev.get("radar_paraphrase_pct") or 0),
                                            int(sr_ev.get("superannotate_ai_pct") or 0),
                                            int(sr_ev.get("desklib_ai_pct") or 0),
                                            int(sr_ev.get("raid_mage_ai_pct") or 0),
                                            int(sr_ev.get("roberta_ai_pct") or 0),
                                            int(sr_ev.get("modernbert_ai_pct") or 0),
                                        ),
                                        sr_text,
                                        sr_ev,
                                        sr_sents,
                                        sr_repair,
                                        sr_light,
                                        best_tuple[8],
                                    )
                                    if sr_tuple[:3] < best_tuple[:3]:
                                        best_tuple = sr_tuple
                                        if best_tuple[0] == 0 and best_tuple[1] == 0:
                                            break
                                    continue
                            r_text, r_passes, r_kept, _ = _run_en_batched_waves(
                                client,
                                chunks,
                                progress_cb=progress_cb,
                                wave_size=eff_wave_size,
                                max_waves=2,
                                target_rounds=eff_rounds,
                                cancel_event=cancel_event,
                                cfg=cfg,
                                seed_offset=r_idx * 1_000_000,
                                installed_models=installed_models,
                                deadline=deadline,
                            )
                            max_passes = max(max_passes, r_passes)
                            if r_kept or (cancel_event is not None and cancel_event.is_set()):
                                continue
                            r_ev = _analyze_ai_score(r_text, "en", use_neural=True, calibrated_en_only=False)
                            r_sents = _build_sentence_audit(r_text, "en", r_ev, cfg, score_loaded_neural=True)
                            r_light, r_repair = _evaluate_traffic_light(r_text, "en", r_ev, r_sents, cfg)
                            cand_tuple = (
                                _meaning_warn_count(r_text),
                                0 if r_light == "green" else (1 if r_light == "yellow" else 2),
                                max(
                                    int(r_ev.get("radar_paraphrase_pct") or 0),
                                    int(r_ev.get("superannotate_ai_pct") or 0),
                                    int(r_ev.get("desklib_ai_pct") or 0),
                                    int(r_ev.get("raid_mage_ai_pct") or 0),
                                    int(r_ev.get("roberta_ai_pct") or 0),
                                    int(r_ev.get("modernbert_ai_pct") or 0),
                                ),
                                r_text,
                                r_ev,
                                r_sents,
                                r_repair,
                                r_light,
                                r_kept,
                            )
                            if cand_tuple[:3] < best_tuple[:3]:
                                best_tuple = cand_tuple
                        _, _, _, final_text, after, sentence_audit, repair_instructions, traffic_light, kept = best_tuple
            else:
                ru_passes_cfg = int(cfg.get("ru_uk_max_passes", RU_UK_MAX_PASSES))
                result_continuations: list[bool] = []
                for should_rewrite, chunk, is_cont in chunks:
                    if cancel_event is not None and cancel_event.is_set():
                        _unload_model(client, MODEL_MULTI)
                        _unload_all_ollama_models(client)
                        _release_neural_detectors()
                        return fail("cancelled", status_val="CANCELLED")
                    if not should_rewrite:
                        results.append(chunk)
                        result_continuations.append(is_cont)
                        orig_aligned.append(chunk)
                        continue

                    if _split_prose_list(chunk) is not None:
                        list_out, list_passes, list_kept = _rewrite_list_block(
                            client, chunk, lang, progress_cb=progress_cb
                        )
                        max_passes = max(max_passes, list_passes)
                        results.append(list_out)
                        result_continuations.append(is_cont)
                        orig_aligned.append(chunk)
                        kept.extend(list_kept)
                        continue

                    out, chunk_score, passes, reason = _process_chunk_max(
                        client, chunk, lang, max_passes=ru_passes_cfg, progress_cb=progress_cb
                    )
                    max_passes = max(max_passes, passes)
                    paragraphs = chunk.split("\n\n")
                    if reason and len(paragraphs) > 1:
                        for p_idx, p in enumerate(paragraphs):
                            p_out, _, p_passes, p_reason = _process_chunk_max(
                                client, p, lang, max_passes=RU_UK_WAVE_SIZE, progress_cb=progress_cb
                            )
                            max_passes = max(max_passes, p_passes)
                            results.append(p_out)
                            result_continuations.append(is_cont if p_idx == 0 else False)
                            orig_aligned.append(p)
                            if p_reason:
                                kept.append({"starts": p[:60], "reason": p_reason})
                    elif not reason and chunk_score > int(cfg.get("target_ai_pct_ru_uk", TARGET_AI_PCT)):
                        orig_paras = [p.strip() for p in chunk.split("\n\n") if p.strip()]
                        out_paras = [p.strip() for p in out.split("\n\n") if p.strip()]
                        fixed_paras: list[str] = []
                        for i, para in enumerate(out_paras):
                            if len(para.split()) >= 8:
                                p_eval = _analyze_ai_score(para, lang)
                                if p_eval["score_pct"] > int(cfg.get("target_ai_pct_ru_uk", TARGET_AI_PCT)):
                                    src_p = orig_paras[i] if i < len(orig_paras) else para
                                    winner, _, t_runs = _tournament_polish_paragraph(
                                        client, src_p, para, lang, candidates=4
                                    )
                                    max_passes = max(max_passes, passes + t_runs)
                                    fixed_paras.append(winner)
                                    continue
                            fixed_paras.append(para)
                        results.append("\n\n".join(fixed_paras))
                        result_continuations.append(is_cont)
                        orig_aligned.append(chunk)
                    else:
                        results.append(out)
                        result_continuations.append(is_cont)
                        orig_aligned.append(chunk)
                        if reason:
                            kept.append({"starts": chunk[:60], "reason": reason})

                _unload_model(client, MODEL_MULTI)
                _unload_all_ollama_models(client)
                final_text = _join_chunk_outputs(results, result_continuations)
                after = _analyze_ai_score(final_text, lang, use_neural=True, fast_en_only=False)
                sentence_audit = _build_sentence_audit(final_text, lang, after, cfg, score_loaded_neural=True)
                traffic_light, repair_instructions = _evaluate_traffic_light(final_text, lang, after, sentence_audit, cfg)
    except httpx.HTTPStatusError as exc:
        _release_neural_detectors()
        return fail(f"Ollama HTTP {exc.response.status_code}: {exc.response.text[:300]}")
    except Exception as exc:
        _release_neural_detectors()
        log.exception("polish_style failed")
        return fail(f"{type(exc).__name__}: {exc}")

    para_scores: list[dict] = []
    final_paras = [p for p in re.split(r"\n{2,}", final_text) if len(p.split()) >= 8 and not _is_passthrough_block(p)]
    if len(final_paras) == 1:
        para_scores.append(
            {
                "paragraph": 1,
                "total_pct": after["score_pct"],
                "raid_mage_pct": after.get("raid_mage_ai_pct"),
                "mage_pct": after.get("mage_ai_pct"),
                "roberta_pct": after.get("roberta_ai_pct"),
                "desklib_pct": after.get("desklib_ai_pct"),
                "modernbert_pct": after.get("modernbert_ai_pct"),
                "radar_paraphrase_pct": after.get("radar_paraphrase_pct"),
                "xlm_pct": after.get("xlm_ai_pct"),
            }
        )
    else:
        for idx, p in enumerate(re.split(r"\n{2,}", final_text), 1):
            if len(p.split()) >= 8 and not _is_passthrough_block(p):
                pe = _analyze_ai_score(
                    p,
                    lang,
                    use_neural=True,
                    calibrated_en_only=(lang == "en"),
                    skip_desklib=(lang == "en" and _is_short_en(p)),
                )
                para_scores.append(
                    {
                        "paragraph": idx,
                        "total_pct": pe["score_pct"],
                        "raid_mage_pct": pe.get("raid_mage_ai_pct"),
                        "mage_pct": pe.get("mage_ai_pct"),
                        "roberta_pct": pe.get("roberta_ai_pct"),
                        "desklib_pct": pe.get("desklib_ai_pct"),
                        "modernbert_pct": pe.get("modernbert_ai_pct"),
                        "radar_paraphrase_pct": pe.get("radar_paraphrase_pct"),
                        "xlm_pct": pe.get("xlm_ai_pct"),
                    }
                )
    if lang == "en":
        all_units_done = bool(after.pop("_all_units_done", False))
        stop_reason_final = str(after.pop("_stop_reason", "") or stop_reason_en)
        short_en_final = _is_short_en(final_text)
        strict_enabled = bool(cfg.get("strict_paraphrase_gate", True))
        missing_final = _missing_required_detectors(
            after,
            "en",
            short_en=short_en_final,
            cfg=cfg,
            require_paraphrase=strict_enabled,
        )
        if not sentence_audit:
            sentence_audit = _build_sentence_audit(final_text, "en", after, cfg, score_loaded_neural=False)
            traffic_light, repair_instructions = _evaluate_traffic_light(final_text, "en", after, sentence_audit, cfg)
        all_green_final = _en_is_all_green(
            after,
            short_en=short_en_final,
            cfg=cfg,
            require_radar=(not short_en_final and strict_enabled),
        )
        if not all_green_final and all_units_done and not short_en_final and not missing_final:
            all_green_final = (
                after["raid_mage_ai_pct"] <= int(cfg.get("target_raid_mage_pct", 15))
                and after["roberta_ai_pct"] <= int(cfg.get("target_roberta_pct", 25))
                and after["desklib_ai_pct"] <= max(25, int(cfg.get("target_desklib_pct", EN_TARGET_DESKLIB)))
                and after["superannotate_ai_pct"] <= int(cfg.get("target_superannotate_pct", 20))
                and after["modernbert_ai_pct"] <= int(cfg.get("target_modernbert_pct", 25))
                and (after.get("radar_paraphrase_pct") is None or after["radar_paraphrase_pct"] <= int(cfg.get("target_radar_pct", 20)))
            )
        rhythm_ok, cv, avg_w, max_w, n_sents = _en_rhythm_ok(final_text, max_passes, 3)
        if all_green_final:
            rhythm_ok = (
                max_passes >= 3
                and max_w <= 54
                and (cv >= 0.25 if (n_sents >= 3 and len(final_text.split()) >= 40) else True)
            )
        desk = after.get("desklib_ai_pct")
        notes = list(after["issues"])
        if missing_final:
            notes.append("Обязательные детекторы недоступны: " + ", ".join(missing_final))
        if stop_reason_final and not all_green_final:
            notes.append(stop_reason_final)
        elif stop_reason_final:
            notes.append(stop_reason_final)
        if not short_en_final and not all_green_final and desk is not None and desk > int(cfg.get("target_desklib_pct", EN_TARGET_DESKLIB)):
            notes.append(f"Desklib DeBERTa выше порога надёжности ({desk}% > {cfg.get('target_desklib_pct', EN_TARGET_DESKLIB)}%)")
        if n_sents >= 3 and len(final_text.split()) >= 40 and cv < (0.25 if all_green_final else 0.30):
            notes.append(f"ритм предложений слишком ровный (CV={cv:.2f})")
        if not all_green_final and avg_w > (
            EN_TARGET_AVG_W + 1.0 if n_sents >= 3 and len(final_text.split()) >= 35 else EN_TARGET_AVG_W + 4.0
        ):
            notes.append(f"предложения слишком длинные в среднем ({avg_w:.1f} слов)")
        if max_w > (48 if all_green_final else EN_TARGET_MAX_W):
            notes.append(f"есть слишком длинное предложение ({max_w} слов)")
        strict_ok = (traffic_light == "green") if (strict_enabled and not short_en_final) else True
        status = (
            "READY"
            if (not kept and not missing_final and all_green_final and rhythm_ok and strict_ok)
            else "NEEDS_REVIEW"
        )
        if status == "READY":
            traffic_light = "green"
        elif traffic_light == "green":
            traffic_light = "yellow"
        after["issues"] = notes
    else:
        missing_multi = _missing_required_detectors(after, lang, cfg=cfg)
        if missing_multi:
            after["issues"].append("Обязательные детекторы недоступны: " + ", ".join(missing_multi))
        status = (
            "READY"
            if (
                not missing_multi
                and after["score_pct"] <= int(cfg.get("target_ai_pct_ru_uk", TARGET_AI_PCT))
                and not kept
            )
            else "NEEDS_REVIEW"
        )
        if status == "READY":
            traffic_light = "green"
        elif traffic_light == "green":
            traffic_light = "yellow"

    actual_para_count = _paragraph_count(final_text)
    para_mismatch = bool(expected_para_count > 0 and actual_para_count != expected_para_count)
    if para_mismatch:
        after["issues"].append(
            f"Нарушена структура абзацев: было {expected_para_count}, стало {actual_para_count}."
        )
        status = "NEEDS_REVIEW"
        if traffic_light == "green":
            traffic_light = "yellow"

    # Two-tier final meaning audit across original and final text (blocks silent READY/green).
    final_meaning_err, meaning_warnings = _audit_meaning(cleaned, final_text, lang)
    if final_meaning_err:
        meaning_warnings.insert(
            0,
            {
                "original": cleaned[:200],
                "rewritten": final_text[:200],
                "reason": final_meaning_err,
            },
        )
    if meaning_warnings:
        seen_mw: set[str] = set()
        for mw in meaning_warnings:
            line_msg = f"Смысл: {mw['reason']}"
            if line_msg not in seen_mw and len(seen_mw) < 4:
                seen_mw.add(line_msg)
                after["issues"].append(line_msg)
        status = "NEEDS_REVIEW"
        if traffic_light == "green":
            traffic_light = "yellow"

    # Measure original with the same neural detectors while they are already warm in RAM.
    before_neural: dict = {}
    has_prose = any(sr for sr, _ in blocks)
    if has_prose:
        try:
            short_en_b = lang == "en" and _is_short_en(cleaned)
            strict_b = bool(cfg.get("strict_paraphrase_gate", True))
            before_neural = _analyze_ai_score(
                cleaned,
                lang,
                use_neural=True,
                calibrated_en_only=(lang == "en" and (short_en_b or not strict_b)),
                skip_desklib=short_en_b,
            )
        except Exception as exc:
            log.warning("Could not score original with neural detectors: %s", exc)
            before_neural = {}
    neural_score_before = (
        before_neural.get("score_pct")
        if before_neural.get("neural_ai_pct") is not None
        else None
    )
    if (
        status != "READY"
        and neural_score_before is not None
        and after["score_pct"] >= int(neural_score_before)
    ):
        after["issues"].append(
            f"процент не снижен (было {neural_score_before}% -> стало {after['score_pct']}%)"
        )

    not_ready_reason = ""
    if status != "READY":
        parts_r: list[str] = []
        if meaning_warnings:
            parts_r.append(f"смысл: {meaning_warnings[0]['reason']}")
        if after.get("issues"):
            parts_r.append(str(after["issues"][0]))
        if not parts_r:
            parts_r.append(f"итоговый процент ИИ {after['score_pct']}%")
        not_ready_reason = "; ".join(parts_r)

    # Always free PyTorch detector weights before returning so the idle MCP process stays lightweight.
    _release_neural_detectors()

    return {
        "ready": status == "READY",
        "not_ready_reason": not_ready_reason,
        "text": final_text,
        "ai_score_before": before["score_pct"],
        "heuristic_before": before["score_pct"],
        "neural_score_before": neural_score_before,
        "all_detectors_before": _all_detectors_dict(before_neural),
        "ai_score_after": after["score_pct"],
        "passes_used": max_passes,
        "paragraph_scores": para_scores,
        "detector_notes": after["issues"],
        "flagged_sentences": after.get("flagged_sentences", []),
        "sentence_audit": sentence_audit,
        "all_detectors": _all_detectors_dict(after),
        "traffic_light": traffic_light,
        "repair_instructions": repair_instructions,
        "profile_used": profile,
        "synced": synced,
        "kept_original": kept,
        "meaning_warnings": meaning_warnings,
        "status": status,
    }


@mcp.tool()
async def polish_style(
    text: str,
    language: str = "auto",
    mode: str = "max",
    ctx: Context | None = None,
) -> dict:
    """
    Relentless hands-off local editor & humanizer pipeline for ANY text length (zero short-text bypass).
    Uses 9 offline detectors: 6 blocking EN (Desklib, RAID+MAGE, SuperAnnotate, RoBERTa, ModernBERT-8K, RADAR),
    1 blocking RU/UK (XLM-RoBERTa), and 2 diagnostic-only (MAGE Longformer, Fast-DetectGPT).
    Note on scores: `ai_score_before` (mirrored in `heuristic_before` for clarity) is heuristic-only,
    whereas `ai_score_after` combines neural detectors with heuristics — they use different scales and
    must NOT be compared directly.
    Preserves numbers, links, inline code, quotes, headings, tables, and code blocks; humanizes prose bullet items.
    """
    loop = asyncio.get_running_loop()

    def _cb(progress: float, total: float, msg: str) -> None:
        if ctx is not None:
            try:
                asyncio.run_coroutine_threadsafe(
                    ctx.report_progress(progress, total=total, message=msg), loop
                )
            except Exception:
                pass

    return await asyncio.to_thread(_polish_style_sync, text, language, mode, _cb)


if __name__ == "__main__":
    mcp.run()
