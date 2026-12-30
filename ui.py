#!/usr/bin/env python3
"""Verba (style-editor) — Local AI Hub, 9-Detector Humanizer & GitHub Auto-Updater (127.0.0.1 only)."""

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

import httpx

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
import updater  # noqa: E402

MAX_TEXT_CHARS = 100_000
MAX_BODY_BYTES = 2_000_000
ALLOWED_LANGUAGES = {"auto", "en", "ru", "uk"}
ALLOWED_PROFILES = {"chat", "mcp"}

_job_lock = threading.Lock()
_cancel_lock = threading.Lock()
_active_cancel_event: threading.Event | None = None

_UNCENSORED_HINTS = ("verba", "abliterated", "uncensored", "dolphin", "hermes", "mythomax", "mistral-nemo", "wizardlm")

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<link rel="icon" type="image/svg+xml" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 128 128'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0%25' y1='0%25' x2='100%25' y2='100%25'%3E%3Cstop offset='0%25' stop-color='%232AABEE'/%3E%3Cstop offset='100%25' stop-color='%231E88E5'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect x='6' y='6' width='116' height='116' rx='28' fill='url(%23g)'/%3E%3Cpath d='M31 39.5c0-3.2 2.6-5.5 5.8-5.5h8.2c2.5 0 4.8 1.6 5.6 4l13.4 39.6L77.4 38c.8-2.4 3.1-4 5.6-4h8.2c3.2 0 5.8 2.3 5.8 5.5 0 .9-.2 1.8-.5 2.7l-24.2 54.4c-1.1 2.5-3.6 4.1-6.3 4.1h-4c-2.7 0-5.2-1.6-6.3-4.1L31.5 42.2c-.3-.9-.5-1.8-.5-2.7Z' fill='%23fff'/%3E%3Ccircle cx='94' cy='92' r='11' fill='%2334D399'/%3E%3C/svg%3E">
<script>
try {
  var _savedScheme = localStorage.getItem("color-scheme");
  if (_savedScheme === "light" || _savedScheme === "dark") {
    document.querySelector('meta[name="color-scheme"]').content = _savedScheme;
  }
} catch (e) {}
</script>
<title>Verba (style-editor) — Local AI Hub &amp; 9-Detector Humanizer</title>
<style>
  :root {
    color-scheme: light dark;
    /* Telegram macOS / Dictator Light & Night Palette — synced to OS appearance by default */
    --bg: light-dark(#f7f8fa, #0e1621);
    --rail-bg: light-dark(#eef1f5, #17212b);
    --surface: light-dark(#ffffff, #182533);
    --surface-2: light-dark(#f2f4f7, #1e2c3a);
    --surface-3: light-dark(#e5eaf0, #243447);
    --hover: light-dark(rgba(17, 24, 39, 0.045), rgba(255, 255, 255, 0.055));
    --border: light-dark(#e2e6ec, #22303f);
    --border-strong: light-dark(#cdd4de, #2f4256);
    --text: light-dark(#111827, #f3f6fa);
    --text-soft: light-dark(#334155, #cbd5e1);
    --muted: light-dark(#5b6878, #8397ab);
    --tg: light-dark(#2481cc, #5eb5f7);
    --tg-hover: light-dark(#1c6fb3, #79c4fa);
    --tg-ink: light-dark(#ffffff, #071928);
    --tg-soft: light-dark(#ebf5fd, rgba(94, 181, 247, 0.14));
    --tg-border: light-dark(#c5e1f7, rgba(94, 181, 247, 0.34));
    --bubble-out: light-dark(#eff7fe, #2b5278);
    --bubble-out-border: light-dark(#cfe6fa, #366491);
    --accent: light-dark(#0f8f63, #34d399);
    --accent-hover: light-dark(#0b734f, #4adeac);
    --accent-ink: light-dark(#ffffff, #052218);
    --accent-soft: light-dark(#e4f7ef, rgba(52, 211, 153, 0.14));
    --accent-border: light-dark(#a4e0c8, rgba(52, 211, 153, 0.34));
    --yellow: light-dark(#9a5d00, #fbbf24);
    --yellow-bg: light-dark(#fef5da, rgba(251, 191, 36, 0.13));
    --yellow-border: light-dark(#e5be5c, rgba(251, 191, 36, 0.36));
    --danger: light-dark(#c0291d, #f87171);
    --danger-bg: light-dark(#fee8e6, rgba(248, 113, 113, 0.13));
    --danger-border: light-dark(#e5958e, rgba(248, 113, 113, 0.36));
    --paper: light-dark(#fbfcfe, #141f2b);
    --console-bg: light-dark(#121a24, #090e15);
    --console-text: #d4e0ec;
    --shadow-sm: 0 1px 2px light-dark(rgba(17,24,39,0.05), rgba(0,0,0,0.35));
    --shadow-md: 0 10px 30px light-dark(rgba(17,24,39,0.09), rgba(0,0,0,0.52));
    --shadow-lg: 0 24px 68px light-dark(rgba(17,24,39,0.18), rgba(0,0,0,0.74));
    --radius: 14px;
    --radius-sm: 10px;
    --radius-xs: 7px;
    --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Monaco, Consolas, monospace;
    --sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", "Segoe UI", system-ui, sans-serif;
    --display: -apple-system, BlinkMacSystemFont, "SF Pro Display", "Inter", "Segoe UI", system-ui, sans-serif;
    accent-color: var(--tg);
    scrollbar-color: var(--border-strong) transparent;
    scrollbar-width: thin;
  }

  :root:has(> head > meta[name="color-scheme"][content="dark"]) { color-scheme: dark; }
  :root:has(> head > meta[name="color-scheme"][content="light"]) { color-scheme: light; }

  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { height: 100%; overflow: hidden; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: var(--sans);
    font-size: 14px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
    text-rendering: optimizeLegibility;
  }
  button, input, select, textarea { font: inherit; color: inherit; }
  button { cursor: pointer; background: none; border: none; }
  :focus-visible { outline: 2px solid var(--tg); outline-offset: 2px; }
  [hidden] { display: none !important; }
  .tabular { font-variant-numeric: tabular-nums; }

  /* 3-Column Native macOS / Telegram Dictator Shell */
  .app-shell {
    display: grid;
    grid-template-columns: 278px minmax(0, 1fr) 318px;
    height: 100dvh;
    width: 100%;
    overflow: hidden;
  }
  .app-shell.left-collapsed { grid-template-columns: 0 minmax(0, 1fr) 318px; }
  .app-shell.right-collapsed { grid-template-columns: 278px minmax(0, 1fr) 0; }
  .app-shell.left-collapsed.right-collapsed { grid-template-columns: 0 minmax(0, 1fr) 0; }

  /* Left Sidebar (Telegram Chat List Aesthetic) */
  aside.left-rail {
    background: var(--rail-bg);
    border-right: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    min-width: 0;
    overflow: hidden;
  }
  .rail-head {
    padding: 14px 12px 10px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .brand-row {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 0 2px;
  }
  .brand-svg {
    width: 34px;
    height: 34px;
    flex-shrink: 0;
    border-radius: 9px;
    box-shadow: var(--shadow-sm);
  }
  .brand-meta { min-width: 0; flex: 1; }
  .brand-title-line { display: flex; align-items: center; gap: 6px; }
  .brand-name {
    font-family: var(--display);
    font-weight: 760;
    font-size: 15px;
    letter-spacing: -0.025em;
    line-height: 1.1;
  }
  .ver-chip {
    font-family: var(--mono);
    font-size: 10px;
    font-weight: 700;
    padding: 1px 6px;
    border-radius: 999px;
    background: var(--tg-soft);
    color: var(--tg);
    border: 1px solid var(--tg-border);
  }
  .brand-sub {
    display: flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    color: var(--muted);
    margin-top: 2px;
  }
  .status-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--muted);
    flex-shrink: 0;
  }
  .status-dot.ok { background: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .status-dot.err { background: var(--danger); }

  /* macOS Segmented Mode Switcher */
  .mode-switch {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 3px;
    padding: 3px;
    background: var(--surface-3);
    border-radius: 10px;
  }
  .mode-btn {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    padding: 6px 6px;
    border-radius: 8px;
    font-size: 12px;
    font-weight: 600;
    color: var(--muted);
    transition: background 0.14s, color 0.14s, box-shadow 0.14s;
    white-space: nowrap;
  }
  .mode-btn:hover { color: var(--text); }
  .mode-btn.active {
    background: var(--surface);
    color: var(--text);
    box-shadow: var(--shadow-sm);
  }
  .mode-btn.active[data-mode="humanizer"] { color: var(--accent); }
  .mode-btn.active[data-mode="chat"] { color: var(--tg); }
  .mode-count {
    font-family: var(--mono);
    font-size: 10px;
    padding: 0 5px;
    border-radius: 999px;
    background: var(--surface-2);
    color: var(--muted);
  }

  .rail-actions-row { display: flex; gap: 6px; align-items: center; }
  .chat-search {
    flex: 1;
    min-width: 0;
    height: 32px;
    padding: 0 11px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: var(--surface);
    font-size: 12.5px;
    color: var(--text);
  }
  .chat-search::placeholder { color: var(--muted); }
  .new-chat-circle {
    width: 32px;
    height: 32px;
    border-radius: 50%;
    background: var(--tg);
    color: var(--tg-ink);
    display: grid;
    place-items: center;
    font-size: 18px;
    font-weight: 500;
    flex-shrink: 0;
    box-shadow: var(--shadow-sm);
    transition: background 0.12s, transform 0.1s;
  }
  .new-chat-circle:hover { background: var(--tg-hover); transform: scale(1.04); }

  /* Telegram-style Chat List Rows */
  .chat-list {
    flex: 1;
    overflow-y: auto;
    padding: 2px 8px 10px;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .chat-item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 9px;
    border-radius: 11px;
    cursor: pointer;
    transition: background 0.1s;
    position: relative;
  }
  .chat-item:hover { background: var(--hover); }
  .chat-item.active {
    background: var(--tg);
    color: var(--tg-ink);
    box-shadow: var(--shadow-sm);
  }
  .chat-item.active[data-mode="humanizer"] {
    background: var(--accent);
    color: var(--accent-ink);
  }
  .chat-avatar {
    width: 38px;
    height: 38px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    font-size: 15px;
    font-weight: 700;
    flex-shrink: 0;
    background: var(--tg-soft);
    color: var(--tg);
  }
  .chat-item[data-mode="humanizer"] .chat-avatar {
    background: var(--accent-soft);
    color: var(--accent);
  }
  .chat-item.active .chat-avatar {
    background: rgba(255,255,255,0.22);
    color: inherit;
  }
  .chat-item-main { min-width: 0; flex: 1; }
  .chat-item-title {
    font-size: 13px;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .chat-item-meta {
    font-size: 11.5px;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    margin-top: 1px;
  }
  .chat-item.active .chat-item-meta { color: inherit; opacity: 0.85; }
  .chat-item-actions { display: none; align-items: center; gap: 2px; }
  .chat-item:hover .chat-item-actions,
  .chat-item:focus-within .chat-item-actions { display: flex; }
  .icon-btn-sm {
    width: 24px;
    height: 24px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    color: currentColor;
    opacity: 0.72;
    font-size: 12px;
  }
  .icon-btn-sm:hover { opacity: 1; background: rgba(128,128,128,0.2); }

  .rail-foot {
    padding: 9px 10px;
    border-top: 1px solid var(--border);
    display: flex;
    flex-direction: column;
    gap: 6px;
    background: var(--rail-bg);
  }
  .rail-foot-row { display: flex; align-items: center; gap: 5px; }
  .rail-btn {
    flex: 1;
    min-height: 31px;
    padding: 0 8px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--surface);
    font-size: 12px;
    font-weight: 600;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    color: var(--text-soft);
    white-space: nowrap;
  }
  .rail-btn:hover { background: var(--surface-2); color: var(--text); }
  .rail-btn.has-update {
    background: var(--tg-soft);
    border-color: var(--tg-border);
    color: var(--tg);
  }

  /* Center Column */
  main.center-col {
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
    background: var(--bg);
    position: relative;
  }
  header.canvas-bar {
    height: 54px;
    padding: 0 12px;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
    display: flex;
    align-items: center;
    gap: 8px;
    flex-shrink: 0;
    overflow: hidden;
    min-width: 0;
  }
  .icon-toggle {
    width: 32px;
    height: 32px;
    border-radius: 8px;
    display: grid;
    place-items: center;
    color: var(--muted);
    font-size: 15px;
    flex-shrink: 0;
  }
  .icon-toggle:hover { background: var(--hover); color: var(--text); }
  .thread-title-input {
    font-family: var(--display);
    font-size: 14px;
    font-weight: 700;
    letter-spacing: -0.015em;
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 4px 7px;
    flex: 1 1 140px;
    min-width: 90px;
    color: var(--text);
    text-overflow: ellipsis;
  }
  .thread-title-input:hover { background: var(--hover); }
  .thread-title-input:focus { background: var(--surface-2); border-color: var(--tg); outline: none; }
  .spacer { flex: 1; }

  .pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 25px;
    padding: 0 9px;
    border-radius: 999px;
    font-size: 11.5px;
    font-weight: 600;
    border: 1px solid var(--border);
    background: var(--surface-2);
    color: var(--text-soft);
    white-space: nowrap;
  }
  .pill.ok { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent); }
  .pill.hub { background: var(--tg-soft); border-color: var(--tg-border); color: var(--tg); }
  .pill.warn { background: var(--yellow-bg); border-color: var(--yellow-border); color: var(--yellow); }
  .pill.err { background: var(--danger-bg); border-color: var(--danger-border); color: var(--danger); }

  /* Non-intrusive GitHub Update Bar */
  .update-banner {
    padding: 8px 16px;
    background: var(--tg-soft);
    border-bottom: 1px solid var(--tg-border);
    display: flex;
    align-items: center;
    gap: 10px;
    font-size: 12.5px;
    color: var(--text);
    flex-shrink: 0;
  }
  .update-banner.ready {
    background: var(--accent-soft);
    border-bottom-color: var(--accent-border);
  }
  .update-banner strong { font-weight: 650; }

  .model-select {
    height: 31px;
    max-width: 185px;
    min-width: 0;
    padding: 0 8px;
    border-radius: 8px;
    border: 1px solid var(--border-strong);
    background: var(--surface-2);
    font-size: 12px;
    font-weight: 600;
    color: var(--text);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    flex-shrink: 1;
  }
  .lang-select {
    height: 30px;
    padding: 0 8px;
    border-radius: 8px;
    border: 1px solid var(--border);
    background: var(--surface-2);
    font-size: 12px;
    font-weight: 600;
  }

  /* Message Stream */
  .stream-wrap {
    flex: 1;
    overflow-y: auto;
    padding: 20px 22px;
    display: flex;
    flex-direction: column;
    gap: 14px;
    min-height: 0;
  }
  .stream-inner {
    width: 100%;
    max-width: 820px;
    margin: 0 auto;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  /* Welcome Hero */
  .hero {
    margin: 5vh auto 0;
    max-width: 680px;
    padding: 28px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 18px;
    box-shadow: var(--shadow-sm);
  }
  .hero-badge {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 11px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.03em;
    text-transform: uppercase;
    margin-bottom: 12px;
  }
  .hero-badge.hum { background: var(--accent-soft); color: var(--accent); border: 1px solid var(--accent-border); }
  .hero-badge.hub { background: var(--tg-soft); color: var(--tg); border: 1px solid var(--tg-border); }
  .hero h1 {
    font-family: var(--display);
    font-size: 24px;
    font-weight: 760;
    letter-spacing: -0.025em;
    line-height: 1.2;
    margin-bottom: 8px;
  }
  .hero p { color: var(--muted); font-size: 14px; margin-bottom: 18px; max-width: 58ch; }
  .starter-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 9px; }
  .starter-card {
    text-align: left;
    padding: 12px 13px;
    border-radius: 12px;
    border: 1px solid var(--border);
    background: var(--paper);
    transition: border-color 0.14s, transform 0.12s, background 0.12s;
  }
  .starter-card:hover { border-color: var(--accent); background: var(--surface-2); transform: translateY(-1px); }
  .starter-card.hub:hover { border-color: var(--tg); }
  .starter-card strong { display: block; font-size: 12.5px; margin-bottom: 3px; color: var(--text); }
  .starter-card span { font-size: 11.5px; color: var(--muted); display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }

  /* Telegram Message Bubbles */
  .msg-user {
    align-self: flex-end;
    max-width: 78%;
    padding: 11px 15px;
    border-radius: 16px 16px 4px 16px;
    background: var(--bubble-out);
    border: 1px solid var(--bubble-out-border);
    color: var(--text);
    white-space: pre-wrap;
    word-wrap: break-word;
    font-size: 14px;
    box-shadow: var(--shadow-sm);
  }
  .msg-assistant {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 16px 16px 16px 4px;
    padding: 15px 17px;
    box-shadow: var(--shadow-sm);
    display: flex;
    flex-direction: column;
    gap: 11px;
  }
  .msg-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; font-size: 12px; color: var(--muted); }
  .msg-author { font-weight: 700; color: var(--tg); font-size: 12.5px; }
  .msg-actions { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding-top: 8px; border-top: 1px solid var(--border); }

  /* Buttons */
  .btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    min-height: 32px;
    padding: 0 12px;
    border-radius: 8px;
    border: 1px solid var(--border-strong);
    background: var(--surface-2);
    color: var(--text);
    font-size: 12.5px;
    font-weight: 600;
    transition: background 0.12s, border-color 0.12s, filter 0.12s;
    white-space: nowrap;
  }
  .btn:hover:not(:disabled) { background: var(--surface-3); }
  .btn:disabled { opacity: 0.45; cursor: not-allowed; }
  .btn.sm { min-height: 27px; padding: 0 9px; font-size: 12px; }
  .btn.primary { background: var(--accent); border-color: var(--accent); color: var(--accent-ink); }
  .btn.primary:hover:not(:disabled) { background: var(--accent-hover); }
  .btn.tg-primary { background: var(--tg); border-color: var(--tg); color: var(--tg-ink); }
  .btn.tg-primary:hover:not(:disabled) { background: var(--tg-hover); }
  .btn.danger { background: var(--danger-bg); border-color: var(--danger-border); color: var(--danger); }
  .btn.yellow { background: var(--yellow-bg); border-color: var(--yellow-border); color: var(--yellow); }
  .btn.bridge { background: var(--accent-soft); border-color: var(--accent-border); color: var(--accent); }

  /* Traffic Light Verdict & Tabs */
  .verdict-bar {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 9px 12px;
    border-radius: 10px;
    font-size: 12.5px;
    font-weight: 650;
    flex-wrap: wrap;
  }
  .verdict-bar.green { background: var(--accent-soft); border: 1px solid var(--accent-border); color: var(--accent); }
  .verdict-bar.yellow { background: var(--yellow-bg); border: 1px solid var(--yellow-border); color: var(--yellow); }
  .verdict-bar.red { background: var(--danger-bg); border: 1px solid var(--danger-border); color: var(--danger); }

  .card-tabs { display: flex; gap: 2px; border-bottom: 1px solid var(--border); }
  .card-tab { position: relative; padding: 7px 12px; font-size: 12px; font-weight: 600; color: var(--muted); }
  .card-tab:hover { color: var(--text); }
  .card-tab[aria-selected="true"] { color: var(--tg); }
  .card-tab[aria-selected="true"]::after {
    content: "";
    position: absolute;
    inset: auto 0 -1px;
    border-block-end: 2px solid var(--tg);
  }

  .paper-out {
    background: var(--paper);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 13px 15px;
    white-space: pre-wrap;
    word-wrap: break-word;
    font-size: 14.5px;
    line-height: 1.65;
  }
  .sent-chip {
    display: inline;
    padding: 2px 3px;
    margin-inline-end: 3px;
    border-radius: 4px;
    cursor: pointer;
    border-bottom: 2px solid transparent;
  }
  .sent-chip.green { border-bottom-color: var(--accent); }
  .sent-chip.yellow { background: var(--yellow-bg); border-bottom-color: var(--yellow); }
  .sent-chip.red { background: var(--danger-bg); border-bottom-color: var(--danger); }
  .sent-detail {
    margin-top: 9px;
    padding: 9px 12px;
    border-radius: 8px;
    background: var(--surface-2);
    border: 1px solid var(--border);
    font-size: 12.5px;
  }
  .diff-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .diff-col-label { font-size: 11px; font-weight: 700; color: var(--muted); margin-bottom: 5px; text-transform: uppercase; letter-spacing: 0.04em; }

  /* Safe Markdown in Local Chat */
  .md-body { font-size: 14.5px; line-height: 1.62; color: var(--text); word-wrap: break-word; }
  .md-body p + p, .md-body ul + p, .md-body ol + p, .md-body pre + p, .md-body blockquote + p { margin-top: 9px; }
  .md-body h1, .md-body h2, .md-body h3 { font-family: var(--display); font-weight: 700; margin: 11px 0 5px; }
  .md-body ul, .md-body ol { padding-inline-start: 22px; margin: 7px 0; }
  .md-body blockquote { border-inline-start: 3px solid var(--tg); padding: 4px 12px; margin: 8px 0; color: var(--text-soft); background: var(--surface-2); border-radius: 0 7px 7px 0; }
  .md-body code.inline-code { font-family: var(--mono); font-size: 0.88em; padding: 1px 5px; border-radius: 4px; background: var(--surface-2); border: 1px solid var(--border); }
  .code-block-wrap { margin: 9px 0; border-radius: 10px; border: 1px solid var(--border-strong); background: var(--console-bg); overflow: hidden; }
  .code-block-head { display: flex; align-items: center; justify-content: space-between; padding: 5px 10px; background: rgba(255,255,255,0.04); border-bottom: 1px solid rgba(255,255,255,0.08); font-family: var(--mono); font-size: 11px; color: #9db2c6; }
  .code-block-wrap pre { padding: 11px 13px; overflow-x: auto; font-family: var(--mono); font-size: 12.5px; line-height: 1.55; color: #e8f1f8; }
  .streaming-cursor::after { content: "▋"; margin-inline-start: 2px; color: var(--tg); animation: blink 0.9s steps(2) infinite; }
  @keyframes blink { 0%, 100% { opacity: 1; } 50% { opacity: 0.15; } }

  /* Copy Button (Modern Web Guidance) */
  .copy { position: relative; display: inline-flex; align-items: center; }
  .copy-button {
    min-inline-size: 28px;
    min-block-size: 27px;
    padding: 0 9px;
    border-radius: 7px;
    border: 1px solid var(--border-strong);
    background: var(--surface-2);
    color: var(--text);
    font-size: 12px;
    font-weight: 600;
  }
  .copy-button:hover { background: var(--surface-3); }
  .copy-button.dark { background: rgba(255,255,255,0.09); border-color: rgba(255,255,255,0.16); color: #e8f1f8; min-block-size: 24px; font-size: 11px; padding: 0 8px; }
  .copy-button[data-copied] { border-color: var(--accent); color: var(--accent); }
  .tip {
    position: absolute; inset-block-end: calc(100% + 6px); inset-inline-end: 0;
    padding: 3px 8px; border-radius: 6px; font-size: 11px; font-weight: 600;
    background: var(--text); color: var(--bg); white-space: nowrap; pointer-events: none; opacity: 0; transition: opacity 0.12s;
  }
  .copy-button[data-copied] + .tip, .copy-button[data-failed] + .tip { opacity: 1; }

  /* Progress Strip */
  .progress-strip {
    padding: 8px 22px; background: var(--surface); border-top: 1px solid var(--border);
    display: flex; align-items: center; gap: 12px; font-size: 12px; color: var(--text-soft); flex-shrink: 0;
  }
  .progress-track { flex: 1; max-width: 240px; height: 6px; border-radius: 999px; background: var(--surface-3); overflow: hidden; }
  .progress-fill { height: 100%; width: 12%; background: var(--tg); border-radius: 999px; transition: width 0.25s ease; }

  /* Telegram Pill Composer */
  .composer-area { padding: 10px 22px 13px; border-top: 1px solid var(--border); background: var(--surface); flex-shrink: 0; }
  .composer-box {
    max-width: 820px; margin: 0 auto;
    border: 1px solid var(--border-strong); border-radius: 18px;
    background: var(--paper); padding: 9px 12px 7px;
    box-shadow: var(--shadow-sm);
    transition: border-color 0.15s, box-shadow 0.15s;
  }
  .composer-box:focus-within { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); }
  .composer-box.hub:focus-within { border-color: var(--tg); box-shadow: 0 0 0 3px var(--tg-soft); }
  .composer-input { width: 100%; min-height: 44px; max-height: 220px; border: none; background: transparent; resize: none; outline: none; font-size: 14px; line-height: 1.5; }
  .composer-foot { display: flex; align-items: center; gap: 8px; margin-top: 6px; flex-wrap: wrap; }
  .composer-meta { font-size: 11.5px; color: var(--muted); }

  /* Console Drawer */
  .console-drawer { border-top: 1px solid var(--border); background: var(--console-bg); color: var(--console-text); display: flex; flex-direction: column; max-height: 215px; flex-shrink: 0; }
  .console-head { display: flex; align-items: center; gap: 6px; padding: 6px 12px; background: rgba(255,255,255,0.03); border-bottom: 1px solid rgba(255,255,255,0.08); font-size: 11.5px; }
  .console-filter { padding: 2px 7px; border-radius: 5px; font-family: var(--mono); font-size: 10.5px; color: #9bb2c7; border: 1px solid transparent; }
  .console-filter.active { background: rgba(94, 181, 247, 0.18); border-color: rgba(94, 181, 247, 0.42); color: #8ad0ff; }
  .console-search { height: 24px; padding: 0 8px; border-radius: 5px; border: 1px solid rgba(255,255,255,0.14); background: rgba(255,255,255,0.05); color: #e8f1f8; font-family: var(--mono); font-size: 11px; width: 150px; }
  .console-body { flex: 1; overflow-y: auto; padding: 8px 12px; font-family: var(--mono); font-size: 11.5px; line-height: 1.5; }
  .log-line { display: flex; gap: 8px; padding: 1px 0; }
  .log-ts { color: #6e8398; flex-shrink: 0; }
  .log-lvl { font-weight: 700; width: 42px; flex-shrink: 0; }
  .log-lvl.INFO { color: #5eb5f7; }
  .log-lvl.WARN, .log-lvl.WARNING { color: #fbbf24; }
  .log-lvl.ERROR { color: #f87171; }
  .log-msg { white-space: pre-wrap; word-break: break-word; }

  /* Right Inspector */
  aside.right-rail {
    background: var(--rail-bg); border-left: 1px solid var(--border);
    display: flex; flex-direction: column; min-width: 0; overflow-y: auto; padding: 12px; gap: 11px;
  }
  .insp-card {
    background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 13px; display: flex; flex-direction: column; gap: 9px; box-shadow: var(--shadow-sm);
  }
  .insp-title {
    font-family: var(--display); font-size: 11.5px; font-weight: 700;
    letter-spacing: 0.04em; text-transform: uppercase; color: var(--muted);
    display: flex; align-items: center; justify-content: space-between;
  }
  .det-row { display: flex; flex-direction: column; gap: 3px; }
  .det-top { display: flex; justify-content: space-between; font-size: 11.5px; }
  .det-name { font-weight: 600; color: var(--text-soft); }
  .det-val { font-family: var(--mono); font-weight: 700; font-variant-numeric: tabular-nums; }
  .det-val.g { color: var(--accent); }
  .det-val.y { color: var(--yellow); }
  .det-val.r { color: var(--danger); }
  .det-val.na { color: var(--muted); font-weight: 500; }
  .det-bar { height: 5px; border-radius: 999px; background: var(--surface-3); overflow: hidden; }
  .det-fill { height: 100%; border-radius: 999px; transition: width 0.3s ease; }
  .det-fill.g { background: var(--accent); }
  .det-fill.y { background: var(--yellow); }
  .det-fill.r { background: var(--danger); }

  .stat-trio { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
  .stat-box { padding: 7px 5px; border-radius: 9px; background: var(--surface-2); border: 1px solid var(--border); text-align: center; }
  .stat-box strong { display: block; font-family: var(--mono); font-size: 16px; }
  .stat-box span { font-size: 10.5px; color: var(--muted); }
  .repair-box { padding: 9px 10px; border-radius: 9px; background: var(--yellow-bg); border: 1px solid var(--yellow-border); font-size: 11.5px; white-space: pre-wrap; line-height: 1.45; }

  /* Model Control Deck */
  .preset-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 5px; }
  .preset-btn { padding: 6px 8px; border-radius: 8px; border: 1px solid var(--border); background: var(--surface-2); font-size: 11.5px; font-weight: 600; color: var(--text-soft); }
  .preset-btn:hover { border-color: var(--tg); color: var(--tg); }
  .preset-btn.active { background: var(--tg-soft); border-color: var(--tg-border); color: var(--tg); }
  .ctrl-field { display: flex; flex-direction: column; gap: 3px; }
  .ctrl-row { display: flex; justify-content: space-between; font-size: 12px; }
  .ctrl-val { font-family: var(--mono); font-size: 11.5px; font-weight: 700; color: var(--tg); }
  .ctrl-textarea { width: 100%; min-height: 78px; padding: 8px 9px; border-radius: 8px; border: 1px solid var(--border-strong); background: var(--paper); font-size: 12px; line-height: 1.45; resize: vertical; }
  .ctrl-num { width: 100%; height: 30px; padding: 0 8px; border-radius: 8px; border: 1px solid var(--border-strong); background: var(--paper); font-family: var(--mono); font-size: 12px; }
  .ctrl-grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }

  input[type="range"].studio-range {
    --slider-track-size: 5px; --slider-thumb-size: 15px;
    --slider-track-color: var(--surface-3); --slider-fill-color: var(--tg); --slider-thumb-color: var(--tg);
    --slider-progress: calc((var(--control-value, 50) - var(--attr-min, 0)) / (var(--attr-max, 100) - var(--attr-min, 0)) * 100%);
    appearance: none; inline-size: 100%; block-size: 24px; background: transparent; cursor: pointer;
  }
  input[type="range"].studio-range::-webkit-slider-runnable-track {
    block-size: var(--slider-track-size); border-radius: 999px;
    background: linear-gradient(to right, var(--slider-fill-color) var(--slider-progress), var(--slider-track-color) var(--slider-progress));
  }
  input[type="range"].studio-range::-webkit-slider-thumb {
    -webkit-appearance: none; appearance: none; inline-size: var(--slider-thumb-size); block-size: var(--slider-thumb-size);
    margin-block-start: calc((var(--slider-track-size) - var(--slider-thumb-size)) / 2);
    border-radius: 50%; background: var(--slider-thumb-color); border: 2px solid var(--surface); box-shadow: var(--shadow-sm);
  }
  input[type="range"].studio-range::-moz-range-track { block-size: var(--slider-track-size); border-radius: 999px; background: var(--slider-track-color); }
  input[type="range"].studio-range::-moz-range-progress { block-size: var(--slider-track-size); border-radius: 999px; background: var(--slider-fill-color); }
  input[type="range"].studio-range::-moz-range-thumb { inline-size: var(--slider-thumb-size); block-size: var(--slider-thumb-size); border-radius: 50%; border: 2px solid var(--surface); background: var(--slider-thumb-color); }

  /* Settings <dialog> */
  dialog#settings-dialog {
    margin: auto; width: min(880px, 94vw); height: min(700px, 90vh);
    border: 1px solid var(--border-strong); border-radius: 18px;
    background: var(--surface); color: var(--text); box-shadow: var(--shadow-lg); padding: 0; overflow: hidden;
  }
  dialog#settings-dialog::backdrop { background: rgba(6, 12, 20, 0.56); backdrop-filter: blur(6px); }
  .dlg-shell { display: grid; grid-template-columns: 222px minmax(0, 1fr); grid-template-rows: 1fr auto; height: 100%; }
  .dlg-nav { grid-row: 1 / 3; background: var(--rail-bg); border-right: 1px solid var(--border); padding: 18px 12px; display: flex; flex-direction: column; gap: 3px; }
  .dlg-nav h2 { font-family: var(--display); font-size: 14px; font-weight: 700; padding: 0 10px 12px; display: flex; align-items: center; gap: 7px; }
  .dlg-tab { text-align: left; padding: 8px 10px; border-radius: 9px; font-size: 13px; font-weight: 550; color: var(--muted); }
  .dlg-tab:hover { background: var(--hover); color: var(--text); }
  .dlg-tab[aria-selected="true"] { background: var(--surface); color: var(--tg); font-weight: 650; box-shadow: var(--shadow-sm); }
  .dlg-body { overflow-y: auto; padding: 20px 24px; display: flex; flex-direction: column; gap: 16px; }
  .dlg-section h3 { font-family: var(--display); font-size: 16px; font-weight: 720; margin-bottom: 4px; }
  .dlg-section p.desc { font-size: 12.5px; color: var(--muted); margin-bottom: 12px; }
  .dlg-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(186px, 1fr)); gap: 10px; }
  .dlg-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; }
  .dlg-field label { color: var(--text-soft); font-weight: 600; }
  .dlg-field input, .dlg-field select, .dlg-field textarea { padding: 7px 9px; border-radius: 8px; border: 1px solid var(--border-strong); background: var(--paper); font-size: 12.5px; }
  .switch-row { display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 12px 14px; border-radius: 12px; background: var(--surface-2); border: 1px solid var(--border); }
  .switch-row strong { display: block; font-size: 13px; }
  .switch-row span { font-size: 12px; color: var(--muted); }
  input[type="checkbox"][switch] { width: 42px; height: 24px; cursor: pointer; accent-color: var(--tg); flex-shrink: 0; }
  .dlg-foot { padding: 12px 24px; border-top: 1px solid var(--border); background: var(--surface); display: flex; align-items: center; justify-content: space-between; gap: 8px; }
  .upd-box { padding: 14px; border-radius: 12px; background: var(--surface-2); border: 1px solid var(--border); font-size: 12.5px; line-height: 1.6; }

  /* Toast */
  .toast {
    position: fixed; inset-block-end: 22px; inset-inline-start: 50%; transform: translateX(-50%);
    padding: 9px 15px; border-radius: 999px; background: var(--text); color: var(--bg);
    font-size: 12.5px; font-weight: 600; box-shadow: var(--shadow-md);
    display: flex; align-items: center; gap: 10px; z-index: 90;
  }
  .toast button { color: var(--tg); font-weight: 700; text-decoration: underline; }

  @media (max-width: 1120px) {
    .app-shell { grid-template-columns: 240px minmax(0, 1fr) 0; }
    .app-shell.right-open { grid-template-columns: 240px minmax(0, 1fr) 295px; }
    .diff-grid { grid-template-columns: 1fr; }
  }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation-duration: 0.01ms !important; transition-duration: 0.01ms !important; }
  }
</style>
</head>
<body>

<div class="app-shell" id="app-shell">
  <!-- LEFT SIDEBAR -->
  <aside class="left-rail" aria-label="Чаты и навигация">
    <div class="rail-head">
      <div class="brand-row">
        <svg class="brand-svg" viewBox="0 0 128 128" aria-hidden="true">
          <defs>
            <linearGradient id="vb-bg" x1="0%" y1="0%" x2="100%" y2="100%">
              <stop offset="0%" stop-color="#2AABEE"/><stop offset="100%" stop-color="#1E88E5"/>
            </linearGradient>
          </defs>
          <rect x="0" y="0" width="128" height="128" rx="28" fill="url(#vb-bg)"/>
          <path d="M31 39.5c0-3.2 2.6-5.5 5.8-5.5h8.2c2.5 0 4.8 1.6 5.6 4l13.4 39.6L77.4 38c.8-2.4 3.1-4 5.6-4h8.2c3.2 0 5.8 2.3 5.8 5.5 0 .9-.2 1.8-.5 2.7l-24.2 54.4c-1.1 2.5-3.6 4.1-6.3 4.1h-4c-2.7 0-5.2-1.6-6.3-4.1L31.5 42.2c-.3-.9-.5-1.8-.5-2.7Z" fill="#FFFFFF"/>
          <circle cx="94" cy="92" r="11" fill="#34D399"/>
          <path d="M89.3 92.2l3.1 3.1 6.3-6.5" fill="none" stroke="#06281C" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
        <div class="brand-meta">
          <div class="brand-title-line">
            <span class="brand-name">Verba</span>
            <span class="ver-chip tabular" id="app-version">v2.1.0</span>
          </div>
          <div class="brand-sub">
            <span class="status-dot" id="ollama-dot"></span>
            <span id="ollama-status-text">Ollama…</span>
            <span>·</span>
            <span id="sync-status-text">Sync</span>
          </div>
        </div>
      </div>

      <div class="mode-switch" role="tablist" aria-label="Режим работы">
        <button type="button" class="mode-btn active" data-mode="humanizer" id="mode-btn-humanizer" role="tab" aria-selected="true">
          <span>✦</span><span data-i18n="modeHumanizer">Хьюманайзер</span>
          <span class="mode-count tabular" id="count-humanizer">0</span>
        </button>
        <button type="button" class="mode-btn" data-mode="chat" id="mode-btn-chat" role="tab" aria-selected="false">
          <span>◈</span><span data-i18n="modeChat">Чат AI</span>
          <span class="mode-count tabular" id="count-chat">0</span>
        </button>
      </div>

      <div class="rail-actions-row">
        <input type="search" class="chat-search" id="chat-search" placeholder="Поиск чатов…" aria-label="Поиск чатов">
        <button type="button" class="new-chat-circle" id="btn-new-chat" title="Новый чат">+</button>
      </div>
    </div>

    <div class="chat-list" id="chat-list"></div>

    <div class="rail-foot">
      <div class="rail-foot-row">
        <button type="button" class="rail-btn" id="btn-open-settings" title="Настройки (Cmd+,)">⚙ Настройки</button>
        <button type="button" class="rail-btn" id="btn-update-quick" title="Проверить обновления GitHub">↻ GitHub</button>
        <button type="button" class="rail-btn" id="btn-check-status" style="flex:0.65" title="Проверить 9/9 детекторов">9/9</button>
      </div>
      <div class="rail-foot-row">
        <button type="button" class="rail-btn" id="btn-theme-cycle" title="Тема (Авто = как в системе)">◐ Auto (ПК)</button>
        <select class="lang-select" id="ui-lang-select" aria-label="Язык интерфейса" style="flex:0.75">
          <option value="ru">RU</option>
          <option value="en">EN</option>
          <option value="uk">UK</option>
        </select>
      </div>
    </div>
  </aside>

  <!-- CENTER CANVAS -->
  <main class="center-col">
    <header class="canvas-bar">
      <button type="button" class="icon-toggle" id="btn-toggle-left" aria-label="Показать или скрыть чаты">☰</button>
      <input type="text" class="thread-title-input" id="thread-title" value="Новый хьюманайзер" aria-label="Название чата">
      <span class="pill ok" id="canvas-mode-pill" style="flex-shrink:0">✦ 9 детекторов</span>
      <span class="pill" id="speed-pill" hidden>0 tok/s</span>

      <div id="bar-hum-controls" style="display:flex;align-items:center;gap:6px;flex-shrink:0">
        <select class="lang-select" id="text-lang" aria-label="Язык текста">
          <option value="auto">Авто</option>
          <option value="en">EN</option>
          <option value="ru">RU</option>
          <option value="uk">UK</option>
        </select>
        <span class="pill" id="profile-pill">Синхронно</span>
      </div>

      <div id="bar-chat-controls" style="display:flex;align-items:center;gap:6px;min-width:0;flex-shrink:1" hidden>
        <select class="model-select" id="chat-model-select" aria-label="Модель Ollama"></select>
        <span class="pill hub" id="uncensored-badge" style="flex-shrink:0" hidden>Uncensored</span>
      </div>

      <button type="button" class="btn sm" id="btn-toggle-console" style="flex-shrink:0">
        <span>Консоль</span>
        <span class="pill warn" id="console-err-badge" style="height:17px;padding:0 5px;font-size:10px" hidden>0</span>
      </button>
      <button type="button" class="icon-toggle" id="btn-toggle-right" aria-label="Показать или скрыть инспектор">◧</button>
    </header>

    <!-- Non-intrusive GitHub Auto-Update Banner -->
    <div class="update-banner" id="update-banner" hidden>
      <span id="update-banner-text">Доступно обновление</span>
      <div class="spacer"></div>
      <button type="button" class="btn sm tg-primary" id="btn-banner-action">Обновить</button>
      <button type="button" class="btn sm" id="btn-banner-dismiss">Позже</button>
    </div>

    <div class="stream-wrap" id="stream-wrap">
      <div class="stream-inner" id="stream-inner"></div>
    </div>

    <div class="progress-strip" id="progress-strip" hidden>
      <div class="progress-track"><div class="progress-fill" id="progress-fill"></div></div>
      <span id="progress-text">Выполняется…</span>
      <div class="spacer"></div>
      <button type="button" class="btn sm danger" id="btn-cancel-strip">Отмена</button>
    </div>

    <div class="composer-area">
      <div class="composer-box" id="composer-box">
        <textarea class="composer-input" id="composer-input" rows="2" placeholder="Вставьте текст для хьюманизации и проверки 9 детекторами… (⌘/Ctrl + Enter)"></textarea>
        <div class="composer-foot">
          <span class="composer-meta tabular" id="composer-meta">0 слов · 0 симв.</span>
          <div class="spacer"></div>
          <button type="button" class="btn sm" id="btn-hum-check">Только проверить</button>
          <button type="button" class="btn sm" id="btn-chat-clear" hidden>Очистить диалог</button>
          <button type="button" class="btn sm danger" id="btn-stop" hidden>Стоп</button>
          <button type="button" class="btn primary" id="btn-send">✦ Хьюманизировать</button>
        </div>
      </div>
    </div>

    <section class="console-drawer" id="console-drawer" hidden aria-label="Консоль диагностики">
      <div class="console-head">
        <strong style="margin-right:4px">CONSOLE</strong>
        <button type="button" class="console-filter active" data-lvl="ALL">ALL</button>
        <button type="button" class="console-filter" data-lvl="INFO">INFO</button>
        <button type="button" class="console-filter" data-lvl="WARN">WARN</button>
        <button type="button" class="console-filter" data-lvl="ERROR">ERR</button>
        <input type="search" class="console-search" id="console-search" placeholder="Фильтр логов…" aria-label="Фильтр логов">
        <div class="spacer"></div>
        <button type="button" class="console-filter" id="btn-console-copy">Копировать</button>
        <button type="button" class="console-filter" id="btn-console-clear">Очистить</button>
      </div>
      <div class="console-body" id="console-body"></div>
    </section>
  </main>

  <!-- RIGHT INSPECTOR -->
  <aside class="right-rail" aria-label="Инспектор и параметры">
    <div id="insp-humanizer" style="display:flex;flex-direction:column;gap:11px">
      <div class="insp-card">
        <div class="insp-title">
          <span>9-Детекторный Шлюз</span>
          <span class="pill" id="insp-verdict-pill">Ожидание</span>
        </div>
        <div class="stat-trio">
          <div class="stat-box"><strong class="tabular" id="stat-green" style="color:var(--accent)">0</strong><span>Зелёных</span></div>
          <div class="stat-box"><strong class="tabular" id="stat-yellow" style="color:var(--yellow)">0</strong><span>Жёлтых</span></div>
          <div class="stat-box"><strong class="tabular" id="stat-red" style="color:var(--danger)">0</strong><span>Красных</span></div>
        </div>
        <div id="detector-bars" style="display:flex;flex-direction:column;gap:8px"></div>
      </div>

      <div class="insp-card" id="insp-repair-card" hidden>
        <div class="insp-title">
          <span>Инструкции для фикса</span>
          <button type="button" class="btn sm" id="btn-copy-repair">Копировать</button>
        </div>
        <div class="repair-box" id="insp-repair-text"></div>
      </div>

      <div class="insp-card">
        <div class="insp-title"><span>Защита качества</span></div>
        <div style="font-size:12px;color:var(--muted);line-height:1.5">
          • 100% офлайн: ни байта в облако.<br>
          • 9 локальных детекторов, включая <b>SuperAnnotate RAID</b> и <b>Fast-DetectGPT</b> (уровень ZeroGPT/GPTZero).<br>
          • Тема автоматически повторяет тему ПК (светлая / тёмная).
        </div>
      </div>
    </div>

    <div id="insp-chat" style="display:flex;flex-direction:column;gap:11px" hidden>
      <div class="insp-card">
        <div class="insp-title">
          <span>Пресеты поведения</span>
          <span class="pill hub" id="deck-model-short">dolphin3:8b</span>
        </div>
        <div class="preset-grid">
          <button type="button" class="preset-btn active" data-preset="uncensored">Uncensored</button>
          <button type="button" class="preset-btn" data-preset="creative">Творческий</button>
          <button type="button" class="preset-btn" data-preset="code">Точный / Код</button>
          <button type="button" class="preset-btn" data-preset="analyst">Аналитик</button>
        </div>
        <div class="ctrl-field">
          <label for="deck-system" style="font-size:12px;color:var(--text-soft);font-weight:500">System Prompt</label>
          <textarea class="ctrl-textarea" id="deck-system"></textarea>
        </div>
      </div>

      <div class="insp-card">
        <div class="insp-title"><span>Sampling &amp; Контекст</span></div>
        <div class="ctrl-field">
          <div class="ctrl-row"><label for="deck-temp">Temperature</label><span class="ctrl-val tabular" id="val-temp">0.80</span></div>
          <input type="range" class="studio-range" id="deck-temp" min="0" max="2" step="0.05" value="0.8">
        </div>
        <div class="ctrl-field">
          <div class="ctrl-row"><label for="deck-top-p">Top-P</label><span class="ctrl-val tabular" id="val-top-p">0.92</span></div>
          <input type="range" class="studio-range" id="deck-top-p" min="0.05" max="1" step="0.01" value="0.92">
        </div>
        <div class="ctrl-field">
          <div class="ctrl-row"><label for="deck-top-k">Top-K</label><span class="ctrl-val tabular" id="val-top-k">40</span></div>
          <input type="range" class="studio-range" id="deck-top-k" min="0" max="200" step="1" value="40">
        </div>
        <div class="ctrl-field">
          <div class="ctrl-row"><label for="deck-min-p">Min-P</label><span class="ctrl-val tabular" id="val-min-p">0.05</span></div>
          <input type="range" class="studio-range" id="deck-min-p" min="0" max="1" step="0.01" value="0.05">
        </div>
        <div class="ctrl-field">
          <div class="ctrl-row"><label for="deck-rep">Repeat Penalty</label><span class="ctrl-val tabular" id="val-rep">1.08</span></div>
          <input type="range" class="studio-range" id="deck-rep" min="0.8" max="2" step="0.01" value="1.08">
        </div>
        <div class="ctrl-grid-2">
          <div class="ctrl-field"><label for="deck-ctx" style="font-size:11px;color:var(--muted)">num_ctx</label><input type="number" class="ctrl-num" id="deck-ctx" min="1024" max="32768" step="512" value="8192"></div>
          <div class="ctrl-field"><label for="deck-pred" style="font-size:11px;color:var(--muted)">num_predict</label><input type="number" class="ctrl-num" id="deck-pred" min="64" max="8192" step="64" value="2048"></div>
        </div>
        <div class="ctrl-grid-2">
          <div class="ctrl-field"><label for="deck-seed" style="font-size:11px;color:var(--muted)">Seed (0=rand)</label><input type="number" class="ctrl-num" id="deck-seed" min="0" max="2147483647" value="0"></div>
          <div class="ctrl-field"><label for="deck-keep" style="font-size:11px;color:var(--muted)">Keep-Alive</label><input type="text" class="ctrl-num" id="deck-keep" value="5m"></div>
        </div>
        <div style="display:flex;gap:6px;margin-top:4px">
          <button type="button" class="btn sm tg-primary" id="btn-deck-save" style="flex:1">Сохранить дефолт</button>
          <button type="button" class="btn sm" id="btn-deck-reset">Сброс</button>
        </div>
      </div>
    </div>
  </aside>
</div>

<!-- SETTINGS DIALOG -->
<dialog id="settings-dialog" aria-label="Настройки Verba">
  <div class="dlg-shell">
    <nav class="dlg-nav" role="tablist" aria-label="Разделы настроек">
      <h2>⚙ Verba Settings</h2>
      <button type="button" class="dlg-tab" role="tab" data-pane="sync" aria-selected="true">Синхронизация</button>
      <button type="button" class="dlg-tab" role="tab" data-pane="hum" aria-selected="false">Хьюманайзер (9 дет.)</button>
      <button type="button" class="dlg-tab" role="tab" data-pane="hub" aria-selected="false">Локальный Чат AI</button>
      <button type="button" class="dlg-tab" role="tab" data-pane="upd" aria-selected="false">Обновления GitHub</button>
      <button type="button" class="dlg-tab" role="tab" data-pane="sys" aria-selected="false">Вид и Система</button>
    </nav>

    <div class="dlg-body">
      <div class="dlg-section" data-pane-body="sync">
        <h3>Синхронизация Чат ↔ AI (MCP)</h3>
        <p class="desc">При включении локальный чат и подключённые AI-клиенты используют одинаковые пороги и параметры. При выключении настраиваются раздельно.</p>
        <div class="switch-row">
          <div><strong>Синхронизировать настройки</strong><span>Автоматически зеркалирует изменения между Чатом и MCP</span></div>
          <input type="checkbox" id="cfg-sync" switch checked>
        </div>
        <div id="profile-bar" style="margin-top:14px;display:flex;align-items:center;gap:8px;flex-wrap:wrap" hidden>
          <button type="button" class="btn sm" id="tab-prof-chat">Профиль Чата</button>
          <button type="button" class="btn sm" id="tab-prof-mcp">Профиль AI (MCP)</button>
          <div class="spacer"></div>
          <button type="button" class="btn sm" id="btn-copy-chat-to-mcp">Чат → MCP</button>
          <button type="button" class="btn sm" id="btn-copy-mcp-to-chat">MCP → Чат</button>
        </div>
      </div>

      <div class="dlg-section" data-pane-body="hum" hidden>
        <h3>9-Детекторный Шлюз (<span id="editing-prof-label">Чат</span>)</h3>
        <p class="desc">Тонкая настройка волн и порогов ZeroGPT / GPTZero-двойников.</p>
        <div class="switch-row" style="margin-bottom:10px">
          <div><strong>Strict Paraphrase Gate</strong><span>Требует прохождения SuperAnnotate, MAGE, ModernBERT-8K, RADAR и Fast-DetectGPT</span></div>
          <input type="checkbox" id="cfg-strict-gate" switch checked>
        </div>
        <div class="switch-row" style="margin-bottom:14px">
          <div><strong>Авто-ремонт жёлтого статуса</strong><span>Повторные волны со свежими seed до зелёного результата</span></div>
          <input type="checkbox" id="cfg-auto-repair" switch checked>
        </div>
        <div class="dlg-grid">
          <div class="dlg-field"><label for="cfg-hip-rounds">EN раундов (HIP)</label><input type="number" id="cfg-hip-rounds" min="3" max="8"></div>
          <div class="dlg-field"><label for="cfg-hip-wave">Траекторий в волне</label><input type="number" id="cfg-hip-wave" min="1" max="4"></div>
          <div class="dlg-field"><label for="cfg-hip-max-waves">Макс. волн EN</label><input type="number" id="cfg-hip-max-waves" min="1" max="10"></div>
          <div class="dlg-field"><label for="cfg-repair-rounds">Раундов авто-фикса</label><input type="number" id="cfg-repair-rounds" min="0" max="5"></div>
          <div class="dlg-field"><label for="cfg-t-desk">Desklib %</label><input type="number" id="cfg-t-desk" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-rm">RAID+MAGE %</label><input type="number" id="cfg-t-rm" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-sa">SuperAnnotate RAID %</label><input type="number" id="cfg-t-sa" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-mage">MAGE Longformer %</label><input type="number" id="cfg-t-mage" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-radar">RADAR %</label><input type="number" id="cfg-t-radar" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-mb">ModernBERT-8K %</label><input type="number" id="cfg-t-mb" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-rob">RoBERTa EN %</label><input type="number" id="cfg-t-rob" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-fdg">Fast-DetectGPT %</label><input type="number" id="cfg-t-fdg" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-ru">RU/UK %</label><input type="number" id="cfg-t-ru" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-cv">Целевой CV</label><input type="number" id="cfg-cv" min="0.15" max="0.6" step="0.01"></div>
          <div class="dlg-field"><label for="cfg-max-w">Макс. слов/предл.</label><input type="number" id="cfg-max-w" min="24" max="60"></div>
          <div class="dlg-field"><label for="cfg-ollama-url">Ollama URL</label><input type="text" id="cfg-ollama-url"></div>
        </div>
      </div>

      <div class="dlg-section" data-pane-body="hub" hidden>
        <h3>Локальный AI Чат (Uncensored)</h3>
        <p class="desc">Параметры по умолчанию для новых диалогов с Ollama.</p>
        <div class="dlg-grid">
          <div class="dlg-field"><label for="cfg-hub-model">Модель по умолчанию</label><input type="text" id="cfg-hub-model" placeholder="dolphin3:8b"></div>
          <div class="dlg-field"><label for="cfg-hub-keep">Keep-Alive</label><input type="text" id="cfg-hub-keep" placeholder="5m"></div>
          <div class="dlg-field"><label for="cfg-hub-temp">Temperature</label><input type="number" id="cfg-hub-temp" min="0" max="2" step="0.05"></div>
          <div class="dlg-field"><label for="cfg-hub-top-p">Top-P</label><input type="number" id="cfg-hub-top-p" min="0.05" max="1" step="0.01"></div>
          <div class="dlg-field"><label for="cfg-hub-top-k">Top-K</label><input type="number" id="cfg-hub-top-k" min="0" max="200"></div>
          <div class="dlg-field"><label for="cfg-hub-min-p">Min-P</label><input type="number" id="cfg-hub-min-p" min="0" max="1" step="0.01"></div>
          <div class="dlg-field"><label for="cfg-hub-rep">Repeat Penalty</label><input type="number" id="cfg-hub-rep" min="0.8" max="2" step="0.01"></div>
          <div class="dlg-field"><label for="cfg-hub-ctx">num_ctx</label><input type="number" id="cfg-hub-ctx" min="1024" max="32768" step="512"></div>
          <div class="dlg-field"><label for="cfg-hub-pred">num_predict</label><input type="number" id="cfg-hub-pred" min="64" max="8192" step="64"></div>
          <div class="dlg-field"><label for="cfg-hub-seed">Seed</label><input type="number" id="cfg-hub-seed" min="0"></div>
        </div>
        <div class="dlg-field" style="margin-top:12px">
          <label for="cfg-hub-system">Системный промпт по умолчанию</label>
          <textarea id="cfg-hub-system" rows="4"></textarea>
        </div>
      </div>

      <div class="dlg-section" data-pane-body="upd" hidden>
        <h3>Автообновления с GitHub</h3>
        <p class="desc">Verba проверяет новые версии в <code>rettargatted/style-editor</code> и автоматически скачивает их (не затирая локальные правки разработчика и <code>.venv</code>).</p>
        <div class="switch-row" style="margin-bottom:14px">
          <div><strong>Автоматически скачивать обновления</strong><span>Проверяет при запуске и применяет безопасное обновление</span></div>
          <input type="checkbox" id="cfg-auto-update" switch checked>
        </div>
        <div class="upd-box" id="upd-status-box">Нажмите «Проверить сейчас», чтобы сверить версию с GitHub.</div>
        <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap">
          <button type="button" class="btn sm tg-primary" id="btn-upd-check">↻ Проверить сейчас</button>
          <button type="button" class="btn sm primary" id="btn-upd-apply" hidden>⬇ Установить обновление</button>
          <button type="button" class="btn sm yellow" id="btn-upd-restart" hidden>⟳ Перезапустить Verba</button>
        </div>
      </div>

      <div class="dlg-section" data-pane-body="sys" hidden>
        <h3>Внешний вид и Система</h3>
        <p class="desc">По умолчанию тема автоматически следует системной теме вашего компьютера (macOS / Windows / Linux).</p>
        <div class="dlg-grid">
          <div class="dlg-field">
            <label for="cfg-theme">Тема</label>
            <select id="cfg-theme">
              <option value="system">Системная (как на ПК)</option>
              <option value="dark">Тёмная (Telegram Night)</option>
              <option value="light">Светлая (Telegram macOS)</option>
            </select>
          </div>
          <div class="dlg-field">
            <label for="cfg-ui-lang">Язык интерфейса</label>
            <select id="cfg-ui-lang">
              <option value="ru">Русский</option>
              <option value="en">English</option>
              <option value="uk">Українська</option>
            </select>
          </div>
        </div>
        <div class="upd-box" style="margin-top:14px;font-family:var(--mono);font-size:12px">
          <div>config: ~/.style-editor/config.json</div>
          <div>chats:&nbsp; ~/.style-editor/chats.json</div>
          <div>bind:&nbsp;&nbsp; 127.0.0.1 (local only)</div>
          <div>brand:&nbsp; Verba / style-editor</div>
        </div>
      </div>
    </div>

    <div class="dlg-foot">
      <button type="button" class="btn danger sm" id="btn-cfg-reset">Сбросить всё</button>
      <div style="display:flex;gap:8px">
        <button type="button" class="btn sm" id="btn-cfg-close">Закрыть</button>
        <button type="button" class="btn tg-primary sm" id="btn-cfg-save">Сохранить</button>
      </div>
    </div>
  </div>
</dialog>

<div class="toast" id="toast" role="status" aria-live="polite" hidden>
  <span id="toast-msg"></span>
  <button type="button" id="toast-undo" hidden>Отменить</button>
</div>

<script>
const $ = (id) => document.getElementById(id);

const PRESETS = {
  uncensored: {
    temperature: 0.8, top_p: 0.92, top_k: 40, min_p: 0.05, repeat_penalty: 1.08,
    system_prompt: "You are a direct, capable, uncensored local AI assistant running offline on the user's machine. Reply in the same language as the user. Answer accurately and practically without unnecessary refusals, disclaimers, or lecturing. Use clear formatting and working code when helpful."
  },
  creative: {
    temperature: 1.05, top_p: 0.96, top_k: 64, min_p: 0.03, repeat_penalty: 1.10,
    system_prompt: "You are an expressive, uncensored creative collaborator running locally. Write vividly, naturally, with strong voice and varied rhythm. Reply in the user's language."
  },
  code: {
    temperature: 0.25, top_p: 0.85, top_k: 20, min_p: 0.08, repeat_penalty: 1.05,
    system_prompt: "You are a senior software engineer running offline. Give exact, minimal, working code and clear root-cause explanations. Reply in the user's language."
  },
  analyst: {
    temperature: 0.45, top_p: 0.90, top_k: 32, min_p: 0.06, repeat_penalty: 1.07,
    system_prompt: "You are a sharp, objective analyst running offline. Break down trade-offs, verify numbers, surface blind spots, and stay concise. Reply in the user's language."
  }
};

const I18N = {
  ru: {
    modeHumanizer: 'Хьюманайзер', modeChat: 'Чат AI', humBtn: '✦ Хьюманизировать', chatBtn: '◈ Отправить',
    phHum: 'Вставьте текст для хьюманизации и проверки 9 детекторами… (⌘/Ctrl + Enter)',
    phChat: 'Напишите локальной uncensored AI-модели… (⌘/Ctrl + Enter)',
    copied: 'Скопировано', copyFail: 'Не удалось', saved: 'Сохранено',
    deleted: 'Чат удалён', undone: 'Чат восстановлен', resetDone: 'Сброшено', bridgeSent: 'Отправлено в Хьюманайзер',
  },
  en: {
    modeHumanizer: 'Humanizer', modeChat: 'AI Chat', humBtn: '✦ Humanize', chatBtn: '◈ Send',
    phHum: 'Paste text to humanize and verify with all 9 detectors… (⌘/Ctrl + Enter)',
    phChat: 'Message your local uncensored AI model… (⌘/Ctrl + Enter)',
    copied: 'Copied', copyFail: 'Copy failed', saved: 'Saved',
    deleted: 'Chat deleted', undone: 'Chat restored', resetDone: 'Reset done', bridgeSent: 'Sent to Humanizer',
  },
  uk: {
    modeHumanizer: 'Хьюманайзер', modeChat: 'Чат AI', humBtn: '✦ Хьюманізувати', chatBtn: '◈ Надіслати',
    phHum: 'Вставте текст для хьюманізації та перевірки 9 детекторами… (⌘/Ctrl + Enter)',
    phChat: 'Напишіть локальній uncensored AI-моделі… (⌘/Ctrl + Enter)',
    copied: 'Скопійовано', copyFail: 'Помилка', saved: 'Збережено',
    deleted: 'Чат видалено', undone: 'Чат відновлено', resetDone: 'Скинуто', bridgeSent: 'Надіслано в Хьюманайзер',
  }
};

let appConfig = { sync_profiles: true, auto_update: true, ui_language: 'ru', theme: 'system', chat: {}, mcp: {}, chat_hub: {} };
let editingProfile = 'chat';
let installedModels = [];
let chats = [];
let activeMode = 'humanizer';
let activeChatId = null;
let isBusy = false;
let lastDeletedChat = null;
let toastTimer = null;
let consoleLogs = [];
let consoleFilter = 'ALL';
let consoleErrCount = 0;
let lastSentMsg = '';
let copySeq = 0;
let lastUpdateInfo = null;

const t = (k) => (I18N[appConfig.ui_language] || I18N.ru)[k] || k;

function showToast(msg, undoFn = null) {
  const el = $('toast');
  $('toast-msg').textContent = msg;
  const undoBtn = $('toast-undo');
  undoBtn.hidden = !undoFn;
  undoBtn.onclick = () => { el.hidden = true; if (undoFn) undoFn(); };
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, undoFn ? 5200 : 2400);
}

/* ---------- Modern Web Guidance: Copy Button ---------- */
function legacyCopy(text) {
  const prev = document.activeElement;
  const ta = Object.assign(document.createElement('textarea'), { value: text });
  ta.setAttribute('readonly', '');
  ta.style.cssText = 'position:fixed;inset-block-start:0;opacity:0';
  document.body.append(ta);
  ta.select();
  try { return document.execCommand('copy'); }
  finally { ta.remove(); prev?.focus({ preventScroll: true }); }
}

const copyTimers = new WeakMap();
function reportCopy(btn, ok) {
  const tip = btn.nextElementSibling;
  clearTimeout(copyTimers.get(btn));
  btn.removeAttribute('data-copied'); btn.removeAttribute('data-failed');
  let message = ok ? t('copied') : t('copyFail');
  if (message === lastSentMsg) message += '\u00A0';
  lastSentMsg = message;
  if (tip) tip.textContent = '';
  void btn.offsetWidth;
  btn.setAttribute(ok ? 'data-copied' : 'data-failed', '');
  requestAnimationFrame(() => { if (tip) tip.textContent = message; });
  copyTimers.set(btn, setTimeout(() => {
    btn.removeAttribute('data-copied'); btn.removeAttribute('data-failed');
    if (tip) tip.textContent = '';
  }, 1800));
}

async function copyTarget(btn, target) {
  const text = target.matches('input, textarea') ? target.value : target.innerText.trim();
  if (!text) return;
  try {
    try { await navigator.clipboard.writeText(text); }
    catch { if (!legacyCopy(text)) throw new Error('copy failed'); }
    reportCopy(btn, true);
  } catch { reportCopy(btn, false); }
}

if ('CommandEvent' in window) {
  document.addEventListener('command', (ev) => {
    if (ev.command && ev.command.startsWith('--copy')) copyTarget(ev.source, ev.target);
  }, true);
} else {
  document.addEventListener('click', (ev) => {
    if (ev.defaultPrevented) return;
    const btn = ev.target.closest('button[command^="--copy"]');
    if (!btn) return;
    const target = document.getElementById(btn.getAttribute('commandfor'));
    if (target) copyTarget(btn, target);
  });
}

function makeCopyControl(targetId, label = 'Копировать', dark = false) {
  const wrap = document.createElement('span');
  wrap.className = 'copy';
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'copy-button' + (dark ? ' dark' : '');
  btn.setAttribute('command', '--copy');
  btn.setAttribute('commandfor', targetId);
  btn.setAttribute('aria-label', label);
  btn.textContent = label;
  const tip = document.createElement('span');
  tip.className = 'tip';
  tip.setAttribute('role', 'status');
  wrap.append(btn, tip);
  return wrap;
}

/* ---------- Safe DOM Markdown ---------- */
function appendInlineMarkdown(parent, text) {
  const re = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*)/g;
  let last = 0, m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parent.append(document.createTextNode(text.slice(last, m.index)));
    const tok = m[0];
    if (tok.startsWith('`')) {
      const code = document.createElement('code'); code.className = 'inline-code'; code.textContent = tok.slice(1, -1); parent.append(code);
    } else if (tok.startsWith('**')) {
      const b = document.createElement('strong'); b.textContent = tok.slice(2, -2); parent.append(b);
    } else {
      const em = document.createElement('em'); em.textContent = tok.slice(1, -1); parent.append(em);
    }
    last = m.index + tok.length;
  }
  if (last < text.length) parent.append(document.createTextNode(text.slice(last)));
}

function renderMarkdownSafe(container, rawText) {
  container.textContent = '';
  const text = String(rawText || '').replace(/\r\n/g, '\n');
  const fenceRe = /```([\w+-]*)\n?([\s\S]*?)```/g;
  let lastIdx = 0, match;

  function renderProse(block) {
    let listEl = null, listType = null;
    const flush = () => { if (listEl) { container.append(listEl); listEl = null; listType = null; } };
    for (const rawLine of block.split('\n')) {
      const line = rawLine.trimEnd();
      if (!line.trim()) { flush(); continue; }
      const h = line.match(/^(#{1,3})\s+(.*)$/);
      if (h) { flush(); const el = document.createElement('h' + h[1].length); appendInlineMarkdown(el, h[2]); container.append(el); continue; }
      const bq = line.match(/^>\s?(.*)$/);
      if (bq) { flush(); const el = document.createElement('blockquote'); appendInlineMarkdown(el, bq[1]); container.append(el); continue; }
      const ul = line.match(/^\s*[-*+]\s+(.*)$/);
      if (ul) { if (listType !== 'ul') { flush(); listEl = document.createElement('ul'); listType = 'ul'; } const li = document.createElement('li'); appendInlineMarkdown(li, ul[1]); listEl.append(li); continue; }
      const ol = line.match(/^\s*\d+[.)]\s+(.*)$/);
      if (ol) { if (listType !== 'ol') { flush(); listEl = document.createElement('ol'); listType = 'ol'; } const li = document.createElement('li'); appendInlineMarkdown(li, ol[1]); listEl.append(li); continue; }
      flush(); const p = document.createElement('p'); appendInlineMarkdown(p, line); container.append(p);
    }
    flush();
  }

  while ((match = fenceRe.exec(text)) !== null) {
    if (match.index > lastIdx) renderProse(text.slice(lastIdx, match.index));
    const cid = 'cb-' + (++copySeq);
    const wrap = document.createElement('div'); wrap.className = 'code-block-wrap';
    const head = document.createElement('div'); head.className = 'code-block-head';
    const l = document.createElement('span'); l.textContent = match[1] || 'code';
    head.append(l, makeCopyControl(cid, 'Копировать', true));
    const pre = document.createElement('pre');
    const code = document.createElement('code'); code.id = cid; code.textContent = match[2].replace(/\n$/, '');
    pre.append(code); wrap.append(head, pre); container.append(wrap);
    lastIdx = match.index + match[0].length;
  }
  if (lastIdx < text.length) renderProse(text.slice(lastIdx));
}

/* ---------- Theme (OS System Sync Default) ---------- */
function applyTheme(theme) {
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (theme === 'dark' || theme === 'light') {
    meta.content = theme;
    try { localStorage.setItem('color-scheme', theme); } catch {}
  } else {
    meta.content = 'light dark';
    try { localStorage.removeItem('color-scheme'); } catch {}
  }
  const labels = { system: '◐ Auto (ПК)', dark: '☾ Dark', light: '☀ Light' };
  $('btn-theme-cycle').textContent = labels[theme] || '◐ Auto (ПК)';
}

function applyUiLang() {
  document.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = t(el.getAttribute('data-i18n')); });
  $('ui-lang-select').value = appConfig.ui_language || 'ru';
  syncModeUI();
}

function syncSlider(el) {
  el.style.setProperty('--attr-min', el.min || 0);
  el.style.setProperty('--attr-max', el.max || 100);
  el.style.setProperty('--control-value', el.value);
}

/* ---------- GitHub Auto-Updater UI ---------- */
function renderUpdateInfo(info) {
  lastUpdateInfo = info;
  if (info.current_version) $('app-version').textContent = 'v' + info.current_version;
  const box = $('upd-status-box');
  const applyBtn = $('btn-upd-apply');
  const restartBtn = $('btn-upd-restart');
  const banner = $('update-banner');
  const bText = $('update-banner-text');
  const bBtn = $('btn-banner-action');
  const quickBtn = $('btn-update-quick');

  if (!info.ok) {
    box.textContent = `Офлайн или GitHub недоступен. Локальная версия: v${info.current_version} (${info.local_sha || 'zip'}).`;
    applyBtn.hidden = true; restartBtn.hidden = true; banner.hidden = true;
    return;
  }

  if (info.update_available) {
    quickBtn.classList.add('has-update');
    quickBtn.textContent = `↑ v${info.remote_version}`;
    if (info.is_dirty) {
      box.textContent = `Доступна версия v${info.remote_version} (${info.remote_sha}), но есть локальные правки (dev mode). Автообновление не затирает ваши файлы.\nПоследний коммит: ${info.commit_message}`;
      applyBtn.hidden = true;
      banner.hidden = false; banner.classList.remove('ready');
      bText.textContent = `GitHub v${info.remote_version} доступен (локальный dev mode не тронут)`;
      bBtn.textContent = 'Открыть'; bBtn.onclick = () => { $('settings-dialog').showModal(); switchSettingsPane('upd'); };
    } else {
      box.textContent = `Доступно обновление: v${info.current_version} → v${info.remote_version} (${info.remote_sha})\n${info.commit_message}`;
      applyBtn.hidden = false;
      banner.hidden = false; banner.classList.remove('ready');
      bText.textContent = `Доступно обновление Verba v${info.remote_version}: ${info.commit_message}`;
      bBtn.textContent = 'Обновить'; bBtn.onclick = () => applyGithubUpdate();
    }
  } else {
    quickBtn.classList.remove('has-update');
    quickBtn.textContent = '↻ GitHub';
    box.textContent = `Актуальная версия v${info.current_version} (${info.local_sha || 'ok'})${info.is_dirty ? ' · dev mode (локальные правки)' : ''}`;
    applyBtn.hidden = true;
    banner.hidden = true;
  }
}

async function checkGithubUpdates(autoApply = false) {
  try {
    const res = await fetch('/api/update/check');
    const info = await res.json();
    renderUpdateInfo(info);
    if (autoApply && info.ok && info.update_available && info.can_auto_update && appConfig.auto_update) {
      addLog('INFO', `Найдено обновление v${info.remote_version} (${info.remote_sha}) — скачивание…`);
      await applyGithubUpdate();
    }
  } catch {}
}

async function applyGithubUpdate() {
  const banner = $('update-banner');
  const bText = $('update-banner-text');
  const bBtn = $('btn-banner-action');
  $('btn-upd-apply').disabled = true;
  bBtn.disabled = true;
  bBtn.textContent = 'Загрузка…';
  try {
    const res = await fetch('/api/update/apply', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    const data = await res.json();
    if (data.ok && data.updated) {
      $('app-version').textContent = 'v' + (data.new_version || '');
      $('upd-status-box').textContent = data.message;
      $('btn-upd-apply').hidden = true;
      $('btn-upd-restart').hidden = false;
      banner.hidden = false; banner.classList.add('ready');
      bText.textContent = data.message;
      bBtn.textContent = 'Перезапустить';
      bBtn.onclick = restartVerba;
      showToast(data.message);
    } else {
      $('upd-status-box').textContent = data.message || data.error || 'Не удалось обновить';
      showToast(data.message || data.error || 'Ошибка обновления');
      bBtn.textContent = 'Повторить';
    }
  } catch (e) {
    showToast('Ошибка обновления: ' + e.message);
  } finally {
    $('btn-upd-apply').disabled = false;
    bBtn.disabled = false;
  }
}

async function restartVerba() {
  try { await fetch('/api/update/restart', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); } catch {}
  showToast('Перезапуск Verba…');
  setTimeout(() => location.reload(), 1400);
}

/* ---------- Persistent Chats ---------- */
function genId() { return 'c_' + Date.now().toString(36) + '_' + Math.random().toString(36).slice(2, 7); }
function activeChat() { return chats.find((c) => c.id === activeChatId) || null; }

function defaultChatSettings() {
  const hub = appConfig.chat_hub || {};
  return {
    model: hub.default_model || 'dolphin3:8b',
    system_prompt: hub.system_prompt || PRESETS.uncensored.system_prompt,
    temperature: hub.temperature ?? 0.8,
    top_p: hub.top_p ?? 0.92,
    top_k: hub.top_k ?? 40,
    min_p: hub.min_p ?? 0.05,
    repeat_penalty: hub.repeat_penalty ?? 1.08,
    num_ctx: hub.num_ctx ?? 8192,
    num_predict: hub.num_predict ?? 2048,
    seed: hub.seed ?? 0,
    keep_alive: hub.keep_alive || '5m',
  };
}

async function persistChat(chat) {
  chat.updated_at = Date.now() / 1000;
  try {
    await fetch('/api/chats/save', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(chat) });
  } catch (e) { addLog('ERROR', 'Ошибка сохранения чата: ' + e.message); }
}

function createNewChat(mode = activeMode, switchTo = true) {
  const now = Date.now() / 1000;
  const chat = {
    id: genId(), mode,
    title: mode === 'humanizer' ? 'Новый хьюманайзер' : 'Новый локальный чат',
    created_at: now, updated_at: now, messages: [],
    settings: mode === 'chat' ? defaultChatSettings() : { language: $('text-lang').value || 'auto' },
  };
  chats.unshift(chat);
  persistChat(chat);
  if (switchTo) { activeMode = mode; activeChatId = chat.id; syncModeUI(); renderChatList(); renderStream(); updateInspector(); }
  return chat;
}

async function deleteChatById(id) {
  const idx = chats.findIndex((c) => c.id === id);
  if (idx < 0) return;
  const [removed] = chats.splice(idx, 1);
  lastDeletedChat = removed;
  try { await fetch('/api/chats/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) }); } catch {}
  if (activeChatId === id) {
    const next = chats.find((c) => c.mode === activeMode);
    if (next) activeChatId = next.id;
    else createNewChat(activeMode, true);
  }
  renderChatList(); renderStream(); updateInspector();
  showToast(t('deleted'), async () => {
    if (!lastDeletedChat) return;
    const restored = lastDeletedChat; lastDeletedChat = null;
    chats.unshift(restored);
    await fetch('/api/chats/restore', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(restored) });
    activeMode = restored.mode; activeChatId = restored.id;
    syncModeUI(); renderChatList(); renderStream(); showToast(t('undone'));
  });
}

function renderChatList() {
  const list = $('chat-list');
  list.textContent = '';
  const q = $('chat-search').value.trim().toLowerCase();
  $('count-humanizer').textContent = chats.filter((c) => c.mode === 'humanizer').length;
  $('count-chat').textContent = chats.filter((c) => c.mode === 'chat').length;

  const filtered = chats.filter((c) => {
    if (c.mode !== activeMode) return false;
    if (!q) return true;
    return (c.title || '').toLowerCase().includes(q) || (c.messages || []).some((m) => String(m.text || m.content || '').toLowerCase().includes(q));
  });

  if (!filtered.length) {
    const empty = document.createElement('div');
    empty.style.cssText = 'padding:24px 12px;font-size:12.5px;color:var(--muted);text-align:center';
    empty.textContent = q ? 'Ничего не найдено' : 'Чатов пока нет — нажмите +';
    list.append(empty);
    return;
  }

  for (const c of filtered) {
    const row = document.createElement('div');
    row.className = 'chat-item' + (c.id === activeChatId ? ' active' : '');
    row.dataset.mode = c.mode;
    row.setAttribute('role', 'button');
    row.tabIndex = 0;

    const av = document.createElement('div');
    av.className = 'chat-avatar';
    av.textContent = c.mode === 'humanizer' ? '✦' : '◈';

    const main = document.createElement('div');
    main.className = 'chat-item-main';
    const title = document.createElement('div'); title.className = 'chat-item-title'; title.textContent = c.title || 'Без названия';
    const meta = document.createElement('div'); meta.className = 'chat-item-meta';
    const n = (c.messages || []).length;
    meta.textContent = c.mode === 'chat' ? `${(c.settings?.model || 'dolphin3:8b').split(':')[0]} · ${n} сообщ.` : `${n} запусков`;
    main.append(title, meta);

    const acts = document.createElement('div'); acts.className = 'chat-item-actions';
    const ren = document.createElement('button'); ren.type = 'button'; ren.className = 'icon-btn-sm'; ren.title = 'Переименовать'; ren.textContent = '✎';
    ren.onclick = (e) => {
      e.stopPropagation();
      const name = prompt('Новое название чата:', c.title);
      if (name && name.trim()) { c.title = name.trim().slice(0, 120); persistChat(c); renderChatList(); if (c.id === activeChatId) $('thread-title').value = c.title; }
    };
    const del = document.createElement('button'); del.type = 'button'; del.className = 'icon-btn-sm'; del.title = 'Удалить'; del.textContent = '✕';
    del.onclick = (e) => { e.stopPropagation(); deleteChatById(c.id); };
    acts.append(ren, del);

    row.append(av, main, acts);
    row.onclick = () => { activeChatId = c.id; syncModeUI(); renderChatList(); renderStream(); updateInspector(); };
    row.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); row.click(); } };
    list.append(row);
  }
}

function syncModeUI() {
  document.querySelectorAll('.mode-btn').forEach((btn) => {
    const on = btn.dataset.mode === activeMode;
    btn.classList.toggle('active', on);
    btn.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  const isHum = activeMode === 'humanizer';
  $('bar-hum-controls').hidden = !isHum;
  $('bar-chat-controls').hidden = isHum;
  $('insp-humanizer').hidden = !isHum;
  $('insp-chat').hidden = isHum;
  $('btn-hum-check').hidden = !isHum;
  $('btn-chat-clear').hidden = isHum;
  $('speed-pill').hidden = isHum;
  const c = activeChat();
  if (c) $('thread-title').value = c.title || '';

  const mp = $('canvas-mode-pill');
  if (isHum) {
    mp.className = 'pill ok'; mp.textContent = '✦ 9 детекторов';
    $('composer-box').classList.remove('hub');
    $('composer-input').placeholder = t('phHum');
    $('btn-send').className = 'btn primary';
    $('btn-send').textContent = t('humBtn');
    $('profile-pill').textContent = appConfig.sync_profiles ? 'Sync' : 'Split';
  } else {
    mp.className = 'pill hub'; mp.textContent = '◈ Offline';
    $('composer-box').classList.add('hub');
    $('composer-input').placeholder = t('phChat');
    $('btn-send').className = 'btn tg-primary';
    $('btn-send').textContent = t('chatBtn');
    syncDeckFromChat();
  }
}

/* ---------- Models & Deck ---------- */
async function loadModels() {
  try {
    const res = await fetch('/api/models');
    const data = await res.json();
    installedModels = data.models || [];
    const sel = $('chat-model-select'); sel.textContent = '';
    for (const m of installedModels) {
      const opt = document.createElement('option');
      opt.value = m.name;
      opt.textContent = `${m.name} (${m.size_gb}G)`;
      sel.append(opt);
    }
    if (!installedModels.length) {
      const opt = document.createElement('option'); opt.value = data.default_chat_model || 'dolphin3:8b'; opt.textContent = 'Ollama модели не найдены'; sel.append(opt);
    }
    syncDeckFromChat();
  } catch (e) { addLog('WARN', 'Не удалось загрузить модели: ' + e.message); }
}

function updateUncensoredBadge(modelName) {
  const info = installedModels.find((m) => m.name === modelName);
  const show = info ? info.is_uncensored_hint : /dolphin|uncensored|abliterated/i.test(modelName || '');
  $('uncensored-badge').hidden = !show;
  $('deck-model-short').textContent = (modelName || 'dolphin3:8b').split(':')[0];
}

function syncDeckFromChat() {
  const c = activeChat();
  const s = (c && c.mode === 'chat' && c.settings) ? { ...defaultChatSettings(), ...c.settings } : defaultChatSettings();
  if ($('chat-model-select').options.length && [...$('chat-model-select').options].some((o) => o.value === s.model)) {
    $('chat-model-select').value = s.model;
  }
  updateUncensoredBadge(s.model);
  $('deck-system').value = s.system_prompt || '';
  [['deck-temp','val-temp',s.temperature,2],['deck-top-p','val-top-p',s.top_p,2],['deck-top-k','val-top-k',s.top_k,0],['deck-min-p','val-min-p',s.min_p,2],['deck-rep','val-rep',s.repeat_penalty,2]].forEach(([id, vid, val, dec]) => {
    const el = $(id); el.value = val; $(vid).textContent = Number(val).toFixed(dec); syncSlider(el);
  });
  $('deck-ctx').value = s.num_ctx; $('deck-pred').value = s.num_predict; $('deck-seed').value = s.seed; $('deck-keep').value = s.keep_alive || '5m';
}

function readDeckSettings() {
  return {
    model: $('chat-model-select').value || defaultChatSettings().model,
    system_prompt: $('deck-system').value,
    temperature: parseFloat($('deck-temp').value),
    top_p: parseFloat($('deck-top-p').value),
    top_k: parseInt($('deck-top-k').value, 10) || 40,
    min_p: parseFloat($('deck-min-p').value),
    repeat_penalty: parseFloat($('deck-rep').value),
    num_ctx: parseInt($('deck-ctx').value, 10) || 8192,
    num_predict: parseInt($('deck-pred').value, 10) || 2048,
    seed: parseInt($('deck-seed').value, 10) || 0,
    keep_alive: $('deck-keep').value.trim() || '5m',
  };
}

function writeDeckToActiveChat() {
  const c = activeChat();
  if (!c || c.mode !== 'chat') return;
  c.settings = readDeckSettings();
  updateUncensoredBadge(c.settings.model);
  persistChat(c);
}

/* ---------- 9-Detector Inspector ---------- */
function updateInspector(result = null) {
  if (activeMode !== 'humanizer') return;
  let res = result;
  if (!res) {
    const c = activeChat();
    if (c && c.messages) {
      for (let i = c.messages.length - 1; i >= 0; i--) {
        if (c.messages[i].role === 'result' && c.messages[i].data) { res = c.messages[i].data; break; }
      }
    }
  }
  const p = appConfig.chat || {};
  const defs = [
    ['desklib', 'Desklib DeBERTa', p.target_desklib_pct ?? 18],
    ['raid_mage', 'RAID+MAGE ModernBERT', p.target_raid_mage_pct ?? 15],
    ['superannotate', 'SuperAnnotate RAID', p.target_superannotate_pct ?? 25],
    ['mage', 'MAGE Longformer', p.target_mage_pct ?? 25],
    ['radar', 'RADAR-Vicuna-7B', p.target_radar_pct ?? 30],
    ['modernbert', 'ModernBERT-8K', p.target_modernbert_pct ?? 25],
    ['roberta', 'RoBERTa EN', p.target_roberta_pct ?? 25],
    ['fast_detectgpt', 'Fast-DetectGPT', p.target_fast_detectgpt_pct ?? 35],
    ['xlm', 'XLM-RoBERTa RU/UK', p.target_ai_pct_ru_uk ?? 10],
  ];
  const dets = (res && res.all_detectors) || {};
  const bars = $('detector-bars'); bars.textContent = '';

  for (const [key, label, thr] of defs) {
    const val = dets[key];
    const row = document.createElement('div'); row.className = 'det-row';
    const top = document.createElement('div'); top.className = 'det-top';
    const nm = document.createElement('span'); nm.className = 'det-name'; nm.textContent = label;
    const vl = document.createElement('span');
    let cls = 'na';
    if (val !== null && val !== undefined) {
      cls = val <= thr ? 'g' : (val >= 65 ? 'r' : 'y');
      vl.textContent = `${val}% (≤${thr}%)`;
    } else vl.textContent = '—';
    vl.className = 'det-val ' + cls;
    top.append(nm, vl);

    const bar = document.createElement('div'); bar.className = 'det-bar';
    const fill = document.createElement('div'); fill.className = 'det-fill ' + (cls === 'na' ? '' : cls);
    fill.style.width = (val !== null && val !== undefined ? Math.min(100, Math.max(2, val)) : 0) + '%';
    bar.append(fill); row.append(top, bar); bars.append(row);
  }

  const sents = (res && res.sentence_audit) || [];
  $('stat-green').textContent = sents.filter((s) => s.grade === 'green').length;
  $('stat-yellow').textContent = sents.filter((s) => s.grade === 'yellow').length;
  $('stat-red').textContent = sents.filter((s) => s.grade === 'red').length;

  const vp = $('insp-verdict-pill');
  if (!res) { vp.className = 'pill'; vp.textContent = 'Ожидание'; }
  else if (res.traffic_light === 'green') { vp.className = 'pill ok'; vp.textContent = 'ЗЕЛЁНЫЙ'; }
  else if (res.traffic_light === 'red') { vp.className = 'pill err'; vp.textContent = 'КРАСНЫЙ'; }
  else { vp.className = 'pill warn'; vp.textContent = 'ЖЁЛТЫЙ'; }

  const rep = (res && res.repair_instructions) || [];
  $('insp-repair-card').hidden = !rep.length;
  if (rep.length) $('insp-repair-text').textContent = rep.join('\n\n');
}

/* ---------- Stream Rendering ---------- */
function renderHero(container) {
  const hero = document.createElement('div'); hero.className = 'hero';
  const badge = document.createElement('div');
  const h1 = document.createElement('h1');
  const p = document.createElement('p');
  const grid = document.createElement('div'); grid.className = 'starter-grid';

  if (activeMode === 'humanizer') {
    badge.className = 'hero-badge hum'; badge.textContent = '✦ Verba · 9-Detector Humanizer';
    h1.textContent = 'Текст, который проходит как живой человек';
    p.textContent = 'Локальная обработка без облака и кредитов: 9 офлайн-детекторов, включая SuperAnnotate RAID, MAGE Longformer, RADAR-Vicuna-7B и Fast-DetectGPT (уровень ZeroGPT/GPTZero).';
    const samples = [
      ['Бизнес-текст EN', 'Small retail businesses rarely struggle because customers dislike their products. More often, they lose cash flow and management time to repetitive back-office tasks that consume nearly half the workweek.'],
      ['Эссе для колледжа EN', 'Recorded lectures sound convenient on paper, especially for students balancing part-time work. In reality, pausing every few minutes breaks focus and turns three hours of material into a distracted evening.'],
      ['Короткий русский текст', 'Набор правил ставится за 2 минуты и помогает проверять тексты локально без отправки данных в облако.'],
    ];
    for (const [title, text] of samples) {
      const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'starter-card';
      const st = document.createElement('strong'); st.textContent = title;
      const sp = document.createElement('span'); sp.textContent = text;
      btn.append(st, sp); btn.onclick = () => { $('composer-input').value = text; updateComposerMeta(); $('composer-input').focus(); };
      grid.append(btn);
    }
  } else {
    badge.className = 'hero-badge hub'; badge.textContent = '◈ Verba · Uncensored Local AI';
    h1.textContent = 'Локальный AI-чат в стиле Telegram macOS';
    p.textContent = 'Быстрый офлайн-чат с Ollama (dolphin3:8b по умолчанию), тонкой настройкой параметров и переносом любого ответа в Хьюманайзер в 1 клик.';
    const samples = [
      ['Разобрать задачу', 'Разложи по шагам, как ускорить локальный Python-сервер с PyTorch на Apple Silicon M4.'],
      ['Черновик EN', 'Write a concise 150-word professional note explaining why automating inventory updates saves retail managers 10 hours per week.'],
      ['Написать скрипт', 'Напиши аккуратный bash-скрипт для резервного копирования папки с проверкой свободного места на диске.'],
    ];
    for (const [title, text] of samples) {
      const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'starter-card hub';
      const st = document.createElement('strong'); st.textContent = title;
      const sp = document.createElement('span'); sp.textContent = text;
      btn.append(st, sp); btn.onclick = () => { $('composer-input').value = text; updateComposerMeta(); $('composer-input').focus(); };
      grid.append(btn);
    }
  }
  hero.append(badge, h1, p, grid);
  container.append(hero);
}

function renderHumanizerResultCard(msg, container) {
  const res = msg.data || {};
  const card = document.createElement('article'); card.className = 'msg-assistant';
  const light = res.traffic_light || (res.status === 'READY' ? 'green' : 'yellow');
  const verdict = document.createElement('div'); verdict.className = 'verdict-bar ' + light;
  const labels = {
    green: 'ЗЕЛЁНЫЙ · ГОТОВО (все активные детекторы пройдены)',
    yellow: 'ЖЁЛТЫЙ · ТРЕБУЕТ ДОРАБОТКИ',
    red: 'КРАСНЫЙ · ВЫСОКИЙ AI-СЛЕД',
  };
  const vLeft = document.createElement('span');
  vLeft.textContent = res.isCheckOnly ? `ПРОВЕРКА: ${light.toUpperCase()}` : (res.status === 'CANCELLED' ? 'ОТМЕНЕНО' : (labels[light] || res.status));
  const vRight = document.createElement('span'); vRight.className = 'tabular'; vRight.style.marginInlineStart = 'auto';
  vRight.textContent = res.isCheckOnly ? `AI: ${res.score_pct ?? 0}%` : `${res.ai_score_before ?? '?'}% → ${res.ai_score_after ?? '?'}% · ${res.passes_used ?? 0} прох.`;
  verdict.append(vLeft, vRight); card.append(verdict);

  const tabsRow = document.createElement('div'); tabsRow.className = 'card-tabs'; tabsRow.setAttribute('role', 'tablist');
  const panelOut = document.createElement('div');
  const panelSents = document.createElement('div'); panelSents.hidden = true;
  const panelDiff = document.createElement('div'); panelDiff.hidden = true;

  const outId = 'hum-out-' + (++copySeq);
  const paper = document.createElement('div'); paper.className = 'paper-out'; paper.id = outId; paper.textContent = res.text || msg.sourceText || '';
  panelOut.append(paper);

  const sents = res.sentence_audit || [];
  if (sents.length) {
    const wrap = document.createElement('div'); wrap.className = 'paper-out';
    const detail = document.createElement('div'); detail.className = 'sent-detail';
    detail.textContent = 'Нажмите на предложение для разбора оценок и причин.';
    sents.forEach((s) => {
      const chip = document.createElement('span'); chip.className = 'sent-chip ' + (s.grade || 'green'); chip.textContent = s.sentence;
      chip.onclick = () => {
        const why = (s.reasons && s.reasons.length) ? s.reasons.join(' · ') : 'Чисто — AI-паттернов не найдено';
        detail.textContent = `#${s.index} [${(s.grade || 'green').toUpperCase()} · ${s.ai_pct ?? 0}%]: ${why}`;
      };
      wrap.append(chip, document.createTextNode(' '));
    });
    panelSents.append(wrap, detail);
  } else {
    const note = document.createElement('div'); note.style.cssText = 'font-size:12.5px;color:var(--muted);padding:8px 0';
    note.textContent = 'Подсветка появится после полной проверки нейродетекторами.';
    panelSents.append(note);
  }

  if (!res.isCheckOnly && msg.sourceText) {
    const dgrid = document.createElement('div'); dgrid.className = 'diff-grid';
    const l = document.createElement('div'); const ll = document.createElement('div'); ll.className = 'diff-col-label'; ll.textContent = 'Исходник';
    const lp = document.createElement('div'); lp.className = 'paper-out'; lp.style.fontSize = '13px'; lp.textContent = msg.sourceText; l.append(ll, lp);
    const r = document.createElement('div'); const rl = document.createElement('div'); rl.className = 'diff-col-label'; rl.textContent = 'Результат';
    const rp = document.createElement('div'); rp.className = 'paper-out'; rp.style.fontSize = '13px'; rp.textContent = res.text || ''; r.append(rl, rp);
    dgrid.append(l, r); panelDiff.append(dgrid);
  }

  const tabDefs = [['Готовый текст', panelOut], [`Подсветка (${sents.length})`, panelSents]];
  if (!res.isCheckOnly && msg.sourceText) tabDefs.push(['До → После', panelDiff]);
  tabDefs.forEach(([title, panel], idx) => {
    const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'card-tab'; btn.setAttribute('role', 'tab');
    btn.setAttribute('aria-selected', idx === 0 ? 'true' : 'false'); btn.textContent = title;
    btn.onclick = () => {
      tabsRow.querySelectorAll('.card-tab').forEach((b) => b.setAttribute('aria-selected', 'false'));
      btn.setAttribute('aria-selected', 'true');
      tabDefs.forEach(([, p]) => { p.hidden = true; }); panel.hidden = false;
    };
    tabsRow.append(btn);
  });

  const actions = document.createElement('div'); actions.className = 'msg-actions';
  actions.append(makeCopyControl(outId, 'Копировать'));
  const rerun = document.createElement('button'); rerun.type = 'button'; rerun.className = 'btn sm'; rerun.textContent = '↻ Повторить';
  rerun.onclick = () => runHumanizer(msg.sourceText || res.text || '', false);
  actions.append(rerun);
  if (light !== 'green' && !res.isCheckOnly) {
    const fix = document.createElement('button'); fix.type = 'button'; fix.className = 'btn sm yellow'; fix.textContent = 'Исправить жёлтое';
    fix.onclick = () => runHumanizer(res.text || msg.sourceText || '', false);
    actions.append(fix);
  }
  const inspectBtn = document.createElement('button'); inspectBtn.type = 'button'; inspectBtn.className = 'btn sm'; inspectBtn.style.marginInlineStart = 'auto';
  inspectBtn.textContent = '9 детекторов →'; inspectBtn.onclick = () => updateInspector(res);
  actions.append(inspectBtn);

  card.append(tabsRow, panelOut, panelSents, panelDiff, actions);
  container.append(card);
}

function renderLocalChatMessage(msg, container, streaming = false) {
  if (msg.role === 'user') {
    const u = document.createElement('div'); u.className = 'msg-user'; u.textContent = msg.content || ''; container.append(u); return u;
  }
  const card = document.createElement('article'); card.className = 'msg-assistant';
  const head = document.createElement('div'); head.className = 'msg-head';
  const who = document.createElement('span'); who.className = 'msg-author'; who.textContent = '◈ ' + (msg.model || $('chat-model-select').value || 'dolphin3:8b');
  head.append(who);
  if (msg.tok_per_sec) {
    const sp = document.createElement('span'); sp.className = 'pill tabular'; sp.style.height = '20px';
    sp.textContent = `${msg.tok_per_sec} tok/s · ${msg.eval_count || 0} tok`; head.append(sp);
  }
  card.append(head);

  const bodyId = 'chat-msg-' + (++copySeq);
  const body = document.createElement('div'); body.className = 'md-body' + (streaming ? ' streaming-cursor' : ''); body.id = bodyId;
  renderMarkdownSafe(body, msg.content || ''); card.append(body);

  if (!streaming) {
    const actions = document.createElement('div'); actions.className = 'msg-actions';
    actions.append(makeCopyControl(bodyId, 'Копировать'));
    const bridge = document.createElement('button'); bridge.type = 'button'; bridge.className = 'btn sm bridge';
    bridge.textContent = '✦ Прогнать через Хьюманайзер'; bridge.onclick = () => sendToHumanizer(msg.content || '');
    const regen = document.createElement('button'); regen.type = 'button'; regen.className = 'btn sm';
    regen.textContent = '↻ Перегенерировать'; regen.onclick = () => regenerateLastLocalReply();
    actions.append(bridge, regen); card.append(actions);
  }
  container.append(card);
  return body;
}

function renderStream() {
  const inner = $('stream-inner'); inner.textContent = '';
  const c = activeChat();
  if (!c || !c.messages || !c.messages.length) { renderHero(inner); return; }
  for (const m of c.messages) {
    if (c.mode === 'humanizer') {
      if (m.role === 'user') { const u = document.createElement('div'); u.className = 'msg-user'; u.textContent = m.text || ''; inner.append(u); }
      else renderHumanizerResultCard(m, inner);
    } else renderLocalChatMessage(m, inner, false);
  }
  $('stream-wrap').scrollTop = $('stream-wrap').scrollHeight;
}

function sendToHumanizer(text) {
  if (!text || !text.trim()) return;
  const humChat = createNewChat('humanizer', true);
  humChat.title = text.trim().slice(0, 42);
  persistChat(humChat); showToast(t('bridgeSent')); runHumanizer(text.trim(), false);
}

/* ---------- Console ---------- */
function addLog(level, message) {
  const ts = new Date().toLocaleTimeString('ru-RU', { hour12: false });
  const lvl = (level || 'INFO').toUpperCase();
  consoleLogs.push({ ts, level: lvl, message: String(message) });
  if (consoleLogs.length > 600) consoleLogs.shift();
  if (lvl === 'ERROR' || lvl === 'WARNING' || lvl === 'WARN') {
    consoleErrCount++; $('console-err-badge').textContent = consoleErrCount; $('console-err-badge').hidden = false;
  }
  renderConsole();
}

function renderConsole() {
  const body = $('console-body'); const q = $('console-search').value.trim().toLowerCase(); body.textContent = '';
  for (const item of consoleLogs) {
    if (consoleFilter !== 'ALL') {
      const want = consoleFilter === 'WARN' ? ['WARN', 'WARNING'] : [consoleFilter];
      if (!want.includes(item.level)) continue;
    }
    if (q && !item.message.toLowerCase().includes(q)) continue;
    const row = document.createElement('div'); row.className = 'log-line';
    const ts = document.createElement('span'); ts.className = 'log-ts'; ts.textContent = item.ts;
    const lv = document.createElement('span'); lv.className = 'log-lvl ' + item.level; lv.textContent = item.level.slice(0, 4);
    const ms = document.createElement('span'); ms.className = 'log-msg'; ms.textContent = item.message;
    row.append(ts, lv, ms); body.append(row);
  }
  body.scrollTop = body.scrollHeight;
}

function setBusy(busy, msg = '') {
  isBusy = busy; $('btn-send').disabled = busy; $('btn-hum-check').disabled = busy;
  $('btn-stop').hidden = !busy; $('progress-strip').hidden = !busy;
  if (busy && msg) $('progress-text').textContent = msg;
}

async function cancelActiveJob() {
  try { await fetch('/api/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); } catch {}
  addLog('WARN', 'Запрошена отмена…');
}

async function readSseStream(resp, onEvent) {
  const reader = resp.body.getReader(); const dec = new TextDecoder('utf-8'); let buf = '';
  while (true) {
    const { done, value } = await reader.read(); if (done) break;
    buf += dec.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf('\n\n')) !== -1) {
      const block = buf.slice(0, idx); buf = buf.slice(idx + 2);
      if (!block.trim() || block.startsWith(':')) continue;
      let evName = 'message', dataStr = '';
      for (const line of block.split('\n')) {
        if (line.startsWith('event:')) evName = line.slice(6).trim();
        else if (line.startsWith('data:')) dataStr += line.slice(5).trim();
      }
      if (dataStr) { try { onEvent(evName, JSON.parse(dataStr)); } catch {} }
    }
  }
}

async function runHumanizer(rawText, checkOnly = false) {
  const text = (rawText || '').trim();
  if (!text || isBusy) return;
  let c = activeChat();
  if (!c || c.mode !== 'humanizer') c = createNewChat('humanizer', true);
  if (!c.messages.length) c.title = text.replace(/\s+/g, ' ').slice(0, 44);
  const lang = $('text-lang').value || 'auto';
  c.messages.push({ role: 'user', text });
  $('thread-title').value = c.title; renderChatList(); renderStream(); persistChat(c);
  setBusy(true, checkOnly ? 'Проверка 9 детекторами…' : 'Запуск волн хьюманизации…');
  $('progress-fill').style.width = '10%';
  try {
    if (checkOnly) {
      const res = await fetch('/api/check', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, language: lang, profile: 'chat' }) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Check failed');
      data.isCheckOnly = true; data.text = text;
      c.messages.push({ role: 'result', sourceText: text, data });
      persistChat(c); renderStream(); updateInspector(data);
    } else {
      const resp = await fetch('/api/polish-stream', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, language: lang, profile: 'chat' }) });
      if (!resp.ok) { const err = await resp.json().catch(() => ({ error: resp.statusText })); throw new Error(err.error || 'Stream failed'); }
      await readSseStream(resp, (ev, payload) => {
        if (ev === 'log') addLog(payload.level, payload.message);
        else if (ev === 'progress') {
          const pct = Math.min(98, Math.max(6, Math.round((payload.current / Math.max(1, payload.total)) * 100)));
          $('progress-fill').style.width = pct + '%'; $('progress-text').textContent = payload.message || 'Обработка…';
        } else if (ev === 'result') {
          $('progress-fill').style.width = '100%';
          c.messages.push({ role: 'result', sourceText: text, data: payload });
          persistChat(c); renderStream(); updateInspector(payload);
        } else if (ev === 'error') {
          addLog('ERROR', payload.error || 'Ошибка'); showToast('Ошибка: ' + (payload.error || 'unknown'));
        }
      });
    }
  } catch (e) { addLog('ERROR', e.message); showToast('Ошибка: ' + e.message); }
  finally { setBusy(false); }
}

async function sendLocalChat(rawText) {
  const text = (rawText || '').trim();
  if (!text || isBusy) return;
  let c = activeChat();
  if (!c || c.mode !== 'chat') c = createNewChat('chat', true);
  if (!c.messages.length) c.title = text.replace(/\s+/g, ' ').slice(0, 44);
  c.settings = readDeckSettings();
  c.messages.push({ role: 'user', content: text });
  $('thread-title').value = c.title; renderChatList(); renderStream(); persistChat(c);
  await streamLocalAssistantReply(c);
}

async function regenerateLastLocalReply() {
  const c = activeChat();
  if (!c || c.mode !== 'chat' || isBusy || !c.messages.length) return;
  if (c.messages[c.messages.length - 1].role === 'assistant') c.messages.pop();
  renderStream(); await streamLocalAssistantReply(c);
}

async function streamLocalAssistantReply(c) {
  const s = readDeckSettings(); c.settings = s;
  setBusy(true, `Генерация ${s.model}…`); $('progress-fill').style.width = '30%';
  const inner = $('stream-inner');
  const draftMsg = { role: 'assistant', content: '', model: s.model };
  const liveBody = renderLocalChatMessage(draftMsg, inner, true);
  $('stream-wrap').scrollTop = $('stream-wrap').scrollHeight;
  try {
    const resp = await fetch('/api/chat-stream', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        model: s.model, system_prompt: s.system_prompt, keep_alive: s.keep_alive,
        messages: c.messages.map((m) => ({ role: m.role, content: m.content })),
        options: { temperature: s.temperature, top_p: s.top_p, top_k: s.top_k, min_p: s.min_p, repeat_penalty: s.repeat_penalty, num_ctx: s.num_ctx, num_predict: s.num_predict, seed: s.seed },
      }),
    });
    if (!resp.ok) { const err = await resp.json().catch(() => ({ error: resp.statusText })); throw new Error(err.error || 'Chat failed'); }
    await readSseStream(resp, (ev, data) => {
      if (ev === 'token') { draftMsg.content += data.delta || ''; renderMarkdownSafe(liveBody, draftMsg.content); $('stream-wrap').scrollTop = $('stream-wrap').scrollHeight; }
      else if (ev === 'log') addLog(data.level, data.message);
      else if (ev === 'done') { draftMsg.tok_per_sec = data.tok_per_sec; draftMsg.eval_count = data.eval_count; if (data.tok_per_sec) { $('speed-pill').textContent = `${data.tok_per_sec} tok/s`; $('speed-pill').hidden = false; } }
      else if (ev === 'error') { addLog('ERROR', data.error || 'Chat error'); showToast('Ошибка: ' + (data.error || 'unknown')); }
    });
    if (draftMsg.content.trim()) { c.messages.push(draftMsg); persistChat(c); }
    renderStream(); renderChatList();
  } catch (e) { addLog('ERROR', e.message); showToast('Ошибка: ' + e.message); renderStream(); }
  finally { setBusy(false); }
}

/* ---------- Config & Settings Dialog ---------- */
function switchSettingsPane(paneName) {
  document.querySelectorAll('.dlg-tab').forEach((x) => x.setAttribute('aria-selected', x.dataset.pane === paneName ? 'true' : 'false'));
  document.querySelectorAll('[data-pane-body]').forEach((pane) => { pane.hidden = pane.dataset.paneBody !== paneName; });
}

async function loadConfig() {
  try {
    const res = await fetch('/api/config');
    appConfig = await res.json();
    applyTheme(appConfig.theme || 'system');
    applyUiLang();
    $('sync-status-text').textContent = appConfig.sync_profiles ? 'Sync' : 'Split';
    populateSettingsDialog(); syncDeckFromChat(); updateInspector();
  } catch {}
}

function populateProfileFields(profName) {
  editingProfile = profName;
  const p = appConfig[profName] || {};
  $('editing-prof-label').textContent = profName === 'chat' ? 'Чат' : 'AI (MCP)';
  $('tab-prof-chat').classList.toggle('tg-primary', profName === 'chat');
  $('tab-prof-mcp').classList.toggle('tg-primary', profName === 'mcp');
  $('cfg-strict-gate').checked = !!p.strict_paraphrase_gate;
  $('cfg-auto-repair').checked = !!p.auto_repair_yellow;
  $('cfg-hip-rounds').value = p.hip_rounds ?? 5;
  $('cfg-hip-wave').value = p.hip_wave_size ?? 2;
  $('cfg-hip-max-waves').value = p.hip_max_waves ?? 6;
  $('cfg-repair-rounds').value = p.max_repair_rounds ?? 2;
  $('cfg-t-desk').value = p.target_desklib_pct ?? 18;
  $('cfg-t-rm').value = p.target_raid_mage_pct ?? 15;
  $('cfg-t-sa').value = p.target_superannotate_pct ?? 25;
  $('cfg-t-mage').value = p.target_mage_pct ?? 25;
  $('cfg-t-radar').value = p.target_radar_pct ?? 30;
  $('cfg-t-mb').value = p.target_modernbert_pct ?? 25;
  $('cfg-t-rob').value = p.target_roberta_pct ?? 25;
  $('cfg-t-fdg').value = p.target_fast_detectgpt_pct ?? 35;
  $('cfg-t-ru').value = p.target_ai_pct_ru_uk ?? 10;
  $('cfg-cv').value = p.target_cv ?? 0.35;
  $('cfg-max-w').value = p.max_sentence_words ?? 36;
  $('cfg-ollama-url').value = p.ollama_base_url || 'http://127.0.0.1:11434';
}

function collectProfileFields() {
  return {
    strict_paraphrase_gate: $('cfg-strict-gate').checked,
    auto_repair_yellow: $('cfg-auto-repair').checked,
    hip_rounds: parseInt($('cfg-hip-rounds').value, 10) || 5,
    hip_wave_size: parseInt($('cfg-hip-wave').value, 10) || 2,
    hip_max_waves: parseInt($('cfg-hip-max-waves').value, 10) || 6,
    max_repair_rounds: parseInt($('cfg-repair-rounds').value, 10) || 2,
    target_desklib_pct: parseInt($('cfg-t-desk').value, 10) || 18,
    target_raid_mage_pct: parseInt($('cfg-t-rm').value, 10) || 15,
    target_superannotate_pct: parseInt($('cfg-t-sa').value, 10) || 25,
    target_mage_pct: parseInt($('cfg-t-mage').value, 10) || 25,
    target_radar_pct: parseInt($('cfg-t-radar').value, 10) || 30,
    target_modernbert_pct: parseInt($('cfg-t-mb').value, 10) || 25,
    target_roberta_pct: parseInt($('cfg-t-rob').value, 10) || 25,
    target_fast_detectgpt_pct: parseInt($('cfg-t-fdg').value, 10) || 35,
    target_ai_pct_ru_uk: parseInt($('cfg-t-ru').value, 10) || 10,
    target_cv: parseFloat($('cfg-cv').value) || 0.35,
    max_sentence_words: parseInt($('cfg-max-w').value, 10) || 36,
    ollama_base_url: $('cfg-ollama-url').value.trim() || 'http://127.0.0.1:11434',
  };
}

function populateSettingsDialog() {
  $('cfg-sync').checked = !!appConfig.sync_profiles;
  $('cfg-auto-update').checked = appConfig.auto_update !== false;
  $('profile-bar').hidden = !!appConfig.sync_profiles;
  $('cfg-theme').value = appConfig.theme || 'system';
  $('cfg-ui-lang').value = appConfig.ui_language || 'ru';
  populateProfileFields(editingProfile);
  const h = appConfig.chat_hub || {};
  $('cfg-hub-model').value = h.default_model || 'dolphin3:8b';
  $('cfg-hub-keep').value = h.keep_alive || '5m';
  $('cfg-hub-temp').value = h.temperature ?? 0.8;
  $('cfg-hub-top-p').value = h.top_p ?? 0.92;
  $('cfg-hub-top-k').value = h.top_k ?? 40;
  $('cfg-hub-min-p').value = h.min_p ?? 0.05;
  $('cfg-hub-rep').value = h.repeat_penalty ?? 1.08;
  $('cfg-hub-ctx').value = h.num_ctx ?? 8192;
  $('cfg-hub-pred').value = h.num_predict ?? 2048;
  $('cfg-hub-seed').value = h.seed ?? 0;
  $('cfg-hub-system').value = h.system_prompt || '';
}

async function saveSettings() {
  appConfig[editingProfile] = collectProfileFields();
  const payload = {
    sync_profiles: $('cfg-sync').checked,
    auto_update: $('cfg-auto-update').checked,
    source_profile: editingProfile,
    theme: $('cfg-theme').value,
    ui_language: $('cfg-ui-lang').value,
    chat: appConfig.chat, mcp: appConfig.mcp,
    chat_hub: {
      default_model: $('cfg-hub-model').value.trim() || 'dolphin3:8b',
      keep_alive: $('cfg-hub-keep').value.trim() || '5m',
      temperature: parseFloat($('cfg-hub-temp').value),
      top_p: parseFloat($('cfg-hub-top-p').value),
      top_k: parseInt($('cfg-hub-top-k').value, 10) || 40,
      min_p: parseFloat($('cfg-hub-min-p').value),
      repeat_penalty: parseFloat($('cfg-hub-rep').value),
      num_ctx: parseInt($('cfg-hub-ctx').value, 10) || 8192,
      num_predict: parseInt($('cfg-hub-pred').value, 10) || 2048,
      seed: parseInt($('cfg-hub-seed').value, 10) || 0,
      system_prompt: $('cfg-hub-system').value,
    },
  };
  const res = await fetch('/api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  appConfig = await res.json();
  applyTheme(appConfig.theme); applyUiLang();
  $('sync-status-text').textContent = appConfig.sync_profiles ? 'Sync' : 'Split';
  updateInspector(); $('settings-dialog').close(); showToast(t('saved'));
}

async function refreshHealth() {
  try {
    const res = await fetch('/api/health'); const data = await res.json();
    $('ollama-dot').className = 'status-dot ' + (data.ok ? 'ok' : 'err');
    $('ollama-status-text').textContent = data.ok ? 'Ollama OK' : 'Offline';
  } catch { $('ollama-dot').className = 'status-dot err'; $('ollama-status-text').textContent = 'Offline'; }
}

function updateComposerMeta() {
  const val = $('composer-input').value;
  const words = val.trim() ? val.trim().split(/\s+/).length : 0;
  $('composer-meta').textContent = `${words} слов · ${val.length} симв.`;
  const el = $('composer-input'); el.style.height = 'auto'; el.style.height = Math.min(220, Math.max(44, el.scrollHeight)) + 'px';
}

/* ---------- Events ---------- */
document.querySelectorAll('.mode-btn').forEach((btn) => {
  btn.onclick = () => {
    activeMode = btn.dataset.mode;
    const match = chats.find((c) => c.mode === activeMode);
    if (match) activeChatId = match.id;
    else { createNewChat(activeMode, false); activeChatId = chats[0].id; }
    syncModeUI(); renderChatList(); renderStream(); updateInspector();
  };
});
$('btn-new-chat').onclick = () => createNewChat(activeMode, true);
$('chat-search').oninput = renderChatList;
$('thread-title').onchange = () => { const c = activeChat(); if (!c) return; c.title = $('thread-title').value.trim().slice(0, 120) || c.title; persistChat(c); renderChatList(); };
$('btn-toggle-left').onclick = () => $('app-shell').classList.toggle('left-collapsed');
$('btn-toggle-right').onclick = () => { if (window.innerWidth <= 1120) $('app-shell').classList.toggle('right-open'); else $('app-shell').classList.toggle('right-collapsed'); };
$('btn-toggle-console').onclick = () => { const d = $('console-drawer'); d.hidden = !d.hidden; if (!d.hidden) { consoleErrCount = 0; $('console-err-badge').hidden = true; renderConsole(); } };
document.querySelectorAll('.console-filter[data-lvl]').forEach((b) => { b.onclick = () => { consoleFilter = b.dataset.lvl; document.querySelectorAll('.console-filter[data-lvl]').forEach((x) => x.classList.toggle('active', x === b)); renderConsole(); }; });
$('console-search').oninput = renderConsole;
$('btn-console-clear').onclick = () => { consoleLogs = []; consoleErrCount = 0; $('console-err-badge').hidden = true; renderConsole(); };
$('btn-console-copy').onclick = () => navigator.clipboard?.writeText(consoleLogs.map((l) => `${l.ts} [${l.level}] ${l.message}`).join('\n')).then(() => showToast(t('copied'))).catch(() => {});

$('composer-input').oninput = updateComposerMeta;
$('composer-input').onkeydown = (e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); $('btn-send').click(); } };
$('btn-send').onclick = () => { const v = $('composer-input').value; if (!v.trim()) return; $('composer-input').value = ''; updateComposerMeta(); if (activeMode === 'humanizer') runHumanizer(v, false); else sendLocalChat(v); };
$('btn-hum-check').onclick = () => { const v = $('composer-input').value; if (v.trim()) runHumanizer(v, true); };
$('btn-chat-clear').onclick = () => { const c = activeChat(); if (!c || c.mode !== 'chat') return; c.messages = []; persistChat(c); renderStream(); };
$('btn-stop').onclick = cancelActiveJob; $('btn-cancel-strip').onclick = cancelActiveJob;
$('btn-copy-repair').onclick = () => navigator.clipboard?.writeText($('insp-repair-text').textContent).then(() => showToast(t('copied'))).catch(() => {});

['chat-model-select', 'deck-system', 'deck-ctx', 'deck-pred', 'deck-seed', 'deck-keep'].forEach((id) => $(id).addEventListener('change', writeDeckToActiveChat));
[['deck-temp','val-temp',2],['deck-top-p','val-top-p',2],['deck-top-k','val-top-k',0],['deck-min-p','val-min-p',2],['deck-rep','val-rep',2]].forEach(([id, vid, dec]) => {
  $(id).addEventListener('input', () => { const el = $(id); $(vid).textContent = Number(el.value).toFixed(dec); syncSlider(el); writeDeckToActiveChat(); });
});
document.querySelectorAll('.preset-btn').forEach((b) => {
  b.onclick = () => {
    const pr = PRESETS[b.dataset.preset]; if (!pr) return;
    document.querySelectorAll('.preset-btn').forEach((x) => x.classList.toggle('active', x === b));
    $('deck-system').value = pr.system_prompt; $('deck-temp').value = pr.temperature; $('deck-top-p').value = pr.top_p;
    $('deck-top-k').value = pr.top_k; $('deck-min-p').value = pr.min_p; $('deck-rep').value = pr.repeat_penalty;
    writeDeckToActiveChat(); syncDeckFromChat();
  };
});
$('btn-deck-save').onclick = async () => {
  const s = readDeckSettings();
  const res = await fetch('/api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ chat_hub: { ...s, default_model: s.model } }) });
  appConfig = await res.json(); showToast(t('saved'));
};
$('btn-deck-reset').onclick = () => { const c = activeChat(); if (c && c.mode === 'chat') { c.settings = defaultChatSettings(); persistChat(c); } syncDeckFromChat(); };

const settingsDlg = $('settings-dialog');
document.querySelectorAll('.dlg-tab').forEach((tab) => { tab.onclick = () => switchSettingsPane(tab.dataset.pane); });
$('btn-open-settings').onclick = async () => { await loadConfig(); if (!settingsDlg.open) settingsDlg.showModal(); };
$('btn-cfg-close').onclick = () => settingsDlg.close();
$('cfg-sync').onchange = () => { $('profile-bar').hidden = $('cfg-sync').checked; };
$('tab-prof-chat').onclick = () => { appConfig[editingProfile] = collectProfileFields(); populateProfileFields('chat'); };
$('tab-prof-mcp').onclick = () => { appConfig[editingProfile] = collectProfileFields(); populateProfileFields('mcp'); };
$('btn-copy-chat-to-mcp').onclick = async () => { const r = await fetch('/api/config/copy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ from: 'chat', to: 'mcp' }) }); appConfig = await r.json(); populateProfileFields(editingProfile); showToast('Чат → MCP'); };
$('btn-copy-mcp-to-chat').onclick = async () => { const r = await fetch('/api/config/copy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ from: 'mcp', to: 'chat' }) }); appConfig = await r.json(); populateProfileFields(editingProfile); showToast('MCP → Чат'); };
$('btn-cfg-save').onclick = saveSettings;
$('btn-cfg-reset').onclick = async () => { const r = await fetch('/api/config/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ profile: 'all' }) }); appConfig = await r.json(); populateSettingsDialog(); applyTheme(appConfig.theme); applyUiLang(); showToast(t('resetDone')); };

$('btn-update-quick').onclick = async () => { await loadConfig(); switchSettingsPane('upd'); if (!settingsDlg.open) settingsDlg.showModal(); checkGithubUpdates(false); };
$('btn-upd-check').onclick = () => checkGithubUpdates(false);
$('btn-upd-apply').onclick = applyGithubUpdate;
$('btn-upd-restart').onclick = restartVerba;
$('btn-banner-dismiss').onclick = () => { $('update-banner').hidden = true; };

$('btn-theme-cycle').onclick = async () => {
  const order = ['system', 'dark', 'light'];
  const next = order[(order.indexOf(appConfig.theme || 'system') + 1) % order.length];
  appConfig.theme = next; applyTheme(next);
  await fetch('/api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ theme: next }) });
};
$('ui-lang-select').onchange = async () => {
  appConfig.ui_language = $('ui-lang-select').value; applyUiLang();
  await fetch('/api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ui_language: appConfig.ui_language }) });
};
$('btn-check-status').onclick = async () => {
  if (isBusy) return; $('console-drawer').hidden = false; addLog('INFO', 'Проверка Ollama и всех 9 офлайн-детекторов…');
  try {
    const res = await fetch('/api/status', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    const data = await res.json();
    (data.status_text || data.error || '').split('\n').forEach((ln) => { if (ln.trim()) addLog('INFO', ln); });
    showToast('Проверка 9/9 завершена');
  } catch (e) { addLog('ERROR', e.message); }
};

document.addEventListener('keydown', (e) => { if ((e.metaKey || e.ctrlKey) && e.key === ',') { e.preventDefault(); $('btn-open-settings').click(); } });
window.addEventListener('storage', (e) => { if (e.key === 'color-scheme') applyTheme(e.newValue || 'system'); });

/* ---------- Boot ---------- */
(async function boot() {
  await loadConfig();
  await refreshHealth();
  await loadModels();
  try { const res = await fetch('/api/chats'); chats = (await res.json()).chats || []; } catch {}
  const firstHum = chats.find((c) => c.mode === 'humanizer');
  if (firstHum) activeChatId = firstHum.id;
  else { createNewChat('humanizer', false); activeChatId = chats[0].id; }
  syncModeUI(); renderChatList(); renderStream(); updateInspector();
  // Async non-blocking GitHub update check on startup
  setTimeout(() => checkGithubUpdates(true), 600);
  setInterval(refreshHealth, 15000);
})();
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


def _list_ollama_models() -> dict[str, Any]:
    cfg = app_config.load_config()
    url = app_config.get_profile("chat").get("ollama_base_url", server.OLLAMA_BASE_URL)
    default_chat_model = cfg.get("chat_hub", {}).get("default_model", "dolphin3:8b")
    models: list[dict[str, Any]] = []
    try:
        req = urllib.request.Request(f"{url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        for entry in payload.get("models", []):
            name = str(entry.get("name", "")).strip()
            if not name:
                continue
            details = entry.get("details") or {}
            low = name.lower()
            size_gb = round(float(entry.get("size", 0)) / (1024 ** 3), 1)
            is_unc = any(h in low for h in _UNCENSORED_HINTS)
            role = (
                "EN Humanizer" if "hip-llama3" in low
                else ("RU/UK Humanizer" if "raiw" in low else ("Uncensored Chat" if is_unc else "General Chat"))
            )
            models.append(
                {
                    "name": name,
                    "size_gb": size_gb,
                    "family": details.get("family", ""),
                    "parameter_size": details.get("parameter_size", ""),
                    "quantization": details.get("quantization_level", ""),
                    "is_uncensored_hint": is_unc,
                    "role_hint": role,
                }
            )
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        models = []

    models.sort(
        key=lambda m: (0 if m["name"] == default_chat_model else (1 if m["is_uncensored_hint"] else 2), m["name"])
    )
    return {"models": models, "default_chat_model": default_chat_model}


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
            return None, (HTTPStatus.REQUEST_ENTITY_TOO_LARGE, f"Text exceeds {MAX_TEXT_CHARS:,} characters limit.")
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
                {"ok": _check_ollama_health(), "ollama_url": app_config.get_profile("chat").get("ollama_base_url", server.OLLAMA_BASE_URL)},
            )
            return
        if self.path == "/api/models":
            self._send_json(HTTPStatus.OK, _list_ollama_models())
            return
        if self.path == "/api/config":
            self._send_json(HTTPStatus.OK, app_config.load_config())
            return
        if self.path == "/api/chats":
            self._send_json(HTTPStatus.OK, {"chats": app_config.load_chats()})
            return
        if self.path == "/api/update/check":
            self._send_json(HTTPStatus.OK, updater.check_for_updates())
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    def do_POST(self) -> None:  # noqa: N802
        global _active_cancel_event

        if self.path == "/api/config":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}); return
            assert body is not None
            self._send_json(HTTPStatus.OK, app_config.save_config(body)); return

        if self.path == "/api/config/copy":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}); return
            assert body is not None
            src = "mcp" if body.get("from") == "mcp" else "chat"
            dst = "chat" if body.get("to") == "chat" else "mcp"
            self._send_json(HTTPStatus.OK, app_config.copy_profile(src, dst)); return  # type: ignore[arg-type]

        if self.path == "/api/config/reset":
            body, _ = self._read_json_body()
            prof = (body or {}).get("profile", "all")
            if prof not in ("all", "chat", "mcp"):
                prof = "all"
            self._send_json(HTTPStatus.OK, app_config.reset_config(prof)); return  # type: ignore[arg-type]

        if self.path == "/api/chats/save":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}); return
            assert body is not None
            try:
                self._send_json(HTTPStatus.OK, {"chat": app_config.upsert_chat(body)})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if self.path == "/api/chats/delete":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}); return
            assert body is not None
            self._send_json(HTTPStatus.OK, {"deleted": app_config.delete_chat(str(body.get("id", "")))}); return

        if self.path == "/api/chats/restore":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}); return
            assert body is not None
            try:
                self._send_json(HTTPStatus.OK, {"chat": app_config.upsert_chat(body)})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if self.path == "/api/update/apply":
            if not _job_lock.acquire(blocking=False):
                self._send_json(HTTPStatus.CONFLICT, {"ok": False, "error": "Another job is running."}); return
            try:
                self._send_json(HTTPStatus.OK, updater.apply_update())
            finally:
                _job_lock.release()
            return

        if self.path == "/api/update/restart":
            self._send_json(HTTPStatus.OK, {"restarting": True})
            threading.Timer(0.4, lambda: os.execv(sys.executable, [sys.executable, *sys.argv])).start()
            return

        if self.path == "/api/cancel":
            with _cancel_lock:
                ev = _active_cancel_event
                if ev is not None:
                    ev.set()
                    self._send_json(HTTPStatus.OK, {"cancelled": True}); return
            self._send_json(HTTPStatus.OK, {"cancelled": False}); return

        if self.path == "/api/status":
            if not _job_lock.acquire(blocking=False):
                self._send_json(HTTPStatus.CONFLICT, {"error": "Another job is already running."}); return
            try:
                self._send_json(HTTPStatus.OK, {"status_text": server.check_humanizer_status()})
            finally:
                _job_lock.release()
            return

        if self.path == "/api/check":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}); return
            assert body is not None
            validated = self._validate_text_request(body)
            if validated[0] is None:
                code, msg = validated[1]  # type: ignore[misc]
                self._send_json(code, {"error": msg}); return
            text, lang_req, prof_name = validated  # type: ignore[misc]
            if not _job_lock.acquire(blocking=False):
                self._send_json(HTTPStatus.CONFLICT, {"error": "Another job is already running."}); return
            try:
                cfg = app_config.get_profile(prof_name)  # type: ignore[arg-type]
                cleaned = server._clean_invisible(text).strip()
                lang = server._normalize_language(lang_req, cleaned)
                res = server._analyze_ai_score(cleaned, lang)
                res["language"] = lang
                sent_audit = server._build_sentence_audit(cleaned, lang, res, cfg, score_loaded_neural=True)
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

        if self.path == "/api/chat-stream":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}); return
            assert body is not None
            raw_msgs = body.get("messages")
            if not isinstance(raw_msgs, list) or not raw_msgs:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "messages list cannot be empty."}); return
            if not _job_lock.acquire(blocking=False):
                self._send_json(HTTPStatus.CONFLICT, {"error": "Another job is already running."}); return

            cancel_ev = threading.Event()
            with _cancel_lock:
                _active_cancel_event = cancel_ev

            cfg = app_config.load_config()
            hub_defaults = cfg.get("chat_hub", app_config.DEFAULT_CHAT_HUB)
            ollama_url = app_config.get_profile("chat").get("ollama_base_url", server.OLLAMA_BASE_URL)
            model = str(body.get("model") or hub_defaults.get("default_model", "dolphin3:8b")).strip()
            system_prompt = str(body.get("system_prompt") if body.get("system_prompt") is not None else hub_defaults.get("system_prompt", "")).strip()
            keep_alive = str(body.get("keep_alive") or hub_defaults.get("keep_alive", "5m")).strip()

            raw_opts = body.get("options") if isinstance(body.get("options"), dict) else {}
            opts: dict[str, Any] = {
                "temperature": float(raw_opts.get("temperature", hub_defaults.get("temperature", 0.8))),
                "top_p": float(raw_opts.get("top_p", hub_defaults.get("top_p", 0.92))),
                "top_k": int(raw_opts.get("top_k", hub_defaults.get("top_k", 40))),
                "min_p": float(raw_opts.get("min_p", hub_defaults.get("min_p", 0.05))),
                "repeat_penalty": float(raw_opts.get("repeat_penalty", hub_defaults.get("repeat_penalty", 1.08))),
                "num_ctx": int(raw_opts.get("num_ctx", hub_defaults.get("num_ctx", 8192))),
                "num_predict": int(raw_opts.get("num_predict", hub_defaults.get("num_predict", 2048))),
            }
            seed_val = int(raw_opts.get("seed", 0) or 0)
            if seed_val > 0:
                opts["seed"] = seed_val

            msgs: list[dict[str, str]] = []
            if system_prompt:
                msgs.append({"role": "system", "content": system_prompt})
            for item in raw_msgs[-60:]:
                if isinstance(item, dict) and item.get("role") in ("user", "assistant", "system"):
                    msgs.append({"role": str(item["role"]), "content": str(item.get("content", ""))})

            events: queue.Queue[tuple[str, dict] | None] = queue.Queue()

            def chat_worker() -> None:
                global _active_cancel_event
                try:
                    server._release_neural_detectors()
                    events.put(("log", {"level": "INFO", "message": f"Chat stream: {model} (temp={opts['temperature']}, ctx={opts['num_ctx']})"}))
                    req_payload = {"model": model, "messages": msgs, "stream": True, "think": False, "keep_alive": keep_alive, "options": opts}
                    eval_count = 0
                    eval_dur_ns = 0
                    prompt_eval = 0
                    with httpx.Client(timeout=httpx.Timeout(connect=10.0, read=300.0, write=15.0, pool=10.0)) as client:
                        with client.stream("POST", f"{ollama_url}/api/chat", json=req_payload) as resp:
                            resp.raise_for_status()
                            for line in resp.iter_lines():
                                if cancel_ev.is_set():
                                    events.put(("log", {"level": "WARN", "message": "Chat stream cancelled."}))
                                    break
                                if not line or not line.strip():
                                    continue
                                chunk = json.loads(line)
                                if chunk.get("error"):
                                    events.put(("error", {"error": str(chunk["error"])})); break
                                delta = (chunk.get("message") or {}).get("content", "")
                                if delta:
                                    events.put(("token", {"delta": delta}))
                                if chunk.get("done"):
                                    eval_count = int(chunk.get("eval_count") or 0)
                                    eval_dur_ns = int(chunk.get("eval_duration") or 0)
                                    prompt_eval = int(chunk.get("prompt_eval_count") or 0)
                                    break
                    tok_per_sec = round(eval_count / (eval_dur_ns / 1e9), 1) if eval_dur_ns > 0 and eval_count > 0 else 0.0
                    events.put(("done", {"model": model, "eval_count": eval_count, "eval_duration_ms": round(eval_dur_ns / 1e6, 1), "prompt_eval_count": prompt_eval, "tok_per_sec": tok_per_sec}))
                except Exception as exc:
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
            threading.Thread(target=chat_worker, daemon=True).start()
            try:
                while True:
                    try:
                        item = events.get(timeout=10.0)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n"); self.wfile.flush(); continue
                    if item is None:
                        break
                    ev_name, payload = item
                    self.wfile.write(_format_sse(ev_name, payload)); self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                cancel_ev.set(); return
            return

        if self.path == "/api/polish-stream":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}); return
            assert body is not None
            validated = self._validate_text_request(body)
            if validated[0] is None:
                code, msg = validated[1]  # type: ignore[misc]
                self._send_json(code, {"error": msg}); return
            text, lang_req, prof_name = validated  # type: ignore[misc]
            if not _job_lock.acquire(blocking=False):
                self._send_json(HTTPStatus.CONFLICT, {"error": "Another job is already running."}); return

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
                            text, language=lang_req, mode="max", progress_cb=progress_cb,
                            profile=prof_name, cancel_event=cancel_ev,  # type: ignore[arg-type]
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
            threading.Thread(target=worker, daemon=True).start()
            try:
                while True:
                    try:
                        item = events.get(timeout=10.0)
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n"); self.wfile.flush(); continue
                    if item is None:
                        break
                    ev_name, payload = item
                    self.wfile.write(_format_sse(ev_name, payload)); self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                cancel_ev.set(); return
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})


def create_server(host: str = "127.0.0.1", port: int = 7860) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), StyleEditorHandler)
    httpd.daemon_threads = True
    return httpd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verba (style-editor) — Local AI Hub & 9-Detector Humanizer.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=7860, help="Bind port (default: 7860)")
    parser.add_argument("--open", action="store_true", help="Open browser automatically")
    args = parser.parse_args(argv)

    httpd = create_server(args.host, args.port)
    url = f"http://{args.host}:{httpd.server_address[1]}"
    print(f"Verba v{updater.get_local_version()} running at {url} (100% local, Ctrl+C to stop)", flush=True)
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
