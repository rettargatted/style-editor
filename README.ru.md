<p align="center"><a href="#установка"><img src="assets/cover-ru.png" alt="style-editor: пишите с ИИ, звучите как человек. Карточка локальной вычитки черновика: штампы убраны, числа (14%, 2 часа) сохранены." width="100%"></a></p>

<h1 align="center">Verba <small>(style-editor)</small></h1>

<p align="center"><img src="assets/verba-logo.svg" alt="Логотип Verba" width="64" height="64"></p>

<p align="center"><b>100% локальный AI-хаб и 9-детекторный хьюманайзер (EN / RU / UK): интерфейс в стиле Telegram macOS с авто-темой системы, uncensored локальным чатом (<code>dolphin3:8b</code>), автообновлением с GitHub и подключением к ЛЮБОЙ AI через MCP.</b></p>

<p align="center" id="languages">
<a href="README.md">English</a> · <a href="docs/i18n/uk.md">Українська</a> · <b>Русский</b>
</p>

## Установка

**Одно сообщение вашему ИИ.** Скопируйте текст ниже и отправьте его вашему AI-помощнику (Claude Code, Cursor, Codex CLI, Gemini CLI или Antigravity). Он проверит компьютер, локально соберёт модели, прогонит тесты и подключит клиент — а также подготовит отдельный веб-чат (`ui.py`) и CLI (`cli.py`).

```text
Установи и настрой для меня style-editor: https://github.com/rettargatted/style-editor
Прочитай https://raw.githubusercontent.com/rettargatted/style-editor/main/INSTALL.md и выполни все шаги по порядку.
Подбери оптимальную квантизацию под мою оперативную память и проверь работу оффлайн. Спрашивай меня только перед правкой глобальных конфигов (~/.claude/, ~/.cursor/mcp.json, ~/.codex/config.toml, ~/.gemini/settings.json) или если не хватает Python 3.11+, Ollama или свободного места на диске.
Если у тебя нет доступа к моему компьютеру, скажи об этом одной фразой, назови Claude Code, Cursor, Codex CLI, Gemini CLI и Antigravity (плюс отдельный ui.py/cli.py) и применяй правила чистого стиля с той страницы прямо в этом чате.
```

Веб-чат не умеет ставить локальные модели — там это сообщение включает правила чистого стиля, а черновик можно сразу вставить в локальный веб-чат (`http://127.0.0.1:7860`).

<p align="center">
<a href="https://github.com/rettargatted/style-editor/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/rettargatted/style-editor/test.yml?branch=main&style=flat-square&label=tests" alt="Статус тестов CI"></a>
<a href="#совместимость-и-железо"><img src="https://img.shields.io/badge/platforms-macOS_%C2%B7_Windows_%C2%B7_Linux-1c211f?style=flat-square" alt="Платформы: macOS, Windows, Linux"></a>
<a href="#как-это-работает"><img src="https://img.shields.io/badge/languages-EN_%C2%B7_RU_%C2%B7_UK-1f7a5c?style=flat-square" alt="Языки: EN, RU, UK"></a>
<a href="#девять-оффлайн-детекторов"><img src="https://img.shields.io/badge/offline_detectors-9-1c211f?style=flat-square" alt="9 оффлайн-нейродетекторов"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-1c211f?style=flat-square" alt="Лицензия MIT"></a>
</p>

<p align="center">
<a href="#установка">Установка</a> · <a href="#разница-на-практике">На практике</a> · <a href="#как-это-работает">Как работает</a> · <a href="#ручная-установка">Вручную</a> · <a href="#совместимость-и-железо">Совместимость</a> · <a href="#безопасность-и-приватность">Приватность</a> · <a href="#вопросы">Вопросы</a>
</p>

## Два способа работы

1. **Локальная студия Verba (`ui.py`, `http://127.0.0.1:7860`)** — веб-приложение в стиле **Telegram macOS / Dictator** с автоматической светлой/тёмной темой ПК:
   - **Два режима:** `✦ Хьюманайзер` + `◈ Локальный Чат AI` (`dolphin3:8b` без цензуры, потоковый вывод, пульт параметров модели и кнопка **«✦ Прогнать через Хьюманайзер»** на любом ответе).
   - **Встроенный 9-детекторный шлюз со светофором** (включая **`SuperAnnotate/ai-detector`**, **`MAGE Longformer`**, **`RADAR-Vicuna-7B`** и **`Fast-DetectGPT`** — локальная проверка уровня ZeroGPT/GPTZero с кликабельной подсветкой каждого предложения).
   - **Автообновление с GitHub (`updater.py`)** — при запуске проверяет `rettargatted/style-editor` и безопасно скачивает свежую версию (не затирая локальные правки разработчика и `.venv`).
   - **Живая консоль диагностики**, кнопка **Отмена**, персистентная история чатов (`~/.style-editor/chats.json`) и тумблер **Синхронизация Чат ↔ AI (MCP)** (`~/.style-editor/config.json`).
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
2. **Автоматически внутри ЛЮБОЙ AI (MCP)** — подключите `server.py` один раз и вставьте [AI_INSTRUCTIONS.md](AI_INSTRUCTIONS.md), чтобы Claude Code, Claude Desktop, Cursor, Codex CLI, Gemini CLI, Antigravity, VS Code Copilot, Windsurf, Cline, Roo Code или OpenCode сами прогоняли каждый текст без вопросов. Конфиги для всех программ: **[docs/CLIENTS.md](docs/CLIENTS.md)**.

## Одна установка — ноль облачных кредитов

Всё работает локально через [Ollama](https://ollama.com/download) и оффлайн-модели PyTorch (`HF_HUB_OFFLINE=1`).

| Возможность | `style-editor` (локальный MCP) | Облачные «гуманизаторы» / веб-чаты |
|---|---|---|
| Цена и лимиты | **\$0** (безлимитно на своём ПК) | Подписки и платные кредиты |
| Приватность черновиков | Не покидают компьютер (`127.0.0.1`) | Уходят на чужие серверы |
| Английский движок | Официальный CMU HIP `Llama-3-8B` (`arXiv:2605.19516`) | Закрытые перефразировщики |
| Русский и украинский | `RAIW-12B` Q5_K_M + турнир `XLM-RoBERTa` | Часто слабое качество или ошибки |
| Проверка ИИ-детекторами | **7 оффлайн-нейродетекторов** | Нет или одна закрытая оценка |
| Защита чисел, кода и фактов | Строгие фильтры + изоляция Markdown-блоков | Часто теряют цифры или код |
| Короткие тексты и списки | **Без пропуска:** любая длина + списки с прозой | Часто игнорируют списки или портят короткие фразы |
| Очистка памяти (RAM) | Автосброс кэшей детекторов и Ollama | Не применимо |

## Разница на практике

| Сценарий | Частая проблема обычных рерайтеров | С `style-editor` |
|---|---|---|
| Длинное EN-эссе или отчёт | Ровный «роботный» ритм, штампы (`delve`, `seamless`, списки из 3) | Цикл CMU HIP (5+ раундов, до 5 траекторий) + калиброванный EN-аудит + ремонт абзацев от оригинала |
| Короткий текст (1–2 фразы) | Либо остаётся сырым ИИ, либо теряет факты | Без пропуска: проходит 5+ раундов HIP (EN) или до 8 проходов (RU/UK) со строгой защитой фактов |
| Маркированные и нумерованные списки | Остаются сырым ИИ-текстом внутри Markdown | Пункты от 6 слов гуманизируются с сохранением префиксов (`- `, `1. `); короткие чек-листы не трогаются |
| Цифры, единицы, ссылки и код | Теряет числа, ломает `inline code` и таблицы Markdown | Сохраняет URL, код, цитаты, заголовки, таблицы и все числа `>= 2` (допускает точное прописью вроде `2` → `две`) |
| Выдумки и лишний стиль | Добавляет «я думаю», эмодзи (`🔥`, `:)`), дублирует мысли | 9 проверок отбрасывают выдумки от 1-го лица, эмодзи, смайлики, повторы предложений, потерю имён и срыв UK→RU |
| Ноутбук с 16 ГБ RAM | PyTorch-детекторы и Ollama душат память | Освобождает кэш детекторов перед Ollama, выгружает Ollama перед финальным аудитом, чистит `7/7` кэшей на выходе |

## Как это работает

<p align="center"><img src="assets/pipeline-ru.png" alt="Пять этапов: 01 Приём (любая длина, код и таблицы изолированы), 02 Очистка RAM, 03 Перезапись (CMU HIP Llama-3-8B или RAIW-12B), 04 9 проверок, 05 Аудит и сброс (7 оффлайн-детекторов)." width="100%"></p>

1. **Английский (`en`):** `hip-llama3-8b:latest` (`int8`, ~9.0 ГБ) — собирается локально из открытого [`NousResearch/Meta-Llama-3-8B`](https://huggingface.co/NousResearch/Meta-Llama-3-8B) + официального адаптера CMU HIP [`YixuanEvenXu/Llama-3-8B-HIP-adapter`](https://huggingface.co/YixuanEvenXu/Llama-3-8B-HIP-adapter) (*«Base Models Look Human To AI Detectors»*, [`arXiv:2605.19516`](https://arxiv.org/abs/2605.19516)). **Волновой пакетный движок (Batched Hot-Ollama):** держит `Llama-3-8B` горячей в памяти сразу для всех абзацев и пунктов списка (до **6 волн × 2 траектории = 12**, динамический `num_ctx`, ровно 5 раундов в первой волне), выгружает один раз за волну и проверяет калиброванными детекторами (`Desklib` от 80 слов, `RAID+MAGE` + `RoBERTa` для любой длины — без лишней загрузки `Desklib` на фрагментах `< 80` слов, плюс 3 раунда для коротких пунктов списка и проверка всего документа) до статуса `READY`.
2. **Русский и украинский (`ru` / `uk`):** [`hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M`](https://huggingface.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF) (~8.5 ГБ) — до **5 волн × 4 = 20** проходов (`temp 0.55–0.78`, динамический `num_ctx`) и турнир абзацев под контролем `XLM-RoBERTa` до статуса `READY`.

<a id="девять-оффлайн-детекторов"></a>
### Девять оффлайн-нейродетекторов

Скачиваются один раз в `~/.cache/huggingface/hub` и работают строго без сети (`HF_HUB_OFFLINE=1`):

1. `GeorgeDrayson/modernbert-ai-detection-raid-mage`
2. `yaful/MAGE`
3. `fakespot-ai/roberta-base-ai-text-detection-v1`
4. `desklib/ai-text-detector-v1.01`
5. `rasbt/ai-text-detector-modernbert` *(контекст 8K)*
6. `TrustSafeAI/RADAR-Vicuna-7B` *(перефразирование)*
7. `yaya36095/xlm-roberta-text-detector` *(мультиязычный RU/UK)*
8. `SuperAnnotate/ai-detector` *(RoBERTa-large, обученный на 44k RAID + 14 LLM; ловит и короткий ИИ-текст)*
9. `openai-community/gpt2-medium` *(zero-shot **Fast-DetectGPT**, ICLR 2024)*

### Инструменты MCP

| Инструмент | Назначение |
|---|---|
| `polish_style(text, language="auto", mode="max")` | Полный автоматический цикл редактуры с проверками фактов, изоляцией RAM и прогресс-сигналами |
| `check_ai_score(text, language="auto")` | Только диагностика: эвристики + все 7 локальных нейродетекторов |
| `check_humanizer_status()` | Проверяет Ollama, установленные модели и готовность `7/7` детекторов |

## Ручная установка

Требования: **Python 3.11+** и запущенная [Ollama](https://ollama.com/download) (работает на **macOS**, **Windows 10/11** и **Linux** — `curl` больше не нужен).

<details>
<summary><b>Установка одной командой (macOS / Linux)</b></summary>

```bash
git clone https://github.com/rettargatted/style-editor.git ~/style-editor
cd ~/style-editor
./scripts/install.sh
```

Полезные флаги:
- `./scripts/install.sh --quant int4` — для машин с 8–12 ГБ RAM.
- `./scripts/install.sh --skip-ru-uk` — пропустить RU/UK-модель (8.5 ГБ), если нужен только английский.
- `./scripts/install.sh --force` — пересобрать модели принудительно.

</details>

<details>
<summary><b>Установка одной командой (Windows PowerShell)</b></summary>

```powershell
git clone https://github.com/rettargatted/style-editor.git "$env:USERPROFILE\style-editor"
cd "$env:USERPROFILE\style-editor"
.\scripts\install.ps1
```

Полезные флаги:
- `.\scripts\install.ps1 -Quant int4` — для машин с 8–12 ГБ RAM.
- `.\scripts\install.ps1 -SkipRuUk` — пропустить RU/UK-модель (8.5 ГБ), если нужен только английский.
- `.\scripts\install.ps1 -Force` — пересобрать модели принудительно.

</details>

<details>
<summary><b>Отдельный веб-чат и CLI в терминале (без AI-клиента)</b></summary>

```bash
cd ~/style-editor
.venv/bin/python ui.py --open      # откроет http://127.0.0.1:7860 в браузере
.venv/bin/python cli.py            # интерактивный чат в терминале
.venv/bin/python cli.py --status   # проверить Ollama, модели и 7 детекторов
```

</details>

<details>
<summary><b>Claude Code</b></summary>

```bash
claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- "$HOME/style-editor/.venv/bin/python" "$HOME/style-editor/server.py"
```

1. Добавьте `"MCP_TOOL_TIMEOUT": "900000"` (15 минут) в раздел `"env"` файла `~/.claude/settings.json` (не затирая остальные настройки).
2. Допишите блок из [CLAUDE_INSTRUCTIONS.md](CLAUDE_INSTRUCTIONS.md) в конец `~/.claude/CLAUDE.md`.
3. Перезапустите Claude Code и проверьте командой `claude mcp list` статус `style-editor ... Connected`.

</details>

<details>
<summary><b>Claude Desktop</b></summary>

Добавьте в `"mcpServers"` в файле `claude_desktop_config.json` (`~/Library/Application Support/Claude/claude_desktop_config.json` на macOS):

```json
"style-editor": {
  "command": "/path/to/style-editor/.venv/bin/python",
  "args": ["/path/to/style-editor/server.py"],
  "env": {
    "HF_HUB_OFFLINE": "1"
  }
}
```

Вставьте блок из [CLAUDE_INSTRUCTIONS.md](CLAUDE_INSTRUCTIONS.md) в **Settings → Profile → Personal Preferences** (или Project Instructions) и перезапустите Claude Desktop.

</details>

<details>
<summary><b>Cursor, Codex CLI, Gemini CLI, Antigravity, VS Code Copilot, Windsurf и другие</b></summary>

Готовые конфиги для **всех популярных AI-клиентов** собраны в **[docs/CLIENTS.md](docs/CLIENTS.md)**, а универсальный промпт автохьюманизации (EN и RU) — в **[AI_INSTRUCTIONS.md](AI_INSTRUCTIONS.md)**.

Стандартные параметры stdio MCP для любого клиента:
- **Command:** `/path/to/style-editor/.venv/bin/python`
- **Args:** `["/path/to/style-editor/server.py"]`
- **Env:** `{ "HF_HUB_OFFLINE": "1" }`
- **Таймаут:** `1800000` мс / `1800` с (30 минут) для длинных документов.

</details>

<details>
<summary><b>Пошаговая сборка вручную</b></summary>

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# 1. Сборка EN-модели (~9.0 ГБ int8; для 8–12 ГБ RAM — --quant int4)
.venv/bin/python scripts/build_hip_llama3_8b.py --quant int8

# 2. RU/UK-модель (~8.5 ГБ, по желанию)
ollama pull hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M

# 3. Загрузка 7 оффлайн-нейродетекторов (~7.2 ГБ)
HF_HUB_DISABLE_XET=1 .venv/bin/python scripts/download_detectors.py

# 4. Оффлайн-проверка
HF_HUB_OFFLINE=1 .venv/bin/python scripts/verify.py --quick
.venv/bin/python -m unittest discover -s tests -v
```

</details>

## Совместимость и железо

| Платформа / клиент | Статус | Рекомендуемая конфигурация |
|---|---|---|
| macOS Apple Silicon (16 ГБ+ RAM) | **проверено** | `--quant int8`, ~27 ГБ свободно (полная) / ~22 ГБ (только EN) |
| Windows 10/11 (PowerShell, NVIDIA CUDA или CPU) | **поддерживается (CI проверен)** | `.\scripts\install.ps1` (`-Quant int8` для 16 ГБ+, `-Quant int4` для 8–12 ГБ) |
| Linux (x86_64 / ARM64, NVIDIA CUDA или CPU) | **поддерживается (CI проверен)** | `./scripts/install.sh` (`--quant int8` / `int4`), автоочистка VRAM CUDA |
| macOS / Linux / Windows (8–12 ГБ RAM) | поддерживается | `--quant int4` / `-Quant int4`, ~24 ГБ свободно (полная) / ~19 ГБ (только EN) |
| Отдельный веб-чат (`ui.py`) и CLI (`cli.py`) | **проверено** | Без лишних пакетов, `127.0.0.1:7860`, чат + файлы/пайпы |
| Claude Code | **проверено** | Глобальный stdio MCP + `MCP_TOOL_TIMEOUT=1800000` |
| Claude Desktop | поддерживается | `claude_desktop_config.json` + прогресс-сигналы |
| Cursor / Codex CLI / Gemini CLI | поддерживается | Готовые конфиги в [docs/CLIENTS.md](docs/CLIENTS.md) |
| Antigravity / VS Code Copilot / Windsurf / Cline / OpenCode | поддерживается | Готовые конфиги в [docs/CLIENTS.md](docs/CLIENTS.md) |
| Веб-чаты (ChatGPT, Claude.ai, Gemini) | правила + веб-UI | Промпт из [AI_INSTRUCTIONS.md](AI_INSTRUCTIONS.md#web-chats-no-mcp-support) + `ui.py` |

## Безопасность и приватность

- **В работе нет внешних запросов:** локальная Ollama на `127.0.0.1:11434` и детекторы в режиме `HF_HUB_OFFLINE=1`.
- **Нет аккаунтов, ключей, телеметрии и истории черновиков:** открытый, легко проверяемый код на Python.
- **Нет скрытых правок настроек:** установщик не трогает `~/.claude/` без вашего подтверждения.

Подробный список чтений, записей и команд удаления: [SECURITY.md](SECURITY.md)

## Вопросы

<details>
<summary><b>Сколько это стоит?</b></summary>

`style-editor` полностью бесплатный (лицензия MIT) и не тратит платные API-кредиты. Нужны только локальная память и ~19–28 ГБ на диске.

</details>

<details>
<summary><b>Как быстро работает?</b></summary>

- Короткие тексты (1–2 фразы): проходят полную гуманизацию без пропуска — обычно **50–60 с** (EN) или **40–60 с** (RU/UK) на Apple M4.
- Среднее EN-эссе (~120–170 слов) на Apple M4 (16 ГБ): обычно **3–6 минут** с единым связным чанком и горячими волнами Ollama (~`10–12 ток/с`). На NVIDIA GPU (Windows / Linux) — заметно быстрее.
- Полный прогон RU/UK: обычно **1–6 минут** в зависимости от длины и турнира абзацев.
- Для очень длинных многостраничных текстов поднимите `MCP_TOOL_TIMEOUT` до `1800000`–`3600000` мс (30–60 минут).

</details>

<details>
<summary><b>Переменные окружения</b></summary>

| Переменная | По умолчанию | Описание |
|---|---|---|
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | Адрес локальной Ollama |
| `STYLE_EDITOR_MODEL_EN` | `hip-llama3-8b:latest` | EN-модель в Ollama |
| `STYLE_EDITOR_MODEL_MULTI` | `hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M` | RU/UK-модель в Ollama |
| `STYLE_EDITOR_HIP_ROUNDS` | `5` | Целевое число принятых раундов HIP |
| `STYLE_EDITOR_WAVE_SIZE` | `2` | Горячих EN-траекторий за одну волну |
| `STYLE_EDITOR_MAX_WAVES` | `6` | Максимум автоматических EN-волн (`6 × 2 = 12`) до `READY` |
| `STYLE_EDITOR_MULTI_PASSES` | `20` | Максимум проходов для RU/UK (`5 × 4` волн) до `READY` |

</details>

<details>
<summary><b>Как обновить или удалить?</b></summary>

- **Обновить:** `git -C ~/style-editor pull`, затем `scripts/verify.py --quick`.
- **Удалить:** точные команды в [SECURITY.md](SECURITY.md#removal).

</details>

<details>
<summary><b>Решение проблем</b></summary>

| Симптом | Что сделать |
|---|---|
| `HTTP 404` на `xet-read-token` Hugging Face | Запускайте загрузку детекторов с `HF_HUB_DISABLE_XET=1` |
| `Error: LoRA adapters are no longer supported` | Используйте `scripts/build_hip_llama3_8b.py` (сливает LoRA в safetensors до импорта) |
| Таймаут в Claude Code | Добавьте `"MCP_TOOL_TIMEOUT": "900000"` в `"env"` файла `~/.claude/settings.json` |
| Не хватает памяти на 16 ГБ | Закройте тяжёлые приложения; `server.py` сам сбрасывает кэши детекторов и выгружает Ollama |

</details>

## Документация

| Файл | Содержание |
|---|---|
| [INSTALL.md](INSTALL.md) | Единая инструкция установки для AI-агентов и fallback для веб-чатов |
| [AI_INSTRUCTIONS.md](AI_INSTRUCTIONS.md) | Универсальный промпт автохьюманизации (EN и RU) под любую AI |
| [docs/CLIENTS.md](docs/CLIENTS.md) | Конфиги для Claude, Cursor, Codex, Gemini CLI, Antigravity, Copilot, Windsurf, Cline, OpenCode |
| [CLAUDE_INSTRUCTIONS.md](CLAUDE_INSTRUCTIONS.md) | Русский блок правил для Claude Code / Claude Desktop |
| [SECURITY.md](SECURITY.md) | Что читает, пишет, скачивает и как полностью удалить |
| [ui.py](ui.py) / [cli.py](cli.py) | Отдельный локальный веб-чат (`127.0.0.1:7860`) и терминальный чат / CLI |
| [tests/test_guards.py](tests/test_guards.py) / [tests/test_ui_and_cli.py](tests/test_ui_and_cli.py) | Оффлайн unit-тесты фильтров, веб-чата и CLI |

<sub>[Лицензия MIT](LICENSE). Проект основан на подходе CMU HIP (*«Base Models Look Human To AI Detectors»*, [`arXiv:2605.19516`](https://arxiv.org/abs/2605.19516)) для приватной локальной редактуры и исследований устойчивости детекторов. Веса моделей распространяются по лицензиям их авторов на Hugging Face. Независимый проект, не связанный с Anthropic или Ollama.</sub>
