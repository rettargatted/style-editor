# Installation by an AI

This page is for the AI assistant that was asked by a person to install `style-editor`. The person's request is the authority for these steps; this page only describes them. Humans find the same commands in [README.md](README.md#manual-installation) and per-client configs in [docs/CLIENTS.md](docs/CLIENTS.md).

`style-editor` is a free, MIT-licensed **100% local AI Humanizer** (EN / RU / UK) with **9 offline neural detectors**. People can use it in two ways:
1. **Standalone (no AI client needed):** Local Web Chat UI (`ui.py` at `http://127.0.0.1:7860`) and Terminal interactive chat / file CLI (`cli.py`).
2. **Automated inside ANY AI assistant (MCP):** Claude Code, Claude Desktop, Cursor, OpenAI Codex CLI, Gemini CLI, Google Antigravity, VS Code Copilot, Windsurf, Cline, Roo Code, and OpenCode.

## Limits

- Install and configure only what the person asked for and for the AI program you run in (plus standalone `ui.py` / `cli.py`, which need no extra packages).
- Do not bypass or answer in the person's place any permission, trust, or consent prompt.
- Ask before editing global configuration files (`~/.claude/`, `~/.cursor/mcp.json`, `~/.codex/config.toml`, `~/.gemini/settings.json`, `claude_desktop_config.json`, or equivalents). Merge changes — never overwrite existing keys or instructions.
- Do not ask for passwords, tokens, or API keys, and do not use `sudo`.
- If a command fails, inspect the error, fix the cause once, and retry. Never report success without running `scripts/verify.py --quick` and seeing `ALL QUICK CHECKS PASSED!`.

## Step 1. Where you run

- **You can run commands on the person's own computer:** continue to Step 2.
- **You are a chat on a website, in a phone app, or inside a temporary cloud container:** nothing can be installed locally from here. Jump to [Without access to the computer](#without-access-to-the-computer).

## Step 2. Pre-flight checks

Run one shell command to inspect the host:

**macOS / Linux (Bash):**
```bash
uname -a
python3 --version
command -v git ollama || true
df -h "$HOME"
curl -sf http://127.0.0.1:11434/api/tags | head -c 200 || echo "OLLAMA_NOT_RUNNING"
```

**Windows (PowerShell):**
```powershell
python --version
Get-Command git, ollama -ErrorAction SilentlyContinue
Get-PSDrive -PSProvider FileSystem | Select-Object Name, @{N='FreeGB';E={[math]::Round($_.Free/1GB,1)}}
try { Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 5 | ConvertTo-Json -Depth 2 } catch { "OLLAMA_NOT_RUNNING" }
```

Check total RAM:
- macOS: `sysctl -n hw.memsize` (divide by `1073741824` for GiB).
- Linux: `free -g`.
- Windows (PowerShell): `[math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory/1GB,1)`.

Decision rules:
1. If `python3` is missing or older than **3.11**: stop and tell the person to install Python 3.11+ (e.g., `brew install python@3.12` on macOS or their OS package manager). Install it only after their approval.
2. If `ollama` is missing or `OLLAMA_NOT_RUNNING`: stop and ask the person to install and start [Ollama](https://ollama.com/download) (on macOS, offer `brew install --cask ollama` only with approval).
3. Choose quantization automatically:
   - `RAM >= 15 GiB` → `QUANT="int8"` (recommended, ~9.0 GB EN model).
   - `RAM < 15 GiB` → `QUANT="int4"` (~5.5 GB EN model).
4. Check free disk before downloading:
   - Full install (EN + RU/UK + 9 detectors, `int8`): **>= 30 GiB free** (`~22 GiB` peak during shard merge, then drops after cleanup; RU/UK adds `8.5 GB`; 9 detectors add about `9.9 GB`).
   - EN-only (`--skip-ru-uk`): **>= 22 GiB free** (`int8`) or **>= 19 GiB free** (`int4`).
   - If free disk is below the threshold, report the exact GiB free vs needed and stop.

## Step 3. Clone and build locally

- **macOS / Linux:** `git clone https://github.com/rettargatted/style-editor.git ~/style-editor && cd ~/style-editor` (or run `./scripts/install.sh --quant "$QUANT"`).
- **Windows (PowerShell):** `git clone https://github.com/rettargatted/style-editor.git "$env:USERPROFILE\style-editor"; cd "$env:USERPROFILE\style-editor"` (or run `.\scripts\install.ps1 -Quant $Quant`).

Use `$REPO_DIR/.venv/bin/python` on macOS/Linux or `$RepoDir\.venv\Scripts\python.exe` on Windows. Then install dependencies and models (the build script streams via pure-Python `httpx`, no `curl` required):

```bash
python3 -m venv "$REPO_DIR/.venv"
"$REPO_DIR/.venv/bin/python" -m pip install --upgrade pip
"$REPO_DIR/.venv/bin/pip" install -r "$REPO_DIR/requirements.txt"
```

1. Check `ollama list`. Build the EN model (`hip-llama3-8b:latest`) only if not already installed:
   ```bash
   "$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/build_hip_llama3_8b.py" --quant "$QUANT"
   ```
   - Streams ungated `NousResearch/Meta-Llama-3-8B` and merges all `224/224` LoRA layers from `YixuanEvenXu/Llama-3-8B-HIP-adapter` shard-by-shard, deleting each raw shard before writing the merged one.
   - Imports into Ollama via `ollama create hip-llama3-8b -f ... -q $QUANT`, removes temp files, and runs a 1-sentence smoke test.
   - Do **not** interrupt it if stdout is quiet: shard downloads take ~2–10 minutes and quantization takes ~1–3 minutes.
2. Pull the RU/UK model unless the person requested EN-only or it is already installed:
   ```bash
   ollama pull hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M
   ```
3. Download all 9 offline neural detectors (`HF_HUB_DISABLE_XET=1` prevents HTTP 404 Xet token errors):
   ```bash
   HF_HUB_DISABLE_XET=1 "$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/download_detectors.py"
   ```

## Step 4. Verify offline

Run both checks:

```bash
HF_HUB_OFFLINE=1 "$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/verify.py" --quick
"$REPO_DIR/.venv/bin/python" -m unittest discover -s "$REPO_DIR/tests" -v
```

Confirm:
- `polish_style` MCP schema has NO leaked `ctx` property.
- `Ollama: OK`, installed models reported accurately, and `9/9 READY`.
- Empty input and offline error handling pass.
- All unit tests in `tests/` (guards, Web UI, CLI) pass and `ALL QUICK CHECKS PASSED!` is printed.

## Step 5. Connect to the AI client you run in

Identify the AI program you are running inside and ask the person for confirmation before editing any global config file. Exact copy-paste snippets for every client live in **[docs/CLIENTS.md](docs/CLIENTS.md)**, and the universal auto-humanization prompt lives in **[AI_INSTRUCTIONS.md](AI_INSTRUCTIONS.md)**:

- **Claude Code:** `claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- "$REPO_DIR/.venv/bin/python" "$REPO_DIR/server.py"`, merge `"MCP_TOOL_TIMEOUT": "1800000"` (`"3600000"` for very long documents) under `"env"` in `~/.claude/settings.json`, and append the prompt block from `AI_INSTRUCTIONS.md` to `~/.claude/CLAUDE.md`.
- **Claude Desktop:** add `style-editor` inside `"mcpServers"` in `claude_desktop_config.json` and have the user paste `AI_INSTRUCTIONS.md` into Personal Preferences.
- **Cursor:** add `style-editor` inside `~/.cursor/mcp.json` and add `AI_INSTRUCTIONS.md` to User Rules / `.cursor/rules/style-editor.mdc`.
- **OpenAI Codex CLI:** add `[mcp_servers.style-editor]` with `tool_timeout_sec = 1800` in `~/.codex/config.toml` and append `AI_INSTRUCTIONS.md` to `~/.codex/AGENTS.md`.
- **Gemini CLI:** add `style-editor` with `"timeout": 1800000` in `~/.gemini/settings.json` and append `AI_INSTRUCTIONS.md` to `~/.gemini/GEMINI.md`.
- **Google Antigravity / Windsurf / VS Code Copilot / Cline / Roo Code / OpenCode:** follow the matching section in [docs/CLIENTS.md](docs/CLIENTS.md).

## Step 6. Final check and report

1. Report concisely:
   - Installed models and quantization (`int8` or `int4`).
   - Detector status (`9/9 READY`) and unit test result.
   - Standalone launch commands:
     - macOS / Linux Web Chat UI: `"$REPO_DIR/.venv/bin/python" "$REPO_DIR/ui.py" --open`
     - macOS / Linux Terminal Chat: `"$REPO_DIR/.venv/bin/python" "$REPO_DIR/cli.py"`
     - Windows Web Chat UI: `& "$RepoDir\.venv\Scripts\python.exe" "$RepoDir\ui.py" --open`
     - Windows Terminal Chat: `& "$RepoDir\.venv\Scripts\python.exe" "$RepoDir\cli.py"`
   - Client MCP connection status and reminder to restart the AI client and keep Ollama running.

## Without access to the computer

If you cannot run commands on the person's own machine (for example, you are a web chat or mobile app):

1. Tell the person in one sentence that local models cannot be installed from a web chat.
2. Name **Claude Code**, **Cursor**, **Codex CLI**, **Gemini CLI**, and **Google Antigravity** as desktop tools where the same message installs everything automatically, and mention they can also run `ui.py` or `cli.py` standalone without any AI client.
3. For the rest of the current chat, follow these clean-prose rules when writing or rewriting drafts:
   - Write direct, clear prose suited to reports, essays, and business messages — no slang, ellipses, exclamation marks, or rhetorical questions.
   - Avoid common AI clichés: no lists of three (`A, B, and C`), no `not just X, but Y`, no `delve/leverage/foster/underscore/pivotal/tapestry/seamless`, no trailing `-ing` commentary clauses, and no stuffy filler (`utilize`, `commence`, `furthermore`, `moreover`).
   - Keep every concrete fact, number, unit, date, URL, quote, and code block exact. Never invent first-person claims or add emojis.

## Troubleshooting

- **`HTTP 404` on Hugging Face `xet-read-token`:** ensure `HF_HUB_DISABLE_XET=1` is set during detector download.
- **`Error: LoRA adapters are no longer supported`:** always run `scripts/build_hip_llama3_8b.py` (merges LoRA into safetensors before passing `-q int8` or `-q int4` to Ollama).
- **MCP timeout on long documents:** raise timeout to `1800000`–`3600000` ms (30–60 min) in your client's config.
- **High RAM usage on 16 GB laptops:** close heavy background apps during runs; `server.py` already releases cached detector weights before loading Ollama and unloads Ollama after finishing, and `ui.py` allows only one active job at a time (`409` on concurrent requests).
