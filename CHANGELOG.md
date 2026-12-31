# Changelog

## 2.2.0

**Window**

- New black and white design with light and dark themes and motion.
- Clearer texts in English, Russian and Ukrainian.
- The result shows warnings about meaning and the reasons when a text is not ready.

**Rewriting**

- Links, code, quotes, tables, lists and paragraph breaks are kept more reliably.
- Numbers, currencies, dates, names and negations are compared with the original sentence by sentence.
- English rewriting stops when its time runs out or when new attempts no longer help, and marks the text as not ready if it did not pass.
- A text is not marked as ready when a required detector is missing.

**Safety**

- Settings and history have backups, and a damaged file is set aside instead of being overwritten.
- Updates are checked before they are installed, are rolled back on failure and do not replace files you changed.
- The window rejects requests from other sites.

**Known limits**

- The meaning check does not find every distortion. Read the result before you use it.
- Rewriting is still being improved, and some texts end as not ready.
- GPTZero, ZeroGPT and other services may give a different score for the same text.
