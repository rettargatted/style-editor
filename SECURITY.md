# Security and privacy

`style-editor` is designed so drafts and documents never leave your computer during rewriting or detection. Every claim below can be verified directly in [server.py](server.py) and [scripts/](scripts/): plain Python, no telemetry, no remote API keys, no background daemon of its own.

## In short

- **100% local inference:** rewriting runs against your local Ollama instance (`127.0.0.1:11434`), and detection runs locally with `HF_HUB_OFFLINE=1`.
- **No accounts, keys, or telemetry:** nothing is sent to third-party humanizers, AI detectors, analytics services, or author servers.
- **No silent edits to your AI client:** the installer prints copy-paste commands for Claude Code / Claude Desktop and does not touch `~/.claude/` or client configs without your explicit consent.
- **Inspectable source:** standard Python scripts (`server.py`, `scripts/*.py`) and one short shell script (`scripts/install.sh`).

## Reads

| What | When | Why |
|---|---|---|
| Text passed into MCP tool calls (`polish_style`, `check_ai_score`) | Only when your AI client invokes the tool | To analyze, rewrite, and guard facts locally |
| Local Hugging Face model cache (`~/.cache/huggingface/hub`) | When detectors run | To load the 7 downloaded offline neural detectors |
| Local Ollama HTTP API (`http://127.0.0.1:11434`) | During rewriting and status checks | To list, load, call, and unload local models |
| Environment variables (`OLLAMA_BASE_URL`, `STYLE_EDITOR_*`, `HF_HUB_OFFLINE`) | At startup | Optional local overrides |

## Writes

| Where | What |
|---|---|
| `<repo>/.venv/` | Isolated Python virtual environment created during installation |
| `~/.cache/huggingface/hub/` | 7 neural detector model weights (~7.2 GB total, downloaded once at setup) |
| Ollama's local model store | `hip-llama3-8b:latest` (~9.0 GB `int8` or ~5.5 GB `int4`) and optional `raiw-text-rewriter-12b` (~8.5 GB) |
| Temporary build directory (auto-deleted) | Intermediate safetensors shards during `scripts/build_hip_llama3_8b.py` — removed as soon as Ollama import finishes |
| `stderr` log lines | Diagnostic progress and guard rejection reasons (never sent externally) |

`server.py` does **not** write your drafts to disk, history files, or databases.

## Downloads (setup only)

Network access is used **only** during one-time installation:
- Python packages from PyPI (`requirements.txt`).
- `NousResearch/Meta-Llama-3-8B` + `YixuanEvenXu/Llama-3-8B-HIP-adapter` from Hugging Face (merged locally, then deleted).
- `hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M` via Ollama (optional, RU/UK).
- 7 detector models listed in [scripts/download_detectors.py](scripts/download_detectors.py).

At runtime with `HF_HUB_OFFLINE=1`, zero external network requests are made.

## Runs

- One stdio MCP process launched on demand by your AI client (`<repo>/.venv/bin/python <repo>/server.py`).
- Local HTTP calls to `OLLAMA_BASE_URL` (defaults to `http://127.0.0.1:11434`).
- Automatic cleanup: detector PyTorch caches are freed before calling Ollama, and Ollama models are unloaded (`keep_alive=0`) before final detector diagnostics and before returning.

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

To remove the optional prompt block, delete the section you appended to `~/.claude/CLAUDE.md` and `"MCP_TOOL_TIMEOUT"` from `~/.claude/settings.json` if nothing else needs it. Cached detector folders in `~/.cache/huggingface/hub/` can also be removed manually if desired.

## Reporting a security issue

Please open a private security advisory or an issue at [github.com/rettargatted/style-editor/issues](https://github.com/rettargatted/style-editor/issues). Do not include private essays, tokens, or personal paths in public issue reports.
