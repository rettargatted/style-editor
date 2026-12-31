<p align="center">
<picture>
<source media="(prefers-color-scheme: dark)" srcset="../../assets/verba-logo-dark.svg">
<img src="../../assets/verba-logo.svg" alt="Логотип Verba" width="72" height="72">
</picture>
</p>

<h1 align="center">Verba</h1>

<p align="center"><b>Локальний г’юманайзер (humanizer) текстів ШІ українською, російською та англійською</b></p>

<p align="center">Verba переписує текст, створений ШІ, щоб він більше скидався на написаний людиною, і перевіряє результат детекторами ШІ. Усе працює на Вашому комп’ютері: безкоштовно, без облікового запису й підписки.</p>

<p align="center"><a href="../../README.md">English</a> · <a href="../../README.ru.md">Русский</a> · <b>Українська</b></p>

<p align="center">
<a href="https://github.com/rettargatted/style-editor/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/rettargatted/style-editor/test.yml?branch=main&style=flat-square&label=tests&labelColor=171716" alt="Стан тестів"></a>
<img src="https://img.shields.io/badge/macOS_·_Windows_·_Linux-171716?style=flat-square" alt="Працює на macOS, Windows і Linux">
<a href="../../LICENSE"><img src="https://img.shields.io/badge/licence-MIT-171716?style=flat-square" alt="Ліцензія MIT"></a>
</p>

<p>
<picture>
<source media="(prefers-color-scheme: dark)" srcset="../../assets/window-uk-dark.png">
<img src="../../assets/window-uk-light.png" alt="Г’юманайзер у вікні Verba: ліворуч список текстів, у центрі переписаний текст, праворуч оцінки детекторів" width="100%">
</picture>
</p>

<p align="center"><sub>Приклад вікна. Текст і оцінки умовні.</sub></p>

## Що таке г’юманайзер

Текст, написаний ШІ, легко впізнати: готові звороти на зразок «відіграє важливу роль» і «в сучасному світі», речення однакової довжини, переліки по три. Г’юманайзер переписує таку чернетку простіше й різноманітніше, зберігаючи зміст.

## Що вміє Verba

- **Переписує чернетку.** Підходять есе, листи, короткі повідомлення та списки. Мовна модель працює на Вашому комп’ютері через [Ollama](https://ollama.com/download).
- **Береже факти.** Посилання, код, цитати й таблиці залишаються без змін. Числа, імена та заперечення звіряються з вихідним текстом, і Verba попереджає, якщо зміст міг змінитися.
- **Перевіряє на ШІ.** Видно оцінки всіх детекторів і речення, які досі схожі на ШІ. Текст можна перевірити й без переписування.
- **Містить локальний чат із ШІ.** У ньому працює модель без цензури, а будь-яку відповідь можна надіслати в г’юманайзер однією кнопкою.
- **Працює з Вашим ШІ-помічником.** Claude, Cursor, Codex CLI, Gemini CLI та інші помічники з підтримкою MCP можуть обробляти свої чернетки через Verba.

## Встановлення

Потрібні Python 3.11 або новіший, запущена програма [Ollama](https://ollama.com/download), Git, 16 ГБ пам’яті для звичайної моделі та близько 30 ГБ вільного місця на диску. Для комп’ютерів із меншою пам’яттю є зменшена модель `int4`.

**macOS і Linux**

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

**Запуск вікна.** Воно відкривається за адресою `http://127.0.0.1:7860`.

```bash
.venv/bin/python ui.py --open
```

```powershell
.venv\Scripts\python.exe ui.py --open
```

| Параметр встановлювача | macOS, Linux | Windows |
|---|---|---|
| Зменшена англійська модель | `--quant int4` | `-Quant int4` |
| Без російської та української, заощаджує 8,5 ГБ | `--skip-ru-uk` | `-SkipRuUk` |
| Додати модель для чату, близько 9 ГБ | `--with-chat` | `-WithChat` |

<details>
<summary><b>Доручити встановлення ШІ-помічнику</b></summary>

Надішліть це повідомлення помічнику, який може виконувати команди на Вашому комп’ютері, наприклад Claude Code, Cursor, Codex CLI або Gemini CLI:

```text
Встанови мені style-editor: https://github.com/rettargatted/style-editor
Прочитай https://raw.githubusercontent.com/rettargatted/style-editor/main/INSTALL.md і виконай усі кроки.
Запитай мене, перш ніж змінювати спільні файли налаштувань, і скажи, якщо бракує Python 3.11+, Ollama або місця на диску.
```

</details>

## Як працює г’юманайзер

<p>
<picture>
<source media="(prefers-color-scheme: dark)" srcset="../../assets/pipeline-uk-dark.png">
<img src="../../assets/pipeline-uk-light.png" alt="П’ять кроків. Чернетка: Ви вставляєте текст. Захист: посилання, код і цитати відкладаються. Редагування: локальна модель переписує текст. Звірка: числа й імена мають збігтися. Перевірка: результат читають детектори ШІ." width="100%">
</picture>
</p>

Якщо перевірку не пройдено, Verba пробує знову й залишає найкращий варіант. Якщо і він не проходить, результат позначається **Не готово**, а поруч указано причину.

| Мова | Модель | Розмір |
|---|---|---|
| Англійська | Llama 3 8B з [адаптером CMU HIP](https://huggingface.co/YixuanEvenXu/Llama-3-8B-HIP-adapter), описано в [arXiv:2605.19516](https://arxiv.org/abs/2605.19516) | 9 ГБ або 5,5 ГБ у варіанті `int4` |
| Російська, українська | [RAIW Text Rewriter 12B](https://huggingface.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF) | 8,5 ГБ |

## Детектори

У Verba дев’ять детекторів: вісім для англійської та один для російської й української.

| Детектор | Мови | Роль |
|---|---|---|
| [Desklib](https://huggingface.co/desklib/ai-text-detector-v1.01) | Англійська, від 80 слів | Впливає на результат |
| [ModernBERT RAID + MAGE](https://huggingface.co/GeorgeDrayson/modernbert-ai-detection-raid-mage) | Англійська | Впливає на результат |
| [SuperAnnotate](https://huggingface.co/SuperAnnotate/ai-detector) | Англійська | Впливає на результат |
| [RoBERTa від Fakespot](https://huggingface.co/fakespot-ai/roberta-base-ai-text-detection-v1) | Англійська | Впливає на результат |
| [ModernBERT 8K](https://huggingface.co/rasbt/ai-text-detector-modernbert) | Англійська, від 80 слів | Впливає на результат |
| [RADAR](https://huggingface.co/TrustSafeAI/RADAR-Vicuna-7B) | Англійська, від 80 слів | Впливає на результат |
| [XLM-RoBERTa](https://huggingface.co/yaya36095/xlm-roberta-text-detector) | Російська, українська | Впливає на результат |
| [MAGE Longformer](https://huggingface.co/yaful/MAGE) | Англійська | Довідково |
| [Fast-DetectGPT](https://huggingface.co/openai-community/gpt2-medium) на GPT-2 Medium | Англійська | Довідково |

## Обмеження

- Оцінки дають локальні детектори. GPTZero, ZeroGPT та інші сервіси використовують власні моделі й можуть показати інший результат для того самого тексту.
- Низька оцінка не доводить, хто написав текст, а висока не доводить, що його писав ШІ.
- Перевірка змісту знаходить багато змін, але не всі. Прочитайте результат, перш ніж його використовувати.
- Обробка ще вдосконалюється. Деякі тексти отримують позначку **Не готово**, і їх потрібно виправити самостійно.
- Обробка триває хвилини, а не секунди. Довгий текст на ноутбуці з 16 ГБ пам’яті може оброблятися понад десять хвилин.
- Одночасно обробляється один текст, до 100 000 символів.

## Термінал і ШІ-помічники

```bash
.venv/bin/python cli.py                          # діалог у терміналі
.venv/bin/python cli.py -f draft.md -o clean.md  # переписати файл
.venv/bin/python cli.py --check -f draft.md      # лише показати оцінки
.venv/bin/python cli.py --status                 # перевірити моделі та детектори
```

`server.py` це сервер MCP із трьома інструментами: `polish_style`, `check_ai_score` і `check_humanizer_status`. Налаштування для Claude, Cursor, Codex CLI, Gemini CLI, VS Code та інших програм описано в [docs/CLIENTS.md](../CLIENTS.md).

## Конфіденційність

Тексти обробляються на Вашому комп’ютері й нікуди не надсилаються. Історія вікна зберігається в `~/.style-editor/chats.json`. Під час встановлення Verba завантажує моделі з інтернету. Коли вікно відкривається, програма також перевіряє, чи немає на GitHub нової версії, і встановлює її. Щоб вимкнути це, вимкніть **Перевіряти та встановлювати автоматично** в налаштуваннях, у розділі «Оновлення». Подробиці в [SECURITY.md](../../SECURITY.md) (англійською).

## Документи

[Посібник зі встановлення](../../INSTALL.md) · [ШІ-помічники](../CLIENTS.md) · [Інструкції для помічників](../../AI_INSTRUCTIONS.md) · [Безпека та видалення](../../SECURITY.md)

Verba поширюється за [ліцензією MIT](../../LICENSE). Моделі мають власні ліцензії на Hugging Face. Проєкт не пов’язаний з Ollama, Anthropic та авторами детекторів.
