"""Regenerate the live parts of the GitHub profile README.

Reads ``profile.json`` and public GitHub data, writes themed SVG images to
``assets/generated/`` and rewrites the README sections that sit between
``<!-- NAME:START -->`` and ``<!-- NAME:END -->`` markers.

Standard library only, so the workflow needs no dependency install. Every
output is deterministic for a given day and data set, so the scheduled job
only commits when something actually changed.

Design notes:
- Palette: GitHub's own neutrals plus one teal accent, with a five-step teal
  scale for activity cells. Teal stays clear of GitHub's blue links and green graph.
- Type: the system UI stack GitHub itself uses; tabular figures for numbers.
- Every image with text has a phone version (served with a max-width media
  query) so words never shrink below a readable size.
- Motion lives in the hero only: a signal runs along the pipeline. Nothing else moves.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import textwrap
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
API_URL = "https://api.github.com"
DEFAULT_LOGIN = "usrchoabderrahim"
WINDOW_DAYS = 30

# Repos left out of stats and activity: the profile repo itself, and a copy of
# someone else's course that would otherwise dominate the language mix.
EXCLUDED_REPOS = frozenset({DEFAULT_LOGIN, "ai-engineering-from-scratch"})
# Notebook JSON (with outputs) dwarfs real source code, so it is left out of
# the language breakdown. The README says so.
EXCLUDED_LANGUAGES = frozenset({"Jupyter Notebook"})

FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif"

THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "bg": "#0d1117",
        "panel": "#10161d",
        "border": "#30363d",
        "text": "#f0f6fc",
        "muted": "#9198a1",
        "accent": "#2dd4bf",
        "scale": ("#151b23", "#0e3b38", "#136b64", "#1ea194", "#2dd4bf"),
    },
    "light": {
        "bg": "#ffffff",
        "panel": "#f6f8fa",
        "border": "#d1d9e0",
        "text": "#1f2328",
        "muted": "#59636e",
        "accent": "#0f766e",
        "scale": ("#eff2f5", "#b5e6df", "#62c7ba", "#16a393", "#0f766e"),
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
    contributions_year: int
    current_streak: int
    longest_streak: int
    languages: tuple[Language, ...]
    recent_days: tuple[tuple[date, int], ...]  # the last WINDOW_DAYS days, oldest first
    commits_recent: int
    pull_requests_recent: int
    repos_recent: int


@dataclass(frozen=True)
class Profile:
    name: str
    role: str
    tagline: str
    pipeline: tuple[str, ...]
    stack: tuple[dict[str, Any], ...]
    building_name: str | None
    building_repo: str | None
    shipping_log: tuple[dict[str, Any], ...]

    @classmethod
    def load(cls, path: Path) -> "Profile":
        raw = json.loads(path.read_text(encoding="utf-8"))
        building = raw.get("building") or {}
        return cls(
            name=raw["name"],
            role=raw["role"],
            tagline=raw["tagline"],
            pipeline=tuple(raw["pipeline"]),
            stack=tuple(raw.get("stack") or ()),
            building_name=building.get("name"),
            building_repo=building.get("repo"),
            shipping_log=tuple(raw.get("shipping_log") or ()),
        )

    def shipped_since(self, start: date) -> int:
        return sum(1 for item in self.shipping_log if date.fromisoformat(item["date"]) >= start)


# --------------------------------------------------------------------------- #
# GitHub API
# --------------------------------------------------------------------------- #
GRAPHQL_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    year: contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
    recent: contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalPullRequestContributions
      totalRepositoriesWithContributedCommits
    }
    repositories(ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false, first: 100) {
      nodes {
        name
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


def window_start(today: date) -> date:
    return today - timedelta(days=WINDOW_DAYS - 1)


def fetch_stats(login: str, token: str, today: date) -> ProfileStats:
    variables = {
        "login": login,
        "from": f"{window_start(today).isoformat()}T00:00:00Z",
        "to": f"{today.isoformat()}T23:59:59Z",
    }
    result = github_request("/graphql", token, {"query": GRAPHQL_QUERY, "variables": variables})
    if result.get("errors"):
        raise RuntimeError(f"GraphQL errors: {result['errors']}")
    user = result["data"]["user"]
    calendar = user["year"]["contributionCalendar"]
    days = [
        (date.fromisoformat(d["date"]), d["contributionCount"])
        for week in calendar["weeks"]
        for d in week["contributionDays"]
    ]
    current, longest = compute_streaks(days, today)
    repos = [r for r in user["repositories"]["nodes"] if r["name"] not in EXCLUDED_REPOS]
    recent = user["recent"]
    return ProfileStats(
        public_repos=len(repos),
        contributions_year=calendar["totalContributions"],
        current_streak=current,
        longest_streak=longest,
        languages=aggregate_languages(repos),
        recent_days=last_days(days, today),
        commits_recent=recent["totalCommitContributions"],
        pull_requests_recent=recent["totalPullRequestContributions"],
        repos_recent=recent["totalRepositoriesWithContributedCommits"],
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

    cursor = today if counts.get(today, 0) > 0 else today - timedelta(days=1)
    current = 0
    while counts.get(cursor, 0) > 0:
        current += 1
        cursor -= timedelta(days=1)
    return current, longest


def last_days(days: Iterable[tuple[date, int]], today: date, n: int = WINDOW_DAYS) -> tuple[tuple[date, int], ...]:
    """The last n calendar days ending today, with 0 for days missing from the data."""
    counts = dict(days)
    start = today - timedelta(days=n - 1)
    return tuple((start + timedelta(days=i), counts.get(start + timedelta(days=i), 0)) for i in range(n))


def intensity_levels(counts: Iterable[int]) -> list[int]:
    """Map daily counts to levels 0..4 relative to the busiest day, like GitHub's own graph."""
    counts = list(counts)
    peak = max(counts, default=0)
    if peak == 0:
        return [0] * len(counts)
    return [0 if c == 0 else min(4, 1 + int(3 * c / peak)) for c in counts]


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
    """Turn public events into short markdown log lines, newest first, one per repo and kind."""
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
            commits = f"{size} commit{'s' if size != 1 else ''} to " if isinstance(size, int) else "to "
            text = f"Pushed {commits}{link}"
        elif kind == "CreateEvent" and payload.get("ref_type") == "repository":
            text = f"Created {link}"
        elif kind == "PullRequestEvent" and payload.get("action") in {"opened", "closed"}:
            pr = payload.get("pull_request") or {}
            merged = payload.get("action") == "closed" and pr.get("merged")
            if payload.get("action") == "closed" and not merged:
                continue
            verb = "Merged" if merged else "Opened"
            text = f"{verb} pull request #{payload.get('number')} in {link}"
        elif kind == "ReleaseEvent" and payload.get("action") == "published":
            tag = (payload.get("release") or {}).get("tag_name", "")
            text = f"Released `{tag}` of {link}"
        elif kind == "IssuesEvent" and payload.get("action") == "opened":
            text = f"Opened issue #{(payload.get('issue') or {}).get('number')} in {link}"
        else:
            continue

        key = (kind or "", repo)
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"- {when} · {text}")
        if len(lines) >= limit:
            break
    return lines


def render_shipping_log(profile: Profile) -> str:
    if not profile.shipping_log:
        return "Every feature I ship from here on is listed here, with its pull request."
    rows = ["| Shipped | Feature | Project |", "|---|---|---|"]
    for item in sorted(profile.shipping_log, key=lambda i: i["date"], reverse=True):
        name = str(item.get("name", "")).replace("|", "\\|")
        if item.get("pr"):
            name = f"[{name}]({item['pr']})"
        project = str(item.get("project", "")).replace("|", "\\|")
        if item.get("repo"):
            project = f"[{project}]({item['repo']})"
        rows.append(f"| {item['date']} | {name} | {project} |")
    return "\n".join(rows)


def render_stats_line(stats: ProfileStats) -> str:
    return (
        f"{stats.contributions_year:,} contributions in the last year · "
        f"{stats.public_repos} public repositories · "
        f"{stats.current_streak}-day streak right now (longest this year: {stats.longest_streak})"
    )


def render_languages_line(stats: ProfileStats) -> str:
    total = sum(lang.size for lang in stats.languages)
    if not total:
        return "No public code yet."
    parts = [f"{lang.name} {lang.size / total * 100:.0f}%" for lang in stats.languages if lang.size / total >= 0.005]
    return "Languages in public code, by size: " + ", ".join(parts) + ". Notebooks left out."


def replace_section(text: str, name: str, content: str) -> str:
    pattern = re.compile(rf"(<!-- {name}:START -->)(.*?)(<!-- {name}:END -->)", re.DOTALL)
    if not pattern.search(text):
        raise ValueError(f"README is missing the {name} markers")
    return pattern.sub(lambda m: f"{m.group(1)}\n{content}\n{m.group(3)}", text, count=1)


# --------------------------------------------------------------------------- #
# SVG images
# --------------------------------------------------------------------------- #
def _svg_open(width: int, height: int, title: str, css: str = "") -> str:
    style = f"<style>text {{ font-family: {FONT}; }} .num {{ font-variant-numeric: tabular-nums; }}{css}</style>"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">\n'
        f"<title>{escape(title)}</title>\n{style}\n"
    )


def _card(width: int, height: int, t: dict[str, Any]) -> str:
    return f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="14" fill="{t["panel"]}" stroke="{t["border"]}"/>'


def _text_lines(lines: Iterable[str], x: float, y: float, size: float, leading: float, fill: str, extra: str = "") -> str:
    return "".join(
        f'<text x="{x}" y="{y + i * leading:.0f}" font-size="{size}" fill="{fill}"{extra}>{escape(line)}</text>'
        for i, line in enumerate(lines)
    )


PIPELINE_SECONDS = 6.0
PIPELINE_TRAVEL = 0.8  # share of each cycle the signal spends moving; it rests at the end for the rest


def _pipeline(stages: tuple[str, ...], t: dict[str, Any], x0: float, x1: float, y: float, label_size: float) -> tuple[str, str]:
    """A row of pipeline stages with a signal that runs from first to last, lighting each stage as it passes."""
    n = len(stages)
    span = x1 - x0
    xs = [x0 + span * i / (n - 1) for i in range(n)] if n > 1 else [x0]
    css = (
        f".signal {{ animation: run {PIPELINE_SECONDS}s cubic-bezier(.45,0,.55,1) infinite; }}"
        f"@keyframes run {{ 0% {{ transform: translateX(0); opacity: 0; }} 4% {{ opacity: 1; }}"
        f" {PIPELINE_TRAVEL * 100:.0f}% {{ transform: translateX({span:.1f}px); opacity: 1; }}"
        f" {PIPELINE_TRAVEL * 100 + 6:.0f}%, 100% {{ transform: translateX({span:.1f}px); opacity: 0; }} }}"
        f".stage {{ animation: lit {PIPELINE_SECONDS}s ease-out infinite; }}"
        f"@keyframes lit {{ 0% {{ fill: {t['accent']}; }} 18%, 100% {{ fill: {t['panel']}; }} }}"
        f"@media (prefers-reduced-motion: reduce) {{ .signal, .stage {{ animation: none; }} .signal {{ opacity: 0; }} }}"
    )
    parts = [f'<line x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="{t["border"]}" stroke-width="2"/>']
    for i, (x, label) in enumerate(zip(xs, stages)):
        delay = PIPELINE_SECONDS * PIPELINE_TRAVEL * i / max(1, n - 1)
        parts.append(
            f'<circle class="stage" style="animation-delay:{delay:.2f}s" cx="{x:.1f}" cy="{y}" r="9" '
            f'fill="{t["panel"]}" stroke="{t["accent"]}" stroke-width="2"/>'
            f'<text x="{x:.1f}" y="{y + 18 + label_size}" font-size="{label_size}" fill="{t["muted"]}" text-anchor="middle">{escape(label)}</text>'
        )
    parts.append(f'<circle class="signal" cx="{x0}" cy="{y}" r="5" fill="{t["accent"]}"/>')
    return "".join(parts), css


def render_hero_svg(profile: Profile, theme: str, phone: bool = False) -> str:
    """Name, role and what he does, above a pipeline of the stages he works across."""
    t = THEMES[theme]
    title = f"{profile.name}. {profile.role}. {profile.tagline}"
    if phone:
        width, height = 600, 420
        first, _, last = profile.name.partition(" ")
        tagline = textwrap.wrap(profile.tagline, 50)
        body = (
            _card(width, height, t)
            + f'<text x="32" y="58" font-size="17" font-weight="600" fill="{t["accent"]}">{escape(profile.role)}</text>'
            + f'<text x="30" y="118" font-size="50" font-weight="800" fill="{t["text"]}">{escape(first)}</text>'
            + f'<text x="30" y="172" font-size="50" font-weight="800" fill="{t["text"]}">{escape(last)}</text>'
            + _text_lines(tagline, 32, 216, 19, 28, t["muted"])
        )
        pipe, css = _pipeline(profile.pipeline, t, 56, 544, 334, 15)
        return _svg_open(width, height, title, css) + body + pipe + "\n</svg>\n"

    width, height = 1000, 330
    tagline = textwrap.wrap(profile.tagline, 70)
    body = (
        _card(width, height, t)
        + f'<text x="44" y="62" font-size="16" font-weight="600" fill="{t["accent"]}">{escape(profile.role)}</text>'
        + f'<text x="41" y="124" font-size="56" font-weight="800" fill="{t["text"]}">{escape(profile.name)}</text>'
        + _text_lines(tagline, 44, 166, 19, 28, t["muted"])
    )
    pipe, css = _pipeline(profile.pipeline, t, 90, 910, 262, 14)
    return _svg_open(width, height, title, css) + body + pipe + "\n</svg>\n"


def _short_date(d: date) -> str:
    return f"{d.strftime('%b')} {d.day}"


def render_shipping_svg(profile: Profile, stats: ProfileStats, today: date, theme: str, phone: bool = False) -> str:
    """The last 30 days of building: totals, one cell per day, and what is being built now."""
    t = THEMES[theme]
    start = window_start(today)
    active_days = sum(1 for _, c in stats.recent_days if c > 0)
    metrics = [
        (stats.commits_recent, "commits"),
        (stats.pull_requests_recent, "pull requests"),
        (stats.repos_recent, "repositories"),
        (active_days, "active days"),
    ]
    levels = intensity_levels(c for _, c in stats.recent_days)
    building = profile.building_name
    title = (
        f"Shipping in the last {WINDOW_DAYS} days: "
        + ", ".join(f"{v} {label}" for v, label in metrics)
        + (f". Now building {building}." if building else ".")
    )

    width, pad = (600, 28) if phone else (1000, 32)
    cols = 2 if phone else 4
    col_w = (width - 2 * pad) / cols
    row_h = 74
    metric_rows = (len(metrics) + cols - 1) // cols
    strip_y = 74 + metric_rows * row_h
    height = strip_y + (118 if building else 84)

    parts = [
        _card(width, height, t),
        f'<text x="{pad}" y="44" font-size="17" font-weight="600" fill="{t["text"]}">Last {WINDOW_DAYS} days</text>',
        f'<text x="{width - pad}" y="44" font-size="14" fill="{t["muted"]}" text-anchor="end">public contributions</text>',
    ]
    for i, (value, label) in enumerate(metrics):
        x = pad + (i % cols) * col_w
        y = 98 + (i // cols) * row_h
        parts.append(
            f'<text class="num" x="{x}" y="{y}" font-size="34" font-weight="700" fill="{t["text"]}">{value:,}</text>'
            f'<text x="{x}" y="{y + 22}" font-size="15" fill="{t["muted"]}">{escape(label)}</text>'
        )
    gap = 3 if phone else 5
    cell = (width - 2 * pad - gap * (WINDOW_DAYS - 1)) / WINDOW_DAYS
    for i, level in enumerate(levels):
        x = pad + i * (cell + gap)
        parts.append(
            f'<rect x="{x:.1f}" y="{strip_y}" width="{cell:.1f}" height="{cell:.1f}" rx="3" fill="{t["scale"][level]}"/>'
        )
    date_y = strip_y + cell + 22
    parts.append(
        f'<text x="{pad}" y="{date_y:.0f}" font-size="13" fill="{t["muted"]}">{_short_date(start)}</text>'
        f'<text x="{width - pad}" y="{date_y:.0f}" font-size="13" fill="{t["muted"]}" text-anchor="end">{_short_date(today)}</text>'
    )
    if building:
        parts.append(
            f'<text x="{pad}" y="{date_y + 36:.0f}" font-size="15" fill="{t["muted"]}">Now building '
            f'<tspan font-weight="600" fill="{t["accent"]}">{escape(building)}</tspan></text>'
        )
    return _svg_open(width, int(height), title) + "".join(parts) + "\n</svg>\n"


def render_stack_svg(profile: Profile, theme: str, phone: bool = False) -> str:
    """How an LLM app gets built, stage by stage: cards joined by connectors with data flowing through them."""
    t = THEMES[theme]
    stages = profile.stack
    cols = 2 if phone else len(stages)
    rows = (len(stages) + cols - 1) // cols
    width = 600 if phone else 1000
    pad, gap = (24, 40) if phone else (8, 30)
    card_w = (width - 2 * pad - gap * (cols - 1)) / cols
    card_h = 118 if phone else 112
    row_gap = 44
    height = int(2 * pad + rows * card_h + (rows - 1) * row_gap)
    css = (
        ".flow { stroke-dasharray: 4 7; animation: flow 1.4s linear infinite; }"
        "@keyframes flow { to { stroke-dashoffset: -22; } }"
        "@media (prefers-reduced-motion: reduce) { .flow { animation: none; } }"
    )
    parts, centres = [], []
    title_size, body_size = (21, 16) if phone else (17, 13)
    for i, stage in enumerate(stages):
        r, c = divmod(i, cols)
        if phone and r % 2 == 1:
            c = cols - 1 - c  # snake through the grid so each step sits next to the previous one
        x, y = pad + c * (card_w + gap), pad + r * (card_h + row_gap)
        centres.append((x, y))
        parts.append(
            f'<rect x="{x:.1f}" y="{y}" width="{card_w:.1f}" height="{card_h}" rx="12" fill="{t["panel"]}" stroke="{t["border"]}"/>'
            f'<text class="num" x="{x + 16:.1f}" y="{y + 28}" font-size="{body_size}" font-weight="600" fill="{t["accent"]}">{i + 1:02d}</text>'
            f'<text x="{x + 16:.1f}" y="{y + 30 + title_size + 4}" font-size="{title_size}" font-weight="700" fill="{t["text"]}">{escape(stage["name"])}</text>'
            + _text_lines(stage.get("lines", ()), x + 16, y + 30 + title_size + 10 + body_size + 4, body_size, body_size + 6, t["muted"])
        )
    for i in range(len(stages) - 1):
        (x1, y1), (x2, y2) = centres[i], centres[i + 1]
        if y1 == y2:   # same row: horizontal connector between facing edges
            left, right = (x1, x2) if x1 < x2 else (x2, x1)
            ax, bx, cy = left + card_w, right, y1 + card_h / 2
            parts.append(f'<line class="flow" x1="{ax + 3:.1f}" y1="{cy}" x2="{bx - 3:.1f}" y2="{cy}" stroke="{t["accent"]}" stroke-width="2"/>')
        else:          # next row: vertical connector under the card
            cx = x1 + card_w / 2
            parts.append(f'<line class="flow" x1="{cx:.1f}" y1="{y1 + card_h + 3}" x2="{cx:.1f}" y2="{y2 - 3}" stroke="{t["accent"]}" stroke-width="2"/>')
    title = "How I build an LLM app: " + ", then ".join(
        f"{s['name']} ({', '.join(s.get('lines', ()))})" for s in stages
    )
    return _svg_open(width, height, title, css) + "".join(parts) + "\n</svg>\n"


def render_language_bar_svg(stats: ProfileStats) -> str:
    """A text-free stacked bar in GitHub's linguist colours; the gaps are empty, so it suits both themes."""
    width, height, gap = 1000, 12, 4
    total = sum(lang.size for lang in stats.languages)
    langs = [lang for lang in stats.languages if total and lang.size / total >= 0.005]
    shown = sum(lang.size for lang in langs) or 1
    usable = width - gap * max(0, len(langs) - 1)
    rects, cursor = [], 0.0
    for lang in langs:
        seg_w = usable * lang.size / shown
        rects.append(
            f'<rect x="{cursor:.1f}" y="0" width="{seg_w:.1f}" height="{height}" rx="3" fill="{escape(lang.color)}"/>'
        )
        cursor += seg_w + gap
    label = render_languages_line(stats)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(label)}">\n'
        f"<title>{escape(label)}</title>\n{''.join(rects)}\n</svg>\n"
    )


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

    profile = Profile.load(ROOT / "profile.json")
    stats = fetch_stats(args.login, token, args.today)
    activity = summarize_events(fetch_events(args.login, token)) or ["- No public activity in the last 90 days."]

    images: dict[str, str] = {"languages.svg": render_language_bar_svg(stats)}
    for theme in THEMES:
        for phone in (False, True):
            suffix = "-phone" if phone else ""
            images[f"hero-{theme}{suffix}.svg"] = render_hero_svg(profile, theme, phone)
            images[f"shipping-{theme}{suffix}.svg"] = render_shipping_svg(profile, stats, args.today, theme, phone)
            images[f"stack-{theme}{suffix}.svg"] = render_stack_svg(profile, theme, phone)

    changed = []
    out = ROOT / "assets" / "generated"
    for name, svg in images.items():
        if write_if_changed(out / name, svg):
            changed.append(name)

    readme_path = ROOT / "README.md"
    readme = readme_path.read_text(encoding="utf-8")
    sections = {
        "SHIPPING_LOG": render_shipping_log(profile),
        "STATS": render_stats_line(stats),
        "LANGUAGES": render_languages_line(stats),
        "ACTIVITY": "\n".join(activity),
        "UPDATED": f"<sub>Refreshed {args.today.isoformat()} by a GitHub Action in this repo.</sub>",
    }
    for name, content in sections.items():
        readme = replace_section(readme, name, content)
    if write_if_changed(readme_path, readme):
        changed.append("README.md")

    print("changed: " + (", ".join(changed) if changed else "nothing"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
