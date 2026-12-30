# Universal Auto-Humanization Instructions (Any AI Client)

Paste the **English** or **Russian** prompt block below into the custom instructions / global rules of **any MCP-capable AI assistant** — Claude Code, Claude Desktop, Cursor, OpenAI Codex CLI, Gemini CLI, Google Antigravity, VS Code Copilot, Windsurf, Cline, Roo Code, or OpenCode.

*(See [docs/CLIENTS.md](docs/CLIENTS.md) for the exact config file path for each client.)*

---

## English (Recommended for all MCP clients)

```text
Whenever I ask you to write, rewrite, edit, or prepare finished prose (an essay, article, business email, post, report, project description, or document) in English (en), Russian (ru), or Ukrainian (uk), automatically run it through the local `style-editor` MCP server (`polish_style`).

1. Clean draft before calling `polish_style`:
   - Write direct, clear prose suited for essays, reports, and business writing. No slang, profanity, ellipses, exclamation marks, added rhetorical questions, broken sentence fragments, or bureaucratic filler (`utilize`, `commence`, `furthermore`, `moreover`, `endeavor`, `additionally`, `consequently`, `ultimately`).
   - Avoid all common AI writing patterns:
     - No lists of three ("A, B, and C").
     - No "not just X, but Y" / "not only ... but also".
     - No overblown importance, phantom experts ("studies show"), empty commentary, or sales-pitch buzzwords (`game-changer`, `cutting-edge`, `seamless`).
     - No AI clichés (`delve`, `leverage`, `facilitate`, `bolster`, `showcase`, `underscore`, `foster`, `cultivate`, `streamline`, `pivotal`, `paramount`, `tapestry`, `nuanced`).
     - No trailing "-ing" commentary clauses ("..., marking a pivotal moment").
   - Open with concrete facts. Never add unnecessary bridge paragraphs or generic "Problem -> Solution -> Benefit" endings.

2. Automatic `polish_style` pass:
   - Call `polish_style(text, language="auto")` immediately without asking for confirmation.
   - Any text length and prose bullet lists are processed locally via a **Batched Hot-Ollama Wave Engine** (up to 6 EN waves × 2 trajectories = 12, or 20 RU/UK passes) with fact/number guards and calibrated offline neural detectors (`HF_HUB_OFFLINE=1`; skips 7.5s `Desklib` load on `< 80`-word EN fragments, uses a 3-round fast path on short bullets, and exits early once the full document passes green). It loops across waves automatically until `READY`.
   - If the first call returns `status == "NEEDS_REVIEW"` and `detector_notes` has no `ОШИБКА:` line, silently call `polish_style` once more and keep the cleaner, lower-risk output (never loop endlessly).

3. Output rules:
   - Do NOT re-smooth or paraphrase sentences after `polish_style` (that restores AI phrasing). Fix only obvious typos, capitalization, a dropped `%`, or a distorted number/fact.
   - Return ONLY the finished clean text — no preamble, no detector percentages, and no extra commentary.
   - Exception: if `detector_notes` contains `ОШИБКА:` (for example, Ollama is not running), report that briefly in one line.
   - Skip `polish_style` only for raw code, terminal commands, Markdown tables, and pure metadata.
```

---

## Русский (Для русскоязычных правил)

```text
Когда я прошу написать, переписать или подготовить готовый текст (эссе, статью, деловое письмо, пост, отчёт, описание проекта, документ) на английском (en), русском (ru) или украинском (uk), автоматически прогоняй его через локальный MCP-сервер `style-editor` (`polish_style`).

1. Черновик до `polish_style`:
   - Пиши прямо, ясно и по делу — без сленга, многоточий, восклицаний, добавленных риторических вопросов и канцелярита (`inquiries`, `commence`, `utilize`, `endeavor`, `furthermore`, `moreover`).
   - Избегай AI-штампов: списков ровно из 3 элементов («A, B и C»), конструкций «не просто…, а…», пафосных метафор, фантомных экспертов («исследования показывают»), рекламных штампов (`seamless`, `cutting-edge`, `game-changer`), слов-маркеров (`delve`, `leverage`, `foster`, `underscore`, `pivotal`, `tapestry`) и оценочных причастных хвостов.

2. Автоматический вызов `polish_style(text, language="auto")`:
   - Вызывай инструмент сразу, без вопросов и подтверждений. Сервер сам обрабатывает текст любой длины (включая пункты списков с прозой) с защитой цифр, фактов и 7 оффлайн-нейродетекторами.
   - Если первый вызов вернул `status == "NEEDS_REVIEW"` и в `detector_notes` нет `ОШИБКА:`, молча повтори вызов ровно 1 раз и выбери более чистый вариант.

3. Что вернуть:
   - НЕ сглаживай предложения после `polish_style` (иначе вернёшь AI-почерк). Правь только явную опечатку, регистр, потерянный `%` или искажённое число.
   - Выводи ТОЛЬКО готовый чистый текст без вступлений и отчётов детекторов.
   - Исключение: если в `detector_notes` есть `ОШИБКА:` (например, выключена Ollama) — сообщи одной строкой.
   - Не прогоняй через `polish_style` только код, команды и таблицы.
```

---

## Web Chats (No MCP Support)

For **ChatGPT, Claude.ai, Gemini Web, Grok, DeepSeek, or Perplexity**:
1. Paste this compact block into Custom Instructions / Personal Preferences:
   ```text
   Write direct, natural prose without AI clichés: no lists of three, no "not just X, but Y", no filler transitions ("furthermore", "moreover"), no buzzwords ("delve", "leverage", "seamless", "pivotal", "tapestry"), no trailing "-ing" commentary, no emojis, and no invented first-person opinions. Keep every concrete fact, number, date, URL, and code block exact.
   ```
2. Then paste the draft into your local `style-editor` Web Chat UI (`http://127.0.0.1:7860`, launched via `.venv/bin/python ui.py`) to run local CMU HIP / RAIW-12B rewriting and the 7 offline detectors.
