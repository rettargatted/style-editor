#!/usr/bin/env python3
"""Standalone local Web Chat UI for style-editor (zero extra dependencies, 127.0.0.1 only)."""

from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
import urllib.error
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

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

import server  # noqa: E402

MAX_TEXT_CHARS = 100_000
MAX_BODY_BYTES = 1_500_000
ALLOWED_LANGUAGES = {"auto", "en", "ru", "uk"}

_job_lock = threading.Lock()

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="dark">
<title>style-editor — Local AI Humanizer</title>
<style>
  :root {
    --bg: #141716;
    --surface: #1b201e;
    --surface-2: #222825;
    --border: #2e3733;
    --text: #f3f0e9;
    --muted: #9aa7a0;
    --accent: #34d399;
    --accent-dark: #1f7a5c;
    --danger: #e05a47;
    --paper: #f7f4ee;
    --paper-ink: #1b221f;
    --paper-muted: #5a645f;
    --paper-border: #dcd5c7;
    --scrollbar-track: #141716;
    --scrollbar-thumb: #3b4641;
    color-scheme: dark;
    accent-color: var(--accent);
    scrollbar-color: var(--scrollbar-thumb) var(--scrollbar-track);
  }

  @supports not (scrollbar-color: auto) {
    * { scrollbar-width: auto; }
    *::-webkit-scrollbar { width: 10px; height: 10px; }
    *::-webkit-scrollbar-track { background: var(--scrollbar-track); }
    *::-webkit-scrollbar-thumb { background: var(--scrollbar-thumb); border-radius: 6px; }
  }

  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { height: 100%; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif;
    display: flex;
    flex-direction: column;
    line-height: 1.5;
  }

  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }
  .serif { font-family: Georgia, "Times New Roman", serif; }

  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 14px 22px;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    flex-wrap: wrap;
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .brand svg { flex-shrink: 0; }
  .brand-title {
    font-size: 18px;
    font-weight: 700;
    letter-spacing: -0.02em;
  }
  .local-badge {
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.05em;
    color: var(--accent);
    background: rgba(52, 211, 153, 0.1);
    border: 1px solid rgba(52, 211, 153, 0.35);
    padding: 3px 9px;
    border-radius: 999px;
  }
  .header-right {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }
  .status-dot {
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: var(--muted);
    display: inline-block;
  }
  .status-dot.ok { background: var(--accent); }
  .status-dot.err { background: var(--danger); }
  .ollama-status {
    display: flex;
    align-items: center;
    gap: 7px;
    font-size: 13px;
    color: var(--muted);
  }

  button, select {
    font: inherit;
    color: var(--text);
    background: var(--surface-2);
    border: 1px solid var(--border);
    border-radius: 9px;
    padding: 7px 13px;
    cursor: pointer;
    transition: border-color 0.15s, background-color 0.15s;
  }
  button:hover:not(:disabled), select:hover:not(:disabled) {
    border-color: #46544e;
    background: #28302c;
  }
  button:focus-visible, select:focus-visible, textarea:focus-visible, summary:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }
  button:disabled {
    opacity: 0.55;
    cursor: not-allowed;
  }
  button.primary {
    background: var(--accent);
    color: #101513;
    border-color: var(--accent);
    font-weight: 700;
  }
  button.primary:hover:not(:disabled) {
    background: #4ae0a8;
    border-color: #4ae0a8;
  }
  button.ghost {
    background: transparent;
    color: var(--muted);
  }
  button.small {
    font-size: 12.5px;
    padding: 5px 10px;
  }

  main {
    flex: 1;
    overflow-y: auto;
    padding: 24px 18px 18px;
  }
  .stream {
    max-width: 860px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 18px;
  }

  .empty {
    margin: 48px auto;
    max-width: 560px;
    text-align: center;
    color: var(--muted);
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .empty h1 {
    font-size: 32px;
    color: var(--text);
    font-weight: 700;
    line-height: 1.15;
  }
  .empty h1 span { color: var(--accent); font-style: italic; }
  .empty p { font-size: 15px; }
  .tips {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 8px;
    margin-top: 6px;
  }
  .tip-pill {
    font-size: 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    color: var(--muted);
    padding: 5px 10px;
    border-radius: 999px;
  }

  .msg-user {
    align-self: flex-end;
    max-width: 82%;
    background: var(--surface-2);
    border: 1px solid var(--border);
    border-radius: 14px 14px 4px 14px;
    padding: 13px 16px;
  }
  .msg-meta {
    font-size: 11.5px;
    color: var(--muted);
    margin-bottom: 6px;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .msg-user-body {
    white-space: pre-wrap;
    word-break: break-word;
    font-size: 14.5px;
    color: #e6ebe8;
  }

  /* Archival paper card for humanized output */
  .paper-card {
    background: var(--paper);
    color: var(--paper-ink);
    border-radius: 16px;
    border-top: 4px solid var(--accent-dark);
    overflow: hidden;
    box-shadow: 0 10px 30px rgba(0, 0, 0, 0.28);
  }
  .paper-head {
    background: #ede8dd;
    border-bottom: 1px solid var(--paper-border);
    padding: 10px 16px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }
  .paper-head-left {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .status-pill {
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.05em;
    padding: 3px 8px;
    border-radius: 6px;
    text-transform: uppercase;
  }
  .status-pill.ready {
    color: #145a42;
    background: #dcf2e9;
    border: 1px solid #b5e0cd;
  }
  .status-pill.review {
    color: #b43c2c;
    background: #fdecea;
    border: 1px solid #f4c6c0;
  }
  .paper-stat {
    font-size: 12px;
    color: var(--paper-muted);
    font-weight: 600;
  }
  .paper-body {
    padding: 18px 20px;
    font-size: 16.5px;
    line-height: 1.62;
    white-space: pre-wrap;
    word-break: break-word;
  }
  .paper-details {
    border-top: 1px solid var(--paper-border);
    background: #f0ece3;
    padding: 9px 16px;
    font-size: 12.5px;
    color: #36413c;
  }
  .paper-details summary {
    cursor: pointer;
    font-weight: 600;
    color: #25302b;
  }
  .det-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(170px, 1fr));
    gap: 6px 12px;
    margin-top: 8px;
  }
  .det-item {
    display: flex;
    justify-content: space-between;
    border-bottom: 1px dashed #d3cbb9;
    padding-bottom: 2px;
  }
  .det-notes {
    margin-top: 8px;
    color: #6b4b3e;
    white-space: pre-wrap;
  }

  /* System / status / error cards */
  .sys-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 13px 16px;
    font-size: 13.5px;
    white-space: pre-wrap;
  }
  .sys-card.error {
    border-color: rgba(224, 90, 71, 0.55);
    background: rgba(224, 90, 71, 0.08);
    color: #f6cdc6;
  }

  /* Accessible Copy button (Modern Web Guidance) */
  .copy {
    position: relative;
    display: inline-flex;
    align-items: center;
  }
  .copy-button {
    min-inline-size: 72px;
    min-block-size: 32px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    font-size: 12.5px;
    font-weight: 600;
    background: #ffffff;
    color: var(--paper-ink);
    border: 1px solid #cbc3b2;
    border-radius: 7px;
    padding: 4px 10px;
  }
  .copy-button:hover:not(:disabled) {
    background: #f3efe6;
    border-color: #9e9583;
  }
  .copy-button .icon-check { display: none; }
  .copy-button[data-copied] {
    color: #145a42;
    border-color: #1f7a5c;
    background: #e2f5ed;
  }
  .copy-button[data-copied] .icon-copy { display: none; }
  .copy-button[data-copied] .icon-check { display: inline; }
  .copy-button[data-failed] {
    color: #b43c2c;
    border-color: #e05a47;
    background: #fdecea;
  }
  .copy .tip {
    position: absolute;
    inset-block-end: calc(100% + 6px);
    inset-inline-end: 0;
    background: #141716;
    color: #f7f4ee;
    font-size: 11.5px;
    font-weight: 600;
    padding: 3px 8px;
    border-radius: 6px;
    white-space: nowrap;
    pointer-events: none;
    opacity: 0;
    transform: translateY(3px);
    transition: opacity 0.16s ease, transform 0.16s ease;
  }
  .copy-button[data-copied] + .tip,
  .copy-button[data-failed] + .tip {
    opacity: 1;
    transform: translateY(0);
  }
  @media (prefers-reduced-motion: reduce) {
    .copy .tip { transform: none; transition: opacity 0.15s ease; }
  }

  /* Live progress bar */
  .progress-bar-wrap {
    max-width: 860px;
    margin: 0 auto 10px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 14px;
    display: none;
    flex-direction: column;
    gap: 6px;
  }
  .progress-bar-wrap.active { display: flex; }
  .progress-top {
    display: flex;
    justify-content: space-between;
    font-size: 12.5px;
    color: var(--muted);
  }
  progress {
    inline-size: 100%;
    block-size: 7px;
  }

  footer {
    background: var(--surface);
    border-top: 1px solid var(--border);
    padding: 14px 18px 16px;
  }
  .composer {
    max-width: 860px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  textarea {
    width: 100%;
    min-height: 98px;
    max-height: 280px;
    resize: vertical;
    background: var(--bg);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 12px 14px;
    font: inherit;
    font-size: 14.5px;
    line-height: 1.5;
  }
  .composer-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }
  .bar-group {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }
  .hint {
    font-size: 12px;
    color: var(--muted);
  }
  input[type="file"] { display: none; }
</style>
</head>
<body>
  <header>
    <div class="brand">
      <svg width="32" height="32" viewBox="0 0 50 50" fill="none" aria-hidden="true">
        <rect width="50" height="50" rx="12" fill="#1e2623" stroke="#34d399" stroke-width="2.4"/>
        <path d="M14 35.5H36" stroke="#34d399" stroke-width="2.8" stroke-linecap="round"/>
        <path d="M19 29.5L31.5 14.5C32.7 13.1 34.8 13.0 36.1 14.2C37.4 15.5 37.4 17.6 36.0 18.9L23.5 31.2L17.2 32.8L19 29.5Z" fill="#34d399"/>
      </svg>
      <span class="brand-title">style-editor</span>
      <span class="local-badge mono">100% LOCAL · 127.0.0.1</span>
    </div>
    <div class="header-right">
      <div class="ollama-status">
        <span id="ollama-dot" class="status-dot" aria-hidden="true"></span>
        <span id="ollama-text">Checking Ollama…</span>
      </div>
      <button type="button" id="btn-status" class="small">Check 7 detectors</button>
      <button type="button" id="btn-clear" class="small ghost">Clear chat</button>
    </div>
  </header>

  <main id="main">
    <div class="stream" id="stream">
      <div class="empty" id="empty-state">
        <h1 class="serif">Local AI <span>Humanizer</span></h1>
        <p>Paste any draft in English, Russian, or Ukrainian — from one sentence to a full essay. Nothing leaves your computer. Zero cloud credits.</p>
        <div class="tips">
          <span class="tip-pill mono">EN: CMU HIP Llama-3-8B</span>
          <span class="tip-pill mono">RU / UK: RAIW-12B</span>
          <span class="tip-pill mono">7 Offline Detectors</span>
          <span class="tip-pill mono">Cmd / Ctrl + Enter</span>
        </div>
      </div>
    </div>
  </main>

  <div class="progress-bar-wrap" id="progress-wrap" role="status" aria-live="polite">
    <div class="progress-top">
      <span id="progress-msg">Starting local rewrite…</span>
      <span class="mono" id="progress-time">0s</span>
    </div>
    <progress id="progress-el" max="100" value="0"></progress>
  </div>

  <footer>
    <div class="composer">
      <label for="draft" class="hint" style="display:none;">Draft text</label>
      <textarea id="draft" placeholder="Paste any text here (EN / RU / UK) to humanize or check AI score…"></textarea>
      <div class="composer-bar">
        <div class="bar-group">
          <select id="lang" aria-label="Language">
            <option value="auto">Auto (EN / RU / UK)</option>
            <option value="en">English (HIP Llama-3-8B)</option>
            <option value="ru">Русский (RAIW-12B)</option>
            <option value="uk">Українська (RAIW-12B)</option>
          </select>
          <input type="file" id="file-input" accept=".txt,.md,text/plain,text/markdown">
          <button type="button" id="btn-upload" class="small">Load .txt/.md</button>
          <span class="hint mono" id="char-count">0 words</span>
        </div>
        <div class="bar-group">
          <button type="button" id="btn-check">Check AI score</button>
          <button type="button" id="btn-polish" class="primary">Humanize</button>
        </div>
      </div>
    </div>
  </footer>

<script>
const streamEl = document.getElementById('stream');
const emptyEl = document.getElementById('empty-state');
const draftEl = document.getElementById('draft');
const langEl = document.getElementById('lang');
const charCountEl = document.getElementById('char-count');
const btnPolish = document.getElementById('btn-polish');
const btnCheck = document.getElementById('btn-check');
const btnStatus = document.getElementById('btn-status');
const btnClear = document.getElementById('btn-clear');
const btnUpload = document.getElementById('btn-upload');
const fileInput = document.getElementById('file-input');
const mainEl = document.getElementById('main');
const progressWrap = document.getElementById('progress-wrap');
const progressMsg = document.getElementById('progress-msg');
const progressTime = document.getElementById('progress-time');
const progressEl = document.getElementById('progress-el');
const ollamaDot = document.getElementById('ollama-dot');
const ollamaText = document.getElementById('ollama-text');

let msgSeq = 0;
let timerId = null;
let startedAt = 0;
let busy = false;
let lastCopyMessage = '';
const copyTimers = new WeakMap();

async function copyTarget(button, target) {
  const text = target.matches('input, textarea') ? target.value : target.innerText.trim();
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    reportCopy(button, true);
  } catch {
    reportCopy(button, false);
  }
}

function reportCopy(button, ok) {
  const tip = button.nextElementSibling;
  clearTimeout(copyTimers.get(button));
  button.removeAttribute('data-copied');
  button.removeAttribute('data-failed');
  let message = ok ? 'Copied' : 'Copy failed';
  if (message === lastCopyMessage) message += '\u00A0';
  lastCopyMessage = message;
  tip.textContent = '';
  void button.offsetWidth;
  button.setAttribute(ok ? 'data-copied' : 'data-failed', '');
  requestAnimationFrame(() => { tip.textContent = message; });
  copyTimers.set(button, setTimeout(() => {
    button.removeAttribute('data-copied');
    button.removeAttribute('data-failed');
    tip.textContent = '';
  }, 2000));
}

if ('CommandEvent' in window) {
  document.addEventListener('command', (event) => {
    if (event.command === '--copy') copyTarget(event.source, event.target);
  }, true);
} else {
  document.addEventListener('click', (event) => {
    if (event.defaultPrevented) return;
    const button = event.target.closest('button[command="--copy"]');
    if (!button) return;
    const target = document.getElementById(button.getAttribute('commandfor'));
    if (target) copyTarget(button, target);
  });
}

function setBusy(state, label) {
  busy = state;
  btnPolish.disabled = state;
  btnCheck.disabled = state;
  btnStatus.disabled = state;
  if (state) {
    startedAt = Date.now();
    progressMsg.textContent = label || 'Running locally…';
    progressTime.textContent = '0s';
    progressEl.removeAttribute('value');
    progressWrap.classList.add('active');
    clearInterval(timerId);
    timerId = setInterval(() => {
      const secs = Math.floor((Date.now() - startedAt) / 1000);
      progressTime.textContent = secs >= 60 ? `${Math.floor(secs / 60)}m ${secs % 60}s` : `${secs}s`;
    }, 1000);
  } else {
    clearInterval(timerId);
    timerId = null;
    progressWrap.classList.remove('active');
  }
}

function scrollBottom() {
  mainEl.scrollTop = mainEl.scrollHeight;
}

function hideEmpty() {
  if (emptyEl) emptyEl.style.display = 'none';
}

function updateCounter() {
  const words = draftEl.value.trim() ? draftEl.value.trim().split(/\s+/).length : 0;
  charCountEl.textContent = `${words} ${words === 1 ? 'word' : 'words'}`;
}

draftEl.addEventListener('input', updateCounter);
draftEl.addEventListener('keydown', (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === 'Enter' && !busy) {
    e.preventDefault();
    runPolish();
  }
});

btnUpload.addEventListener('click', () => fileInput.click());
fileInput.addEventListener('change', async () => {
  const f = fileInput.files && fileInput.files[0];
  if (!f) return;
  draftEl.value = await f.text();
  updateCounter();
  fileInput.value = '';
});

btnClear.addEventListener('click', () => {
  Array.from(streamEl.children).forEach((el) => {
    if (el !== emptyEl) el.remove();
  });
  if (emptyEl) emptyEl.style.display = '';
});

function appendUserDraft(text, label) {
  hideEmpty();
  const wrap = document.createElement('div');
  wrap.className = 'msg-user';
  const meta = document.createElement('div');
  meta.className = 'msg-meta mono';
  meta.textContent = label;
  const body = document.createElement('div');
  body.className = 'msg-user-body';
  body.textContent = text;
  wrap.append(meta, body);
  streamEl.appendChild(wrap);
  scrollBottom();
}

function appendSystemCard(text, isError = false) {
  hideEmpty();
  const card = document.createElement('div');
  card.className = isError ? 'sys-card error' : 'sys-card mono';
  card.textContent = text;
  streamEl.appendChild(card);
  scrollBottom();
}

function buildCopyControl(targetId) {
  const wrap = document.createElement('span');
  wrap.className = 'copy';
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'copy-button';
  btn.setAttribute('command', '--copy');
  btn.setAttribute('commandfor', targetId);
  btn.setAttribute('aria-label', 'Copy humanized text');
  btn.innerHTML = '<span class="icon-copy" aria-hidden="true">Copy</span><span class="icon-check" aria-hidden="true">✓ Done</span>';
  const tip = document.createElement('span');
  tip.className = 'tip';
  tip.setAttribute('role', 'status');
  wrap.append(btn, tip);
  return wrap;
}

function appendResultCard(data, elapsedSec) {
  hideEmpty();
  msgSeq += 1;
  const outId = `out-${msgSeq}`;
  const card = document.createElement('article');
  card.className = 'paper-card';

  const head = document.createElement('div');
  head.className = 'paper-head';
  const left = document.createElement('div');
  left.className = 'paper-head-left';

  const pill = document.createElement('span');
  const isReady = data.status === 'READY';
  pill.className = `status-pill mono ${isReady ? 'ready' : 'review'}`;
  pill.textContent = isReady ? 'READY' : 'NEEDS_REVIEW';
  left.appendChild(pill);

  const words = (data.text || '').trim() ? data.text.trim().split(/\s+/).length : 0;
  const stat = document.createElement('span');
  stat.className = 'paper-stat mono';
  stat.textContent = `${words} words · ${data.passes_used || 0} passes · ${elapsedSec}s`;
  left.appendChild(stat);

  head.append(left, buildCopyControl(outId));

  const body = document.createElement('div');
  body.className = 'paper-body serif';
  body.id = outId;
  body.textContent = data.text || '';

  card.append(head, body);

  const details = document.createElement('details');
  details.className = 'paper-details';
  const summary = document.createElement('summary');
  summary.textContent = `Detector audit (before ${data.ai_score_before ?? '?'}% → after ${data.ai_score_after ?? '?'}%)`;
  details.appendChild(summary);

  const p0 = (data.paragraph_scores && data.paragraph_scores[0]) || null;
  if (p0) {
    const grid = document.createElement('div');
    grid.className = 'det-grid mono';
    const pairs = [
      ['Desklib DeBERTa', p0.desklib_pct],
      ['RAID+MAGE', p0.raid_mage_pct],
      ['RoBERTa', p0.roberta_pct],
      ['ModernBERT-8K', p0.modernbert_pct],
      ['MAGE Longformer', p0.mage_pct],
      ['RADAR Paraphrase', p0.radar_paraphrase_pct],
      ['XLM-RoBERTa (RU/UK)', p0.xlm_pct],
    ];
    for (const [name, val] of pairs) {
      if (val === null || val === undefined) continue;
      const item = document.createElement('div');
      item.className = 'det-item';
      const k = document.createElement('span');
      k.textContent = name;
      const v = document.createElement('strong');
      v.textContent = `${val}%`;
      item.append(k, v);
      grid.appendChild(item);
    }
    if (grid.children.length) details.appendChild(grid);
  }
  const notes = data.detector_notes || [];
  if (notes.length) {
    const nEl = document.createElement('div');
    nEl.className = 'det-notes mono';
    nEl.textContent = notes.join('\n');
    details.appendChild(nEl);
  }
  card.appendChild(details);

  streamEl.appendChild(card);
  scrollBottom();
}

async function refreshHealth() {
  try {
    const res = await fetch('/api/health');
    const data = await res.json();
    if (data.ok) {
      ollamaDot.className = 'status-dot ok';
      ollamaText.textContent = 'Ollama connected';
    } else {
      ollamaDot.className = 'status-dot err';
      ollamaText.textContent = 'Ollama offline';
    }
  } catch {
    ollamaDot.className = 'status-dot err';
    ollamaText.textContent = 'Server unreachable';
  }
}

async function runPolish() {
  const text = draftEl.value.trim();
  if (!text) return;
  const language = langEl.value;
  appendUserDraft(text, `Humanize · ${language.toUpperCase()}`);
  draftEl.value = '';
  updateCounter();
  setBusy(true, 'Preparing local model…');
  const t0 = Date.now();
  try {
    const res = await fetch('/api/polish-stream', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, language }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({ error: `HTTP ${res.status}` }));
      appendSystemCard(err.error || `Error ${res.status}`, true);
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
        let dataLine = '';
        for (const ln of block.split('\n')) {
          if (ln.startsWith('event: ')) evName = ln.slice(7).trim();
          else if (ln.startsWith('data: ')) dataLine += ln.slice(6);
        }
        if (!dataLine) continue;
        const payload = JSON.parse(dataLine);
        if (evName === 'progress') {
          progressMsg.textContent = payload.message || 'Rewriting…';
          if (payload.total > 0) {
            progressEl.max = payload.total;
            progressEl.value = Math.min(payload.current, payload.total);
          }
        } else if (evName === 'result') {
          const secs = Math.round((Date.now() - t0) / 1000);
          appendResultCard(payload, secs);
        } else if (evName === 'error') {
          appendSystemCard(payload.error || 'Unknown error', true);
        }
      }
    }
  } catch (err) {
    appendSystemCard(`Connection error: ${err}`, true);
  } finally {
    setBusy(false);
    refreshHealth();
  }
}

async function runCheck() {
  const text = draftEl.value.trim();
  if (!text) return;
  const language = langEl.value;
  appendUserDraft(text, `AI Score Check · ${language.toUpperCase()}`);
  setBusy(true, 'Scoring with local offline detectors…');
  try {
    const res = await fetch('/api/check', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, language }),
    });
    const data = await res.json();
    if (!res.ok) {
      appendSystemCard(data.error || `Error ${res.status}`, true);
      return;
    }
    const lines = [
      `Language: ${data.language} | Combined AI Score: ${data.score_pct}% (${data.passed ? 'PASS' : 'FLAGGED'})`,
    ];
    for (const [label, key] of [
      ['Desklib DeBERTa', 'desklib_ai_pct'],
      ['RAID+MAGE ModernBERT', 'raid_mage_ai_pct'],
      ['RoBERTa', 'roberta_ai_pct'],
      ['ModernBERT-8K', 'modernbert_ai_pct'],
      ['MAGE Longformer', 'mage_ai_pct'],
      ['RADAR Paraphrase', 'radar_paraphrase_pct'],
      ['XLM-RoBERTa (RU/UK)', 'xlm_ai_pct'],
    ]) {
      if (data[key] !== null && data[key] !== undefined) lines.push(`- ${label}: ${data[key]}%`);
    }
    if (data.issues && data.issues.length) lines.push('', 'Notes:', ...data.issues.map((i) => `• ${i}`));
    appendSystemCard(lines.join('\n'));
  } catch (err) {
    appendSystemCard(`Check failed: ${err}`, true);
  } finally {
    setBusy(false);
  }
}

async function runStatus() {
  setBusy(true, 'Checking Ollama, models, and 7 detectors…');
  try {
    const res = await fetch('/api/status', { method: 'POST' });
    const data = await res.json();
    if (!res.ok) {
      appendSystemCard(data.error || `Error ${res.status}`, true);
      return;
    }
    appendSystemCard(data.status_text || 'No status returned.');
  } catch (err) {
    appendSystemCard(`Status check failed: ${err}`, true);
  } finally {
    setBusy(false);
    refreshHealth();
  }
}

btnPolish.addEventListener('click', runPolish);
btnCheck.addEventListener('click', runCheck);
btnStatus.addEventListener('click', runStatus);
refreshHealth();
</script>
</body>
</html>
"""


def _check_ollama_health() -> bool:
    try:
        req = urllib.request.Request(f"{server.OLLAMA_BASE_URL}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def _format_sse(event: str, payload: dict) -> bytes:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")


class StyleEditorHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _send_json(self, code: int, payload: dict) -> None:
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

    def _validate_text_request(self, body: dict) -> tuple[str, str] | tuple[None, tuple[int, str]]:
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
        return text, lang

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
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    def do_POST(self) -> None:  # noqa: N802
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
            text, lang_req = validated  # type: ignore[misc]
            if not _job_lock.acquire(blocking=False):
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": "Another job is already running. Wait for it to finish."},
                )
                return
            try:
                cleaned = server._clean_invisible(text).strip()
                lang = server._normalize_language(lang_req, cleaned)
                res = server._analyze_ai_score(cleaned, lang)
                res["language"] = lang
                res["passed"] = res["score_pct"] <= server.TARGET_AI_PCT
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
            text, lang_req = validated  # type: ignore[misc]
            if not _job_lock.acquire(blocking=False):
                self._send_json(
                    HTTPStatus.CONFLICT,
                    {"error": "Another job is already running. Wait for it to finish."},
                )
                return

            events: queue.Queue[tuple[str, dict] | None] = queue.Queue()

            def progress_cb(cur: float, total: float, msg: str) -> None:
                events.put(("progress", {"current": cur, "total": total, "message": msg}))

            def worker() -> None:
                try:
                    res = server._polish_style_sync(
                        text, language=lang_req, mode="max", progress_cb=progress_cb
                    )
                    events.put(("result", res))
                except Exception as exc:
                    server._release_neural_detectors()
                    events.put(("error", {"error": f"{type(exc).__name__}: {exc}"}))
                finally:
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
                return
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})


def create_server(host: str = "127.0.0.1", port: int = 7860) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), StyleEditorHandler)
    httpd.daemon_threads = True
    return httpd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Standalone local Web Chat UI for style-editor.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=7860, help="Bind port (default: 7860)")
    parser.add_argument("--open", action="store_true", help="Open browser automatically")
    args = parser.parse_args(argv)

    httpd = create_server(args.host, args.port)
    url = f"http://{args.host}:{httpd.server_address[1]}"
    print(f"style-editor Web UI running at {url} (100% local, Ctrl+C to stop)", flush=True)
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
