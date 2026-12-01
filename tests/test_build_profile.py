"""Unit tests for the pure parts of scripts/build_profile.py (no network)."""

from __future__ import annotations

import re
import sys
import unittest
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_profile as bp  # noqa: E402

TODAY = date(2026, 12, 1)


def make_profile(**overrides):
    base = dict(
        name="Test Name",
        role="AI engineer",
        tagline="Builds things & ships <them>.",
        pipeline=("Data", "Retrieval", "Agents", "Evals"),
        stack=tuple({"name": f"Stage {i}", "lines": ["a & b", "c"]} for i in range(6)),
        building_name=None,
        building_repo=None,
        shipping_log=(),
    )
    base.update(overrides)
    return bp.Profile(**base)


def make_stats(**overrides):
    base = dict(
        public_repos=12,
        contributions_year=4200,
        current_streak=4,
        longest_streak=9,
        languages=(bp.Language("Python", "#3572A5", 900), bp.Language("C<&>", "#000", 100), bp.Language("Tiny", "#111", 1)),
        recent_days=bp.last_days([(TODAY - timedelta(days=i), i % 4) for i in range(40)], TODAY),
        commits_recent=24,
        pull_requests_recent=9,
        repos_recent=3,
    )
    base.update(overrides)
    return bp.ProfileStats(**base)


def days_from(start: date, counts: list[int]) -> list[tuple[date, int]]:
    return [(start + timedelta(days=i), c) for i, c in enumerate(counts)]


class StreakTests(unittest.TestCase):
    def test_empty_calendar(self):
        self.assertEqual(bp.compute_streaks([], TODAY), (0, 0))

    def test_current_streak_ends_today(self):
        days = days_from(date(2026, 11, 25), [1, 0, 2, 3, 1, 4, 1])  # last day = Dec 1
        self.assertEqual(bp.compute_streaks(days, TODAY), (5, 5))

    def test_empty_today_does_not_break_streak(self):
        days = days_from(date(2026, 11, 28), [1, 1, 1, 0])
        self.assertEqual(bp.compute_streaks(days, TODAY), (3, 3))

    def test_gap_resets_current_but_keeps_longest(self):
        days = days_from(date(2026, 11, 22), [1, 1, 1, 1, 0, 0, 1, 1, 0, 0])
        self.assertEqual(bp.compute_streaks(days, TODAY), (0, 4))

    def test_future_days_are_ignored(self):
        days = days_from(date(2026, 11, 30), [1, 1, 5])
        self.assertEqual(bp.compute_streaks(days, TODAY), (2, 2))


class WindowTests(unittest.TestCase):
    def test_last_days_fills_gaps_and_ends_today(self):
        window = bp.last_days([(TODAY, 3)], TODAY, n=5)
        self.assertEqual(len(window), 5)
        self.assertEqual(window[-1], (TODAY, 3))
        self.assertEqual(window[0], (TODAY - timedelta(days=4), 0))

    def test_intensity_levels(self):
        self.assertEqual(bp.intensity_levels([0, 0]), [0, 0])
        self.assertEqual(bp.intensity_levels([0, 1, 5, 10]), [0, 1, 2, 4])

    def test_shipped_counts_only_the_window(self):
        profile = make_profile(shipping_log=({"date": "2026-11-30"}, {"date": "2026-10-01"}))
        self.assertEqual(profile.shipped_since(bp.window_start(TODAY)), 1)


class ConfigTests(unittest.TestCase):
    def test_repo_profile_loads(self):
        profile = bp.Profile.load(bp.ROOT / "profile.json")
        self.assertTrue(profile.name)
        self.assertGreaterEqual(len(profile.pipeline), 3)


class MarkdownTests(unittest.TestCase):
    readme = (bp.ROOT / "README.md").read_text(encoding="utf-8")

    def test_shipping_log_empty_and_filled(self):
        self.assertIn("Every feature I ship", bp.render_shipping_log(make_profile()))
        log = bp.render_shipping_log(make_profile(shipping_log=(
            {"date": "2026-12-02", "name": "a | b", "pr": "https://github.com/u/r/pull/1", "project": "R", "repo": "https://github.com/u/r"},
            {"date": "2026-12-05", "name": "later", "project": "R"},
        )))
        rows = log.splitlines()
        self.assertTrue(rows[2].startswith("| 2026-12-05"))  # newest first
        self.assertIn("[a \\| b](https://github.com/u/r/pull/1)", log)

    def test_stats_and_language_lines(self):
        stats = make_stats()
        self.assertEqual(
            bp.render_stats_line(stats),
            "4,200 contributions in the last year · 12 public repositories · 4-day streak right now (longest this year: 9)",
        )
        self.assertEqual(
            bp.render_languages_line(stats),
            "Languages in public code, by size: Python 90%, C<&> 10%. Notebooks left out.",
        )

    def test_replace_section(self):
        text = "a\n<!-- X:START -->\nold\n<!-- X:END -->\nb"
        self.assertEqual(bp.replace_section(text, "X", "new"), "a\n<!-- X:START -->\nnew\n<!-- X:END -->\nb")
        self.assertIn(r"a \| b", bp.replace_section("<!-- X:START --><!-- X:END -->", "X", r"a \| b"))
        with self.assertRaises(ValueError):
            bp.replace_section("nothing here", "X", "new")

    def test_readme_has_all_markers_and_no_em_dash(self):
        for name in ("SHIPPING_LOG", "STATS", "LANGUAGES", "ACTIVITY", "UPDATED"):
            self.assertIn(f"<!-- {name}:START -->", self.readme)
            self.assertIn(f"<!-- {name}:END -->", self.readme)
        self.assertNotIn("—", self.readme)

    def test_every_generated_image_in_readme_is_produced(self):
        produced = {"languages.svg"} | {
            f"{kind}-{theme}{suffix}.svg" for kind in ("hero", "shipping", "stack") for theme in bp.THEMES for suffix in ("", "-phone")
        }
        referenced = set(re.findall(r"assets/generated/([\w.-]+\.svg)", self.readme))
        self.assertTrue(referenced)
        self.assertLessEqual(referenced, produced)


class EventTests(unittest.TestCase):
    def event(self, kind, repo="usrchoabderrahim/app", **payload):
        return {"type": kind, "repo": {"name": repo}, "payload": payload, "created_at": "2026-12-01T10:00:00Z"}

    def test_dedupes_and_excludes_profile_repo(self):
        events = [
            self.event("PushEvent", size=3),
            self.event("PushEvent", size=1),
            self.event("PushEvent", repo="usrchoabderrahim/usrchoabderrahim", size=1),
            self.event("CreateEvent", ref_type="repository"),
            self.event("WatchEvent"),
        ]
        lines = bp.summarize_events(events)
        self.assertEqual(lines[0], "- 2026-12-01 · Pushed 3 commits to [app](https://github.com/usrchoabderrahim/app)")
        self.assertEqual(len(lines), 2)

    def test_closed_unmerged_pr_is_skipped(self):
        events = [self.event("PullRequestEvent", action="closed", number=4, pull_request={"merged": False})]
        self.assertEqual(bp.summarize_events(events), [])

    def test_limit(self):
        events = [self.event("PushEvent", repo=f"u/r{i}", size=1) for i in range(10)]
        self.assertEqual(len(bp.summarize_events(events, limit=6)), 6)


class ImageTests(unittest.TestCase):
    def all_images(self, profile=None, stats=None):
        profile, stats = profile or make_profile(), stats or make_stats()
        for theme in bp.THEMES:
            for phone in (False, True):
                yield bp.render_hero_svg(profile, theme, phone)
                yield bp.render_shipping_svg(profile, stats, TODAY, theme, phone)
                yield bp.render_stack_svg(profile, theme, phone)
        yield bp.render_language_bar_svg(stats)

    def test_images_are_valid_xml_even_with_markup_in_text(self):
        profile = make_profile(name="A <&> B", building_name="R&D <bot>")
        for svg in self.all_images(profile):
            ET.fromstring(svg)

    def test_hero_shows_every_pipeline_stage(self):
        profile = make_profile()
        for phone in (False, True):
            svg = bp.render_hero_svg(profile, "dark", phone)
            for stage in profile.pipeline:
                self.assertIn(f">{stage}</text>", svg)

    def test_shipping_card_numbers_and_one_cell_per_day(self):
        stats = make_stats()
        svg = bp.render_shipping_svg(make_profile(), stats, TODAY, "light")
        for value in ("24", "9", "3"):
            self.assertIn(f">{value}</text>", svg)
        cells = re.findall(r'<rect x="[\d.]+" y="\d+" width="[\d.]+" height="[\d.]+" rx="3"', svg)
        self.assertEqual(len(cells), bp.WINDOW_DAYS)
        self.assertIn("Nov 2", svg)
        self.assertIn("Dec 1", svg)

    def test_stack_shows_every_stage_with_one_connector_between_each(self):
        profile = make_profile()
        for phone in (False, True):
            svg = bp.render_stack_svg(profile, "light", phone)
            for stage in profile.stack:
                self.assertIn(f">{stage['name']}</text>", svg)
            self.assertEqual(svg.count('class="flow"'), len(profile.stack) - 1)

    def test_building_line_only_when_set(self):
        self.assertNotIn("Now building", bp.render_shipping_svg(make_profile(), make_stats(), TODAY, "dark"))
        svg = bp.render_shipping_svg(make_profile(building_name="DocQA"), make_stats(), TODAY, "dark")
        self.assertIn("DocQA", svg)

    def test_only_the_hero_moves_and_it_respects_reduced_motion(self):
        profile, stats = make_profile(), make_stats()
        for theme in bp.THEMES:
            hero = bp.render_hero_svg(profile, theme)
            self.assertIn("prefers-reduced-motion", hero)
            self.assertNotIn("<animate", hero)
            self.assertNotIn("animation", bp.render_shipping_svg(profile, stats, TODAY, theme))
        self.assertNotIn("animation", bp.render_language_bar_svg(stats))

    def test_language_bar_skips_slivers_and_text(self):
        bar = bp.render_language_bar_svg(make_stats())
        self.assertEqual(bar.count("<rect"), 2)
        self.assertNotIn("<text", bar)

    def test_language_aggregation_skips_notebooks(self):
        repos = [
            {"languages": {"edges": [
                {"size": 10, "node": {"name": "Python", "color": "#3572A5"}},
                {"size": 999, "node": {"name": "Jupyter Notebook", "color": "#DA5B0B"}},
            ]}},
            {"languages": {"edges": [{"size": 5, "node": {"name": "Python", "color": "#3572A5"}}]}},
        ]
        self.assertEqual([(lang.name, lang.size) for lang in bp.aggregate_languages(repos)], [("Python", 15)])


if __name__ == "__main__":
    unittest.main()
