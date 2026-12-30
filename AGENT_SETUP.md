# AGENT_SETUP.md — Automated Installation Playbook for AI Agents

> **Purpose:** Give this file to any AI coding agent (Claude Code, Cursor, Codex, Antigravity, etc.) so it can install, build, configure, and verify `style-editor` end-to-end on the user's machine.

## Prompt the user can paste to their AI agent

```text
Read AGENT_SETUP.md in this repository and install, build, verify, and configure style-editor completely on my machine. Ask me only before editing my global ~/.claude/ files or if disk space / Ollama is missing.
```

---

## Deterministic Execution Checklist (Follow in Order)

Set `REPO_DIR="$(pwd)"` at the root of this repository.

### Phase 0 — Pre-flight Checks
Run one shell command to inspect the host:
```bash
uname -a
python3 --version
command -v curl ollama || true
df -h .
curl -sf http://127.0.0.1:11434/api/tags | head -c 200 || echo "OLLAMA_NOT_RUNNING"
```
Check RAM:
- macOS: `sysctl -n hw.memsize` (divide by `1073741824` for GiB).
- Linux: `free -g`.

Decision rules:
1. If `python3 < 3.11`: stop and tell the user to install Python 3.11+ (`brew install python@3.12` on macOS).
2. If `ollama` is missing or `OLLAMA_NOT_RUNNING`: stop and ask the user to install/start Ollama (`https://ollama.com/download`), or install it if permitted (`brew install --cask ollama` on macOS).
3. Choose quantization automatically:
   - `RAM >= 15 GiB` → `QUANT="int8"` (recommended; best quality, ~9.0 GB model).
   - `RAM < 15 GiB` → `QUANT="int4"` (~5.5 GB model).
4. Free disk requirements before continuing:
   - EN + RU/UK (`int8`): **>= 27 GiB free** (`~22 GiB` peak during shard merge, then drops after cleanup; RU/UK adds `8.5 GB`; 7 detectors add `~7.2 GB`).
   - EN only (`--skip-ru-uk`): **>= 22 GiB free** (`int8`) or **>= 19 GiB free** (`int4`).
   - If free disk is too low, report the exact GiB free vs needed and stop.

### Phase 1 — Create `.venv` & Install Python Dependencies
```bash
python3 -m venv "$REPO_DIR/.venv"
"$REPO_DIR/.venv/bin/python" -m pip install --upgrade pip
"$REPO_DIR/.venv/bin/pip" install -r "$REPO_DIR/requirements.txt"
```

### Phase 2 — Build EN Model & Pull RU/UK Model
1. Check if already installed: `ollama list`.
2. **EN model (`hip-llama3-8b:latest`)** — skip if already present:
   ```bash
   "$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/build_hip_llama3_8b.py" --quant "$QUANT"
   ```
   - Downloads `YixuanEvenXu/Llama-3-8B-HIP-adapter` (1.34 GB) and streams `NousResearch/Meta-Llama-3-8B` (ungated mirror, 4 shards) into a temp directory.
   - Merges `224/224` LoRA tensors shard-by-shard, deleting each raw shard BEFORE writing the merged shard (zero Hugging Face cache duplication).
   - Imports into Ollama via `ollama create hip-llama3-8b -f ... -q $QUANT`, deletes all temp files, and runs a 1-sentence smoke test.
   - **Never** kill or interrupt halfway if it looks quiet — shard downloads take ~2–10 min and `ollama create -q int8` takes ~1–3 min.
3. **RU/UK model** — skip if user asked for EN-only or if already installed:
   ```bash
   ollama pull hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M
   ```

### Phase 3 — Download 7 Offline Neural Detectors
```bash
"$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/download_detectors.py"
```
This downloads all 7 detectors with `HF_HUB_DISABLE_XET=1` (avoids HTTP 404 Xet token errors on some networks) and verifies `7/7 READY` under `HF_HUB_OFFLINE=1`:
1. `GeorgeDrayson/modernbert-ai-detection-raid-mage`
2. `yaful/MAGE`
3. `fakespot-ai/roberta-base-ai-text-detection-v1`
4. `desklib/ai-text-detector-v1.01`
5. `rasbt/ai-text-detector-modernbert`
6. `TrustSafeAI/RADAR-Vicuna-7B`
7. `yaya36095/xlm-roberta-text-detector`

### Phase 4 — Verify Server End-to-End
```bash
HF_HUB_OFFLINE=1 "$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/verify.py" --quick
```
Must confirm:
- `polish_style` MCP schema has NO leaked `ctx` property.
- `Ollama: OK`, both models `INSTALLED`, `7/7 READY`.
- Empty input and offline error handling pass.
- Prints `ALL QUICK CHECKS PASSED!`.

(Optional if the user asks for a live rewrite test: run `verify.py --full` — takes ~5–12 min on 16 GB Apple Silicon.)

### Phase 5 — Register MCP Server in Claude Code / Claude Desktop
Ask the user for confirmation before modifying `~/.claude/` or `claude_desktop_config.json`, then apply the option they use:

#### Option A: Claude Code (global user scope)
1. Register MCP server:
   ```bash
   claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- "$REPO_DIR/.venv/bin/python" "$REPO_DIR/server.py"
   ```
2. Set MCP tool timeout to 15 minutes (`900000` ms) inside `~/.claude/settings.json` under `"env"`:
   ```json
   "env": {
     "MCP_TOOL_TIMEOUT": "900000"
   }
   ```
   (Merge with existing keys — NEVER overwrite the whole file!)
3. Append the fenced ```` ```text ... ``` ```` block from `$REPO_DIR/CLAUDE_INSTRUCTIONS.md` to the end of `~/.claude/CLAUDE.md` (create the file if missing).

#### Option B: Claude Desktop
Add inside `"mcpServers"` in:
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Linux: `~/.config/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

```json
"style-editor": {
  "command": "<REPO_DIR>/.venv/bin/python",
  "args": ["<REPO_DIR>/server.py"],
  "env": {
    "HF_HUB_OFFLINE": "1"
  }
}
```
And tell the user to paste the prompt block from `CLAUDE_INSTRUCTIONS.md` into **Settings → Profile → Personal Preferences** (or Project Instructions).

### Phase 6 — Final Health Check & Report
1. Run `claude mcp list` (if using Claude Code) and confirm `style-editor ... Connected`.
2. Report: installed models, `7/7 READY`, remaining free disk space (`df -h .`), and remind the user to restart Claude Code / Claude Desktop and keep Ollama running.

---

## Troubleshooting
- **`HTTP 404` on Hugging Face `xet-read-token`:** Make sure `HF_HUB_DISABLE_XET=1` is set when downloading detectors.
- **`Error: LoRA adapters are no longer supported` or invalid `-q q4_K_M`:** Always use `scripts/build_hip_llama3_8b.py` (merges LoRA into safetensors first and passes `-q int8` or `-q int4`).
- **Slow generation on 16 GB RAM:** Ensure no other heavy apps or Python detector processes stay loaded during Ollama generation (`server.py` already releases detector caches before calling Ollama and unloads Ollama after finishing).
- **MCP tool timeout in Claude Code:** Confirm `"MCP_TOOL_TIMEOUT": "900000"` is set in `~/.claude/settings.json` under `"env"` and restart Claude Code.
