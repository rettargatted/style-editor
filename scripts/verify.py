#!/usr/bin/env python3
"""Quick or full verification suite for the style-editor MCP server."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server


async def run_checks(full: bool) -> None:
    print("=== 1. MCP TOOL SCHEMA ===", flush=True)
    tools = await server.mcp.list_tools()
    names = {t.name for t in tools}
    for req in ("polish_style", "check_ai_score", "check_humanizer_status"):
        assert req in names, f"Missing MCP tool: {req}"
    for t in tools:
        if t.name == "polish_style":
            d = t.model_dump()
            schema = d.get("inputSchema") or d.get("input_schema") or {}
            assert "ctx" not in schema.get("properties", {}), "Internal ctx leaked into MCP schema!"
            print("polish_style schema OK:", json.dumps(schema, ensure_ascii=False), flush=True)

    print("\n=== 2. STATUS (OLLAMA + MODELS + 9 DETECTORS) ===", flush=True)
    status = server.check_humanizer_status()
    print(status, flush=True)
    assert "Ollama: OK" in status, "Ollama is not running on 127.0.0.1:11434"
    assert "INSTALLED" in status and "MISSING" not in status, "One or more Ollama models are MISSING"
    assert status.count("READY") == 9, f"Expected 9 READY detectors, got {status.count('READY')}"

    print("\n=== 3. EMPTY INPUT ===", flush=True)
    empty = await server.polish_style("")
    assert empty["text"] == "" and empty["status"] == "READY"
    print("Empty input OK", flush=True)

    print("\n=== 4. OFFLINE OLLAMA ERROR HANDLING ===", flush=True)
    old_url = server.OLLAMA_BASE_URL
    server.OLLAMA_BASE_URL = "http://127.0.0.1:19999"
    try:
        long_check = (
            "This offline error handling test passage verifies that the server cleanly reports "
            "a connection error when the local Ollama service is unreachable during processing."
        )
        err = await server.polish_style(long_check, "en")
        assert err["status"] == "NEEDS_REVIEW" and any("ОШИБКА" in n for n in err["detector_notes"])
        print("Offline handling OK:", err["status"], flush=True)
    finally:
        server.OLLAMA_BASE_URL = old_url

    if full:
        print("\n=== 5. FULL EN REWRITE ===", flush=True)
        en_sample = (
            "Small retail businesses rarely struggle because customers dislike their products. "
            "More often, they lose cash flow and management time to repetitive back-office tasks "
            "that consume nearly half the workweek. On a typical Tuesday morning, a store manager "
            "spends hours matching supplier invoices against bank statements, and by the afternoon "
            "she is answering ten separate buyer messages asking about delivery status.\n\n"
            "When a ten-person retailer expands to a second or third location, shared inventory "
            "spreadsheets quickly stop being reliable. If one employee forgets to update stock "
            "counts after a busy weekend, the warehouse runs out of its top-selling SKU by Thursday."
        )
        t0 = time.time()
        er = await server.polish_style(en_sample, "en")
        print(f"EN ({time.time() - t0:.1f}s): status={er['status']} passes={er['passes_used']} after={er['ai_score_after']}%", flush=True)
        print(er["text"], flush=True)

        print("\n=== 6. FULL RU REWRITE ===", flush=True)
        ru = await server.polish_style(
            "Автоматизация отчётности помогает небольшим командам экономить около 6 часов каждую неделю и снижает количество ошибок при проверке счетов.",
            "ru",
        )
        print(f"RU: status={ru['status']} after={ru['ai_score_after']}% | {ru['text']}", flush=True)

        print("\n=== 7. FULL UK REWRITE ===", flush=True)
        uk = await server.polish_style(
            "Автоматизація звітності допомагає невеликим командам економити близько 6 годин щотижня та зменшує кількість помилок під час перевірки рахунків.",
            "uk",
        )
        assert not server._RU_ONLY_CHARS_RE.search(uk["text"]), "Russian-only characters appeared in UK output!"
        print(f"UK: status={uk['status']} after={uk['ai_score_after']}% | {uk['text']}", flush=True)
        print("\nALL FULL CHECKS PASSED!", flush=True)
    else:
        print("\nALL QUICK CHECKS PASSED!", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="Run fast schema/status/empty/offline checks (default).")
    parser.add_argument("--full", action="store_true", help="Also run live EN/RU/UK rewrite checks.")
    args = parser.parse_args()
    asyncio.run(run_checks(args.full))


if __name__ == "__main__":
    main()
