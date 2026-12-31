#!/usr/bin/env bash
set -euo pipefail

QUANT="int8"
SKIP_RU_UK=0
WITH_CHAT=0
FORCE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --quant)
      QUANT="${2:-int8}"
      shift 2
      ;;
    --skip-ru-uk)
      SKIP_RU_UK=1
      shift
      ;;
    --with-chat)
      WITH_CHAT=1
      shift
      ;;
    --force)
      FORCE=1
      shift
      ;;
    -h|--help)
      echo "Usage: ./scripts/install.sh [--quant int8|int4] [--skip-ru-uk] [--with-chat] [--force]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

echo "=== style-editor installer ==="
echo "Repo:  $REPO_DIR"
echo "Quant: $QUANT"

# 1. Pre-flight checks
for cmd in python3 curl ollama; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    echo "ERROR: '$cmd' is required but not installed." >&2
    exit 1
  fi
done

PY_OK="$(python3 -c 'import sys; print(1 if sys.version_info >= (3, 11) else 0)')"
if [[ "$PY_OK" != "1" ]]; then
  echo "ERROR: Python 3.11+ is required (found $(python3 --version))." >&2
  exit 1
fi

if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "ERROR: Ollama server is not responding on http://127.0.0.1:11434." >&2
  echo "Start Ollama first (open the Ollama app or run 'ollama serve') and re-run." >&2
  exit 1
fi

# 2. Virtual environment & Python dependencies
if [[ ! -d "$REPO_DIR/.venv" ]]; then
  echo ""
  echo "=== Creating .venv ==="
  python3 -m venv "$REPO_DIR/.venv"
fi

echo ""
echo "=== Installing Python dependencies ==="
"$REPO_DIR/.venv/bin/python" -m pip install --upgrade pip >/dev/null
"$REPO_DIR/.venv/bin/pip" install -r "$REPO_DIR/requirements.txt"

# 3. Build EN model: hip-llama3-8b:latest
echo ""
if [[ "$FORCE" -eq 0 ]] && ollama list | awk '{print $1}' | grep -qx "hip-llama3-8b:latest"; then
  echo "=== EN model hip-llama3-8b:latest already installed (skipping; pass --force to rebuild) ==="
else
  echo "=== Building hip-llama3-8b:latest ($QUANT) ==="
  "$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/build_hip_llama3_8b.py" --quant "$QUANT"
fi

# 4. Pull RU/UK model
RU_UK_MODEL="hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M"
echo ""
if [[ "$SKIP_RU_UK" -eq 1 ]]; then
  echo "=== Skipping RU/UK model (--skip-ru-uk) ==="
elif [[ "$FORCE" -eq 0 ]] && ollama list | awk '{print $1}' | grep -qx "$RU_UK_MODEL"; then
  echo "=== RU/UK model already installed (skipping) ==="
else
  echo "=== Pulling RU/UK model ($RU_UK_MODEL) ==="
  ollama pull "$RU_UK_MODEL"
fi

# 5. Optional best uncensored local chat model (verba-uncensored:latest from huihui_ai/qwen3-abliterated:14b)
BASE_CHAT_MODEL="huihui_ai/qwen3-abliterated:14b"
CHAT_MODEL="verba-uncensored:latest"
echo ""
if [[ "$WITH_CHAT" -eq 1 ]]; then
  if [[ "$FORCE" -eq 0 ]] && ollama list | awk '{print $1}' | grep -qx "$CHAT_MODEL"; then
    echo "=== Local chat model $CHAT_MODEL already installed (skipping) ==="
  else
    echo "=== Pulling $BASE_CHAT_MODEL and creating $CHAT_MODEL ==="
    ollama pull "$BASE_CHAT_MODEL"
    ollama create "$CHAT_MODEL" -f "$REPO_DIR/scripts/Modelfile.verba-uncensored"
  fi
else
  echo "=== Optional: install uncensored chat model with --with-chat (or ollama pull dolphin3:8b for fast 4.9 GB option) ==="
fi

# 6. Download 9 offline neural detectors
echo ""
echo "=== Downloading 9 offline neural detectors ==="
"$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/download_detectors.py"

# 7. Quick verification
echo ""
echo "=== Running quick verification ==="
HF_HUB_OFFLINE=1 "$REPO_DIR/.venv/bin/python" "$REPO_DIR/scripts/verify.py" --quick

# 8. Print exact standalone & client registration snippets
cat <<EOF

=== Installation Complete! ===

A) Use Standalone (no AI client needed):
  Web Chat UI (http://127.0.0.1:7860):
    "$REPO_DIR/.venv/bin/python" "$REPO_DIR/ui.py" --open

  Terminal interactive chat / file CLI:
    "$REPO_DIR/.venv/bin/python" "$REPO_DIR/cli.py"
    "$REPO_DIR/.venv/bin/python" "$REPO_DIR/cli.py" -f draft.md -o clean.md

B) Connect to ANY AI Assistant (MCP):
  Claude Code:
    claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- "$REPO_DIR/.venv/bin/python" "$REPO_DIR/server.py"
    (Add "MCP_TOOL_TIMEOUT": "1800000" under "env" in ~/.claude/settings.json)

  Claude Desktop, Cursor, Codex CLI, Gemini CLI, Antigravity, VS Code Copilot, Windsurf, Cline, OpenCode:
    See copy-paste configs in: $REPO_DIR/docs/CLIENTS.md
    Auto-humanization prompt: $REPO_DIR/AI_INSTRUCTIONS.md
EOF
