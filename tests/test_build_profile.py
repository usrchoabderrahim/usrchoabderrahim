"""Unit tests for the pure parts of scripts/build_profile.py (no network)."""

from __future__ import annotations

import sys
import unittest
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_profile as bp  # noqa: E402


def make_challenge(**overrides):
    base = dict(
        title="30-Day AI Engineer Challenge",
        start=date(2026, 12, 1),
        length_days=30,
        project_name="Demo",
        project_repo=None,
        pitch="pitch",
        features=(),
    )
    base.update(overrides)
    return bp.Challenge(**base)


def days_from(start: date, counts: list[int]) -> list[tuple[date, int]]:
    return [(start + timedelta(days=i), c) for i, c in enumerate(counts)]


class StreakTests(unittest.TestCase):
    def test_empty_calendar(self):
        self.assertEqual(bp.compute_streaks([], date(2026, 12, 1)), (0, 0))

    def test_current_streak_ends_today(self):
        start = date(2026, 11, 25)
        days = days_from(start, [1, 0, 2, 3, 1, 4, 1])  # last day = Dec 1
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

    def test_shipped_counts_only_shipped(self):
        c = make_challenge(features=({"status": "shipped"}, {"status": "building"}, {"status": "shipped"}))
        self.assertEqual(c.shipped(), 2)

    def test_load_reads_repo_config(self):
        c = bp.Challenge.load(bp.ROOT / "challenge.json")
        self.assertGreater(c.length_days, 0)

    def test_feature_log_escapes_pipes(self):
        c = make_challenge(features=({"name": "a | b", "status": "shipped", "date": "2026-12-02"},))
        log = bp.render_feature_log(c)
        self.assertIn("a \\| b", log)
        self.assertIn("✅ shipped", log)

    def test_feature_log_empty(self):
        self.assertIn("No features yet", bp.render_feature_log(make_challenge()))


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
        self.assertIn("Pushed 3 commits to", lines[0])
        self.assertIn("Created", lines[1])

    def test_push_without_size(self):
        lines = bp.summarize_events([self.event("PushEvent")])
        self.assertIn("Pushed [app]", lines[0])

    def test_closed_unmerged_pr_is_skipped(self):
        events = [self.event("PullRequestEvent", action="closed", number=4, pull_request={"merged": False})]
        self.assertEqual(bp.summarize_events(events), [])

    def test_limit(self):
        events = [self.event("PushEvent", repo=f"u/r{i}", size=1) for i in range(10)]
        self.assertEqual(len(bp.summarize_events(events, limit=6)), 6)


class ReadmeTests(unittest.TestCase):
    def test_replace_section(self):
        text = "a\n<!-- X:START -->\nold\n<!-- X:END -->\nb"
        self.assertEqual(bp.replace_section(text, "X", "new"), "a\n<!-- X:START -->\nnew\n<!-- X:END -->\nb")

    def test_replace_section_handles_backslashes(self):
        text = "<!-- X:START --><!-- X:END -->"
        self.assertIn(r"a \| b", bp.replace_section(text, "X", r"a \| b"))

    def test_missing_markers_raise(self):
        with self.assertRaises(ValueError):
            bp.replace_section("nothing here", "X", "new")

    def test_readme_has_all_markers(self):
        readme = (bp.ROOT / "README.md").read_text(encoding="utf-8")
        for name in ("CHALLENGE_LOG", "ACTIVITY", "UPDATED"):
            self.assertIn(f"<!-- {name}:START -->", readme)
            self.assertIn(f"<!-- {name}:END -->", readme)


class SvgTests(unittest.TestCase):
    stats = bp.ProfileStats(
        public_repos=12,
        followers=5,
        stars=3,
        contributions_year=420,
        current_streak=4,
        longest_streak=9,
        languages=(bp.Language("Python", "#3572A5", 900), bp.Language("C<&>", "#000", 100)),
    )

    def assert_valid_svg(self, svg: str):
        root = ET.fromstring(svg)
        self.assertTrue(root.tag.endswith("svg"))

    def test_all_cards_are_valid_xml_in_both_themes(self):
        challenge = make_challenge(project_name="RAG <&> agents", pitch="a & b")
        for theme in bp.THEMES:
            self.assert_valid_svg(bp.render_challenge_svg(challenge, date(2026, 12, 5), theme))
            self.assert_valid_svg(bp.render_stats_svg(self.stats, theme))
            self.assert_valid_svg(bp.render_languages_svg(self.stats, theme))

    def test_challenge_headlines(self):
        c = make_challenge()
        self.assertIn("Starts in 3 days", bp.render_challenge_svg(c, date(2026, 11, 28), "dark"))
        self.assertIn("Day 5 / 30", bp.render_challenge_svg(c, date(2026, 12, 5), "dark"))
        self.assertIn("Completed", bp.render_challenge_svg(c, date(2027, 1, 15), "dark"))

    def test_language_aggregation_skips_notebooks(self):
        repos = [
            {"languages": {"edges": [
                {"size": 10, "node": {"name": "Python", "color": "#3572A5"}},
                {"size": 999, "node": {"name": "Jupyter Notebook", "color": "#DA5B0B"}},
            ]}},
            {"languages": {"edges": [{"size": 5, "node": {"name": "Python", "color": "#3572A5"}}]}},
        ]
        langs = bp.aggregate_languages(repos)
        self.assertEqual([(l.name, l.size) for l in langs], [("Python", 15)])


if __name__ == "__main__":
    unittest.main()
