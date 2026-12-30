<p align="center"><a href="#встановлення"><img src="../../assets/cover-uk.png" alt="style-editor: пишіть із ШІ, звучіть як людина. Картка локальної вичитки чернетки: штампи прибрано, числа (14%, 2 години) збережено." width="100%"></a></p>

<h1 align="center">Verba <small>(style-editor)</small></h1>

<p align="center"><img src="../../assets/verba-logo.svg" alt="Логотип Verba" width="64" height="64"></p>

<p align="center"><b>100% локальний AI-хаб і 9-детекторний хьюманайзер (EN / RU / UK): інтерфейс у стилі Telegram macOS з авто-темою системи, uncensored локальним чатом (<code>dolphin3:8b</code>), автооновленням із GitHub і підключенням до БУДЬ-ЯКОГО ШІ через MCP.</b></p>

<p align="center" id="languages">
<a href="../../README.md">English</a> · <b>Українська</b> · <a href="../../README.ru.md">Русский</a>
</p>

## Встановлення

**Одне повідомлення вашому ШІ.** Скопіюйте текст нижче й надішліть його вашому AI-асистенту (Claude Code, Cursor, Codex або Antigravity). Він перевірить комп’ютер, локально збере моделі, виконає офлайн-тести й допоможе підключити сервер.

```text
Установи й налаштуй для мене style-editor: https://github.com/rettargatted/style-editor
Прочитай https://raw.githubusercontent.com/rettargatted/style-editor/main/INSTALL.md і виконай усі кроки послідовно.
Підбери оптимальну квантизацію під мою оперативну пам’ять і перевір роботу офлайн. Запитуй мене лише перед зміною глобальних конфігів (наприклад, ~/.claude/) або якщо бракує Python 3.11+, Ollama чи вільного місця на диску.
Якщо в тебе немає доступу до мого комп’ютера, скажи про це одним реченням, назви Claude Code, Cursor, Codex і Antigravity як підтримувані програми та застосовуй правила чистого стилю з тієї сторінки просто в цьому чаті.
```

Веб-чат не може встановлювати локальні моделі — там це повідомлення застосовує правила чистого стилю до поточного діалогу.

<p align="center">
<a href="https://github.com/rettargatted/style-editor/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/rettargatted/style-editor/test.yml?branch=main&style=flat-square&label=tests" alt="Статус тестів CI"></a>
<a href="#сумісність-і-залізо"><img src="https://img.shields.io/badge/platforms-macOS_%C2%B7_Windows_%C2%B7_Linux-1c211f?style=flat-square" alt="Платформи: macOS, Windows, Linux"></a>
<a href="#як-це-працює"><img src="https://img.shields.io/badge/languages-EN_%C2%B7_RU_%C2%B7_UK-1f7a5c?style=flat-square" alt="Мови: EN, RU, UK"></a>
<a href="#девять-офлайн-детекторів"><img src="https://img.shields.io/badge/offline_detectors-9-1c211f?style=flat-square" alt="9 офлайн-нейродетекторів"></a>
<a href="../../LICENSE"><img src="https://img.shields.io/badge/licence-MIT-1c211f?style=flat-square" alt="Ліцензія MIT"></a>
</p>

<p align="center">
<a href="#встановлення">Встановлення</a> · <a href="#різниця-на-практиці">На практиці</a> · <a href="#як-це-працює">Як працює</a> · <a href="#ручне-встановлення">Вручну</a> · <a href="#сумісність-і-залізо">Сумісність</a> · <a href="#безпека-й-приватність">Приватність</a> · <a href="#питання">Питання</a>
</p>

## Два способи роботи

1. **Локальна студія Verba (`ui.py`, `http://127.0.0.1:7860`)** — веб-додаток у стилі **Telegram macOS / Dictator** з автоматичною світлою/темною темою ПК, розділеними чатами **`✦ Хьюманайзер`** і **`◈ Чат AI`** (`dolphin3:8b`), **9-детекторним шлюзом зі світлофором** (`SuperAnnotate RAID`, `MAGE`, `RADAR`, `Fast-DetectGPT`), **автооновленням із GitHub** (`updater.py`) та синхронізацією налаштувань **Чат ↔ AI (MCP)** (`~/.style-editor/config.json` і `chats.json`).
   ```bash
   # macOS / Linux
   .venv/bin/python ui.py --open
   .venv/bin/python cli.py
   .venv/bin/python cli.py -f draft.md -o clean.md
   ```
   ```powershell
   # Windows (PowerShell)
   .venv\Scripts\python.exe ui.py --open
   .venv\Scripts\python.exe cli.py
   .venv\Scripts\python.exe cli.py -f draft.md -o clean.md
   ```
2. **Автоматично всередині БУДЬ-ЯКОГО ШІ (MCP)** — підключіть `server.py` один раз і додайте [AI_INSTRUCTIONS.md](../../AI_INSTRUCTIONS.md) для Claude Code, Claude Desktop, Cursor, Codex CLI, Gemini CLI, Antigravity, VS Code Copilot, Windsurf, Cline, Roo Code або OpenCode. Усі конфіги: **[docs/CLIENTS.md](../../docs/CLIENTS.md)**.

## Одне встановлення — нуль хмарних кредитів

Усе працює локально через [Ollama](https://ollama.com/download) та офлайн-моделі PyTorch (`HF_HUB_OFFLINE=1`).

| Можливість | `style-editor` (локальний MCP) | Хмарні «гуманізатори» / веб-чати |
|---|---|---|
| Ціна та ліміти | **\$0** (безлімітно на своєму ПК) | Підписки та платні кредити |
| Приватність чернеток | Залишаються на комп’ютері (`127.0.0.1`) | Надсилаються на сторонні сервери |
| Англійський рушій | Офіційний CMU HIP `Llama-3-8B` (`arXiv:2605.19516`) | Закриті перефразувальники |
| Українська й російська | `RAIW-12B` Q5_K_M + турнір `XLM-RoBERTa` | Часто слабка якість або помилки |
| Перевірка ШІ-детекторами | **7 офлайн-нейродетекторів** | Немає або одна закрита оцінка |
| Захист чисел, коду й фактів | Строгі фільтри + ізоляція Markdown-блоків | Часто гублять цифри або код |
| Короткі тексти й списки | **Без пропуску:** будь-яка довжина + списки з прозою | Часто ігнорують списки або псують короткі фрази |
| Очищення пам’яті (RAM) | Автоскидання кешів детекторів і Ollama | Не застосовується |

## Різниця на практиці

| Сценарій | Типова проблема простих рерайтерів | З `style-editor` |
|---|---|---|
| Довге EN-есе або звіт | Одноманітний «роботний» ритм, штампи (`delve`, `seamless`) | Цикл CMU HIP (5+ раундів, до 5 траєкторій) + калібрований EN-аудит + ремонт абзаців від оригіналу |
| Короткий текст (1–2 речення) | Лишається сирим ШІ або губить факти | Без пропуску: проходить 5+ раундів HIP (EN) або до 8 проходів (RU/UK) зі строгим захистом фактів |
| Марковані та нумеровані списки | Лишаються сирим ШІ-текстом у Markdown | Пункти від 6 слів гуманізуються зі збереженням префіксів; короткі чек-листи лишаються без змін |
| Числа, одиниці, посилання й код | Губить цифри, ламає `inline code` і таблиці Markdown | Зберігає URL, код, цитати, заголовки, таблиці та всі числа `>= 2` |
| Вигадки й зайвий стиль | Додає «я вважаю», емодзі (`🔥`, `:)`), повтори думок | 9 перевірок блокують вигадки від 1-ї особи, емодзі, смайлики, дублі речень і зрив UK→RU |
| Ноутбук з 16 ГБ RAM | Детектори PyTorch і Ollama перевантажують пам’ять | Вивантажує кеш детекторів перед Ollama, вивантажує Ollama перед аудитом, чистить `7/7` кешів |

## Як це працює

<p align="center"><img src="../../assets/pipeline-uk.png" alt="П’ять етапів: 01 Прийом (будь-яка довжина, код і таблиці ізольовано), 02 Очищення RAM, 03 Перезапис (CMU HIP Llama-3-8B або RAIW-12B), 04 9 перевірок, 05 Аудит і скидання (7 офлайн-детекторів)." width="100%"></p>

1. **Англійська (`en`):** `hip-llama3-8b:latest` (`int8`, ~9.0 ГБ) — **хвильовий пакетний рушій Hot-Ollama:** тримає `Llama-3-8B` гарячою для всіх абзаців і пунктів списку (до **6 хвиль × 2 = 12** траєкторій, динамічний `num_ctx`, 5 раундів у першій хвилі), вивантажує раз за хвилю та перевіряє (`Desklib` від 80 слів, пропускаючи завантаження `Desklib` на фрагментах `< 80` слів, плюс 3 раунди для коротких пунктів списку і перевірка всього документа) до `READY`.
2. **Українська й російська (`uk` / `ru`):** [`hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M`](https://huggingface.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF) (~8.5 ГБ) — до **5 хвиль × 4 = 20** проходів (`temp 0.55–0.78`, динамічний `num_ctx`) і турнір абзаців із `XLM-RoBERTa`.

<a id="девять-офлайн-детекторів"></a>
### Дев’ять офлайн-нейродетекторів

Завантажуються один раз у `~/.cache/huggingface/hub` і працюють повністю без мережі (`HF_HUB_OFFLINE=1`):

1. `GeorgeDrayson/modernbert-ai-detection-raid-mage`
2. `yaful/MAGE`
3. `fakespot-ai/roberta-base-ai-text-detection-v1`
4. `desklib/ai-text-detector-v1.01`
5. `rasbt/ai-text-detector-modernbert` *(контекст 8K)*
6. `TrustSafeAI/RADAR-Vicuna-7B` *(перефразування)*
7. `yaya36095/xlm-roberta-text-detector` *(багатомовний RU/UK)*
8. `SuperAnnotate/ai-detector` *(RoBERTa-large, 44k RAID + 14 LLM)*
9. `openai-community/gpt2-medium` *(zero-shot **Fast-DetectGPT**, ICLR 2024)*

### Інструменти MCP

| Інструмент | Призначення |
|---|---|
| `polish_style(text, language="auto", mode="max")` | Повний автоматичний цикл редактури із захистом фактів, ізоляцією RAM і прогрес-сигналами |
| `check_ai_score(text, language="auto")` | Лише діагностика: евристики + усі 7 локальних нейродетекторів |
| `check_humanizer_status()` | Перевіряє Ollama, встановлені моделі та готовність `7/7` детекторів |

## Ручне встановлення

Вимоги: **Python 3.11+** і запущена [Ollama](https://ollama.com/download) (працює на **macOS**, **Windows 10/11** і **Linux** — `curl` не потрібен).

<details>
<summary><b>Встановлення однією командою (macOS / Linux)</b></summary>

```bash
git clone https://github.com/rettargatted/style-editor.git ~/style-editor
cd ~/style-editor
./scripts/install.sh
```

Корисні прапорці:
- `./scripts/install.sh --quant int4` — для машин із 8–12 ГБ RAM.
- `./scripts/install.sh --skip-ru-uk` — пропустити RU/UK-модель (8.5 ГБ), якщо потрібна лише англійська.
- `./scripts/install.sh --force` — примусово перезібрати моделі.

</details>

<details>
<summary><b>Встановлення однією командою (Windows PowerShell)</b></summary>

```powershell
git clone https://github.com/rettargatted/style-editor.git "$env:USERPROFILE\style-editor"
cd "$env:USERPROFILE\style-editor"
.\scripts\install.ps1
```

Корисні прапорці:
- `.\scripts\install.ps1 -Quant int4` — для машин із 8–12 ГБ RAM.
- `.\scripts\install.ps1 -SkipRuUk` — пропустити RU/UK-модель (8.5 ГБ), якщо потрібна лише англійська.
- `.\scripts\install.ps1 -Force` — примусово перезібрати моделі.

</details>

<details>
<summary><b>Claude Code</b></summary>

```bash
claude mcp add -s user style-editor -e HF_HUB_OFFLINE=1 -- "$HOME/style-editor/.venv/bin/python" "$HOME/style-editor/server.py"
```

1. Додайте `"MCP_TOOL_TIMEOUT": "900000"` (15 хвилин) до `"env"` у `~/.claude/settings.json` (зберігши наявні параметри).
2. Допишіть блок із [CLAUDE_INSTRUCTIONS.md](../../CLAUDE_INSTRUCTIONS.md) у кінець `~/.claude/CLAUDE.md`.
3. Перезапустіть Claude Code і перевірте `claude mcp list` (`style-editor ... Connected`).

</details>

<details>
<summary><b>Claude Desktop</b></summary>

Додайте до `"mcpServers"` у файлі `claude_desktop_config.json` (`~/Library/Application Support/Claude/claude_desktop_config.json` на macOS):

```json
"style-editor": {
  "command": "/path/to/style-editor/.venv/bin/python",
  "args": ["/path/to/style-editor/server.py"],
  "env": {
    "HF_HUB_OFFLINE": "1"
  }
}
```

Вставте блок із [CLAUDE_INSTRUCTIONS.md](../../CLAUDE_INSTRUCTIONS.md) у **Settings → Profile → Personal Preferences** і перезапустіть Claude Desktop.

</details>

<details>
<summary><b>Cursor, Codex CLI, Gemini CLI, Antigravity, VS Code Copilot, Windsurf та інші</b></summary>

Готові конфіги для всіх основних AI-клієнтів зібрані в **[docs/CLIENTS.md](../../docs/CLIENTS.md)**, а універсальний промпт — у **[AI_INSTRUCTIONS.md](../../AI_INSTRUCTIONS.md)**.

</details>

<details>
<summary><b>Покрокове складання вручну</b></summary>

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# 1. EN-модель (~9.0 ГБ int8; для 8–12 ГБ RAM — --quant int4)
.venv/bin/python scripts/build_hip_llama3_8b.py --quant int8

# 2. RU/UK-модель (~8.5 ГБ, за бажанням)
ollama pull hf.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF:Q5_K_M

# 3. Завантаження 7 офлайн-нейродетекторів (~7.2 ГБ)
HF_HUB_DISABLE_XET=1 .venv/bin/python scripts/download_detectors.py

# 4. Офлайн-перевірка
HF_HUB_OFFLINE=1 .venv/bin/python scripts/verify.py --quick
.venv/bin/python -m unittest discover -s tests -v
```

</details>

## Сумісність і залізо

| Платформа / клієнт | Статус | Рекомендована конфігурація |
|---|---|---|
| macOS Apple Silicon (16 ГБ+ RAM) | **перевірено** | `--quant int8`, ~27 ГБ вільно (повна) / ~22 ГБ (лише EN) |
| Windows 10/11 (PowerShell, NVIDIA CUDA або CPU) | **підтримується (CI перевірено)** | `.\scripts\install.ps1` (`-Quant int8` / `int4`) |
| Linux (x86_64 / ARM64, NVIDIA CUDA або CPU) | **підтримується (CI перевірено)** | `./scripts/install.sh` (`--quant int8` / `int4`), автоочищення VRAM CUDA |
| macOS / Linux / Windows (8–12 ГБ RAM) | підтримується | `--quant int4` / `-Quant int4`, ~24 ГБ вільно (повна) / ~19 ГБ (лише EN) |
| Окремий веб-чат (`ui.py`) та CLI (`cli.py`) | **перевірено** | Без зайвих пакетів, `127.0.0.1:7860` |
| Claude Code | **перевірено** | Глобальний stdio MCP + `MCP_TOOL_TIMEOUT=1800000` |
| Claude Desktop | підтримується | `claude_desktop_config.json` + прогрес-сигнали |
| Cursor / Codex CLI / Gemini CLI / Antigravity / Copilot / Windsurf | підтримується | Конфіги в [docs/CLIENTS.md](../../docs/CLIENTS.md) |
| Веб-чати (ChatGPT, Claude.ai, Gemini) | правила + веб-UI | Промпт із [AI_INSTRUCTIONS.md](../../AI_INSTRUCTIONS.md#web-chats-no-mcp-support) + `ui.py` |

## Безпека й приватність

- **Під час роботи немає зовнішніх запитів:** локальна Ollama на `127.0.0.1:11434` і детектори в режимі `HF_HUB_OFFLINE=1`.
- **Немає акаунтів, ключів, телеметрії та історії чернеток:** відкритий Python-код.
- **Немає прихованих змін конфігів:** інсталятор не редагує `~/.claude/` без вашого підтвердження.

Деталі: [SECURITY.md](../../SECURITY.md)

## Питання

<details>
<summary><b>Скільки це коштує?</b></summary>

`style-editor` безкоштовний (ліцензія MIT) і не витрачає платні API-кредити. Потрібні лише оперативна пам’ять і ~19–28 ГБ на диску.

</details>

<details>
<summary><b>Як швидко працює?</b></summary>

- Короткі тексти (1–2 речення): проходять повну гуманізацію без пропуску — зазвичай **30–120 с** (EN) або **15–60 с** (RU/UK).
- Повний прогін EN на Apple M4 (16 ГБ): зазвичай **3–18 хвилин**.
- Повний прогін RU/UK: зазвичай **1–6 хвилин**.
- Для великих документів підніміть `MCP_TOOL_TIMEOUT` до `1800000`–`3600000` мс (30–60 хв).

</details>

<details>
<summary><b>Як оновити або видалити?</b></summary>

- **Оновити:** `git -C ~/style-editor pull`, потім `scripts/verify.py --quick`.
- **Видалити:** точні команди в [SECURITY.md](../../SECURITY.md#removal).

</details>

## Документація

| Файл | Зміст |
|---|---|
| [INSTALL.md](../../INSTALL.md) | Єдина інструкція встановлення для AI-агентів і fallback для веб-чатів |
| [AI_INSTRUCTIONS.md](../../AI_INSTRUCTIONS.md) | Універсальний промпт автохьюманізації (EN і RU) для будь-якого ШІ |
| [docs/CLIENTS.md](../../docs/CLIENTS.md) | Конфіги для Claude, Cursor, Codex, Gemini CLI, Antigravity, Copilot, Windsurf, Cline, OpenCode |
| [CLAUDE_INSTRUCTIONS.md](../../CLAUDE_INSTRUCTIONS.md) | Промпт для Claude Code / Claude Desktop |
| [SECURITY.md](../../SECURITY.md) | Що читає, пише, завантажує та як повністю видалити |
| [ui.py](../../ui.py) / [cli.py](../../cli.py) | Локальний веб-чат (`127.0.0.1:7860`) і термінальний чат / CLI |
| [tests/test_guards.py](../../tests/test_guards.py) / [tests/test_ui_and_cli.py](../../tests/test_ui_and_cli.py) | Офлайн unit-тести фільтрів, веб-чату й CLI |

<sub>[Ліцензія MIT](../../LICENSE). Проєкт заснований на підході CMU HIP (*«Base Models Look Human To AI Detectors»*, [`arXiv:2605.19516`](https://arxiv.org/abs/2605.19516)) для приватного локального редагування й досліджень стійкості детекторів. Ваги моделей підпадають під ліцензії їхніх авторів на Hugging Face.</sub>
