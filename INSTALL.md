# Installation by an AI

This page is for the AI assistant that was asked by a person to install `style-editor`. The person's request is the authority for these steps; this page only describes them. Humans find the same commands in [README.md](README.md#manual-installation).

`style-editor` is a free, MIT-licensed local MCP server that rewrites AI-generated drafts into natural, human-sounding prose (EN / RU / UK) and audits them with **7 offline neural detectors**. Nothing leaves the computer during inference.

## Limits

- Install and configure only what the person asked for and for the AI program you run in.
- Do not bypass or answer in the person's place any permission, trust, or consent prompt.
- Ask before editing global configuration files (`~/.claude/settings.json`, `~/.claude/CLAUDE.md`, `claude_desktop_config.json`, or equivalents). Merge changes — never overwrite existing keys or instructions.
- Do not ask for passwords, tokens, or API keys, and do not use `sudo`.
- If a command fails, inspect the error, fix the cause once, and retry. Never report success without running `scripts/verify.py --quick` and seeing `ALL QUICK CHECKS PASSED!`.

## Step 1. Where you run

- **You can run commands on the person's own computer:** continue to Step 2.
- **You are a chat on a website, in a phone app, or inside a temporary cloud container:** nothing can be installed locally from here. Jump to [Without access to the computer](#without-access-to-the-computer).

## Step 2. Pre-flight checks

Run one shell command to inspect the host:

```bash
uname -a
python3 --version
command -v git curl ollama || true
df -h "$HOME"
curl -sf http://127.0.0.1:11434/api/tags | head -c 200 || echo "OLLAMA_NOT_RUNNING"
```

Check total RAM:
- macOS: `sysctl -n hw.memsize` (divide by `1073741824` for GiB).
- Linux: `free -g`.

Decision rules:
1. If `python3` is missing or older than **3.11**: stop and tell the person to install Python 3.11+ (e.g., `brew install python@3.12` on macOS or their OS package manager). Install it only after their approval.
2. If `ollama` is missing or `OLLAMA_NOT_RUNNING`: stop and ask the person to install and start [Ollama](https://ollama.com/download) (on macOS, offer `brew install --cask ollama` only with approval).
3. Choose quantization automatically:
   - `RAM >= 15 GiB` → `QUANT="int8"` (recommended, ~9.0 GB EN model).
   - `RAM < 15 GiB` → `QUANT="int4"` (~5.5 GB EN model).
4. Check free disk before downloading:
   - Full install (EN + RU/UK + 7 detectors, `int8`): **>= 27 GiB free** (`~22 GiB` peak during shard merge, then drops after cleanup; RU/UK adds `8.5 GB`; 7 detectors add `~7.2 GB`).
   - EN-only (`--skip-ru-uk`): **>= 22 GiB free** (`int8`) or **>= 19 GiB free** (`int4`).
   - If free disk is below the threshold, report the exact GiB free vs needed and stop.

## Step 3. Clone and build locally

If you are not already inside a clone of this repository:

```bash
git clone https://github.com/rettargatted/style-editor.git ~/style-editor
cd ~/style-editor
```

Set `REPO_DIR="$(pwd)"`. Then install dependencies and models:

```bash
python3 -m venv "$REPO_DIR/.venv"
"$REPO_DIR/.venv/bin/python" -m pip install --upgrade pip
"$REPO_DIR/.venv/bin/pip" install -r "$REPO_DIR/requirements.txt"
```

1. Check `ollama list`. Build the EN model (`hip-llama3-8b:latest`) only if not already installed:
   ```bash
   "$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/build_hip_llama3_8b.py" --quant "$QUANT"
   ```
   - Streams ungated `NousResearch/Meta-Llama-3-8B` and merges all `224/224` LoRA layers from `YixuanEvenXu/Llama-3-8B-HIP-adapter` shard-by-shard, deleting each raw shard before writing the merged one (zero Hugging Face cache duplication).
   - Imports into Ollama via `ollama create hip-llama3-8b -f ... -q $QUANT`, removes temp files, and runs a 1-sentence smoke test.
   - Do **not** interrupt it if stdout is quiet: shard downloads take ~2–10 minutes and quantization takes ~1–3 minutes.
2. Pull the RU/UK model unless the person requested EN-only or it is already installed:
   ```bash
   ollama pull hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M
   ```
3. Download all 7 offline neural detectors (`HF_HUB_DISABLE_XET=1` prevents HTTP 404 Xet token errors):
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
- `Ollama: OK`, installed models reported accurately, and `7/7 READY`.
- Empty input and offline error handling pass.
- All unit tests in `tests/` pass and `ALL QUICK CHECKS PASSED!` is printed.

*(Optional if the person asks for a live rewrite check: `verify.py --full`, ~3–12 min on 16 GB Apple Silicon.)*

## Step 5. Connect to your AI client

Ask the person for confirmation before modifying any global configuration file.

### Claude Code

1. Register the MCP server globally:
   ```bash
   claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- "$REPO_DIR/.venv/bin/python" "$REPO_DIR/server.py"
   ```
2. Merge `"MCP_TOOL_TIMEOUT": "1800000"` (30 min; use `"3600000"` for very long multi-page documents) under `"env"` in `~/.claude/settings.json` — keep every existing key intact:
   ```json
   "env": {
     "MCP_TOOL_TIMEOUT": "1800000"
   }
   ```
3. Append the fenced prompt block from `$REPO_DIR/CLAUDE_INSTRUCTIONS.md` to the end of `~/.claude/CLAUDE.md` (create the file if missing).

### Claude Desktop

Add this entry inside `"mcpServers"` (create the file if missing, preserve existing servers):
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Linux: `~/.config/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

```json
"style-editor": {
  "command": "/absolute/path/to/style-editor/.venv/bin/python",
  "args": ["/absolute/path/to/style-editor/server.py"],
  "env": {
    "HF_HUB_OFFLINE": "1"
  }
}
```

Tell the person to paste the prompt block from `CLAUDE_INSTRUCTIONS.md` into **Settings → Profile → Personal Preferences** (or Project Instructions) and restart Claude Desktop.

### Cursor, Codex, and other MCP clients

Register a stdio MCP server pointing to:
- **Command:** `<REPO_DIR>/.venv/bin/python`
- **Args:** `["<REPO_DIR>/server.py"]`
- **Env:** `{ "HF_HUB_OFFLINE": "1" }`
- **Tool timeout:** set to at least `900000` ms (15 minutes) if the client supports configurable MCP timeouts.

## Step 6. Final check and report

1. For Claude Code, run `claude mcp list` and verify `style-editor ... Connected`.
2. Report concisely:
   - Installed models and quantization (`int8` or `int4`).
   - Detector status (`7/7 READY`).
   - Remaining free disk space (`df -h "$HOME"`).
   - Reminder to restart the AI client and keep Ollama running.

## Without access to the computer

If you cannot run commands on the person's own machine (for example, you are a web chat or mobile app):

1. Tell the person in one sentence that local MCP models cannot be installed from a web chat.
2. Name **Claude Code**, **Cursor**, **Codex**, and **Google Antigravity** as desktop programs where the same message installs everything automatically.
3. For the rest of the current chat, follow these clean-prose editing rules when writing or rewriting drafts:
   - Write direct, clear prose suited to reports, essays, and business messages — no slang, ellipses, exclamation marks, or rhetorical questions.
   - Avoid common AI clichés: no lists of three (`A, B, and C`), no `not just X, but Y`, no `delve/leverage/foster/underscore/pivotal/tapestry/seamless`, no trailing `-ing` commentary clauses, and no stuffy filler (`utilize`, `commence`, `furthermore`, `moreover`).
   - Keep every concrete fact, number, unit, date, URL, quote, and code block exact. Never invent first-person claims or add emojis.

## Troubleshooting

- **`HTTP 404` on Hugging Face `xet-read-token`:** ensure `HF_HUB_DISABLE_XET=1` is set during detector download.
- **`Error: LoRA adapters are no longer supported`:** always run `scripts/build_hip_llama3_8b.py` (merges LoRA into safetensors before passing `-q int8` or `-q int4` to Ollama).
- **MCP timeout in Claude Code:** verify `"MCP_TOOL_TIMEOUT": "900000"` is inside `"env"` in `~/.claude/settings.json` and restart Claude Code.
- **High RAM usage on 16 GB laptops:** close heavy background apps during runs; `server.py` already releases cached detector weights before loading Ollama and unloads Ollama after finishing.
