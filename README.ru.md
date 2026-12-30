# style-editor — Локальный MCP-редактор и гуманизатор текста (EN / RU / UK)

100% локальный и бесплатный MCP-сервер для **Claude Code** и **Claude Desktop** (без траты API-кредитов). Переписывает черновики в живой, естественный текст и проверяет их встроенным ансамблем из **7 оффлайн-нейродетекторов**.

Ничего не отправляется в облако.

- **Английский (`en`):** `hip-llama3-8b:latest` (`int8`) — собирается из открытой [`NousResearch/Meta-Llama-3-8B`](https://huggingface.co/NousResearch/Meta-Llama-3-8B) + официального адаптера CMU HIP [`YixuanEvenXu/Llama-3-8B-HIP-adapter`](https://huggingface.co/YixuanEvenXu/Llama-3-8B-HIP-adapter) (*«Base Models Look Human To AI Detectors»*, [`arXiv:2605.19516`](https://arxiv.org/abs/2605.19516)). Работает в полном автоцикле (5+ принятых раундов, до 2 свежих траекторий) с проверкой ритма, фактов и прогресс-сигналами MCP.
- **Русский / Украинский (`ru` / `uk`):** [`hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M`](https://huggingface.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF) (до 4 автопроходов + турнир абзацев с `XLM-RoBERTa`).
- **7 оффлайн-нейродетекторов** (`HF_HUB_OFFLINE=1`):
  1. `GeorgeDrayson/modernbert-ai-detection-raid-mage`
  2. `yaful/MAGE`
  3. `fakespot-ai/roberta-base-ai-text-detection-v1`
  4. `desklib/ai-text-detector-v1.01`
  5. `rasbt/ai-text-detector-modernbert` (контекст 8K)
  6. `TrustSafeAI/RADAR-Vicuna-7B`
  7. `yaya36095/xlm-roberta-text-detector` (RU/UK)

*English README: [README.md](README.md) · Инструкция для ИИ-агента: [AGENT_SETUP.md](AGENT_SETUP.md)*

---

## Что нужно на компьютере

| Параметр | Минимум | Рекомендуется |
|---|---|---|
| ОС | macOS (Apple Silicon) или Linux | macOS M-series / Linux + NVIDIA GPU |
| Память (RAM) | 12 ГБ (`--quant int4`) | 16 ГБ+ (`--quant int8`) |
| Свободный диск | ~22 ГБ (только EN) | ~28–30 ГБ (EN + RU/UK + 7 детекторов) |
| Программы | Python 3.11+, `curl`, [Ollama](https://ollama.com/download) | То же |

---

## Вариант A — Отдать ИИ-агенту (самый простой)

Склонируй репозиторий (или [скачай ZIP-архив](https://github.com/rettargatted/style-editor/archive/refs/heads/main.zip)), открой его в **Claude Code / Cursor / Codex / Antigravity** и просто отправь:

```bash
git clone https://github.com/rettargatted/style-editor.git
cd style-editor
```

```text
Прочитай AGENT_SETUP.md в этом репозитории и полностью скачай, собери, проверь и настрой style-editor на моём компьютере. Спрашивай только перед правкой ~/.claude/ или если не хватает места / не запущена Ollama.
```

Агент сам выполнит все шаги по чеклисту из [AGENT_SETUP.md](AGENT_SETUP.md).

---

## Вариант B — Установка одной командой (macOS / Linux)

Убедись, что **Ollama** установлена и запущена, затем выполни:

```bash
./scripts/install.sh
```

Полезные флаги:
- `./scripts/install.sh --quant int4` — для компьютеров с 8–12 ГБ RAM.
- `./scripts/install.sh --skip-ru-uk` — не скачивать RU/UK-модель (экономит 8.5 ГБ).
- `./scripts/install.sh --force` — пересобрать модели заново.

Скрипт сам создаст `.venv`, поставит `requirements.txt`, соберёт `hip-llama3-8b:latest` потоково без дублирования кэша Hugging Face, скачает RU/UK-модель и 7 оффлайн-детекторов, проверит всё через `scripts/verify.py --quick` и выведет готовые команды подключения к Claude Code и Claude Desktop.

---

## Вариант C — Вручную шаг за шагом

1. **Создай `.venv` и поставь пакеты:**
   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install -r requirements.txt
   ```
2. **Собери EN-модель `hip-llama3-8b:latest` (~9.0 ГБ `int8`):**
   ```bash
   .venv/bin/python scripts/build_hip_llama3_8b.py --quant int8
   ```
   *(Качает `NousResearch/Meta-Llama-3-8B` + `YixuanEvenXu/Llama-3-8B-HIP-adapter` прямо во временную папку, сливает `224/224` LoRA-слоёв, импортирует в Ollama, удаляет временные файлы и делает смоук-тест.)*
3. **Скачай RU/UK-модель (~8.5 ГБ, по желанию):**
   ```bash
   ollama pull hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M
   ```
4. **Скачай 7 оффлайн-нейродетекторов (~7.2 ГБ):**
   ```bash
   .venv/bin/python scripts/download_detectors.py
   ```
5. **Проверь, что всё работает оффлайн:**
   ```bash
   HF_HUB_OFFLINE=1 .venv/bin/python scripts/verify.py --quick
   ```

---

## Подключение к Claude

### Claude Code
```bash
claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- "$(pwd)/.venv/bin/python" "$(pwd)/server.py"
```
1. Добавь `"MCP_TOOL_TIMEOUT": "900000"` в секцию `"env"` файла `~/.claude/settings.json` (таймаут 15 минут, чтобы EN-автоцикл не обрывался).
2. Добавь блок из [CLAUDE_INSTRUCTIONS.md](CLAUDE_INSTRUCTIONS.md) в конец `~/.claude/CLAUDE.md`.
3. Перезапусти Claude Code и проверь командой `claude mcp list` — должно быть `style-editor ... Connected`.

### Claude Desktop
Добавь в `"mcpServers"` в `claude_desktop_config.json` (на macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`):
```json
"style-editor": {
  "command": "/полный/путь/к/style-editor-public/.venv/bin/python",
  "args": ["/полный/путь/к/style-editor-public/server.py"],
  "env": {
    "HF_HUB_OFFLINE": "1"
  }
}
```
Вставь блок из [CLAUDE_INSTRUCTIONS.md](CLAUDE_INSTRUCTIONS.md) в **Settings → Profile → Personal Preferences** (или Project Instructions) и перезапусти Claude Desktop.

---

## Честные замечания
- **Скорость:** на Apple M4 (16 ГБ RAM) полный EN-автоцикл занимает примерно **3–12 минут** на фрагмент (зависит от числа раундов и траекторий).
- **Проверка фактов:** после 5+ последовательных раундов 8B-модель иногда может повторить мысль или чуть сдвинуть формулировку — всегда бегло проверяй числа, даты и смысл (не переписывая предложения вручную).
- **Ошибки `xet-read-token` 404:** скрипт `download_detectors.py` сам ставит `HF_HUB_DISABLE_XET=1`.
- **Лицензия:** [MIT](LICENSE). Веса моделей подчиняются своим лицензиям на Hugging Face.
