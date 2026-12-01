"""Regenerate the live parts of the GitHub profile README.

Reads ``challenge.json`` and public GitHub data, writes themed SVG cards to
``assets/generated/`` and rewrites the README sections that sit between
``<!-- NAME:START -->`` and ``<!-- NAME:END -->`` markers.

Standard library only, so the workflow needs no dependency install. Every
output is deterministic for a given day and data set, so the scheduled job
only commits when something actually changed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
API_URL = "https://api.github.com"
DEFAULT_LOGIN = "usrchoabderrahim"

# Repos left out of stats and activity: the profile repo itself, and a copy of
# someone else's course that would otherwise dominate the language mix.
EXCLUDED_REPOS = frozenset({DEFAULT_LOGIN, "ai-engineering-from-scratch"})
# Notebook JSON (with outputs) dwarfs real source code, so it is left out of
# the language breakdown. The card says so.
EXCLUDED_LANGUAGES = frozenset({"Jupyter Notebook"})

FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
MONO = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,monospace"

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "accent": "#a371f7",
        "accent2": "#2f81f7",
        "good": "#3fb950",
        "empty": "#21262d",
    },
    "light": {
        "bg": "#ffffff",
        "border": "#d0d7de",
        "text": "#1f2328",
        "muted": "#656d76",
        "accent": "#8250df",
        "accent2": "#0969da",
        "good": "#1a7f37",
        "empty": "#eaeef2",
    },
}


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Language:
    name: str
    color: str
    size: int


@dataclass(frozen=True)
class ProfileStats:
    public_repos: int
    followers: int
    stars: int
    contributions_year: int
    current_streak: int
    longest_streak: int
    languages: tuple[Language, ...]


@dataclass(frozen=True)
class Challenge:
    title: str
    start: date
    length_days: int
    project_name: str
    project_repo: str | None
    pitch: str
    features: tuple[dict[str, Any], ...]

    @classmethod
    def load(cls, path: Path) -> "Challenge":
        raw = json.loads(path.read_text(encoding="utf-8"))
        project = raw.get("project") or {}
        return cls(
            title=raw["title"],
            start=date.fromisoformat(raw["start_date"]),
            length_days=int(raw["length_days"]),
            project_name=project.get("name") or "TBD",
            project_repo=project.get("repo"),
            pitch=project.get("pitch") or "",
            features=tuple(raw.get("features") or ()),
        )

    def day(self, today: date) -> int:
        """Day number of the challenge, clamped to 0..length_days."""
        elapsed = (today - self.start).days + 1
        return max(0, min(self.length_days, elapsed))

    def shipped(self) -> int:
        return sum(1 for f in self.features if f.get("status") == "shipped")


# --------------------------------------------------------------------------- #
# GitHub API
# --------------------------------------------------------------------------- #
GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    followers { totalCount }
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
    repositories(ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false, first: 100) {
      nodes {
        name
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""


def github_request(path: str, token: str, payload: dict[str, Any] | None = None) -> Any:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        f"{API_URL}{path}",
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "profile-readme-builder",
        },
        method="POST" if data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:  # surface the API message, not just the code
        body = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"GitHub API {exc.code} on {path}: {body}") from exc


def fetch_stats(login: str, token: str, today: date) -> ProfileStats:
    result = github_request("/graphql", token, {"query": GRAPHQL_QUERY, "variables": {"login": login}})
    if result.get("errors"):
        raise RuntimeError(f"GraphQL errors: {result['errors']}")
    user = result["data"]["user"]
    calendar = user["contributionsCollection"]["contributionCalendar"]
    days = [
        (date.fromisoformat(d["date"]), d["contributionCount"])
        for week in calendar["weeks"]
        for d in week["contributionDays"]
    ]
    current, longest = compute_streaks(days, today)
    repos = [r for r in user["repositories"]["nodes"] if r["name"] not in EXCLUDED_REPOS]
    return ProfileStats(
        public_repos=len(repos),
        followers=user["followers"]["totalCount"],
        stars=sum(r["stargazerCount"] for r in repos),
        contributions_year=calendar["totalContributions"],
        current_streak=current,
        longest_streak=longest,
        languages=aggregate_languages(repos),
    )


def fetch_events(login: str, token: str) -> list[dict[str, Any]]:
    return github_request(f"/users/{login}/events/public?per_page=100", token)


# --------------------------------------------------------------------------- #
# Pure transforms (unit-tested)
# --------------------------------------------------------------------------- #
def compute_streaks(days: Iterable[tuple[date, int]], today: date) -> tuple[int, int]:
    """Return (current, longest) streaks of consecutive days with contributions.

    Today does not break the current streak while it is still empty: the day
    is not over yet.
    """
    counts = {d: c for d, c in days if d <= today}
    if not counts:
        return 0, 0

    longest = run = 0
    previous: date | None = None
    for day in sorted(counts):
        if counts[day] > 0:
            run = run + 1 if previous is not None and (day - previous).days == 1 else 1
            previous = day
            longest = max(longest, run)
        else:
            run, previous = 0, None

    cursor = today if counts.get(today, 0) > 0 else date.fromordinal(today.toordinal() - 1)
    current = 0
    while counts.get(cursor, 0) > 0:
        current += 1
        cursor = date.fromordinal(cursor.toordinal() - 1)
    return current, longest


def aggregate_languages(repos: Iterable[dict[str, Any]], top: int = 6) -> tuple[Language, ...]:
    totals: dict[str, Language] = {}
    for repo in repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            if name in EXCLUDED_LANGUAGES:
                continue
            color = edge["node"].get("color") or "#8b949e"
            prior = totals.get(name)
            totals[name] = Language(name, color, edge["size"] + (prior.size if prior else 0))
    ranked = sorted(totals.values(), key=lambda lang: lang.size, reverse=True)
    return tuple(ranked[:top])


def summarize_events(events: Iterable[dict[str, Any]], limit: int = 6) -> list[str]:
    """Turn public events into short markdown lines, newest first, one per repo+kind."""
    lines: list[str] = []
    seen: set[tuple[str, str]] = set()
    for event in events:
        repo = event.get("repo", {}).get("name", "")
        short = repo.split("/")[-1]
        if not repo or short in EXCLUDED_REPOS:
            continue
        payload = event.get("payload") or {}
        kind = event.get("type")
        when = event.get("created_at", "")[:10]
        link = f"[{short}](https://github.com/{repo})"

        if kind == "PushEvent":
            size = payload.get("size")
            commits = f"{size} commit{'s' if size != 1 else ''} to " if isinstance(size, int) else ""
            text = f"🚀 Pushed {commits}{link}"
        elif kind == "CreateEvent" and payload.get("ref_type") == "repository":
            text = f"🌱 Created {link}"
        elif kind == "PullRequestEvent" and payload.get("action") in {"opened", "closed"}:
            pr = payload.get("pull_request") or {}
            merged = payload.get("action") == "closed" and pr.get("merged")
            if payload.get("action") == "closed" and not merged:
                continue
            verb = "🔀 Merged" if merged else "📬 Opened"
            text = f"{verb} PR #{payload.get('number')} in {link}"
        elif kind == "ReleaseEvent" and payload.get("action") == "published":
            tag = (payload.get("release") or {}).get("tag_name", "")
            text = f"🏷️ Released `{tag}` of {link}"
        elif kind == "IssuesEvent" and payload.get("action") == "opened":
            text = f"📝 Opened issue #{(payload.get('issue') or {}).get('number')} in {link}"
        else:
            continue

        key = (kind or "", repo)
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"- {text} <sub>· {when}</sub>")
        if len(lines) >= limit:
            break
    return lines


STATUS_ICONS = {"shipped": "✅ shipped", "building": "🛠️ building", "planned": "🗓️ planned"}


def render_feature_log(challenge: Challenge) -> str:
    if not challenge.features:
        return "_No features yet. Day 1 is about choosing the project and planning the first feature._"
    rows = ["| # | Feature | Status | Date |", "|:-:|---|---|---|"]
    for index, feature in enumerate(challenge.features, start=1):
        name = str(feature.get("name", "")).replace("|", "\\|")
        if feature.get("pr"):
            name = f"[{name}]({feature['pr']})"
        status = STATUS_ICONS.get(str(feature.get("status")), str(feature.get("status", "")))
        rows.append(f"| {index} | {name} | {status} | {feature.get('date', '')} |")
    return "\n".join(rows)


def replace_section(text: str, name: str, content: str) -> str:
    pattern = re.compile(rf"(<!-- {name}:START -->)(.*?)(<!-- {name}:END -->)", re.DOTALL)
    if not pattern.search(text):
        raise ValueError(f"README is missing the {name} markers")
    return pattern.sub(lambda m: f"{m.group(1)}\n{content}\n{m.group(3)}", text, count=1)


# --------------------------------------------------------------------------- #
# SVG cards
# --------------------------------------------------------------------------- #
def _style(t: dict[str, str], extra: str = "") -> str:
    return f"""<style>
  .title {{ font: 600 13px {FONT}; fill: {t['muted']}; letter-spacing: 1.5px; }}
  .big {{ font: 700 34px {MONO}; fill: {t['text']}; }}
  .num {{ font: 700 22px {MONO}; fill: {t['text']}; }}
  .label {{ font: 400 12px {FONT}; fill: {t['muted']}; }}
  .body {{ font: 500 14px {FONT}; fill: {t['text']}; }}
  .fade {{ opacity: 0; animation: fade .6s ease-out forwards; }}
  @keyframes fade {{ from {{ opacity: 0; transform: translateY(4px); }} to {{ opacity: 1; transform: none; }} }}
  {extra}
  @media (prefers-reduced-motion: reduce) {{ * {{ animation: none !important; opacity: 1 !important; }} }}
</style>"""


def _frame(width: int, height: int, t: dict[str, str], title: str, inner: str, extra_css: str = "") -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">\n'
        f"<title>{escape(title)}</title>\n{_style(t, extra_css)}\n"
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" '
        f'fill="{t["bg"]}" stroke="{t["border"]}"/>\n{inner}\n</svg>\n'
    )


def render_challenge_svg(challenge: Challenge, today: date, theme: str) -> str:
    t = THEMES[theme]
    width, height = 840, 220
    day = challenge.day(today)
    n = challenge.length_days
    if today < challenge.start:
        headline = f"Starts in {(challenge.start - today).days} days"
    elif day >= n and today > challenge.start:
        headline = f"Completed · {n} / {n}"
    else:
        headline = f"Day {day} / {n}"

    cell, gap, x0, y0 = 20, 6, 32, 118
    cells = []
    for i in range(n):
        x = x0 + i * (cell + gap)
        if i + 1 < day:
            cells.append(f'<rect x="{x}" y="{y0}" width="{cell}" height="{cell}" rx="4" fill="{t["accent"]}" opacity=".85"/>')
        elif i + 1 == day:
            cells.append(
                f'<rect class="today" x="{x}" y="{y0}" width="{cell}" height="{cell}" rx="4" fill="{t["good"]}"/>'
            )
        else:
            cells.append(
                f'<rect x="{x + .5}" y="{y0 + .5}" width="{cell - 1}" height="{cell - 1}" rx="4" '
                f'fill="{t["empty"]}" stroke="{t["border"]}"/>'
            )

    bar_w = n * (cell + gap) - gap
    progress = 0 if n == 0 else day / n
    project = escape(challenge.project_name)
    shipped = challenge.shipped()
    inner = f"""
<text class="title" x="32" y="40">{escape(challenge.title.upper())}</text>
<text class="big fade" x="32" y="86">{escape(headline)}</text>
<g class="fade" style="animation-delay:.15s">
  <text class="label" x="{width - 32}" y="58" text-anchor="end">current project</text>
  <text class="body" x="{width - 32}" y="80" text-anchor="end">{project}</text>
  <text class="label" x="{width - 32}" y="100" text-anchor="end">{shipped} feature{'s' if shipped != 1 else ''} shipped</text>
</g>
<g>{''.join(cells)}</g>
<rect x="{x0}" y="152" width="{bar_w}" height="8" rx="4" fill="{t['empty']}"/>
<rect class="bar" x="{x0}" y="152" width="{max(8, bar_w * progress):.1f}" height="8" rx="4" fill="url(#g)"/>
<defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="{t['accent2']}"/><stop offset="1" stop-color="{t['accent']}"/></linearGradient></defs>
<text class="label" x="{x0}" y="192">{escape(challenge.pitch)}</text>
"""
    extra = (
        ".today { animation: pulse 1.6s ease-in-out infinite; transform-box: fill-box; transform-origin: center; }"
        "@keyframes pulse { 0%,100% { opacity: 1; transform: scale(1); } 50% { opacity: .45; transform: scale(.82); } }"
        ".bar { transform-box: fill-box; transform-origin: left; animation: grow 1.2s cubic-bezier(.2,.8,.2,1); }"
        "@keyframes grow { from { transform: scaleX(0); } to { transform: scaleX(1); } }"
    )
    return _frame(width, height, t, f"{challenge.title}: {headline}", inner, extra)


def render_stats_svg(stats: ProfileStats, theme: str) -> str:
    t = THEMES[theme]
    width, height = 410, 220
    items = [
        ("contributions · last year", stats.contributions_year),
        ("current streak · days", stats.current_streak),
        ("longest streak · days", stats.longest_streak),
        ("public repos", stats.public_repos),
        ("stars earned", stats.stars),
        ("followers", stats.followers),
    ]
    cells = []
    for i, (label, value) in enumerate(items):
        col, row = i % 2, i // 2
        x, y = 28 + col * 190, 82 + row * 50
        cells.append(
            f'<g class="fade" style="animation-delay:{.08 * i:.2f}s">'
            f'<text class="num" x="{x}" y="{y}">{value:,}</text>'
            f'<text class="label" x="{x}" y="{y + 16}">{escape(label)}</text></g>'
        )
    inner = f'<text class="title" x="28" y="40">PUBLIC GITHUB ACTIVITY</text>\n' + "\n".join(cells)
    return _frame(width, height, t, "Public GitHub activity", inner)


def render_languages_svg(stats: ProfileStats, theme: str) -> str:
    t = THEMES[theme]
    width, height = 410, 220
    total =sum(lang.size for lang in stats.languages) or 1
    bar_x, bar_y, bar_w = 28, 58, width - 56
    segments, legend, cursor = [], [], 0.0
    for i, lang in enumerate(stats.languages):
        share = lang.size / total
        seg_w = bar_w * share
        segments.append(
            f'<rect x="{bar_x + cursor:.1f}" y="{bar_y}" width="{seg_w:.1f}" height="10" fill="{escape(lang.color)}"/>'
        )
        cursor += seg_w
        col, row = i % 2, i // 2
        x, y = 28 + col * 190, 104 + row * 26
        legend.append(
            f'<g class="fade" style="animation-delay:{.08 * i:.2f}s">'
            f'<circle cx="{x + 5}" cy="{y - 4}" r="5" fill="{escape(lang.color)}"/>'
            f'<text class="body" x="{x + 16}" y="{y}">{escape(lang.name)}</text>'
            f'<text class="label" x="{x + 170}" y="{y}" text-anchor="end">{share * 100:.1f}%</text></g>'
        )
    if not stats.languages:
        legend.append(f'<text class="label" x="28" y="104">No public code yet</text>')
    inner = f"""
<text class="title" x="28" y="40">LANGUAGES · PUBLIC CODE</text>
<clipPath id="r"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="10" rx="5"/></clipPath>
<g clip-path="url(#r)"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="10" fill="{t['empty']}"/>{''.join(segments)}</g>
{''.join(legend)}
<text class="label" x="28" y="{height - 14}" opacity=".8">by code size · notebooks excluded</text>
"""
    return _frame(width, height, t, "Top languages", inner)


# --------------------------------------------------------------------------- #
# Entry point
# --------------------------------------------------------------------------- #
def write_if_changed(path: Path, content: str) -> bool:
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8", newline="\n")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--login", default=os.environ.get("GITHUB_REPOSITORY_OWNER", DEFAULT_LOGIN))
    parser.add_argument("--today", type=date.fromisoformat, default=datetime.now(timezone.utc).date())
    args = parser.parse_args(argv)

    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("GITHUB_TOKEN is not set", file=sys.stderr)
        return 2

    challenge = Challenge.load(ROOT / "challenge.json")
    stats = fetch_stats(args.login, token, args.today)
    activity = summarize_events(fetch_events(args.login, token)) or ["- _Quiet week. Building offline._"]

    changed = []
    out = ROOT / "assets" / "generated"
    for theme in THEMES:
        for name, svg in (
            (f"challenge-{theme}.svg", render_challenge_svg(challenge, args.today, theme)),
            (f"stats-{theme}.svg", render_stats_svg(stats, theme)),
            (f"languages-{theme}.svg", render_languages_svg(stats, theme)),
        ):
            if write_if_changed(out / name, svg):
                changed.append(name)

    readme_path = ROOT / "README.md"
    readme = readme_path.read_text(encoding="utf-8")
    readme = replace_section(readme, "CHALLENGE_LOG", render_feature_log(challenge))
    readme = replace_section(readme, "ACTIVITY", "\n".join(activity))
    readme = replace_section(readme, "UPDATED", f"<sub>Last refreshed {args.today.isoformat()} by a GitHub Action in this repo.</sub>")
    if write_if_changed(readme_path, readme):
        changed.append("README.md")

    print("changed: " + (", ".join(changed) if changed else "nothing"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
