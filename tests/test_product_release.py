from hashlib import sha256
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from den_fantasy_website.unified_dashboard_publication import DashboardPublication, PublicationHold
from den_fantasy_website import unified_dashboard_publication
from player_profiles.id_map import resolve
from product_demo import fixtures
from product_demo.build import build, committed_view
from product_demo.worker import run, receipt
from weekly_consensus_rankings import fantasypros_projections as fp, weekly_consensus
from weekly_injury_reports.official_nfl import parse_report
from weekly_injury_reports.official_team_practice import parse_team_practice_history


class ProductReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder=TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root=Path(folder.name)
        cls.preview=build(cls.root/"product")
        cls.owner=cls.preview.parent/"data"

    def test_consensus_uses_two_provider_inputs_and_distinct_missing_row(self):
        rows=weekly_consensus.csv_rows(self.owner/"consensus"/"source_comparison.csv")
        star=next(r for r in rows if r["Player Name"]==fixtures.FEATURED[0])
        self.assertEqual((star["FantasyPros Points"],star["Draft Sharks Points"],
                          star["Average Projected PPR Points"],star["PPR Rank"]),("21","22.2","21.6","1"))
        self.assertEqual(len(rows),72)
        self.assertEqual(sum(r["Point Source Count"]=="1" for r in rows),1)

    def test_identical_provider_duplicate_collapses_conflicting_duplicate_holds(self):
        players=[p for p in fixtures.roster() if p["position"]=="RB"]
        doc=fixtures.fantasypros_document("RB",players)
        self.assertEqual(len(fp.parse_page(doc,"RB",fixtures.SEASON,fixtures.WEEK)),12)
        data=fp.extract_dataset(doc)
        data["players"][-1]["r2p_pts"]="999"
        with self.assertRaisesRegex(fp.CollectorError,"conflicting records"):
            fp.parse_page("var ecrData="+json.dumps(data),"RB",fixtures.SEASON,fixtures.WEEK)

    def test_missing_provider_holds_before_publication(self):
        with TemporaryDirectory() as folder:
            source=self.owner/"provider-csv"/"fantasypros_projections.csv"
            shutil.copyfile(source,Path(folder)/source.name)
            with self.assertRaisesRegex(weekly_consensus.ConsensusError,"Missing"):
                weekly_consensus.load_sources(Path(folder),fixtures.SEASON,fixtures.WEEK,{})

    def test_cross_provider_keys_resolve_to_same_entity(self):
        p=next(x for x in fixtures.roster() if x["name"]==fixtures.FEATURED[0])
        identity=json.loads((self.owner/"identity.json").read_bytes())
        self.assertEqual({resolve(identity,provider,str(p[key])) for provider,key in
            (("gsis","gsis"),("espn_athlete","espn"),("fantasypros","fp"),("draft_sharks","ds"))},{p["entity"]})

    def test_official_report_rejects_wrong_week_and_team_history_preserves_sessions(self):
        with self.assertRaisesRegex(ValueError,"mismatch"):
            parse_report(fixtures.injury_document("wednesday"),fixtures.SEASON,5,"https://fixture.invalid/")
        data,url,teams=fixtures.practice_history("saturday")
        result=parse_team_practice_history(data,fixtures.SEASON,fixtures.WEEK,url,team_registry=teams)
        self.assertEqual([x["practice_status"] for x in result["players"][0]["practice_observations"]],["DNP","LP","FP"])

    def test_each_player_remains_distinct_and_return_changes_analysis(self):
        phases=[json.loads((self.owner/"injuries"/f"{phase}.json").read_bytes()) for phase in fixtures.CLOCKS]
        index=[{row["player"]["name"]:row for row in phase["players"]} for phase in phases]
        self.assertEqual(set(index[0]),set(index[1]))
        self.assertEqual(len(index[0]),5)
        first,last=(x[fixtures.FEATURED[0]] for x in index)
        self.assertEqual(first["beneficiaries"][0]["mode"],"EVIDENCE")
        self.assertEqual(last["beneficiaries"][0]["mode"],"RETURN_CONTRACTION")
        self.assertEqual(last["display_status"],"No Game Designation")
        audit=json.loads((self.owner/"injuries"/"narrative-audit.json").read_bytes())
        self.assertEqual(audit["pairs"][0]["category"],"LATER_UPDATE")
        self.assertFalse(audit["can_override_official"])

    def test_injury_refresh_carries_the_exact_rankings_snapshot(self):
        publisher=DashboardPublication(self.owner/"publications",self.preview)
        current=publisher.read_current()["receipt"]
        prior=publisher.generation(unified_dashboard_publication.encoded(current["previous_pointer"]))
        initial=publisher.generation(unified_dashboard_publication.encoded(prior["previous_pointer"]))
        self.assertEqual(current["views"]["rankings"],initial["views"]["rankings"])
        self.assertNotEqual(current["views"]["injuries"],prior["views"]["injuries"])
        self.assertEqual(set(current["views"]["injuries"]["period"]["phases"]),{"wednesday","saturday"})

    def test_journal_recovery_restores_previous_dashboard(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            origin=DashboardPublication(self.owner/"publications",self.preview)
            published=origin.read_current()["receipt"]["views"]
            ranks=json.loads(origin.snapshot("rankings",published["rankings"]["file_sha256"]).read_bytes())
            injuries=json.loads(origin.snapshot("injuries",published["injuries"]["file_sha256"]).read_bytes())
            production=DashboardPublication(root/"journal",root/"index.html")
            accepted=committed_view(production,root/"inputs",ranks)
            previous_bytes=production.html.read_bytes()
            atomic=unified_dashboard_publication.atomic
            def interrupt(path, payload):
                if path==production.pointer:
                    raise OSError("interrupted pointer write")
                return atomic(path,payload)
            with patch.object(unified_dashboard_publication,"atomic",side_effect=interrupt):
                with self.assertRaisesRegex(OSError,"interrupted pointer"):
                    committed_view(production,root/"inputs",injuries)
            with self.assertRaises(PublicationHold):
                production.read_current()
            result=production.recover(sha256(production.pending.read_bytes()).hexdigest())
            self.assertEqual(result["status"],"rolled_back")
            self.assertEqual(result["pointer_sha256"],accepted["pointer_sha256"])
            self.assertEqual(production.html.read_bytes(),previous_bytes)

    def test_worker_replay_and_tamper_detection(self):
        with TemporaryDirectory() as folder:
            target=Path(folder).resolve()
            first=run(target,"capture")
            self.assertEqual(run(target,"capture"),first)
            (target/"data"/"espn"/"DEN.json").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError,"output mismatch"):
                receipt(target,"capture")
