"""Synthetic regression tests for the public portfolio paths."""
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from data_pipelines.defense_vs_position.calculations import calculate as defense_summary
from data_pipelines.player_usage.calculations import usage_identity, window_counts
from data_pipelines.shared.metrics import ADDITIVE
from data_pipelines.weekly_performance.scoring import DEFENSE, OFFENSE, ValidationHold, dst_score, player_score
from demo import build as demo
from demo.fixtures import scored_appearances, target_plays
from player_profiles.id_map import Ledger
from weekly_fantasy_charts.fantasy_charts.calculations import summarize
from weekly_fantasy_charts.fantasy_charts import publication


class AnalyticsTests(unittest.TestCase):
    def test_full_ppr_scoring_preserves_component_ledger(self):
        line = next(scored_appearances())
        self.assertEqual(line["actual"], Decimal("23.6"))
        self.assertEqual(line["ledger"]["rec_yds"]["points"], "9.6")

    def test_missing_scoring_stat_is_held(self):
        stats = dict.fromkeys(OFFENSE, 0)
        del stats["rec_rec"]
        with self.assertRaises(ValidationHold):
            player_score(stats)

    def test_dst_conversion_and_points_allowed_have_separate_credits(self):
        stats = dict.fromkeys(DEFENSE, 0)
        stats["sacks"] = 1
        points, ledger = dst_score(stats, 13, conversion_returns=1)
        self.assertEqual(points, Decimal("7"))
        self.assertEqual(ledger["defensive_conversion_returns"]["points"], "2")
        self.assertEqual(ledger["points_allowed"]["points"], "4")

    def test_usage_identity_links_only_the_verified_provider_id(self):
        entity = "athlete:11111111-1111-4111-8111-111111111111"
        ledger = Ledger("2026-09-30T00:00:00Z")
        ledger.add(entity, "gsis", "00-0000001", {"fixture": "synthetic"})
        ledger.add(entity, "espn_athlete", "90901", {"fixture": "synthetic"})
        evidence = {"bindings": ledger.ordered()}
        self.assertEqual(usage_identity(evidence, "00-0000001", {"90901"}, 2026), (entity, "90901"))
        with self.assertRaisesRegex(ValidationHold, "contradict"):
            usage_identity(evidence, "00-0000001", {"90902"}, 2026)

    def test_projection_and_actuals_use_same_appearances(self):
        chart = summarize(scored_appearances(), "WR", historical_actuals_only=True)
        player = next(row for row in chart["players"] if row["player_id"] == "demo-04")
        self.assertEqual(player["matched_weeks"], [1, 3])
        self.assertEqual(player["projected"], Decimal("14"))
        self.assertEqual(player["actual"], Decimal("16.8"))

    def test_duplicate_appearance_is_rejected(self):
        appearance = next(scored_appearances())
        with self.assertRaisesRegex(ValueError, "Duplicate eligible player/week"):
            summarize([appearance, appearance], "WR")

    def test_target_windows_keep_credit_and_exclude_conversion(self):
        plays = target_plays()
        plays.append(dict(plays[0], play_id="extra", two_point_attempt="1"))
        counts, credited, missing = window_counts(plays)
        fox = counts["2026_01_OWS_FOX", "FOX", "demo-01"]
        self.assertEqual(dict(fox), {"targets": 7, "red_zone_targets": 4, "inside10_targets": 2})
        self.assertEqual(len(credited), 18)
        self.assertEqual(missing, [])

    def test_defense_window_uses_weighted_rates_and_zero_groups(self):
        games = {
            "game-a": {"home_team": "FOX", "away_team": "OWS", "week": 1},
            "game-b": {"home_team": "OWS", "away_team": "FOX", "week": 2},
        }
        usage = []
        for game_id, week, targets, yards in (("game-a", 1, 1, 15), ("game-b", 2, 3, 21)):
            row = dict.fromkeys(ADDITIVE, Decimal(0))
            row.update(game_id=game_id, week=week, position="WR", opponent_team="OWS",
                       team="FOX", targets=Decimal(targets), receiving_yards=Decimal(yards))
            usage.append(row)
        result = defense_summary(usage, games, season=2026, weeks=(1, 2))
        by_position = {row["position"]: row for row in result["summary"] if row["defense"] == "OWS"}
        self.assertEqual(by_position["WR"]["receiving_yards_per_target"], Decimal("9"))
        self.assertEqual(by_position["TE"]["targets"], Decimal(0))
        self.assertIsNone(by_position["TE"]["receiving_yards_per_target"])
        self.assertEqual(len(result["weekly"]), 16)
        self.assertEqual(result["conservation_checks"], len(ADDITIVE))


class DemoPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.root_patch = patch.object(publication, "PROJECT_ROOT", self.project)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.output = self.project / "week_03"

    def test_demo_package_is_hash_verified_and_versioned(self):
        with patch.object(demo, "OUTPUT", self.output):
            self.assertEqual(demo.build(), self.output / "current" / "index.html")
            demo.build()
        current = self.output / "current"
        manifest = json.loads((current / "render_manifest.json").read_bytes())
        self.assertEqual(manifest["version"], "v002")
        self.assertEqual(set(manifest["files_sha256"]), set(demo.EXPECTED))
        self.assertTrue((self.output / "v001" / "index.html").is_file())
        for name, digest in manifest["files_sha256"].items():
            self.assertEqual(sha256((current / name).read_bytes()).hexdigest(), digest)
            self.assertEqual((current / name).read_bytes(), (self.output / "v002" / name).read_bytes())
        self.assertIn("SYNTHETIC DATA", (current / "index.html").read_text(encoding="utf-8"))

    def test_failed_current_swap_restores_previous_generation(self):
        args = dict(project="synthetic", season=2026, week=3, expected=("report.txt",))
        with publication.staged_publication(self.output, **args) as stage:
            (stage / "report.txt").write_bytes(b"accepted")
        rename = publication._rename

        def fail_replacement(source, target):
            if source.name.startswith(".current_"):
                raise OSError("simulated current replacement failure")
            return rename(source, target)

        with patch.object(publication, "_rename", side_effect=fail_replacement):
            with self.assertRaisesRegex(OSError, "simulated current replacement"):
                with publication.staged_publication(self.output, **args) as stage:
                    (stage / "report.txt").write_bytes(b"new")
        self.assertEqual((self.output / "current" / "report.txt").read_bytes(), b"accepted")
        self.assertEqual({path.name for path in self.output.iterdir()}, {"current", "v001"})
