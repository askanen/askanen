#!/usr/bin/env python3
import datetime as dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
ASSETS = ROOT / "assets"

SEASONS = [
    {"start": (1, 1), "end": (1, 7), "emoji": "🎆", "text": "Happy New Year {year}!", "logo": "christmas"},
    {"start": (10, 24), "end": (10, 31), "emoji": "🎃", "text": "Happy Halloween!", "logo": "halloween"},
    {"start": (12, 1), "end": (12, 31), "emoji": "🎄", "text": "Merry Christmas and happy holidays!", "logo": "christmas"},
]
EMOJIS = "|".join(s["emoji"] for s in SEASONS)
GREETING = re.compile(rf"^({EMOJIS}) \*\*[^\n]*\*\* \1\n\n", re.M)
TITLE = re.compile(r"\A## [^\n]*\n\n")
LOGO = re.compile(r'<img src="assets/kromite(?:-(?:christmas|halloween))?\.png" width="\d+"')


def apply_season(text, day):
    season = next((s for s in SEASONS if s["start"] <= (day.month, day.day) <= s["end"]), None)
    text = GREETING.sub("", text)
    title = TITLE.match(text)
    if not title or len(LOGO.findall(text)) != 1:
        sys.exit("README.md: title or Kromite logo not found")
    logo, width = "kromite.png", 112
    if season:
        greeting = season["text"].format(year=day.year)
        text = f"{title.group()}{season['emoji']} **{greeting}** {season['emoji']}\n\n{text[title.end():]}"
        seasonal = f"kromite-{season['logo']}.png"
        if (ASSETS / seasonal).exists():
            logo, width = seasonal, 140
    return LOGO.sub(f'<img src="assets/{logo}" width="{width}"', text)


def main():
    day = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.datetime.now(dt.timezone.utc).date()
    before = README.read_text(encoding="utf-8")
    after = apply_season(before, day)
    if after != before:
        README.write_text(after, encoding="utf-8")
    print("season:", "updated" if after != before else "unchanged")


if __name__ == "__main__":
    main()
