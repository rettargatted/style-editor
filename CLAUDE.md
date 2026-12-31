# CLAUDE.md — Verba (`style-editor`) Developer & Handoff Guide

Local-first AI Hub & 9-detector Humanizer (EN / RU / UK) with a neutral Light/Dark web UI (`ui.py`), terminal CLI (`cli.py`), MCP server (`server.py`), and safe GitHub auto-updater (`updater.py`).

## Key Architecture

| File | Role |
|---|---|
| `VERSION` | Current app version (`2.2.0`), read by `updater.py` and shown in `ui.py` |
| `server.py` | MCP server (`polish_style`, `check_ai_score`, `check_humanizer_status`) + 9 offline neural detectors (`HF_HUB_OFFLINE=1`) + batched EN wave engine + surgical sentence-RADAR repair + fact/clock-time/emoji/1st-person guards |
| `config.py` | Atomic persistent storage: `~/.style-editor/config.json` (`sync_profiles`, `auto_update`, `chat`/`mcp` dual profiles, `chat_hub` defaults) & `~/.style-editor/chats.json` (persistent multi-chat history) |
| `updater.py` | GitHub auto-updater for `rettargatted/style-editor` (`main`): safe `git pull --ff-only` or anti-zip-slip archive update; never overwrites dirty git worktrees or `.venv`; re-installs `requirements.txt` only if sha256 changed |
| `ui.py` | Zero-dependency loopback web hub (`http://127.0.0.1:7860`) in a neutral monochrome Light+Dark style (OS theme synced by default): `Humanizer` + `Local AI Chat` (`verba-uncensored:latest` / `dolphin3:8b`), 9-detector traffic-light inspector, Model Control Deck, live SSE console, and tabbed Settings `<dialog>` |
| `cli.py` | Interactive terminal chat and file-based humanizer (`-f`, `-o`, `--check`, `--lang`) |
| `scripts/Modelfile.verba-uncensored` | Builds `verba-uncensored:latest` on top of `huihui_ai/qwen3-abliterated:14b` (`num_ctx=12288`, optimal for 16 GB unified RAM / VRAM with `OLLAMA_FLASH_ATTENTION=1` & `OLLAMA_KV_CACHE_TYPE=q8_0`) |
| `scripts/download_detectors.py` | Pre-downloads all 9 offline Hugging Face detector checkpoints (ignores duplicate `onnx/*` & `flax_*` weights) |
| `scripts/verify.py` | Quick (`--quick`) and full (`--full`) offline verification (`9/9 READY` detectors, MCP schema, Ollama check) |

## Nine Offline Detectors (`HF_HUB_OFFLINE=1`)

**Empirically calibrated hard wave gate for EN (matched live GPTZero 5.0b & ZeroGPT):**
- `desklib/ai-text-detector-v1.01` (`<= 18%`, skipped on `< 80w` short EN)
- `GeorgeDrayson/modernbert-ai-detection-raid-mage` (`<= 15%`, `<= 20%` short EN)
- `SuperAnnotate/ai-detector` (custom RoBERTa-large + single-logit CLS head trained on 44k RAID + 14 LLMs; `<= 20%` on **all** EN lengths including short texts!)
- `fakespot-ai/roberta-base-ai-text-detection-v1` (`<= 25%`)
- `rasbt/ai-text-detector-modernbert` (`<= 25%`, 8K context)
- `TrustSafeAI/RADAR-Vicuna-7B` (`<= 20%` — exact local twin for GPTZero 5.0b `"Possible AI Paraphrasing"`; triggers `_surgical_radar_repair_en` on top 1–2 sentences!)

**Diagnostic-only detectors (shown in UI, do NOT block `READY`):**
- `yaful/MAGE` (false-positived GPTZero-verified `Human 89%` text at `100%`)
- `openai-community/gpt2-medium` (zero-shot ICLR 2024 **Fast-DetectGPT**; false-positived Orwell at `87%`)

**RU / UK detector:**
- `yaya36095/xlm-roberta-text-detector` (`<= 10%` combined target)

## Local Uncensored Chat Models (16 GB RAM Optimal)

1. **`verba-uncensored:latest`** (`huihui_ai/qwen3-abliterated:14b`, ~9.3 GB Q4_K_M) — best all-rounder for RU/UK/EN, coding, and reasoning with zero refusals.
2. **`dolphin3:8b`** (~4.9 GB Q4_K_M) — ultra-fast backup option with huge context headroom.

Recommended Ollama env vars for 16 GB RAM:
```bash
export OLLAMA_FLASH_ATTENTION=1
export OLLAMA_KV_CACHE_TYPE=q8_0
```

## Common Commands (macOS / Linux)

```bash
# Run Verba Web Hub
.venv/bin/python ui.py --open

# Run unit tests (54+ tests, zero network required)
python3 -m py_compile *.py
bash -n scripts/install.sh
.venv/bin/python -m unittest discover -s tests -v

# Verify offline runtime (9/9 READY detectors + Ollama)
HF_HUB_OFFLINE=1 .venv/bin/python scripts/verify.py --quick

# Rebuild uncensored model after editing Modelfile
ollama create verba-uncensored:latest -f scripts/Modelfile.verba-uncensored
```

## Editing Guidelines for Claude Code

- **Privacy:** Never commit personal usernames, emails, local home paths, or tokens to this repository.
- **No silent edits to `~/.claude/`:** Ask the user before editing global AI client settings.
- **Keep the `ui.py` design system:** neutral surfaces, one filled ink button per screen, colour only for scores. Use the CSS tokens in `:root` and the inline SVG sprite (`icon('name')`), never emoji or glyph icons, new accent colours or gradients. Buttons and labels say what they do: no slogans, no explanatory captions, no text under 12px. Every string lives in `I18N` in all three languages.
- **Keep `ui.py` test contracts:** Preserve `<meta name="color-scheme" content="light dark">`, `id="settings-dialog"`, `switch`, `command="--copy"`, `role="status"`, and `"style-editor"` in `INDEX_HTML` (`tests/test_ui_and_cli.py`).
- **Keep CI green on all 3 OSes:** GitHub Actions runs Python 3.11 & 3.12 on `ubuntu-latest`, `macos-latest`, and `windows-latest` without `torch`/`safetensors` installed — mock heavy ML imports in unit tests.
- **After edits:** Run unit tests + `verify.py --quick`, bump `VERSION` when shipping a release so end users receive it via `updater.py`, and wait for 6/6 green GitHub Actions CI.
