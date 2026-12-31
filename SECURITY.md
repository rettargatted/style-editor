# Security and privacy

`style-editor` is designed so drafts and documents never leave your computer during rewriting or detection — whether used standalone (`ui.py`, `cli.py`) or connected via MCP (`server.py`). Every claim below can be verified directly in [server.py](server.py), [ui.py](ui.py), [cli.py](cli.py), and [scripts/](scripts/): plain Python, no telemetry, no remote API keys, no background daemon of its own.

## In short

- **100% local inference:** rewriting runs against your local Ollama instance (`127.0.0.1:11434`), and detection runs locally with `HF_HUB_OFFLINE=1`.
- **Loopback-only Web Hub (`ui.py`):** binds strictly to `127.0.0.1:7860` by default, accepts one active job at a time (`409` on concurrent calls to prevent RAM thrashing), enforces a 100,000-character limit, and persists local chat history **only** on your own machine (`~/.style-editor/chats.json`).
- **Optional GitHub update checker (`updater.py`):** when `ui.py` starts (and `auto_update` is enabled), it checks `api.github.com/repos/rettargatted/style-editor/commits/main` and `raw.githubusercontent.com` for newer versions without sending any text or user data. It refuses to overwrite dirty git worktrees or `.venv`. To turn it off, clear **Check and install automatically** in **Settings → Updates**. The window then contacts GitHub only when you press the update check button yourself.
- **No accounts, keys, or telemetry:** nothing is sent to third-party humanizers, AI detectors, analytics services, or author servers.
- **No silent edits to your AI client:** the installer prints copy-paste commands and does not touch `~/.claude/`, `~/.cursor/`, `~/.codex/`, `~/.gemini/`, or client configs without your explicit consent.

## Reads

| What | When | Why |
|---|---|---|
| Text submitted to `polish_style`, `check_ai_score`, `ui.py`, or `cli.py` | Only when you or your AI client submits it | To analyze, rewrite, and guard facts locally |
| Local Hugging Face model cache (`~/.cache/huggingface/hub`) | When detectors run | To load the 7 downloaded offline neural detectors |
| Local Ollama HTTP API (`http://127.0.0.1:11434`) | During rewriting and status checks | To list, load, call, and unload local models |
| Environment variables (`OLLAMA_BASE_URL`, `STYLE_EDITOR_*`, `HF_HUB_OFFLINE`) | At startup | Optional local overrides |

## Writes

| Where | What |
|---|---|
| `<repo>/.venv/` | Isolated Python virtual environment created during installation |
| `~/.cache/huggingface/hub/` | 9 neural detector model weights (~10 GB total, downloaded once at setup) |
| Ollama's local model store | `hip-llama3-8b:latest` (~9.0 GB `int8` or ~5.5 GB `int4`), optional `raiw-text-rewriter-12b` (~8.5 GB), and optional `dolphin3:8b` (~4.9 GB) |
| `-o <file>` (optional, `cli.py` only) | Writes polished text only to the explicit path you pass |
| `~/.style-editor/config.json` | Dual-profile settings (`sync_profiles`, `auto_update`, thresholds, `chat_hub` defaults, theme, UI language) |
| `~/.style-editor/chats.json` | Local Humanizer & AI Chat history created in `ui.py` (never sent externally) |
| Temporary build directory (auto-deleted) | Intermediate safetensors shards during `scripts/build_hip_llama3_8b.py` — removed as soon as Ollama import finishes |
| `stderr` log lines | Diagnostic progress and guard rejection reasons (never sent externally) |

`server.py` never writes drafts to disk. `ui.py` stores chat threads locally in `~/.style-editor/chats.json` so you can switch between Humanizer and Local AI Chat sessions across restarts.

## Downloads (setup only)

Network access is used **only** during one-time installation:
- Python packages from PyPI (`requirements.txt`).
- `NousResearch/Meta-Llama-3-8B` + `YixuanEvenXu/Llama-3-8B-HIP-adapter` from Hugging Face (merged locally, then deleted).
- `hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M` via Ollama (optional, RU/UK).
- 9 detector models listed in [scripts/download_detectors.py](scripts/download_detectors.py).
- Optional uncensored local chat model `dolphin3:8b` via Ollama (`--with-chat` / `-WithChat`).

At runtime, text processing and AI detection (`HF_HUB_OFFLINE=1`) make **zero** external network requests. The only optional outbound request in `ui.py` is checking GitHub for new Verba releases (zero user text sent; can be turned off in Settings).

## Runs

- On-demand stdio MCP server (`server.py`) launched by your AI client, **or**
- Foreground standalone Web Chat UI (`ui.py`, `127.0.0.1:7860`), **or**
- Foreground terminal CLI / interactive chat (`cli.py`).
- Automatic memory cleanup: detector PyTorch caches are freed before calling Ollama, and Ollama models are unloaded (`keep_alive=0`) before final detector diagnostics and before returning.

## Removal

To uninstall completely:

```bash
# 1. Remove from Claude Code (if added)
claude mcp remove -s user style-editor

# 2. Remove local Ollama models
ollama rm hip-llama3-8b:latest
ollama rm hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M

# 3. Delete the repository folder (including .venv)
rm -rf ~/style-editor
```

Remove the `style-editor` entry from any other AI client config you edited (see [docs/CLIENTS.md](docs/CLIENTS.md)). Cached detector folders in `~/.cache/huggingface/hub/` can also be removed manually if desired.

## Reporting a security issue

Please open a private security advisory or an issue at [github.com/rettargatted/style-editor/issues](https://github.com/rettargatted/style-editor/issues). Do not include private essays, tokens, or personal paths in public issue reports.
