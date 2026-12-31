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
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 128 128'%3E%3Crect width='128' height='128' rx='30' fill='%23171716'/%3E%3Cpath fill='%23fff' d='M31 39.5c0-3.2 2.6-5.5 5.8-5.5h8.2c2.5 0 4.8 1.6 5.6 4l13.4 39.6L77.4 38c.8-2.4 3.1-4 5.6-4h8.2c3.2 0 5.8 2.3 5.8 5.5 0 .9-.2 1.8-.5 2.7l-24.2 54.4c-1.1 2.5-3.6 4.1-6.3 4.1h-4c-2.7 0-5.2-1.6-6.3-4.1L31.5 42.2c-.3-.9-.5-1.8-.5-2.7Z'/%3E%3C/svg%3E">
<script>
try {
  var _savedScheme = localStorage.getItem("color-scheme");
  if (_savedScheme === "light" || _savedScheme === "dark") {
    document.querySelector('meta[name="color-scheme"]').content = _savedScheme;
  }
} catch (e) {}
</script>
<meta name="generator" content="style-editor">
<title>Verba</title>
<style>
  /* Verba design system: neutral surfaces, ink controls, colour only for scores. */
  :root {
    color-scheme: light dark;
    --bg: light-dark(#ffffff, #141414);
    --rail-bg: light-dark(#f7f7f6, #1a1a1a);
    --surface: light-dark(#ffffff, #1c1c1c);
    --surface-2: light-dark(#f3f3f2, #242424);
    --surface-3: light-dark(#e9e9e7, #303030);
    --hover: light-dark(rgba(23, 23, 22, 0.05), rgba(255, 255, 255, 0.06));
    --border: light-dark(#e7e7e5, #2b2b2b);
    --border-strong: light-dark(#d3d3d0, #414141);
    --text: light-dark(#171716, #f1f1ef);
    --text-soft: light-dark(#3f3f3d, #cfcfcc);
    --muted: light-dark(#696966, #9c9c98);
    --ink: light-dark(#171716, #f1f1ef);
    --ink-hover: light-dark(#363634, #d6d6d3);
    --on-ink: light-dark(#ffffff, #141414);
    --good: light-dark(#1a7f4e, #4cc38a);
    --good-bg: light-dark(#e6f4ec, rgba(76, 195, 138, 0.15));
    --warn: light-dark(#946000, #e3b04b);
    --warn-bg: light-dark(#fbf0d6, rgba(227, 176, 75, 0.16));
    --bad: light-dark(#bf311f, #f0806f);
    --bad-bg: light-dark(#fce9e6, rgba(240, 128, 111, 0.16));
    --shadow-1: 0 1px 2px light-dark(rgba(0,0,0,0.04), rgba(0,0,0,0.3)), 0 8px 24px light-dark(rgba(0,0,0,0.05), rgba(0,0,0,0.25));
    --shadow-2: 0 24px 70px light-dark(rgba(0,0,0,0.2), rgba(0,0,0,0.65));
    --r-s: 8px; --r-m: 12px; --r-l: 18px;
    --sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI Variable", "Segoe UI", Inter, Roboto, sans-serif;
    --mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace;
    --col: 760px;
    /* Motion: one curve, three speeds */
    --ease: cubic-bezier(0.22, 1, 0.36, 1); --fast: 0.15s; --mid: 0.28s; --slow: 0.55s;
    interpolate-size: allow-keywords;
  }
  :root:has(> head > meta[name="color-scheme"][content="dark"]) { color-scheme: dark; }
  :root:has(> head > meta[name="color-scheme"][content="light"]) { color-scheme: light; }
  *, *::before, *::after { box-sizing: border-box; }
  [hidden] { display: none !important; }
  html, body { height: 100%; margin: 0; }
  body { background: var(--bg); color: var(--text); font: 14px/1.5 var(--sans); -webkit-font-smoothing: antialiased; overflow: hidden; }
  h1, h2, h3, h4, p { margin: 0; }
  button, input, select, textarea { font: inherit; color: inherit; }
  button { cursor: pointer; transition: background-color var(--fast), border-color var(--fast), color var(--fast), opacity var(--fast), transform var(--mid) var(--ease); }
  button:active:not(:disabled) { transform: scale(0.965); }

  /* Motion */
  @keyframes rise { from { opacity: 0; transform: translateY(10px); } }
  @keyframes fade { from { opacity: 0; } }
  @keyframes pop { from { opacity: 0; transform: scale(0.6); } }
  @keyframes grow { from { transform: scaleX(0); } }
  @keyframes turn { from { opacity: 0; transform: rotate(-70deg) scale(0.7); } }
  .a-rise { animation: rise var(--slow) var(--ease) backwards; }
  .a-fade { animation: fade var(--mid) var(--ease) backwards; }
  .a-pop { animation: pop var(--mid) var(--ease) backwards; }
  .a-turn { animation: turn var(--slow) var(--ease) backwards; }
  .a-list > * { animation: rise var(--slow) var(--ease) backwards; animation-delay: calc(var(--i, 0) * 45ms); }
  details::details-content { height: 0; opacity: 0; overflow: clip; transition: height var(--mid) var(--ease), opacity var(--mid), content-visibility var(--mid) allow-discrete; }
  details[open]::details-content { height: auto; opacity: 1; }
  ::view-transition-old(root), ::view-transition-new(root) { animation-duration: 0.38s; }
  button:disabled { cursor: default; opacity: 0.45; }
  :focus-visible { outline: 2px solid var(--ink); outline-offset: 2px; }
  ::selection { background: light-dark(#d9d9d5, #4a4a47); }
  * { scrollbar-width: thin; scrollbar-color: var(--border-strong) transparent; }
  .i { width: 16px; height: 16px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
  .spacer { flex: 1; }
  .tabular { font-variant-numeric: tabular-nums; }

  /* Shell */
  .app-shell { display: grid; grid-template-columns: 264px minmax(0, 1fr) 304px; height: 100vh; height: 100dvh; overflow: hidden; transition: grid-template-columns var(--mid) var(--ease); }
  .app-shell.left-collapsed { grid-template-columns: 0 minmax(0, 1fr) 304px; }
  .app-shell.right-collapsed { grid-template-columns: 264px minmax(0, 1fr) 0; }
  .app-shell.left-collapsed.right-collapsed { grid-template-columns: 0 minmax(0, 1fr) 0; }
  .left-rail, .right-rail { transition: opacity var(--mid), transform var(--mid) var(--ease), display var(--mid) allow-discrete; }
  .left-rail { width: 264px; justify-self: end; }
  .right-rail { width: 304px; justify-self: start; }
  .left-collapsed .left-rail, .right-collapsed .right-rail { display: none; opacity: 0; }
  @starting-style { .left-rail, .right-rail { opacity: 0; } }
  .left-rail { grid-column: 1; }
  .center-col { grid-column: 2; }
  .right-rail { grid-column: 3; }

  /* Left rail */
  .left-rail { display: flex; flex-direction: column; min-height: 0; background: var(--rail-bg); border-right: 1px solid var(--border); }
  .rail-head { padding: 16px 12px 8px; display: flex; flex-direction: column; gap: 10px; }
  .brand-row { display: flex; align-items: center; gap: 10px; padding: 0 6px 4px; }
  .brand-svg { width: 26px; height: 26px; flex: none; }
  .brand-svg rect { fill: var(--ink); }
  .brand-svg path { fill: var(--on-ink); }
  .brand-name { font-size: 16px; font-weight: 650; letter-spacing: -0.02em; }
  .ver-chip { font-size: 12px; color: var(--muted); margin-left: auto; }
  .mode-switch { position: relative; display: grid; grid-template-columns: 1fr auto; padding: 3px; gap: 2px; border-radius: 10px; background: var(--surface-3); }
  .mode-switch::before { content: ""; position: absolute; top: 3px; bottom: 3px; left: 0; width: var(--w, 0); border-radius: 8px; background: light-dark(#fff, #474745); box-shadow: 0 1px 2px rgba(0,0,0,0.1); transform: translateX(var(--x, 0)); }
  .mode-switch.ready::before { transition: transform var(--mid) var(--ease), width var(--mid) var(--ease); }
  .mode-btn { position: relative; display: flex; align-items: center; justify-content: center; gap: 6px; height: 30px; padding: 0 12px; border: 0; border-radius: 8px; background: none; font-size: 13px; font-weight: 500; color: var(--muted); white-space: nowrap; }
  .mode-btn:hover { color: var(--text); }
  .mode-btn.active { color: var(--text); }
  .rail-line { display: flex; align-items: center; gap: 10px; width: 100%; height: 34px; padding: 0 10px; border: 0; border-radius: var(--r-s); background: none; font-size: 13.5px; color: var(--text); text-align: left; white-space: nowrap; }
  .rail-line:hover { background: var(--hover); }
  .rail-line .i { color: var(--muted); }
  .search-line { position: relative; display: flex; align-items: center; }
  .search-line .i { position: absolute; left: 10px; color: var(--muted); pointer-events: none; }
  .chat-search { width: 100%; height: 34px; padding: 0 10px 0 36px; border: 0; border-radius: var(--r-s); background: none; font-size: 13.5px; }
  .chat-search::placeholder { color: var(--text); opacity: 1; }
  .chat-search:hover { background: var(--hover); }
  .chat-search:focus { outline: none; background: var(--surface); box-shadow: 0 0 0 1px var(--border-strong); }
  .chat-search:focus::placeholder { color: var(--muted); }
  .chat-list { flex: 1; min-height: 0; overflow-y: auto; padding: 4px 12px 16px; }
  .list-group { padding: 14px 10px 6px; font-size: 12px; color: var(--muted); }
  .list-empty { padding: 28px 12px; font-size: 13px; color: var(--muted); text-align: center; }
  .chat-item { display: flex; align-items: center; gap: 8px; height: 34px; padding: 0 6px 0 10px; border-radius: var(--r-s); cursor: pointer; transition: background-color var(--fast), transform var(--mid) var(--ease); }
  .chat-item:active { transform: scale(0.985); }
  .chat-item:hover { background: var(--hover); }
  .chat-item.active { background: var(--surface-3); }
  .chat-item-title { flex: 1; min-width: 0; font-size: 13.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .chat-item-score { display: inline-flex; align-items: center; gap: 6px; padding-right: 4px; font-size: 12px; color: var(--muted); }
  .chat-item-actions { display: none; gap: 2px; }
  .chat-item:hover .chat-item-actions, .chat-item:focus-within .chat-item-actions { display: flex; }
  .chat-item:hover .chat-item-score, .chat-item:focus-within .chat-item-score { display: none; }
  .icon-btn-sm { display: grid; place-items: center; width: 26px; height: 26px; padding: 0; border: 0; border-radius: 6px; background: none; color: var(--muted); }
  .icon-btn-sm:hover { background: var(--surface-3); color: var(--text); }
  .chat-item.active .icon-btn-sm:hover { background: var(--border-strong); }
  .icon-btn-sm .i { width: 14px; height: 14px; }
  .dot, .status-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--border-strong); flex: none; }
  .dot.green, .status-dot.ok { background: var(--good); }
  .dot.yellow { background: var(--warn); }
  .dot.red, .status-dot.err { background: var(--bad); }
  .rail-foot { padding: 8px 12px 12px; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: 2px; }
  .rail-foot .status-dot { margin: 0 4.5px; }
  .rail-foot-row { display: flex; align-items: center; gap: 2px; }
  .rail-foot-row .rail-line { flex: 1; min-width: 0; }

  /* Controls */
  .icon-toggle { display: grid; place-items: center; width: 34px; height: 34px; padding: 0; border: 0; border-radius: var(--r-s); background: none; color: var(--muted); flex: none; position: relative; }
  .icon-toggle:hover, .icon-toggle[aria-expanded="true"] { background: var(--hover); color: var(--text); }
  .icon-toggle .i { width: 18px; height: 18px; }
  .err-badge { position: absolute; top: 1px; right: 0; min-width: 15px; height: 15px; padding: 0 4px; border-radius: 8px; background: var(--bad); color: light-dark(#fff, #141414); font-size: 12px; line-height: 15px; font-weight: 600; text-align: center; }
  .btn { display: inline-flex; align-items: center; justify-content: center; gap: 7px; height: 36px; padding: 0 16px; border: 1px solid var(--border-strong); border-radius: 999px; background: var(--surface); font-size: 13.5px; font-weight: 500; white-space: nowrap; }
  .btn:hover:not(:disabled) { background: var(--surface-2); }
  .btn.sm { height: 32px; padding: 0 13px; font-size: 13px; }
  .btn.primary { background: var(--ink); border-color: var(--ink); color: var(--on-ink); }
  .btn.primary:hover:not(:disabled) { background: var(--ink-hover); border-color: var(--ink-hover); }
  .btn.quiet { border-color: transparent; background: none; color: var(--text-soft); }
  .btn.quiet:hover:not(:disabled) { background: var(--hover); color: var(--text); }
  .btn.danger { border-color: transparent; background: none; color: var(--bad); }
  .btn.danger:hover:not(:disabled) { background: var(--bad-bg); }
  .btn.on { background: var(--surface-3); border-color: transparent; }
  .pill { display: inline-flex; align-items: center; height: 24px; padding: 0 10px; border-radius: 999px; background: var(--surface-2); color: var(--text-soft); font-size: 12px; font-weight: 500; white-space: nowrap; }
  .pill.ok { background: var(--good-bg); color: var(--good); }
  .pill.warn { background: var(--warn-bg); color: var(--warn); }
  .pill.err { background: var(--bad-bg); color: var(--bad); }
  .quiet-select { height: 32px; max-width: 260px; padding: 0 26px 0 10px; border: 0; border-radius: var(--r-s); font-size: 13px; color: var(--text-soft); text-overflow: ellipsis; cursor: pointer; appearance: none;
    background: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6' fill='none' stroke='%23888' stroke-width='1.6' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m1 1 4 4 4-4'/%3E%3C/svg%3E") no-repeat right 9px center; }
  .quiet-select:hover { background-color: var(--hover); color: var(--text); }
  .quiet-select option { background: var(--surface); color: var(--text); }

  /* Centre */
  .center-col { display: flex; flex-direction: column; min-width: 0; min-height: 0; background: var(--bg); }
  .canvas-bar { display: flex; align-items: center; gap: 4px; height: 54px; padding: 0 12px; flex: none; }
  .thread-title-input { flex: 1; min-width: 0; height: 34px; padding: 0 8px; border: 1px solid transparent; border-radius: var(--r-s); background: none; font-size: 14px; font-weight: 550; text-overflow: ellipsis; }
  .thread-title-input:hover { background: var(--hover); }
  .thread-title-input:focus { outline: none; background: var(--surface); border-color: var(--border-strong); }
  .update-banner { display: flex; align-items: center; gap: 8px; margin: 0 16px 8px; padding: 8px 8px 8px 16px; border-radius: var(--r-m); background: var(--surface-2); font-size: 13px; }
  .update-banner { transition: opacity var(--mid), transform var(--mid) var(--ease), display var(--mid) allow-discrete; }
  .update-banner[hidden] { opacity: 0; transform: translateY(-8px); }
  @starting-style { .update-banner:not([hidden]) { opacity: 0; transform: translateY(-8px); } }
  .notice { display: flex; align-items: flex-start; gap: 10px; margin: 0 16px 8px; padding: 10px 8px 10px 16px; border-radius: var(--r-m); background: var(--warn-bg); font-size: 13px; line-height: 1.5; }
  .notice .i { flex: none; margin-top: 2px; color: var(--warn); }
  .notice span { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .notice .btn { flex: none; margin: -3px 0; }
  .work { flex: 1; min-height: 0; display: flex; flex-direction: column; }
  .stream-wrap { flex: 1; min-height: 0; overflow-y: auto; padding: 12px 24px 28px; }
  .stream-inner { max-width: var(--col); margin: 0 auto; display: flex; flex-direction: column; gap: 22px; }
  .work.is-empty { justify-content: safe center; overflow-y: auto; padding-bottom: 7vh; }
  .work.is-empty .stream-wrap { flex: none; overflow: visible; padding-bottom: 24px; }
  .hero h1 { font-size: clamp(26px, 3.1vw, 36px); line-height: 1.15; font-weight: 620; letter-spacing: -0.032em; text-align: center; text-wrap: balance; }
  .starters { width: 100%; max-width: calc(var(--col) + 48px); margin: 0 auto; padding: 4px 24px 0; display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }

  /* Messages */
  .msg-user { align-self: flex-end; max-width: 82%; padding: 10px 16px; border-radius: 18px; background: var(--surface-2); font-size: 15px; line-height: 1.55; white-space: pre-wrap; overflow-wrap: anywhere; }
  .msg-assistant { min-width: 0; }
  .msg-head { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; font-size: 12.5px; color: var(--muted); }
  .msg-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 14px; }
  .reply .msg-actions { margin: 8px 0 0 -10px; gap: 0; }
  .mem-note { align-self: center; font-size: 12.5px; color: var(--muted); }

  .source-note { border-radius: var(--r-m); background: var(--surface-2); font-size: 14px; color: var(--text-soft); }
  .source-note summary { display: flex; align-items: center; gap: 12px; height: 42px; padding: 0 14px; cursor: pointer; list-style: none; }
  .source-note summary::-webkit-details-marker { display: none; }
  .source-note summary strong { font-weight: 550; color: var(--text); flex: none; }
  .source-note summary span { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; color: var(--muted); }
  .source-note[open] summary span { visibility: hidden; }
  .source-note summary .i { color: var(--muted); }
  summary .i { transition: transform var(--mid) var(--ease); }
  .source-note[open] summary .i { transform: rotate(180deg); }
  .source-note div { padding: 2px 14px 14px; white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.6; }

  .result-card { border: 1px solid var(--border); border-radius: var(--r-l); background: var(--surface); padding: 18px 22px 16px; box-shadow: var(--shadow-1); }
  .result-card > p { margin-top: 10px; color: var(--text-soft); }
  .verdict-bar { display: flex; align-items: center; gap: 9px; font-size: 14px; font-weight: 600; }
  .verdict-bar .i { width: 18px; height: 18px; }
  .verdict-bar.green .i { color: var(--good); }
  .verdict-bar.yellow .i { color: var(--warn); }
  .verdict-bar.red .i { color: var(--bad); }
  .verdict-bar .tabular { margin-left: auto; font-weight: 450; font-size: 13px; color: var(--muted); }
  .why-list { margin: 10px 0 0; padding-left: 18px; font-size: 14px; line-height: 1.55; color: var(--text-soft); }
  .why-list li + li { margin-top: 2px; }
  .meaning { margin-top: 16px; padding: 14px 16px; border-radius: var(--r-m); background: var(--warn-bg); }
  .meaning h3 { font-size: 14px; font-weight: 600; }
  .meaning-item { margin-top: 12px; }
  .meaning-item + .meaning-item { padding-top: 12px; border-top: 1px solid var(--border); }
  .meaning-why { font-size: 14px; font-weight: 550; overflow-wrap: anywhere; }
  .meaning dl { display: grid; grid-template-columns: max-content 1fr; gap: 4px 12px; margin: 6px 0 0; font-size: 14px; line-height: 1.55; }
  .meaning dt { color: var(--text-soft); }
  .meaning dd { margin: 0; min-width: 0; overflow-wrap: anywhere; }
  .meaning .btn { margin-top: 12px; }
  .card-tabs { display: flex; gap: 18px; margin: 12px 0 16px; border-bottom: 1px solid var(--border); overflow-x: auto; scrollbar-width: none; }
  .card-tab { height: 34px; padding: 0; border: 0; border-bottom: 2px solid transparent; margin-bottom: -1px; background: none; font-size: 13px; color: var(--muted); white-space: nowrap; }
  .card-tab:hover { color: var(--text); }
  .card-tab[aria-selected="true"] { color: var(--text); font-weight: 550; border-bottom-color: var(--ink); }
  .card-tab:focus-visible { outline-offset: -2px; }
  .paper-out { font-size: 16px; line-height: 1.68; white-space: pre-wrap; overflow-wrap: anywhere; }
  .sent-chip { cursor: pointer; border-radius: 4px; padding: 2px 1px; box-decoration-break: clone; -webkit-box-decoration-break: clone; }
  .sent-chip:hover { background: var(--hover); }
  .sent-chip.yellow { background: var(--warn-bg); box-shadow: inset 0 -2px 0 var(--warn); }
  .sent-chip.red { background: var(--bad-bg); box-shadow: inset 0 -2px 0 var(--bad); }
  .sent-chip.on { outline: 1.5px solid var(--ink); outline-offset: 1px; }
  .sent-detail { margin-top: 14px; padding: 10px 14px; border-radius: var(--r-s); background: var(--surface-2); font-size: 13px; color: var(--text-soft); }
  .diff-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 24px; }
  .diff-grid .paper-out { font-size: 14px; line-height: 1.62; }
  .diff-grid > div:first-child .paper-out { color: var(--muted); }
  .diff-col-label { margin-bottom: 6px; font-size: 12.5px; color: var(--muted); }

  .md-body { font-size: 15px; line-height: 1.65; overflow-wrap: anywhere; }
  .md-body > * + * { margin-top: 10px; }
  .md-body h1, .md-body h2, .md-body h3 { font-size: 17px; font-weight: 620; letter-spacing: -0.01em; margin-top: 20px; }
  .md-body ul, .md-body ol { margin-bottom: 0; padding-left: 22px; }
  .md-body li + li { margin-top: 4px; }
  .md-body a { color: inherit; text-underline-offset: 3px; }
  .md-body hr { border: 0; border-top: 1px solid var(--border); margin: 18px 0; }
  .md-body blockquote { margin: 10px 0 0; padding-left: 14px; border-left: 2px solid var(--border-strong); color: var(--text-soft); }
  .md-body code.inline-code { font: 0.88em var(--mono); padding: 2px 5px; border-radius: 5px; background: var(--surface-2); }
  .code-block-wrap { border: 1px solid var(--border); border-radius: var(--r-m); background: var(--rail-bg); overflow: hidden; }
  .code-block-head { display: flex; align-items: center; justify-content: space-between; padding: 4px 6px 4px 14px; font-size: 12px; color: var(--muted); }
  .code-block-wrap pre { margin: 0; padding: 4px 14px 14px; overflow-x: auto; font: 13px/1.6 var(--mono); }
  .streaming-cursor::after { content: ""; display: inline-block; width: 8px; height: 8px; margin-top: 8px; border-radius: 50%; background: var(--ink); animation: pulse 1.1s ease-in-out infinite; }
  @keyframes pulse { 50% { opacity: 0.25; } }
  .result-in .verdict-bar .i { animation: pop var(--slow) var(--ease) 0.15s backwards; }
  .result-in .why-list > li { animation: rise var(--slow) var(--ease) 0.2s backwards; }

  .copy { position: relative; display: inline-flex; }
  .copy-button { display: inline-flex; align-items: center; gap: 7px; height: 32px; padding: 0 14px; border: 1px solid var(--ink); border-radius: 999px; background: var(--ink); color: var(--on-ink); font-size: 13px; font-weight: 500; }
  .copy-button:hover { background: var(--ink-hover); }
  .reply .copy-button, .copy-button.dark { border-color: transparent; background: none; color: var(--text-soft); }
  .reply .copy-button:hover, .copy-button.dark:hover { background: var(--hover); color: var(--text); }
  .copy-button.dark { height: 28px; padding: 0 9px; font-size: 12px; }
  .tip { position: absolute; bottom: calc(100% + 6px); left: 50%; transform: translateX(-50%); padding: 4px 9px; border-radius: 7px; background: var(--ink); color: var(--on-ink); font-size: 12px; white-space: nowrap; opacity: 0; pointer-events: none; transition: opacity var(--mid), translate var(--mid) var(--ease); translate: 0 4px; }
  .copy-button.dark + .tip { bottom: auto; top: 0; left: auto; right: calc(100% + 4px); transform: none; }
  .copy-button[data-copied] + .tip, .copy-button[data-failed] + .tip { opacity: 1; translate: none; }

  /* Progress and composer */
  .dock { width: 100%; max-width: calc(var(--col) + 48px); margin: 0 auto; padding: 0 24px 20px; flex: none; }
  .work.is-empty .dock { padding-bottom: 14px; }
  .progress-strip { display: grid; grid-template-columns: 1fr auto auto; align-items: center; gap: 4px 12px; margin-bottom: 10px; padding: 0 4px 0 6px; font-size: 13px; }
  .progress-strip { transition: opacity var(--mid), display var(--mid) allow-discrete; }
  .progress-strip[hidden] { opacity: 0; }
  @starting-style { .progress-strip:not([hidden]) { opacity: 0; } }
  .progress-label { display: flex; align-items: center; gap: 9px; min-width: 0; }
  .progress-label::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: var(--ink); flex: none; transition: opacity 0.7s; }
  .beat .progress-label::before { opacity: 0.25; }
  .progress-track { grid-column: 1 / -1; height: 3px; border-radius: 2px; background: var(--surface-3); overflow: hidden; }
  .progress-fill { height: 100%; background: var(--ink); transform: scaleX(var(--p, 0)); transform-origin: left; transition: transform 0.7s var(--ease); }
  #progress-time { color: var(--muted); }
  .composer-box { border: 1px solid var(--border-strong); border-radius: var(--r-l); background: var(--surface); box-shadow: var(--shadow-1); transition: border-color var(--mid); }
  .composer-box:focus-within { border-color: var(--muted); }
  .composer-input { display: block; width: 100%; padding: 16px 18px 6px; border: 0; background: none; resize: none; font-size: 15.5px; line-height: 1.6; }
  .composer-input:focus { outline: none; }
  .composer-input::placeholder { color: var(--muted); }
  .composer-foot { display: flex; align-items: center; gap: 6px; padding: 6px 10px 10px; }
  .bar-group { display: flex; align-items: center; gap: 4px; min-width: 0; }
  .composer-meta { padding: 0 6px; font-size: 12.5px; color: var(--muted); white-space: nowrap; }

  /* Right rail */
  .right-rail { min-height: 0; overflow-y: auto; padding: 18px 20px 24px; border-left: 1px solid var(--border); background: var(--bg); }
  .insp-title { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-height: 24px; font-size: 13px; font-weight: 600; }
  .insp-card + .insp-card { margin-top: 24px; padding-top: 20px; border-top: 1px solid var(--border); }
  .insp-score { margin: 16px 0 14px; font-size: 52px; line-height: 1; font-weight: 600; letter-spacing: -0.045em; }
  .insp-score small { margin-left: 8px; font-size: 13px; font-weight: 450; letter-spacing: 0; color: var(--muted); }
  .meter { display: flex; gap: 3px; }
  .a-grow i { animation: grow var(--slow) var(--ease) backwards; animation-delay: calc(var(--i, 0) * 45ms); transform-origin: left; }
  .a-grow .det-row { animation: fade var(--slow) backwards; animation-delay: calc(var(--i, 0) * 45ms); }
  .a-grow .det-fill { animation: grow 0.8s var(--ease) backwards; animation-delay: calc(var(--i, 0) * 45ms); }
  .meter i { flex: 1; height: 8px; border-radius: 2px; background: var(--surface-3); }
  .meter i.g { background: var(--good); }
  .meter i.y { background: var(--warn); }
  .meter i.r { background: var(--bad); }
  .legend { display: flex; flex-wrap: wrap; gap: 4px 14px; margin: 12px 0 0; font-size: 12.5px; color: var(--text-soft); }
  .legend > span { display: inline-flex; align-items: center; gap: 6px; }
  .detector-bars { margin-top: 20px; display: flex; flex-direction: column; gap: 13px; }
  .det-group { margin-top: 6px; font-size: 12.5px; color: var(--muted); }
  .det-top { display: flex; justify-content: space-between; gap: 8px; font-size: 13px; }
  .det-val { color: var(--muted); }
  .det-val b { font-weight: 600; color: var(--text); }
  .det-val b.g { color: var(--good); }
  .det-val b.y { color: var(--warn); }
  .det-val b.r { color: var(--bad); }
  .det-bar { position: relative; height: 4px; margin-top: 6px; border-radius: 2px; background: var(--surface-3); }
  .det-bar::after { content: ""; position: absolute; left: var(--thr); top: -2px; width: 1.5px; height: 8px; background: var(--muted); }
  .det-fill { transform-origin: left; height: 100%; border-radius: 2px; background: var(--good); }
  .det-fill.y { background: var(--warn); }
  .det-fill.r { background: var(--bad); }
  .det-fill.n { background: var(--muted); }
  .det-bar.plain::after { display: none; }
  .det-none { font-size: 13px; color: var(--text-soft); }
  .repair-box { margin-top: 10px; font-size: 13px; line-height: 1.55; color: var(--text-soft); white-space: pre-wrap; overflow-wrap: anywhere; }
  .preset-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 12px; }
  .preset-btn { height: 36px; border: 1px solid var(--border); border-radius: 10px; background: none; font-size: 13px; }
  .preset-btn:hover { background: var(--hover); }
  .preset-btn.active { border-color: var(--ink); box-shadow: inset 0 0 0 1px var(--ink); font-weight: 550; }
  .model-note { font-size: 12.5px; font-weight: 450; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  details > summary.insp-title { cursor: pointer; list-style: none; }
  details > summary.insp-title::-webkit-details-marker { display: none; }
  details[open] > summary .i { transform: rotate(180deg); }
  .adv-body { display: flex; flex-direction: column; gap: 16px; margin-top: 14px; }
  .ctrl-field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
  .ctrl-field label, .dlg-field label { font-size: 12.5px; color: var(--text-soft); }
  .ctrl-row { display: flex; justify-content: space-between; font-size: 12.5px; }
  .ctrl-val { font-weight: 550; }
  .ctrl-grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px 10px; align-items: end; }
  .ctrl-num, .ctrl-textarea, .dlg-field input, .dlg-field select, .dlg-field textarea { width: 100%; height: 36px; padding: 0 11px; border: 1px solid var(--border-strong); border-radius: var(--r-s); background: var(--surface); font-size: 13.5px; }
  .ctrl-textarea, .dlg-field textarea { height: auto; min-height: 92px; padding: 9px 11px; line-height: 1.5; resize: vertical; }
  .ctrl-num:focus, .ctrl-textarea:focus, .dlg-field :is(input, select, textarea):focus { outline: none; border-color: var(--ink); box-shadow: 0 0 0 1px var(--ink); }
  .btn-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
  .studio-range { --pos: calc((var(--control-value, 0) - var(--attr-min, 0)) / (var(--attr-max, 1) - var(--attr-min, 0)) * 100%);
    appearance: none; width: 100%; height: 18px; margin: 0; background: none; cursor: pointer; }
  .studio-range::-webkit-slider-runnable-track { height: 4px; border-radius: 2px; background: linear-gradient(90deg, var(--ink) var(--pos), var(--surface-3) var(--pos)); }
  .studio-range::-webkit-slider-thumb { appearance: none; width: 16px; height: 16px; margin-top: -6px; border: 1px solid var(--border-strong); border-radius: 50%; background: #fff; box-shadow: 0 1px 3px rgba(0,0,0,0.22); }
  .studio-range::-moz-range-track { height: 4px; border-radius: 2px; background: var(--surface-3); }
  .studio-range::-moz-range-progress { height: 4px; border-radius: 2px; background: var(--ink); }
  .studio-range::-moz-range-thumb { width: 15px; height: 15px; border: 1px solid var(--border-strong); border-radius: 50%; background: #fff; }

  /* Log */
  .console-drawer { flex: none; height: 264px; display: flex; flex-direction: column; overflow: hidden; border-top: 1px solid var(--border); background: var(--rail-bg); transition: height var(--mid) var(--ease), opacity var(--mid), display var(--mid) allow-discrete; }
  .console-drawer[hidden] { height: 0; opacity: 0; }
  @starting-style { .console-drawer:not([hidden]) { height: 0; opacity: 0; } }
  .console-head { display: flex; align-items: center; gap: 2px; flex: none; padding: 12px 14px 8px 24px; font-size: 14px; }
  .console-head strong { margin-right: 14px; font-weight: 600; }
  .console-filter { height: 28px; padding: 0 11px; border: 0; border-radius: 999px; background: none; font-size: 13px; color: var(--muted); white-space: nowrap; }
  .console-filter:hover { color: var(--text); background: var(--hover); }
  .console-filter.active { color: var(--text); background: var(--surface-3); }
  .console-search { width: 180px; min-width: 60px; height: 28px; margin-left: 8px; padding: 0 12px; border: 1px solid var(--border); border-radius: 999px; background: var(--surface); font-size: 13px; }
  .console-body { flex: 1; min-height: 0; overflow-y: auto; padding: 2px 24px 18px; font-size: 13.5px; line-height: 1.45; }
  .log-row > .log-main { display: grid; grid-template-columns: 58px 20px minmax(0, 1fr) auto 16px; align-items: start; gap: 0 10px; padding: 6px 0; list-style: none; }
  .log-row > summary { cursor: pointer; }
  .log-row > summary::-webkit-details-marker { display: none; }
  .log-ts { color: var(--muted); font-size: 12.5px; line-height: 20px; }
  /* A thread joins the marks and runs past opened details */
  .log-row { position: relative; }
  .log-row::before { content: ""; position: absolute; top: 0; bottom: 0; left: 77.5px; width: 1px; background: var(--border-strong); }
  .log-row:first-child::before { top: 16px; }
  .log-row:last-child::before { bottom: auto; height: 16px; }
  .log-row:only-child::before { display: none; }
  .log-mark { position: relative; display: grid; justify-items: center; }
  .log-mark i, .log-mark .i { position: relative; box-sizing: content-box; background: var(--rail-bg); }
  .log-mark i { width: 7px; height: 7px; margin-top: 3px; border: 4px solid var(--rail-bg); border-radius: 50%; background: var(--muted); background-clip: padding-box; }
  .log-row .log-mark .i { width: 16px; height: 16px; padding: 2px 0; transform: none; }
  .log-row.k-o .log-mark { color: var(--good); }
  .log-row.k-w .log-mark { color: var(--warn); }
  .log-row.k-e .log-mark, .log-row.k-e .log-msg { color: var(--bad); }
  .log-msg { line-height: 20px; overflow-wrap: anywhere; }
  .log-count { color: var(--muted); font-size: 12.5px; line-height: 20px; }
  .log-row .log-chev { width: 14px; height: 14px; margin-top: 3px; color: var(--muted); opacity: 0; transition: opacity var(--fast), transform var(--mid) var(--ease); }
  .log-row:hover .log-chev, .log-row[open] .log-chev, .log-row > summary:focus-visible .log-chev { opacity: 1; }
  .log-raw { margin: 2px 0 8px 98px; padding: 9px 12px; border-radius: var(--r-s); background: var(--surface-3); font: 12px/1.6 var(--mono); color: var(--text-soft); white-space: pre-wrap; overflow-wrap: anywhere; }
  .log-empty { display: grid; place-items: center; height: 100%; color: var(--muted); }

  /* Settings */
  dialog { width: min(820px, calc(100vw - 32px)); height: min(640px, calc(100dvh - 32px)); padding: 0; border: 1px solid var(--border); border-radius: 20px; background: var(--surface); color: var(--text); box-shadow: var(--shadow-2); overflow: hidden; }
  dialog { opacity: 0; transform: translateY(14px) scale(0.98); transition: opacity var(--mid), transform var(--mid) var(--ease), display var(--mid) allow-discrete, overlay var(--mid) allow-discrete; }
  dialog[open] { opacity: 1; transform: none; }
  dialog::backdrop { background: rgba(0, 0, 0, 0.36); opacity: 0; transition: opacity var(--mid), display var(--mid) allow-discrete, overlay var(--mid) allow-discrete; }
  dialog[open]::backdrop { opacity: 1; }
  @starting-style {
    dialog[open] { opacity: 0; transform: translateY(14px) scale(0.98); }
    dialog[open]::backdrop { opacity: 0; }
  }
  .dlg-shell { display: grid; grid-template-columns: 208px minmax(0, 1fr); grid-template-rows: minmax(0, 1fr) auto; height: 100%; }
  .dlg-nav { grid-row: 1 / -1; display: flex; flex-direction: column; gap: 2px; padding: 20px 12px; background: var(--rail-bg); border-right: 1px solid var(--border); }
  .dlg-tab:focus-visible { outline-offset: -2px; }
  .dlg-nav h2 { padding: 0 10px 14px; font-size: 17px; font-weight: 620; letter-spacing: -0.015em; }
  .dlg-tab { height: 34px; padding: 0 10px; border: 0; border-radius: var(--r-s); background: none; text-align: left; font-size: 13.5px; white-space: nowrap; }
  .dlg-tab:hover { background: var(--hover); }
  .dlg-tab[aria-selected="true"] { background: var(--surface-3); font-weight: 550; }
  .dlg-body { overflow-y: auto; padding: 24px 28px 28px; }
  .dlg-section h3 { margin-bottom: 10px; font-size: 17px; font-weight: 620; letter-spacing: -0.015em; }
  .dlg-section h3 span + span { font-weight: 450; color: var(--muted); }
  .dlg-sub { margin: 26px 0 12px; font-size: 13px; font-weight: 600; }
  .switch-row { display: flex; align-items: center; justify-content: space-between; gap: 20px; padding: 14px 0; border-bottom: 1px solid var(--border); }
  .switch-row strong { display: block; font-size: 14px; font-weight: 500; }
  .switch-row span { font-size: 12.5px; color: var(--muted); }
  input[type="checkbox"][switch] { appearance: none; position: relative; width: 40px; height: 24px; margin: 0; border-radius: 12px; background: var(--border-strong); cursor: pointer; flex: none; transition: background-color var(--mid); }
  input[type="checkbox"][switch]::before { content: ""; position: absolute; top: 3px; left: 3px; width: 18px; height: 18px; border: 0; border-radius: 50%; background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,0.25); transition: transform var(--mid) var(--ease); }
  input[type="checkbox"][switch]:checked { background: var(--ink); }
  input[type="checkbox"][switch]:checked::before { transform: translateX(16px); background: var(--on-ink); }
  .dlg-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px 16px; align-items: end; }
  .dlg-grid.three { grid-template-columns: repeat(3, 1fr); }
  .dlg-field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
  .dlg-field.wide { grid-column: 1 / -1; }
  .dlg-section > .btn-row { margin-top: 16px; }
  .upd-box { padding: 16px 0 0; font-size: 14px; color: var(--text-soft); }
  .upd-files { margin: 8px 0 0; padding-left: 18px; font-size: 13px; line-height: 1.6; color: var(--text-soft); overflow-wrap: anywhere; }
  .dlg-foot { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 12px 20px; border-top: 1px solid var(--border); }

  .toast { position: fixed; left: 50%; bottom: 28px; transform: translateX(-50%); z-index: 50; display: flex; align-items: center; gap: 14px; max-width: calc(100vw - 32px); padding: 10px 18px; border-radius: 999px; background: var(--ink); color: var(--on-ink); font-size: 13.5px; box-shadow: var(--shadow-1); }
  .toast { transition: opacity var(--mid), translate var(--mid) var(--ease), display var(--mid) allow-discrete; }
  .toast[hidden] { opacity: 0; translate: 0 12px; }
  @starting-style { .toast:not([hidden]) { opacity: 0; translate: 0 12px; } }
  .toast button { padding: 0; border: 0; background: none; font-weight: 600; text-decoration: underline; text-underline-offset: 3px; }
  .scrim { display: none; opacity: 0; transition: opacity var(--mid), display var(--mid) allow-discrete; }

  @media (max-width: 1120px) {
    .app-shell, .app-shell.right-collapsed { grid-template-columns: 248px minmax(0, 1fr); }
    .app-shell.left-collapsed, .app-shell.left-collapsed.right-collapsed { grid-template-columns: 0 minmax(0, 1fr); }
    .left-rail { width: 248px; }
    .right-rail { display: none; transform: translateX(100%); position: fixed; inset: 0 0 0 auto; width: 312px; z-index: 30; box-shadow: var(--shadow-2); }
    .right-open .right-rail { display: block; opacity: 1; transform: none; }
    @starting-style { .right-open .right-rail { transform: translateX(100%); } .right-open .scrim { opacity: 0; } }
    .right-open .scrim { opacity: 1; display: block; position: fixed; inset: 0; z-index: 25; background: rgba(0, 0, 0, 0.28); }
  }
  @media (max-width: 760px) {
    .app-shell, .app-shell.right-collapsed, .app-shell.left-collapsed, .app-shell.left-collapsed.right-collapsed { grid-template-columns: minmax(0, 1fr); }
    .center-col { grid-column: 1; }
    .left-rail, .left-collapsed .left-rail { display: none; transform: translateX(-100%); position: fixed; inset: 0 auto 0 0; width: min(288px, 84vw); z-index: 30; box-shadow: var(--shadow-2); }
    .left-open .left-rail, .left-open.left-collapsed .left-rail { display: flex; opacity: 1; transform: none; }
    @starting-style { .left-open .left-rail { transform: translateX(-100%); } .left-open .scrim { opacity: 0; } }
    .left-open .scrim { opacity: 1; display: block; position: fixed; inset: 0; z-index: 25; background: rgba(0, 0, 0, 0.28); }
    .stream-wrap { padding-inline: 16px; }
    .dock, .starters { padding-inline: 16px; }
    .result-card { padding: 16px 16px 14px; }
    .diff-grid, .dlg-grid.three { grid-template-columns: 1fr; }
    .composer-meta { display: none; }
    .quiet-select { max-width: 150px; }
    .dlg-shell { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr) auto; }
    .dlg-nav { grid-row: auto; flex-direction: row; overflow-x: auto; padding: 12px; border-right: 0; border-bottom: 1px solid var(--border); }
    .dlg-nav h2 { display: none; }
    .dlg-body { padding: 20px; }
    .console-search { display: none; }
    .console-head { flex-wrap: wrap; row-gap: 6px; padding-inline: 16px 6px; }
    .console-head strong { order: -3; }
    .console-head .spacer { order: -2; }
    #btn-console-copy, #btn-console-clear { order: -1; }
    .console-head::after { content: ""; order: 0; width: 100%; height: 0; margin-top: -6px; }
    .console-filter[data-lvl] { order: 1; }
    .console-body { padding-inline: 16px; }
    #uncensored-badge { display: none; }
    .dlg-nav:focus-visible { outline-offset: -2px; }
  }
  @media (max-width: 480px) { .dlg-grid { grid-template-columns: 1fr; } .composer-foot .btn { padding: 0 11px; } .quiet-select { max-width: 118px; } }
  @media (prefers-reduced-motion: reduce) {
    *, *::before, *::after { animation: none !important; transition: none !important; }
    dialog::backdrop { transition: none !important; }
    details::details-content { transition: none !important; } }
</style>
</head>
<body>
<svg hidden aria-hidden="true">
  <symbol id="i-plus" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></symbol>
  <symbol id="i-search" viewBox="0 0 24 24"><path d="M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM20 20l-4-4"/></symbol>
  <symbol id="i-sliders" viewBox="0 0 24 24"><path d="M4 7h9M19 7h1M4 17h1M11 17h9M16 9.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5ZM8 19.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z"/></symbol>
  <symbol id="i-download" viewBox="0 0 24 24"><path d="M12 4v11M7.5 11 12 15.5 16.5 11M5 20h14"/></symbol>
  <symbol id="i-sun" viewBox="0 0 24 24"><path d="M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM12 3v1.5M12 19.5V21M3 12h1.5M19.5 12H21M5.6 5.6l1.1 1.1M17.3 17.3l1.1 1.1M5.6 18.4l1.1-1.1M17.3 6.7l1.1-1.1"/></symbol>
  <symbol id="i-moon" viewBox="0 0 24 24"><path d="M20 14.2A8.2 8.2 0 0 1 9.8 4 8.2 8.2 0 1 0 20 14.2Z"/></symbol>
  <symbol id="i-screen" viewBox="0 0 24 24"><path d="M4 5h16v11H4zM9 20h6M12 16v4"/></symbol>
  <symbol id="i-left" viewBox="0 0 24 24"><path d="M4 5.5h16v13H4zM9.5 5.5v13"/></symbol>
  <symbol id="i-right" viewBox="0 0 24 24"><path d="M4 5.5h16v13H4zM14.5 5.5v13"/></symbol>
  <symbol id="i-log" viewBox="0 0 24 24"><path d="M5 6h14M5 12h14M5 18h8"/></symbol>
  <symbol id="i-chevron" viewBox="0 0 24 24"><path d="m7 10 5 5 5-5"/></symbol>
  <symbol id="i-copy" viewBox="0 0 24 24"><path d="M9 9h10v10H9zM5 15V5h10"/></symbol>
  <symbol id="i-check" viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5"/></symbol>
  <symbol id="i-ok" viewBox="0 0 24 24"><path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM8.2 12.3l2.6 2.6 5-5.4"/></symbol>
  <symbol id="i-alert" viewBox="0 0 24 24"><path d="M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM12 7.8v5M12 16.2v.01"/></symbol>
  <symbol id="i-x" viewBox="0 0 24 24"><path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/></symbol>
  <symbol id="i-pencil" viewBox="0 0 24 24"><path d="M5 19l.8-3.6L16 5.2a1.7 1.7 0 0 1 2.4 0l.4.4a1.7 1.7 0 0 1 0 2.4L8.6 18.2 5 19Z"/></symbol>
  <symbol id="i-trash" viewBox="0 0 24 24"><path d="M5 7h14M10 7V5h4v2M7 7l.8 12h8.4L17 7"/></symbol>
  <symbol id="i-redo" viewBox="0 0 24 24"><path d="M19 12a7 7 0 1 1-2.2-5.1L19 9M19 4.5V9h-4.5"/></symbol>
  <symbol id="i-arrow" viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></symbol>
  <symbol id="i-up" viewBox="0 0 24 24"><path d="M12 19V5M6 11l6-6 6 6"/></symbol>
</svg>

<div class="app-shell" id="app-shell">
  <!-- LEFT SIDEBAR -->
  <aside class="left-rail" aria-label="Навигация" data-i18n-aria="railLabel">
    <div class="rail-head">
      <div class="brand-row">
        <svg class="brand-svg" viewBox="0 0 128 128" aria-hidden="true"><rect width="128" height="128" rx="30"/><path d="M31 39.5c0-3.2 2.6-5.5 5.8-5.5h8.2c2.5 0 4.8 1.6 5.6 4l13.4 39.6L77.4 38c.8-2.4 3.1-4 5.6-4h8.2c3.2 0 5.8 2.3 5.8 5.5 0 .9-.2 1.8-.5 2.7l-24.2 54.4c-1.1 2.5-3.6 4.1-6.3 4.1h-4c-2.7 0-5.2-1.6-6.3-4.1L31.5 42.2c-.3-.9-.5-1.8-.5-2.7Z"/></svg>
        <span class="brand-name">Verba</span>
        <span class="ver-chip tabular" id="app-version">v__VERSION__</span>
      </div>
      <div class="mode-switch" role="tablist" aria-label="Режим работы" data-i18n-aria="modeLabel">
        <button type="button" class="mode-btn active" data-mode="humanizer" id="mode-btn-humanizer" role="tab" aria-selected="true" data-i18n="modeHumanizer">Хьюманайзер</button>
        <button type="button" class="mode-btn" data-mode="chat" id="mode-btn-chat" role="tab" aria-selected="false" data-i18n="modeChat">Чат</button>
      </div>
      <div>
        <button type="button" class="rail-line" id="btn-new-chat"><svg class="i" aria-hidden="true"><use href="#i-plus"/></svg><span id="new-label">Новый текст</span></button>
        <div class="search-line"><svg class="i" aria-hidden="true"><use href="#i-search"/></svg><input type="search" class="chat-search" id="chat-search" placeholder="Поиск…" aria-label="Поиск…" data-i18n-ph="search" data-i18n-aria="search"></div>
      </div>
    </div>

    <div class="chat-list" id="chat-list"></div>

    <div class="rail-foot">
      <button type="button" class="rail-line" id="btn-open-settings"><svg class="i" aria-hidden="true"><use href="#i-sliders"/></svg><span data-i18n="settingsBtn">Настройки</span></button>
      <button type="button" class="rail-line" id="btn-update-quick"><svg class="i" aria-hidden="true"><use href="#i-download"/></svg><span data-i18n="updatesBtn">Обновления</span><span class="spacer"></span><span class="pill tabular" id="upd-chip" hidden></span></button>
      <button type="button" class="rail-line" id="btn-theme-cycle"><svg class="i" aria-hidden="true"><use id="theme-icon" href="#i-screen"/></svg><span id="theme-label">Тема: авто</span></button>
      <div class="rail-foot-row">
        <button type="button" class="rail-line" id="btn-check-status" title="Проверить готовность к работе" data-i18n-title="checkTitle"><span class="status-dot" id="ollama-dot"></span><span id="ollama-status-text">Подключение…</span></button>
        <select class="quiet-select" id="ui-lang-select" aria-label="Язык интерфейса" data-i18n-aria="uiLang">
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
      <button type="button" class="icon-toggle" id="btn-toggle-left" title="Показать или скрыть список" aria-label="Показать или скрыть список" data-i18n-title="toggleLeft" data-i18n-aria="toggleLeft"><svg class="i" aria-hidden="true"><use href="#i-left"/></svg></button>
      <input type="text" class="thread-title-input" id="thread-title" value="" aria-label="Название" data-i18n-aria="titleLabel">
      <span class="pill tabular" id="speed-pill" hidden></span>
      <button type="button" class="icon-toggle" id="btn-toggle-console" title="Журнал" aria-label="Журнал" data-i18n-title="journal" data-i18n-aria="journal"><svg class="i" aria-hidden="true"><use href="#i-log"/></svg><span class="err-badge tabular" id="console-err-badge" hidden>0</span></button>
      <button type="button" class="icon-toggle" id="btn-toggle-right" title="Показать или скрыть панель" aria-label="Показать или скрыть панель" data-i18n-title="toggleRight" data-i18n-aria="toggleRight"><svg class="i" aria-hidden="true"><use href="#i-right"/></svg></button>
    </header>

    <div class="update-banner" id="update-banner" hidden>
      <span id="update-banner-text"></span>
      <div class="spacer"></div>
      <button type="button" class="btn sm quiet" id="btn-banner-dismiss" data-i18n="later">Позже</button>
      <button type="button" class="btn sm primary" id="btn-banner-action">Обновить</button>
    </div>
    <div id="notices" role="status"></div>

    <div class="work" id="work">
      <div class="stream-wrap" id="stream-wrap">
        <div class="stream-inner" id="stream-inner"></div>
      </div>

      <div class="dock">
        <div class="progress-strip" id="progress-strip" role="status" hidden>
          <div class="progress-track"><div class="progress-fill" id="progress-fill"></div></div>
          <span class="progress-label" id="progress-text"></span>
          <span class="tabular" id="progress-time" aria-hidden="true"></span>
          <button type="button" class="btn sm quiet" id="btn-cancel-strip" data-i18n="cancel">Отмена</button>
        </div>
        <div class="composer-box" id="composer-box">
          <textarea class="composer-input" id="composer-input" rows="2" placeholder="Вставьте или введите текст…"></textarea>
          <div class="composer-foot">
            <div class="bar-group" id="bar-hum-controls">
              <select class="quiet-select" id="text-lang" aria-label="Язык текста" data-i18n-aria="textLang">
                <option value="auto" data-i18n="langAuto">Язык: авто</option>
                <option value="en">English</option>
                <option value="ru">Русский</option>
                <option value="uk">Українська</option>
              </select>
            </div>
            <div class="bar-group" id="bar-chat-controls" hidden>
              <select class="quiet-select" id="chat-model-select" aria-label="Модель" data-i18n-aria="model"></select>
              <span class="pill" id="uncensored-badge" data-i18n="noFilters" hidden>Без фильтров</span>
            </div>
            <span class="composer-meta tabular" id="composer-meta"></span>
            <div class="spacer"></div>
            <button type="button" class="btn sm quiet" id="btn-hum-check" data-i18n="onlyCheck">Только проверить</button>
            <button type="button" class="btn sm quiet" id="btn-chat-clear" data-i18n="clearChat" hidden>Очистить чат</button>
            <button type="button" class="btn primary" id="btn-send">Обработать</button>
          </div>
        </div>
      </div>
      <div class="starters" id="starters" hidden></div>
    </div>

    <section class="console-drawer" id="console-drawer" hidden aria-label="Журнал" data-i18n-aria="journal">
      <div class="console-head">
        <strong data-i18n="journal">Журнал</strong>
        <button type="button" class="console-filter active" data-lvl="ALL" data-i18n="fAll">Все</button>
        <button type="button" class="console-filter" data-lvl="WARN" data-i18n="fWarn">Предупреждения</button>
        <button type="button" class="console-filter" data-lvl="ERROR" data-i18n="fErr">Ошибки</button>
        <input type="search" class="console-search" id="console-search" placeholder="Поиск в журнале…" aria-label="Поиск в журнале…" data-i18n-ph="journalSearch" data-i18n-aria="journalSearch">
        <div class="spacer"></div>
        <button type="button" class="console-filter" id="btn-console-copy" data-i18n="copy">Копировать</button>
        <button type="button" class="console-filter" id="btn-console-clear" data-i18n="clear">Очистить</button>
      </div>
      <div class="console-body" id="console-body"></div>
    </section>
  </main>

  <!-- RIGHT INSPECTOR -->
  <aside class="right-rail" aria-label="Оценки и параметры" data-i18n-aria="inspector">
    <div id="insp-humanizer">
      <div class="insp-card">
        <div class="insp-title"><span data-i18n="detectors">Детекторы</span><span class="pill" id="insp-verdict-pill" hidden></span></div>
        <div id="insp-summary" hidden>
          <div class="insp-score tabular"><span id="insp-score"></span><small data-i18n="ai">ИИ</small></div>
          <div class="meter" id="insp-meter" aria-hidden="true"></div>
          <div class="legend">
            <span><i class="dot green"></i><span data-i18n="stClean">В норме</span><b class="tabular" id="stat-green">0</b></span>
            <span><i class="dot yellow"></i><span data-i18n="stDoubt">Выше нормы</span><b class="tabular" id="stat-yellow">0</b></span>
            <span><i class="dot red"></i><span data-i18n="stBad">Много ИИ</span><b class="tabular" id="stat-red">0</b></span>
          </div>
        </div>
        <div class="detector-bars" id="detector-bars"></div>
      </div>
      <div class="insp-card" id="insp-repair-card" hidden>
        <div class="insp-title"><span data-i18n="advice">Рекомендации</span><button type="button" class="icon-btn-sm" id="btn-copy-repair" title="Копировать" aria-label="Копировать" data-i18n-title="copy" data-i18n-aria="copy"><svg class="i" aria-hidden="true"><use href="#i-copy"/></svg></button></div>
        <div class="repair-box" id="insp-repair-text"></div>
      </div>
    </div>

    <div id="insp-chat" hidden>
      <div class="insp-card">
        <div class="insp-title"><span data-i18n="style">Стиль ответов</span></div>
        <div class="preset-grid">
          <button type="button" class="preset-btn active" data-preset="uncensored" data-i18n="stFree">Свободный</button>
          <button type="button" class="preset-btn" data-preset="creative" data-i18n="stCreative">Творческий</button>
          <button type="button" class="preset-btn" data-preset="code" data-i18n="stExact">Точный</button>
          <button type="button" class="preset-btn" data-preset="analyst" data-i18n="stAnalyst">Аналитик</button>
        </div>
      </div>
      <div class="insp-card">
        <div class="insp-title"><span data-i18n="model">Модель</span><span class="model-note" id="deck-model-short"></span></div>
      </div>
      <details class="insp-card">
        <summary class="insp-title"><span data-i18n="advanced">Расширенные настройки</span><svg class="i" aria-hidden="true"><use href="#i-chevron"/></svg></summary>
        <div class="adv-body">
        <div class="ctrl-field">
          <label for="deck-system" data-i18n="sysPrompt">Инструкция для модели</label>
          <textarea class="ctrl-textarea" id="deck-system"></textarea>
        </div>
        <div class="ctrl-field">
          <div class="ctrl-row"><label for="deck-temp" title="Temperature" data-i18n="temp">Свобода ответов</label><span class="ctrl-val tabular" id="val-temp">0.80</span></div>
          <input type="range" class="studio-range" id="deck-temp" min="0" max="2" step="0.05" value="0.8">
        </div>
        <div class="ctrl-field">
          <div class="ctrl-row"><label for="deck-top-p" title="Top-P" data-i18n="topP">Разнообразие слов</label><span class="ctrl-val tabular" id="val-top-p">0.92</span></div>
          <input type="range" class="studio-range" id="deck-top-p" min="0.05" max="1" step="0.01" value="0.92">
        </div>
        <div class="ctrl-field">
          <div class="ctrl-row"><label for="deck-top-k" title="Top-K" data-i18n="topK">Слов на выбор</label><span class="ctrl-val tabular" id="val-top-k">40</span></div>
          <input type="range" class="studio-range" id="deck-top-k" min="0" max="200" step="1" value="40">
        </div>
        <div class="ctrl-field">
          <div class="ctrl-row"><label for="deck-min-p" title="Min-P" data-i18n="minP">Отсев редких слов</label><span class="ctrl-val tabular" id="val-min-p">0.05</span></div>
          <input type="range" class="studio-range" id="deck-min-p" min="0" max="1" step="0.01" value="0.05">
        </div>
        <div class="ctrl-field">
          <div class="ctrl-row"><label for="deck-rep" title="Repeat penalty" data-i18n="repPen">Штраф за повторы</label><span class="ctrl-val tabular" id="val-rep">1.08</span></div>
          <input type="range" class="studio-range" id="deck-rep" min="0.8" max="2" step="0.01" value="1.08">
        </div>
        <div class="ctrl-grid-2">
          <div class="ctrl-field"><label for="deck-ctx" title="Context size" data-i18n="ctx">Память разговора</label><input type="number" class="ctrl-num" id="deck-ctx" min="1024" max="32768" step="512" value="8192"></div>
          <div class="ctrl-field"><label for="deck-pred" data-i18n="maxLen">Длина ответа</label><input type="number" class="ctrl-num" id="deck-pred" min="64" max="8192" step="64" value="2048"></div>
          <div class="ctrl-field"><label for="deck-seed" title="Seed" data-i18n="seed">Повторяемость (0: случайно)</label><input type="number" class="ctrl-num" id="deck-seed" min="0" max="2147483647" value="0"></div>
          <div class="ctrl-field"><label for="deck-keep" data-i18n="keep">Держать в памяти</label><input type="text" class="ctrl-num" id="deck-keep" value="5m"></div>
        </div>
        <div class="btn-row">
          <button type="button" class="btn sm" id="btn-deck-save" data-i18n="saveDefault">Сохранить по умолчанию</button>
          <button type="button" class="btn sm quiet" id="btn-deck-reset" data-i18n="reset">Сбросить</button>
        </div>
        </div>
      </details>
    </div>
  </aside>
  <div class="scrim" id="scrim"></div>
</div>

<!-- SETTINGS DIALOG -->
<dialog id="settings-dialog" aria-label="Настройки" data-i18n-aria="settings">
  <div class="dlg-shell">
    <nav class="dlg-nav" role="tablist" aria-label="Разделы настроек" data-i18n-aria="sections">
      <h2 data-i18n="settings">Настройки</h2>
      <button type="button" class="dlg-tab" role="tab" data-pane="sync" aria-selected="true" data-i18n="profiles">Профили</button>
      <button type="button" class="dlg-tab" role="tab" data-pane="hum" aria-selected="false" data-i18n="modeHumanizer">Хьюманайзер</button>
      <button type="button" class="dlg-tab" role="tab" data-pane="hub" aria-selected="false" data-i18n="modeChat">Чат</button>
      <button type="button" class="dlg-tab" role="tab" data-pane="upd" aria-selected="false" data-i18n="updates">Обновления</button>
      <button type="button" class="dlg-tab" role="tab" data-pane="sys" aria-selected="false" data-i18n="look">Внешний вид</button>
    </nav>

    <div class="dlg-body">
      <div class="dlg-section" data-pane-body="sync">
        <h3 data-i18n="profiles">Профили</h3>
        <div class="switch-row">
          <div><strong data-i18n="syncName">Общие настройки</strong><span data-i18n="syncDesc">Одинаковые параметры для окна Verba и других программ</span></div>
          <input type="checkbox" id="cfg-sync" switch checked>
        </div>
        <div class="btn-row" id="profile-bar" hidden>
          <button type="button" class="btn sm" id="tab-prof-chat" data-i18n="profWin">В окне Verba</button>
          <button type="button" class="btn sm" id="tab-prof-mcp" data-i18n="profMcp">Для других программ</button>
          <div class="spacer"></div>
          <button type="button" class="btn sm" id="btn-copy-chat-to-mcp" data-i18n="copyToMcp">Передать в другие программы</button>
          <button type="button" class="btn sm" id="btn-copy-mcp-to-chat" data-i18n="copyFromMcp">Взять из других программ</button>
        </div>
      </div>

      <div class="dlg-section" data-pane-body="hum" hidden>
        <h3><span data-i18n="modeHumanizer">Хьюманайзер</span><span id="editing-prof-label"></span></h3>
        <div class="switch-row">
          <div><strong data-i18n="strict">Строгая проверка</strong><span data-i18n="strictDesc">Дополнительно учитывает признаки перефразирования</span></div>
          <input type="checkbox" id="cfg-strict-gate" switch checked>
        </div>
        <div class="switch-row">
          <div><strong data-i18n="autoFix">Автоматическая доработка</strong><span data-i18n="autoFixDesc">Повторяет обработку, если проверка не пройдена</span></div>
          <input type="checkbox" id="cfg-auto-repair" switch checked>
        </div>
        <h4 class="dlg-sub" data-i18n="secProc">Обработка</h4>
        <div class="dlg-grid">
          <div class="dlg-field"><label for="cfg-hip-rounds" data-i18n="hipRounds">Проходов на текст (EN)</label><input type="number" id="cfg-hip-rounds" min="3" max="8"></div>
          <div class="dlg-field"><label for="cfg-hip-wave" data-i18n="hipWave">Вариантов за попытку (EN)</label><input type="number" id="cfg-hip-wave" min="1" max="4"></div>
          <div class="dlg-field"><label for="cfg-hip-max-waves" data-i18n="hipMax">Попыток, не более (EN)</label><input type="number" id="cfg-hip-max-waves" min="1" max="10"></div>
          <div class="dlg-field"><label for="cfg-repair-rounds" data-i18n="repairRounds">Циклов доработки</label><input type="number" id="cfg-repair-rounds" min="0" max="5"></div>
          <div class="dlg-field" hidden><label for="cfg-cv" data-i18n="cv">Разнообразие длины предложений</label><input type="number" id="cfg-cv" min="0.15" max="0.6" step="0.01"></div>
          <div class="dlg-field"><label for="cfg-max-w" data-i18n="maxW">Слов в предложении, не более</label><input type="number" id="cfg-max-w" min="24" max="60"></div>
        </div>
        <h4 class="dlg-sub" data-i18n="secLimits">Допустимый результат детекторов, %</h4>
        <div class="dlg-grid three">
          <div class="dlg-field"><label for="cfg-t-desk">Desklib</label><input type="number" id="cfg-t-desk" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-rm">RAID+MAGE</label><input type="number" id="cfg-t-rm" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-sa">SuperAnnotate</label><input type="number" id="cfg-t-sa" min="0" max="100"></div>
          <div class="dlg-field" hidden><label for="cfg-t-mage">MAGE</label><input type="number" id="cfg-t-mage" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-radar">RADAR</label><input type="number" id="cfg-t-radar" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-mb">ModernBERT</label><input type="number" id="cfg-t-mb" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-rob">RoBERTa</label><input type="number" id="cfg-t-rob" min="0" max="100"></div>
          <div class="dlg-field" hidden><label for="cfg-t-fdg">Fast-DetectGPT</label><input type="number" id="cfg-t-fdg" min="0" max="100"></div>
          <div class="dlg-field"><label for="cfg-t-ru">XLM-RoBERTa (RU/UK)</label><input type="number" id="cfg-t-ru" min="0" max="100"></div>
        </div>
      </div>

      <div class="dlg-section" data-pane-body="hub" hidden>
        <h3 data-i18n="modeChat">Чат</h3>
        <div class="dlg-grid">
          <div class="dlg-field"><label for="cfg-hub-model" data-i18n="hubModel">Модель по умолчанию</label><input type="text" id="cfg-hub-model" placeholder="dolphin3:8b"></div>
          <div class="dlg-field"><label for="cfg-hub-keep" data-i18n="keep">Держать в памяти</label><input type="text" id="cfg-hub-keep" placeholder="5m"></div>
          <div class="dlg-field"><label for="cfg-hub-temp" title="Temperature" data-i18n="temp">Свобода ответов</label><input type="number" id="cfg-hub-temp" min="0" max="2" step="0.05"></div>
          <div class="dlg-field"><label for="cfg-hub-top-p" title="Top-P" data-i18n="topP">Разнообразие слов</label><input type="number" id="cfg-hub-top-p" min="0.05" max="1" step="0.01"></div>
          <div class="dlg-field"><label for="cfg-hub-top-k" title="Top-K" data-i18n="topK">Слов на выбор</label><input type="number" id="cfg-hub-top-k" min="0" max="200"></div>
          <div class="dlg-field"><label for="cfg-hub-min-p" title="Min-P" data-i18n="minP">Отсев редких слов</label><input type="number" id="cfg-hub-min-p" min="0" max="1" step="0.01"></div>
          <div class="dlg-field"><label for="cfg-hub-rep" title="Repeat penalty" data-i18n="repPen">Штраф за повторы</label><input type="number" id="cfg-hub-rep" min="0.8" max="2" step="0.01"></div>
          <div class="dlg-field"><label for="cfg-hub-ctx" title="Context size" data-i18n="ctx">Память разговора</label><input type="number" id="cfg-hub-ctx" min="1024" max="32768" step="512"></div>
          <div class="dlg-field"><label for="cfg-hub-pred" data-i18n="maxLen">Длина ответа</label><input type="number" id="cfg-hub-pred" min="64" max="8192" step="64"></div>
          <div class="dlg-field"><label for="cfg-hub-seed" title="Seed" data-i18n="seed">Повторяемость (0: случайно)</label><input type="number" id="cfg-hub-seed" min="0"></div>
          <div class="dlg-field wide"><label for="cfg-ollama-url" data-i18n="ollamaUrl">Адрес Ollama</label><input type="text" id="cfg-ollama-url"></div>
        <div class="dlg-field wide">
          <label for="cfg-hub-system" data-i18n="sysPrompt">Инструкция для модели</label>
          <textarea id="cfg-hub-system" rows="4"></textarea>
        </div>
        </div>
      </div>

      <div class="dlg-section" data-pane-body="upd" hidden>
        <h3 data-i18n="updates">Обновления</h3>
        <div class="switch-row">
          <div><strong data-i18n="autoUpd">Проверять и устанавливать автоматически</strong><span data-i18n="autoUpdDesc">Новая версия загрузится при запуске Verba</span></div>
          <input type="checkbox" id="cfg-auto-update" switch checked>
        </div>
        <div class="upd-box" id="upd-status-box"></div>
        <ul class="upd-files" id="upd-files" hidden></ul>
        <div class="btn-row">
          <button type="button" class="btn sm" id="btn-upd-check" data-i18n="updCheckBtn">Проверить обновления</button>
          <button type="button" class="btn sm primary" id="btn-upd-apply" data-i18n="updApplyBtn" hidden>Установить обновление</button>
          <button type="button" class="btn sm primary" id="btn-upd-restart" data-i18n="updRestartBtn" hidden>Перезапустить Verba</button>
        </div>
      </div>

      <div class="dlg-section" data-pane-body="sys" hidden>
        <h3 data-i18n="look">Внешний вид</h3>
        <div class="dlg-grid">
          <div class="dlg-field">
            <label for="cfg-theme" data-i18n="theme">Тема</label>
            <select id="cfg-theme">
              <option value="system" data-i18n="themeSystem">Как в системе</option>
              <option value="dark" data-i18n="themeDarkName">Тёмная</option>
              <option value="light" data-i18n="themeLightName">Светлая</option>
            </select>
          </div>
          <div class="dlg-field">
            <label for="cfg-ui-lang" data-i18n="uiLang">Язык интерфейса</label>
            <select id="cfg-ui-lang">
              <option value="ru">Русский</option>
              <option value="en">English</option>
              <option value="uk">Українська</option>
            </select>
          </div>
        </div>
      </div>
    </div>

    <div class="dlg-foot">
      <button type="button" class="btn danger sm" id="btn-cfg-reset" data-i18n="resetAll">Сбросить всё</button>
      <div class="btn-row">
        <button type="button" class="btn sm" id="btn-cfg-close" data-i18n="close">Закрыть</button>
        <button type="button" class="btn primary sm" id="btn-cfg-save" data-i18n="save">Сохранить</button>
      </div>
    </div>
  </div>
</dialog>

<div class="toast" id="toast" role="status" aria-live="polite" hidden>
  <span id="toast-msg"></span>
  <button type="button" id="toast-undo" data-i18n="undo" hidden>Отменить</button>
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

const LOCALES = { ru: 'ru-RU', en: 'en-GB', uk: 'uk-UA' };
const MOD_KEY = /Mac|iPhone|iPad/i.test(navigator.platform || '') ? '⌘' : 'Ctrl';
const plural = (loc) => {
  const rules = new Intl.PluralRules(loc);
  return (n, forms) => `${n} ${forms[rules.select(Number(n))] || forms.other || forms.many}`;
};
const plRu = plural('ru'), plEn = plural('en'), plUk = plural('uk');

const I18N = {
  ru: {
    langAuto: 'Язык: авто', ai: 'ИИ', detSkipped: 'не проверено', detDiag: 'Справочно', detNone: 'Не проверено', memNote: 'Модель учитывает последние 60 сообщений', source: 'Исходный текст',
    railLabel: 'Навигация', modeLabel: 'Режим работы', modeHumanizer: 'Хьюманайзер', modeChat: 'Чат',
    search: 'Поиск…', newItem: 'Создать', newText: 'Новый текст', newChat: 'Новый чат',
    rename: 'Переименовать', renamePrompt: 'Новое название', del: 'Удалить',
    nothingFound: 'Ничего не найдено', emptyTexts: 'Здесь появятся ваши тексты', emptyChats: 'Здесь появятся ваши чаты',
    nResults: (n) => plRu(n, { one: 'результат', few: 'результата', many: 'результатов' }),
    nMessages: (n) => plRu(n, { one: 'сообщение', few: 'сообщения', many: 'сообщений' }),
    connecting: 'Подключение…', ready: 'Готово к работе', noOllama: 'Нет связи с Ollama',
    settingsBtn: 'Настройки', settings: 'Настройки', updates: 'Обновления', updatesBtn: 'Обновления',
    check: 'Проверка', checkTitle: 'Проверить готовность к работе', checking: 'Проверка готовности…',
    checkOk: 'Всё готово к работе', checkBad: 'Есть проблемы. Подробности в журнале',
    theme: 'Тема', themeAuto: 'Авто', themeDark: 'Тёмная', themeLight: 'Светлая',
    themeSystem: 'Как в системе', themeDarkName: 'Тёмная', themeLightName: 'Светлая', uiLang: 'Язык интерфейса',
    toggleLeft: 'Показать или скрыть список', toggleRight: 'Показать или скрыть панель', titleLabel: 'Название',
    textLang: 'Язык текста', auto: 'Авто', model: 'Модель', noModels: 'Модели не найдены', gb: 'ГБ', noFilters: 'Без фильтров',
    pillDetectors: '9 детекторов', pillLocal: 'Локально', speed: (n) => `${n} слов/с`,
    replyWords: (n) => plRu(n, { one: 'слово', few: 'слова', many: 'слов' }),
    journal: 'Журнал', journalSearch: 'Поиск в журнале…', fAll: 'Все', fWarn: 'Предупреждения', fErr: 'Ошибки', journalEmpty: 'Записей пока нет',
    copy: 'Копировать', copied: 'Скопировано', copyFail: 'Не удалось', clear: 'Очистить', clearChat: 'Очистить чат', code: 'код',
    humBtn: 'Обработать', chatBtn: 'Отправить', onlyCheck: 'Только проверить', cancel: 'Отмена',
    phHum: () => `Вставьте или введите текст… (${MOD_KEY} + Enter)`, phChat: () => `Введите сообщение… (${MOD_KEY} + Enter)`,
    meta: (w, c) => `${plRu(w, { one: 'слово', few: 'слова', many: 'слов' })} · ${plRu(c, { one: 'символ', few: 'символа', many: 'символов' })}`,
    working: 'Обработка…', stopping: 'Останавливаю…', step: (a, b) => `Обработка, шаг ${a} из ${b}`, pass: (a, b) => `Обработка, проход ${a} (не больше ${b})`, fixStep: (a, b) => `Доработка, шаг ${a} из ${b}`,
    checkingText: 'Проверка текста…', writing: 'Модель отвечает…',
    inspector: 'Оценки и параметры', detectors: 'Детекторы', stClean: 'В норме', stDoubt: 'Выше нормы', stBad: 'Много ИИ',
    vNone: 'Нет данных', vPass: 'Пройдена', vFix: 'Доработать', vHigh: 'Много ИИ',
    advice: 'Рекомендации', adviceFix: 'Упростите отмеченные предложения или нажмите «Доработать».', adviceRun: 'Нажмите «Обработать», чтобы переписать отмеченные предложения.',
    resNotReady: 'Не готово',
    whyMeaning: 'Возможно, изменился смысл', whyDet: (n, v, m) => `${n}: ${v}% при норме до ${m}%`,
    whyNoDet: (x) => `Не выполнена обязательная проверка: ${x}`, whyParas: (a, b) => `Изменилось число абзацев: было ${a}, стало ${b}`,
    whyKept: (n) => `Осталось без обработки фрагментов: ${n}`, whyRhythm: 'Предложения слишком похожи по длине',
    whyAvg: (n) => `Предложения слишком длинные, в среднем слов: ${n}`, whyLong: (n) => `Есть слишком длинное предложение, слов: ${n}`, whyOther: 'Проверка не пройдена',
    meanTitle: 'Проверьте смысл', meanBefore: 'Было', meanAfter: 'Стало', meanCompare: 'Сравнить тексты', showMore: (n) => `Показать ещё ${n}`,
    adviceRepeat: 'Упростите отмеченные предложения в исходном тексте и обработайте его заново.',
    mNumLost: (x) => `Пропали числа: ${x}`, mNumNew: (x) => `Появились лишние числа: ${x}`, mNumOrder: (x) => `Изменился порядок чисел: ${x}`,
    mNameLost: (x) => `Пропали имена или названия: ${x}`, mNameNew: (x) => `Появились новые имена или названия: ${x}`, mNameOrder: 'Изменился порядок имён, участники могли поменяться ролями',
    mNegSwap: 'Отрицание могло измениться', mNegLost: 'Пропало отрицание', mNegNew: 'Появилось отрицание, которого не было',
    mOnlyLost: 'Пропало ограничение «только»', mOnlyNew: 'Появилось ограничение «только»', mApprox: 'Изменилась точность: «почти», «около»',
    mMin: 'Изменилась нижняя граница: «не менее»', mMax: 'Изменилась верхняя граница: «не более»', mMust: 'Изменилась обязательность: «должен», «нужно»', mMay: 'Изменилась степень уверенности: «может», «возможно»', mOther: 'Смысл мог измениться',
    ntcChats: (f) => `Файл истории повреждён, прежние чаты не открылись. Он сохранён в папке .style-editor под именем ${f}.`,
    ntcConfig: (f) => `Файл настроек повреждён, включены стандартные настройки. Он сохранён в папке .style-editor под именем ${f}.`,
    ntcMsgs: (c, n) => `Чат «${c}» длиннее ${n} сообщений. Самые старые удаляются из истории.`, ntcLimit: (n) => `Чатов больше ${n}. Самые старые удаляются из истории.`,
    updUnknown: (v) => `Доступно обновление до версии ${v}. Не удалось проверить, менялись ли файлы программы, поэтому автоматически оно не установится.`,
    updUnknownFail: 'Обновление не установлено: не удалось проверить, менялись ли файлы программы.', updMore: (n) => `и ещё ${n}`,
    resPass: 'Проверка пройдена', resFix: 'Стоит доработать', resHigh: 'Много признаков ИИ', resCancelled: 'Отменено', resFailed: 'Не удалось обработать',
    aiScore: (n) => `ИИ: ${n}%`,
    passes: (n) => plRu(n, { one: 'проход', few: 'прохода', many: 'проходов' }),
    tabText: 'Текст', tabSents: (n) => `По предложениям (${n})`, tabDiff: 'До и после', before: 'До', after: 'После',
    sentHint: 'Нажмите на предложение, чтобы увидеть оценку.', sentNone: 'Нет оценок по предложениям.',
    sentDetail: (i, p) => `Предложение ${i}, ИИ ${p}%`, sentClean: 'замечаний нет',
    repeat: 'Повторить', improve: 'Доработать', scores: 'Оценки детекторов', toHum: 'В Хьюманайзер', regen: 'Новый ответ',
    rLong: (n) => `длинное предложение, слов: ${n}`, rCliche: (x) => `шаблонные фразы: ${x}`, rThrees: 'перечисление ровно из трёх частей',
    rVocab: (x) => `слова, типичные для ИИ: ${x}`, rIng: 'оценочный оборот в конце', rOpening: 'шаблонное начало',
    rNotJust: 'оборот «не только, но и»', rExperts: 'ссылка на неназванных экспертов', rEmpty: 'фраза без содержания',
    rSales: 'рекламный тон', rMetaphor: 'избитая метафора', rNeural: (n) => `похоже на текст ИИ, ${n}%`, rOther: 'похоже на текст ИИ',
    heroHum: 'Вставьте текст, чтобы начать',
    heroChat: 'Чем помочь?',
    samplesHum: [
      ['Деловой текст (EN)', 'Our support team now answers most requests within two hours. Last spring the average wait was almost a day, mainly because every ticket passed through one shared inbox.'],
      ['Эссе (EN)', 'Public libraries still matter in a city where everyone carries a phone. They offer quiet rooms, free internet and staff who help people fill out job applications.'],
      ['Короткое сообщение', 'Мы перенесли встречу на четверг, потому что подрядчик пришлёт смету только в среду вечером. Начало в 10:00, адрес прежний.'],
    ],
    samplesChat: [
      ['Объяснить тему', 'Объясни простыми словами, как работает ипотека и из чего складывается переплата.'],
      ['Написать письмо', 'Напиши вежливое письмо арендодателю с просьбой починить отопление до конца недели.'],
      ['Составить план', 'Составь план подготовки к экзамену по истории на две недели, по часу в день.'],
    ],
    deleted: 'Удалено', undone: 'Восстановлено', undo: 'Отменить', saved: 'Сохранено', resetDone: 'Настройки сброшены',
    bridgeSent: 'Отправлено в Хьюманайзер', profileCopied: 'Настройки скопированы',
    style: 'Стиль ответов', stFree: 'Свободный', stCreative: 'Творческий', stExact: 'Точный', stAnalyst: 'Аналитик',
    advanced: 'Расширенные настройки', sysPrompt: 'Инструкция для модели', temp: 'Свобода ответов', topP: 'Разнообразие слов', topK: 'Слов на выбор', minP: 'Отсев редких слов',
    repPen: 'Штраф за повторы', ctx: 'Память разговора', maxLen: 'Длина ответа', seed: 'Повторяемость (0: случайно)', keep: 'Держать в памяти',
    saveDefault: 'Сохранить по умолчанию', reset: 'Сбросить', resetAll: 'Сбросить всё', close: 'Закрыть', save: 'Сохранить',
    sections: 'Разделы настроек', profiles: 'Профили', look: 'Внешний вид',
    syncName: 'Общие настройки', syncDesc: 'Одинаковые параметры для окна Verba и других программ',
    profWin: 'В окне Verba', profMcp: 'Для других программ', copyToMcp: 'Передать в другие программы', copyFromMcp: 'Взять из других программ',
    strict: 'Строгая проверка', strictDesc: 'Дополнительно учитывает признаки перефразирования',
    autoFix: 'Автоматическая доработка', autoFixDesc: 'Повторяет обработку, если проверка не пройдена',
    secProc: 'Обработка', secLimits: 'Допустимый результат детекторов, %',
    hipRounds: 'Проходов на текст (EN)', hipWave: 'Вариантов за попытку (EN)', hipMax: 'Попыток, не более (EN)', repairRounds: 'Циклов доработки',
    cv: 'Разнообразие длины предложений', maxW: 'Слов в предложении, не более', ollamaUrl: 'Адрес Ollama',
    hubModel: 'Модель по умолчанию', autoUpd: 'Проверять и устанавливать автоматически', autoUpdDesc: 'Новая версия загрузится при запуске Verba',
    updIdle: 'Проверка ещё не выполнялась.', updChecking: 'Проверяем обновления…', updCheckBtn: 'Проверить обновления', updApplyBtn: 'Установить обновление', updRestartBtn: 'Перезапустить Verba',
    updOffline: (v) => `Не удалось проверить обновления. Установлена версия ${v}.`,
    updDirty: (v) => `Доступно обновление до версии ${v}. Файлы программы изменены, поэтому автоматически оно не установится.`,
    updSame: (v) => `Доступно обновление версии ${v}.`, updNew: (a, b) => `Доступна версия ${b}. Установлена ${a}.`,
    updLatest: (v) => `Установлена последняя версия: ${v}.`, updReady: (v) => `Версия ${v} установлена. Перезапустите Verba, чтобы завершить обновление.`,
    updFail: 'Не удалось установить обновление. Попробуйте позже.', updDirtyFail: 'Обновление не установлено: файлы программы изменены.',
    open: 'Открыть', install: 'Обновить', later: 'Позже', loading: 'Загрузка…', restart: 'Перезапустить', retry: 'Повторить', restarting: 'Перезапуск…',
    eBusy: 'Дождитесь завершения текущей задачи', eLong: (n) => `Текст слишком длинный. Не более ${n} символов`, eEmpty: 'Введите текст',
    eOllama: 'Нет связи с Ollama. Запустите Ollama и повторите', eModel: 'Модель не найдена. Выберите другую в настройках',
    eVerba: 'Verba не отвечает. Запустите программу снова', eGeneric: 'Не удалось выполнить запрос. Подробности в журнале',
    logCancel: 'Останавливаю обработку', logUpdate: (v) => `Загружаю обновление ${v}`,
    eOption: 'Одна из настроек чата заполнена неверно', eAddress: 'Окно открыто с чужого адреса. Закройте его и запустите Verba снова',
    eRemote: 'Ollama должна работать на этом компьютере', eTimeout: 'Модель не ответила вовремя. Попробуйте ещё раз', eMemory: 'Не хватило памяти. Закройте лишние программы и попробуйте ещё раз',
    lgStart: (n) => `Начинаю обработку: ${plRu(n, { one: 'слово', few: 'слова', many: 'слов' })}`,
    lgDetOk: (d) => `Детектор ${d} готов`, lgDetNo: (d) => `Детектор ${d} недоступен`, lgScoreNo: 'Не удалось оценить исходный текст',
    lgFreed: 'Освободил память для модели', lgFreeNo: 'Не удалось освободить память от модели',
    lgPrepOk: 'Подготовил текст к обработке', lgPrepNo: 'Подготовка не понадобилась, беру исходный текст',
    lgSame: 'Вариант совпал с исходным текстом, пробую ещё раз', lgReject: 'Вариант не прошёл проверку, пробую ещё раз',
    lgVariant: (a, b) => `Подходящих вариантов: ${a} из ${b}`, lgPass: (n) => `Вариант готов, признаки ИИ: ${n}%`,
    lgPara: (n) => `Улучшил абзац, признаки ИИ: ${n}%`, lgSent: (n) => `Переписываю ${plRu(n, { one: 'предложение', few: 'предложения', many: 'предложений' })}, похожие на ИИ`, lgSentOk: (n) => `Предложения исправлены, признаки ИИ: ${n}%`,
    lgPartOk: (a, b) => `Часть ${a} из ${b} прошла проверку`, lgPartNo: (a, b) => `Часть ${a} из ${b} нужно доработать`,
    lgDocOk: 'Весь текст прошёл проверку', lgDocNo: 'Весь текст проверен, нужна доработка', lgRepair: (a, b) => `Дорабатываю отмеченные места: ${a} из ${b}`,
    lgFail: 'Обработка прервалась из-за ошибки', lgCancelled: 'Обработка остановлена', lgDetsNo: 'Не хватает детекторов, без них текст не проверить',
    lgChat: (m) => `Отвечает модель ${m}`, lgChatStop: 'Ответ остановлен',
    lgOllama: 'Ollama работает', lgModelOk: (l) => `Модель для ${l === 'en' ? 'английского' : 'русского и украинского'} установлена`, lgModelNo: (l) => `Модель для ${l === 'en' ? 'английского' : 'русского и украинского'} не установлена`,
    lgNoNet: 'Нет связи с GitHub, обновления не проверены', lgUpdLast: 'Установлена последняя версия', lgUpdDirty: 'Файлы Verba изменены, обновление пропущено',
    lgUpdDeps: 'Не удалось установить дополнения для обновления', lgUpdFail: 'Не удалось установить обновление', lgUpdDone: (v) => `Установлена версия ${v}, перезапустите Verba`,
    lgOther: 'Служебное сообщение', lgOtherWarn: 'Служебное предупреждение',
  },
  en: {
    langAuto: 'Language: auto', ai: 'AI', detSkipped: 'not checked', detDiag: 'For reference', detNone: 'Not checked', memNote: 'The model sees the last 60 messages', source: 'Source text',
    railLabel: 'Navigation', modeLabel: 'Mode', modeHumanizer: 'Humanizer', modeChat: 'Chat',
    search: 'Search…', newItem: 'New', newText: 'New text', newChat: 'New chat',
    rename: 'Rename', renamePrompt: 'New name', del: 'Delete',
    nothingFound: 'Nothing found', emptyTexts: 'Your texts will appear here', emptyChats: 'Your chats will appear here',
    nResults: (n) => plEn(n, { one: 'result', other: 'results' }),
    nMessages: (n) => plEn(n, { one: 'message', other: 'messages' }),
    connecting: 'Connecting…', ready: 'Ready', noOllama: 'Ollama is not running',
    settingsBtn: 'Settings', settings: 'Settings', updates: 'Updates', updatesBtn: 'Updates',
    check: 'Check', checkTitle: 'Check that everything is ready', checking: 'Checking…',
    checkOk: 'Everything is ready', checkBad: 'Some problems were found. See the log',
    theme: 'Theme', themeAuto: 'Auto', themeDark: 'Dark', themeLight: 'Light',
    themeSystem: 'Same as system', themeDarkName: 'Dark', themeLightName: 'Light', uiLang: 'Interface language',
    toggleLeft: 'Show or hide the list', toggleRight: 'Show or hide the panel', titleLabel: 'Name',
    textLang: 'Text language', auto: 'Auto', model: 'Model', noModels: 'No models found', gb: 'GB', noFilters: 'Unfiltered',
    pillDetectors: '9 detectors', pillLocal: 'Local', speed: (n) => `${n} words/s`,
    replyWords: (n) => plEn(n, { one: 'word', other: 'words' }),
    journal: 'Log', journalSearch: 'Search the log…', fAll: 'All', fWarn: 'Warnings', fErr: 'Errors', journalEmpty: 'No entries yet',
    copy: 'Copy', copied: 'Copied', copyFail: 'Copy failed', clear: 'Clear', clearChat: 'Clear chat', code: 'code',
    humBtn: 'Rewrite', chatBtn: 'Send', onlyCheck: 'Check only', cancel: 'Cancel',
    phHum: () => `Paste or type your text… (${MOD_KEY} + Enter)`, phChat: () => `Type a message… (${MOD_KEY} + Enter)`,
    meta: (w, c) => `${plEn(w, { one: 'word', other: 'words' })} · ${plEn(c, { one: 'character', other: 'characters' })}`,
    working: 'Rewriting…', stopping: 'Stopping…', step: (a, b) => `Rewriting, step ${a} of ${b}`, pass: (a, b) => `Rewriting, pass ${a} (up to ${b})`, fixStep: (a, b) => `Improving, step ${a} of ${b}`,
    checkingText: 'Checking the text…', writing: 'The model is replying…',
    inspector: 'Scores and options', detectors: 'Detectors', stClean: 'Within limit', stDoubt: 'Over limit', stBad: 'High AI',
    vNone: 'No data', vPass: 'Passed', vFix: 'Needs work', vHigh: 'High risk',
    advice: 'Suggestions', adviceFix: 'Simplify the marked sentences or press “Improve”.', adviceRun: 'Press “Rewrite” to rework the marked sentences.',
    resNotReady: 'Not ready',
    whyMeaning: 'The meaning may have changed', whyDet: (n, v, m) => `${n}: ${v}%, the limit is ${m}%`,
    whyNoDet: (x) => `A required check did not run: ${x}`, whyParas: (a, b) => `The number of paragraphs changed from ${a} to ${b}`,
    whyKept: (n) => `Fragments left unprocessed: ${n}`, whyRhythm: 'The sentences are too similar in length',
    whyAvg: (n) => `The sentences are too long, average words: ${n}`, whyLong: (n) => `One sentence is too long, words: ${n}`, whyOther: 'The check was not passed',
    meanTitle: 'Check the meaning', meanBefore: 'Before', meanAfter: 'After', meanCompare: 'Compare the texts', showMore: (n) => `Show ${n} more`,
    adviceRepeat: 'Simplify the marked sentences in the original text and process it again.',
    mNumLost: (x) => `Missing numbers: ${x}`, mNumNew: (x) => `Extra numbers: ${x}`, mNumOrder: (x) => `The order of numbers changed: ${x}`,
    mNameLost: (x) => `Missing names: ${x}`, mNameNew: (x) => `New names: ${x}`, mNameOrder: 'The order of names changed, so people may have swapped roles',
    mNegSwap: 'A negation may have changed', mNegLost: 'A negation is missing', mNegNew: 'A negation was added',
    mOnlyLost: 'The limit “only” is missing', mOnlyNew: 'The limit “only” was added', mApprox: 'The precision changed: “almost”, “about”',
    mMin: 'The lower limit changed: “at least”', mMax: 'The upper limit changed: “at most”', mMust: 'The obligation changed: “must”, “should”', mMay: 'The degree of certainty changed: “may”, “might”', mOther: 'The meaning may have changed',
    ntcChats: (f) => `The history file is damaged, so earlier chats did not open. It is saved in the .style-editor folder as ${f}.`,
    ntcConfig: (f) => `The settings file is damaged, so default settings are on. It is saved in the .style-editor folder as ${f}.`,
    ntcMsgs: (c, n) => `The chat “${c}” is longer than ${n} messages. The oldest ones are removed from history.`, ntcLimit: (n) => `There are more than ${n} chats. The oldest ones are removed from history.`,
    updUnknown: (v) => `Version ${v} is available. Verba could not check whether the program files were changed, so it will not install automatically.`,
    updUnknownFail: 'The update was not installed: Verba could not check whether the program files were changed.', updMore: (n) => `and ${n} more`,
    resPass: 'Check passed', resFix: 'Needs some work', resHigh: 'Many signs of AI', resCancelled: 'Cancelled', resFailed: 'Could not process the text',
    aiScore: (n) => `AI: ${n}%`,
    passes: (n) => plEn(n, { one: 'pass', other: 'passes' }),
    tabText: 'Text', tabSents: (n) => `By sentence (${n})`, tabDiff: 'Before and after', before: 'Before', after: 'After',
    sentHint: 'Click a sentence to see its score.', sentNone: 'No sentence scores.',
    sentDetail: (i, p) => `Sentence ${i}, AI ${p}%`, sentClean: 'no issues',
    repeat: 'Run again', improve: 'Improve', scores: 'Detector scores', toHum: 'To Humanizer', regen: 'New reply',
    rLong: (n) => `long sentence, words: ${n}`, rCliche: (x) => `stock phrases: ${x}`, rThrees: 'a list of exactly three items',
    rVocab: (x) => `words typical of AI: ${x}`, rIng: 'an evaluative “-ing” ending', rOpening: 'a stock opening',
    rNotJust: 'a “not just X, but Y” phrase', rExperts: 'unnamed experts', rEmpty: 'a phrase with no content',
    rSales: 'a sales tone', rMetaphor: 'a worn-out metaphor', rNeural: (n) => `reads like AI, ${n}%`, rOther: 'reads like AI',
    heroHum: 'Paste a text to begin',
    heroChat: 'How can I help?',
    samplesHum: [
      ['Business text', 'Our support team now answers most requests within two hours. Last spring the average wait was almost a day, mainly because every ticket passed through one shared inbox.'],
      ['Essay', 'Public libraries still matter in a city where everyone carries a phone. They offer quiet rooms, free internet and staff who help people fill out job applications.'],
      ['Short message', 'We moved the meeting to Thursday because the contractor will send the estimate on Wednesday evening. It starts at 10:00 at the same address.'],
    ],
    samplesChat: [
      ['Explain a topic', 'Explain in simple words how a mortgage works and what makes up the total interest.'],
      ['Write a letter', 'Write a polite letter asking my landlord to fix the heating by the end of the week.'],
      ['Make a plan', 'Make a two-week study plan for a history exam, one hour a day.'],
    ],
    deleted: 'Deleted', undone: 'Restored', undo: 'Undo', saved: 'Saved', resetDone: 'Settings reset',
    bridgeSent: 'Sent to Humanizer', profileCopied: 'Settings copied',
    style: 'Reply style', stFree: 'Open', stCreative: 'Creative', stExact: 'Precise', stAnalyst: 'Analyst',
    advanced: 'Advanced settings', sysPrompt: 'Instructions for the model', temp: 'Creativity', topP: 'Word variety', topK: 'Words to choose from', minP: 'Rare word filter',
    repPen: 'Repeat penalty', ctx: 'Conversation memory', maxLen: 'Reply length', seed: 'Repeatability (0: random)', keep: 'Keep in memory',
    saveDefault: 'Save as default', reset: 'Reset', resetAll: 'Reset all', close: 'Close', save: 'Save',
    sections: 'Settings sections', profiles: 'Profiles', look: 'Appearance',
    syncName: 'Shared settings', syncDesc: 'Same options for the Verba window and other apps',
    profWin: 'Verba window', profMcp: 'Other apps', copyToMcp: 'Copy to other apps', copyFromMcp: 'Copy from other apps',
    strict: 'Strict check', strictDesc: 'Also looks for signs of paraphrasing',
    autoFix: 'Automatic improvement', autoFixDesc: 'Runs again if the check is not passed',
    secProc: 'Processing', secLimits: 'Allowed detector score, %',
    hipRounds: 'Passes per text (EN)', hipWave: 'Variants per attempt (EN)', hipMax: 'Attempts, at most (EN)', repairRounds: 'Improvement cycles',
    cv: 'Sentence length variety', maxW: 'Words per sentence, at most', ollamaUrl: 'Ollama address',
    hubModel: 'Default model', autoUpd: 'Check and install automatically', autoUpdDesc: 'New versions download when Verba starts',
    updIdle: 'Not checked yet.', updChecking: 'Checking for updates…', updCheckBtn: 'Check for updates', updApplyBtn: 'Install update', updRestartBtn: 'Restart Verba',
    updOffline: (v) => `Could not check for updates. Installed version: ${v}.`,
    updDirty: (v) => `An update to version ${v} is available. The program files were changed, so it will not install automatically.`,
    updSame: (v) => `An update for version ${v} is available.`, updNew: (a, b) => `Version ${b} is available. Installed: ${a}.`,
    updLatest: (v) => `You have the latest version: ${v}.`, updReady: (v) => `Version ${v} is installed. Restart Verba to finish the update.`,
    updFail: 'Could not install the update. Try again later.', updDirtyFail: 'The update was not installed: the program files were changed.',
    open: 'Open', install: 'Update', later: 'Later', loading: 'Loading…', restart: 'Restart', retry: 'Try again', restarting: 'Restarting…',
    eBusy: 'Wait for the current task to finish', eLong: (n) => `The text is too long. The limit is ${n} characters`, eEmpty: 'Enter some text',
    eOllama: 'Ollama is not running. Start it and try again', eModel: 'Model not found. Choose another one in settings',
    eVerba: 'Verba is not responding. Start the program again', eGeneric: 'The request failed. See the log for details',
    logCancel: 'Stopping', logUpdate: (v) => `Downloading update ${v}`,
    eOption: 'One of the chat settings is not valid', eAddress: 'This window was opened from another address. Close it and start Verba again',
    eRemote: 'Ollama must run on this computer', eTimeout: 'The model did not answer in time. Try again', eMemory: 'Not enough memory. Close other apps and try again',
    lgStart: (n) => `Starting: ${plEn(n, { one: 'word', other: 'words' })}`,
    lgDetOk: (d) => `${d} detector is ready`, lgDetNo: (d) => `${d} detector is unavailable`, lgScoreNo: 'Could not score the original text',
    lgFreed: 'Freed memory for the model', lgFreeNo: 'Could not free the memory used by the model',
    lgPrepOk: 'Prepared the text', lgPrepNo: 'No preparation needed, using the original text',
    lgSame: 'The variant matched the original, trying again', lgReject: 'The variant did not pass the check, trying again',
    lgVariant: (a, b) => `Suitable variants: ${a} of ${b}`, lgPass: (n) => `Variant ready, signs of AI: ${n}%`,
    lgPara: (n) => `Improved a paragraph, signs of AI: ${n}%`, lgSent: (n) => `Rewriting ${plEn(n, { one: 'sentence that sounds', other: 'sentences that sound' })} like AI`, lgSentOk: (n) => `Sentences fixed, signs of AI: ${n}%`,
    lgPartOk: (a, b) => `Part ${a} of ${b} passed the check`, lgPartNo: (a, b) => `Part ${a} of ${b} needs more work`,
    lgDocOk: 'The whole text passed the check', lgDocNo: 'The whole text is checked and needs more work', lgRepair: (a, b) => `Improving the marked places: ${a} of ${b}`,
    lgFail: 'Processing stopped because of an error', lgCancelled: 'Processing stopped', lgDetsNo: 'Some detectors are missing, the text cannot be checked without them',
    lgChat: (m) => `${m} is replying`, lgChatStop: 'Reply stopped',
    lgOllama: 'Ollama is running', lgModelOk: (l) => `The model for ${l === 'en' ? 'English' : 'Russian and Ukrainian'} is installed`, lgModelNo: (l) => `The model for ${l === 'en' ? 'English' : 'Russian and Ukrainian'} is not installed`,
    lgNoNet: 'No connection to GitHub, updates not checked', lgUpdLast: 'You have the latest version', lgUpdDirty: 'Verba files were changed, update skipped',
    lgUpdDeps: 'Could not install add-ons for the update', lgUpdFail: 'Could not install the update', lgUpdDone: (v) => `Version ${v} installed, restart Verba`,
    lgOther: 'Service message', lgOtherWarn: 'Service warning',
  },
  uk: {
    langAuto: 'Мова: авто', ai: 'ШІ', detSkipped: 'не перевірено', detDiag: 'Довідково', detNone: 'Не перевірено', memNote: 'Модель враховує останні 60 повідомлень', source: 'Початковий текст',
    railLabel: 'Навігація', modeLabel: 'Режим роботи', modeHumanizer: 'Г’юманайзер', modeChat: 'Чат',
    search: 'Пошук…', newItem: 'Створити', newText: 'Новий текст', newChat: 'Новий чат',
    rename: 'Перейменувати', renamePrompt: 'Нова назва', del: 'Видалити',
    nothingFound: 'Нічого не знайдено', emptyTexts: 'Тут з’являться ваші тексти', emptyChats: 'Тут з’являться ваші чати',
    nResults: (n) => plUk(n, { one: 'результат', few: 'результати', many: 'результатів' }),
    nMessages: (n) => plUk(n, { one: 'повідомлення', few: 'повідомлення', many: 'повідомлень' }),
    connecting: 'Підключення…', ready: 'Готово до роботи', noOllama: 'Немає зв’язку з Ollama',
    settingsBtn: 'Налаштування', settings: 'Налаштування', updates: 'Оновлення', updatesBtn: 'Оновлення',
    check: 'Перевірка', checkTitle: 'Перевірити готовність до роботи', checking: 'Перевірка готовності…',
    checkOk: 'Усе готово до роботи', checkBad: 'Є проблеми. Подробиці в журналі',
    theme: 'Тема', themeAuto: 'Авто', themeDark: 'Темна', themeLight: 'Світла',
    themeSystem: 'Як у системі', themeDarkName: 'Темна', themeLightName: 'Світла', uiLang: 'Мова інтерфейсу',
    toggleLeft: 'Показати або сховати список', toggleRight: 'Показати або сховати панель', titleLabel: 'Назва',
    textLang: 'Мова тексту', auto: 'Авто', model: 'Модель', noModels: 'Моделі не знайдено', gb: 'ГБ', noFilters: 'Без фільтрів',
    pillDetectors: '9 детекторів', pillLocal: 'Локально', speed: (n) => `${n} слів/с`,
    replyWords: (n) => plUk(n, { one: 'слово', few: 'слова', many: 'слів' }),
    journal: 'Журнал', journalSearch: 'Пошук у журналі…', fAll: 'Усі', fWarn: 'Попередження', fErr: 'Помилки', journalEmpty: 'Записів поки немає',
    copy: 'Копіювати', copied: 'Скопійовано', copyFail: 'Не вдалося', clear: 'Очистити', clearChat: 'Очистити чат', code: 'код',
    humBtn: 'Обробити', chatBtn: 'Надіслати', onlyCheck: 'Лише перевірити', cancel: 'Скасувати',
    phHum: () => `Вставте або введіть текст… (${MOD_KEY} + Enter)`, phChat: () => `Введіть повідомлення… (${MOD_KEY} + Enter)`,
    meta: (w, c) => `${plUk(w, { one: 'слово', few: 'слова', many: 'слів' })} · ${plUk(c, { one: 'символ', few: 'символи', many: 'символів' })}`,
    working: 'Обробка…', stopping: 'Зупиняю…', step: (a, b) => `Обробка, крок ${a} з ${b}`, pass: (a, b) => `Обробка, прохід ${a} (не більше ${b})`, fixStep: (a, b) => `Доопрацювання, крок ${a} з ${b}`,
    checkingText: 'Перевірка тексту…', writing: 'Модель відповідає…',
    inspector: 'Оцінки та параметри', detectors: 'Детектори', stClean: 'У нормі', stDoubt: 'Вище норми', stBad: 'Багато ШІ',
    vNone: 'Немає даних', vPass: 'Пройдено', vFix: 'Доопрацювати', vHigh: 'Багато ШІ',
    advice: 'Рекомендації', adviceFix: 'Спростіть позначені речення або натисніть «Доопрацювати».', adviceRun: 'Натисніть «Обробити», щоб переписати позначені речення.',
    resNotReady: 'Не готово',
    whyMeaning: 'Можливо, змінився зміст', whyDet: (n, v, m) => `${n}: ${v}% за норми до ${m}%`,
    whyNoDet: (x) => `Не виконано обов’язкову перевірку: ${x}`, whyParas: (a, b) => `Змінилася кількість абзаців: було ${a}, стало ${b}`,
    whyKept: (n) => `Залишилося без обробки фрагментів: ${n}`, whyRhythm: 'Речення надто схожі за довжиною',
    whyAvg: (n) => `Речення надто довгі, у середньому слів: ${n}`, whyLong: (n) => `Є надто довге речення, слів: ${n}`, whyOther: 'Перевірку не пройдено',
    meanTitle: 'Перевірте зміст', meanBefore: 'Було', meanAfter: 'Стало', meanCompare: 'Порівняти тексти', showMore: (n) => `Показати ще ${n}`,
    adviceRepeat: 'Спростіть позначені речення у вихідному тексті та обробіть його знову.',
    mNumLost: (x) => `Зникли числа: ${x}`, mNumNew: (x) => `З’явилися зайві числа: ${x}`, mNumOrder: (x) => `Змінився порядок чисел: ${x}`,
    mNameLost: (x) => `Зникли імена або назви: ${x}`, mNameNew: (x) => `З’явилися нові імена або назви: ${x}`, mNameOrder: 'Змінився порядок імен, учасники могли помінятися ролями',
    mNegSwap: 'Заперечення могло змінитися', mNegLost: 'Зникло заперечення', mNegNew: 'З’явилося заперечення, якого не було',
    mOnlyLost: 'Зникло обмеження «лише»', mOnlyNew: 'З’явилося обмеження «лише»', mApprox: 'Змінилася точність: «майже», «близько»',
    mMin: 'Змінилася нижня межа: «не менше»', mMax: 'Змінилася верхня межа: «не більше»', mMust: 'Змінилася обов’язковість: «повинен», «потрібно»', mMay: 'Змінився ступінь упевненості: «може», «можливо»', mOther: 'Зміст міг змінитися',
    ntcChats: (f) => `Файл історії пошкоджено, попередні чати не відкрилися. Його збережено в папці .style-editor під назвою ${f}.`,
    ntcConfig: (f) => `Файл налаштувань пошкоджено, увімкнено стандартні налаштування. Його збережено в папці .style-editor під назвою ${f}.`,
    ntcMsgs: (c, n) => `Чат «${c}» довший за ${n} повідомлень. Найстаріші видаляються з історії.`, ntcLimit: (n) => `Чатів більше ніж ${n}. Найстаріші видаляються з історії.`,
    updUnknown: (v) => `Доступне оновлення до версії ${v}. Не вдалося перевірити, чи змінювалися файли програми, тому автоматично воно не встановиться.`,
    updUnknownFail: 'Оновлення не встановлено: не вдалося перевірити, чи змінювалися файли програми.', updMore: (n) => `і ще ${n}`,
    resPass: 'Перевірку пройдено', resFix: 'Варто доопрацювати', resHigh: 'Багато ознак ШІ', resCancelled: 'Скасовано', resFailed: 'Не вдалося обробити',
    aiScore: (n) => `ШІ: ${n}%`,
    passes: (n) => plUk(n, { one: 'прохід', few: 'проходи', many: 'проходів' }),
    tabText: 'Текст', tabSents: (n) => `За реченнями (${n})`, tabDiff: 'До і після', before: 'До', after: 'Після',
    sentHint: 'Натисніть на речення, щоб побачити оцінку.', sentNone: 'Немає оцінок за реченнями.',
    sentDetail: (i, p) => `Речення ${i}, ШІ ${p}%`, sentClean: 'зауважень немає',
    repeat: 'Повторити', improve: 'Доопрацювати', scores: 'Оцінки детекторів', toHum: 'У Г’юманайзер', regen: 'Нова відповідь',
    rLong: (n) => `довге речення, слів: ${n}`, rCliche: (x) => `шаблонні фрази: ${x}`, rThrees: 'перелік рівно з трьох частин',
    rVocab: (x) => `слова, типові для ШІ: ${x}`, rIng: 'оцінний зворот наприкінці', rOpening: 'шаблонний початок',
    rNotJust: 'зворот «не лише, а й»', rExperts: 'посилання на неназваних експертів', rEmpty: 'фраза без змісту',
    rSales: 'рекламний тон', rMetaphor: 'заяложена метафора', rNeural: (n) => `схоже на текст ШІ, ${n}%`, rOther: 'схоже на текст ШІ',
    heroHum: 'Вставте текст, щоб почати',
    heroChat: 'Чим допомогти?',
    samplesHum: [
      ['Діловий текст (EN)', 'Our support team now answers most requests within two hours. Last spring the average wait was almost a day, mainly because every ticket passed through one shared inbox.'],
      ['Есе (EN)', 'Public libraries still matter in a city where everyone carries a phone. They offer quiet rooms, free internet and staff who help people fill out job applications.'],
      ['Коротке повідомлення', 'Ми перенесли зустріч на четвер, бо підрядник надішле кошторис лише в середу ввечері. Початок о 10:00, адреса та сама.'],
    ],
    samplesChat: [
      ['Пояснити тему', 'Поясни простими словами, як працює іпотека і з чого складається переплата.'],
      ['Написати листа', 'Напиши ввічливого листа орендодавцю з проханням полагодити опалення до кінця тижня.'],
      ['Скласти план', 'Склади план підготовки до іспиту з історії на два тижні, по годині на день.'],
    ],
    deleted: 'Видалено', undone: 'Відновлено', undo: 'Повернути', saved: 'Збережено', resetDone: 'Налаштування скинуто',
    bridgeSent: 'Надіслано в Г’юманайзер', profileCopied: 'Налаштування скопійовано',
    style: 'Стиль відповідей', stFree: 'Вільний', stCreative: 'Творчий', stExact: 'Точний', stAnalyst: 'Аналітик',
    advanced: 'Розширені налаштування', sysPrompt: 'Інструкція для моделі', temp: 'Свобода відповідей', topP: 'Різноманітність слів', topK: 'Слів на вибір', minP: 'Відсів рідкісних слів',
    repPen: 'Штраф за повтори', ctx: 'Пам’ять розмови', maxLen: 'Довжина відповіді', seed: 'Повторюваність (0: випадково)', keep: 'Тримати в пам’яті',
    saveDefault: 'Зберегти як типові', reset: 'Скинути', resetAll: 'Скинути все', close: 'Закрити', save: 'Зберегти',
    sections: 'Розділи налаштувань', profiles: 'Профілі', look: 'Вигляд',
    syncName: 'Спільні налаштування', syncDesc: 'Однакові параметри для вікна Verba та інших програм',
    profWin: 'У вікні Verba', profMcp: 'Для інших програм', copyToMcp: 'Передати в інші програми', copyFromMcp: 'Взяти з інших програм',
    strict: 'Сувора перевірка', strictDesc: 'Додатково враховує ознаки перефразування',
    autoFix: 'Автоматичне доопрацювання', autoFixDesc: 'Повторює обробку, якщо перевірку не пройдено',
    secProc: 'Обробка', secLimits: 'Допустимий результат детекторів, %',
    hipRounds: 'Проходів на текст (EN)', hipWave: 'Варіантів за спробу (EN)', hipMax: 'Спроб, не більше (EN)', repairRounds: 'Циклів доопрацювання',
    cv: 'Різноманітність довжини речень', maxW: 'Слів у реченні, не більше', ollamaUrl: 'Адреса Ollama',
    hubModel: 'Типова модель', autoUpd: 'Перевіряти та встановлювати автоматично', autoUpdDesc: 'Нова версія завантажиться під час запуску Verba',
    updIdle: 'Перевірку ще не виконано.', updChecking: 'Перевіряємо оновлення…', updCheckBtn: 'Перевірити оновлення', updApplyBtn: 'Встановити оновлення', updRestartBtn: 'Перезапустити Verba',
    updOffline: (v) => `Не вдалося перевірити оновлення. Встановлено версію ${v}.`,
    updDirty: (v) => `Доступне оновлення до версії ${v}. Файли програми змінено, тому автоматично воно не встановиться.`,
    updSame: (v) => `Доступне оновлення версії ${v}.`, updNew: (a, b) => `Доступна версія ${b}. Встановлено ${a}.`,
    updLatest: (v) => `Встановлено останню версію: ${v}.`, updReady: (v) => `Версію ${v} встановлено. Перезапустіть Verba, щоб завершити оновлення.`,
    updFail: 'Не вдалося встановити оновлення. Спробуйте пізніше.', updDirtyFail: 'Оновлення не встановлено: файли програми змінено.',
    open: 'Відкрити', install: 'Оновити', later: 'Пізніше', loading: 'Завантаження…', restart: 'Перезапустити', retry: 'Повторити', restarting: 'Перезапуск…',
    eBusy: 'Дочекайтеся завершення поточного завдання', eLong: (n) => `Текст задовгий. Не більше ${n} символів`, eEmpty: 'Введіть текст',
    eOllama: 'Немає зв’язку з Ollama. Запустіть Ollama та повторіть', eModel: 'Модель не знайдено. Виберіть іншу в налаштуваннях',
    eVerba: 'Verba не відповідає. Запустіть програму знову', eGeneric: 'Не вдалося виконати запит. Подробиці в журналі',
    logCancel: 'Зупиняю обробку', logUpdate: (v) => `Завантажую оновлення ${v}`,
    eOption: 'Одне з налаштувань чату заповнене неправильно', eAddress: 'Вікно відкрите з чужої адреси. Закрийте його й запустіть Verba знову',
    eRemote: 'Ollama має працювати на цьому комп’ютері', eTimeout: 'Модель не відповіла вчасно. Спробуйте ще раз', eMemory: 'Не вистачило пам’яті. Закрийте зайві програми й спробуйте ще раз',
    lgStart: (n) => `Починаю обробку: ${plUk(n, { one: 'слово', few: 'слова', many: 'слів' })}`,
    lgDetOk: (d) => `Детектор ${d} готовий`, lgDetNo: (d) => `Детектор ${d} недоступний`, lgScoreNo: 'Не вдалося оцінити початковий текст',
    lgFreed: 'Звільнив пам’ять для моделі', lgFreeNo: 'Не вдалося звільнити пам’ять від моделі',
    lgPrepOk: 'Підготував текст до обробки', lgPrepNo: 'Підготовка не знадобилася, беру початковий текст',
    lgSame: 'Варіант збігся з початковим текстом, пробую ще раз', lgReject: 'Варіант не пройшов перевірку, пробую ще раз',
    lgVariant: (a, b) => `Вдалих варіантів: ${a} з ${b}`, lgPass: (n) => `Варіант готовий, ознаки ШІ: ${n}%`,
    lgPara: (n) => `Покращив абзац, ознаки ШІ: ${n}%`, lgSent: (n) => `Переписую ${plUk(n, { one: 'речення', few: 'речення', many: 'речень' })}, схожі на ШІ`, lgSentOk: (n) => `Речення виправлено, ознаки ШІ: ${n}%`,
    lgPartOk: (a, b) => `Частина ${a} з ${b} пройшла перевірку`, lgPartNo: (a, b) => `Частину ${a} з ${b} треба доопрацювати`,
    lgDocOk: 'Увесь текст пройшов перевірку', lgDocNo: 'Увесь текст перевірено, потрібне доопрацювання', lgRepair: (a, b) => `Доопрацьовую позначені місця: ${a} з ${b}`,
    lgFail: 'Обробка перервалася через помилку', lgCancelled: 'Обробку зупинено', lgDetsNo: 'Бракує детекторів, без них текст не перевірити',
    lgChat: (m) => `Відповідає модель ${m}`, lgChatStop: 'Відповідь зупинено',
    lgOllama: 'Ollama працює', lgModelOk: (l) => `Модель для ${l === 'en' ? 'англійської' : 'російської та української'} встановлено`, lgModelNo: (l) => `Модель для ${l === 'en' ? 'англійської' : 'російської та української'} не встановлено`,
    lgNoNet: 'Немає зв’язку з GitHub, оновлення не перевірено', lgUpdLast: 'Встановлено останню версію', lgUpdDirty: 'Файли Verba змінено, оновлення пропущено',
    lgUpdDeps: 'Не вдалося встановити доповнення для оновлення', lgUpdFail: 'Не вдалося встановити оновлення', lgUpdDone: (v) => `Встановлено версію ${v}, перезапустіть Verba`,
    lgOther: 'Службове повідомлення', lgOtherWarn: 'Службове попередження',
  }
};

let appConfig = { sync_profiles: true, auto_update: true, ui_language: 'ru', theme: 'system', chat: {}, mcp: {}, chat_hub: {} };
let editingProfile = 'chat';
let installedModels = [];
let chats = [];
let activeMode = 'humanizer';
let activeChatId = null;
let isBusy = false;
let busyTimer = 0;
let lastDeletedChat = null;
let toastTimer = null;
let consoleLogs = [];
let consoleFilter = 'ALL';
let consoleErrCount = 0;
let lastSentMsg = '';
let copySeq = 0;
let lastUpdateInfo = null;
let updateReadyVersion = null;
let lastHealth = null;
let lastSpeed = null;
let renderedLang = null;

const t = (k, ...args) => {
  const v = (I18N[appConfig.ui_language] || I18N.ru)[k] ?? I18N.ru[k] ?? k;
  return typeof v === 'function' ? v(...args) : v;
};

/* ---------- Text helpers ---------- */
const DEFAULT_TITLES = new Set(['', 'Без названия', 'Новый хьюманайзер', 'Новый локальный чат',
  ...Object.values(I18N).flatMap((d) => [d.newText, d.newChat])]);
function displayTitle(c) {
  const title = String((c && c.title) || '').trim();
  return DEFAULT_TITLES.has(title) ? t(c && c.mode === 'chat' ? 'newChat' : 'newText') : title;
}

function autoTitle(text) {
  const s = String(text || '').replace(/\s+/g, ' ').trim();
  if (s.length <= 44) return s;
  const cut = s.slice(0, 44);
  return (cut.lastIndexOf(' ') > 20 ? cut.slice(0, cut.lastIndexOf(' ')) : cut).replace(/[\s,;:.-]+$/, '') + '…';
}

function shortModel(name) {
  return String(name || '').split('/').pop().replace(/:latest$/, '').replace(/(-i1)?-GGUF(:.*)?$/i, '');
}

function errKey(raw) {
  const s = String(raw || '');
  if (/another job/i.test(s)) return ['eBusy'];
  const lim = s.match(/exceeds\D*(\d+)/i);
  if (lim) return ['eLong', lim[1]];
  if (/cannot be empty/i.test(s)) return ['eEmpty'];
  if (/invalid options?\b/i.test(s)) return ['eOption'];
  if (/Remote ollama_base_url/i.test(s)) return ['eRemote'];
  if (/^Forbidden|Content-Type must/i.test(s)) return ['eAddress'];
  if (/out of memory|requires more system memory/i.test(s)) return ['eMemory'];
  if (/timed? ?out/i.test(s)) return ['eTimeout'];
  if (/HTTP 404|model .*not found/i.test(s)) return ['eModel'];
  if (/Failed to fetch|NetworkError|Load failed/i.test(s)) return ['eVerba'];
  if (/ollama|11434|connection refused|urlopen/i.test(s)) return ['eOllama'];
  return ['eGeneric'];
}
const errText = (raw) => t(...errKey(raw));

/* ---------- Motion ---------- */
const calm = matchMedia('(prefers-reduced-motion: reduce)');
// Plays a one-off entrance; the class goes away so a later redraw does not replay it.
function play(el, cls) {
  if (!el || !el.isConnected || calm.matches) return;
  el.classList.remove(cls); void el.offsetWidth; el.classList.add(cls);
  clearTimeout(el[cls]); el[cls] = setTimeout(() => el.classList.remove(cls), 1400);
}
function stagger(box) { [...box.children].forEach((el, i) => el.style.setProperty('--i', Math.min(i, 9))); }
function withCrossfade(change) {
  if (calm.matches || document.hidden || !document.startViewTransition) { change(); return; }
  const vt = document.startViewTransition(change);
  vt.ready.catch(() => {}); vt.finished.catch(() => {});
}
let countRun = 0;
function countTo(el, value, suffix) {
  const run = ++countRun, done = () => { if (run === countRun) el.textContent = value + suffix; };
  if (calm.matches || document.hidden || !(value > 0)) { done(); return; }
  const from = performance.now(), whole = Number.isInteger(value);
  const step = (now) => {
    if (run !== countRun) return;
    const k = Math.min(1, (now - from) / 700), v = value * (1 - (1 - k) ** 3);
    if (k >= 1) { done(); return; }
    el.textContent = (whole ? Math.round(v) : v.toFixed(1)) + suffix; requestAnimationFrame(step);
  };
  requestAnimationFrame(step); setTimeout(() => { if (run === countRun && document.hidden) { countRun++; el.textContent = value + suffix; } }, 900);
}
let progressNow = 0;
function setProgress(pct) { progressNow = pct; $('progress-fill').style.setProperty('--p', pct / 100); }
function setProgressText(text) {
  const el = $('progress-text');
  if (el.textContent === text) return;
  el.textContent = text; play(el, 'a-fade');
}
function placeModeThumb() {
  const btn = document.querySelector('.mode-btn.active'), box = btn.parentElement;
  if (!btn.offsetWidth) return;
  box.style.setProperty('--x', btn.offsetLeft + 'px'); box.style.setProperty('--w', btn.offsetWidth + 'px');
  if (!box.classList.contains('ready')) requestAnimationFrame(() => box.classList.add('ready'));
}

function failNote(res) {
  return ((res && res.detector_notes) || []).find((n) => /^ОШИБКА:/.test(String(n))) || '';
}

/* ---------- Readiness ---------- */
const meaningOf = (res) => (Array.isArray(res && res.meaning_warnings) ? res.meaning_warnings.filter(Boolean) : []);
// A text is green only when the server passed it: a green light alone is not enough.
function lightOf(res) {
  if (failNote(res)) return 'red';
  if (res.status === 'CANCELLED') return 'yellow';
  const light = res.traffic_light || (res.status === 'READY' ? 'green' : 'yellow');
  const blocked = meaningOf(res).length > 0 || (res.isCheckOnly ? res.passed === false : !!res.status && res.status !== 'READY');
  return light === 'green' && blocked ? 'yellow' : light;
}

// These two are shown for reference only: they never decide whether a text passes.
const isDiagDet = (key) => key === 'mage' || key === 'fast_detectgpt';
// Short English texts (under 80 words) are checked by fewer detectors, as in server.py.
const isShortEn = (res) => typeof (res.all_detectors || {}).xlm !== 'number' && String(res.text || '').trim().split(/\s+/).length < 80;
function detectorDefs(res) {
  const p = appConfig.chat || {};
  return [
    ['desklib', 'Desklib', p.target_desklib_pct ?? 18],
    ['raid_mage', 'RAID+MAGE', res && isShortEn(res) ? 20 : p.target_raid_mage_pct ?? 15],
    ['superannotate', 'SuperAnnotate', p.target_superannotate_pct ?? 25],
    ['mage', 'MAGE', p.target_mage_pct ?? 25],
    ['radar', 'RADAR', p.target_radar_pct ?? 30],
    ['modernbert', 'ModernBERT', p.target_modernbert_pct ?? 25],
    ['roberta', 'RoBERTa', p.target_roberta_pct ?? 25],
    ['fast_detectgpt', 'Fast-DetectGPT', p.target_fast_detectgpt_pct ?? 35],
    ['xlm', 'XLM-RoBERTa (RU/UK)', p.target_ai_pct_ru_uk ?? 10],
  ];
}

const NOTE_REASONS = [
  [/детектор\S*\s+недоступ\S*\s*[:(]\s*([^).]+)/i, 'whyNoDet'], [/абзацев: было (\d+), стало (\d+)/i, 'whyParas'],
  [/ритм предложений слишком ровный/i, 'whyRhythm'], [/слишком длинные в среднем \((\d+)/i, 'whyAvg'], [/слишком длинное предложение \((\d+)/i, 'whyLong'],
];
function notReadyReasons(res) {
  const out = [];
  if (meaningOf(res).length) out.push(t('whyMeaning'));
  const dets = res.all_detectors || {};
  const short = isShortEn(res);
  const strict = !short && (appConfig.chat || {}).strict_paraphrase_gate !== false;
  for (const [key, label, max] of detectorDefs(res)) {
    if (isDiagDet(key) || (short && key === 'desklib') || (!strict && (key === 'radar' || key === 'modernbert'))) continue;
    if (typeof dets[key] === 'number' && dets[key] > max) out.push(t('whyDet', label, dets[key], max));
  }
  for (const note of [].concat(res.detector_notes || [], res.repair_instructions || [])) {
    for (const [re, key] of NOTE_REASONS) { const m = String(note).match(re); if (m) out.push(t(key, ...m.slice(1))); }
  }
  if ((res.kept_original || []).length) out.push(t('whyKept', res.kept_original.length));
  if (!out.length && !res.isCheckOnly) out.push(t('whyOther'));
  return [...new Set(out)];
}

const MEANING = [
  [/^пропали числа:\s*(.+)/i, 'mNumLost'], [/^появились лишние числа:\s*(.+)/i, 'mNumNew'], [/^изменился порядок чисел:\s*(.+)/i, 'mNumOrder'],
  [/^пропали имена\S*:\s*(.+)/i, 'mNameLost'], [/^появились \S+ имена\S*:\s*(.+)/i, 'mNameNew'], [/^изменился порядок им/i, 'mNameOrder'],
  [/^возможна смена отрицания/i, 'mNegSwap'], [/^потеряно отрицание/i, 'mNegLost'], [/^появилось лишнее отрицание/i, 'mNegNew'],
  [/^потеряно ограничение/i, 'mOnlyLost'], [/^появилось лишнее ограничение/i, 'mOnlyNew'], [/^изменилось приближение/i, 'mApprox'],
  [/^изменилась нижняя граница/i, 'mMin'], [/^изменилась верхняя граница/i, 'mMax'], [/^изменилась обязательность/i, 'mMust'], [/^изменилась модальность/i, 'mMay'],
];
function meaningReason(raw) {
  const s = String(raw || '').trim();
  for (const [re, key] of MEANING) { const m = s.match(re); if (m) return t(key, (m[1] || '').replaceAll('->', '→')); }
  return s && renderedLang === 'ru' ? s[0].toUpperCase() + s.slice(1) : t('mOther');
}
function renderMeaning(items, sourceText, onCompare) {
  const box = document.createElement('section'); box.className = 'meaning';
  const h = document.createElement('h3'); h.textContent = t('meanTitle'); box.append(h);
  const add = (w) => {
    const item = document.createElement('div'); item.className = 'meaning-item';
    const why = document.createElement('div'); why.className = 'meaning-why'; why.textContent = meaningReason(w.reason); item.append(why);
    const a = String(w.original || '').trim(), b = String(w.rewritten || '').trim();
    // For whole-text findings the server sends only the first 200 characters, which do not show the place.
    const wholeText = [...String(w.original || '')].length >= 200 && String(sourceText || '').trim().startsWith(a);
    if ((a || b) && !wholeText) {
      const dl = document.createElement('dl');
      for (const [key, text] of [['meanBefore', a], ['meanAfter', b]]) {
        const dt = document.createElement('dt'); dt.textContent = t(key);
        const dd = document.createElement('dd'); dd.textContent = text || '—';
        dl.append(dt, dd);
      }
      item.append(dl);
    }
    if (wholeText && onCompare) item.append(makeBtn('btn sm', t('meanCompare'), onCompare));
    box.append(item);
  };
  items.slice(0, 4).forEach(add);
  if (items.length > 4) {
    const more = makeBtn('btn sm quiet', t('showMore', items.length - 4), () => { more.remove(); items.slice(4).forEach(add); });
    box.append(more);
  }
  return box;
}

/* ---------- Storage notices ---------- */
const notices = [];
function renderNotices() {
  const box = $('notices'); box.textContent = '';
  for (const n of notices.filter((x) => !x.closed)) {
    const row = document.createElement('div'); row.className = 'notice';
    const text = document.createElement('span'); text.textContent = t(n.key, ...n.args);
    if (!n.shown) { n.shown = true; row.classList.add('a-rise'); }
    row.append(icon('alert'), text, makeBtn('btn sm quiet', t('close'), () => { n.closed = true; renderNotices(); }));
    box.append(row);
  }
}
function addNotice(key, ...args) {
  const id = JSON.stringify([key, ...args]);
  if (notices.some((n) => n.id === id)) return;
  notices.push({ id, key, args, closed: false });
  renderNotices();
}
function noteStorage(data) {
  if (!data) return;
  if (data.corrupted_backup) addNotice('ntcChats', String(data.corrupted_backup));
  for (const raw of Array.isArray(data.warnings) ? data.warnings : []) {
    const s = String(raw);
    addLog('WARN', s);
    let m;
    if ((m = s.match(/^Чат «([\s\S]*)» превысил лимит (\d+)/))) addNotice('ntcMsgs', m[1], m[2]);
    else if ((m = s.match(/^Превышен лимит (\d+) чатов/))) addNotice('ntcLimit', m[1]);
    else if ((m = s.match(/^Повреждённый файл чатов сохранён как (.+?)\.?$/))) addNotice('ntcChats', m[1]);
  }
}

function waveOf(p) {
  const m = String(p.message || '').match(/wave (\d+)\/(\d+) part (\d+)\/(\d+) traj (\d+)\/(\d+)(?: round (\d+)\/(\d+))?/);
  if (!m) return null;
  const [n, max, part, parts, traj, trajs, round, rounds] = m.slice(1).map((x) => Number(x) || 1);
  const inTraj = Math.min(1, (round - 1) / rounds);
  const inWave = (part - 1 + (traj - 1 + inTraj) / trajs) / parts;
  return { n, max, share: (n - 1 + inWave) / max };
}

function progressPercent(p) {
  const wave = waveOf(p);
  const share = wave ? wave.share : (Number(p.current) || 0) / Math.max(1, Number(p.total) || 0);
  return Math.min(98, Math.max(6, Math.round(share * 100)));
}

function progressText(p) {
  const fix = String(p.message || '').match(/^Auto-repair\D*(\d+)\/(\d+)/i);
  if (fix) return t('fixStep', fix[1], fix[2]);
  const wave = waveOf(p);
  if (wave) return t('pass', wave.n, wave.max);
  const total = Math.round(Number(p.total) || 0);
  if (total < 1) return t('working');
  return t('step', Math.min(total, Math.max(1, Math.round(Number(p.current) || 0))), total);
}

const REASONS = [
  [/^Длинное предложение \((\d+)/, 'rLong'], [/^AI-клише:\s*(.+)/, 'rCliche'], [/^Everything in threes/i, 'rThrees'],
  [/^AI Vocab:\s*(.+)/i, 'rVocab'], [/^Хвост -ing/, 'rIng'], [/^Шаблонный AI-зачин/, 'rOpening'], [/Not just X/i, 'rNotJust'],
  [/Phantom Experts/i, 'rExperts'], [/Empty Commentary/i, 'rEmpty'], [/Sales-Pitch/i, 'rSales'], [/Formulaic Metaphor/i, 'rMetaphor'],
  [/^Нейродетектор\D*(\d+)%/, 'rNeural'],
];
function reasonText(raw) {
  const s = String(raw || '');
  if (/^(RAID\+MAGE|RoBERTa|RADAR|XLM-RoBERTa): \d+%/.test(s)) return s;
  for (const [re, key] of REASONS) { const m = s.match(re); if (m) return t(key, m[1]); }
  return t('rOther');
}
const reasonList = (s) => [...new Set((s.reasons || []).map(reasonText))].join('; ');

function buildAdvice(res) {
  if (!res || failNote(res) || res.status === 'CANCELLED' || lightOf(res) === 'green') return '';
  const rank = { red: 0, yellow: 1 };
  const marked = (res.sentence_audit || []).filter((s) => s.grade in rank).sort((a, b) => rank[a.grade] - rank[b.grade]).slice(0, 4);
  if (!marked.length) return '';
  const cut = (x) => (x.length > 90 ? x.slice(0, 88).trimEnd() + '…' : x);
  const lines = marked.map((s) => `«${cut(String(s.sentence || '').trim())}»\n${reasonList(s) || t('rOther')}`);
  return [t(res.isCheckOnly ? 'adviceRun' : meaningOf(res).length ? 'adviceRepeat' : 'adviceFix'), ...lines].join('\n\n');
}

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

/* ---------- Icons ---------- */
function icon(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg'); svg.setAttribute('class', 'i'); svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(ns, 'use'); use.setAttribute('href', '#i-' + name);
  svg.append(use);
  return svg;
}
function makeBtn(cls, label, onClick, iconName) {
  const b = document.createElement('button'); b.type = 'button'; b.className = cls; b.onclick = onClick;
  if (iconName) b.append(icon(iconName));
  b.append(label);
  return b;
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

function makeCopyControl(targetId, dark = false) {
  const label = t('copy');
  const wrap = document.createElement('span');
  wrap.className = 'copy';
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'copy-button' + (dark ? ' dark' : '');
  btn.setAttribute('command', '--copy');
  btn.setAttribute('commandfor', targetId);
  btn.setAttribute('aria-label', label);
  btn.append(icon('copy'), label);
  const tip = document.createElement('span');
  tip.className = 'tip';
  tip.setAttribute('role', 'status');
  wrap.append(btn, tip);
  return wrap;
}

/* ---------- Safe DOM Markdown ---------- */
function appendInlineMarkdown(parent, text) {
  const re = /(`[^`]+`|\[[^\]\n]+\]\(https?:\/\/[^\s)]+\)|\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/g;
  let last = 0, m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parent.append(document.createTextNode(text.slice(last, m.index)));
    const tok = m[0];
    if (tok.startsWith('`')) {
      const code = document.createElement('code'); code.className = 'inline-code'; code.textContent = tok.slice(1, -1); parent.append(code);
    } else if (tok.startsWith('[')) {
      const cut = tok.indexOf('](');
      const a = document.createElement('a'); a.href = tok.slice(cut + 2, -1); a.target = '_blank'; a.rel = 'noopener noreferrer';
      appendInlineMarkdown(a, tok.slice(1, cut)); parent.append(a);
    } else if (tok.startsWith('**')) {
      const b = document.createElement('strong'); appendInlineMarkdown(b, tok.slice(2, -2)); parent.append(b);
    } else {
      const em = document.createElement('em'); appendInlineMarkdown(em, tok.slice(1, -1)); parent.append(em);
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
      if (/^\s*([-*_])(\s*\1){2,}$/.test(line)) { flush(); container.append(document.createElement('hr')); continue; }
      const h = line.match(/^(#{1,6})\s+(.*)$/);
      if (h) { flush(); const el = document.createElement('h' + Math.min(3, h[1].length)); appendInlineMarkdown(el, h[2]); container.append(el); continue; }
      const bq = line.match(/^>\s?(.*)$/);
      if (bq) { flush(); const el = document.createElement('blockquote'); appendInlineMarkdown(el, bq[1]); container.append(el); continue; }
      const ul = line.match(/^\s*[-*+]\s+(.*)$/);
      if (ul) { if (listType !== 'ul') { flush(); listEl = document.createElement('ul'); listType = 'ul'; } const li = document.createElement('li'); appendInlineMarkdown(li, ul[1]); listEl.append(li); continue; }
      const ol = line.match(/^\s*\d+[.)]\s+(.*)$/);
      if (ol) { if (listType !== 'ol') { flush(); listEl = document.createElement('ol'); listEl.start = parseInt(line, 10) || 1; listType = 'ol'; } const li = document.createElement('li'); appendInlineMarkdown(li, ol[1]); listEl.append(li); continue; }
      flush(); const p = document.createElement('p'); appendInlineMarkdown(p, line); container.append(p);
    }
    flush();
  }

  while ((match = fenceRe.exec(text)) !== null) {
    if (match.index > lastIdx) renderProse(text.slice(lastIdx, match.index));
    const cid = 'cb-' + (++copySeq);
    const wrap = document.createElement('div'); wrap.className = 'code-block-wrap';
    const head = document.createElement('div'); head.className = 'code-block-head';
    const l = document.createElement('span'); l.textContent = match[1] || t('code');
    head.append(l, makeCopyControl(cid, true));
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
  $('theme-label').textContent = `${t('theme')}: ${t({ dark: 'themeDark', light: 'themeLight' }[theme] || 'themeAuto').toLowerCase()}`;
  $('theme-icon').setAttribute('href', { dark: '#i-moon', light: '#i-sun' }[theme] || '#i-screen');
}

function applyUiLang() {
  const lang = I18N[appConfig.ui_language] ? appConfig.ui_language : 'ru';
  const changed = renderedLang !== null && renderedLang !== lang;
  renderedLang = lang;
  document.documentElement.lang = lang;
  document.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = t(el.dataset.i18n); });
  document.querySelectorAll('[data-i18n-ph]').forEach((el) => { el.placeholder = t(el.dataset.i18nPh); });
  document.querySelectorAll('[data-i18n-title]').forEach((el) => { el.title = t(el.dataset.i18nTitle); });
  document.querySelectorAll('[data-i18n-aria]').forEach((el) => { el.setAttribute('aria-label', t(el.dataset.i18nAria)); });
  $('ui-lang-select').value = lang;
  applyTheme(appConfig.theme || 'system');
  renderHealth(); renderUpdateState(); renderNotices(); updateProfileLabel(); updateComposerMeta(); syncModeUI();
  if (!changed) return;
  loadModels(); renderChatList(); updateInspector(); renderConsole();
  if (!isBusy) renderStream(true);
}

function syncSlider(el) {
  el.style.setProperty('--attr-min', el.min || 0);
  el.style.setProperty('--attr-max', el.max || 100);
  el.style.setProperty('--control-value', el.value);
}

/* ---------- Updates ---------- */
const NO_MANIFEST = /^\(no manifest/;
const changedFiles = (d) => (Array.isArray(d && d.modified_files) ? d.modified_files.map(String) : []);
function renderUpdateFiles(files) {
  const list = $('upd-files'); list.textContent = '';
  const names = files.filter((f) => f && !NO_MANIFEST.test(f));
  list.hidden = !names.length;
  const lines = names.slice(0, 8);
  if (names.length > 8) lines.push(t('updMore', names.length - 8));
  for (const text of lines) { const li = document.createElement('li'); li.textContent = text; list.append(li); }
}
function renderUpdateState() {
  const box = $('upd-status-box'), banner = $('update-banner'), bText = $('update-banner-text');
  const bBtn = $('btn-banner-action'), chip = $('upd-chip');
  const info = lastUpdateInfo;
  renderUpdateFiles([]);
  if (info && info.current_version) $('app-version').textContent = 'v' + info.current_version;

  if (updateReadyVersion !== null) {
    $('app-version').textContent = 'v' + updateReadyVersion;
    box.textContent = bText.textContent = t('updReady', updateReadyVersion);
    $('btn-upd-apply').hidden = true; $('btn-upd-restart').hidden = false;
    banner.hidden = false; banner.classList.add('ready');
    bBtn.textContent = t('restart'); bBtn.onclick = restartVerba;
    chip.hidden = true;
    return;
  }

  const available = !!(info && info.ok && info.update_available);
  chip.hidden = !available;
  if (available) chip.textContent = 'v' + info.remote_version;
  $('btn-upd-restart').hidden = true;
  $('btn-upd-apply').hidden = !available || !!info.is_dirty;
  banner.hidden = !available; banner.classList.remove('ready');

  if (!info) { box.textContent = t('updIdle'); return; }
  if (!info.ok) { box.textContent = t('updOffline', info.current_version || ''); return; }
  if (!available) { box.textContent = t('updLatest', info.current_version); return; }

  const files = info.is_dirty ? changedFiles(info) : [];
  renderUpdateFiles(files);
  box.textContent = info.is_dirty ? t(files.some((f) => NO_MANIFEST.test(f)) ? 'updUnknown' : 'updDirty', info.remote_version)
    : info.current_version === info.remote_version ? t('updSame', info.remote_version)
    : t('updNew', info.current_version, info.remote_version);
  bText.textContent = box.textContent;
  bBtn.textContent = t(info.is_dirty ? 'open' : 'install');
  bBtn.onclick = info.is_dirty
    ? () => { switchSettingsPane('upd'); if (!$('settings-dialog').open) $('settings-dialog').showModal(); }
    : () => applyUpdate();
}

async function checkUpdates(autoApply = false) {
  if (updateReadyVersion !== null) return;
  $('upd-status-box').textContent = t('updChecking');
  try {
    const res = await fetch('/api/update/check');
    lastUpdateInfo = await res.json();
  } catch (e) {
    addLog('WARN', e.message);
    lastUpdateInfo = { ok: false, current_version: $('app-version').textContent.replace(/^v/, '') };
  }
  renderUpdateState();
  const info = lastUpdateInfo;
  if (autoApply && info.ok && info.update_available && info.can_auto_update && appConfig.auto_update) {
    noteLog('i', 'logUpdate', info.remote_version);
    await applyUpdate();
  }
}

async function applyUpdate() {
  const bBtn = $('btn-banner-action');
  $('btn-upd-apply').disabled = true;
  bBtn.disabled = true;
  bBtn.textContent = t('loading');
  let message = '';
  let files = [];
  try {
    const res = await fetch('/api/update/apply', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    const data = await res.json();
    if (data.ok && data.updated) {
      updateReadyVersion = data.new_version || (lastUpdateInfo || {}).remote_version || '';
      renderUpdateState();
      showToast(t('updReady', updateReadyVersion));
      return;
    }
    addLog('WARN', data.message || data.error || data.reason || 'update failed');
    const current = (lastUpdateInfo || {}).current_version || '';
    files = changedFiles(data);
    message = data.reason === 'up_to_date' ? t('updLatest', current)
      : data.reason === 'dirty_worktree' ? t(changedFiles(data).some((f) => NO_MANIFEST.test(f)) ? 'updUnknownFail' : 'updDirtyFail')
      : data.reason === 'offline' ? t('updOffline', current) : t('updFail');
  } catch (e) {
    addLog('ERROR', e.message);
    message = t('updFail');
  } finally {
    $('btn-upd-apply').disabled = false;
    bBtn.disabled = false;
  }
  $('upd-status-box').textContent = message;
  renderUpdateFiles(files);
  showToast(message);
  bBtn.textContent = t('retry');
}

async function restartVerba() {
  try {
    const res = await fetch('/api/update/restart', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    if (res.status === 409) { showToast(t('eBusy')); return; }
  } catch {}
  showToast(t('restarting'));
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
    const res = await fetch('/api/chats/save', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(chat) });
    noteStorage(await res.json().catch(() => null));
  } catch (e) { addLog('ERROR', e.message); }
}

function createNewChat(mode = activeMode, switchTo = true) {
  const now = Date.now() / 1000;
  const chat = {
    id: genId(), mode,
    title: t(mode === 'humanizer' ? 'newText' : 'newChat'),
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
    const res = await fetch('/api/chats/restore', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(restored) });
    noteStorage(await res.json().catch(() => null));
    activeMode = restored.mode; activeChatId = restored.id;
    syncModeUI(); renderChatList(); renderStream(); showToast(t('undone'));
  });
}

const listedChats = new Set(); let listedOnce = false;
function renderChatList() {
  const list = $('chat-list');
  list.textContent = '';
  const q = $('chat-search').value.trim().toLowerCase();

  const filtered = chats.filter((c) => {
    if (c.mode !== activeMode) return false;
    if (!q) return true;
    return displayTitle(c).toLowerCase().includes(q) || (c.messages || []).some((m) => String(m.text || m.content || '').toLowerCase().includes(q));
  });

  if (!filtered.length) {
    const empty = document.createElement('div');
    empty.className = 'list-empty';
    empty.textContent = t(q ? 'nothingFound' : (activeMode === 'chat' ? 'emptyChats' : 'emptyTexts'));
    list.append(empty);
    return;
  }

  for (const c of filtered) {
    const row = document.createElement('div');
    row.className = 'chat-item' + (c.id === activeChatId ? ' active' : '');
    row.dataset.mode = c.mode;
    if (!listedChats.has(c.id)) { listedChats.add(c.id); if (listedOnce) row.classList.add('a-rise'); }
    row.setAttribute('role', 'button');
    row.tabIndex = 0;

    const title = document.createElement('span'); title.className = 'chat-item-title'; title.textContent = displayTitle(c); title.title = title.textContent;
    row.append(title);

    const last = c.mode === 'humanizer' && (c.messages || []).findLast((m) => m.role === 'result' && m.data);
    const pct = last ? (last.data.isCheckOnly ? last.data.score_pct : last.data.ai_score_after) : null;
    if (pct !== null && pct !== undefined && pct !== '' && !failNote(last.data) && last.data.status !== 'CANCELLED') {
      const score = document.createElement('span'); score.className = 'chat-item-score tabular';
      const dot = document.createElement('i'); dot.className = 'dot ' + lightOf(last.data);
      score.append(dot, pct + '%'); row.append(score);
    }

    const acts = document.createElement('div'); acts.className = 'chat-item-actions';
    const ren = makeBtn('icon-btn-sm', '', (e) => {
      e.stopPropagation();
      const name = prompt(t('renamePrompt'), displayTitle(c));
      if (name && name.trim()) { c.title = name.trim().slice(0, 120); persistChat(c); renderChatList(); if (c.id === activeChatId) $('thread-title').value = c.title; }
    }, 'pencil');
    const del = makeBtn('icon-btn-sm', '', (e) => { e.stopPropagation(); deleteChatById(c.id); }, 'trash');
    for (const [b, key] of [[ren, 'rename'], [del, 'del']]) { b.title = t(key); b.setAttribute('aria-label', t(key)); b.onkeydown = (e) => e.stopPropagation(); }
    acts.append(ren, del); row.append(acts);

    row.onclick = () => { activeChatId = c.id; $('app-shell').classList.remove('left-open'); syncModeUI(); renderChatList(); renderStream(); updateInspector(); };
    row.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); row.click(); } };
    list.append(row);
  }
  listedOnce = true;
}

function syncModeUI() {
  document.querySelectorAll('.mode-btn').forEach((btn) => {
    const on = btn.dataset.mode === activeMode;
    btn.classList.toggle('active', on);
    btn.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  placeModeThumb();
  const isHum = activeMode === 'humanizer';
  $('bar-hum-controls').hidden = !isHum;
  $('bar-chat-controls').hidden = isHum;
  $('insp-humanizer').hidden = !isHum;
  $('insp-chat').hidden = isHum;
  $('btn-hum-check').hidden = !isHum;
  $('btn-chat-clear').hidden = isHum;
  $('speed-pill').hidden = isHum || !lastSpeed;
  if (lastSpeed) $('speed-pill').textContent = t('speed', lastSpeed);
  const c = activeChat();
  if (c) $('thread-title').value = displayTitle(c);

  $('new-label').textContent = t(isHum ? 'newText' : 'newChat');
  $('composer-input').placeholder = t(isHum ? 'phHum' : 'phChat');
  $('btn-send').textContent = t(isHum ? 'humBtn' : 'chatBtn');
  if (!isHum) syncDeckFromChat();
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
      opt.textContent = `${shortModel(m.name)} (${m.size_gb} ${t('gb')})`;
      sel.append(opt);
    }
    if (!installedModels.length) {
      const opt = document.createElement('option'); opt.value = data.default_chat_model || 'dolphin3:8b'; opt.textContent = t('noModels'); sel.append(opt);
    }
    syncDeckFromChat();
  } catch (e) { addLog('WARN', e.message); }
}

function updateUncensoredBadge(modelName) {
  const info = installedModels.find((m) => m.name === modelName);
  const show = info ? info.is_uncensored_hint : /dolphin|uncensored|abliterated/i.test(modelName || '');
  $('uncensored-badge').hidden = !show;
  $('deck-model-short').textContent = shortModel(modelName);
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

/* ---------- Inspector ---------- */
let inspected = null;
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
  const defs = detectorDefs(res);
  const usable = !!res && !failNote(res) && res.status !== 'CANCELLED';
  const dets = (usable && res.all_detectors) || {};
  const has = (v) => v !== null && v !== undefined;
  const measured = Object.values(dets).some(has);
  const tally = { g: 0, y: 0, r: 0 };
  const bars = $('detector-bars'), meter = $('insp-meter'); bars.textContent = ''; meter.textContent = '';
  const addGroup = (key) => { const g = document.createElement('div'); g.className = 'det-group'; g.textContent = t(key); bars.append(g); };
  const addRow = ([key, label, thr]) => {
    const val = dets[key], known = has(val), diag = isDiagDet(key);
    const cls = !known || diag ? '' : val <= thr ? 'g' : val >= 65 ? 'r' : 'y';
    const row = document.createElement('div'); row.className = 'det-row';
    const top = document.createElement('div'); top.className = 'det-top';
    const nm = document.createElement('span'); nm.className = 'det-name'; nm.textContent = label;
    const vl = document.createElement('span'); vl.className = 'det-val tabular';
    if (known) { const b = document.createElement('b'); b.className = cls; b.textContent = val + '%'; vl.append(b); if (!diag) vl.append(` / ${thr}%`); }
    else if (measured) vl.textContent = t('detSkipped');
    top.append(nm, vl); row.append(top);
    if (known) {
      const bar = document.createElement('div'); bar.className = 'det-bar';
      if (diag) bar.classList.add('plain'); else bar.style.setProperty('--thr', thr + '%');
      const fill = document.createElement('div'); fill.className = 'det-fill ' + (diag ? 'n' : cls); fill.style.width = Math.min(100, Math.max(2, val)) + '%'; bar.append(fill);
      row.append(bar);
    }
    bars.append(row);
    if (cls) { tally[cls] += 1; }
  };
  const main = defs.filter((d) => !isDiagDet(d[0]));
  if (!measured) defs.forEach(addRow);
  else {
    main.filter((d) => has(dets[d[0]])).forEach(addRow);
    const diag = defs.filter((d) => isDiagDet(d[0]) && has(dets[d[0]]));
    if (diag.length) { addGroup('detDiag'); diag.forEach(addRow); }
    const none = defs.filter((d) => !has(dets[d[0]]));
    if (none.length) { addGroup('detNone'); const g = document.createElement('div'); g.className = 'det-none'; g.textContent = none.map((d) => d[1]).join(', '); bars.append(g); }
    for (const c of ['g', 'y', 'r']) for (let i = 0; i < tally[c]; i++) { const seg = document.createElement('i'); seg.className = c; meter.append(seg); }
  }
  const score = usable ? (res.isCheckOnly ? res.score_pct : res.ai_score_after) : null;
  $('insp-summary').hidden = !measured;
  const fresh = measured && inspected !== res; inspected = res;
  if (fresh) for (const box of [bars, meter]) { stagger(box); play(box, 'a-grow'); }
  if (fresh && has(score) && score !== '') countTo($('insp-score'), Number(score), '%');
  else { countRun++; $('insp-score').textContent = has(score) && score !== '' ? score + '%' : '—'; }
  $('stat-green').textContent = tally.g;
  $('stat-yellow').textContent = tally.y;
  $('stat-red').textContent = tally.r;

  const vp = $('insp-verdict-pill');
  vp.hidden = !res;
  if (!res || failNote(res)) { vp.className = 'pill'; vp.textContent = t('vNone'); }
  else if (res.status === 'CANCELLED') { vp.className = 'pill'; vp.textContent = t('resCancelled'); }
  else if (lightOf(res) === 'green') { vp.className = 'pill ok'; vp.textContent = t('vPass'); }
  else if (lightOf(res) === 'red') { vp.className = 'pill err'; vp.textContent = t('vHigh'); }
  else { vp.className = 'pill warn'; vp.textContent = t('vFix'); }

  const advice = buildAdvice(res);
  $('insp-repair-card').hidden = !advice;
  $('insp-repair-text').textContent = advice;
}

/* ---------- Stream Rendering ---------- */
function renderHero(container) {
  const isHum = activeMode === 'humanizer';
  const hero = document.createElement('div'); hero.className = 'hero';
  const h1 = document.createElement('h1'); h1.textContent = t(isHum ? 'heroHum' : 'heroChat');
  hero.append(h1); container.append(hero);
  for (const [title, text] of t(isHum ? 'samplesHum' : 'samplesChat')) {
    $('starters').append(makeBtn('btn sm', title, () => { $('composer-input').value = text; updateComposerMeta(); $('composer-input').focus(); }));
  }
}

function renderHumanizerResultCard(msg, container) {
  const res = msg.data || {};
  const card = document.createElement('article'); card.className = 'msg-assistant result-card';
  const failed = failNote(res);
  const cancelled = res.status === 'CANCELLED';
  const light = lightOf(res);
  const notReady = !failed && !cancelled && light !== 'green';
  const meaning = cancelled ? [] : meaningOf(res);
  const verdict = document.createElement('div'); verdict.className = 'verdict-bar ' + light;
  const vLeft = document.createElement('span');
  vLeft.textContent = t(failed ? 'resFailed' : cancelled ? 'resCancelled' : notReady && !res.isCheckOnly ? 'resNotReady' : ({ green: 'resPass', red: 'resHigh' }[light] || 'resFix'));
  verdict.append(icon(light === 'green' ? 'ok' : 'alert'), vLeft); card.append(verdict);

  if (failed) {
    const note = document.createElement('p'); note.textContent = errText(failed) + '.';
    const acts = document.createElement('div'); acts.className = 'msg-actions';
    const again = makeBtn('btn sm', t('repeat'), () => runHumanizer(msg.sourceText || res.text || '', !!res.isCheckOnly), 'redo');
    acts.append(again); card.append(note, acts); container.append(card);
    return;
  }

  const num = (v) => v !== null && v !== undefined && v !== '';
  const scores = [];
  if (res.isCheckOnly) { if (num(res.score_pct)) scores.push(t('aiScore', res.score_pct)); }
  else if (!cancelled) {
    // ai_score_before is a rules-only estimate, so it is not comparable with the detector-based score after.
    if (num(res.ai_score_after)) scores.push(t('aiScore', res.ai_score_after));
    if (res.passes_used) scores.push(t('passes', res.passes_used));
  }
  const vRight = document.createElement('span'); vRight.className = 'tabular';
  vRight.textContent = scores.join(' · ');
  verdict.append(vRight);

  const reasons = notReady ? notReadyReasons(res) : [];
  if (reasons.length) {
    const ul = document.createElement('ul'); ul.className = 'why-list';
    for (const text of reasons) { const li = document.createElement('li'); li.textContent = text; ul.append(li); }
    card.append(ul);
  }
  if (meaning.length) card.append(renderMeaning(meaning, msg.sourceText, msg.sourceText ? () => tabsRow.lastElementChild.click() : null));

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
    detail.textContent = t('sentHint');
    sents.forEach((s) => {
      const chip = document.createElement('span'); chip.className = 'sent-chip ' + (s.grade || 'green'); chip.textContent = s.sentence;
      chip.onclick = () => {
        wrap.querySelectorAll('.on').forEach((x) => x.classList.remove('on')); chip.classList.add('on');
        const why = reasonList(s) || t(s.grade === 'red' || s.grade === 'yellow' ? 'rOther' : 'sentClean');
        detail.textContent = `${t('sentDetail', s.index, s.ai_pct ?? 0)}: ${why}`;
      };
      wrap.append(chip, document.createTextNode(' '));
    });
    panelSents.append(wrap, detail);
  } else {
    const note = document.createElement('div'); note.className = 'sent-detail';
    note.textContent = t('sentNone');
    panelSents.append(note);
  }

  if (!res.isCheckOnly && msg.sourceText) {
    const dgrid = document.createElement('div'); dgrid.className = 'diff-grid';
    const l = document.createElement('div'); const ll = document.createElement('div'); ll.className = 'diff-col-label'; ll.textContent = t('before');
    const lp = document.createElement('div'); lp.className = 'paper-out'; lp.textContent = msg.sourceText; l.append(ll, lp);
    const r = document.createElement('div'); const rl = document.createElement('div'); rl.className = 'diff-col-label'; rl.textContent = t('after');
    const rp = document.createElement('div'); rp.className = 'paper-out'; rp.textContent = res.text || ''; r.append(rl, rp);
    dgrid.append(l, r); panelDiff.append(dgrid);
  }

  const tabDefs = [[t('tabText'), panelOut], [t('tabSents', sents.length), panelSents]];
  if (!res.isCheckOnly && msg.sourceText) tabDefs.push([t('tabDiff'), panelDiff]);
  tabDefs.forEach(([title, panel], idx) => {
    const btn = document.createElement('button'); btn.type = 'button'; btn.className = 'card-tab'; btn.setAttribute('role', 'tab');
    btn.setAttribute('aria-selected', idx === 0 ? 'true' : 'false'); btn.textContent = title;
    btn.onclick = () => {
      tabsRow.querySelectorAll('.card-tab').forEach((b) => b.setAttribute('aria-selected', 'false'));
      btn.setAttribute('aria-selected', 'true');
      tabDefs.forEach(([, p]) => { p.hidden = true; }); panel.hidden = false; play(panel, 'a-fade');
    };
    tabsRow.append(btn);
  });

  const actions = document.createElement('div'); actions.className = 'msg-actions';
  const fromSource = (cls) => makeBtn(cls, t(res.isCheckOnly ? 'humBtn' : 'repeat'), () => runHumanizer(msg.sourceText || res.text || '', false), res.isCheckOnly ? 'arrow' : 'redo');
  if (notReady && !res.isCheckOnly) {
    // A text with a changed meaning is redone from the source, never polished further.
    if (meaning.length) actions.append(fromSource('btn sm primary'));
    else actions.append(makeBtn('btn sm primary', t('improve'), () => runHumanizer(res.text || msg.sourceText || '', false)), fromSource('btn sm quiet'));
    actions.append(makeCopyControl(outId, true));
  } else actions.append(makeCopyControl(outId), fromSource('btn sm quiet'));
  const gap = document.createElement('span'); gap.className = 'spacer';
  actions.append(gap, makeBtn('btn sm quiet', t('scores'), () => { $('app-shell').classList.remove('right-collapsed'); if (window.innerWidth <= 1120) $('app-shell').classList.add('right-open'); updateInspector(res); }));

  card.append(tabsRow, panelOut, panelSents, panelDiff, actions);
  container.append(card);
}

const countWords = (text) => (String(text || '').match(/[\p{L}\p{N}]+(?:[-'’][\p{L}\p{N}]+)*/gu) || []).length;
function replySpeed(msg) {
  if (!msg.tok_per_sec || !msg.eval_count) return 0;
  return Math.round(countWords(msg.content) * msg.tok_per_sec / msg.eval_count * 10) / 10;
}
function renderLocalChatMessage(msg, container, streaming = false) {
  if (msg.role === 'user') {
    const u = document.createElement('div'); u.className = 'msg-user'; u.textContent = msg.content || ''; container.append(u); return u;
  }
  const card = document.createElement('article'); card.className = 'msg-assistant reply';
  const head = document.createElement('div'); head.className = 'msg-head';
  const who = document.createElement('span'); who.className = 'msg-author'; who.textContent = shortModel(msg.model || $('chat-model-select').value);
  head.append(who);
  if (msg.tok_per_sec) {
    const sp = document.createElement('span'); sp.className = 'tabular';
    sp.textContent = [t('replyWords', countWords(msg.content)), replySpeed(msg) && t('speed', replySpeed(msg))].filter(Boolean).join(' · '); head.append(sp);
  }
  card.append(head);

  const bodyId = 'chat-msg-' + (++copySeq);
  const body = document.createElement('div'); body.className = 'md-body' + (streaming ? ' streaming-cursor' : ''); body.id = bodyId;
  renderMarkdownSafe(body, msg.content || ''); card.append(body);

  if (!streaming) {
    const actions = document.createElement('div'); actions.className = 'msg-actions';
    actions.append(makeCopyControl(bodyId));
    const bridge = makeBtn('btn sm quiet', t('toHum'), () => sendToHumanizer(msg.content || ''), 'arrow');
    const regen = makeBtn('btn sm quiet', t('regen'), () => regenerateLastLocalReply(), 'redo');
    actions.append(bridge, regen); card.append(actions);
  }
  container.append(card);
  return body;
}

function renderSourceNote(text, open) {
  const box = document.createElement('details'); box.className = 'source-note'; box.open = open;
  const sum = document.createElement('summary');
  const name = document.createElement('strong'); name.textContent = t('source');
  const peek = document.createElement('span'); peek.textContent = text.slice(0, 160);
  sum.append(name, peek, icon('chevron'));
  const full = document.createElement('div'); full.textContent = text;
  box.append(sum, full);
  return box;
}

let shownChat = null, shownCount = 0;
function renderStream(quiet = false) {
  const inner = $('stream-inner'); inner.textContent = ''; inner.classList.remove('a-rise');
  const c = activeChat();
  const empty = !c || !c.messages || !c.messages.length;
  const count = empty ? 0 : c.messages.length;
  const moved = !quiet && shownChat !== activeChatId, had = shownCount;
  const isNew = (i) => !quiet && !moved && i >= had;
  shownChat = activeChatId; shownCount = count;
  $('work').classList.toggle('is-empty', empty);
  $('starters').hidden = !empty; $('starters').textContent = '';
  if (empty) {
    renderHero(inner);
    if (moved) { play(inner, 'a-rise'); stagger($('starters')); play($('starters'), 'a-list'); }
    return;
  }
  $('starters').classList.remove('a-list');
  const fresh = [];
  let lastCard = null;
  c.messages.forEach((m, i) => {
    const before = inner.childElementCount;
    if (c.mode === 'chat') {
      if (c.messages.length > 60 && i === c.messages.length - 60) { const n = document.createElement('div'); n.className = 'mem-note'; n.textContent = t('memNote'); inner.append(n); }
      renderLocalChatMessage(m, inner, false);
    } else if (m.role === 'user') {
      const next = c.messages[i + 1];
      if (!(next && next.data && next.data.isCheckOnly)) inner.append(renderSourceNote(m.text || '', !next));
      lastCard = inner.lastElementChild;
    } else renderHumanizerResultCard(m, inner);
    if (isNew(i)) fresh.push(...[...inner.children].slice(before));
  });
  const wrap = $('stream-wrap');
  // A long result opens from its start; a chat opens at the newest reply.
  if (c.mode === 'humanizer' && lastCard) wrap.scrollTop += lastCard.getBoundingClientRect().top - wrap.getBoundingClientRect().top - 12;
  else wrap.scrollTop = wrap.scrollHeight;
  if (moved) play(inner, 'a-rise');
  for (const el of fresh) { play(el, 'a-rise'); if (el.querySelector('.verdict-bar')) play(el, 'result-in'); }
}

function sendToHumanizer(text) {
  if (!text || !text.trim()) return;
  const humChat = createNewChat('humanizer', true);
  humChat.title = autoTitle(text);
  persistChat(humChat); showToast(t('bridgeSent')); runHumanizer(text.trim(), false);
}

/* ---------- Journal ---------- */
// Engine messages are technical, so each one gets a plain sentence; the original stays under the row.
const DET_NAMES = [
  [/RAID\+MAGE|#1\b/, 'RAID+MAGE'], [/SuperAnnotate|#8\b/, 'SuperAnnotate'], [/Fast-DetectGPT|#9\b/, 'Fast-DetectGPT'], [/RADAR|#6\b/i, 'RADAR'],
  [/XLM|#7\b/i, 'XLM-RoBERTa'], [/Desklib|#4\b/i, 'Desklib'], [/ModernBERT|#5\b/i, 'ModernBERT'], [/MAGE|#2\b/, 'MAGE'], [/./, 'RoBERTa'],
];
const detName = (s) => DET_NAMES.find(([re]) => re.test(s))[1];
const goodAudit = (s) => /green=True/.test(s) && !/rhythm=False/.test(s);
// [pattern, kind (i: step, o: success, w: warning, e: error), text key, arguments]. The key '=' keeps a running row up to date.
const LOG_RULES = [
  [/^polish_style\(max\) called:.*words=(\d+)/, 'i', 'lgStart', (m) => [+m[1]]],
  [/^Loaded (.+?):/, 'o', 'lgDetOk', (m) => [detName(m[1])]],
  [/^Neural AI detector (.+?): READY/, 'o', 'lgDetOk', (m) => [detName(m[1])]],
  [/^Neural AI detector (.+?): UNAVAILABLE/, 'w', 'lgDetNo', (m) => [detName(m[1])]],
  [/^(.*?)(?:detector|model) unavailable/, 'w', 'lgDetNo', (m) => [detName(m[1] || 'RoBERTa')]],
  [/^Could not score original/, 'w', 'lgScoreNo'],
  [/^Could not unload model/, 'w', 'lgFreeNo'], [/^(Released cached|Unloaded model)/, 'i', 'lgFreed'],
  [/^Stage-0 .* accepted/, 'i', 'lgPrepOk'], [/^Stage-0 /, 'i', 'lgPrepNo'],
  [/^Paragraph tournament .*-> (\d+)%/, 'o', 'lgPara', (m) => [m[1]]],
  [/unchanged echo/, 'i', 'lgSame'], [/failed sanity/, 'i', 'lgReject'],
  [/accepted \(temp=.*accepted=(\d+)\/(\d+)\)/, 'i', 'lgVariant', (m) => [m[1], m[2]], true],
  [/^Surgical RADAR repair targeting (\d+)/, 'i', 'lgSent', (m) => [+m[1]]], [/^Surgical RADAR repair improved .*?-> (\d+)%/, 'o', 'lgSentOk', (m) => [m[1]]],
  [/part (\d+)\/(\d+) AUDIT/, (s) => (goodAudit(s) ? 'o' : 'i'), (s) => (goodAudit(s) ? 'lgPartOk' : 'lgPartNo'), (m) => [m[1], m[2]]],
  [/FULL-DOC AUDIT/, (s) => (goodAudit(s) ? 'o' : 'i'), (s) => (goodAudit(s) ? 'lgDocOk' : 'lgDocNo')],
  [/^Wave \d+ pass \d+ OK .*score=(\d+)%/, 'i', 'lgPass', (m) => [m[1]]],
  [/^Strict .* gate flagged .*round (\d+)\/(\d+)/, 'i', 'lgRepair', (m) => [m[1], m[2]]],
  [/^polish_style failed/, 'e', 'lgFail'],
  [/^Chat stream: (\S+)/, 'i', 'lgChat', (m) => [m[1]]], [/^Chat stream cancelled/, 'i', 'lgChatStop'],
  [/^Ollama: OK/, 'o', 'lgOllama'], [/^Ollama: ERROR/, 'e', 'eOllama'],
  [/^(EN|RU\/UK) model .*: INSTALLED/, 'o', 'lgModelOk', (m) => [m[1] === 'EN' ? 'en' : 'ru']], [/^(EN|RU\/UK) model .*: MISSING/, 'e', 'lgModelNo', (m) => [m[1] === 'EN' ? 'en' : 'ru']],
  [/отменена пользователем|^ОШИБКА: cancelled/i, 'i', 'lgCancelled'], [/детекторы недоступны/i, 'e', 'lgDetsNo'],
  [/^Нет соединения с GitHub/, 'w', 'lgNoNet'], [/^Установлена последняя версия/, 'o', 'lgUpdLast'], [/локальные правки/, 'w', 'lgUpdDirty'],
  [/^Ошибка установки зависимостей|pip_install_failed/, 'w', 'lgUpdDeps'], [/^Обновлено до v(\S+)/, 'o', 'lgUpdDone', (m) => [m[1]]], [/git_(fetch|pull)_failed|zip_(update|validation)_failed|^update failed/, 'w', 'lgUpdFail'],
  [/^Чат «([\s\S]*)» превысил лимит (\d+)/, 'w', 'ntcMsgs', (m) => [m[1], m[2]]], [/^Превышен лимит (\d+) чатов/, 'w', 'ntcLimit', (m) => [m[1]]], [/^Повреждённый файл чатов сохранён как (.+?)\.?$/, 'w', 'ntcChats', (m) => [m[1]]],
];
function explainLog(level, raw) {
  for (const [re, kind, key, args, live] of LOG_RULES) {
    const m = raw.match(re);
    if (m) return { kind: typeof kind === 'function' ? kind(raw) : kind, key: typeof key === 'function' ? key(raw) : key, args: args ? args(m) : [], live };
  }
  if (level === 'ERROR') { const [key, ...args] = errKey(raw); return { kind: 'e', key, args }; }
  return /^WARN/.test(level) ? { kind: 'w', key: 'lgOtherWarn', args: [] } : { kind: 'i', key: 'lgOther', args: [] };
}

function addLog(level, message) { const raw = String(message); pushLog(explainLog(String(level || 'INFO').toUpperCase(), raw), raw); }
function noteLog(kind, key, ...args) { pushLog({ kind, key, args }, ''); }
function pushLog(entry, raw) {
  const ts = new Date().toLocaleTimeString(LOCALES[appConfig.ui_language] || LOCALES.ru, { hour12: false });
  const id = JSON.stringify([entry.kind, entry.key, entry.live ? 0 : entry.args]);
  let row = consoleLogs[consoleLogs.length - 1];
  const same = !!row && row.id === id;
  if (same) { Object.assign(row, { ts, args: entry.args, count: row.count + 1 }); if (row.raws.length >= 60) row.raws.shift(); }
  else { row = { ...entry, id, ts, count: 1, raws: [] }; consoleLogs.push(row); }
  if (raw) row.raws.push(raw);
  let dropped = null;
  if (consoleLogs.length > 400) dropped = consoleLogs.shift();
  if (entry.kind === 'e' && $('console-drawer').hidden) {
    consoleErrCount++; $('console-err-badge').textContent = consoleErrCount; $('console-err-badge').hidden = false; play($('console-err-badge'), 'a-pop');
  }
  if ($('console-drawer').hidden) return;
  const body = $('console-body'), pinned = body.scrollHeight - body.scrollTop - body.clientHeight < 40;
  if (dropped && dropped.el) dropped.el.remove();
  const old = same ? row.el : null;
  const el = logMatches(row) ? logRow(row, !!old && old.open) : null;
  if (!el) { if (old) old.remove(); row.el = null; return; }
  if (old && old.isConnected) old.replaceWith(el);
  else { body.querySelector('.log-empty')?.remove(); body.append(el); play(el, 'a-rise'); }
  if (pinned) body.scrollTop = body.scrollHeight;
}

function logMatches(row) {
  if (consoleFilter === 'WARN' ? row.kind !== 'w' : consoleFilter === 'ERROR' && row.kind !== 'e') return false;
  const q = $('console-search').value.trim().toLowerCase();
  return !q || [t(row.key, ...row.args), ...row.raws].some((x) => x.toLowerCase().includes(q));
}
function logRow(row, open = false) {
  const more = row.raws.length > 0;
  const el = document.createElement(more ? 'details' : 'div'); el.className = 'log-row k-' + row.kind; if (open) el.open = true;
  const main = document.createElement(more ? 'summary' : 'div'); main.className = 'log-main';
  const cell = (cls, text) => { const s = document.createElement('span'); s.className = cls; s.textContent = text; return s; };
  const mark = cell('log-mark', ''); mark.append(row.kind === 'i' ? document.createElement('i') : icon(row.kind === 'o' ? 'ok' : 'alert'));
  main.append(cell('log-ts tabular', row.ts), mark, cell('log-msg', t(row.key, ...row.args)), cell('log-count tabular', row.count > 1 && !row.live ? '×' + row.count : ''));
  if (more) { const ch = icon('chevron'); ch.classList.add('log-chev'); main.append(ch); }
  el.append(main);
  if (more) { const pre = document.createElement('div'); pre.className = 'log-raw'; pre.textContent = row.raws.join('\n'); el.append(pre); }
  row.el = el;
  return el;
}
function renderConsole() {
  if ($('console-drawer').hidden) return;
  const body = $('console-body'); body.textContent = '';
  const rows = consoleLogs.filter(logMatches);
  if (rows.length) body.append(...rows.map((row) => logRow(row)));
  else { const none = document.createElement('div'); none.className = 'log-empty'; none.textContent = t(consoleLogs.length ? 'nothingFound' : 'journalEmpty'); body.append(none); }
  body.scrollTop = body.scrollHeight;
}
const journalText = () => consoleLogs.map((row) => [`${row.ts}  ${t(row.key, ...row.args)}${row.count > 1 && !row.live ? ` ×${row.count}` : ''}`, ...row.raws.map((x) => '          ' + x)].join('\n')).join('\n');

function setBusy(busy, msg = '') {
  isBusy = busy; $('btn-send').disabled = busy; $('btn-hum-check').disabled = busy;
  $('progress-strip').hidden = !busy; $('btn-cancel-strip').disabled = false;
  clearInterval(busyTimer);
  if (busy) {
    const started = Date.now();
    const tick = () => { const sec = Math.floor((Date.now() - started) / 1000); $('progress-time').textContent = Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0'); $('progress-strip').classList.toggle('beat', sec % 2 === 1); };
    tick(); busyTimer = setInterval(tick, 1000);
  }
  if (busy) setProgress(0);
  if (busy && msg) $('progress-text').textContent = msg;
}

async function cancelActiveJob() {
  if (!isBusy) return;
  $('btn-cancel-strip').disabled = true; setProgressText(t('stopping'));
  try { await fetch('/api/cancel', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }); } catch {}
  noteLog('i', 'logCancel');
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
  if (!c.messages.length) c.title = autoTitle(text);
  const lang = $('text-lang').value || 'auto';
  c.messages.push({ role: 'user', text });
  $('thread-title').value = c.title; renderChatList(); renderStream(); persistChat(c);
  setBusy(true, t(checkOnly ? 'checkingText' : 'working'));
  setProgress(10);
  try {
    if (checkOnly) {
      const res = await fetch('/api/check', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, language: lang, profile: 'chat' }) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Check failed');
      data.isCheckOnly = true; data.text = text;
      c.messages.push({ role: 'result', sourceText: text, data });
      persistChat(c); renderChatList(); renderStream(); updateInspector(data);
    } else {
      const resp = await fetch('/api/polish-stream', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text, language: lang, profile: 'chat' }) });
      if (!resp.ok) { const err = await resp.json().catch(() => ({ error: resp.statusText })); throw new Error(err.error || 'Stream failed'); }
      await readSseStream(resp, (ev, payload) => {
        if (ev === 'log') addLog(payload.level, payload.message);
        else if (ev === 'progress') {
          setProgress(Math.max(progressPercent(payload), progressNow));
          if (!$('btn-cancel-strip').disabled) setProgressText(progressText(payload));
        } else if (ev === 'result') {
          setProgress(100);
          c.messages.push({ role: 'result', sourceText: text, data: payload });
          const failed = failNote(payload); if (failed) addLog('ERROR', failed);
          persistChat(c); renderChatList(); renderStream(); updateInspector(payload);
        } else if (ev === 'error') {
          addLog('ERROR', payload.error || 'unknown error'); showToast(errText(payload.error));
        }
      });
    }
  } catch (e) { addLog('ERROR', e.message); showToast(errText(e.message)); }
  finally { setBusy(false); }
}

async function sendLocalChat(rawText) {
  const text = (rawText || '').trim();
  if (!text || isBusy) return;
  let c = activeChat();
  if (!c || c.mode !== 'chat') c = createNewChat('chat', true);
  if (!c.messages.length) c.title = autoTitle(text);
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
  setBusy(true, t('writing')); setProgress(30);
  const inner = $('stream-inner');
  const draftMsg = { role: 'assistant', content: '', model: s.model };
  const liveBody = renderLocalChatMessage(draftMsg, inner, true);
  // Tokens arrive faster than the eye reads, so the text is redrawn at most every 60 ms.
  let queued = false;
  const paint = () => { queued = false; if (!liveBody.isConnected) return; renderMarkdownSafe(liveBody, draftMsg.content); $('stream-wrap').scrollTop = $('stream-wrap').scrollHeight; };
  play(inner.lastElementChild, 'a-rise');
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
      if (ev === 'token') { draftMsg.content += data.delta || ''; if (!queued) { queued = true; setTimeout(paint, 60); } }
      else if (ev === 'log') addLog(data.level, data.message);
      else if (ev === 'done') { draftMsg.tok_per_sec = data.tok_per_sec; draftMsg.eval_count = data.eval_count; lastSpeed = replySpeed(draftMsg); if (lastSpeed) { $('speed-pill').textContent = t('speed', lastSpeed); $('speed-pill').hidden = false; } }
      else if (ev === 'error') { addLog('ERROR', data.error || 'Chat error'); showToast(errText(data.error)); }
    });
    if (draftMsg.content.trim()) { c.messages.push(draftMsg); persistChat(c); renderChatList(); }
    renderStream(true); renderChatList();
  } catch (e) { addLog('ERROR', e.message); showToast(errText(e.message)); renderStream(); }
  finally { setBusy(false); }
}

/* ---------- Config & Settings Dialog ---------- */
function switchSettingsPane(paneName) {
  document.querySelectorAll('.dlg-tab').forEach((x) => x.setAttribute('aria-selected', x.dataset.pane === paneName ? 'true' : 'false'));
  document.querySelectorAll('[data-pane-body]').forEach((pane) => { const was = pane.hidden; pane.hidden = pane.dataset.paneBody !== paneName; if (was && !pane.hidden) play(pane, 'a-rise'); });
}

async function loadConfig() {
  try {
    const res = await fetch('/api/config');
    const { corrupted_backup: damaged, ...config } = await res.json();
    appConfig = config;
    if (damaged) addNotice('ntcConfig', String(damaged));
    applyUiLang();
    populateSettingsDialog(); syncDeckFromChat(); updateInspector();
  } catch {}
}

function updateProfileLabel() {
  $('editing-prof-label').textContent = $('cfg-sync').checked ? '' : ' · ' + t(editingProfile === 'chat' ? 'profWin' : 'profMcp');
}

function populateProfileFields(profName) {
  editingProfile = profName;
  const p = appConfig[profName] || {};
  updateProfileLabel();
  $('tab-prof-chat').classList.toggle('on', profName === 'chat');
  $('tab-prof-mcp').classList.toggle('on', profName === 'mcp');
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
  applyUiLang();
  updateInspector(); $('settings-dialog').close(); showToast(t('saved'));
}

function renderHealth() {
  $('ollama-dot').className = 'status-dot' + (lastHealth === null ? '' : lastHealth ? ' ok' : ' err');
  $('ollama-status-text').textContent = t(lastHealth === null ? 'connecting' : lastHealth ? 'ready' : 'noOllama');
}

async function refreshHealth() {
  try { lastHealth = !!(await (await fetch('/api/health')).json()).ok; }
  catch { lastHealth = false; }
  renderHealth();
}

function updateComposerMeta() {
  const val = $('composer-input').value;
  const words = val.trim() ? val.trim().split(/\s+/).length : 0;
  $('composer-meta').textContent = t('meta', words, val.length);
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
$('btn-new-chat').onclick = () => { $('app-shell').classList.remove('left-open'); createNewChat(activeMode, true); $('composer-input').focus(); };
$('chat-search').oninput = renderChatList;
$('thread-title').onchange = () => {
  const c = activeChat(); if (!c) return;
  const name = $('thread-title').value.trim().slice(0, 120);
  if (name && name !== displayTitle(c)) { c.title = name; persistChat(c); renderChatList(); }
  $('thread-title').value = displayTitle(c);
};
$('btn-toggle-left').onclick = () => $('app-shell').classList.toggle(window.innerWidth <= 760 ? 'left-open' : 'left-collapsed');
$('scrim').onclick = () => $('app-shell').classList.remove('left-open', 'right-open');
new ResizeObserver(placeModeThumb).observe(document.querySelector('.mode-switch'));
window.addEventListener('beforeunload', (e) => { if (isBusy) e.preventDefault(); });
$('btn-toggle-right').onclick = () => { if (window.innerWidth <= 1120) $('app-shell').classList.toggle('right-open'); else $('app-shell').classList.toggle('right-collapsed'); };
$('btn-toggle-console').onclick = () => { const d = $('console-drawer'); d.hidden = !d.hidden; if (!d.hidden) { consoleErrCount = 0; $('console-err-badge').hidden = true; renderConsole(); } };
document.querySelectorAll('.console-filter[data-lvl]').forEach((b) => { b.onclick = () => { consoleFilter = b.dataset.lvl; document.querySelectorAll('.console-filter[data-lvl]').forEach((x) => x.classList.toggle('active', x === b)); renderConsole(); }; });
$('console-search').oninput = renderConsole;
$('btn-console-clear').onclick = () => { consoleLogs = []; consoleErrCount = 0; $('console-err-badge').hidden = true; renderConsole(); };
$('btn-console-copy').onclick = () => navigator.clipboard?.writeText(journalText()).then(() => showToast(t('copied'))).catch(() => {});

$('composer-input').oninput = updateComposerMeta;
$('composer-input').onkeydown = (e) => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); $('btn-send').click(); } };
$('btn-send').onclick = () => { const v = $('composer-input').value; if (!v.trim()) return; $('composer-input').value = ''; updateComposerMeta(); if (activeMode === 'humanizer') runHumanizer(v, false); else sendLocalChat(v); };
$('btn-hum-check').onclick = () => { const v = $('composer-input').value; if (v.trim()) runHumanizer(v, true); };
$('btn-chat-clear').onclick = () => { const c = activeChat(); if (!c || c.mode !== 'chat') return; c.messages = []; persistChat(c); renderStream(); };
$('btn-cancel-strip').onclick = cancelActiveJob;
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
$('cfg-sync').onchange = () => { $('profile-bar').hidden = $('cfg-sync').checked; updateProfileLabel(); };
$('tab-prof-chat').onclick = () => { appConfig[editingProfile] = collectProfileFields(); populateProfileFields('chat'); };
$('tab-prof-mcp').onclick = () => { appConfig[editingProfile] = collectProfileFields(); populateProfileFields('mcp'); };
$('btn-copy-chat-to-mcp').onclick = async () => { const r = await fetch('/api/config/copy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ from: 'chat', to: 'mcp' }) }); appConfig = await r.json(); populateProfileFields(editingProfile); showToast(t('profileCopied')); };
$('btn-copy-mcp-to-chat').onclick = async () => { const r = await fetch('/api/config/copy', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ from: 'mcp', to: 'chat' }) }); appConfig = await r.json(); populateProfileFields(editingProfile); showToast(t('profileCopied')); };
$('btn-cfg-save').onclick = saveSettings;
$('btn-cfg-reset').onclick = async () => { const r = await fetch('/api/config/reset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ profile: 'all' }) }); appConfig = await r.json(); populateSettingsDialog(); applyUiLang(); showToast(t('resetDone')); };

$('btn-update-quick').onclick = async () => { await loadConfig(); switchSettingsPane('upd'); if (!settingsDlg.open) settingsDlg.showModal(); if (appConfig.auto_update !== false) checkUpdates(false); };
$('btn-upd-check').onclick = () => checkUpdates(false);
$('btn-upd-apply').onclick = applyUpdate;
$('btn-upd-restart').onclick = restartVerba;
$('btn-banner-dismiss').onclick = () => { $('update-banner').hidden = true; };

$('btn-theme-cycle').onclick = async () => {
  const order = ['system', 'dark', 'light'];
  const next = order[(order.indexOf(appConfig.theme || 'system') + 1) % order.length];
  appConfig.theme = next; withCrossfade(() => applyTheme(next)); play($('theme-icon').closest('svg'), 'a-turn');
  await fetch('/api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ theme: next }) });
};
$('ui-lang-select').onchange = async () => {
  appConfig.ui_language = $('ui-lang-select').value; applyUiLang();
  await fetch('/api/config', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ui_language: appConfig.ui_language }) });
};
$('btn-check-status').onclick = async () => {
  if (isBusy) return;
  setBusy(true, t('checking')); setProgress(40);
  let ok = false;
  try {
    const res = await fetch('/api/status', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    const data = await res.json();
    const lines = String(data.status_text || data.error || '').split('\n').filter((ln) => ln.trim());
    const isBad = (ln) => /\b(ERROR|MISSING|UNAVAILABLE)\b/.test(ln);
    ok = res.ok && lines.length > 0 && !lines.some(isBad);
    lines.forEach((ln) => addLog(isBad(ln) || !res.ok ? 'WARN' : 'INFO', ln));
  } catch (e) { addLog('ERROR', e.message); }
  finally { setBusy(false); }
  if (!ok && $('console-drawer').hidden) $('btn-toggle-console').click();
  showToast(t(ok ? 'checkOk' : 'checkBad'));
};

document.addEventListener('keydown', (e) => { if ((e.metaKey || e.ctrlKey) && e.key === ',') { e.preventDefault(); $('btn-open-settings').click(); } });
window.addEventListener('storage', (e) => { if (e.key === 'color-scheme') applyTheme(e.newValue || 'system'); });

/* ---------- Boot ---------- */
(async function boot() {
  await loadConfig();
  await refreshHealth();
  await loadModels();
  try { const res = await fetch('/api/chats'); const data = await res.json(); chats = data.chats || []; noteStorage(data); } catch {}
  const firstHum = chats.find((c) => c.mode === 'humanizer');
  if (firstHum) activeChatId = firstHum.id;
  else { createNewChat('humanizer', false); activeChatId = chats[0].id; }
  syncModeUI(); renderChatList(); renderStream(); updateInspector();
  // With automatic updates off, GitHub is contacted only when the check button is pressed
  if (appConfig.auto_update !== false) setTimeout(() => checkUpdates(true), 600);
  setInterval(refreshHealth, 15000);
})();
</script>
</body>
</html>
"""


def _check_ollama_health(*, allow_remote_ollama: bool = False) -> bool:
    try:
        url = app_config.get_profile("chat").get("ollama_base_url", server.OLLAMA_BASE_URL)
        if not allow_remote_ollama and not app_config.is_loopback_url(url):
            return False
        req = urllib.request.Request(f"{url}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def _list_ollama_models(*, allow_remote_ollama: bool = False) -> dict[str, Any]:
    cfg = app_config.load_config()
    url = app_config.get_profile("chat").get("ollama_base_url", server.OLLAMA_BASE_URL)
    default_chat_model = cfg.get("chat_hub", {}).get("default_model", app_config.DEFAULT_CHAT_HUB["default_model"])
    models: list[dict[str, Any]] = []
    if allow_remote_ollama or app_config.is_loopback_url(url):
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


def _parse_chat_stream_options(
    raw_opts: Any,
    hub_defaults: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    import math

    if raw_opts is None:
        raw_opts = {}
    if not isinstance(raw_opts, dict):
        return None, "Invalid options: must be an object."

    opts: dict[str, Any] = {}
    float_keys = (
        ("temperature", 0.7),
        ("top_p", 0.8),
        ("min_p", 0.05),
        ("repeat_penalty", 1.05),
    )
    for key, fallback in float_keys:
        val = raw_opts.get(key, hub_defaults.get(key, fallback))
        if isinstance(val, bool):
            return None, f"Invalid option '{key}': must be a number."
        try:
            fval = float(val)
        except (TypeError, ValueError):
            return None, f"Invalid option '{key}': must be a number."
        if not math.isfinite(fval):
            return None, f"Invalid option '{key}': must be finite."
        opts[key] = fval

    int_keys = (
        ("top_k", 20),
        ("num_ctx", 8192),
        ("num_predict", 4096),
    )
    for key, fallback in int_keys:
        val = raw_opts.get(key, hub_defaults.get(key, fallback))
        if isinstance(val, bool):
            return None, f"Invalid option '{key}': must be an integer."
        try:
            if isinstance(val, float) and not val.is_integer():
                return None, f"Invalid option '{key}': must be an integer."
            opts[key] = int(val)
        except (TypeError, ValueError):
            return None, f"Invalid option '{key}': must be an integer."

    seed_raw = raw_opts.get("seed", 0)
    if seed_raw is None or seed_raw == "":
        seed_val = 0
    elif isinstance(seed_raw, bool):
        return None, "Invalid option 'seed': must be an integer."
    else:
        try:
            if isinstance(seed_raw, float) and not seed_raw.is_integer():
                return None, "Invalid option 'seed': must be an integer."
            seed_val = int(seed_raw)
        except (TypeError, ValueError):
            return None, "Invalid option 'seed': must be an integer."
    if seed_val > 0:
        opts["seed"] = seed_val
    return opts, None


def _format_sse(event: str, payload: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode("utf-8")


class StyleEditorHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _allow_remote_ollama(self) -> bool:
        return bool(getattr(self.server, "allow_remote_ollama", False))

    def _allowed_hosts(self) -> set[str]:
        hosts = {"127.0.0.1", "localhost", "::1"}
        if getattr(self.server, "allow_remote_bind", False):
            bind_host = str(getattr(self.server, "bind_host", "")).strip().lower()
            if bind_host and bind_host not in ("0.0.0.0", "::"):
                hosts.add(bind_host)
        return hosts

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )

    def _check_host_header(self) -> bool:
        from urllib.parse import urlparse

        raw_host = (self.headers.get("Host") or "").strip()
        if not raw_host:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden Host header."})
            return False
        if any(ch in raw_host for ch in ("/", "\\", "@", " ")):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden Host header."})
            return False
        try:
            parsed = urlparse(f"http://{raw_host}")
            hostname = (parsed.hostname or "").lower()
            port = parsed.port
        except ValueError:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden Host header."})
            return False
        expected_port = int(self.server.server_address[1])
        if hostname not in self._allowed_hosts():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden Host header."})
            return False
        if port != expected_port and not (expected_port == 80 and port is None):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden Host header."})
            return False
        return True

    def _check_post_security(self) -> bool:
        from urllib.parse import urlparse

        if not self._check_host_header():
            return False
        origin = (self.headers.get("Origin") or "").strip()
        if origin:
            try:
                parsed = urlparse(origin)
                o_host = (parsed.hostname or "").lower()
                o_port = parsed.port
            except ValueError:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden Origin header."})
                return False
            expected_port = int(self.server.server_address[1])
            if (
                parsed.scheme != "http"
                or o_host not in self._allowed_hosts()
                or (o_port != expected_port and not (expected_port == 80 and o_port is None))
            ):
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden Origin header."})
                return False
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self._send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Content-Type must be application/json."})
            return False
        return True

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self._send_security_headers()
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
        if not self._check_host_header():
            return
        if self.path in ("/", "/index.html"):
            raw = INDEX_HTML.replace("__VERSION__", updater.get_local_version(), 1).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self.end_headers()
            self.wfile.write(raw)
            return
        if self.path == "/api/health":
            allow_remote = self._allow_remote_ollama()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": _check_ollama_health(allow_remote_ollama=allow_remote),
                    "ollama_url": app_config.get_profile("chat").get("ollama_base_url", server.OLLAMA_BASE_URL),
                },
            )
            return
        if self.path == "/api/models":
            self._send_json(HTTPStatus.OK, _list_ollama_models(allow_remote_ollama=self._allow_remote_ollama()))
            return
        if self.path == "/api/config":
            meta = app_config.load_config_with_meta()
            payload = dict(meta["config"])
            if meta["corrupted_backup"]:
                payload["corrupted_backup"] = meta["corrupted_backup"]
            self._send_json(HTTPStatus.OK, payload)
            return
        if self.path == "/api/chats":
            self._send_json(HTTPStatus.OK, app_config.load_chats_with_meta())
            return
        if self.path == "/api/update/check":
            self._send_json(HTTPStatus.OK, updater.check_for_updates())
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    def do_POST(self) -> None:  # noqa: N802
        global _active_cancel_event

        if not self._check_post_security():
            return

        if self.path == "/api/config":
            body, err = self._read_json_body()
            if err is not None:
                self._send_json(err[0], {"error": err[1]}); return
            assert body is not None
            if not self._allow_remote_ollama():
                for prof_key in ("chat", "mcp"):
                    prof_obj = body.get(prof_key)
                    if isinstance(prof_obj, dict) and "ollama_base_url" in prof_obj:
                        candidate_url = str(prof_obj.get("ollama_base_url") or "").strip()
                        if candidate_url and not app_config.is_loopback_url(candidate_url):
                            self._send_json(
                                HTTPStatus.BAD_REQUEST,
                                {"error": "Remote ollama_base_url requires --allow-remote-ollama."},
                            )
                            return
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
                self._send_json(HTTPStatus.OK, app_config.upsert_chat_with_meta(body))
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
                self._send_json(HTTPStatus.OK, app_config.upsert_chat_with_meta(body))
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if self.path == "/api/update/apply":
            if not _job_lock.acquire(blocking=False):
                self._send_json(HTTPStatus.CONFLICT, {"ok": False, "error": "Another job is already running."}); return
            try:
                self._send_json(HTTPStatus.OK, updater.apply_update())
            finally:
                _job_lock.release()
            return

        if self.path == "/api/update/restart":
            if not _job_lock.acquire(blocking=False):
                self._send_json(HTTPStatus.CONFLICT, {"restarting": False, "error": "Another job is already running."}); return
            restart_argv = [arg for arg in sys.argv if arg != "--open"]
            self._send_json(HTTPStatus.OK, {"restarting": True})
            threading.Timer(0.4, lambda: os.execv(sys.executable, [sys.executable, *restart_argv])).start()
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

            cfg = app_config.load_config()
            hub_defaults = cfg.get("chat_hub", app_config.DEFAULT_CHAT_HUB)
            ollama_url = app_config.get_profile("chat").get("ollama_base_url", server.OLLAMA_BASE_URL)
            if not self._allow_remote_ollama() and not app_config.is_loopback_url(ollama_url):
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"error": "Remote ollama_base_url requires --allow-remote-ollama."},
                )
                return
            model = str(body.get("model") or hub_defaults.get("default_model", app_config.DEFAULT_CHAT_HUB["default_model"])).strip()
            system_prompt = str(body.get("system_prompt") if body.get("system_prompt") is not None else hub_defaults.get("system_prompt", "")).strip()
            keep_alive = str(body.get("keep_alive") or hub_defaults.get("keep_alive", "2m")).strip()

            opts, opt_err = _parse_chat_stream_options(body.get("options"), hub_defaults)
            if opt_err is not None or opts is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": opt_err or "Invalid options."}); return

            msgs: list[dict[str, str]] = []
            if system_prompt:
                msgs.append({"role": "system", "content": system_prompt})
            for item in raw_msgs[-60:]:
                if isinstance(item, dict) and item.get("role") in ("user", "assistant", "system"):
                    msgs.append({"role": str(item["role"]), "content": str(item.get("content", ""))})
            if not msgs or (len(msgs) == 1 and msgs[0]["role"] == "system"):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "messages list cannot be empty."}); return

            if not _job_lock.acquire(blocking=False):
                self._send_json(HTTPStatus.CONFLICT, {"error": "Another job is already running."}); return

            cancel_ev = threading.Event()
            worker_started = False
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

            try:
                with _cancel_lock:
                    _active_cancel_event = cancel_ev
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self._send_security_headers()
                self.end_headers()
                self.close_connection = True
                threading.Thread(target=chat_worker, daemon=True).start()
                worker_started = True
            except Exception:
                if not worker_started:
                    with _cancel_lock:
                        if _active_cancel_event is cancel_ev:
                            _active_cancel_event = None
                    _job_lock.release()
                raise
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
            worker_started = False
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

            try:
                with _cancel_lock:
                    _active_cancel_event = cancel_ev
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self._send_security_headers()
                self.end_headers()
                self.close_connection = True
                threading.Thread(target=worker, daemon=True).start()
                worker_started = True
            except Exception:
                if not worker_started:
                    with _cancel_lock:
                        if _active_cancel_event is cancel_ev:
                            _active_cancel_event = None
                    _job_lock.release()
                raise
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


def create_server(
    host: str = "127.0.0.1",
    port: int = 7860,
    *,
    allow_remote_bind: bool = False,
    allow_remote_ollama: bool = False,
) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), StyleEditorHandler)
    httpd.daemon_threads = True
    httpd.allow_remote_bind = bool(allow_remote_bind)  # type: ignore[attr-defined]
    httpd.allow_remote_ollama = bool(allow_remote_ollama or os.getenv("VERBA_ALLOW_REMOTE_OLLAMA") == "1")  # type: ignore[attr-defined]
    httpd.bind_host = host  # type: ignore[attr-defined]
    return httpd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verba (style-editor) — Local AI Hub & 9-Detector Humanizer.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=7860, help="Bind port (default: 7860)")
    parser.add_argument("--open", action="store_true", help="Open browser automatically")
    parser.add_argument(
        "--allow-remote-bind",
        action="store_true",
        help="Allow binding outside localhost (unsafe on untrusted networks).",
    )
    parser.add_argument(
        "--allow-remote-ollama",
        action="store_true",
        help="Allow connecting to a non-loopback Ollama server URL.",
    )
    args = parser.parse_args(argv)

    loopback_hosts = {"127.0.0.1", "localhost", "::1"}
    if args.host.strip().lower() not in loopback_hosts:
        if not args.allow_remote_bind:
            print(
                f"Refusing to bind Verba to non-loopback host '{args.host}' without --allow-remote-bind.",
                file=sys.stderr,
            )
            return 2
        print(
            f"WARNING: Binding Verba to '{args.host}' exposes local chats and controls to the network!",
            file=sys.stderr,
        )

    httpd = create_server(
        args.host,
        args.port,
        allow_remote_bind=args.allow_remote_bind,
        allow_remote_ollama=args.allow_remote_ollama,
    )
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
