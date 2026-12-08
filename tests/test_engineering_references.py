"""Offline checks for the source contracts surfaced in the engineering walkthrough."""
from types import SimpleNamespace
import unittest

from data_pipelines.weekly_performance.scoring import ValidationHold
from data_pipelines.weekly_performance.sources import routes
from data_pipelines.weekly_performance.terminal import CONTEXT, require_context, require_slate
from orchestration.reference.source_readiness import coverage


class SourceReadinessTests(unittest.TestCase):
    def test_requires_all_scheduled_team_inputs_and_final_score(self):
        season, week = 2026, 4
        context = {"season": str(season), "week": str(week), "game_id": "fixture-game"}
        games = [dict(context, home_team="DEN", away_team="KC", home_score="20", away_score="21")]
        teams = [dict(context, team=team) for team in ("DEN", "KC")]
        files = {
            "schedules.csv": games,
            "stats_player_week_2026.csv": teams,
            "stats_team_week_2026.csv": teams,
            "pbp_2026.csv.gz": [context],
            "snap_counts_2026.csv": teams,
        }
        stub = SimpleNamespace(rows=files.__getitem__)
        self.assertTrue(coverage(stub, season, week)["coverage_complete"])

        files["snap_counts_2026.csv"] = teams[:1]
        games[0]["home_score"] = ""
        result = coverage(stub, season, week)
        self.assertFalse(result["coverage_complete"])
        self.assertEqual([("fixture-game", "KC")], result["missing"]["snap_team_games"])
        self.assertEqual(["fixture-game"], result["missing"]["unfinished_games"])

    def test_terminal_context_binds_complete_final_regular_season(self):
        require_context(dict(CONTEXT), 2026, 18)
        with self.assertRaises(ValidationHold):
            require_context(dict(CONTEXT, statistical_cutoff=17), 2026, 18)

        teams = [f"FIX{i}" for i in range(32)]
        games = [
            {"season": "2026", "week": "18", "game_type": "REG", "game_id": f"game-{i}",
             "home_team": teams[i], "away_team": teams[i+16], "home_score": "20", "away_score": "17"}
            for i in range(16)
        ]
        source = SimpleNamespace(manifest={"files": dict.fromkeys(routes(2026))}, rows=lambda _: games)
        require_slate(source, teams, 2026)
        games[-1]["away_score"] = ""
        with self.assertRaisesRegex(ValidationHold, "all 16 final"):
            require_slate(source, teams, 2026)
