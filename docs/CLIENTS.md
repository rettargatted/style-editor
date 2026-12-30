# Connecting `style-editor` to Any AI Client

Replace `/path/to/style-editor` with the absolute path where you cloned this repository.

| OS | Python executable inside `.venv` | Example MCP JSON paths |
|---|---|---|
| macOS / Linux | `/path/to/style-editor/.venv/bin/python` | `"/home/you/style-editor/.venv/bin/python"` |
| Windows | `C:\path\to\style-editor\.venv\Scripts\python.exe` | `"C:\\Users\\you\\style-editor\\.venv\\Scripts\\python.exe"` |

For the auto-humanization prompt block referenced below, copy either the English or Russian block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md).

---

## Standalone (No AI Assistant Needed)

- **Local Web Chat UI (`http://127.0.0.1:7860`):**
  ```bash
  # macOS / Linux
  /path/to/style-editor/.venv/bin/python /path/to/style-editor/ui.py --open
  ```
  ```powershell
  # Windows (PowerShell)
  & "$env:USERPROFILE\style-editor\.venv\Scripts\python.exe" "$env:USERPROFILE\style-editor\ui.py" --open
  ```
  Paste drafts, pick `Auto / EN / RU / UK`, load `.txt`/`.md`, run AI-score checks, and copy finished output with one click.

- **Terminal Interactive Chat & CLI:**
  ```bash
  # macOS / Linux
  /path/to/style-editor/.venv/bin/python /path/to/style-editor/cli.py
  /path/to/style-editor/.venv/bin/python /path/to/style-editor/cli.py -f draft.md -o clean.md
  cat draft.txt | /path/to/style-editor/.venv/bin/python /path/to/style-editor/cli.py --lang auto
  ```
  ```powershell
  # Windows (PowerShell)
  & "$env:USERPROFILE\style-editor\.venv\Scripts\python.exe" "$env:USERPROFILE\style-editor\cli.py"
  & "$env:USERPROFILE\style-editor\.venv\Scripts\python.exe" "$env:USERPROFILE\style-editor\cli.py" -f draft.md -o clean.md
  ```

---

## Claude Code

```bash
claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- /path/to/style-editor/.venv/bin/python /path/to/style-editor/server.py
```

1. Merge `"MCP_TOOL_TIMEOUT": "1800000"` (30 min; `"3600000"` for very long multi-page documents) under `"env"` in `~/.claude/settings.json`.
2. Append the prompt block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md) to `~/.claude/CLAUDE.md`.
3. Restart Claude Code and confirm `style-editor ... Connected` with `claude mcp list`.

---

## Claude Desktop

Add inside `"mcpServers"` in:
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Linux: `~/.config/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "style-editor": {
      "command": "/path/to/style-editor/.venv/bin/python",
      "args": ["/path/to/style-editor/server.py"],
      "env": {
        "HF_HUB_OFFLINE": "1"
      }
    }
  }
}
```

Paste the prompt block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md) into **Settings → Profile → Personal Preferences** (or Project Instructions) and restart Claude Desktop.

---

## Cursor

Add to `~/.cursor/mcp.json` (global) or `.cursor/mcp.json` (project):

```json
{
  "mcpServers": {
    "style-editor": {
      "command": "/path/to/style-editor/.venv/bin/python",
      "args": ["/path/to/style-editor/server.py"],
      "env": {
        "HF_HUB_OFFLINE": "1"
      }
    }
  }
}
```

Paste the prompt block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md) into **Settings → Rules → User Rules** (or save it as `.cursor/rules/style-editor.mdc`).

---

## OpenAI Codex CLI

Add to `~/.codex/config.toml`:

```toml
[mcp_servers.style-editor]
command = "/path/to/style-editor/.venv/bin/python"
args = ["/path/to/style-editor/server.py"]
env = { HF_HUB_OFFLINE = "1" }
tool_timeout_sec = 1800
```

Append the prompt block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md) to `~/.codex/AGENTS.md`.

---

## Gemini CLI

Add inside `"mcpServers"` in `~/.gemini/settings.json`:

```json
{
  "mcpServers": {
    "style-editor": {
      "command": "/path/to/style-editor/.venv/bin/python",
      "args": ["/path/to/style-editor/server.py"],
      "env": {
        "HF_HUB_OFFLINE": "1"
      },
      "timeout": 1800000
    }
  }
}
```

Append the prompt block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md) to `~/.gemini/GEMINI.md`.

---

## Google Antigravity

Add `style-editor` as a stdio MCP server in Antigravity's MCP settings:
- **Command:** `/path/to/style-editor/.venv/bin/python`
- **Args:** `["/path/to/style-editor/server.py"]`
- **Env:** `{ "HF_HUB_OFFLINE": "1" }`

Add the prompt block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md) to your global rules / `AGENTS.md`.

---

## VS Code / GitHub Copilot

Create `.vscode/mcp.json` (or add via **Command Palette → MCP: Add Server**):

```json
{
  "servers": {
    "style-editor": {
      "type": "stdio",
      "command": "/path/to/style-editor/.venv/bin/python",
      "args": ["/path/to/style-editor/server.py"],
      "env": {
        "HF_HUB_OFFLINE": "1"
      }
    }
  }
}
```

Place the prompt block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md) in `.github/copilot-instructions.md` (or VS Code Copilot user instructions).

---

## Windsurf

Add inside `"mcpServers"` in `~/.codeium/windsurf/mcp_config.json`:

```json
{
  "mcpServers": {
    "style-editor": {
      "command": "/path/to/style-editor/.venv/bin/python",
      "args": ["/path/to/style-editor/server.py"],
      "env": {
        "HF_HUB_OFFLINE": "1"
      }
    }
  }
}
```

Paste the prompt block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md) into Windsurf **Global Rules**.

---

## Cline, Roo Code, and OpenCode

All three support standard stdio MCP JSON configuration:
- **Command:** `/path/to/style-editor/.venv/bin/python`
- **Args:** `["/path/to/style-editor/server.py"]`
- **Env:** `{ "HF_HUB_OFFLINE": "1" }`

Paste the prompt block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md) into the tool's **Custom Instructions** / global rules file, and raise the MCP tool timeout to `1800` seconds (30 min) if configurable.

---

## Web Chats (ChatGPT, Claude.ai, Gemini, Grok, DeepSeek, Perplexity)

Website chats cannot connect to local `127.0.0.1` stdio MCP servers directly:
1. Paste the compact **Web Chats** block from [AI_INSTRUCTIONS.md](../AI_INSTRUCTIONS.md#web-chats-no-mcp-support) into your chat's Custom Instructions so drafts avoid AI clichés from the start.
2. Run `.venv/bin/python ui.py --open` locally and paste the draft into **`http://127.0.0.1:7860`** for full local CMU HIP / RAIW-12B humanization and 7-detector auditing.
