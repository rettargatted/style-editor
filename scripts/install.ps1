[CmdletBinding()]
param(
    [ValidateSet("int8", "int4")]
    [string]$Quant = "int8",
    [switch]$SkipRuUk,
    [switch]$WithChat,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$RepoDir = Split-Path -Parent $PSScriptRoot
Set-Location $RepoDir

Write-Host "=== style-editor installer (Windows) ==="
Write-Host "Repo:  $RepoDir"
Write-Host "Quant: $Quant"

# 1. Pre-flight checks: Python 3.11+
$PyExe = $null
$PyArgs = @()
foreach ($cand in @(@("python"), @("py", "-3"))) {
    $cmd = Get-Command $cand[0] -ErrorAction SilentlyContinue
    if ($null -ne $cmd) {
        $extra = if ($cand.Count -gt 1) { $cand[1..($cand.Count - 1)] } else { @() }
        try {
            $ok = & $cand[0] @extra -c "import sys; print(1 if sys.version_info >= (3, 11) else 0)" 2>$null
            if ($ok -eq "1") {
                $PyExe = $cand[0]
                $PyArgs = $extra
                break
            }
        } catch {}
    }
}

if ($null -eq $PyExe) {
    Write-Error "Python 3.11+ is required. Install from https://www.python.org/downloads/ or run: winget install Python.Python.3.12"
    exit 1
}

# Check Ollama CLI and running server
if ($null -eq (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Error "Ollama is required but not installed. Download from https://ollama.com/download"
    exit 1
}

try {
    Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 5 | Out-Null
} catch {
    Write-Error "Ollama server is not responding on http://127.0.0.1:11434. Start the Ollama app or run 'ollama serve', then re-run."
    exit 1
}

# 2. Virtual environment & Python dependencies
$VenvDir = Join-Path $RepoDir ".venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Write-Host ""
    Write-Host "=== Creating .venv ==="
    & $PyExe @PyArgs -m venv $VenvDir
    if ($LASTEXITCODE -ne 0) { throw "Failed to create virtual environment." }
}

Write-Host ""
Write-Host "=== Installing Python dependencies ==="
& $VenvPy -m pip install --upgrade pip | Out-Null
& $VenvPy -m pip install -r (Join-Path $RepoDir "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "Failed to install Python dependencies." }

# 3. Build EN model: hip-llama3-8b:latest
$InstalledModels = (& ollama list | Out-String)
Write-Host ""
if ((-not $Force) -and ($InstalledModels -match "(?m)^hip-llama3-8b:latest\b")) {
    Write-Host "=== EN model hip-llama3-8b:latest already installed (skipping; pass -Force to rebuild) ==="
} else {
    Write-Host "=== Building hip-llama3-8b:latest ($Quant) ==="
    & $VenvPy (Join-Path $RepoDir "scripts\build_hip_llama3_8b.py") --quant $Quant
    if ($LASTEXITCODE -ne 0) { throw "Failed to build hip-llama3-8b." }
}

# 4. Pull RU/UK model
$RuUkModel = "hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M"
Write-Host ""
if ($SkipRuUk) {
    Write-Host "=== Skipping RU/UK model (-SkipRuUk) ==="
} elseif ((-not $Force) -and ($InstalledModels -match [regex]::Escape($RuUkModel))) {
    Write-Host "=== RU/UK model already installed (skipping) ==="
} else {
    Write-Host "=== Pulling RU/UK model ($RuUkModel) ==="
    & ollama pull $RuUkModel
    if ($LASTEXITCODE -ne 0) { throw "Failed to pull RU/UK model." }
}

# 5. Optional best uncensored local chat model (verba-uncensored:latest from huihui_ai/qwen3-abliterated:14b)
$BaseChatModel = "huihui_ai/qwen3-abliterated:14b"
$ChatModel = "verba-uncensored:latest"
Write-Host ""
if ($WithChat) {
    if ((-not $Force) -and ($InstalledModels -match "(?m)^verba-uncensored:latest\b")) {
        Write-Host "=== Local chat model $ChatModel already installed (skipping) ==="
    } else {
        Write-Host "=== Pulling $BaseChatModel and creating $ChatModel ==="
        & ollama pull $BaseChatModel
        if ($LASTEXITCODE -ne 0) { throw "Failed to pull $BaseChatModel." }
        & ollama create $ChatModel -f (Join-Path $RepoDir "scripts\Modelfile.verba-uncensored")
        if ($LASTEXITCODE -ne 0) { throw "Failed to create $ChatModel." }
    }
} else {
    Write-Host "=== Optional: install uncensored chat model with -WithChat (or ollama pull dolphin3:8b for fast 4.9 GB option) ==="
}

# 6. Download 7 offline neural detectors
Write-Host ""
Write-Host "=== Downloading 7 offline neural detectors ==="
$env:HF_HUB_DISABLE_XET = "1"
& $VenvPy (Join-Path $RepoDir "scripts\download_detectors.py")
if ($LASTEXITCODE -ne 0) { throw "Failed to download offline neural detectors." }

# 7. Quick verification
Write-Host ""
Write-Host "=== Running quick verification ==="
$env:HF_HUB_OFFLINE = "1"
& $VenvPy (Join-Path $RepoDir "scripts\verify.py") --quick
if ($LASTEXITCODE -ne 0) { throw "Quick verification failed." }

# 8. Print launch & client registration snippets
$ServerPy = Join-Path $RepoDir "server.py"
$UiPy = Join-Path $RepoDir "ui.py"
$CliPy = Join-Path $RepoDir "cli.py"
$ClientsDoc = Join-Path $RepoDir "docs\CLIENTS.md"
$PromptsDoc = Join-Path $RepoDir "AI_INSTRUCTIONS.md"

Write-Host ""
Write-Host "=== Installation Complete! ==="
Write-Host ""
Write-Host "A) Use Standalone (no AI client needed):"
Write-Host "  Web Chat UI (http://127.0.0.1:7860):"
Write-Host "    & `"$VenvPy`" `"$UiPy`" --open"
Write-Host ""
Write-Host "  Terminal interactive chat / file CLI:"
Write-Host "    & `"$VenvPy`" `"$CliPy`""
Write-Host "    & `"$VenvPy`" `"$CliPy`" -f draft.md -o clean.md"
Write-Host ""
Write-Host "B) Connect to ANY AI Assistant (MCP):"
Write-Host "  Claude Code:"
Write-Host "    claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- `"$VenvPy`" `"$ServerPy`""
Write-Host "    (Add `"MCP_TOOL_TIMEOUT`": `"1800000`" under `"env`" in %USERPROFILE%\.claude\settings.json)"
Write-Host ""
Write-Host "  Claude Desktop, Cursor, Codex CLI, Gemini CLI, Antigravity, VS Code Copilot, Windsurf, Cline, OpenCode:"
Write-Host "    See copy-paste configs in: $ClientsDoc"
Write-Host "    Auto-humanization prompt:  $PromptsDoc"
