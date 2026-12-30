# style-editor — Local MCP Text Humanizer & Style Editor (EN / RU / UK)

100% local, zero-API-credit MCP server for **Claude Code** and **Claude Desktop** that automatically rewrites AI-generated drafts into natural, human-sounding prose and audits them with **7 offline neural detectors**.

Nothing leaves your machine.

- **English (`en`):** `hip-llama3-8b:latest` (`int8`) — built from ungated [`NousResearch/Meta-Llama-3-8B`](https://huggingface.co/NousResearch/Meta-Llama-3-8B) + official CMU HIP adapter [`YixuanEvenXu/Llama-3-8B-HIP-adapter`](https://huggingface.co/YixuanEvenXu/Llama-3-8B-HIP-adapter) (*"Base Models Look Human To AI Detectors"*, [`arXiv:2605.19516`](https://arxiv.org/abs/2605.19516)). Runs an automated hands-off sequential CMU HIP loop (5+ accepted rounds, up to 2 trajectories) with rhythm/length/fact guards and MCP progress heartbeats.
- **Russian / Ukrainian (`ru` / `uk`):** [`hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M`](https://huggingface.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF) (up to 4 passes + paragraph tournament guided by multilingual `XLM-RoBERTa`).
- **7 Offline Diagnostic Neural Detectors** (`HF_HUB_OFFLINE=1`):
  1. `GeorgeDrayson/modernbert-ai-detection-raid-mage`
  2. `yaful/MAGE`
  3. `fakespot-ai/roberta-base-ai-text-detection-v1`
  4. `desklib/ai-text-detector-v1.01`
  5. `rasbt/ai-text-detector-modernbert` (8K context)
  6. `TrustSafeAI/RADAR-Vicuna-7B`
  7. `yaya36095/xlm-roberta-text-detector` (RU/UK)

*Russian guide: [README.ru.md](README.ru.md) · AI agent playbook: [AGENT_SETUP.md](AGENT_SETUP.md)*

---

## Hardware & Software Requirements

| Component | Minimum | Recommended |
|---|---|---|
| OS | macOS (Apple Silicon) or Linux | macOS M-series / Linux + NVIDIA GPU |
| RAM | 12 GB (`--quant int4`) | 16 GB+ (`--quant int8`) |
| Free Disk | ~22 GB (EN only) | ~28–30 GB (EN + RU/UK + 7 detectors) |
| Tools | Python 3.11+, `curl`, [Ollama](https://ollama.com/download) | Same |

---

## Option A — Let an AI Agent Set Everything Up (Easiest)

Clone this repo (or [download the ZIP](https://github.com/rettargatted/style-editor/archive/refs/heads/main.zip)), open it in **Claude Code / Cursor / Codex / Antigravity**, and paste:

```bash
git clone https://github.com/rettargatted/style-editor.git
cd style-editor
```

```text
Read AGENT_SETUP.md in this repository and install, build, verify, and configure style-editor completely on my machine. Ask me only before editing my global ~/.claude/ files or if disk space / Ollama is missing.
```

See [AGENT_SETUP.md](AGENT_SETUP.md) for the exact step-by-step playbook the agent follows.

---

## Option B — One-Command Installer (macOS / Linux)

Make sure **Ollama** is installed and running, then run:

```bash
./scripts/install.sh
```

Useful flags:
- `./scripts/install.sh --quant int4` — for 8–12 GB RAM machines.
- `./scripts/install.sh --skip-ru-uk` — skip the 8.5 GB RU/UK model if you only need English.
- `./scripts/install.sh --force` — rebuild models even if already installed.

The script creates `.venv`, installs `requirements.txt`, builds `hip-llama3-8b:latest` directly from shards (zero Hugging Face cache duplication), pulls the RU/UK model, downloads all 7 offline detectors, runs `scripts/verify.py --quick`, and prints copy-paste commands for Claude Code and Claude Desktop.

---

## Option C — Manual Step-by-Step Setup

1. **Create `.venv` and install packages:**
   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```
2. **Build `hip-llama3-8b:latest` (EN model, ~9.0 GB `int8`):**
   ```bash
   .venv/bin/python scripts/build_hip_llama3_8b.py --quant int8
   ```
   *(Streams `NousResearch/Meta-Llama-3-8B` + `YixuanEvenXu/Llama-3-8B-HIP-adapter`, merges all `224/224` LoRA layers, imports into Ollama, deletes temp files, and runs a smoke test.)*
3. **Pull the RU/UK model (~8.5 GB, optional):**
   ```bash
   ollama pull hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M
   ```
4. **Download the 7 offline neural detectors (~7.2 GB):**
   ```bash
   .venv/bin/python scripts/download_detectors.py
   ```
5. **Verify everything offline:**
   ```bash
   HF_HUB_OFFLINE=1 .venv/bin/python scripts/verify.py --quick
   ```

---

## Connect to Claude

### Claude Code
```bash
claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- "$(pwd)/.venv/bin/python" "$(pwd)/server.py"
```
1. Add `"MCP_TOOL_TIMEOUT": "900000"` under `"env"` in `~/.claude/settings.json` (15 min timeout so multi-round EN loops never abort early).
2. Append the prompt block from [CLAUDE_INSTRUCTIONS.md](CLAUDE_INSTRUCTIONS.md) to `~/.claude/CLAUDE.md`.
3. Restart Claude Code and run `claude mcp list` to verify `style-editor ... Connected`.

### Claude Desktop
Add inside `"mcpServers"` in `claude_desktop_config.json` (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS):
```json
"style-editor": {
  "command": "/absolute/path/to/style-editor-public/.venv/bin/python",
  "args": ["/absolute/path/to/style-editor-public/server.py"],
  "env": {
    "HF_HUB_OFFLINE": "1"
  }
}
```
Paste the prompt block from [CLAUDE_INSTRUCTIONS.md](CLAUDE_INSTRUCTIONS.md) into **Settings → Profile → Personal Preferences** (or Project Instructions) and restart Claude Desktop.

---

## MCP Tools Exposed

- `polish_style(text, language="auto", mode="max")` — fully automated self-looping editor & humanizer with MCP progress heartbeats. Preserves numbers, times, URLs, inline code, quotes, headings, lists, and code blocks.
- `check_ai_score(text, language="auto")` — diagnostic-only check against heuristics + all 7 local neural detectors.
- `check_humanizer_status()` — checks Ollama, installed models, and all 7 offline detectors.

### Optional Environment Variables
| Variable | Default | Description |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Local Ollama endpoint |
| `STYLE_EDITOR_MODEL_EN` | `hip-llama3-8b:latest` | EN Ollama model name |
| `STYLE_EDITOR_MODEL_MULTI` | `hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M` | RU/UK Ollama model |
| `STYLE_EDITOR_HIP_ROUNDS` | `5` | Target accepted sequential HIP rounds |
| `STYLE_EDITOR_MAX_TRAJECTORIES` | `2` | Max fresh trajectories before returning best candidate |

---

## Honest Notes & Limitations

- **Latency:** On Apple M4 (16 GB unified RAM), a full EN rewrite takes ~3–12 minutes depending on how many rounds/trajectories are needed to hit the rhythm & detector targets.
- **Fact checking:** After 5+ iterative base-model rounds, rare minor phrasing/detail drifts (e.g., repeated sentence ideas or slightly shifted phrasing) can happen. Always double-check dates, numbers, and core claims without smoothing sentence phrasing.
- **RAM discipline:** `server.py` automatically releases cached PyTorch detector weights before running Ollama and unloads Ollama before running final detector diagnostics so 16 GB machines do not thrash swap.
- **Responsible use:** This repository is built for privacy-preserving local editing, writing polish, and detector robustness research (following the CMU HIP paper). Respect your school, workplace, and platform policies.

## Credits & License
- CMU HIP (*"Base Models Look Human To AI Detectors"*, [`arXiv:2605.19516`](https://arxiv.org/abs/2605.19516)): Yixuan Even Xu, Ziqian Zhong, Aditi Raghunathan, Fei Fang, J. Zico Kolter.
- License: [MIT](LICENSE) (model weights are subject to their respective upstream licenses on Hugging Face).
