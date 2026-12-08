import json
from pathlib import Path
from decimal import Decimal
from tempfile import TemporaryDirectory
import unittest

from historical_demo.build import DATA, package
from historical_demo.data import FLEX, KICKS, OFFENSE, POSITIONS, game_points, give_ranks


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

    def test_packaged_historical_pages_have_no_external_assets(self):
        with TemporaryDirectory() as temp:
            destination=Path(temp)/"historical"
            package(destination)
            self.assertEqual({file.name for file in destination.iterdir()},
                             {"index.html","charts.html","injuries.html","afc-west.html","sources.html",
                              "style.css","view.js","week09.json"})
            for file in destination.glob("*.html"):
                content=file.read_text(encoding="utf-8")
                self.assertNotIn('src="http',content)
                self.assertNotIn('FantasyPros',content)
                self.assertNotIn('Draft Sharks',content)
