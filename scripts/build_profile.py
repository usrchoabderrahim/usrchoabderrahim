"""Regenerate the live parts of the GitHub profile README.

Reads ``profile.json`` and public GitHub data, writes themed SVG images to
``assets/generated/`` and rewrites the README sections that sit between
``<!-- NAME:START -->`` and ``<!-- NAME:END -->`` markers.

Standard library only, so the workflow needs no dependency install. Every
output is deterministic for a given day and data set, so the scheduled job
only commits when something actually changed.

Design notes (one line each, so every choice has a reason):
- Palette: GitHub's own neutrals plus one orange accent, so the profile's marks
  stand apart from GitHub's blue links and green contribution cells.
- Type: the system UI stack, the same face GitHub renders the page in, so the
  images read as part of the page; numbers use tabular figures to line up.
- Motion: none. The page is "live" because its data refreshes, not because
  anything moves.
- Motif: the row of 30 day cells, shared by the header and nothing else.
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

FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI','Noto Sans',Helvetica,Arial,sans-serif"

THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#0d1117",
        "border": "#30363d",
        "text": "#f0f6fc",
        "muted": "#9198a1",
        "accent": "#f0883e",
        "empty": "#151b23",
        "gap": "#0d1117",
    },
    "light": {
        "bg": "#ffffff",
        "border": "#d1d9e0",
        "text": "#1f2328",
        "muted": "#59636e",
        "accent": "#bc4c00",
        "empty": "#f6f8fa",
        "gap": "#ffffff",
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


@dataclass(frozen=True)
class Challenge:
    start: date
    length_days: int
    project_name: str | None
    project_repo: str | None
    features: tuple[dict[str, Any], ...]

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Challenge":
        project = raw.get("project") or {}
        return cls(
            start=date.fromisoformat(raw["start_date"]),
            length_days=int(raw["length_days"]),
            project_name=project.get("name"),
            project_repo=project.get("repo"),
            features=tuple(raw.get("features") or ()),
        )

    def day(self, today: date) -> int:
        """Day number of the challenge, clamped to 0..length_days."""
        elapsed = (today - self.start).days + 1
        return max(0, min(self.length_days, elapsed))

    def shipped(self) -> int:
        return sum(1 for f in self.features if f.get("status") == "shipped")


@dataclass(frozen=True)
class Profile:
    name: str
    tagline: str
    challenge: Challenge

    @classmethod
    def load(cls, path: Path) -> "Profile":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(name=raw["name"], tagline=raw["tagline"], challenge=Challenge.from_dict(raw["challenge"]))


# --------------------------------------------------------------------------- #
# GitHub API
# --------------------------------------------------------------------------- #
GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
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


def render_feature_log(challenge: Challenge) -> str:
    if not challenge.features:
        return "Nothing shipped yet. Day 1 is for choosing the project and planning its first feature."
    rows = ["| # | Feature | Status | Date |", "|:-:|---|---|---|"]
    for index, feature in enumerate(challenge.features, start=1):
        name = str(feature.get("name", "")).replace("|", "\\|")
        if feature.get("pr"):
            name = f"[{name}]({feature['pr']})"
        rows.append(f"| {index} | {name} | {feature.get('status', '')} | {feature.get('date', '')} |")
    return "\n".join(rows)


def render_project_line(challenge: Challenge) -> str:
    if not challenge.project_name:
        return "**Project:** not chosen yet."
    name = escape(challenge.project_name)
    if challenge.project_repo:
        name = f"[{name}]({challenge.project_repo})"
    return f"**Project:** {name}"


def replace_section(text: str, name: str, content: str) -> str:
    pattern = re.compile(rf"(<!-- {name}:START -->)(.*?)(<!-- {name}:END -->)", re.DOTALL)
    if not pattern.search(text):
        raise ValueError(f"README is missing the {name} markers")
    return pattern.sub(lambda m: f"{m.group(1)}\n{content}\n{m.group(3)}", text, count=1)


# --------------------------------------------------------------------------- #
# SVG images
# --------------------------------------------------------------------------- #
def _svg(width: int, height: int, t: dict[str, str], title: str, inner: str) -> str:
    style = (
        f"<style>text {{ font-family: {FONT}; }} "
        f".num {{ font-variant-numeric: tabular-nums; }}</style>"
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">\n'
        f"<title>{escape(title)}</title>\n{style}\n"
        f'<rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="10" '
        f'fill="{t["bg"]}" stroke="{t["border"]}"/>\n{inner}\n</svg>\n'
    )


def challenge_status(challenge: Challenge, today: date) -> str:
    n = challenge.length_days
    if today < challenge.start:
        return f"Starts in {(challenge.start - today).days} days"
    if today >= date.fromordinal(challenge.start.toordinal() + n):
        return f"Finished, {n} of {n} days"
    return f"Day {challenge.day(today)} of {n}"


def render_header_svg(profile: Profile, today: date, theme: str) -> str:
    t = THEMES[theme]
    ch = profile.challenge
    width, height = 1000, 232
    day = ch.day(today)
    status = challenge_status(ch, today)
    project = ch.project_name or "project not chosen yet"
    shipped = ch.shipped()

    cell, gap, x0, y0 = 22, 6, 40, 172
    cells = []
    for i in range(ch.length_days):
        x = x0 + i * (cell + gap)
        if i < day:
            cells.append(f'<rect x="{x}" y="{y0}" width="{cell}" height="{cell}" rx="4" fill="{t["accent"]}"/>')
        else:
            cells.append(
                f'<rect x="{x + .5}" y="{y0 + .5}" width="{cell - 1}" height="{cell - 1}" rx="4" '
                f'fill="{t["empty"]}" stroke="{t["border"]}"/>'
            )

    inner = f"""
<text x="40" y="76" font-size="40" font-weight="700" fill="{t['text']}">{escape(profile.name)}</text>
<text x="40" y="112" font-size="18" fill="{t['muted']}">{escape(profile.tagline)}</text>
<text x="40" y="158" font-size="15" fill="{t['muted']}"><tspan class="num" font-weight="600" fill="{t['accent']}">{escape(status)}</tspan>  ·  {escape(project)}  ·  <tspan class="num">{shipped}</tspan> feature{'s' if shipped != 1 else ''} shipped</text>
<g>{''.join(cells)}</g>
"""
    title = f"{profile.name}. {profile.tagline} {status}."
    return _svg(width, height, t, title, inner)


def render_stats_svg(stats: ProfileStats, theme: str) -> str:
    t = THEMES[theme]
    width, height = 410, 176
    items = [
        ("contributions in the last year", stats.contributions_year),
        ("public repositories", stats.public_repos),
        ("day streak right now", stats.current_streak),
        ("longest streak this year", stats.longest_streak),
    ]
    cells = []
    for i, (label, value) in enumerate(items):
        col, row = i % 2, i // 2
        x, y = 28 + col * 190, 80 + row * 64
        cells.append(
            f'<text class="num" x="{x}" y="{y}" font-size="28" font-weight="600" fill="{t["text"]}">{value:,}</text>'
            f'<text x="{x}" y="{y + 20}" font-size="13" fill="{t["muted"]}">{escape(label)}</text>'
        )
    inner = f'<text x="28" y="36" font-size="14" font-weight="600" fill="{t["text"]}">Public activity</text>\n' + "\n".join(cells)
    return _svg(width, height, t, "Public GitHub activity", inner)


def render_languages_svg(stats: ProfileStats, theme: str) -> str:
    t = THEMES[theme]
    width, height = 410, 176
    total = sum(lang.size for lang in stats.languages) or 1
    bar_x, bar_y, bar_w, bar_h = 28, 52, width - 56, 10
    segments, legend, cursor = [], [], 0.0
    for i, lang in enumerate(stats.languages):
        share = lang.size / total
        seg_w = bar_w * share
        # Language colours are GitHub's linguist colours, which readers already know.
        segments.append(
            f'<rect x="{bar_x + cursor:.1f}" y="{bar_y}" width="{seg_w:.1f}" height="{bar_h}" fill="{escape(lang.color)}"/>'
        )
        cursor += seg_w
        if 0 < i:  # a thin gap keeps neighbours with similar colours apart
            segments.append(f'<rect x="{bar_x + cursor - seg_w - 1:.1f}" y="{bar_y}" width="2" height="{bar_h}" fill="{t["gap"]}"/>')
        col, row = i % 2, i // 2
        x, y = 28 + col * 190, 92 + row * 24
        legend.append(
            f'<circle cx="{x + 5}" cy="{y - 4}" r="5" fill="{escape(lang.color)}"/>'
            f'<text x="{x + 16}" y="{y}" font-size="13" fill="{t["text"]}">{escape(lang.name)}</text>'
            f'<text class="num" x="{x + 168}" y="{y}" font-size="13" fill="{t["muted"]}" text-anchor="end">{share * 100:.1f}%</text>'
        )
    if not stats.languages:
        legend.append(f'<text x="28" y="92" font-size="13" fill="{t["muted"]}">No public code yet</text>')
    inner = f"""
<text x="28" y="36" font-size="14" font-weight="600" fill="{t['text']}">Languages in public code</text>
<clipPath id="r"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="5"/></clipPath>
<g clip-path="url(#r)"><rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" fill="{t['empty']}"/>{''.join(segments)}</g>
{''.join(legend)}
<text x="28" y="{height - 16}" font-size="12" fill="{t['muted']}">By code size. Notebooks left out.</text>
"""
    return _svg(width, height, t, "Languages in public code", inner)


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

    changed = []
    out = ROOT / "assets" / "generated"
    for theme in THEMES:
        for name, svg in (
            (f"header-{theme}.svg", render_header_svg(profile, args.today, theme)),
            (f"stats-{theme}.svg", render_stats_svg(stats, theme)),
            (f"languages-{theme}.svg", render_languages_svg(stats, theme)),
        ):
            if write_if_changed(out / name, svg):
                changed.append(name)

    readme_path = ROOT / "README.md"
    readme = readme_path.read_text(encoding="utf-8")
    readme = replace_section(readme, "PROJECT", render_project_line(profile.challenge))
    readme = replace_section(readme, "CHALLENGE_LOG", render_feature_log(profile.challenge))
    readme = replace_section(readme, "ACTIVITY", "\n".join(activity))
    readme = replace_section(readme, "UPDATED", f"<sub>Refreshed {args.today.isoformat()} by a GitHub Action in this repo.</sub>")
    if write_if_changed(readme_path, readme):
        changed.append("README.md")

    print("changed: " + (", ".join(changed) if changed else "nothing"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
