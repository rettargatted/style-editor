#!/usr/bin/env python3
"""Standalone terminal CLI & interactive chat for style-editor (EN / RU / UK, 100% local)."""

from __future__ import annotations

import argparse
import json
import os
import sys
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


def _print_progress(cur: float, total: float, msg: str) -> None:
    print(f"  [{int(cur)}/{int(total)}] {msg}", file=sys.stderr, flush=True)


def _format_check(res: dict) -> str:
    lines = [
        f"Language: {res['language']} | Combined AI Score: {res['score_pct']}% "
        f"({'PASS' if res['passed'] else 'FLAGGED'})"
    ]
    for label, key in (
        ("Desklib DeBERTa", "desklib_ai_pct"),
        ("RAID+MAGE ModernBERT", "raid_mage_ai_pct"),
        ("SuperAnnotate RAID", "superannotate_ai_pct"),
        ("RoBERTa", "roberta_ai_pct"),
        ("ModernBERT-8K", "modernbert_ai_pct"),
        ("RADAR Paraphrase", "radar_paraphrase_pct"),
        ("XLM-RoBERTa (RU/UK)", "xlm_ai_pct"),
        ("MAGE Longformer (diagnostic)", "mage_ai_pct"),
        ("Fast-DetectGPT (diagnostic)", "fast_detectgpt_pct"),
    ):
        val = res.get(key)
        if val is not None:
            lines.append(f"  {label}: {val}%")
    missing = res.get("missing_detectors") or []
    if missing:
        lines.append(f"  Missing required detectors: {', '.join(missing)}")
    issues = res.get("issues") or []
    if issues:
        lines.append("Notes:")
        for item in issues:
            lines.append(f"  - {item}")
    return "\n".join(lines)


def _run_once(
    text: str,
    *,
    lang: str,
    check_only: bool,
    as_json: bool,
    output_path: str | None,
) -> int:
    cleaned = text.strip()
    if not cleaned:
        print("Error: input text is empty.", file=sys.stderr)
        return 1
    if len(cleaned) > MAX_TEXT_CHARS:
        print(f"Error: input exceeds {MAX_TEXT_CHARS:,} characters.", file=sys.stderr)
        return 1

    if check_only:
        norm_lang = server._normalize_language(lang, cleaned)
        cfg = server.app_config.get_profile("chat")
        res = server._analyze_ai_score(cleaned, norm_lang)
        res["language"] = norm_lang
        short_en = norm_lang == "en" and server._is_short_en(cleaned)
        missing = server._missing_required_detectors(
            res,
            norm_lang,
            short_en=short_en,
            cfg=cfg,
            require_paraphrase=bool(cfg.get("strict_paraphrase_gate", True)),
        )
        sent_audit = server._build_sentence_audit(cleaned, norm_lang, res, cfg, score_loaded_neural=False)
        light, repair = server._evaluate_traffic_light(cleaned, norm_lang, res, sent_audit, cfg)
        res["missing_detectors"] = missing
        res["traffic_light"] = light
        res["repair_instructions"] = repair
        res["passed"] = (
            not missing
            and light == "green"
            and (
                res["score_pct"] <= int(cfg.get("target_ai_pct_ru_uk", server.TARGET_AI_PCT))
                if norm_lang != "en"
                else True
            )
        )
        server._release_neural_detectors()
        out = json.dumps(res, ensure_ascii=False, indent=2) if as_json else _format_check(res)
        if output_path:
            Path(output_path).write_text(out + "\n", encoding="utf-8")
        else:
            print(out)
        return 0

    res = server._polish_style_sync(
        cleaned,
        language=lang,
        mode="max",
        progress_cb=None if as_json else _print_progress,
        profile="chat",
    )
    notes = res.get("detector_notes") or []
    has_err = any(str(n).startswith("ОШИБКА:") for n in notes)
    status = str(res.get("status") or "NEEDS_REVIEW")
    is_ready = status == "READY" and bool(res.get("ready", True))

    if as_json:
        out = json.dumps(res, ensure_ascii=False, indent=2)
    else:
        out = res.get("text", "")

    if output_path:
        Path(output_path).write_text(out + "\n", encoding="utf-8")
    else:
        print(out)

    if not as_json:
        light = str(res.get("traffic_light") or "yellow").upper()
        if not is_ready:
            reason = str(res.get("not_ready_reason") or "").strip()
            if not reason:
                reason = str(notes[0]) if notes else f"status={status}, after={res.get('ai_score_after')}%"
            print(f"НЕ ГОТОВО: {reason}", file=sys.stderr)
            for mw in (res.get("meaning_warnings") or [])[:5]:
                print(f"  ! Смысл: {mw.get('reason', '')}", file=sys.stderr)
        print(
            f"[status={status} light={light} passes={res.get('passes_used')} "
            f"after={res.get('ai_score_after')}%]",
            file=sys.stderr,
        )
        for item in (res.get("repair_instructions") or [])[:4]:
            print(f"  ! {item}", file=sys.stderr)
        if has_err:
            for n in notes:
                if str(n).startswith("ОШИБКА:"):
                    print(n, file=sys.stderr)
    if has_err:
        return 1
    return 0 if is_ready else 2


def _interactive_chat(lang: str, check_only: bool) -> int:
    print("style-editor interactive chat (100% local, EN/RU/UK)")
    print("Paste your text, then press Enter on a blank line (or type /go).")
    print("Commands: /lang <auto|en|ru|uk> | /check | /status | /help | /quit\n")
    buf: list[str] = []
    while True:
        try:
            prompt = f"[{lang}{' check' if check_only else ''}] > " if not buf else "... "
            line = input(prompt)
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            return 0

        cmd = line.strip()
        if not buf and cmd in ("/quit", "/exit", "quit", "exit"):
            print("Bye.")
            return 0
        if not buf and cmd == "/help":
            print("Commands: /lang <auto|en|ru|uk>, /check (toggle), /status, /go, /quit")
            continue
        if not buf and cmd == "/status":
            print(server.check_humanizer_status())
            print()
            continue
        if not buf and cmd == "/check":
            check_only = not check_only
            print(f"Check-only mode: {'ON' if check_only else 'OFF'}\n")
            continue
        if not buf and cmd.startswith("/lang"):
            parts = cmd.split()
            if len(parts) == 2 and parts[1] in ("auto", "en", "ru", "uk"):
                lang = parts[1]
                print(f"Language set to: {lang}\n")
            else:
                print("Usage: /lang <auto|en|ru|uk>\n")
            continue

        if cmd == "/go" or (buf and cmd == ""):
            payload = "\n".join(buf).strip()
            buf.clear()
            if not payload:
                continue
            print()
            _run_once(payload, lang=lang, check_only=check_only, as_json=False, output_path=None)
            print()
            continue

        if cmd != "":
            buf.append(line)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Standalone local AI Humanizer CLI & interactive chat (EN / RU / UK)."
    )
    parser.add_argument("text", nargs="?", help="Text to humanize (omit for stdin or interactive chat).")
    parser.add_argument("-f", "--file", help="Read input text from a UTF-8 file.")
    parser.add_argument("-o", "--output", help="Write result to a UTF-8 file.")
    parser.add_argument(
        "-l",
        "--lang",
        default="auto",
        choices=["auto", "en", "ru", "uk"],
        help="Input language (default: auto).",
    )
    parser.add_argument("--check", action="store_true", help="Only run AI-score check (no rewrite).")
    parser.add_argument("--status", action="store_true", help="Check Ollama, models, and 9 detectors.")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON.")
    args = parser.parse_args(argv)

    if args.status:
        status_text = server.check_humanizer_status()
        print(status_text)
        ok = (
            "Ollama: OK" in status_text
            and "MISSING" not in status_text
            and status_text.count("READY") == server.EXPECTED_DETECTOR_COUNT
        )
        return 0 if ok else 1

    if args.file:
        p = Path(args.file)
        if not p.is_file():
            print(f"Error: file not found: {p}", file=sys.stderr)
            return 1
        text = p.read_text(encoding="utf-8")
        return _run_once(
            text, lang=args.lang, check_only=args.check, as_json=args.json, output_path=args.output
        )

    if args.text is not None:
        return _run_once(
            args.text, lang=args.lang, check_only=args.check, as_json=args.json, output_path=args.output
        )

    if not sys.stdin.isatty():
        text = sys.stdin.read()
        return _run_once(
            text, lang=args.lang, check_only=args.check, as_json=args.json, output_path=args.output
        )

    return _interactive_chat(args.lang, args.check)


if __name__ == "__main__":
    raise SystemExit(main())
