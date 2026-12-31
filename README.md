<p align="center">
<picture>
<source media="(prefers-color-scheme: dark)" srcset="assets/verba-logo-dark.svg">
<img src="assets/verba-logo.svg" alt="Verba logo" width="72" height="72">
</picture>
</p>

<h1 align="center">Verba</h1>

<p align="center"><b>Local AI text humanizer for English, Russian and Ukrainian</b></p>

<p align="center">Verba rewrites text drafted by AI so that it reads more like a person wrote it, and checks the result with AI detectors. Everything runs on your computer: free, without an account or subscription.</p>

<p align="center"><b>English</b> · <a href="README.ru.md">Русский</a> · <a href="docs/i18n/uk.md">Українська</a></p>

<p align="center">
<a href="https://github.com/rettargatted/style-editor/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/rettargatted/style-editor/test.yml?branch=main&style=flat-square&label=tests&labelColor=171716" alt="Test status"></a>
<img src="https://img.shields.io/badge/macOS_·_Windows_·_Linux-171716?style=flat-square" alt="Runs on macOS, Windows and Linux">
<a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-171716?style=flat-square" alt="MIT licence"></a>
</p>

<p>
<picture>
<source media="(prefers-color-scheme: dark)" srcset="assets/window-dark.png">
<img src="assets/window-light.png" alt="The Humanizer in the Verba window: a list of texts on the left, the rewritten text in the centre and the detector scores on the right" width="100%">
</picture>
</p>

<p align="center"><sub>Example of the window. The text and the scores are samples.</sub></p>

## What is a humanizer?

Text written by AI is easy to recognise: stock phrases such as "delve into" and "seamless", sentences of the same length, lists of three. A humanizer rewrites such a draft in plainer and more varied language while keeping its meaning.

## What Verba does

- **Humanizes a draft.** It works on essays, letters, short messages and lists. The language model runs on your computer through [Ollama](https://ollama.com/download).
- **Protects the facts.** Links, code, quotes and tables stay as they are. Numbers, names and negations are compared with the original, and Verba tells you when the meaning may have changed.
- **Checks for AI.** You see the score of each detector and the sentences that still read like AI. You can also check a text without rewriting it.
- **Includes a local AI chat.** It uses an uncensored model, and any reply can be sent to the humanizer with one button.
- **Works with your AI assistant.** Claude, Cursor, Codex CLI, Gemini CLI and other assistants that support MCP can humanize their own drafts through Verba.

## Installation

You need Python 3.11 or newer, a running [Ollama](https://ollama.com/download), Git, 16 GB of memory for the standard model and about 30 GB of free disk space. For computers with less memory there is a smaller `int4` model.

**macOS and Linux**

```bash
git clone https://github.com/rettargatted/style-editor.git ~/style-editor
cd ~/style-editor
./scripts/install.sh
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/rettargatted/style-editor.git "$env:USERPROFILE\style-editor"
cd "$env:USERPROFILE\style-editor"
.\scripts\install.ps1
```

**Start the window.** It opens at `http://127.0.0.1:7860`.

```bash
.venv/bin/python ui.py --open
```

```powershell
.venv\Scripts\python.exe ui.py --open
```

| Installer option | macOS, Linux | Windows |
|---|---|---|
| Smaller English model | `--quant int4` | `-Quant int4` |
| Without Russian and Ukrainian, saves 8.5 GB | `--skip-ru-uk` | `-SkipRuUk` |
| Add the chat model, about 9 GB | `--with-chat` | `-WithChat` |

<details>
<summary><b>Ask an AI assistant to install it</b></summary>

Send this message to an assistant that can run commands on your computer, such as Claude Code, Cursor, Codex CLI or Gemini CLI:

```text
Install style-editor for me: https://github.com/rettargatted/style-editor
Read https://raw.githubusercontent.com/rettargatted/style-editor/main/INSTALL.md and follow every step.
Ask me before you edit any global settings file, and tell me if Python 3.11+, Ollama or free disk space is missing.
```

</details>

## How the humanizer works

<p>
<picture>
<source media="(prefers-color-scheme: dark)" srcset="assets/pipeline-en-dark.png">
<img src="assets/pipeline-en-light.png" alt="Five steps. Draft: you paste a text. Protect: links, code and quotes are set aside. Rewrite: a local model edits the prose. Compare: numbers and names must match. Check: AI detectors read the result." width="100%">
</picture>
</p>

If a check is not passed, Verba tries again and keeps the best version. When it still falls short, the result is marked **Not ready** and the reason is shown next to it.

| Language | Model | Size |
|---|---|---|
| English | Llama 3 8B with the [CMU HIP adapter](https://huggingface.co/YixuanEvenXu/Llama-3-8B-HIP-adapter), described in [arXiv:2605.19516](https://arxiv.org/abs/2605.19516) | 9 GB, or 5.5 GB as `int4` |
| Russian, Ukrainian | [RAIW Text Rewriter 12B](https://huggingface.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF) | 8.5 GB |

## Detectors

Verba includes nine detectors: eight for English and one for Russian and Ukrainian.

| Detector | Languages | Role |
|---|---|---|
| [Desklib](https://huggingface.co/desklib/ai-text-detector-v1.01) | English, from 80 words | Affects the result |
| [ModernBERT RAID + MAGE](https://huggingface.co/GeorgeDrayson/modernbert-ai-detection-raid-mage) | English | Affects the result |
| [SuperAnnotate](https://huggingface.co/SuperAnnotate/ai-detector) | English | Affects the result |
| [RoBERTa by Fakespot](https://huggingface.co/fakespot-ai/roberta-base-ai-text-detection-v1) | English | Affects the result |
| [ModernBERT 8K](https://huggingface.co/rasbt/ai-text-detector-modernbert) | English, from 80 words | Affects the result |
| [RADAR](https://huggingface.co/TrustSafeAI/RADAR-Vicuna-7B) | English, from 80 words | Affects the result |
| [XLM-RoBERTa](https://huggingface.co/yaya36095/xlm-roberta-text-detector) | Russian, Ukrainian | Affects the result |
| [MAGE Longformer](https://huggingface.co/yaful/MAGE) | English | For reference |
| [Fast-DetectGPT](https://huggingface.co/openai-community/gpt2-medium) on GPT-2 Medium | English | For reference |

## Limits

- The scores come from local detectors. GPTZero, ZeroGPT and other services use their own models and can give a different result for the same text.
- A low score does not prove who wrote a text, and a high one does not prove that it was AI.
- The meaning check finds many changes but not all of them. Read the result before you use it.
- Rewriting is still being improved. Some texts end as **Not ready** and need your own edits.
- Processing takes minutes, not seconds. A longer text can take more than ten minutes on a laptop with 16 GB of memory.
- One text is processed at a time, up to 100,000 characters.

## Terminal and AI assistants

```bash
.venv/bin/python cli.py                          # interactive mode
.venv/bin/python cli.py -f draft.md -o clean.md  # rewrite a file
.venv/bin/python cli.py --check -f draft.md      # only show the scores
.venv/bin/python cli.py --status                 # check models and detectors
```

`server.py` is an MCP server with three tools: `polish_style`, `check_ai_score` and `check_humanizer_status`. Settings for Claude, Cursor, Codex CLI, Gemini CLI, VS Code and other clients are in [docs/CLIENTS.md](docs/CLIENTS.md).

## Privacy

Texts are processed on your computer and are not sent anywhere. The history of the window is stored in `~/.style-editor/chats.json`. Verba goes online to download models during installation. When the window opens, it also checks GitHub for a new version and installs it. To stop this, turn off **Check and install automatically** in Settings, under Updates. Details are in [SECURITY.md](SECURITY.md).

## Documents

[Installation guide](INSTALL.md) · [AI assistants](docs/CLIENTS.md) · [Instructions for assistants](AI_INSTRUCTIONS.md) · [Security and removal](SECURITY.md)

Verba is released under the [MIT licence](LICENSE). The models have their own licences on Hugging Face. The project is not affiliated with Ollama, Anthropic or the authors of the detectors.
