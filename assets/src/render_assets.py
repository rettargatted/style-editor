#!/usr/bin/env python3
"""Render original Editorial Ink & Paper banners and pipeline diagrams for style-editor."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS_DIR = ROOT / "assets"
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "chromium",
    "chromium-browser",
]


def find_chrome() -> str:
    for c in CHROME_CANDIDATES:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
        res = subprocess.run(["which", c], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    raise RuntimeError("Google Chrome / Chromium not found.")


BASE_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body {
  background: #141716;
  color: #f4f1ea;
  font-family: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Helvetica Neue", Arial, sans-serif;
  -webkit-font-smoothing: antialiased;
  overflow: hidden;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}
.serif {
  font-family: Georgia, "Times New Roman", serif;
}
"""

LOGO_SVG = """
<svg width="50" height="50" viewBox="0 0 50 50" fill="none" xmlns="http://www.w3.org/2000/svg">
  <rect width="50" height="50" rx="12" fill="#1e2623" stroke="#34d399" stroke-width="2"/>
  <path d="M14 35.5H36" stroke="#34d399" stroke-width="2.4" stroke-linecap="round"/>
  <path d="M19 29.5L31.5 14.5C32.7 13.1 34.8 13.0 36.1 14.2C37.4 15.5 37.4 17.6 36.0 18.9L23.5 31.2L17.2 32.8L19 29.5Z" fill="#34d399"/>
  <path d="M13 18H22" stroke="#9aa8a1" stroke-width="2.2" stroke-linecap="round"/>
  <path d="M13 23.5H19" stroke="#9aa8a1" stroke-width="2.2" stroke-linecap="round"/>
</svg>
"""

CHECK_SVG = """
<svg class="chk" width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
  <path d="M2.8 8.3L6.4 11.9L13.2 4.3" stroke="#1f7a5c" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""

ARROW_DOWN_SVG = """
<svg width="16" height="16" viewBox="0 0 16 16" fill="none" xmlns="http://www.w3.org/2000/svg">
  <path d="M8 2.5V13.5M8 13.5L4 9.5M8 13.5L12 9.5" stroke="#1f7a5c" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""

ARROW_RIGHT_SVG = """
<svg width="24" height="24" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
  <path d="M5 12H19M19 12L13 6M19 12L13 18" stroke="#34d399" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""


def build_cover_html(data: dict) -> str:
    headline_size = data.get("headline_size", 74)
    footer_html = "".join(
        f'<div class="foot-item">{CHECK_SVG}<span>{item}</span></div>'
        for item in data["footer_checks"]
    )
    return f"""<!DOCTYPE html>
<html lang="{data['lang']}">
<head>
<meta charset="utf-8">
<style>
{BASE_CSS}
.canvas {{
  width: 1600px;
  height: 720px;
  padding: 58px 80px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 64px;
  background:
    radial-gradient(ellipse 900px 560px at 82% 50%, rgba(52, 211, 153, 0.08), transparent 70%),
    radial-gradient(ellipse 700px 480px at 14% 20%, rgba(224, 90, 71, 0.05), transparent 65%),
    #141716;
  position: relative;
}}
.left {{
  width: 670px;
  display: flex;
  flex-direction: column;
  justify-content: center;
  gap: 28px;
}}
.brand {{
  display: flex;
  align-items: center;
  gap: 15px;
}}
.brand-name {{
  font-size: 30px;
  font-weight: 700;
  letter-spacing: -0.025em;
  color: #f4f1ea;
}}
.brand-tag {{
  margin-left: 4px;
  font-size: 13px;
  font-weight: 600;
  color: #34d399;
  border: 1px solid rgba(52, 211, 153, 0.35);
  background: rgba(52, 211, 153, 0.09);
  padding: 4px 10px;
  border-radius: 999px;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}}
h1 {{
  font-size: {headline_size}px;
  font-weight: 700;
  line-height: 1.05;
  letter-spacing: -0.02em;
  color: #f7f4ee;
}}
h1 span {{
  color: #34d399;
  font-style: italic;
}}
.subtitle {{
  font-size: 22px;
  line-height: 1.5;
  color: #b5beb9;
  max-width: 610px;
  font-weight: 400;
}}
.pills {{
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 4px;
}}
.pill {{
  font-size: 15px;
  font-weight: 600;
  padding: 8px 15px;
  border-radius: 8px;
  color: #e6ebe8;
  background: #1d2220;
  border: 1px solid #2d3632;
}}
.pill.accent {{
  color: #141716;
  background: #34d399;
  border-color: #34d399;
  font-weight: 700;
}}

/* Manuscript Proofing Card */
.sheet {{
  width: 700px;
  background: #f7f4ee;
  color: #1b221f;
  border-radius: 20px;
  box-shadow: 0 28px 80px rgba(0, 0, 0, 0.45), 0 0 0 1px rgba(255, 255, 255, 0.08);
  overflow: hidden;
  display: flex;
  flex-direction: column;
}}
.sheet-bar {{
  background: #ede8dd;
  border-bottom: 1px solid #dbd4c5;
  padding: 15px 24px;
  display: flex;
  align-items: center;
  justify-content: space-between;
}}
.win-dots {{
  display: flex;
  align-items: center;
  gap: 7px;
}}
.dot {{
  width: 11px;
  height: 11px;
  border-radius: 50%;
  background: #cfc8b8;
}}
.file-route {{
  font-size: 13.5px;
  color: #4c5752;
  font-weight: 600;
}}
.file-route b {{
  color: #1b221f;
}}
.offline-pill {{
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.05em;
  color: #1f7a5c;
  background: #e1f4ec;
  border: 1px solid #b8e3d0;
  padding: 4px 10px;
  border-radius: 999px;
}}
.block {{
  padding: 24px 30px;
}}
.tag-row {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}}
.badge-before {{
  font-size: 12px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.07em;
  color: #c24130;
  background: #fdecea;
  border: 1px solid #f5c6c0;
  padding: 4px 10px;
  border-radius: 6px;
}}
.badge-after {{
  font-size: 12px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.07em;
  color: #19684e;
  background: #e1f4ec;
  border: 1px solid #b8e3d0;
  padding: 4px 10px;
  border-radius: 6px;
}}
.meta-note {{
  font-size: 13px;
  color: #6b7470;
  font-weight: 600;
}}
.prose-before {{
  font-size: 19px;
  line-height: 1.62;
  color: #474d49;
}}
.del {{
  background: #fdecea;
  color: #b43c2c;
  text-decoration: line-through;
  text-decoration-thickness: 2px;
  padding: 1px 6px;
  border-radius: 4px;
}}
.prose-after {{
  font-size: 20px;
  line-height: 1.58;
  color: #161d1a;
  font-weight: 500;
}}
.keep {{
  background: #e1f4ec;
  color: #145a42;
  padding: 1px 6px;
  border-radius: 4px;
  font-weight: 700;
}}
.bridge {{
  margin: 0 30px;
  padding: 11px 16px;
  background: #ece7dc;
  border: 1px dashed #c8c0af;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}}
.bridge-left {{
  display: flex;
  align-items: center;
  gap: 9px;
  font-size: 13.5px;
  font-weight: 700;
  color: #1b221f;
}}
.bridge-right {{
  font-size: 12.5px;
  font-weight: 600;
  color: #1f7a5c;
}}
.sheet-foot {{
  border-top: 1px solid #dbd4c5;
  background: #f0ece3;
  padding: 15px 30px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}}
.foot-item {{
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 13.5px;
  font-weight: 700;
  color: #25302b;
}}
.chk {{
  flex-shrink: 0;
}}
</style>
</head>
<body>
  <div class="canvas">
    <div class="left">
      <div class="brand">
        {LOGO_SVG}
        <span class="brand-name">style-editor</span>
        <span class="brand-tag mono">MCP</span>
      </div>
      <h1 class="serif">{data['headline']}</h1>
      <p class="subtitle">{data['subtitle']}</p>
      <div class="pills">
        <span class="pill accent">{data['pill1']}</span>
        <span class="pill">{data['pill2']}</span>
        <span class="pill">{data['pill3']}</span>
      </div>
    </div>

    <div class="sheet">
      <div class="sheet-bar">
        <div class="win-dots"><span class="dot"></span><span class="dot"></span><span class="dot"></span></div>
        <div class="file-route mono">draft.md &rarr; <b>polished.md</b></div>
        <div class="offline-pill mono">HF_HUB_OFFLINE=1</div>
      </div>

      <div class="block">
        <div class="tag-row">
          <span class="badge-before">{data['before_label']}</span>
          <span class="meta-note">{data['before_note']}</span>
        </div>
        <p class="prose-before serif">{data['before_html']}</p>
      </div>

      <div class="bridge">
        <div class="bridge-left">{ARROW_DOWN_SVG}<span class="mono">{data['bridge_left']}</span></div>
        <div class="bridge-right mono">{data['bridge_right']}</div>
      </div>

      <div class="block">
        <div class="tag-row">
          <span class="badge-after">{data['after_label']}</span>
          <span class="meta-note">{data['after_note']}</span>
        </div>
        <p class="prose-after serif">{data['after_html']}</p>
      </div>

      <div class="sheet-foot">
        {footer_html}
      </div>
    </div>
  </div>
</body>
</html>
"""


def build_pipeline_html(data: dict) -> str:
    cards = []
    for idx, step in enumerate(data["steps"]):
        cards.append(f"""
        <div class="card">
          <div class="card-top">
            <span class="badge mono">{step['num']}</span>
            <span class="tag mono">{step['tag']}</span>
          </div>
          <div class="title serif">{step['title']}</div>
          <div class="desc">{step['desc']}</div>
          <div class="foot mono">{step['foot']}</div>
        </div>
        """)
        if idx < len(data["steps"]) - 1:
            cards.append(f'<div class="arrow">{ARROW_RIGHT_SVG}</div>')
    return f"""<!DOCTYPE html>
<html lang="{data['lang']}">
<head>
<meta charset="utf-8">
<style>
{BASE_CSS}
.canvas {{
  width: 1600px;
  height: 460px;
  padding: 44px 56px 42px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  background:
    radial-gradient(ellipse 900px 300px at 50% 0%, rgba(52, 211, 153, 0.06), transparent 70%),
    #141716;
}}
.header {{
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  border-bottom: 1px solid #2a312e;
  padding-bottom: 16px;
}}
.header h2 {{
  font-size: 31px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: #f7f4ee;
}}
.header span {{
  font-size: 15px;
  font-weight: 600;
  color: #34d399;
}}
.track {{
  display: flex;
  align-items: stretch;
  justify-content: space-between;
  gap: 8px;
  margin-top: 26px;
  flex: 1;
}}
.card {{
  flex: 1;
  background: #f7f4ee;
  color: #1b221f;
  border-radius: 16px;
  padding: 22px 21px 19px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  border-top: 4px solid #1f7a5c;
}}
.card-top {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
}}
.badge {{
  background: #141716;
  color: #34d399;
  font-size: 14px;
  font-weight: 700;
  padding: 5px 10px;
  border-radius: 7px;
  letter-spacing: 0.03em;
}}
.tag {{
  font-size: 11.5px;
  font-weight: 700;
  color: #5c6662;
  text-transform: uppercase;
  letter-spacing: 0.07em;
}}
.title {{
  font-size: 25px;
  font-weight: 700;
  letter-spacing: -0.015em;
  color: #161d1a;
  margin-bottom: 10px;
  line-height: 1.15;
}}
.desc {{
  font-size: 15.5px;
  line-height: 1.46;
  color: #39443f;
  font-weight: 500;
  flex: 1;
}}
.foot {{
  margin-top: 15px;
  padding-top: 11px;
  border-top: 1px solid #d9d2c4;
  font-size: 13px;
  font-weight: 700;
  color: #1f7a5c;
}}
.arrow {{
  display: flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  flex-shrink: 0;
}}
</style>
</head>
<body>
  <div class="canvas">
    <div class="header">
      <h2 class="serif">{data['heading']}</h2>
      <span class="mono">{data['meta']}</span>
    </div>
    <div class="track">
      {''.join(cards)}
    </div>
  </div>
</body>
</html>
"""


COVERS = {
    "cover-en.png": {
        "lang": "en",
        "headline_size": 74,
        "headline": "Write with AI.<br>Sound like a<br><span>human.</span>",
        "subtitle": "A 100% local AI humanizer (EN / RU / UK). Use it standalone in your own Web Chat UI or Terminal CLI — or connect it to any AI assistant via MCP.",
        "pill1": "Web UI · CLI · Any AI",
        "pill2": "100% Local · Offline",
        "pill3": "7 Neural Detectors",
        "before_label": "Before · AI Draft",
        "before_note": "clichés &amp; stiff rhythm",
        "before_html": (
            "It is <span class=\"del\">not just</span> a tool, "
            "<span class=\"del\">but a seamless</span> workflow that helps teams "
            "<span class=\"del\">delve into</span> reporting and cut manual work by "
            "<span class=\"keep\">14%</span> in <span class=\"keep\">2 hours</span>."
        ),
        "bridge_left": "HIP Llama-3-8B · 5+ rounds",
        "bridge_right": "9 semantic guards ✓",
        "after_label": "After · style-editor",
        "after_note": "facts locked · natural flow",
        "after_html": (
            "The setup cuts reporting overhead fast. Teams trimmed manual updates by "
            "<span class=\"keep\">14%</span> and saved <span class=\"keep\">2 hours</span> "
            "per review without changing their spreadsheet exports."
        ),
        "footer_checks": [
            "Numbers &amp; facts intact",
            "7 offline detectors",
            "RAM freed at exit",
        ],
    },
    "cover-ru.png": {
        "lang": "ru",
        "headline_size": 66,
        "headline": "Пишите с ИИ.<br>Звучите как<br><span>человек.</span>",
        "subtitle": "100% локальный AI-хьюманайзер (EN / RU / UK). Работает отдельно через веб-чат или терминал — либо автоматически внутри любой AI через MCP.",
        "pill1": "Веб-чат · CLI · Любая AI",
        "pill2": "100% локально · оффлайн",
        "pill3": "7 нейродетекторов",
        "before_label": "До · черновик ИИ",
        "before_note": "штампы и канцелярит",
        "before_html": (
            "Данное решение представляет собой <span class=\"del\">не просто</span> скрипт, "
            "<span class=\"del\">а бесшовный</span> инструмент, позволяющий "
            "<span class=\"del\">эффективно оптимизировать</span> отчётность на "
            "<span class=\"keep\">14%</span> за <span class=\"keep\">2 часа</span>."
        ),
        "bridge_left": "RAIW-12B · турнир абзацев",
        "bridge_right": "9 проверок смысла ✓",
        "after_label": "После · style-editor",
        "after_note": "факты сохранены · живой стиль",
        "after_html": (
            "Скрипт убирает рутину из отчётов. Команда сократила ручные правки на "
            "<span class=\"keep\">14%</span> и освободила <span class=\"keep\">2 часа</span> "
            "на каждой проверке без смены рабочих таблиц."
        ),
        "footer_checks": [
            "Числа и факты точны",
            "7 оффлайн-детекторов",
            "Память чистится сама",
        ],
    },
    "cover-uk.png": {
        "lang": "uk",
        "headline_size": 66,
        "headline": "Пишіть із ШІ.<br>Звучіть як<br><span>людина.</span>",
        "subtitle": "100% локальний AI-хьюманайзер (EN / RU / UK). Працює окремо через веб-чат або термінал — або автоматично всередині будь-якого ШІ через MCP.",
        "pill1": "Веб-чат · CLI · Будь-який ШІ",
        "pill2": "100% локально · офлайн",
        "pill3": "7 нейродетекторів",
        "before_label": "До · чернетка ШІ",
        "before_note": "штампи й канцелярит",
        "before_html": (
            "Це рішення є <span class=\"del\">не просто</span> скриптом, "
            "<span class=\"del\">а безшовним</span> інструментом, що допомагає "
            "<span class=\"del\">ефективно оптимізувати</span> звітність на "
            "<span class=\"keep\">14%</span> за <span class=\"keep\">2 години</span>."
        ),
        "bridge_left": "RAIW-12B · турнір абзаців",
        "bridge_right": "9 перевірок змісту ✓",
        "after_label": "Після · style-editor",
        "after_note": "факти збережено · живий стиль",
        "after_html": (
            "Скрипт прибирає рутину зі звітів. Команда зменшила ручні правки на "
            "<span class=\"keep\">14%</span> і зекономила <span class=\"keep\">2 години</span> "
            "на кожній перевірці без зміни робочих таблиць."
        ),
        "footer_checks": [
            "Числа й факти точні",
            "7 офлайн-детекторів",
            "Пам’ять чиститься сама",
        ],
    },
}

PIPELINES = {
    "pipeline-en.png": {
        "lang": "en",
        "heading": "How style-editor processes every request",
        "meta": "MCP · 100% OFFLINE · ZERO CREDITS",
        "steps": [
            {
                "num": "01",
                "tag": "Filter",
                "title": "Intake",
                "desc": "Any text length goes through full humanization (zero bypass). Code blocks, URLs, headings, and tables stay isolated.",
                "foot": "zero bypass · prose lists too",
            },
            {
                "num": "02",
                "tag": "Memory",
                "title": "RAM Prep",
                "desc": "Releases cached PyTorch detector weights and empties MPS cache before Ollama loads 8B or 12B models.",
                "foot": "safe on 16 GB RAM",
            },
            {
                "num": "03",
                "tag": "Local LLM",
                "title": "Rewrite",
                "desc": "EN runs CMU HIP Llama-3-8B across 5+ rounds (up to 5 trajectories). RU/UK runs up to 8 RAIW-12B passes + tournament.",
                "foot": "arXiv:2605.19516",
            },
            {
                "num": "04",
                "tag": "Safety",
                "title": "9 Guards",
                "desc": "Locks digits ≥2, units, proper nouns, and stem overlap. Blocks 1st-person drift, emojis, emoticons, and duplicates.",
                "foot": "deterministic checks",
            },
            {
                "num": "05",
                "tag": "Verify",
                "title": "Audit &amp; Free",
                "desc": "Unloads Ollama first, scores prose with 7 offline neural detectors, then clears all caches before returning.",
                "foot": "7/7 caches cleared",
            },
        ],
    },
    "pipeline-ru.png": {
        "lang": "ru",
        "heading": "Как style-editor обрабатывает каждый запрос",
        "meta": "MCP · 100% ОФФЛАЙН · БЕЗ КРЕДИТОВ",
        "steps": [
            {
                "num": "01",
                "tag": "Фильтр",
                "title": "Приём",
                "desc": "Текст любой длины проходит полную гуманизацию без пропусков. Код, ссылки, заголовки и таблицы изолируются.",
                "foot": "без пропусков · и списки",
            },
            {
                "num": "02",
                "tag": "Память",
                "title": "Очистка RAM",
                "desc": "Выгружает кэш всех PyTorch-детекторов и очищает MPS-память перед загрузкой моделей Ollama 8B/12B.",
                "foot": "стабильно на 16 ГБ",
            },
            {
                "num": "03",
                "tag": "Локальная LLM",
                "title": "Перезапись",
                "desc": "EN: CMU HIP Llama-3-8B (5+ раундов, до 5 траекторий). RU/UK: до 8 проходов RAIW-12B + турнир абзацев.",
                "foot": "arXiv:2605.19516",
            },
            {
                "num": "04",
                "tag": "Защита",
                "title": "9 проверок",
                "desc": "Сохраняет числа ≥2, единицы, имена и смысл. Блокирует выдумки от 1-го лица, эмодзи, смайлики и дубли фраз.",
                "foot": "строгие фильтры",
            },
            {
                "num": "05",
                "tag": "Итог",
                "title": "Аудит и сброс",
                "desc": "Сначала выгружает Ollama, затем оценивает текст 7 оффлайн-детекторами и освобождает всю память на выходе.",
                "foot": "7/7 кэшей очищено",
            },
        ],
    },
    "pipeline-uk.png": {
        "lang": "uk",
        "heading": "Як style-editor обробляє кожен запит",
        "meta": "MCP · 100% ОФЛАЙН · БЕЗ КРЕДИТІВ",
        "steps": [
            {
                "num": "01",
                "tag": "Фільтр",
                "title": "Прийом",
                "desc": "Текст будь-якої довжини проходить повну гуманізацію без пропусків. Код, посилання, заголовки й таблиці ізолюються.",
                "foot": "без пропусків · і списки",
            },
            {
                "num": "02",
                "tag": "Пам’ять",
                "title": "Очищення RAM",
                "desc": "Вивантажує кеш усіх PyTorch-детекторів і очищує MPS-пам’ять перед завантаженням моделей Ollama 8B/12B.",
                "foot": "стабільно на 16 ГБ",
            },
            {
                "num": "03",
                "tag": "Локальна LLM",
                "title": "Перезапис",
                "desc": "EN: CMU HIP Llama-3-8B (5+ раундів, до 5 траєкторій). RU/UK: до 8 проходів RAIW-12B + турнір абзаців.",
                "foot": "arXiv:2605.19516",
            },
            {
                "num": "04",
                "tag": "Захист",
                "title": "9 перевірок",
                "desc": "Зберігає числа ≥2, одиниці, назви й зміст. Блокує вигадки від 1-ї особи, емодзі, смайлики та дублі речень.",
                "foot": "строгі фільтри",
            },
            {
                "num": "05",
                "tag": "Підсумок",
                "title": "Аудит і скидання",
                "desc": "Спочатку вивантажує Ollama, потім оцінює текст 7 офлайн-детекторами і звільняє всю пам’ять на виході.",
                "foot": "7/7 кешів очищено",
            },
        ],
    },
}


def render(chrome: str, html: str, out_path: Path, width: int, height: int) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as tmp:
        tmp.write(html)
        html_path = tmp.name
    try:
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            f"--window-size={width},{height}",
            f"--screenshot={out_path}",
            f"file://{html_path}",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            raise RuntimeError(f"Chrome failed ({res.returncode}): {res.stderr.strip()}")
        print(f"Rendered {out_path.name} ({width}x{height}, {out_path.stat().st_size // 1024} KB)")
    finally:
        try:
            os.unlink(html_path)
        except OSError:
            pass


def main() -> None:
    chrome = find_chrome()
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    for name, data in COVERS.items():
        render(chrome, build_cover_html(data), ASSETS_DIR / name, 1600, 720)
    for name, data in PIPELINES.items():
        render(chrome, build_pipeline_html(data), ASSETS_DIR / name, 1600, 460)


if __name__ == "__main__":
    main()
