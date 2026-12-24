#!/usr/bin/env python3
"""Render data/stats.json into SVG cards (light and dark) in assets/.

Standard library only. Text uses the system font stack GitHub itself uses, so the
cards look native on every platform.
"""

import datetime as dt
import json
import math
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
STATS_FILE = ROOT / "data" / "stats.json"
ASSETS = ROOT / "assets"

WIDTH = 840
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
ACTIVITY_WEEKS = 12
MAX_LINES_PER_COMMIT = 500  # one huge mechanical commit must not decide the languages

# Honey yellow from the Kromite logo (#D1AC3C), adjusted per theme for contrast.
THEMES = {
    "light": {"fg": "#1f2328", "muted": "#59636e", "faint": "#d1d9e0", "accent": "#94700c"},
    "dark": {"fg": "#f0f6fc", "muted": "#9198a1", "faint": "#3d444d", "accent": "#dbb54a"},
}

# Colours from GitHub Linguist, so languages look the way they do everywhere on GitHub.
LANGUAGE_COLORS = {
    "Rust": "#dea584", "Python": "#3572A5", "C++": "#f34b7d", "C": "#555555", "Java": "#b07219",
    "Kotlin": "#A97BFF", "JavaScript": "#f1e05a", "TypeScript": "#3178c6", "Svelte": "#ff3e00",
    "Vue": "#41b883", "Astro": "#ff5a03", "HTML": "#e34c26", "CSS": "#663399", "SCSS": "#c6538c",
    "C#": "#178600", "Go": "#00ADD8", "Lua": "#000080", "Swift": "#F05138", "Dart": "#00B4AB",
    "Zig": "#ec915c", "Ruby": "#701516", "PHP": "#4F5D95", "Nix": "#7e7eff", "Shell": "#89e051",
    "PowerShell": "#012456", "Batchfile": "#C1F12E", "Objective-C++": "#6866fb",
    "Objective-C": "#438eff", "CMake": "#DA3434", "Dockerfile": "#384d54", "Makefile": "#427819",
    "GLSL": "#5686a5", "HLSL": "#aace60", "ShaderLab": "#222c37",
    "GN": "#5f9ea0",  # not from Linguist: a colour of its own so it is not mistaken for "Other"
}
OTHER_COLOR = "#8b949e"


def parse_time(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def fmt(x):
    """0, 0.04, 0.6, 5.5, 12: precise enough without false precision."""
    if x == 0:
        return "0"
    if x < 0.1:
        return f"{x:.2f}"
    if x < 10:
        return f"{x:.1f}".rstrip("0").rstrip(".")
    return str(round(x))


def plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def month_year(d):
    return d.strftime("%B %Y")


def svg(width, height, title, desc, theme, body, extra_style=""):
    t = THEMES[theme]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="t d">
<title id="t">{escape(title)}</title>
<desc id="d">{escape(desc)}</desc>
<style>
text {{ font-family: {FONT}; fill: {t['fg']}; font-variant-numeric: tabular-nums; }}
.title {{ font-size: 16px; font-weight: 600; }}
.sub {{ font-size: 13px; fill: {t['muted']}; }}
.small {{ font-size: 11px; fill: {t['muted']}; }}
.label {{ font-size: 14px; font-weight: 600; }}
.num {{ font-size: 20px; font-weight: 600; }}
.unit {{ font-size: 13px; fill: {t['muted']}; }}
.name {{ font-size: 14px; }}
.owner {{ fill: {t['muted']}; }}
{extra_style}
</style>
{body}
</svg>
"""


def kromite_card(stats, theme):
    t = THEMES[theme]
    k = stats["kromite"]
    released = parse_time(k["released_at"])
    date = f"{released.day} {released:%b %Y}"
    columns = [
        (0, k["version"], "Latest release", date),
        (330, f"{k['downloads']:,}", "Downloads", f"across {plural(k['releases'], 'release')}"),
        (600, f"{k['stars']:,}", "Stars", "on GitHub"),
    ]
    body = [f'<rect x="0" y="0" width="{WIDTH}" height="3" rx="1.5" fill="{t["accent"]}"/>']
    for x, value, label, detail in columns:
        body += [
            f'<text class="label" x="{x}" y="32">{label}</text>',
            f'<text class="big" x="{x}" y="66">{escape(value)}</text>',
            f'<text class="sub" x="{x}" y="88">{escape(detail)}</text>',
        ]
    desc = (f"Latest release {k['version']}, {date}. {k['downloads']:,} downloads across "
            f"{plural(k['releases'], 'release')}. {plural(k['stars'], 'star')} on GitHub.")
    style = f".big {{ font-size: 30px; font-weight: 600; fill: {t['accent']}; }}"
    return svg(WIDTH, 98, "Kromite in numbers", desc, theme, "\n".join(body), style)


def activity_card(stats, theme):
    t = THEMES[theme]
    now = parse_time(stats["generated_at"])
    joined = parse_time(stats["created_at"])
    start = max(now - dt.timedelta(weeks=ACTIVITY_WEEKS), joined)
    days = max((now - start).total_seconds() / 86400, 1)
    weeks, months = days / 7, days / (365.25 / 12)
    recent = now - dt.timedelta(days=28)

    commits = [parse_time(c["date"]) for c in stats["commits"]]
    prs = [parse_time(p["date"]) for p in stats["pull_requests"]]
    merged = sum(p["merged"] for p in stats["pull_requests"])
    issues = len(stats["issues"])

    def rates(dates):
        window = sum(d >= start for d in dates)
        last4 = sum(d >= recent for d in dates)
        return window / weeks, window / months, last4 / 4

    c_week, c_month, c_recent = rates(commits)
    p_week, p_month, p_recent = rates(prs)

    # Weekly buckets, oldest first, the last one ending now.
    buckets = ACTIVITY_WEEKS
    first = now - dt.timedelta(weeks=buckets)
    counts, pr_weeks = [0] * buckets, [0] * buckets
    for d in commits:
        if d >= first:
            counts[min(int((d - first).days // 7), buckets - 1)] += 1
    for d in prs:
        if d >= first:
            pr_weeks[min(int((d - first).days // 7), buckets - 1)] += 1
    peak = max(counts) or 1

    heading = f"Activity over the last {ACTIVITY_WEEKS} weeks"
    summary = (f"{plural(len(commits), 'commit')}, {plural(len(prs), 'pull request')}"
               f"{f' ({merged} merged)' if prs else ''} and {plural(issues, 'issue')}"
               f" since I joined GitHub in {month_year(joined)}.")

    body = [
        f'<text class="title" x="0" y="20">{escape(heading)}</text>',
        f'<text class="small" x="{WIDTH}" y="20" text-anchor="end">Updated {now.day} {now:%b %Y}</text>',
        f'<text class="sub" x="0" y="42">{escape(summary)}</text>',
    ]

    # Weekly commits: the one animated element.
    top, base = 74, 156
    step = WIDTH / buckets
    bar_w = step * 0.5
    for i in range(buckets):
        x = i * step + (step - bar_w) / 2
        week_start = first + dt.timedelta(weeks=i)
        if week_start + dt.timedelta(weeks=1) <= joined:
            body.append(f'<rect x="{x:.1f}" y="{base - 1}" width="{bar_w:.1f}" height="1" fill="{t["faint"]}" opacity=".5"/>')
            continue
        if counts[i]:
            h = max(4, (base - top) * math.sqrt(counts[i] / peak))
            body.append(
                f'<rect class="bar" style="animation-delay:{i * 14}ms" x="{x:.1f}" y="{base - h:.1f}" '
                f'width="{bar_w:.1f}" height="{h:.1f}" rx="2" fill="{t["accent"]}">'
                f'<title>{plural(counts[i], "commit")}, week of {week_start:%d %b %Y}</title></rect>')
        else:
            body.append(f'<rect x="{x:.1f}" y="{base - 2}" width="{bar_w:.1f}" height="2" rx="1" fill="{t["faint"]}"/>')
        if pr_weeks[i]:
            bar_top = base - (max(4, (base - top) * math.sqrt(counts[i] / peak)) if counts[i] else 2)
            body.append(f'<circle cx="{x + bar_w / 2:.1f}" cy="{bar_top - 8:.1f}" r="3.5" fill="{t["fg"]}">'
                        f'<title>{plural(pr_weeks[i], "pull request")} opened</title></circle>')
    body.append(f'<line x1="0" y1="{base + 0.5}" x2="{WIDTH}" y2="{base + 0.5}" stroke="{t["faint"]}"/>')

    # Month labels under the axis, at the first day of each month.
    month = (first.replace(day=1, hour=0, minute=0, second=0, microsecond=0) + dt.timedelta(days=32)).replace(day=1)
    while month < now:
        x = (month - first).total_seconds() / (7 * 86400) * step
        if x < WIDTH - 24:
            label = month.strftime("%b %Y") if month.month == 1 else month.strftime("%b")
            body.append(f'<text class="small" x="{x:.1f}" y="{base + 17}">{label}</text>')
        month = (month + dt.timedelta(days=32)).replace(day=1)

    # Legend, under the month labels.
    ly = base + 38
    body.append(f'<rect x="0" y="{ly - 8}" width="9" height="9" rx="2" fill="{t["accent"]}"/>')
    body.append(f'<text class="small" x="14" y="{ly}">commits per week</text>')
    body.append(f'<circle cx="126" cy="{ly - 3.5}" r="3.5" fill="{t["fg"]}"/>')
    body.append(f'<text class="small" x="135" y="{ly}">pull request opened</text>')

    def row(y, label, week, month, recent_rate):
        return [
            f'<text class="label" x="0" y="{y}">{label}</text>',
            f'<text x="150" y="{y}"><tspan class="num">{fmt(week)}</tspan><tspan class="unit" dx="6">per week</tspan></text>',
            f'<text x="330" y="{y}"><tspan class="num">{fmt(month)}</tspan><tspan class="unit" dx="6">per month</tspan></text>',
            f'<text x="510" y="{y}"><tspan class="num">{fmt(recent_rate)}</tspan><tspan class="unit" dx="6">per week over the last 4 weeks</tspan></text>',
        ]

    body += row(base + 80, "Commits", c_week, c_month, c_recent)
    body += row(base + 114, "Pull requests", p_week, p_month, p_recent)
    height = base + 124

    desc = (f"{summary} Over the last {ACTIVITY_WEEKS} weeks: {fmt(c_week)} commits per week, {fmt(c_month)} per month; "
            f"{fmt(p_week)} pull requests per week, {fmt(p_month)} per month. Last 4 weeks: "
            f"{fmt(c_recent)} commits and {fmt(p_recent)} pull requests per week.")
    style = """
.bar { transform-box: fill-box; transform-origin: 50% 100%; animation: grow .7s cubic-bezier(.2,.8,.2,1) both; }
@keyframes grow { from { transform: scaleY(0); } }
@media (prefers-reduced-motion: reduce) { .bar { animation: none; } }"""
    return svg(WIDTH, height, "GitHub activity", desc, theme, "\n".join(body), style)


def contributions_card(stats, theme):
    t = THEMES[theme]
    login = stats["login"]

    per_repo = {}
    for kind, items in (("commit", stats["commits"]), ("pull request", stats["pull_requests"]),
                        ("issue", stats["issues"])):
        for item in items:
            per_repo.setdefault(item["repo"], Counter())[kind] += 1
    # Most contributions first; on a tie, pull requests and commits weigh more than issues.
    top = sorted(per_repo.items(), key=lambda kv: (-sum(kv[1].values()), -kv[1]["pull request"],
                                                   -kv[1]["commit"], kv[0].lower()))[:5]
    best = sum(top[0][1].values()) if top else 1

    languages = Counter()
    for c in stats["commits"]:
        total = sum(c["languages"].values())
        scale = min(1, MAX_LINES_PER_COMMIT / total) if total else 0
        for lang, lines in c["languages"].items():
            languages[lang] += lines * scale
    lang_total = sum(languages.values())
    shown = languages.most_common(6)
    rest = lang_total - sum(v for _, v in shown)
    if rest / (lang_total or 1) >= 0.005:
        shown.append(("Other", rest))

    left_w, right_x = 450, 510
    right_w = WIDTH - right_x
    body = [
        f'<text class="title" x="0" y="20">Top repositories</text>',
        f'<text class="sub" x="0" y="42">Where my commits, pull requests and issues went</text>',
        f'<text class="title" x="{right_x}" y="20">Languages</text>',
        f'<text class="sub" x="{right_x}" y="42">Lines I added, by language</text>',
    ]

    y = 74
    for repo, kinds in top:
        owner, name = repo.split("/", 1)
        owner_part = "" if owner.lower() == login.lower() else f'<tspan class="owner">{escape(owner)}/</tspan>'
        parts = ", ".join(plural(kinds[k], k) for k in ("commit", "pull request", "issue") if kinds[k])
        width = max(6, left_w * sum(kinds.values()) / best)
        body += [
            f'<text class="name" x="0" y="{y}">{owner_part}{escape(name)}</text>',
            f'<text class="unit" x="{left_w}" y="{y}" text-anchor="end">{escape(parts)}</text>',
            f'<rect x="0" y="{y + 8}" width="{left_w}" height="4" rx="2" fill="{t["faint"]}" opacity=".6"/>',
            f'<rect x="0" y="{y + 8}" width="{width:.1f}" height="4" rx="2" fill="{t["accent"]}"/>',
        ]
        y += 38
    left_bottom = y

    if lang_total:
        x = right_x
        body.append(f'<clipPath id="langs"><rect x="{right_x}" y="66" width="{right_w}" height="8" rx="4"/></clipPath>')
        segments = []
        for lang, value in shown:
            w = right_w * value / lang_total
            color = LANGUAGE_COLORS.get(lang, OTHER_COLOR)
            segments.append(f'<rect x="{x:.1f}" y="66" width="{w + 0.5:.1f}" height="8" fill="{color}"/>')
            x += w
        body.append(f'<g clip-path="url(#langs)">{"".join(segments)}</g>')
        col_w = right_w / 2
        for i, (lang, value) in enumerate(shown):
            cx = right_x + (i % 2) * col_w
            cy = 102 + (i // 2) * 26
            color = LANGUAGE_COLORS.get(lang, OTHER_COLOR)
            body += [
                f'<circle cx="{cx + 5}" cy="{cy - 4.5}" r="5" fill="{color}" stroke="{t["faint"]}" stroke-width="1"/>',
                f'<text class="name" x="{cx + 16}" y="{cy}">{escape(lang)}</text>',
                f'<text class="unit" x="{cx + col_w - 18}" y="{cy}" text-anchor="end">{100 * value / lang_total:.1f}%</text>',
            ]
        right_bottom = 102 + ((len(shown) + 1) // 2) * 26
    else:
        body.append(f'<text class="unit" x="{right_x}" y="74">No code in public commits yet.</text>')
        right_bottom = 84

    height = max(left_bottom, right_bottom) - 4
    desc = ("Top repositories: " + "; ".join(
        f"{repo} ({', '.join(plural(k[c], c) for c in ('commit', 'pull request', 'issue') if k[c])})"
        for repo, k in top) + ". Languages: " + ", ".join(
        f"{lang} {100 * v / lang_total:.1f}%" for lang, v in shown) + ".") if lang_total else "No public activity yet."
    return svg(WIDTH, height, "Top repositories and languages", desc, theme, "\n".join(body))


def main():
    stats = json.loads(STATS_FILE.read_text())
    ASSETS.mkdir(exist_ok=True)
    for theme in THEMES:
        if stats.get("kromite"):
            (ASSETS / f"kromite-{theme}.svg").write_text(kromite_card(stats, theme))
        (ASSETS / f"activity-{theme}.svg").write_text(activity_card(stats, theme))
        (ASSETS / f"contributions-{theme}.svg").write_text(contributions_card(stats, theme))
    print("cards written to", ASSETS.relative_to(ROOT))


if __name__ == "__main__":
    main()
