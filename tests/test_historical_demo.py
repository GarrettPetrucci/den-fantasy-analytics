import json
from pathlib import Path
from decimal import Decimal
from tempfile import TemporaryDirectory
import unittest

from historical_demo.build import DATA, package
from historical_demo.data import FLEX, KICKS, OFFENSE, POSITIONS, game_points, give_ranks
from historical_demo.native_rankings import snapshot
from historical_demo.portraits import load as load_portraits


class HistoricalSnapshotTests(unittest.TestCase):
    def test_offense_and_kicking_are_independent_of_provider_totals(self):
        offense = dict.fromkeys(OFFENSE, "0")
        offense.update(position="WR", receptions="5", receiving_yards="52", receiving_tds="1",
                       fantasy_points_ppr="999999")
        self.assertEqual(Decimal("16.2"), game_points(offense))
        kicker = dict.fromkeys(KICKS, "0")
        kicker.update(position="K")
        self.assertIsNone(game_points(kicker))
        kicker.update(fg_att="2", fg_made_30_39="1", fg_made_50_59="1", pat_att="1", pat_made="1")
        self.assertEqual(Decimal("9"), game_points(kicker))

    def test_exact_ties_use_competition_ranks(self):
        players = [{"id":key, "baseline":Decimal(score)} for key,score in (("a","10.50"),("b","10.5"),("c","10.49"))]
        give_ranks(players,"rank")
        self.assertEqual([p["rank"] for p in players],[1,1,3])

    def test_reviewed_export_has_only_completed_appearances(self):
        data = json.loads(DATA.read_bytes())
        self.assertEqual(data["completed_games"]["8"],14)
        self.assertEqual(len(data["people"]), 502)
        self.assertTrue(all(1 <= len(p["history"]) <= 4 for p in data["people"]))
        self.assertTrue(any(len(p["history"]) < 4 for p in data["people"]))
        for p in data["people"]:
            self.assertIn(p["position"],POSITIONS)
            self.assertEqual("flex_rank" in p,p["position"] in FLEX)
            self.assertTrue(all(g["week"] <= 8 and g["position"] == p["position"] for g in p["history"]))
            self.assertEqual(len(p["history"]),len({g["game"] for g in p["history"]}))
            self.assertAlmostEqual(p["baseline"],sum(g["points"] for g in p["history"])/len(p["history"]))
            self.assertEqual(set(p),{"id","name","team","position","history","baseline","rank"} |
                             ({"flex_rank"} if p["position"] in FLEX else set()))

    def test_chart_references_use_only_strictly_earlier_games(self):
        data = json.loads(DATA.read_bytes())
        self.assertTrue(data["chart_matches"])
        keys = set()
        for row in data["chart_matches"]:
            with self.subTest(player=row["player_id"], week=row["week"]):
                key = (row["player_id"], row["week"])
                self.assertNotIn(key, keys)
                keys.add(key)
                self.assertIn(row["week"], range(5, 9))
                prior = row["reference"]
                self.assertIn(len(prior), (2, 3, 4))
                self.assertEqual(sorted({item["week"] for item in prior}), [item["week"] for item in prior])
                self.assertTrue(all(item["week"] < row["week"] for item in prior))
                self.assertAlmostEqual(row["projected"], sum(item["points"] for item in prior)/len(prior))

    def test_native_rankings_leave_provider_values_and_grades_empty(self):
        data = json.loads(DATA.read_bytes())
        result = snapshot(data)
        current = result["payload"]["blocks"]["ranking-data"]["periods"]["2026:9"]
        self.assertEqual(len(current["players"]), 502)
        self.assertEqual(current["tier_members"]["DST"], [])
        self.assertTrue(all(not p["source_points"] and not p["grades"] and p["espn_id"] is None
                            for p in current["players"]))
        eligible = load_portraits(data["people"])
        rank = snapshot(data, eligible)["payload"]["blocks"]["ranking-data"]
        self.assertEqual(rank["images"], {
            p["entity_id"]: "portraits/" + eligible[p["gsis_id"]]["file"]
            for p in current["players"] if p["gsis_id"] in eligible
        })

    def test_packaged_historical_pages_have_no_external_assets(self):
        with TemporaryDirectory() as temp:
            destination=Path(temp)/"historical"
            package(destination)
            self.assertEqual({file.name for file in destination.iterdir()},
                             {"index.html","charts.html","charts","injuries.html","afc-west.html","sources.html",
                              "portraits","photo-credits.html",
                              "style.css","view.js","week09.json"})
            for file in destination.glob("*.html"):
                content=file.read_text(encoding="utf-8")
                self.assertNotIn('src="http',content)
            self.assertIn('id="ranking-data"', (destination/"index.html").read_text(encoding="utf-8"))
            self.assertIn('Prior-game reference PPR/G', (destination/"charts"/"rb.html").read_text(encoding="utf-8"))
