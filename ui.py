#!/usr/bin/env python3
"""Standalone local Studio Workbench & Web Chat UI for style-editor (127.0.0.1 only, zero extra deps)."""

from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

os.environ.setdefault("HF_HUB_OFFLINE", "1")

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config as app_config  # noqa: E402
import server  # noqa: E402

MAX_TEXT_CHARS = 100_000
MAX_BODY_BYTES = 1_500_000
ALLOWED_LANGUAGES = {"auto", "en", "ru", "uk"}
ALLOWED_PROFILES = {"chat", "mcp"}

_job_lock = threading.Lock()
_cancel_lock = threading.Lock()
_active_cancel_event: threading.Event | None = None

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<script>
try {
  var _savedScheme = localStorage.getItem("color-scheme");
  if (_savedScheme === "light" || _savedScheme === "dark") {
    document.querySelector('meta[name="color-scheme"]').content = _savedScheme;
  }
} catch (e) {}
</script>
<title>style-editor — Local AI Humanizer Workbench</title>
<style>
  :root {
    color-scheme: light dark;
    --bg: light-dark(#f2efe8, #121514);
    --surface: light-dark(#ffffff, #191d1b);
    --surface-2: light-dark(#ebe6dc, #202623);
    --surface-3: light-dark(#e1dbd0, #28302c);
    --border: light-dark(#d5cec0, #2f3833);
    --text: light-dark(#171c19, #f3f0e9);
    --muted: light-dark(#525e57, #9daaa3);
    --accent: light-dark(#157354, #34d399);
    --accent-ink: light-dark(#ffffff, #0a1b14);
    --accent-soft: light-dark(#dff4eb, #133126);
    --yellow: light-dark(#9a6100, #fbbf24);
    --yellow-bg: light-dark(#fef3c7, #33270d);
    --yellow-border: light-dark(#e5b34c, #6e5214);
    --danger: light-dark(#b42318, #f87171);
    --danger-bg: light-dark(#fee4e2, #381917);
    --danger-border: light-dark(#e07067, #7a2d28);
    --paper: light-dark(#fbfaf6, #1d2220);
    --paper-border: light-dark(#ddd5c6, #323c37);
    --console-bg: light-dark(#171b19, #0c0f0e);
    --console-text: #d8e1dc;
    --radius: 10px;
    --radius-sm: 6px;
    --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    --sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "Helvetica Neue", Arial, sans-serif;
    accent-color: var(--accent);
    scrollbar-color: var(--border) transparent;
  }

  :root:has(> head > meta[name="color-scheme"][content="dark"]) {
    color-scheme: dark;
  }
  :root:has(> head > meta[name="color-scheme"][content="light"]) {
    color-scheme: light;
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { height: 100%; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: var(--sans);
    font-size: 14px;
    line-height: 1.5;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  button, input, select, textarea { font: inherit; color: inherit; }
  button { cursor: pointer; }
  :focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }

  /* Header */
  header.topbar {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 14px;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    flex-shrink: 0;
    flex-wrap: wrap;
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 8px;
    font-weight: 700;
    font-size: 15px;
    letter-spacing: -0.01em;
    margin-right: 4px;
  }
  .brand-dot {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: var(--accent);
    display: inline-block;
  }
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
    background: var(--surface-2);
    border: 1px solid var(--border);
    color: var(--text);
    white-space: nowrap;
  }
  .pill.ok { background: var(--accent-soft); border-color: var(--accent); color: var(--accent); }
  .pill.warn { background: var(--yellow-bg); border-color: var(--yellow-border); color: var(--yellow); }
  .pill.err { background: var(--danger-bg); border-color: var(--danger-border); color: var(--danger); }
  .spacer { flex: 1; }

  .top-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    min-height: 36px;
    padding: 6px 12px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border);
    background: var(--surface-2);
    color: var(--text);
    font-size: 13px;
    font-weight: 600;
    transition: background 0.12s, border-color 0.12s;
  }
  .btn:hover:not(:disabled) { background: var(--surface-3); }
  .btn:disabled { opacity: 0.5; cursor: not-allowed; }
  .btn.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--accent-ink);
  }
  .btn.primary:hover:not(:disabled) { filter: brightness(0.95); }
  .btn.danger {
    background: var(--danger-bg);
    border-color: var(--danger-border);
    color: var(--danger);
  }
  .btn.yellow {
    background: var(--yellow-bg);
    border-color: var(--yellow-border);
    color: var(--yellow);
  }
  .btn.sm { min-height: 30px; padding: 3px 9px; font-size: 12px; }
  .btn.active { border-color: var(--accent); background: var(--accent-soft); color: var(--accent); }
  .badge-count {
    font-family: var(--mono);
    font-size: 11px;
    padding: 1px 6px;
    border-radius: 999px;
    background: var(--yellow-bg);
    color: var(--yellow);
  }
  .badge-count.err { background: var(--danger-bg); color: var(--danger); }

  /* Main workspace layout */
  .workspace {
    flex: 1;
    display: flex;
    min-height: 0;
    overflow: hidden;
  }
  .chat-col {
    flex: 1;
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
  }
  .messages {
    flex: 1;
    overflow-y: auto;
    padding: 16px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  /* Empty state */
  .empty-state {
    max-width: 660px;
    margin: auto;
    padding: 28px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    text-align: left;
  }
  .empty-state h2 { font-size: 20px; margin-bottom: 8px; }
  .empty-state p { color: var(--muted); margin-bottom: 16px; }
  .empty-steps { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin-bottom: 16px; }
  .step-box {
    padding: 12px;
    border-radius: var(--radius-sm);
    background: var(--surface-2);
    border: 1px solid var(--border);
    font-size: 13px;
  }
  .step-box strong { display: block; margin-bottom: 3px; color: var(--text); }
  .step-box span { color: var(--muted); font-size: 12px; }

  /* Chat cards */
  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    max-width: 920px;
    width: 100%;
  }
  .card.user {
    align-self: flex-end;
    background: var(--surface-2);
    max-width: 780px;
  }
  .card.system {
    font-family: var(--mono);
    font-size: 12px;
    white-space: pre-wrap;
    background: var(--surface-2);
  }
  .card.system.err { border-color: var(--danger-border); background: var(--danger-bg); color: var(--danger); }
  .card-head {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    font-size: 12px;
    color: var(--muted);
  }
  .card-body {
    white-space: pre-wrap;
    word-break: break-word;
    font-size: 14px;
    line-height: 1.65;
  }
  .manuscript {
    background: var(--paper);
    border: 1px solid var(--paper-border);
    border-radius: var(--radius-sm);
    padding: 14px 16px;
    white-space: pre-wrap;
    word-break: break-word;
    font-size: 14.5px;
    line-height: 1.68;
  }
  .sent-hl {
    display: inline;
    padding: 1px 3px;
    border-radius: 3px;
    cursor: pointer;
    border: none;
    background: transparent;
    text-align: left;
    line-height: 1.7;
  }
  .sent-hl.green { background: light-dark(#e6f7ef, #132d22); }
  .sent-hl.yellow { background: var(--yellow-bg); box-shadow: inset 0 -2px 0 var(--yellow-border); }
  .sent-hl.red { background: var(--danger-bg); box-shadow: inset 0 -2px 0 var(--danger-border); }
  .sent-hl:hover { filter: brightness(0.95); }

  .card-tabs { display: flex; gap: 4px; }
  .card-actions { display: flex; gap: 6px; flex-wrap: wrap; align-items: center; }
  .repair-box {
    border: 1px solid var(--yellow-border);
    background: var(--yellow-bg);
    border-radius: var(--radius-sm);
    padding: 8px 12px;
    font-size: 12.5px;
    color: var(--text);
  }
  .repair-box summary { cursor: pointer; font-weight: 700; color: var(--yellow); }
  .repair-box ul { margin: 8px 0 0 18px; display: flex; flex-direction: column; gap: 4px; }

  /* Progress strip */
  .progress-strip {
    display: none;
    align-items: center;
    gap: 10px;
    padding: 8px 14px;
    background: var(--surface-2);
    border-top: 1px solid var(--border);
    font-size: 12.5px;
    flex-shrink: 0;
  }
  .progress-strip.visible { display: flex; }
  .progress-strip progress { flex: 1; max-width: 240px; height: 8px; accent-color: var(--accent); }
  .progress-msg { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--muted); font-family: var(--mono); font-size: 12px; }

  /* Composer */
  .composer {
    background: var(--surface);
    border-top: 1px solid var(--border);
    padding: 10px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    flex-shrink: 0;
  }
  .composer textarea {
    width: 100%;
    min-height: 78px;
    max-height: 220px;
    resize: vertical;
    padding: 10px 12px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border);
    background: var(--paper);
    line-height: 1.5;
  }
  .composer-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  select, input[type="text"], input[type="number"] {
    min-height: 34px;
    padding: 4px 9px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border);
    background: var(--surface-2);
  }

  /* Right Inspector Panel */
  aside.inspector {
    width: 340px;
    min-width: 280px;
    background: var(--surface);
    border-left: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    overflow: hidden;
    flex-shrink: 0;
  }
  aside.inspector.collapsed { display: none; }
  .panel-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 10px 12px;
    border-bottom: 1px solid var(--border);
    font-weight: 700;
    font-size: 13px;
    flex-shrink: 0;
  }
  .inspector-body {
    flex: 1;
    overflow-y: auto;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .gauge-card {
    padding: 12px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border);
    background: var(--surface-2);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }
  .gauge-score { font-family: var(--mono); font-size: 26px; font-weight: 800; line-height: 1; }
  .gauge-label { font-size: 12px; color: var(--muted); }
  .det-list { display: flex; flex-direction: column; gap: 9px; }
  .det-row { display: flex; flex-direction: column; gap: 3px; font-size: 12px; }
  .det-top { display: flex; justify-content: space-between; align-items: center; }
  .det-name { font-weight: 600; }
  .det-val { font-family: var(--mono); }
  .bar-track {
    position: relative;
    height: 8px;
    border-radius: 999px;
    background: var(--surface-3);
    overflow: visible;
  }
  .bar-fill {
    height: 100%;
    border-radius: 999px;
    background: var(--accent);
    transition: width 0.2s;
  }
  .bar-fill.yellow { background: var(--yellow); }
  .bar-fill.red { background: var(--danger); }
  .bar-thr {
    position: absolute;
    top: -3px;
    bottom: -3px;
    width: 2px;
    background: var(--text);
    opacity: 0.65;
  }
  .sent-card {
    padding: 8px 10px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border);
    background: var(--surface-2);
    font-size: 12px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }
  .sent-card.yellow { border-color: var(--yellow-border); background: var(--yellow-bg); }
  .sent-card.red { border-color: var(--danger-border); background: var(--danger-bg); }
  .sent-reasons { color: var(--muted); font-size: 11.5px; }

  /* Bottom Live Diagnostic Console */
  section.console-drawer {
    height: 195px;
    min-height: 120px;
    background: var(--console-bg);
    color: var(--console-text);
    border-top: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    flex-shrink: 0;
  }
  section.console-drawer.collapsed { display: none; }
  .console-head {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 5px 12px;
    border-bottom: 1px solid #2b332f;
    font-size: 12px;
    flex-shrink: 0;
    flex-wrap: wrap;
  }
  .console-head .title { font-weight: 700; margin-right: 6px; color: #f3f0e9; }
  .console-head .btn { background: #1e2421; border-color: #343f3a; color: #dce5e0; min-height: 26px; padding: 2px 8px; font-size: 11.5px; }
  .console-head .btn.active { background: #133126; border-color: #34d399; color: #34d399; }
  .console-logs {
    flex: 1;
    overflow-y: auto;
    padding: 8px 12px;
    font-family: var(--mono);
    font-size: 12px;
    line-height: 1.5;
  }
  .log-line { display: flex; gap: 8px; white-space: pre-wrap; word-break: break-word; }
  .log-ts { color: #7f8f87; flex-shrink: 0; }
  .log-lvl { font-weight: 700; width: 52px; flex-shrink: 0; }
  .log-lvl.INFO { color: #34d399; }
  .log-lvl.WARNING { color: #fbbf24; }
  .log-lvl.ERROR { color: #f87171; }

  /* Native Settings Dialog (Modern Web Guidance) */
  dialog:modal {
    overscroll-behavior: contain;
    margin: auto;
    padding: 0;
    width: min(760px, 95vw);
    max-height: 90vh;
    border: 1px solid var(--border);
    border-radius: 12px;
    background: var(--surface);
    color: var(--text);
    box-shadow: 0 24px 60px rgba(0, 0, 0, 0.45);
  }
  dialog[open] { display: flex; flex-direction: column; }
  dialog::backdrop {
    background: rgba(10, 14, 12, 0.62);
    overflow: hidden;
    overscroll-behavior: contain;
  }
  .dlg-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 14px 18px;
    border-bottom: 1px solid var(--border);
  }
  .dlg-head h1 { font-size: 17px; font-weight: 700; }
  .dlg-body {
    flex: 1;
    overflow-y: auto;
    padding: 16px 18px;
    display: flex;
    flex-direction: column;
    gap: 16px;
  }
  .dlg-foot {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
    padding: 12px 18px;
    border-top: 1px solid var(--border);
    flex-wrap: wrap;
  }
  .sync-card {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 12px 14px;
    border-radius: var(--radius-sm);
    background: var(--accent-soft);
    border: 1px solid var(--accent);
  }
  .sync-card strong { display: block; font-size: 13.5px; }
  .sync-card span { display: block; font-size: 12px; color: var(--muted); }
  input[type="checkbox"][switch] {
    accent-color: var(--accent);
    width: 42px;
    height: 24px;
    cursor: pointer;
    flex-shrink: 0;
  }
  .profile-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    padding: 10px 12px;
    border-radius: var(--radius-sm);
    background: var(--surface-2);
    border: 1px solid var(--border);
  }
  .cfg-section {
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .cfg-section h3 { font-size: 13px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }
  .cfg-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 10px;
  }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: 12.5px; }
  .field label { font-weight: 600; color: var(--text); }
  .field small { color: var(--muted); font-size: 11px; }
  .check-field {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 13px;
    cursor: pointer;
  }
  .check-field input[type="checkbox"] { width: 17px; height: 17px; accent-color: var(--accent); }

  /* Toast */
  .toast {
    position: fixed;
    bottom: 18px;
    right: 18px;
    padding: 9px 14px;
    border-radius: var(--radius-sm);
    background: var(--surface);
    border: 1px solid var(--accent);
    color: var(--text);
    font-size: 13px;
    font-weight: 600;
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.25);
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.18s;
    z-index: 9999;
  }
  .toast.show { opacity: 1; }

  @media (max-width: 960px) {
    aside.inspector { position: fixed; right: 0; top: 53px; bottom: 0; z-index: 50; width: min(340px, 92vw); box-shadow: -8px 0 30px rgba(0,0,0,0.3); }
  }
</style>
</head>
<body>

<header class="topbar">
  <div class="brand"><span class="brand-dot" aria-hidden="true"></span>style-editor</div>
  <span id="health-pill" class="pill">Ollama…</span>
  <span id="sync-pill" class="pill ok">Чат = AI (MCP)</span>
  <div class="spacer"></div>
  <div class="top-actions">
    <button id="btn-toggle-inspector" class="btn sm active" type="button">Детектор (7)</button>
    <button id="btn-toggle-console" class="btn sm active" type="button">Консоль <span id="console-badge" class="badge-count" hidden>0</span></button>
    <button id="btn-open-settings" class="btn sm" type="button" command="show-modal" commandfor="settings-dialog">Настройки</button>
  </div>
</header>

<div class="workspace">
  <main class="chat-col">
    <div id="messages" class="messages" aria-live="polite">
      <div id="empty-state" class="empty-state">
        <h2 id="empty-title">Локальная студия AI-хьюманайзера</h2>
        <p id="empty-desc">Все 7 нейродетекторов (включая MAGE Longformer и RADAR — локальный аналог GPTZero 5.0b) встроены прямо сюда. Черновики не покидают ваш компьютер.</p>
        <div class="empty-steps">
          <div class="step-box"><strong id="step1-t">1. Вставьте текст</strong><span id="step1-d">EN, RU или UK — любой длины, или загрузите .txt / .md</span></div>
          <div class="step-box"><strong id="step2-t">2. Хьюманизация + автопочинка</strong><span id="step2-d">Если выпадает жёлтый, сервер сам дочинивает предложения</span></div>
          <div class="step-box"><strong id="step3-t">3. Разбор и синхронизация</strong><span id="step3-d">Кликайте жёлтые фразы; настройки синхронятся с вашей AI</span></div>
        </div>
        <div class="card-actions">
          <label class="btn sm" style="cursor:pointer;">
            <span id="btn-upload-lbl">Загрузить .txt / .md</span>
            <input id="file-input" type="file" accept=".txt,.md,text/plain,text/markdown" hidden>
          </label>
          <button id="btn-sample-en" class="btn sm" type="button">Пример EN</button>
          <button id="btn-sample-ru" class="btn sm" type="button">Пример RU</button>
        </div>
      </div>
    </div>

    <div id="progress-strip" class="progress-strip" role="status" aria-live="polite">
      <progress id="progress-bar" max="100" value="0"></progress>
      <span id="progress-pct" class="mono">0%</span>
      <span id="progress-msg" class="progress-msg"></span>
      <button id="btn-cancel" class="btn sm danger" type="button">Отмена</button>
    </div>

    <div class="composer">
      <textarea id="input-text" placeholder="Вставьте черновик (EN / RU / UK)… Ctrl+Enter / Cmd+Enter — хьюманизировать"></textarea>
      <div class="composer-bar">
        <select id="lang-select" aria-label="Language">
          <option value="auto">Auto</option>
          <option value="en">EN</option>
          <option value="ru">RU</option>
          <option value="uk">UK</option>
        </select>
        <select id="run-profile-select" aria-label="Profile" hidden>
          <option value="chat">Профиль: Чат</option>
          <option value="mcp">Профиль: AI (MCP)</option>
        </select>
        <button id="btn-polish" class="btn primary" type="button">Хьюманизировать</button>
        <button id="btn-check" class="btn" type="button">Проверить (7 детекторов)</button>
        <button id="btn-status" class="btn" type="button">Статус</button>
        <div class="spacer"></div>
        <span id="char-count" class="mono" style="font-size:12px;color:var(--muted);">0</span>
      </div>
    </div>
  </main>

  <aside id="inspector" class="inspector" aria-label="7-Detector Inspector">
    <div class="panel-head">
      <span id="insp-title">Встроенный детектор (7 моделей)</span>
      <button id="btn-close-inspector" class="btn sm" type="button" aria-label="Close inspector">×</button>
    </div>
    <div class="inspector-body">
      <div class="gauge-card">
        <div>
          <div id="gauge-score" class="gauge-score">—</div>
          <div id="gauge-verdict" class="gauge-label">Нет проверки</div>
        </div>
        <span id="gauge-pill" class="pill">—</span>
      </div>
      <div id="det-bars" class="det-list"></div>
      <div style="border-top:1px solid var(--border);padding-top:10px;">
        <div id="sent-head" style="font-weight:700;font-size:12.5px;margin-bottom:8px;">Разбор по предложениям</div>
        <div id="sent-list" class="det-list">
          <div style="font-size:12px;color:var(--muted);">Запустите «Хьюманизировать» или «Проверить (7 детекторов)», чтобы увидеть оценку каждого предложения.</div>
        </div>
      </div>
    </div>
  </aside>
</div>

<section id="console-drawer" class="console-drawer" aria-label="Diagnostic Console">
  <div class="console-head">
    <span class="title">Консоль диагностики</span>
    <button class="btn active" data-log-filter="ALL" type="button">Все</button>
    <button class="btn" data-log-filter="INFO" type="button">INFO</button>
    <button class="btn" data-log-filter="WARNING" type="button">WARN</button>
    <button class="btn" data-log-filter="ERROR" type="button">ERROR</button>
    <div class="spacer"></div>
    <button id="btn-copy-logs" class="btn" type="button">Копировать лог</button>
    <button id="btn-clear-logs" class="btn" type="button">Очистить</button>
  </div>
  <div id="console-logs" class="console-logs"></div>
</section>

<dialog id="settings-dialog" closedby="any" aria-labelledby="dlg-title">
  <div class="dlg-head">
    <h1 id="dlg-title">Настройки style-editor</h1>
    <button id="btn-close-settings" class="btn sm" type="button" command="close" commandfor="settings-dialog" aria-label="Close">×</button>
  </div>
  <div class="dlg-body">
    <div class="sync-card">
      <div>
        <strong id="lbl-sync">Синхронизировать настройки чата и подключённой AI (MCP)</strong>
        <span id="lbl-sync-desc">Включено: любые изменения сразу применяются и здесь, и в Claude / Cursor / Codex / Antigravity.</span>
      </div>
      <input id="cfg-sync" type="checkbox" switch checked aria-labelledby="lbl-sync">
    </div>

    <div id="profile-bar" class="profile-bar" hidden>
      <button id="tab-prof-chat" class="btn sm active" type="button">Локальный чат (UI/CLI)</button>
      <button id="tab-prof-mcp" class="btn sm" type="button">Подключённая AI (MCP)</button>
      <div class="spacer"></div>
      <button id="btn-copy-chat-to-mcp" class="btn sm" type="button">Чат → AI</button>
      <button id="btn-copy-mcp-to-chat" class="btn sm" type="button">AI → Чат</button>
    </div>

    <div class="cfg-section">
      <h3>Интерфейс и тема</h3>
      <div class="cfg-grid">
        <div class="field">
          <label for="cfg-theme">Тема</label>
          <select id="cfg-theme">
            <option value="system">Системная</option>
            <option value="dark">Тёмная</option>
            <option value="light">Светлая</option>
          </select>
        </div>
        <div class="field">
          <label for="cfg-ui-lang">Язык интерфейса</label>
          <select id="cfg-ui-lang">
            <option value="ru">Русский</option>
            <option value="en">English</option>
            <option value="uk">Українська</option>
          </select>
        </div>
      </div>
    </div>

    <div class="cfg-section">
      <h3>Модели и Ollama</h3>
      <div class="cfg-grid">
        <div class="field"><label for="p-ollama_base_url">Ollama URL</label><input id="p-ollama_base_url" type="text"></div>
        <div class="field"><label for="p-model_en">EN модель</label><input id="p-model_en" type="text"></div>
        <div class="field"><label for="p-model_multi">RU / UK модель</label><input id="p-model_multi" type="text"></div>
        <div class="field"><label for="p-keep_alive">Keep-Alive</label><input id="p-keep_alive" type="text" placeholder="3m"></div>
      </div>
    </div>

    <div class="cfg-section">
      <h3>Волновой движок и автопочинка жёлтых</h3>
      <div class="cfg-grid">
        <div class="field"><label for="p-hip_rounds">Раунды HIP (3–8)</label><input id="p-hip_rounds" type="number" min="3" max="8"></div>
        <div class="field"><label for="p-hip_wave_size">Траекторий в волне (1–4)</label><input id="p-hip_wave_size" type="number" min="1" max="4"></div>
        <div class="field"><label for="p-hip_max_waves">Макс. EN волн (1–10)</label><input id="p-hip_max_waves" type="number" min="1" max="10"></div>
        <div class="field"><label for="p-ru_uk_max_passes">Макс. проходов RU/UK (4–30)</label><input id="p-ru_uk_max_passes" type="number" min="4" max="30"></div>
        <div class="field"><label for="p-chunk_max_chars">Размер чанка, симв. (600–4000)</label><input id="p-chunk_max_chars" type="number" min="600" max="4000"></div>
        <div class="field"><label for="p-max_repair_rounds">Авторемонт жёлтых, раунды (0–5)</label><input id="p-max_repair_rounds" type="number" min="0" max="5"></div>
      </div>
      <div class="cfg-grid">
        <label class="check-field"><input id="p-strict_paraphrase_gate" type="checkbox"><span>Строгий 6-детекторный гейт (MAGE + RADAR)</span></label>
        <label class="check-field"><input id="p-auto_repair_yellow" type="checkbox"><span>Автоматически дочинивать жёлтый / красный</span></label>
      </div>
    </div>

    <div class="cfg-section">
      <h3>Пороги 7 детекторов (%)</h3>
      <div class="cfg-grid">
        <div class="field"><label for="p-target_desklib_pct">Desklib DeBERTa</label><input id="p-target_desklib_pct" type="number" min="0" max="100"></div>
        <div class="field"><label for="p-target_raid_mage_pct">RAID+MAGE ModernBERT</label><input id="p-target_raid_mage_pct" type="number" min="0" max="100"></div>
        <div class="field"><label for="p-target_roberta_pct">RoBERTa</label><input id="p-target_roberta_pct" type="number" min="0" max="100"></div>
        <div class="field"><label for="p-target_mage_pct">MAGE Longformer</label><input id="p-target_mage_pct" type="number" min="0" max="100"></div>
        <div class="field"><label for="p-target_radar_pct">RADAR Paraphrase</label><input id="p-target_radar_pct" type="number" min="0" max="100"></div>
        <div class="field"><label for="p-target_modernbert_pct">ModernBERT-8K</label><input id="p-target_modernbert_pct" type="number" min="0" max="100"></div>
        <div class="field"><label for="p-target_ai_pct_ru_uk">Порог RU/UK (общий)</label><input id="p-target_ai_pct_ru_uk" type="number" min="0" max="100"></div>
        <div class="field"><label for="p-short_en_word_cutoff">Короткий EN до (слов)</label><input id="p-short_en_word_cutoff" type="number" min="20" max="150"></div>
      </div>
    </div>

    <div class="cfg-section">
      <h3>Ритм и фильтры безопасности</h3>
      <div class="cfg-grid">
        <div class="field"><label for="p-target_cv">Целевой CV ритма (0.15–0.60)</label><input id="p-target_cv" type="number" step="0.01" min="0.15" max="0.60"></div>
        <div class="field"><label for="p-max_sentence_words">Макс. слов в предложении</label><input id="p-max_sentence_words" type="number" min="24" max="60"></div>
      </div>
      <div class="cfg-grid">
        <label class="check-field"><input id="p-guard_first_person" type="checkbox"><span>Блокировать выдумку от 1-го лица</span></label>
        <label class="check-field"><input id="p-guard_numbers" type="checkbox"><span>Защита чисел и фактов</span></label>
        <label class="check-field"><input id="p-guard_emojis" type="checkbox"><span>Запрет лишних эмодзи/смайлов</span></label>
        <label class="check-field"><input id="p-guard_ru_uk_bullets" type="checkbox"><span>Сохранять списки RU/UK</span></label>
      </div>
    </div>
  </div>
  <div class="dlg-foot">
    <button id="btn-cfg-reset" class="btn danger" type="button">Сбросить</button>
    <div class="spacer"></div>
    <button id="btn-cfg-cancel" class="btn" type="button" command="close" commandfor="settings-dialog">Отмена</button>
    <button id="btn-cfg-save" class="btn primary" type="button">Сохранить</button>
  </div>
</dialog>

<div id="toast" class="toast" role="status" aria-live="polite"></div>

<script>
// Safari fallback for <dialog closedby="any">
if (!('closedBy' in HTMLDialogElement.prototype)) {
  const outside = (e, d) => {
    const r = d.getBoundingClientRect();
    return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
  };
  for (const d of document.querySelectorAll('dialog[closedby="any"]')) {
    let pressed = false;
    d.addEventListener('pointerdown', (e) => { pressed = outside(e, d); });
    d.addEventListener('pointerup', (e) => { if (pressed && outside(e, d)) d.close(); });
  }
}

const I18N = {
  ru: {
    syncOn: 'Чат = AI (MCP)',
    syncOff: 'Раздельные профили',
    polish: 'Хьюманизировать',
    check: 'Проверить (7 детекторов)',
    status: 'Статус',
    cancel: 'Отмена',
    copy: 'Копировать',
    copied: 'Скопировано!',
    recheck: 'Перепроверить (7)',
    fixYellow: 'Дочинить жёлтые',
    cleanTab: 'Чистый текст',
    sentTab: 'Разбор по предложениям',
    whyYellow: 'Почему жёлтое / красное и как исправить',
    saved: 'Настройки сохранены в ~/.style-editor/config.json',
    resetDone: 'Настройки сброшены по умолчанию',
    green: 'ЗЕЛЁНЫЙ · READY',
    yellow: 'ЖЁЛТЫЙ · ПЕРЕФРАЗИРОВАНИЕ',
    red: 'КРАСНЫЙ · AI',
  },
  en: {
    syncOn: 'Chat = AI (MCP)',
    syncOff: 'Separate profiles',
    polish: 'Humanize',
    check: 'Check (7 detectors)',
    status: 'Status',
    cancel: 'Cancel',
    copy: 'Copy',
    copied: 'Copied!',
    recheck: 'Re-check (7)',
    fixYellow: 'Repair yellow',
    cleanTab: 'Clean text',
    sentTab: 'Sentence audit',
    whyYellow: 'Why flagged & how to fix',
    saved: 'Saved to ~/.style-editor/config.json',
    resetDone: 'Settings reset to defaults',
    green: 'GREEN · READY',
    yellow: 'YELLOW · PARAPHRASED',
    red: 'RED · AI',
  },
  uk: {
    syncOn: 'Чат = AI (MCP)',
    syncOff: 'Окремі профілі',
    polish: 'Хьюманізувати',
    check: 'Перевірити (7 детекторів)',
    status: 'Статус',
    cancel: 'Скасувати',
    copy: 'Копіювати',
    copied: 'Скопійовано!',
    recheck: 'Перевірити ще раз',
    fixYellow: 'Доправити жовті',
    cleanTab: 'Чистий текст',
    sentTab: 'Розбір по реченнях',
    whyYellow: 'Чому жовте / червоне і як виправити',
    saved: 'Налаштування збережено',
    resetDone: 'Налаштування скинуто',
    green: 'ЗЕЛЕНИЙ · READY',
    yellow: 'ЖОВТИЙ · ПЕРЕФРАЗУВАННЯ',
    red: 'ЧЕРВОНИЙ · AI',
  },
};

const DET_META = [
  ['desklib', 'Desklib DeBERTa', 'target_desklib_pct'],
  ['raid_mage', 'RAID+MAGE ModernBERT', 'target_raid_mage_pct'],
  ['roberta', 'RoBERTa', 'target_roberta_pct'],
  ['modernbert', 'ModernBERT-8K', 'target_modernbert_pct'],
  ['mage', 'MAGE Longformer', 'target_mage_pct'],
  ['radar', 'RADAR Paraphrase', 'target_radar_pct'],
  ['xlm', 'XLM-RoBERTa (RU/UK)', 'target_ai_pct_ru_uk'],
];

const PROFILE_FIELDS = [
  'ollama_base_url', 'model_en', 'model_multi', 'keep_alive',
  'hip_rounds', 'hip_wave_size', 'hip_max_waves', 'ru_uk_max_passes',
  'chunk_max_chars', 'max_repair_rounds',
  'strict_paraphrase_gate', 'auto_repair_yellow',
  'target_desklib_pct', 'target_raid_mage_pct', 'target_roberta_pct',
  'target_mage_pct', 'target_radar_pct', 'target_modernbert_pct',
  'target_ai_pct_ru_uk', 'short_en_word_cutoff',
  'target_cv', 'max_sentence_words',
  'guard_first_person', 'guard_numbers', 'guard_emojis', 'guard_ru_uk_bullets',
];

let appConfig = null;
let editingProfile = 'chat';
let logFilter = 'ALL';
let logEntries = [];
let warnErrCount = 0;

const $ = (id) => document.getElementById(id);
const messagesEl = $('messages');
const inputEl = $('input-text');
const langEl = $('lang-select');
const runProfEl = $('run-profile-select');
const settingsDlg = $('settings-dialog');

function t(key) {
  const l = (appConfig && appConfig.ui_language) || 'ru';
  return (I18N[l] && I18N[l][key]) || I18N.ru[key] || key;
}

function showToast(msg) {
  const el = $('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.remove('show'), 2400);
}

function applyTheme(theme) {
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (theme === 'light' || theme === 'dark') {
    meta.content = theme;
    try { localStorage.setItem('color-scheme', theme); } catch (e) {}
  } else {
    meta.content = 'light dark';
    try { localStorage.removeItem('color-scheme'); } catch (e) {}
  }
}

function applyUiLanguage() {
  $('btn-polish').textContent = t('polish');
  $('btn-check').textContent = t('check');
  $('btn-status').textContent = t('status');
  $('btn-cancel').textContent = t('cancel');
  updateSyncPill();
}

function updateSyncPill() {
  const synced = !appConfig || appConfig.sync_profiles;
  const pill = $('sync-pill');
  pill.textContent = synced ? t('syncOn') : t('syncOff');
  pill.className = 'pill ' + (synced ? 'ok' : 'warn');
  runProfEl.hidden = synced;
  $('profile-bar').hidden = synced;
}

function appendLog(entry) {
  logEntries.push(entry);
  if (logEntries.length > 600) logEntries.shift();
  if (entry.level === 'WARNING' || entry.level === 'ERROR') {
    warnErrCount++;
    const badge = $('console-badge');
    badge.hidden = false;
    badge.textContent = String(warnErrCount);
    if (entry.level === 'ERROR') badge.classList.add('err');
  }
  renderLogs();
}

function renderLogs() {
  const container = $('console-logs');
  const filtered = logFilter === 'ALL'
    ? logEntries
    : logEntries.filter((x) => x.level === logFilter);
  container.innerHTML = '';
  for (const item of filtered) {
    const row = document.createElement('div');
    row.className = 'log-line';
    const ts = document.createElement('span');
    ts.className = 'log-ts';
    ts.textContent = item.ts || '';
    const lvl = document.createElement('span');
    lvl.className = 'log-lvl ' + (item.level || 'INFO');
    lvl.textContent = item.level === 'WARNING' ? 'WARN' : (item.level || 'INFO');
    const msg = document.createElement('span');
    msg.textContent = item.message || '';
    row.append(ts, lvl, msg);
    container.appendChild(row);
  }
  container.scrollTop = container.scrollHeight;
}

function setBusy(busy, msg = '', cur = 0, total = 0) {
  $('btn-polish').disabled = busy;
  $('btn-check').disabled = busy;
  $('btn-status').disabled = busy;
  const strip = $('progress-strip');
  strip.classList.toggle('visible', busy);
  if (busy) {
    const pct = total > 0 ? Math.min(99, Math.round((cur / total) * 100)) : 0;
    $('progress-bar').value = pct;
    $('progress-pct').textContent = `${pct}%`;
    $('progress-msg').textContent = msg;
  }
}

async function copyText(text, btn) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (e) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
  }
  showToast(t('copied'));
  if (btn) {
    const prev = btn.textContent;
    btn.textContent = t('copied');
    setTimeout(() => { btn.textContent = prev; }, 1300);
  }
}

function removeEmptyState() {
  const e = $('empty-state');
  if (e) e.remove();
}

function appendUserCard(text) {
  removeEmptyState();
  const card = document.createElement('div');
  card.className = 'card user';
  const body = document.createElement('div');
  body.className = 'card-body';
  body.textContent = text;
  card.appendChild(body);
  messagesEl.appendChild(card);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function appendSystemCard(text, isErr = false) {
  removeEmptyState();
  const card = document.createElement('div');
  card.className = 'card system' + (isErr ? ' err' : '');
  card.textContent = text;
  messagesEl.appendChild(card);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function updateInspector(data) {
  const light = data.traffic_light || (data.score_pct <= 15 ? 'green' : (data.score_pct < 65 ? 'yellow' : 'red'));
  const score = data.ai_score_after ?? data.score_pct ?? 0;
  $('gauge-score').textContent = `${score}%`;
  $('gauge-verdict').textContent = light === 'green' ? 'Human / OK' : (light === 'yellow' ? 'Possible AI Paraphrasing' : 'High AI signal');
  const gp = $('gauge-pill');
  gp.textContent = t(light);
  gp.className = 'pill ' + (light === 'green' ? 'ok' : (light === 'yellow' ? 'warn' : 'err'));

  const dets = data.all_detectors || {
    desklib: data.desklib_ai_pct,
    raid_mage: data.raid_mage_ai_pct,
    roberta: data.roberta_ai_pct,
    modernbert: data.modernbert_ai_pct,
    mage: data.mage_ai_pct,
    radar: data.radar_paraphrase_pct,
    xlm: data.xlm_ai_pct,
  };
  const prof = (appConfig && appConfig.chat) || {};
  const bars = $('det-bars');
  bars.innerHTML = '';
  for (const [key, label, thrKey] of DET_META) {
    const val = dets[key];
    if (val === null || val === undefined) continue;
    const thr = Number(prof[thrKey] ?? 25);
    const row = document.createElement('div');
    row.className = 'det-row';
    const top = document.createElement('div');
    top.className = 'det-top';
    const nm = document.createElement('span');
    nm.className = 'det-name';
    nm.textContent = label;
    const vl = document.createElement('span');
    vl.className = 'det-val';
    vl.textContent = `${val}% (≤${thr}%)`;
    top.append(nm, vl);
    const track = document.createElement('div');
    track.className = 'bar-track';
    const fill = document.createElement('div');
    const cls = val <= thr ? '' : (val < 65 ? 'yellow' : 'red');
    fill.className = 'bar-fill ' + cls;
    fill.style.width = `${Math.max(2, Math.min(100, val))}%`;
    const mark = document.createElement('div');
    mark.className = 'bar-thr';
    mark.style.left = `${Math.min(99, thr)}%`;
    mark.title = `Threshold: ${thr}%`;
    track.append(fill, mark);
    row.append(top, track);
    bars.appendChild(row);
  }

  const sl = $('sent-list');
  sl.innerHTML = '';
  const sents = data.sentence_audit || [];
  if (!sents.length) {
    const empty = document.createElement('div');
    empty.style.cssText = 'font-size:12px;color:var(--muted);';
    empty.textContent = 'Нет выделенных предложений.';
    sl.appendChild(empty);
    return;
  }
  for (const s of sents) {
    const c = document.createElement('div');
    c.className = 'sent-card ' + (s.grade === 'green' ? '' : s.grade);
    const hd = document.createElement('div');
    hd.style.cssText = 'display:flex;justify-content:space-between;font-weight:700;';
    hd.innerHTML = `<span>#${s.index}</span><span>${s.ai_pct}% (${s.grade.toUpperCase()})</span>`;
    const txt = document.createElement('div');
    txt.textContent = s.sentence.slice(0, 140) + (s.sentence.length > 140 ? '…' : '');
    c.append(hd, txt);
    if (s.reasons && s.reasons.length) {
      const rs = document.createElement('div');
      rs.className = 'sent-reasons';
      rs.textContent = s.reasons.join(' · ');
      c.appendChild(rs);
    }
    sl.appendChild(c);
  }
}

function appendResultCard(data, elapsedSec, isCheckOnly = false) {
  removeEmptyState();
  updateInspector(data);

  const card = document.createElement('div');
  card.className = 'card';
  const light = data.traffic_light || 'green';
  const textOut = isCheckOnly ? (data.text || inputEl.value) : (data.text || '');

  const head = document.createElement('div');
  head.className = 'card-head';
  const badge = document.createElement('span');
  badge.className = 'pill ' + (light === 'green' ? 'ok' : (light === 'yellow' ? 'warn' : 'err'));
  badge.textContent = t(light);
  head.appendChild(badge);

  const meta = document.createElement('span');
  meta.className = 'mono';
  if (isCheckOnly) {
    meta.textContent = `CHECK · ${data.language || '?'} · ${data.score_pct}% · ${elapsedSec.toFixed(1)}s`;
  } else {
    meta.textContent = `${data.ai_score_before}% → ${data.ai_score_after}% · passes=${data.passes_used} · ${data.profile_used || 'chat'} · ${elapsedSec.toFixed(1)}s`;
  }
  head.appendChild(meta);

  const tabs = document.createElement('div');
  tabs.className = 'card-tabs';
  const tabClean = document.createElement('button');
  tabClean.className = 'btn sm active';
  tabClean.type = 'button';
  tabClean.textContent = t('cleanTab');
  const tabSent = document.createElement('button');
  tabSent.className = 'btn sm';
  tabSent.type = 'button';
  tabSent.textContent = t('sentTab');
  tabs.append(tabClean, tabSent);

  const viewClean = document.createElement('div');
  viewClean.className = 'manuscript';
  viewClean.textContent = textOut;

  const viewSent = document.createElement('div');
  viewSent.className = 'manuscript';
  viewSent.hidden = true;
  const sents = data.sentence_audit || [];
  if (sents.length) {
    for (const s of sents) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'sent-hl ' + s.grade;
      btn.textContent = s.sentence + ' ';
      btn.title = s.reasons && s.reasons.length ? `${s.ai_pct}% — ${s.reasons.join('; ')}` : `${s.ai_pct}%`;
      btn.addEventListener('click', () => {
        showToast(`#${s.index} (${s.ai_pct}%): ${(s.reasons && s.reasons.join('; ')) || 'OK'}`);
      });
      viewSent.appendChild(btn);
    }
  } else {
    viewSent.textContent = textOut;
  }

  tabClean.addEventListener('click', () => {
    tabClean.classList.add('active'); tabSent.classList.remove('active');
    viewClean.hidden = false; viewSent.hidden = true;
  });
  tabSent.addEventListener('click', () => {
    tabSent.classList.add('active'); tabClean.classList.remove('active');
    viewSent.hidden = false; viewClean.hidden = true;
  });

  const actions = document.createElement('div');
  actions.className = 'card-actions';
  const btnCopy = document.createElement('button');
  btnCopy.className = 'btn sm';
  btnCopy.type = 'button';
  btnCopy.setAttribute('command', '--copy');
  btnCopy.textContent = t('copy');
  btnCopy.addEventListener('click', () => copyText(textOut, btnCopy));
  actions.appendChild(btnCopy);

  const btnRecheck = document.createElement('button');
  btnRecheck.className = 'btn sm';
  btnRecheck.type = 'button';
  btnRecheck.textContent = t('recheck');
  btnRecheck.addEventListener('click', () => runCheck(textOut));
  actions.appendChild(btnRecheck);

  if (light !== 'green' && !isCheckOnly) {
    const btnFix = document.createElement('button');
    btnFix.className = 'btn sm yellow';
    btnFix.type = 'button';
    btnFix.textContent = t('fixYellow');
    btnFix.addEventListener('click', () => runPolish(textOut));
    actions.appendChild(btnFix);
  }

  card.append(head, tabs, viewClean, viewSent);

  const rep = data.repair_instructions || [];
  if (rep.length) {
    const det = document.createElement('details');
    det.className = 'repair-box';
    det.open = light !== 'green';
    const sum = document.createElement('summary');
    sum.textContent = `${t('whyYellow')} (${rep.length})`;
    const ul = document.createElement('ul');
    for (const r of rep) {
      const li = document.createElement('li');
      li.textContent = r;
      ul.appendChild(li);
    }
    det.append(sum, ul);
    card.appendChild(det);
  }

  card.appendChild(actions);
  messagesEl.appendChild(card);
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

async function runPolish(overrideText = null) {
  const text = (overrideText !== null ? overrideText : inputEl.value).trim();
  if (!text) return;
  if (overrideText === null) {
    appendUserCard(text);
    inputEl.value = '';
    $('char-count').textContent = '0';
  }
  const prof = (appConfig && !appConfig.sync_profiles) ? runProfEl.value : 'chat';
  setBusy(true, 'Starting local pipeline…', 0, 100);
  const t0 = performance.now();
  try {
    const res = await fetch('/api/polish-stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, language: langEl.value, profile: prof }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
      appendSystemCard(err.error || `HTTP ${res.status}`, true);
      appendLog({ ts: new Date().toTimeString().slice(0, 8), level: 'ERROR', message: err.error || `HTTP ${res.status}` });
      return;
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buf = '';
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const parts = buf.split('\n\n');
      buf = parts.pop() || '';
      for (const block of parts) {
        if (!block.trim() || block.startsWith(':')) continue;
        let evName = 'message';
        let dataStr = '';
        for (const line of block.split('\n')) {
          if (line.startsWith('event:')) evName = line.slice(6).trim();
          else if (line.startsWith('data:')) dataStr += line.slice(5).trim();
        }
        if (!dataStr) continue;
        const payload = JSON.parse(dataStr);
        if (evName === 'log') {
          appendLog(payload);
        } else if (evName === 'progress') {
          setBusy(true, payload.message || '', payload.current || 0, payload.total || 100);
        } else if (evName === 'error') {
          appendSystemCard(payload.error || 'Error', true);
          appendLog({ ts: new Date().toTimeString().slice(0, 8), level: 'ERROR', message: payload.error || 'Error' });
        } else if (evName === 'result') {
          const dt = (performance.now() - t0) / 1000;
          if (payload.status === 'CANCELLED') {
            appendSystemCard('Задача отменена.');
          } else {
            appendResultCard(payload, dt, false);
          }
        }
      }
    }
  } catch (err) {
    appendSystemCard(`Ошибка соединения: ${err}`, true);
  } finally {
    setBusy(false);
    refreshHealth();
  }
}

async function runCheck(overrideText = null) {
  const text = (overrideText !== null ? overrideText : inputEl.value).trim();
  if (!text) return;
  setBusy(true, 'Running 7 offline neural detectors…', 1, 2);
  const t0 = performance.now();
  try {
    const res = await fetch('/api/check', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, language: langEl.value }),
    });
    const data = await res.json();
    if (!res.ok) {
      appendSystemCard(data.error || `HTTP ${res.status}`, true);
      return;
    }
    data.text = text;
    appendResultCard(data, (performance.now() - t0) / 1000, true);
  } catch (err) {
    appendSystemCard(`Check failed: ${err}`, true);
  } finally {
    setBusy(false);
  }
}

async function runStatus() {
  setBusy(true, 'Checking Ollama, models, and 7 detectors…', 1, 2);
  try {
    const res = await fetch('/api/status', { method: 'POST' });
    const data = await res.json();
    if (!res.ok) {
      appendSystemCard(data.error || `HTTP ${res.status}`, true);
      return;
    }
    appendSystemCard(data.status_text || 'No status');
  } catch (err) {
    appendSystemCard(`Status failed: ${err}`, true);
  } finally {
    setBusy(false);
    refreshHealth();
  }
}

async function refreshHealth() {
  try {
    const res = await fetch('/api/health');
    const data = await res.json();
    const p = $('health-pill');
    p.textContent = data.ok ? 'Ollama: OK' : 'Ollama: offline';
    p.className = 'pill ' + (data.ok ? 'ok' : 'err');
  } catch (e) {
    const p = $('health-pill');
    p.textContent = 'Ollama: offline';
    p.className = 'pill err';
  }
}

function populateProfileForm(profName) {
  editingProfile = profName;
  $('tab-prof-chat').classList.toggle('active', profName === 'chat');
  $('tab-prof-mcp').classList.toggle('active', profName === 'mcp');
  const p = appConfig[profName] || {};
  for (const key of PROFILE_FIELDS) {
    const el = $('p-' + key);
    if (!el) continue;
    if (el.type === 'checkbox') el.checked = Boolean(p[key]);
    else el.value = p[key] ?? '';
  }
}

function collectProfileForm() {
  const out = {};
  for (const key of PROFILE_FIELDS) {
    const el = $('p-' + key);
    if (!el) continue;
    if (el.type === 'checkbox') out[key] = el.checked;
    else if (el.type === 'number') out[key] = Number(el.value);
    else out[key] = el.value;
  }
  return out;
}

async function loadConfig() {
  const res = await fetch('/api/config');
  appConfig = await res.json();
  $('cfg-sync').checked = Boolean(appConfig.sync_profiles);
  $('cfg-theme').value = appConfig.theme || 'system';
  $('cfg-ui-lang').value = appConfig.ui_language || 'ru';
  applyTheme(appConfig.theme || 'system');
  applyUiLanguage();
  populateProfileForm(editingProfile);
}

async function saveSettings() {
  const sync = $('cfg-sync').checked;
  const payload = {
    sync_profiles: sync,
    theme: $('cfg-theme').value,
    ui_language: $('cfg-ui-lang').value,
    source_profile: editingProfile,
  };
  payload[editingProfile] = collectProfileForm();
  const res = await fetch('/api/config', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  appConfig = await res.json();
  applyTheme(appConfig.theme);
  applyUiLanguage();
  populateProfileForm(editingProfile);
  settingsDlg.close();
  showToast(t('saved'));
}

// Event bindings
$('btn-polish').addEventListener('click', () => runPolish());
$('btn-check').addEventListener('click', () => runCheck());
$('btn-status').addEventListener('click', runStatus);
$('btn-cancel').addEventListener('click', async () => {
  await fetch('/api/cancel', { method: 'POST' });
  appendLog({ ts: new Date().toTimeString().slice(0, 8), level: 'WARNING', message: 'Cancel requested by user.' });
});

inputEl.addEventListener('input', () => {
  $('char-count').textContent = String(inputEl.value.length);
});
inputEl.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
    e.preventDefault();
    runPolish();
  }
});

$('file-input').addEventListener('change', async (e) => {
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  inputEl.value = await f.text();
  $('char-count').textContent = String(inputEl.value.length);
});
$('btn-sample-en').addEventListener('click', () => {
  inputEl.value = "Small retail businesses rarely struggle because customers dislike their products. More often, they lose cash flow and management time to repetitive back-office tasks that consume nearly half the workweek. On a typical Tuesday morning, a store manager spends hours matching supplier invoices against bank statements, and by the afternoon she is answering ten separate buyer messages asking about delivery status.";
  langEl.value = 'en';
  $('char-count').textContent = String(inputEl.value.length);
});
$('btn-sample-ru').addEventListener('click', () => {
  inputEl.value = "Автоматизация отчётности помогает небольшим командам экономить около 6 часов каждую неделю и снижает количество ошибок при проверке счетов.";
  langEl.value = 'ru';
  $('char-count').textContent = String(inputEl.value.length);
});

$('btn-toggle-inspector').addEventListener('click', (e) => {
  const closed = $('inspector').classList.toggle('collapsed');
  e.currentTarget.classList.toggle('active', !closed);
});
$('btn-close-inspector').addEventListener('click', () => {
  $('inspector').classList.add('collapsed');
  $('btn-toggle-inspector').classList.remove('active');
});
$('btn-toggle-console').addEventListener('click', (e) => {
  const closed = $('console-drawer').classList.toggle('collapsed');
  e.currentTarget.classList.toggle('active', !closed);
  if (!closed) { warnErrCount = 0; $('console-badge').hidden = true; $('console-badge').classList.remove('err'); }
});

document.querySelectorAll('[data-log-filter]').forEach((btn) => {
  btn.addEventListener('click', () => {
    logFilter = btn.dataset.logFilter;
    document.querySelectorAll('[data-log-filter]').forEach((b) => b.classList.toggle('active', b === btn));
    renderLogs();
  });
});
$('btn-clear-logs').addEventListener('click', () => {
  logEntries = [];
  warnErrCount = 0;
  $('console-badge').hidden = true;
  renderLogs();
});
$('btn-copy-logs').addEventListener('click', (e) => {
  const text = logEntries.map((x) => `${x.ts} [${x.level}] ${x.message}`).join('\n');
  copyText(text, e.currentTarget);
});

$('btn-open-settings').addEventListener('click', async () => {
  await loadConfig();
  if (!settingsDlg.open) settingsDlg.showModal();
});
$('cfg-sync').addEventListener('change', () => {
  $('profile-bar').hidden = $('cfg-sync').checked;
});
$('tab-prof-chat').addEventListener('click', () => {
  appConfig[editingProfile] = collectProfileForm();
  populateProfileForm('chat');
});
$('tab-prof-mcp').addEventListener('click', () => {
  appConfig[editingProfile] = collectProfileForm();
  populateProfileForm('mcp');
});
$('btn-copy-chat-to-mcp').addEventListener('click', async () => {
  const res = await fetch('/api/config/copy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ from: 'chat', to: 'mcp' }) });
  appConfig = await res.json();
  populateProfileForm(editingProfile);
  showToast('Чат → AI');
});
$('btn-copy-mcp-to-chat').addEventListener('click', async () => {
  const res = await fetch('/api/config/copy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ from: 'mcp', to: 'chat' }) });
  appConfig = await res.json();
  populateProfileForm(editingProfile);
  showToast('AI → Чат');
});
$('btn-cfg-save').addEventListener('click', saveSettings);
$('btn-cfg-reset').addEventListener('click', async () => {
  const res = await fetch('/api/config/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ profile: 'all' }) });
  appConfig = await res.json();
  $('cfg-sync').checked = appConfig.sync_profiles;
  $('cfg-theme').value = appConfig.theme;
  $('cfg-ui-lang').value = appConfig.ui_language;
  applyTheme(appConfig.theme);
  applyUiLanguage();
  populateProfileForm(editingProfile);
  showToast(t('resetDone'));
});

window.addEventListener('storage', (e) => {
  if (e.key === 'color-scheme') applyTheme(e.newValue || 'system');
});

loadConfig();
refreshHealth();
</script>
</body>
</html>
"""


def _check_ollama_health() -> bool:
    try:
        url = app_config.get_profile("chat").get("ollama_base_url", server.OLLAMA_BASE_URL)
        req = urllib.request.Request(f"{url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def _format_sse(event: str, payload: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")


class StyleEditorHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> tuple[dict | None, tuple[int, str] | None]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None, (HTTPStatus.BAD_REQUEST, "Invalid Content-Length header.")
        if length < 0 or length > MAX_BODY_BYTES:
            return None, (HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request body exceeds size limit.")
        raw = self.rfile.read(length)
        if not raw:
            return None, (HTTPStatus.BAD_REQUEST, "Empty JSON request body.")
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None, (HTTPStatus.BAD_REQUEST, "Malformed JSON payload.")
        if not isinstance(data, dict):
            return None, (HTTPStatus.BAD_REQUEST, "JSON payload must be an object.")
        return data, None

    def _validate_text_request(self, body: dict) -> tuple[str, str, str] | tuple[None, tuple[int, str]]:
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            return None, (HTTPStatus.BAD_REQUEST, "Text cannot be empty.")
        if len(text) > MAX_TEXT_CHARS:
            return None, (
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                f"Text exceeds {MAX_TEXT_CHARS:,} characters limit.",
            )
        lang = body.get("language", "auto")
        if not isinstance(lang, str) or lang not in ALLOWED_LANGUAGES:
            return None, (HTTPStatus.BAD_REQUEST, "Language must be one of: auto, en, ru, uk.")
        profile = body.get("profile", "chat")
        if not isinstance(profile, str) or profile not in ALLOWED_PROFILES:
            profile = "chat"
        return text, lang, profile

    def do_GET(self) -> None:  # noqa: N802
        if self.path in ("/", "/index.html"):
            raw = INDEX_HTML.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)
            return
        if self.path == "/api/health":
            self._send_json(
                HTTPStatus.OK,
                {"ok": _check_ollama_health(), "ollama_url": server.OLLAMA_BASE_URL},
            )
            return
        if self.path == "/api/config":
            self._send_json(HTTPStatus.OK, app_config.load_config())
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    def do_POST(self) -> None:  # noqa: N802
        global _active_cancel_event

        if self.path == "/api/config":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]})
                return
            assert body is not None
            saved = app_config.save_config(body)
            self._send_json(HTTPStatus.OK, saved)
            return

        if self.path == "/api/config/copy":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]})
                return
            assert body is not None
            src = "mcp" if body.get("from") == "mcp" else "chat"
            dst = "chat" if body.get("to") == "chat" else "mcp"
            saved = app_config.copy_profile(src, dst)  # type: ignore[arg-type]
            self._send_json(HTTPStatus.OK, saved)
            return

        if self.path == "/api/config/reset":
            body, _ = self._read_json_body()
            prof = (body or {}).get("profile", "all")
            if prof not in ("all", "chat", "mcp"):
                prof = "all"
            saved = app_config.reset_config(prof)  # type: ignore[arg-type]
            self._send_json(HTTPStatus.OK, saved)
            return

        if self.path == "/api/cancel":
            with _cancel_lock:
                ev = _active_cancel_event
                if ev is not None:
                    ev.set()
                    self._send_json(HTTPStatus.OK, {"cancelled": True})
                    return
            self._send_json(HTTPStatus.OK, {"cancelled": False})
            return

        if self.path == "/api/status":
            if not _job_lock.acquire(blocking=False):
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": "Another job is already running. Wait for it to finish."},
                )
                return
            try:
                status_text = server.check_humanizer_status()
                self._send_json(HTTPStatus.OK, {"status_text": status_text})
            finally:
                _job_lock.release()
            return

        if self.path == "/api/check":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]})
                return
            assert body is not None
            validated = self._validate_text_request(body)
            if validated[0] is None:
                code, msg = validated[1]  # type: ignore[misc]
                self._send_json(code, {"error": msg})
                return
            text, lang_req, prof_name = validated  # type: ignore[misc]
            if not _job_lock.acquire(blocking=False):
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": "Another job is already running. Wait for it to finish."},
                )
                return
            try:
                cfg = app_config.get_profile(prof_name)  # type: ignore[arg-type]
                cleaned = server._clean_invisible(text).strip()
                lang = server._normalize_language(lang_req, cleaned)
                res = server._analyze_ai_score(cleaned, lang)
                res["language"] = lang
                sent_audit = server._build_sentence_audit(
                    cleaned, lang, res, cfg, score_loaded_neural=True
                )
                light, repair = server._evaluate_traffic_light(cleaned, lang, res, sent_audit, cfg)
                res["all_detectors"] = server._all_detectors_dict(res)
                res["sentence_audit"] = sent_audit
                res["traffic_light"] = light
                res["repair_instructions"] = repair
                res["passed"] = (light == "green") if lang == "en" else (res["score_pct"] <= int(cfg.get("target_ai_pct_ru_uk", server.TARGET_AI_PCT)))
                server._release_neural_detectors()
                self._send_json(HTTPStatus.OK, res)
            except Exception as exc:
                server._release_neural_detectors()
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{type(exc).__name__}: {exc}"})
            finally:
                _job_lock.release()
            return

        if self.path == "/api/polish-stream":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]})
                return
            assert body is not None
            validated = self._validate_text_request(body)
            if validated[0] is None:
                code, msg = validated[1]  # type: ignore[misc]
                self._send_json(code, {"error": msg})
                return
            text, lang_req, prof_name = validated  # type: ignore[misc]
            if not _job_lock.acquire(blocking=False):
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": "Another job is already running. Wait for it to finish."},
                )
                return

            cancel_ev = threading.Event()
            with _cancel_lock:
                _active_cancel_event = cancel_ev

            events: queue.Queue[tuple[str, dict] | None] = queue.Queue()

            def progress_cb(cur: float, total: float, msg: str) -> None:
                events.put(("progress", {"current": cur, "total": total, "message": msg}))

            def log_cb(entry: dict) -> None:
                events.put(("log", entry))

            def worker() -> None:
                global _active_cancel_event
                try:
                    with server.capture_job_logs(log_cb):
                        res = server._polish_style_sync(
                            text,
                            language=lang_req,
                            mode="max",
                            progress_cb=progress_cb,
                            profile=prof_name,  # type: ignore[arg-type]
                            cancel_event=cancel_ev,
                        )
                    events.put(("result", res))
                except Exception as exc:
                    server._release_neural_detectors()
                    events.put(("error", {"error": f"{type(exc).__name__}: {exc}"}))
                finally:
                    with _cancel_lock:
                        _active_cancel_event = None
                    _job_lock.release()
                    events.put(None)

            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

            t = threading.Thread(target=worker, daemon=True)
            t.start()
            try:
                while True:
                    try:
                        item = events.get(timeout=10.0)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    if item is None:
                        break
                    ev_name, payload = item
                    self.wfile.write(_format_sse(ev_name, payload))
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                cancel_ev.set()
                return
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})


def create_server(host: str = "127.0.0.1", port: int = 7860) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), StyleEditorHandler)
    httpd.daemon_threads = True
    return httpd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Standalone local Studio Web UI for style-editor.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=7860, help="Bind port (default: 7860)")
    parser.add_argument("--open", action="store_true", help="Open browser automatically")
    args = parser.parse_args(argv)

    httpd = create_server(args.host, args.port)
    url = f"http://{args.host}:{httpd.server_address[1]}"
    print(f"style-editor Studio Workbench running at {url} (100% local, Ctrl+C to stop)", flush=True)
    if args.open:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.", flush=True)
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
