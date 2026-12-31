#!/usr/bin/env python3
"""Create the images used on the Verba GitHub page.

Writes the two SVG logos, the six "how it works" diagrams and the social preview
into assets/. Only the Python standard library and an installed Chrome or Chromium
are needed. Window screenshots are taken from the running program, not drawn here.

    python3 assets/src/render_assets.py
"""

from __future__ import annotations

import html
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ASSETS_DIR = ROOT / "assets"
CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "chromium",
    "chromium-browser",
)

# The same colours as the window (ui.py).
THEMES = {
    "light": {"bg": "#ffffff", "surface": "#f7f7f6", "line": "#e7e7e5", "ink": "#171716",
              "muted": "#696966", "faint": "#d3d3d0"},
    "dark": {"bg": "#141414", "surface": "#1a1a1a", "line": "#2b2b2b", "ink": "#f1f1ef",
             "muted": "#9c9c98", "faint": "#454543"},
}
FONT = '-apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, "Helvetica Neue", Arial, sans-serif'

LOGO_PATH = (
    "M31 39.5c0-3.2 2.6-5.5 5.8-5.5h8.2c2.5 0 4.8 1.6 5.6 4l13.4 39.6L77.4 38c.8-2.4 3.1-4 5.6-4h8.2"
    "c3.2 0 5.8 2.3 5.8 5.5 0 .9-.2 1.8-.5 2.7l-24.2 54.4c-1.1 2.5-3.6 4.1-6.3 4.1h-4c-2.7 0-5.2-1.6"
    "-6.3-4.1L31.5 42.2c-.3-.9-.5-1.8-.5-2.7Z"
)

STEPS = {
    "en": [("Draft", "You paste a text"), ("Protect", "Links, code and quotes are set aside"),
           ("Rewrite", "A local model edits the prose"), ("Compare", "Numbers and names must match"),
           ("Check", "AI detectors read the result")],
    "ru": [("Черновик", "Вы вставляете текст"), ("Защита", "Ссылки, код и цитаты убираются в сторону"),
           ("Правка", "Локальная модель переписывает текст"), ("Сверка", "Числа и имена должны совпасть"),
           ("Проверка", "Результат читают детекторы ИИ")],
    "uk": [("Чернетка", "Ви вставляєте текст"), ("Захист", "Посилання, код і цитати відкладаються"),
           ("Редагування", "Локальна модель переписує текст"), ("Звірка", "Числа й імена мають збігтися"),
           ("Перевірка", "Результат читають детектори ШІ")],
}


def find_chrome() -> str:
    for candidate in CHROME_CANDIDATES:
        path = shutil.which(candidate)
        if path:
            return path
    raise RuntimeError("Google Chrome or Chromium was not found.")


def logo_svg(theme: str) -> str:
    c = THEMES[theme]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" role="img" aria-label="Verba">'
        f'<rect width="128" height="128" rx="30" fill="{c["ink"]}"/>'
        f'<path fill="{c["bg"]}" d="{LOGO_PATH}"/></svg>\n'
    )


def _bars(rows: list[list[tuple[int, str]]]) -> str:
    """Draw a small paragraph: every row is a list of (width, colour) words."""
    out = []
    for i, row in enumerate(rows):
        x = 0
        for width, colour in row:
            out.append(f'<rect x="{x}" y="{i * 26}" width="{width}" height="10" rx="5" fill="{colour}"/>')
            x += width + 10
    return "".join(out)


def step_art(index: int, c: dict[str, str]) -> str:
    g, k = c["faint"], c["ink"]
    draft = [(88, g), (50, g), (62, g)], [(60, g), (92, g), (48, g)], [(76, g), (66, g), (58, g)], [(94, g), (56, g)]
    kept = [(88, g), (50, k), (62, g)], [(60, g), (92, g), (48, g)], [(76, k), (66, g), (58, g)], [(94, g), (56, g)]
    edited = [(46, g), (50, k), (98, g)], [(126, g), (34, g)], [(64, g), (76, k), (44, g)], [(70, g), (112, g)]
    if index == 0:
        body = _bars([list(r) for r in draft])
    elif index == 1:
        body = _bars([list(r) for r in kept])
    elif index == 2:
        body = _bars([list(r) for r in edited])
    elif index == 3:
        # The protected words before and after, joined pair by pair.
        body = "".join(
            f'<rect x="0" y="{y}" width="{w}" height="10" rx="5" fill="{k}"/>'
            f'<path d="M{w + 14} {y + 5}H{206 - w}" stroke="{g}" stroke-width="2"/>'
            f'<rect x="{220 - w}" y="{y}" width="{w}" height="10" rx="5" fill="{k}"/>'
            for y, w in ((13, 50), (65, 76))
        )
    else:
        body = "".join(
            f'<circle cx="{11 + (i % 3) * 44}" cy="{11 + (i // 3) * 33}" r="9" fill="none" '
            f'stroke="{k}" stroke-width="3"/>' for i in range(9)
        )
    return f'<svg width="220" height="88" viewBox="0 0 220 88">{body}</svg>'


def pipeline_html(lang: str, theme: str) -> str:
    c = THEMES[theme]
    cells = "".join(
        f"<li>{step_art(i, c)}<h2>{html.escape(title)}</h2><p>{html.escape(text)}</p></li>"
        for i, (title, text) in enumerate(STEPS[lang])
    )
    return f"""<!doctype html><html lang="{lang}"><meta charset="utf-8"><style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ width: 1600px; height: 340px; font-family: {FONT}; -webkit-font-smoothing: antialiased; }}
ol {{ display: grid; grid-template-columns: repeat(5, 1fr); height: 340px; list-style: none;
  background: {c['bg']}; border: 2px solid {c['line']}; border-radius: 28px; overflow: hidden; }}
li {{ padding: 48px 32px 0; }}
li + li {{ border-left: 2px solid {c['line']}; }}
svg {{ display: block; margin-bottom: 40px; }}
h2 {{ font-size: 32px; line-height: 40px; font-weight: 600; letter-spacing: -.01em; color: {c['ink']}; }}
p {{ margin-top: 8px; font-size: 25px; line-height: 33px; color: {c['muted']}; }}
</style><ol>{cells}</ol></html>"""


def social_html() -> str:
    c = THEMES["light"]
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{ width: 1280px; height: 640px; padding: 96px; background: {c['bg']}; color: {c['ink']};
  font-family: {FONT}; -webkit-font-smoothing: antialiased; display: flex; flex-direction: column; }}
.top {{ display: flex; align-items: center; gap: 28px; font-size: 64px; font-weight: 600; letter-spacing: -.02em; }}
.top svg {{ width: 88px; height: 88px; }}
h1 {{ margin-top: auto; max-width: 980px; font-size: 60px; line-height: 70px; font-weight: 600; letter-spacing: -.025em; }}
p {{ margin-top: 28px; font-size: 30px; line-height: 40px; color: {c['muted']}; }}
</style><div class="top">{logo_svg('light')}Verba</div>
<h1>Local AI text humanizer for English, Russian and Ukrainian</h1>
<p>Rewrites AI drafts and checks them with AI detectors on your computer</p></html>"""


def render(chrome: str, page: str, out_path: Path, width: int, height: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "page.html"
        source.write_text(page, encoding="utf-8")
        result = subprocess.run(
            [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
             f"--user-data-dir={tmp}/profile", "--default-background-color=00000000",
             "--force-device-scale-factor=1", f"--window-size={width},{height}",
             f"--screenshot={out_path}", source.as_uri()],
            capture_output=True, text=True, check=False, timeout=90,
        )
    if result.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f"Chrome failed ({result.returncode}): {result.stderr.strip()[-400:]}")
    print(f"{out_path.name}: {width}x{height}, {out_path.stat().st_size // 1024} KB")


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    (ASSETS_DIR / "verba-logo.svg").write_text(logo_svg("light"), encoding="utf-8")
    (ASSETS_DIR / "verba-logo-dark.svg").write_text(logo_svg("dark"), encoding="utf-8")
    chrome = find_chrome()
    for lang in STEPS:
        for theme in THEMES:
            render(chrome, pipeline_html(lang, theme), ASSETS_DIR / f"pipeline-{lang}-{theme}.png", 1600, 340)
    render(chrome, social_html(), ASSETS_DIR / "social-preview.png", 1280, 640)


if __name__ == "__main__":
    main()
