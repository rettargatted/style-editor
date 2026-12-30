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

_INVISIBLE_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff\u00ad]")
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
    if _neural_detector_failed:
        return None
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
    if _desklib_detector_failed:
        return None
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
    if _modernbert_detector_failed:
        return None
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


def _load_radar_detector():
    """Lazy-load RADAR adversarial paraphrase detector on CPU (label 0 = AI, label 1 = Human)."""
    global _radar_detector_cache, _radar_detector_failed
    if _radar_detector_cache is not None:
        return _radar_detector_cache
    if _radar_detector_failed:
        return None
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        logging.getLogger("transformers").setLevel(logging.ERROR)

        tok = AutoTokenizer.from_pretrained(RADAR_MODEL_ID, local_files_only=True)
        mdl = AutoModelForSequenceClassification.from_pretrained(
            RADAR_MODEL_ID, local_files_only=True, dtype=torch.bfloat16
        )
        mdl.eval()
        _radar_detector_cache = (tok, mdl, torch)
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
    if _raid_mage_detector_failed:
        return None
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
    if _mage_detector_failed:
        return None
    try:
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        _configure_torch_threads(torch)
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
        logging.getLogger("transformers").setLevel(logging.ERROR)

        tok = AutoTokenizer.from_pretrained(MAGE_MODEL_ID, local_files_only=True)
        mdl = AutoModelForSequenceClassification.from_pretrained(
            MAGE_MODEL_ID, local_files_only=True
        )
        mdl.eval()
        _mage_detector_cache = (tok, mdl, torch)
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
    if _xlm_detector_failed:
        return None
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
    if _superannotate_detector_failed:
        return None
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
    if _fast_detectgpt_failed:
        return None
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
        mage = ev.get("mage_ai_pct")
        radar = ev.get("radar_paraphrase_pct")
        mb = ev.get("modernbert_ai_pct")
        sa = ev.get("superannotate_ai_pct")
        fdg = ev.get("fast_detectgpt_pct")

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

        max_primary = max([x for x in (desk if not short_en else None, rm, rob) if x is not None] or [0])
        if primary_fail and (max_primary >= 65 or len(red_sents) >= 2):
            light = "red"
        elif primary_fail or paraphrase_fail:
            light = "yellow"
        elif strict_gate and not short_en and (red_sents or yellow_sents) and (mage is not None or radar is not None):
            light = "yellow"
        else:
            light = "green"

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
    if score >= 65 or (xlm is not None and xlm >= 70):
        light = "red"
    elif score > thr or (xlm is not None and xlm > max(20, thr + 10)):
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


def _detect_language(text: str) -> Literal["en", "ru", "uk"]:
    cyr_count = len(_CYRILLIC_RE.findall(text))
    lat_count = len(_LATIN_RE.findall(text))
    if cyr_count > lat_count:
        return "uk" if _UK_CHARS_RE.search(text) else "ru"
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
                x for x in (roberta_pct, desklib_pct, modernbert_pct, raid_mage_pct, superannotate_pct, mage_pct, radar_pct)
                if x is not None
            ]
            if valid_neural:
                base_vals = sorted(
                    x for x in (roberta_pct, desklib_pct, modernbert_pct, raid_mage_pct, superannotate_pct, mage_pct)
                    if x is not None
                )
                base_score = base_vals[len(base_vals) // 2] if base_vals else 0
                strong_checks = [x for x in (raid_mage_pct, superannotate_pct, mage_pct, radar_pct) if x is not None]
                if roberta_pct is not None and roberta_pct > 45:
                    strong_checks.append(roberta_pct)
                if modernbert_pct is not None and modernbert_pct > 25:
                    strong_checks.append(modernbert_pct)
                neural_pct = max([base_score] + strong_checks) if strong_checks else base_score
                if superannotate_pct is not None and superannotate_pct > 25:
                    issues.insert(0, f"нейродетектор SuperAnnotate RAID: {superannotate_pct}% AI")
                if raid_mage_pct is not None and raid_mage_pct > 25:
                    issues.insert(0, f"нейродетектор RAID+MAGE ModernBERT: {raid_mage_pct}% AI")
                if mage_pct is not None and mage_pct > 25:
                    issues.insert(0, f"нейродетектор MAGE Longformer: {mage_pct}% AI")
                if radar_pct is not None and radar_pct > 30:
                    issues.insert(0, f"RADAR перефразирование: {radar_pct}% AI")
                if desklib_pct is not None and desklib_pct > 20:
                    issues.insert(0, f"нейродетектор Desklib DeBERTa: {desklib_pct}% AI")
                if modernbert_pct is not None and modernbert_pct > 20:
                    issues.insert(0, f"нейродетектор ModernBERT-8K: {modernbert_pct}% AI")
                if roberta_pct is not None and roberta_pct > 20:
                    issues.insert(0, f"нейродетектор RoBERTa: {roberta_pct}% AI")
                if fast_detectgpt_pct is not None and fast_detectgpt_pct > 65:
                    issues.insert(0, f"Fast-DetectGPT кривизна: {fast_detectgpt_pct}% AI")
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


def _split_prose_list(block: str) -> list[tuple[str, str]] | None:
    """
    If `block` is a Markdown bullet or numbered list, return list of (prefix, body)
    pairs for each non-empty line; otherwise return None.
    """
    lines = [ln for ln in block.splitlines() if ln.strip()]
    if not lines:
        return None
    items: list[tuple[str, str]] = []
    for ln in lines:
        m = _LIST_ITEM_RE.match(ln)
        if not m:
            return None
        items.append((m.group(1), m.group(2).strip()))
    return items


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
    lines = stripped.splitlines()
    if all(line.strip().startswith("|") and line.strip().endswith("|") for line in lines):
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
                if _is_passthrough_block(sub):
                    raw_blocks.append((False, sub))
                else:
                    raw_blocks.append((True, sub.strip()))
    return raw_blocks


def _group_prose_chunks(
    blocks: list[tuple[bool, str]], max_chars: int = CHUNK_MAX_CHARS
) -> list[tuple[bool, str]]:
    grouped: list[tuple[bool, str]] = []
    buf: list[str] = []
    buf_len = 0

    def flush() -> None:
        nonlocal buf, buf_len
        if buf:
            grouped.append((True, "\n\n".join(buf)))
            buf = []
            buf_len = 0

    for rewrite, content in blocks:
        if not rewrite:
            flush()
            grouped.append((False, content))
            continue

        # Never glue Markdown prose lists onto adjacent prose paragraphs so paragraph breaks stay intact.
        if _split_prose_list(content) is not None:
            flush()
            grouped.append((True, content))
            continue

        if len(content) > max_chars:
            flush()
            sentences = re.split(r"(?<=[.!?])\s+", content)
            cur = ""
            for sent in sentences:
                if cur and len(cur) + 1 + len(sent) > max_chars:
                    grouped.append((True, cur.strip()))
                    cur = sent
                else:
                    cur = f"{cur} {sent}".strip() if cur else sent
            if cur:
                grouped.append((True, cur.strip()))
            continue

        added = len(content) + (2 if buf else 0)
        if buf and buf_len + added > max_chars:
            flush()
        buf.append(content)
        buf_len += len(content) + (2 if len(buf) > 1 else 0)

    flush()
    return grouped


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


def _fix_sentence_caps_en(text: str) -> str:
    """Capitalize sentence-initial lowercase letters after '. ', ignoring common abbreviations."""
    def _cap(m: re.Match[str]) -> str:
        prefix = m.group(1)
        ch = m.group(2)
        before = text[max(0, m.start() - 4) : m.start() + len(prefix)].lower()
        if before.endswith(("e.g. ", "i.e. ", "a.m. ", "p.m. ")):
            return m.group(0)
        return f"{prefix}{ch.upper()}"
    return re.sub(r"(\.\s+)([a-z])", _cap, text)


def _preserve_terminal_punct(original: str, rewritten: str) -> str:
    """Fix stray spaces before punctuation and restore a trailing period when dropped."""
    cleaned = re.sub(r"[ \t]+([.,;:])", r"\1", rewritten)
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


def _fact_problem(original: str, rewritten: str) -> str | None:
    """Protect hard verifiable anchors (URLs, code, all digits >= 2, quotes, emojis)."""
    for name, rx in (("ссылка", _URL_RE), ("код", _CODE_RE)):
        if Counter(rx.findall(original)) != Counter(rx.findall(rewritten)):
            return f"изменилось: {name}"
    orig_nums = set(_NUM_RE.findall(original))
    rew_nums = set(_NUM_RE.findall(rewritten))
    rew_low = rewritten.lower()
    missing_hard_nums = set()
    for n in orig_nums - rew_nums:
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
    for groups in _QUOTE_RE.findall(original):
        quote = next(g for g in groups if g)
        if len(quote) >= 6 and quote not in rewritten:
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
        if _RU_ONLY_CHARS_RE.search(rewritten):
            return False, "в украинском тексте появились русские буквы (ы/э/ъ/ё)"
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
        if re.search(r":\s*,|\(Note:|\.{2,}", rewritten, re.I):
            return False, "появились артефакты пунктуации или примечания"
        orig_max_w = max((len(s.split()) for s in re.split(r"(?<=[.!?])\s+", original) if s.strip()), default=0)
        rew_max_w = max((len(s.split()) for s in re.split(r"(?<=[.!?])\s+", rewritten) if s.strip()), default=0)
        if rew_max_w > max(55, orig_max_w + 20):
            return False, f"появилось run-on предложение ({rew_max_w} слов)"
        orig_days = {w.lower() for w in re.findall(r"\b[A-Za-z]+\b", original)} & _EN_WEEKDAYS
        rew_days = {w.lower() for w in re.findall(r"\b[A-Za-z]+\b", rewritten)} & _EN_WEEKDAYS
        if rew_days - orig_days:
            return False, f"выдуманный день недели: {', '.join(sorted(rew_days - orig_days))}"
        clock_rx = re.compile(r"\b\d{1,2}(?::\d{2})?\s*(?:a\.?m\.?|p\.?m\.?)\b", re.I)
        orig_times = {re.sub(r"[\s.]", "", t.lower()) for t in clock_rx.findall(original)}
        rew_times = {re.sub(r"[\s.]", "", t.lower()) for t in clock_rx.findall(rewritten)}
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
        orig_ints = {int(x) for x in re.findall(r"\b\d+\b", original)}
        rew_ints = {int(x) for x in re.findall(r"\b\d+\b", rewritten)}
        word_num_map = {
            "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
            "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
            "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
            "forty": 40, "fifty": 50, "hundred": 100,
        }
        orig_low = original.lower()
        allowed_nums = set(orig_ints) | {
            val for word, val in word_num_map.items()
            if re.search(rf"\b{word}\b", orig_low)
        }
        if "half" in orig_low and bool(re.search(r"\b50\s*(?:%|percent)\b", rewritten, re.I)):
            allowed_nums.add(50)
        invented_nums = sorted(n for n in (rew_ints - allowed_nums) if n >= 13)
        if invented_nums:
            return False, f"выдуманные числа: {', '.join(str(n) for n in invented_nums[:3])}"
    if language in ("ru", "uk"):
        orig_bullets = [ln for ln in original.splitlines() if _LIST_ITEM_RE.match(ln)]
        if len(orig_bullets) >= 2:
            rew_bullets = [ln for ln in rewritten.splitlines() if _LIST_ITEM_RE.match(ln)]
            if len(rew_bullets) != len(orig_bullets):
                return False, "потеряна структура списка"
    problem = _fact_problem(original, rewritten)
    if problem:
        return False, problem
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
    analysis: dict, *, short_en: bool = False, cfg: dict | None = None
) -> bool:
    p = cfg or {}
    rm = analysis.get("raid_mage_ai_pct") or 0
    rob = analysis.get("roberta_ai_pct") or 0
    desk = analysis.get("desklib_ai_pct") or 0
    sa = analysis.get("superannotate_ai_pct")
    mb = analysis.get("modernbert_ai_pct")
    radar = analysis.get("radar_paraphrase_pct")
    t_sa = int(p.get("target_superannotate_pct", 20))
    if short_en:
        # Short EN gate: require RAID+MAGE <= 20%, RoBERTa <= 25%, and SuperAnnotate RAID <= 20% when present.
        if not (rm <= 20 and rob <= 25):
            return False
        if sa is not None and sa > t_sa:
            return False
        return True
    # Empirical GPTZero 5.0b + ZeroGPT gate (MAGE Longformer & Fast-DetectGPT are diagnostic-only:
    # MAGE false-positived GPTZERO_HUMAN_89 at 100%, Fast-DetectGPT false-positived Orwell at 87%).
    t_desk = int(p.get("target_desklib_pct", EN_TARGET_DESKLIB))
    t_rm = int(p.get("target_raid_mage_pct", 15))
    t_rob = int(p.get("target_roberta_pct", 25))
    t_mb = int(p.get("target_modernbert_pct", 25))
    t_rad = int(p.get("target_radar_pct", 20))
    if not (desk <= t_desk and rm <= t_rm and rob <= t_rob):
        return False
    if sa is not None and sa > t_sa:
        return False
    if mb is not None and mb > t_mb:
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
    best_key = _en_candidate_key(best_eval) if language == "en" else (best_score, best_score, best_score)
    runs = 0

    if (language == "en" and _en_is_all_green(best_eval)) or (language != "en" and best_score <= TARGET_AI_PCT):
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
                orig_para if idx % 2 == 0 else best_text,
                temperature=mt,
                top_p=0.91,
                seed=seed + len(orig_para) % 37,
                extra_hint=(
                    "Use natural varied rhythm while strictly preserving exact meaning and terms." + uk_guard
                ),
            )
        cand = _restore_code_marks(
            orig_para, _clean_invisible(cand, normalize_en_quotes=(language == "en"))
        )
        if cand.strip().lower() == orig_para.strip().lower():
            continue
        ok, _ = _is_output_sane(orig_para, cand, language)
        if not ok:
            continue
        ev = _analyze_ai_score(cand, language)
        ev_key = _en_candidate_key(ev) if language == "en" else (ev["score_pct"], ev["score_pct"], ev["score_pct"])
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
) -> tuple[str | None, int, int, str]:
    """Run one hot sequential CMU HIP trajectory with zero detector reloads inside."""
    current = orig_chunk
    accepted_rounds = 0
    attempt = 0
    last_reason = ""

    while True:
        if cancel_event is not None and cancel_event.is_set():
            return (current if accepted_rounds > 0 else None), accepted_rounds, attempt, "CANCELLED"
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
                _restore_code_marks(
                    orig_chunk, _clean_invisible(cand, normalize_en_quotes=True)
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
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", candidate.strip()) if s.strip()]
    if len(sents) < 2:
        return candidate, ev

    scored: list[tuple[int, int, str]] = []
    for i, s in enumerate(sents):
        if len(s) < 20:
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
                        _restore_code_marks(sent, _clean_invisible(rew, normalize_en_quotes=True))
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

    # Try replacing individual flagged sentences and combinations; keep lowest valid RADAR passing all 5 fast gates.
    trial_texts: list[str] = []
    for idx, alts in replacements.items():
        for alt in alts:
            arr = list(sents)
            arr[idx] = alt
            trial_texts.append(" ".join(arr))
    if len(replacements) == 2:
        (i1, a1), (i2, a2) = list(replacements.items())
        for alt1 in a1[:2]:
            for alt2 in a2[:2]:
                arr = list(sents)
                arr[i1] = alt1
                arr[i2] = alt2
                trial_texts.append(" ".join(arr))

    for trial in trial_texts:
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

    # Build ordered output slots + mutable rewrite unit descriptors.
    slots: list[dict] = []
    units: list[dict] = []
    for should_rewrite, chunk in chunks:
        if not should_rewrite:
            slots.append({"kind": "fixed", "text": chunk})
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
                        "best_rank": (9, 9, 9, 999, 999, 999, 999, 999.0, 999.0, 999),
                        "best_eval": None,
                        "last_reason": "",
                    }
                    units.append(u)
                    item_refs.append({"prefix": prefix, "fixed": None, "unit": u})
            slots.append({"kind": "list", "items": item_refs})
        else:
            u = {
                "orig": chunk,
                "is_list_item": False,
                "short_en": _is_short_en(chunk),
                "done": False,
                "best_text": None,
                "best_accepted": 0,
                "best_rank": (9, 9, 9, 999, 999, 999, 999, 999.0, 999.0, 999),
                "best_eval": None,
                "last_reason": "",
            }
            units.append(u)
            slots.append({"kind": "unit", "unit": u})

    def _assemble_slots() -> tuple[str, list[dict[str, str]]]:
        out_blocks: list[str] = []
        kept_local: list[dict[str, str]] = []
        for slot in slots:
            if slot["kind"] == "fixed":
                out_blocks.append(slot["text"])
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
            else:
                u_item = slot["unit"]
                chosen = u_item["best_text"] if u_item["best_text"] is not None else u_item["orig"]
                if u_item["best_text"] is None:
                    kept_local.append({
                        "starts": u_item["orig"][:60],
                        "reason": u_item["last_reason"] or "не прошёл проверку",
                    })
                out_blocks.append(chosen)
        return "\n\n".join(out_blocks).strip(), kept_local

    total_passes = 0
    max_accepted = 0
    est_total = float(max(1, len(units)) * eff_wave_size * 2)
    step_counter = 0
    cached_final: tuple[str, dict] | None = None

    for wave in range(1, eff_max_waves + 1):
        if cancel_event is not None and cancel_event.is_set():
            break
        pending = [u for u in units if not u["done"]]
        if not pending:
            break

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
                cand_key = _en_candidate_key(ev)
                rank = (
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
                    "EN wave %d/%d part %d/%d AUDIT (short=%s acc=%d CV=%.2f max_w=%d desk=%s rm=%s sa=%s rob=%s mage=%s mb=%s radar=%s fdg=%s green=%s rhythm=%s)",
                    wave, eff_max_waves, u_idx, len(pending), u["short_en"], acc, cv, max_w,
                    ev.get("desklib_ai_pct"), ev.get("raid_mage_ai_pct"), ev.get("superannotate_ai_pct"),
                    ev.get("roberta_ai_pct"), ev.get("mage_ai_pct"), ev.get("modernbert_ai_pct"),
                    ev.get("radar_paraphrase_pct"), ev.get("fast_detectgpt_pct"),
                    all_green, rhythm_ok,
                )
                if all_green and rhythm_ok:
                    u["done"] = True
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
        source_text = best_text if (step % 2 == 1 and best_text is not None) else chunk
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

        candidate = _restore_code_marks(
            chunk, _clean_invisible(candidate, normalize_en_quotes=False)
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
        log.info(
            "Wave %d pass %d OK (temp=%.2f): local AI score=%d%% issues=%s",
            wave_num, passes_used, temp, score, analysis["issues"],
        )

        if score < best_score:
            best_text = candidate
            best_score = score

        if best_score <= TARGET_AI_PCT:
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
    cleaned = _clean_invisible(text).strip()
    if not cleaned:
        return {
            "text": "",
            "ai_score_before": 0,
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
    blocks = _split_blocks(cleaned)
    chunks = _group_prose_chunks(blocks, max_chars=chunk_limit)

    results: list[str] = []
    orig_aligned: list[str] = []
    kept: list[dict[str, str]] = []
    max_passes = 0

    def fail(message: str, status_val: str = "NEEDS_REVIEW") -> dict:
        return {
            "text": text,
            "ai_score_before": before["score_pct"],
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
                )
                if cancel_event is not None and cancel_event.is_set():
                    _unload_model(client, MODEL_EN)
                    _unload_all_ollama_models(client)
                    _release_neural_detectors()
                    return fail("cancelled", status_val="CANCELLED")

                # Built-in GPTZero-twin strict 6-detector final gate & automatic yellow repair loop
                short_en_final = len(final_text.split()) < int(cfg.get("short_en_word_cutoff", 80)) or len(final_text) < int(cfg.get("short_en_word_cutoff", 80)) * 6
                if bool(cfg.get("strict_paraphrase_gate", True)) and not short_en_final:
                    full_ev = _analyze_ai_score(final_text, "en", use_neural=True, calibrated_en_only=False)
                    if any(full_ev.get(k) is not None for k in ("mage_ai_pct", "radar_paraphrase_pct", "modernbert_ai_pct")):
                        after = {**full_ev, "_all_units_done": after.get("_all_units_done", False)}
                        sentence_audit = _build_sentence_audit(final_text, "en", after, cfg, score_loaded_neural=True)
                        traffic_light, repair_instructions = _evaluate_traffic_light(final_text, "en", after, sentence_audit, cfg)

                        repair_budget = int(cfg.get("max_repair_rounds", 2)) if bool(cfg.get("auto_repair_yellow", True)) else 0
                        best_tuple = (
                            0 if traffic_light == "green" else (1 if traffic_light == "yellow" else 2),
                            max(
                                int(after.get("mage_ai_pct") or 0),
                                int(after.get("radar_paraphrase_pct") or 0),
                                int(after.get("desklib_ai_pct") or 0),
                                int(after.get("raid_mage_ai_pct") or 0),
                            ),
                            final_text,
                            after,
                            sentence_audit,
                            repair_instructions,
                            traffic_light,
                        )
                        for r_idx in range(1, repair_budget + 1):
                            if best_tuple[0] == 0:
                                break
                            if cancel_event is not None and cancel_event.is_set():
                                break
                            log.warning(
                                "Strict 7-detector gate flagged %s (MAGE=%s%% RADAR=%s%% Desklib=%s%%). Auto-repair round %d/%d...",
                                best_tuple[6].upper(),
                                best_tuple[3].get("mage_ai_pct"),
                                best_tuple[3].get("radar_paraphrase_pct"),
                                best_tuple[3].get("desklib_ai_pct"),
                                r_idx,
                                repair_budget,
                            )
                            if progress_cb is not None:
                                progress_cb(float(r_idx), float(repair_budget), f"Auto-repair yellow/red {r_idx}/{repair_budget}")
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
                            )
                            max_passes = max(max_passes, r_passes)
                            if r_kept or (cancel_event is not None and cancel_event.is_set()):
                                continue
                            r_ev = _analyze_ai_score(r_text, "en", use_neural=True, calibrated_en_only=False)
                            r_sents = _build_sentence_audit(r_text, "en", r_ev, cfg, score_loaded_neural=True)
                            r_light, r_repair = _evaluate_traffic_light(r_text, "en", r_ev, r_sents, cfg)
                            cand_tuple = (
                                0 if r_light == "green" else (1 if r_light == "yellow" else 2),
                                max(
                                    int(r_ev.get("mage_ai_pct") or 0),
                                    int(r_ev.get("radar_paraphrase_pct") or 0),
                                    int(r_ev.get("desklib_ai_pct") or 0),
                                    int(r_ev.get("raid_mage_ai_pct") or 0),
                                ),
                                r_text,
                                r_ev,
                                r_sents,
                                r_repair,
                                r_light,
                            )
                            if cand_tuple[:2] < best_tuple[:2]:
                                best_tuple = cand_tuple
                        _, _, final_text, after, sentence_audit, repair_instructions, traffic_light = best_tuple
            else:
                ru_passes_cfg = int(cfg.get("ru_uk_max_passes", RU_UK_MAX_PASSES))
                for should_rewrite, chunk in chunks:
                    if cancel_event is not None and cancel_event.is_set():
                        _unload_model(client, MODEL_MULTI)
                        _unload_all_ollama_models(client)
                        _release_neural_detectors()
                        return fail("cancelled", status_val="CANCELLED")
                    if not should_rewrite:
                        results.append(chunk)
                        orig_aligned.append(chunk)
                        continue

                    if _split_prose_list(chunk) is not None:
                        list_out, list_passes, list_kept = _rewrite_list_block(
                            client, chunk, lang, progress_cb=progress_cb
                        )
                        max_passes = max(max_passes, list_passes)
                        results.append(list_out)
                        orig_aligned.append(chunk)
                        kept.extend(list_kept)
                        continue

                    out, chunk_score, passes, reason = _process_chunk_max(
                        client, chunk, lang, max_passes=ru_passes_cfg, progress_cb=progress_cb
                    )
                    max_passes = max(max_passes, passes)
                    paragraphs = chunk.split("\n\n")
                    if reason and len(paragraphs) > 1:
                        for p in paragraphs:
                            p_out, _, p_passes, p_reason = _process_chunk_max(
                                client, p, lang, max_passes=RU_UK_WAVE_SIZE, progress_cb=progress_cb
                            )
                            max_passes = max(max_passes, p_passes)
                            results.append(p_out)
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
                        orig_aligned.append(chunk)
                    else:
                        results.append(out)
                        orig_aligned.append(chunk)
                        if reason:
                            kept.append({"starts": chunk[:60], "reason": reason})

                _unload_model(client, MODEL_MULTI)
                _unload_all_ollama_models(client)
                final_text = "\n\n".join(results).strip()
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
        short_en_final = _is_short_en(final_text)
        if not sentence_audit:
            sentence_audit = _build_sentence_audit(final_text, "en", after, cfg, score_loaded_neural=False)
            traffic_light, repair_instructions = _evaluate_traffic_light(final_text, "en", after, sentence_audit, cfg)
        all_green_final = _en_is_all_green(after, short_en=short_en_final, cfg=cfg)
        if not all_green_final and all_units_done and not short_en_final:
            all_green_final = (
                (after.get("raid_mage_ai_pct") or 0) <= int(cfg.get("target_raid_mage_pct", 15))
                and (after.get("roberta_ai_pct") or 0) <= int(cfg.get("target_roberta_pct", 25))
                and (after.get("desklib_ai_pct") or 0) <= max(25, int(cfg.get("target_desklib_pct", EN_TARGET_DESKLIB)))
                and (after.get("superannotate_ai_pct") is None or after.get("superannotate_ai_pct") <= int(cfg.get("target_superannotate_pct", 20)))
                and (after.get("modernbert_ai_pct") is None or after.get("modernbert_ai_pct") <= int(cfg.get("target_modernbert_pct", 25)))
                and (after.get("radar_paraphrase_pct") is None or after.get("radar_paraphrase_pct") <= int(cfg.get("target_radar_pct", 20)))
            )
        rhythm_ok, cv, avg_w, max_w, n_sents = _en_rhythm_ok(final_text, max_passes, 3)
        if all_green_final:
            rhythm_ok = (
                max_passes >= 3
                and max_w <= 54
                and (cv >= 0.25 if (n_sents >= 3 and len(final_text.split()) >= 40) else True)
            )
        desk = after.get("desklib_ai_pct") or 0
        notes = list(after["issues"])
        if not short_en_final and not all_green_final and desk > int(cfg.get("target_desklib_pct", EN_TARGET_DESKLIB)):
            notes.append(f"Desklib DeBERTa выше порога надёжности ({desk}% > {cfg.get('target_desklib_pct', EN_TARGET_DESKLIB)}%)")
        if n_sents >= 3 and len(final_text.split()) >= 40 and cv < (0.25 if all_green_final else 0.30):
            notes.append(f"ритм предложений слишком ровный (CV={cv:.2f})")
        if not all_green_final and avg_w > (
            EN_TARGET_AVG_W + 1.0 if n_sents >= 3 and len(final_text.split()) >= 35 else EN_TARGET_AVG_W + 4.0
        ):
            notes.append(f"предложения слишком длинные в среднем ({avg_w:.1f} слов)")
        if max_w > (48 if all_green_final else EN_TARGET_MAX_W):
            notes.append(f"есть слишком длинное предложение ({max_w} слов)")
        strict_ok = (traffic_light == "green") if (
            bool(cfg.get("strict_paraphrase_gate", True))
            and not short_en_final
            and any(after.get(k) is not None for k in ("mage_ai_pct", "radar_paraphrase_pct", "modernbert_ai_pct"))
        ) else True
        status = (
            "READY"
            if (not kept and all_green_final and rhythm_ok and strict_ok)
            else "NEEDS_REVIEW"
        )
        if status == "READY":
            traffic_light = "green"
        after["issues"] = notes
    else:
        status = "READY" if (after["score_pct"] <= int(cfg.get("target_ai_pct_ru_uk", TARGET_AI_PCT)) and not kept) else "NEEDS_REVIEW"
        if status == "READY":
            traffic_light = "green"

    # Always free PyTorch detector weights before returning so the idle MCP process stays lightweight.
    _release_neural_detectors()

    return {
        "text": final_text,
        "ai_score_before": before["score_pct"],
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
    EN: up to 5 sequential CMU HIP trajectories checking rhythm + GPTZero/ZeroGPT-calibrated EN audit
    (Desklib, RAID+MAGE, RoBERTa) + original-anchored stubborn-paragraph repair.
    RU/UK: up to 8 passes with chaining + paragraph tournament guided by XLM-RoBERTa.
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
