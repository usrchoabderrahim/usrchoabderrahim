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


def make_challenge(**overrides):
    base = dict(start=date(2026, 12, 1), length_days=30, project_name=None, project_repo=None, features=())
    base.update(overrides)
    return bp.Challenge(**base)


def make_profile(**challenge_overrides):
    return bp.Profile(name="Test Name", tagline="A tagline", challenge=make_challenge(**challenge_overrides))


def days_from(start: date, counts: list[int]) -> list[tuple[date, int]]:
    return [(start + timedelta(days=i), c) for i, c in enumerate(counts)]


class StreakTests(unittest.TestCase):
    def test_empty_calendar(self):
        self.assertEqual(bp.compute_streaks([], date(2026, 12, 1)), (0, 0))

    def test_current_streak_ends_today(self):
        days = days_from(date(2026, 11, 25), [1, 0, 2, 3, 1, 4, 1])  # last day = Dec 1
        self.assertEqual(bp.compute_streaks(days, date(2026, 12, 1)), (5, 5))

    def test_empty_today_does_not_break_streak(self):
        days = days_from(date(2026, 11, 28), [1, 1, 1, 0])
        self.assertEqual(bp.compute_streaks(days, date(2026, 12, 1)), (3, 3))

    def test_gap_resets_current_but_keeps_longest(self):
        days = days_from(date(2026, 11, 22), [1, 1, 1, 1, 0, 0, 1, 1, 0, 0])
        self.assertEqual(bp.compute_streaks(days, date(2026, 12, 1)), (0, 4))

    def test_future_days_are_ignored(self):
        days = days_from(date(2026, 11, 30), [1, 1, 5])
        self.assertEqual(bp.compute_streaks(days, date(2026, 12, 1)), (2, 2))


class ChallengeTests(unittest.TestCase):
    def test_day_is_clamped(self):
        c = make_challenge()
        self.assertEqual(c.day(date(2026, 11, 20)), 0)
        self.assertEqual(c.day(date(2026, 12, 1)), 1)
        self.assertEqual(c.day(date(2026, 12, 15)), 15)
        self.assertEqual(c.day(date(2027, 3, 1)), 30)

    def test_status_text(self):
        c = make_challenge()
        self.assertEqual(bp.challenge_status(c, date(2026, 11, 28)), "Starts in 3 days")
        self.assertEqual(bp.challenge_status(c, date(2026, 12, 1)), "Day 1 of 30")
        self.assertEqual(bp.challenge_status(c, date(2026, 12, 30)), "Day 30 of 30")
        self.assertEqual(bp.challenge_status(c, date(2026, 12, 31)), "Finished, 30 of 30 days")

    def test_shipped_counts_only_shipped(self):
        c = make_challenge(features=({"status": "shipped"}, {"status": "building"}, {"status": "shipped"}))
        self.assertEqual(c.shipped(), 2)

    def test_load_reads_repo_config(self):
        profile = bp.Profile.load(bp.ROOT / "profile.json")
        self.assertTrue(profile.name)
        self.assertGreater(profile.challenge.length_days, 0)

    def test_feature_log_escapes_pipes(self):
        c = make_challenge(features=({"name": "a | b", "status": "shipped", "date": "2026-12-02"},))
        log = bp.render_feature_log(c)
        self.assertIn("a \\| b", log)
        self.assertIn("| shipped |", log)

    def test_feature_log_empty(self):
        self.assertIn("Nothing shipped yet", bp.render_feature_log(make_challenge()))

    def test_status_line(self):
        self.assertEqual(
            bp.render_status_line(make_challenge(), date(2026, 12, 1)),
            "**Day 1 of 30** · project not chosen yet · 0 features shipped",
        )
        line = bp.render_status_line(
            make_challenge(project_name="DocQA", project_repo="https://github.com/u/docqa", features=({"status": "shipped"},)),
            date(2026, 12, 3),
        )
        self.assertEqual(line, "**Day 3 of 30** · [DocQA](https://github.com/u/docqa) · 1 feature shipped")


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
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "- 2026-12-01 · Pushed 3 commits to [app](https://github.com/usrchoabderrahim/app)")
        self.assertIn("Created", lines[1])

    def test_push_without_size(self):
        lines = bp.summarize_events([self.event("PushEvent")])
        self.assertIn("Pushed to [app]", lines[0])

    def test_closed_unmerged_pr_is_skipped(self):
        events = [self.event("PullRequestEvent", action="closed", number=4, pull_request={"merged": False})]
        self.assertEqual(bp.summarize_events(events), [])

    def test_limit(self):
        events = [self.event("PushEvent", repo=f"u/r{i}", size=1) for i in range(10)]
        self.assertEqual(len(bp.summarize_events(events, limit=6)), 6)


class ReadmeTests(unittest.TestCase):
    readme = (bp.ROOT / "README.md").read_text(encoding="utf-8")

    def test_replace_section(self):
        text = "a\n<!-- X:START -->\nold\n<!-- X:END -->\nb"
        self.assertEqual(bp.replace_section(text, "X", "new"), "a\n<!-- X:START -->\nnew\n<!-- X:END -->\nb")

    def test_replace_section_handles_backslashes(self):
        self.assertIn(r"a \| b", bp.replace_section("<!-- X:START --><!-- X:END -->", "X", r"a \| b"))

    def test_missing_markers_raise(self):
        with self.assertRaises(ValueError):
            bp.replace_section("nothing here", "X", "new")

    def test_readme_has_all_markers(self):
        for name in ("TAGLINE", "STATUS", "CHALLENGE_LOG", "STATS", "LANGUAGES", "ACTIVITY", "UPDATED"):
            self.assertIn(f"<!-- {name}:START -->", self.readme)
            self.assertIn(f"<!-- {name}:END -->", self.readme)

    def test_readme_has_no_em_dash_or_emoji(self):
        self.assertNotIn("—", self.readme)
        self.assertIsNone(re.search(r"[\U0001F300-\U0001FAFF☀-➿]", self.readme))


class OutputTests(unittest.TestCase):
    stats = bp.ProfileStats(
        public_repos=12,
        contributions_year=4200,
        current_streak=4,
        longest_streak=9,
        languages=(bp.Language("Python", "#3572A5", 900), bp.Language("C<&>", "#000", 100), bp.Language("Tiny", "#111", 1)),
    )

    def test_stats_and_language_lines(self):
        self.assertEqual(
            bp.render_stats_line(self.stats),
            "4,200 contributions in the last year · 12 public repositories · 4-day streak right now (longest this year: 9)",
        )
        self.assertEqual(
            bp.render_languages_line(self.stats),
            "Languages in public code, by size: Python 90%, C<&> 10%. Notebooks left out.",
        )

    def test_images_are_valid_xml(self):
        profile = bp.Profile(name="A <&> B", tagline="x", challenge=make_challenge())
        for theme in bp.THEMES:
            ET.fromstring(bp.render_header_svg(profile, date(2026, 12, 5), theme))
        ET.fromstring(bp.render_language_bar_svg(self.stats))

    def test_header_fills_one_cell_per_day(self):
        svg = bp.render_header_svg(make_profile(), date(2026, 12, 5), "dark")
        self.assertEqual(svg.count(f'fill="{bp.THEMES["dark"]["accent"]}"/>'), 5)
        self.assertEqual(svg.count("<rect"), 30)

    def test_images_hold_no_body_text_and_no_animation(self):
        header = bp.render_header_svg(make_profile(), date(2026, 12, 5), "light")
        bar = bp.render_language_bar_svg(self.stats)
        self.assertEqual(header.count("<text"), 1)  # the name only
        self.assertNotIn("<text", bar)
        for svg in (header, bar):
            self.assertNotIn("animation", svg)
            self.assertNotIn("<animate", svg)

    def test_language_bar_skips_slivers(self):
        self.assertEqual(bp.render_language_bar_svg(self.stats).count("<rect"), 2)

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
