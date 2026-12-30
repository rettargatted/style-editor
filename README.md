<p align="center"><a href="#installation"><img src="assets/cover-en.png" alt="style-editor: write with AI, sound like a human. A local MCP manuscript proofing card showing AI clichés removed while exact figures (14%, 2 hours) stay intact." width="100%"></a></p>

<h1 align="center">Verba <small>(style-editor)</small></h1>

<p align="center"><img src="assets/verba-logo.svg" alt="Verba logo" width="64" height="64"></p>

<p align="center"><b>A 100% local AI Hub &amp; 9-Detector Humanizer (EN / RU / UK): Telegram-macOS inspired Light &amp; Dark desktop app with an uncensored local AI chat (<code>dolphin3:8b</code>), GitHub auto-updater, and MCP server for ANY AI assistant.</b></p>

<p align="center" id="languages">
<b>English</b> · <a href="docs/i18n/uk.md">Українська</a> · <a href="README.ru.md">Русский</a>
</p>

## Installation

**One message to your AI.** Copy this prompt and send it to the AI assistant you use (Claude Code, Cursor, Codex CLI, Gemini CLI, or Antigravity). It inspects your machine, builds the models locally, verifies everything offline, and helps you connect your client — plus sets up the standalone Web Chat UI (`ui.py`) and CLI (`cli.py`).

```text
Install and set up style-editor for me: https://github.com/rettargatted/style-editor
Read https://raw.githubusercontent.com/rettargatted/style-editor/main/INSTALL.md and follow every step carefully.
Choose the recommended quantization for my RAM and verify the result offline. Ask me only before editing global config files (like ~/.claude/, ~/.cursor/mcp.json, ~/.codex/config.toml, or ~/.gemini/settings.json) or if Python 3.11+, Ollama, or free disk space is missing.
If you have no access to my computer, say so in one sentence, name Claude Code, Cursor, Codex CLI, Gemini CLI, and Antigravity as supported desktop tools (plus standalone ui.py/cli.py), and apply the clean-prose editing rules from that page in this chat.
```

A web chat cannot install local models. In a web chat, the same message applies the clean-prose rules to your current conversation — then paste any draft into your local Web Chat UI (`http://127.0.0.1:7860`).

<p align="center">
<a href="https://github.com/rettargatted/style-editor/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/rettargatted/style-editor/test.yml?branch=main&style=flat-square&label=tests" alt="CI test status"></a>
<a href="#compatibility-and-hardware"><img src="https://img.shields.io/badge/platforms-macOS_%C2%B7_Windows_%C2%B7_Linux-1c211f?style=flat-square" alt="Platforms: macOS, Windows, Linux"></a>
<a href="#how-it-works"><img src="https://img.shields.io/badge/languages-EN_%C2%B7_RU_%C2%B7_UK-1f7a5c?style=flat-square" alt="Languages: EN, RU, UK"></a>
<a href="#nine-offline-detectors"><img src="https://img.shields.io/badge/offline_detectors-9-1c211f?style=flat-square" alt="9 offline neural detectors"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-1c211f?style=flat-square" alt="MIT licence"></a>
</p>

<p align="center">
<a href="#installation">Installation</a> · <a href="#the-difference-in-practice">Practice</a> · <a href="#how-it-works">How it works</a> · <a href="#manual-installation">Manual setup</a> · <a href="#compatibility-and-hardware">Compatibility</a> · <a href="#security-and-privacy">Security</a> · <a href="#questions">Questions</a>
</p>

## Two ways to use it

1. **Standalone Verba Hub (`ui.py`, `http://127.0.0.1:7860`)** — native Telegram-macOS style Light &amp; Dark studio (automatically follows OS theme) with:
   - **Split workspaces:** `✦ Humanizer` + `◈ Uncensored Local AI Chat` (`dolphin3:8b`, live token-by-token streaming, Model Control Deck sliders, presets, safe Markdown + 1-click **Humanize this reply** bridge).
   - Built-in **9-detector traffic-light gate** (including **`SuperAnnotate/ai-detector`**, **`MAGE Longformer`**, **`RADAR-Vicuna-7B`**, and **`Fast-DetectGPT`** — matching ZeroGPT/GPTZero locally with clickable green/yellow/red sentence diagnostics).
   - **Built-in GitHub Auto-Updater (`updater.py`)** — checks `rettargatted/style-editor` on launch and safely pulls updates for end users without ever overwriting local developer edits or `.venv`.
   - **Live diagnostic console** (`INFO` / `WARN` / `ERROR` filters, copy/clear) + real-time progress bar, **Cancel**, and dual-profile **Sync Chat ↔ AI (MCP)** (`~/.style-editor/config.json` &amp; `chats.json`).
   ```bash
   # macOS / Linux
   .venv/bin/python ui.py --open
   .venv/bin/python cli.py
   .venv/bin/python cli.py -f draft.md -o clean.md
   cat draft.txt | .venv/bin/python cli.py --lang auto
   ```
   ```powershell
   # Windows (PowerShell)
   .venv\Scripts\python.exe ui.py --open
   .venv\Scripts\python.exe cli.py
   .venv\Scripts\python.exe cli.py -f draft.md -o clean.md
   ```
2. **Automated inside ANY AI assistant (MCP)** — connect `server.py` once and paste [AI_INSTRUCTIONS.md](AI_INSTRUCTIONS.md) so Claude Code, Claude Desktop, Cursor, Codex CLI, Gemini CLI, Antigravity, VS Code Copilot, Windsurf, Cline, Roo Code, or OpenCode runs every draft through `style-editor` automatically without asking. Full configs: **[docs/CLIENTS.md](docs/CLIENTS.md)**.

## One installation, zero cloud credits

Everything runs locally on your own hardware via [Ollama](https://ollama.com/download) and offline PyTorch checkpoints (`HF_HUB_OFFLINE=1`).

| Capability | `style-editor` (local MCP) | Cloud humanizers / web chats |
|---|---|---|
| Per-word or monthly credit fees | **\$0** (unlimited local runs) | Paid subscriptions / quotas |
| Draft privacy | Stays on your computer (`127.0.0.1`) | Uploaded to third-party servers |
| English engine | Official CMU HIP `Llama-3-8B` (`arXiv:2605.19516`) | Closed black-box paraphrasers |
| Russian & Ukrainian engine | `RAIW-12B` Q5_K_M + `XLM-RoBERTa` tournament | Often weak or mistranslated |
| Local AI-detector auditing | **7 offline neural detectors** | None or single opaque score |
| Fact, code & number protection | Deterministic guards + Markdown block isolation | Frequently drops digits or code |
| Short-reply & list coverage | **Zero bypass:** any length + prose bullets humanized | Often ignores lists or distorts short answers |
| Automatic RAM cleanup | Releases detector & Ollama memory on exit | Not applicable |

## The difference in practice

| Case | Frequent issue with naive rewriters | With `style-editor` |
|---|---|---|
| Long EN essay or report | Stiff rhythm, AI clichés (`delve`, `seamless`, lists of three) | Sequential CMU HIP loop (5+ accepted rounds, up to 5 trajectories) + calibrated EN detector gate + original-anchored repair |
| Short 1–2 sentence text | Either bypassed completely or rewritten into sloppy guesses | Zero bypass: still humanized through 5+ HIP rounds (EN) or up to 8 passes (RU/UK) with strict fact guards |
| Prose bullet / numbered lists | Left untouched as raw AI text inside Markdown lists | Items with `>= 6` words are humanized with exact list prefixes preserved; short checklists stay untouched |
| Numbers, units, URLs & code | Drops digits, breaks inline code or Markdown tables | Protects URLs, code, quotes, headings, tables, and every digit `>= 2` (allows exact spelled-out forms like `2` → `two`) |
| Hallucinations & sloppy tone | Invents `"I think..."`, adds emojis (`🔥`, `:)`), repeats sentences | 9 deterministic guards reject 1st-person drift, Unicode emojis, text emoticons, duplicate sentences, proper-noun loss, and UK→RU slips |
| 16 GB RAM laptop | PyTorch detectors + Ollama LLM compete and swap | Drops detector caches before calling Ollama, unloads Ollama before final audit, clears all `7/7` caches before returning |

## How it works

<p align="center"><img src="assets/pipeline-en.png" alt="Five-stage pipeline: 01 Intake (any length humanized, code and tables isolated), 02 RAM Prep (release detector cache), 03 Rewrite (CMU HIP Llama-3-8B or RAIW-12B), 04 9 Guards (fact and style checks), 05 Audit & Free (7 offline detectors, clear all caches)." width="100%"></p>

1. **English (`en`):** `hip-llama3-8b:latest` (`int8`, ~9.0 GB) — built locally from ungated [`NousResearch/Meta-Llama-3-8B`](https://huggingface.co/NousResearch/Meta-Llama-3-8B) + official CMU HIP adapter [`YixuanEvenXu/Llama-3-8B-HIP-adapter`](https://huggingface.co/YixuanEvenXu/Llama-3-8B-HIP-adapter) (*"Base Models Look Human To AI Detectors"*, [`arXiv:2605.19516`](https://arxiv.org/abs/2605.19516)). Uses a **Batched Hot-Ollama Wave Engine**: keeps `Llama-3-8B` warm across all pending paragraphs/bullets in a wave (up to **6 waves × 2 trajectories = 12**, dynamic `num_ctx`, 5 rounds in Wave 1), unloads once per wave, and audits with the calibrated EN detectors (`Desklib` on `>= 80` words, `RAID+MAGE` + `RoBERTa` on all lengths, skipping 7.5s `Desklib` load on `< 80`-word fragments, plus 3-round fast path for short bullets and full-document exit gate) until `READY`.
2. **Russian & Ukrainian (`ru` / `uk`):** [`hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M`](https://huggingface.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF) (~8.5 GB) — runs up to **5 waves × 4 = 20** progressive passes (`temp 0.55–0.78`, alternating chaining from best valid output, dynamic `num_ctx`) plus a paragraph tournament on any paragraph scoring `> 10%`, guided by multilingual `XLM-RoBERTa`.

<a id="nine-offline-detectors"></a>
### Nine offline neural detectors

Downloaded once to `~/.cache/huggingface/hub` and loaded strictly offline (`HF_HUB_OFFLINE=1`):

1. `GeorgeDrayson/modernbert-ai-detection-raid-mage`
2. `yaful/MAGE`
3. `fakespot-ai/roberta-base-ai-text-detection-v1`
4. `desklib/ai-text-detector-v1.01`
5. `rasbt/ai-text-detector-modernbert` *(8K context)*
6. `TrustSafeAI/RADAR-Vicuna-7B` *(paraphrase detector)*
7. `yaya36095/xlm-roberta-text-detector` *(multilingual RU/UK)*
8. `SuperAnnotate/ai-detector` *(RoBERTa-large trained on 44k RAID + 14 LLMs; catches short & paraphrased AI prose)*
9. `openai-community/gpt2-medium` *(zero-shot ICLR 2024 **Fast-DetectGPT** conditional probability curvature)*

### MCP tools exposed

| Tool | Purpose |
|---|---|
| `polish_style(text, language="auto", mode="max")` | Full automated rewrite loop with fact/style guards, RAM isolation, and progress heartbeats |
| `check_ai_score(text, language="auto")` | Diagnostic-only audit across heuristics and all 7 offline neural detectors |
| `check_humanizer_status()` | Checks Ollama connectivity, installed models, and `7/7` detector cache status |

## Manual installation

Open the option that fits your setup. Requirement: **Python 3.11+** and running [Ollama](https://ollama.com/download) (works on **macOS**, **Windows 10/11**, and **Linux** — no `curl` needed).

<details>
<summary><b>One-command installer (macOS / Linux)</b></summary>

```bash
git clone https://github.com/rettargatted/style-editor.git ~/style-editor
cd ~/style-editor
./scripts/install.sh
```

Useful flags:
- `./scripts/install.sh --quant int4` — for 8–12 GB RAM machines.
- `./scripts/install.sh --skip-ru-uk` — skip the 8.5 GB RU/UK model if you only write in English.
- `./scripts/install.sh --force` — rebuild models even if already installed.

</details>

<details>
<summary><b>One-command installer (Windows PowerShell)</b></summary>

```powershell
git clone https://github.com/rettargatted/style-editor.git "$env:USERPROFILE\style-editor"
cd "$env:USERPROFILE\style-editor"
.\scripts\install.ps1
```

Useful flags:
- `.\scripts\install.ps1 -Quant int4` — for 8–12 GB RAM machines.
- `.\scripts\install.ps1 -SkipRuUk` — skip the 8.5 GB RU/UK model if you only write in English.
- `.\scripts\install.ps1 -Force` — rebuild models even if already installed.

</details>

<details>
<summary><b>Standalone Web Chat UI & Terminal CLI (no AI client required)</b></summary>

```bash
cd ~/style-editor
.venv/bin/python ui.py --open      # opens http://127.0.0.1:7860 in your browser
.venv/bin/python cli.py            # interactive chat in your terminal
.venv/bin/python cli.py --status   # verify Ollama, models, and 7 detectors
```

</details>

<details>
<summary><b>Claude Code</b></summary>

```bash
claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- "$HOME/style-editor/.venv/bin/python" "$HOME/style-editor/server.py"
```

1. Merge `"MCP_TOOL_TIMEOUT": "900000"` (15 min) inside `"env"` in `~/.claude/settings.json` (keep existing keys intact).
2. Append the fenced prompt block from [CLAUDE_INSTRUCTIONS.md](CLAUDE_INSTRUCTIONS.md) to `~/.claude/CLAUDE.md`.
3. Restart Claude Code and run `claude mcp list` to verify `style-editor ... Connected`.

</details>

<details>
<summary><b>Claude Desktop</b></summary>

Add inside `"mcpServers"` in `claude_desktop_config.json` (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS):

```json
"style-editor": {
  "command": "/path/to/style-editor/.venv/bin/python",
  "args": ["/path/to/style-editor/server.py"],
  "env": {
    "HF_HUB_OFFLINE": "1"
  }
}
```

Paste the prompt block from [CLAUDE_INSTRUCTIONS.md](CLAUDE_INSTRUCTIONS.md) into **Settings → Profile → Personal Preferences** (or Project Instructions) and restart Claude Desktop.

</details>

<details>
<summary><b>Cursor, Codex CLI, Gemini CLI, Antigravity, VS Code Copilot, Windsurf & others</b></summary>

Copy-paste configs and rule placement for **every major AI client** are in **[docs/CLIENTS.md](docs/CLIENTS.md)**, and the universal auto-humanization prompt (EN & RU) is in **[AI_INSTRUCTIONS.md](AI_INSTRUCTIONS.md)**.

Standard stdio MCP settings for any client:
- **Command:** `/path/to/style-editor/.venv/bin/python`
- **Args:** `["/path/to/style-editor/server.py"]`
- **Env:** `{ "HF_HUB_OFFLINE": "1" }`
- **Tool timeout:** `1800000` ms / `1800` s (30 min) recommended for long documents.

</details>

<details>
<summary><b>Step-by-step manual build</b></summary>

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# 1. Build EN model (~9.0 GB int8; use --quant int4 for 8-12 GB RAM)
.venv/bin/python scripts/build_hip_llama3_8b.py --quant int8

# 2. Pull optional RU/UK model (~8.5 GB)
ollama pull hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M

# 3. Download all 7 offline neural detectors (~7.2 GB)
HF_HUB_DISABLE_XET=1 .venv/bin/python scripts/download_detectors.py

# 4. Verify offline
HF_HUB_OFFLINE=1 .venv/bin/python scripts/verify.py --quick
.venv/bin/python -m unittest discover -s tests -v
```

</details>

## Compatibility and hardware

| Platform / Client | Status | Recommended config |
|---|---|---|
| macOS Apple Silicon (16 GB+ RAM) | **verified** | `--quant int8`, ~27 GB free disk (full) / ~22 GB (EN only) |
| Windows 10/11 (PowerShell, NVIDIA CUDA or CPU) | **supported (CI verified)** | `.\scripts\install.ps1` (`-Quant int8` for 16 GB+ RAM, `-Quant int4` for 8–12 GB) |
| Linux (x86_64 / ARM64, NVIDIA CUDA or CPU) | **supported (CI verified)** | `./scripts/install.sh` (`--quant int8` / `int4`), auto CUDA VRAM cleanup |
| macOS / Linux / Windows (8–12 GB RAM) | supported | `--quant int4` / `-Quant int4`, ~24 GB free disk (full) / ~19 GB (EN only) |
| Standalone Web Chat (`ui.py`) & CLI (`cli.py`) | **verified** | Zero extra packages, `127.0.0.1:7860`, interactive chat + file/pipe |
| Claude Code | **verified** | Global stdio MCP + `MCP_TOOL_TIMEOUT=1800000` |
| Claude Desktop | supported | `claude_desktop_config.json` + heartbeats |
| Cursor / Codex CLI / Gemini CLI | supported | Copy-paste configs in [docs/CLIENTS.md](docs/CLIENTS.md) |
| Antigravity / VS Code Copilot / Windsurf / Cline / OpenCode | supported | Copy-paste configs in [docs/CLIENTS.md](docs/CLIENTS.md) |
| Web chats (ChatGPT, Claude.ai, Gemini) | rules + Web UI | Paste [AI_INSTRUCTIONS.md](AI_INSTRUCTIONS.md#web-chats-no-mcp-support) + run `ui.py` |

## Security and privacy

- **Nothing leaves your computer at runtime:** local Ollama on `127.0.0.1:11434` and PyTorch detectors with `HF_HUB_OFFLINE=1`.
- **No accounts, API keys, telemetry, or saved draft history:** plain, inspectable Python source code.
- **No unapproved config edits:** installer never touches `~/.claude/` or client configs automatically.

Full breakdown of reads, writes, downloads, and removal: [SECURITY.md](SECURITY.md)

## Questions

<details>
<summary><b>What does it cost?</b></summary>

`style-editor` is free (MIT license) and uses zero paid API or detector credits. You only need local disk space (~19–28 GB depending on options) and RAM.

</details>

<details>
<summary><b>How fast is it?</b></summary>

- Short 1–2 sentence texts: now fully humanized (no bypass) — typically **50–60 s** (EN) or **40–60 s** (RU/UK) on Apple M4.
- Medium EN essay (~120–170 words) on Apple M4 (16 GB unified RAM): typically **3–6 minutes** with unified chunking and batched hot-Ollama waves (`~10–12 tok/s`). Much faster on NVIDIA GPUs (Windows / Linux).
- Full RU/UK text: typically **1–6 minutes** depending on length and paragraph tournament passes.
- For very long multi-page documents, raise `MCP_TOOL_TIMEOUT` to `1800000`–`3600000` ms (30–60 min).

</details>

<details>
<summary><b>Environment variables</b></summary>

| Variable | Default | Description |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Local Ollama endpoint |
| `STYLE_EDITOR_MODEL_EN` | `hip-llama3-8b:latest` | English Ollama model name |
| `STYLE_EDITOR_MODEL_MULTI` | `hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M` | RU/UK Ollama model |
| `STYLE_EDITOR_HIP_ROUNDS` | `5` | Target accepted sequential HIP rounds |
| `STYLE_EDITOR_WAVE_SIZE` | `2` | Hot EN trajectories generated per wave |
| `STYLE_EDITOR_MAX_WAVES` | `6` | Max automatic EN waves (`6 × 2 = 12` trajectories) until `READY` |
| `STYLE_EDITOR_MULTI_PASSES` | `20` | Max progressive RU/UK passes (`5 × 4` waves) until `READY` |

</details>

<details>
<summary><b>How do I update or remove it?</b></summary>

- **Update:** `git -C ~/style-editor pull` (and re-run `scripts/verify.py --quick`).
- **Remove:** see exact commands in [SECURITY.md](SECURITY.md#removal).

</details>

<details>
<summary><b>Troubleshooting</b></summary>

| Symptom | Fix |
|---|---|
| `HTTP 404` on Hugging Face `xet-read-token` | Run detector download with `HF_HUB_DISABLE_XET=1` |
| `Error: LoRA adapters are no longer supported` | Always build with `scripts/build_hip_llama3_8b.py` (merges LoRA into safetensors first) |
| Claude Code tool times out | Add `"MCP_TOOL_TIMEOUT": "900000"` under `"env"` in `~/.claude/settings.json` |
| High RAM pressure on 16 GB machine | Close heavy apps; `server.py` already releases detector caches before Ollama and unloads Ollama before final scoring |

</details>

## Documentation

| Document | Content |
|---|---|
| [INSTALL.md](INSTALL.md) | Canonical step-by-step playbook for AI assistants & web-chat fallback |
| [AI_INSTRUCTIONS.md](AI_INSTRUCTIONS.md) | Universal auto-humanization prompt (EN & RU) for any AI assistant |
| [docs/CLIENTS.md](docs/CLIENTS.md) | Copy-paste configs for Claude, Cursor, Codex, Gemini CLI, Antigravity, Copilot, Windsurf, Cline, OpenCode |
| [CLAUDE_INSTRUCTIONS.md](CLAUDE_INSTRUCTIONS.md) | Russian prompt block for Claude Code / Claude Desktop |
| [SECURITY.md](SECURITY.md) | Complete list of reads, writes, setup downloads, and removal |
| [ui.py](ui.py) / [cli.py](cli.py) | Standalone local Web Chat UI (`127.0.0.1:7860`) and Terminal interactive chat / CLI |
| [tests/test_guards.py](tests/test_guards.py) / [tests/test_ui_and_cli.py](tests/test_ui_and_cli.py) | Offline unit tests for guards, Web UI SSE API, and CLI |

<sub>[MIT licence](LICENSE). Built for privacy-preserving local editing and detector robustness research following CMU HIP (*"Base Models Look Human To AI Detectors"*, [`arXiv:2605.19516`](https://arxiv.org/abs/2605.19516)). Model weights remain subject to their upstream Hugging Face licenses. Independent project, not affiliated with Anthropic or Ollama.</sub>
