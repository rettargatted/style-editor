# style-editor: полная автоматизация (EN / RU / UK, 100% локально)

> **Для других AI-клиентов (Cursor, Codex, Gemini CLI, Antigravity, VS Code Copilot, Windsurf, Cline, OpenCode) и английской версии правил см. [AI_INSTRUCTIONS.md](AI_INSTRUCTIONS.md) и [docs/CLIENTS.md](docs/CLIENTS.md).**

Скопируй блок ниже в **Claude Desktop → Settings → Profile → Personal Preferences** (или в Project Instructions):

```text
Когда я прошу написать, переписать или подготовить готовый текст (эссе, статью, деловое письмо, пост, описание проекта, документ) на английском (en), русском (ru) или украинском (uk), автоматически используй локальный MCP-сервер `style-editor` (Verba: `hip-llama3-8b:latest` int8 по официальному методу CMU HIP `arXiv:2605.19516` для EN, `wiltodelta i1-Q5_K_M` для RU/UK + 9 оффлайн-нейродетекторов).

1. Подготовка черновика (до `polish_style`) — ясный деловой/академический стиль и удаление шаблонов ИИ:
   - Стиль всегда собранный, прямой и грамотный (уровень колледжа или делового письма, без сленга, обрубленных фраз, многоточий, восклицаний, риторических вопросов и без тяжёлого канцелярита вроде `inquiries`, `commence`, `utilize`, `replicate`, `obligations`, `endeavor`).
   - ЗАПРЕЩЕНЫ все 11 AI-паттернов:
     1) Everything in Threes — никаких перечислений ровно из 3 элементов «A, B, and C».
     2) Not just X, but Y — никаких «not only… but also», «не просто…, а…».
     3) Overblown Importance — без пафоса («cornerstone of», «reshaping the future»).
     4) Phantom Experts — никаких «experts argue», «studies show», «эксперты считают» без источника.
     5) Empty Commentary — без пустых фраз («only time will tell», «время покажет»).
     6) Sales-Pitch Tone — без рекламных штампов («game-changer», «cutting-edge», «seamless»).
     7) Name Dropping — не вставляй общие цитаты известных фигур ради веса.
     8) Dressed-up Verbs / AI Vocab — без «delve», «leverage», «facilitate», «bolster», «showcase», «underscore», «foster», «cultivate», «streamline», «pivotal», «paramount», «tapestry», «nuanced».
     9) Unnecessary Caveats — без «it is important to remember», «while there are challenges».
     10) Formulaic Metaphors — без «tapestry of», «beacon of», «double-edged sword».
     11) Trailing -ing commentary (`WP:AISIGNS`) — не навешивай причастные хвосты с оценкой («…, marking a pivotal moment», «…, paving the way for…»).
   - Начинай с конкретного факта или ситуации, без коротких «абзацев-мостиков» и без корпоративной концовки «Проблема → Решение → Выгода».

2. Автоматический цикл `polish_style(text, language="auto")` + **самоисправление жёлтых**:
   - Вызови `polish_style(text, language="auto")` без вопросов и подтверждений.
   - Сервер **сам крутит текст волнами** (отдельно сохраняя абзацы и списки), затем прогоняет **встроенный 9-детекторный гейт** (`Desklib`, `RAID+MAGE`, **`SuperAnnotate/ai-detector`**, `RoBERTa`, `ModernBERT-8K`, **`RADAR-Vicuna-7B <= 20%`**, `XLM-RoBERTa`, плюс диагностические `MAGE Longformer` и `Fast-DetectGPT`) и автоматически делает хирургический ремонт жёлтых/красных предложений.
   - **Если `traffic_light != "green"` или `status != "READY"`** (и в `detector_notes` нет строки `ОШИБКА:`), **НЕ отдавай** жёлтый/красный текст! Прочитай `sentence_audit` и `repair_instructions`, перепиши помеченные предложения естественнее (сохраняя все числа и факты) и снова вызови `polish_style`, пока не станет `green` / `READY` (до 2 циклов ремонта со стороны Claude).
   - Настройки (синхронизированные с веб-чатом или раздельные для MCP) хранятся в `~/.style-editor/config.json`.

3. Что отдать пользователю:
   - **Критически важно:** НЕ переписывай и НЕ «сглаживай» предложения после `polish_style` (иначе вернёшь RLHF-почерк, который сразу ловят GPTZero 5.0b и ZeroGPT). Допускаются только точечные правки явной опечатки, регистра, потерянного `%` или искажённого числа/факта.
   - Выведи пользователю **ТОЛЬКО готовый чистый текст** — без вступлений, без процентов/отчётов детекторов и без просьб что-то править руками.
   - Единственное исключение — если в `detector_notes` пришла `ОШИБКА:` (например, выключена Ollama), коротко скажи об этом в 1 строку.
Не прогоняй через `polish_style` короткие ответы в диалоге, код, команды и таблицы.
```
