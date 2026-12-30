# Security and privacy

`style-editor` is designed so drafts and documents never leave your computer during rewriting or detection — whether used standalone (`ui.py`, `cli.py`) or connected via MCP (`server.py`). Every claim below can be verified directly in [server.py](server.py), [ui.py](ui.py), [cli.py](cli.py), and [scripts/](scripts/): plain Python, no telemetry, no remote API keys, no background daemon of its own.

## In short

- **100% local inference:** rewriting runs against your local Ollama instance (`127.0.0.1:11434`), and detection runs locally with `HF_HUB_OFFLINE=1`.
- **Loopback-only Web Chat UI:** `ui.py` binds strictly to `127.0.0.1:7860` by default, accepts one active job at a time (`409` on concurrent calls to prevent RAM thrashing), enforces a 100,000-character limit, and does **not** persist chat history to disk.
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
| `~/.cache/huggingface/hub/` | 7 neural detector model weights (~7.2 GB total, downloaded once at setup) |
| Ollama's local model store | `hip-llama3-8b:latest` (~9.0 GB `int8` or ~5.5 GB `int4`) and optional `raiw-text-rewriter-12b` (~8.5 GB) |
| `-o <file>` (optional, `cli.py` only) | Writes polished text only to the explicit path you pass |
| `~/.style-editor/config.json` | Optional dual-profile settings (`sync_profiles`, thresholds, theme, UI language) — never stores drafts or history |
| Temporary build directory (auto-deleted) | Intermediate safetensors shards during `scripts/build_hip_llama3_8b.py` — removed as soon as Ollama import finishes |
| `stderr` log lines | Diagnostic progress and guard rejection reasons (never sent externally) |

Neither `server.py` nor `ui.py` writes your drafts to disk, history files, or databases.

## Downloads (setup only)

Network access is used **only** during one-time installation:
- Python packages from PyPI (`requirements.txt`).
- `NousResearch/Meta-Llama-3-8B` + `YixuanEvenXu/Llama-3-8B-HIP-adapter` from Hugging Face (merged locally, then deleted).
- `hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M` via Ollama (optional, RU/UK).
- 7 detector models listed in [scripts/download_detectors.py](scripts/download_detectors.py).

At runtime with `HF_HUB_OFFLINE=1`, zero external network requests are made.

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
