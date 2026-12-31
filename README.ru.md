<p align="center">
<picture>
<source media="(prefers-color-scheme: dark)" srcset="assets/verba-logo-dark.svg">
<img src="assets/verba-logo.svg" alt="Логотип Verba" width="72" height="72">
</picture>
</p>

<h1 align="center">Verba</h1>

<p align="center"><b>Локальный хьюманайзер (humanizer) текстов ИИ на русском, украинском и английском</b></p>

<p align="center">Verba переписывает текст, созданный ИИ, чтобы он больше походил на написанный человеком, и проверяет результат детекторами ИИ. Всё работает на Вашем компьютере: бесплатно, без аккаунта и подписки.</p>

<p align="center"><a href="README.md">English</a> · <b>Русский</b> · <a href="docs/i18n/uk.md">Українська</a></p>

<p align="center">
<a href="https://github.com/rettargatted/style-editor/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/rettargatted/style-editor/test.yml?branch=main&style=flat-square&label=tests&labelColor=171716" alt="Состояние тестов"></a>
<img src="https://img.shields.io/badge/macOS_·_Windows_·_Linux-171716?style=flat-square" alt="Работает на macOS, Windows и Linux">
<a href="LICENSE"><img src="https://img.shields.io/badge/licence-MIT-171716?style=flat-square" alt="Лицензия MIT"></a>
</p>

<p>
<picture>
<source media="(prefers-color-scheme: dark)" srcset="assets/window-ru-dark.png">
<img src="assets/window-ru-light.png" alt="Хьюманайзер в окне Verba: слева список текстов, в центре переписанный текст, справа оценки детекторов" width="100%">
</picture>
</p>

<p align="center"><sub>Пример окна. Текст и оценки условные.</sub></p>

## Что такое хьюманайзер

Текст, написанный ИИ, легко узнать: готовые обороты вроде «играет важную роль» и «в современном мире», предложения одной длины, перечисления по три. Хьюманайзер переписывает такой черновик проще и разнообразнее, сохраняя смысл.

## Что умеет Verba

- **Переписывает черновик.** Подходят эссе, письма, короткие сообщения и списки. Языковая модель работает на Вашем компьютере через [Ollama](https://ollama.com/download).
- **Бережёт факты.** Ссылки, код, цитаты и таблицы остаются без изменений. Числа, имена и отрицания сверяются с исходным текстом, и Verba предупреждает, если смысл мог измениться.
- **Проверяет на ИИ.** Видны оценки всех детекторов и предложения, которые всё ещё похожи на ИИ. Текст можно проверить и без переписывания.
- **Содержит локальный чат с ИИ.** В нём работает модель без цензуры, а любой ответ можно отправить в хьюманайзер одной кнопкой.
- **Работает с Вашим ИИ-помощником.** Claude, Cursor, Codex CLI, Gemini CLI и другие помощники с поддержкой MCP могут обрабатывать свои черновики через Verba.

## Установка

Нужны Python 3.11 или новее, запущенная программа [Ollama](https://ollama.com/download), Git, 16 ГБ памяти для обычной модели и около 30 ГБ свободного места на диске. Для компьютеров с меньшей памятью есть уменьшенная модель `int4`.

**macOS и Linux**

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

**Запуск окна.** Оно открывается по адресу `http://127.0.0.1:7860`.

```bash
.venv/bin/python ui.py --open
```

```powershell
.venv\Scripts\python.exe ui.py --open
```

| Параметр установщика | macOS, Linux | Windows |
|---|---|---|
| Уменьшенная английская модель | `--quant int4` | `-Quant int4` |
| Без русского и украинского, экономит 8,5 ГБ | `--skip-ru-uk` | `-SkipRuUk` |
| Добавить модель для чата, около 9 ГБ | `--with-chat` | `-WithChat` |

<details>
<summary><b>Поручить установку ИИ-помощнику</b></summary>

Отправьте это сообщение помощнику, который может выполнять команды на Вашем компьютере, например Claude Code, Cursor, Codex CLI или Gemini CLI:

```text
Установи мне style-editor: https://github.com/rettargatted/style-editor
Прочитай https://raw.githubusercontent.com/rettargatted/style-editor/main/INSTALL.md и выполни все шаги.
Спроси меня, прежде чем менять общие файлы настроек, и скажи, если не хватает Python 3.11+, Ollama или места на диске.
```

</details>

## Как работает хьюманайзер

<p>
<picture>
<source media="(prefers-color-scheme: dark)" srcset="assets/pipeline-ru-dark.png">
<img src="assets/pipeline-ru-light.png" alt="Пять шагов. Черновик: Вы вставляете текст. Защита: ссылки, код и цитаты убираются в сторону. Правка: локальная модель переписывает текст. Сверка: числа и имена должны совпасть. Проверка: результат читают детекторы ИИ." width="100%">
</picture>
</p>

Если проверка не пройдена, Verba пробует снова и оставляет лучший вариант. Если и он не проходит, результат помечается **Не готово**, а рядом указана причина.

| Язык | Модель | Размер |
|---|---|---|
| Английский | Llama 3 8B с [адаптером CMU HIP](https://huggingface.co/YixuanEvenXu/Llama-3-8B-HIP-adapter), описан в [arXiv:2605.19516](https://arxiv.org/abs/2605.19516) | 9 ГБ или 5,5 ГБ в варианте `int4` |
| Русский, украинский | [RAIW Text Rewriter 12B](https://huggingface.co/mradermacher/raiw-text-rewriter-12b-i1-GGUF) | 8,5 ГБ |

## Детекторы

В Verba девять детекторов: восемь для английского и один для русского и украинского.

| Детектор | Языки | Роль |
|---|---|---|
| [Desklib](https://huggingface.co/desklib/ai-text-detector-v1.01) | Английский, от 80 слов | Влияет на результат |
| [ModernBERT RAID + MAGE](https://huggingface.co/GeorgeDrayson/modernbert-ai-detection-raid-mage) | Английский | Влияет на результат |
| [SuperAnnotate](https://huggingface.co/SuperAnnotate/ai-detector) | Английский | Влияет на результат |
| [RoBERTa от Fakespot](https://huggingface.co/fakespot-ai/roberta-base-ai-text-detection-v1) | Английский | Влияет на результат |
| [ModernBERT 8K](https://huggingface.co/rasbt/ai-text-detector-modernbert) | Английский, от 80 слов | Влияет на результат |
| [RADAR](https://huggingface.co/TrustSafeAI/RADAR-Vicuna-7B) | Английский, от 80 слов | Влияет на результат |
| [XLM-RoBERTa](https://huggingface.co/yaya36095/xlm-roberta-text-detector) | Русский, украинский | Влияет на результат |
| [MAGE Longformer](https://huggingface.co/yaful/MAGE) | Английский | Справочно |
| [Fast-DetectGPT](https://huggingface.co/openai-community/gpt2-medium) на GPT-2 Medium | Английский | Справочно |

## Ограничения

- Оценки дают локальные детекторы. GPTZero, ZeroGPT и другие сервисы используют свои модели и могут показать другой результат для того же текста.
- Низкая оценка не доказывает, кто написал текст, а высокая не доказывает, что его писал ИИ.
- Проверка смысла находит многие изменения, но не все. Прочитайте результат, прежде чем его использовать.
- Обработка ещё дорабатывается. Некоторые тексты получают отметку **Не готово**, и их нужно поправить самостоятельно.
- Обработка занимает минуты, а не секунды. Длинный текст на ноутбуке с 16 ГБ памяти может обрабатываться больше десяти минут.
- Одновременно обрабатывается один текст, до 100 000 символов.

## Терминал и ИИ-помощники

```bash
.venv/bin/python cli.py                          # диалог в терминале
.venv/bin/python cli.py -f draft.md -o clean.md  # переписать файл
.venv/bin/python cli.py --check -f draft.md      # только показать оценки
.venv/bin/python cli.py --status                 # проверить модели и детекторы
```

`server.py` это сервер MCP с тремя инструментами: `polish_style`, `check_ai_score` и `check_humanizer_status`. Настройки для Claude, Cursor, Codex CLI, Gemini CLI, VS Code и других программ описаны в [docs/CLIENTS.md](docs/CLIENTS.md).

## Конфиденциальность

Тексты обрабатываются на Вашем компьютере и никуда не отправляются. История окна хранится в `~/.style-editor/chats.json`. При установке Verba скачивает модели из интернета. При открытии окна программа также проверяет, нет ли на GitHub новой версии, и устанавливает её. Чтобы отключить это, выключите **Проверять и устанавливать автоматически** в настройках, в разделе «Обновления». Подробности в [SECURITY.md](SECURITY.md) (на английском).

## Документы

[Руководство по установке](INSTALL.md) · [ИИ-помощники](docs/CLIENTS.md) · [Инструкции для помощников](AI_INSTRUCTIONS.md) · [Безопасность и удаление](SECURITY.md)

Verba распространяется по [лицензии MIT](LICENSE). У моделей свои лицензии на Hugging Face. Проект не связан с Ollama, Anthropic и авторами детекторов.
