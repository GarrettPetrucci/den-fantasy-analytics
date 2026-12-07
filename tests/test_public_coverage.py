import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from player_profiles import source_capture
from player_profiles.identity import ContractError
from product_demo import fixtures as f
from weekly_consensus_rankings import analyst_evidence, historical_v7_arguments, historical_v7_writer, python_analyst
from weekly_injury_reports.claim_validation import verify_fields
from weekly_injury_reports.injury_common import player_key
from weekly_injury_reports.research_providers.discovery import FreeDiscovery
from weekly_injury_reports.research_providers.documents import acquire_document, qualify_claim
from weekly_injury_reports.source_collection import capture_league, collect_cbs_league, collect_roster_depth, collect_team_practice
from weekly_injury_reports.story_construction import make_case


class CollectionTests(unittest.TestCase):
    def test_espn_roster_capture_and_hash(self):
        url = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams/7/roster?season=2026"
        requests = []

        def fetch(address):
            requests.append(address)
            return (f.espn_document("DEN") if address == url else b"id\n1\n", {}, f.PREKICK)

        with TemporaryDirectory() as tmp:
            generation = Path(tmp) / "capture"
            source_capture.capture(generation, 2026, {"DEN": {"espn_id": 7}}, fetch=fetch, clock=lambda: f.PREKICK)
            manifest, responses = source_capture.load_capture(generation)
            self.assertEqual(3, len(requests))
            self.assertEqual(url, manifest["files"]["espn_roster_DEN.json"]["url"])
            self.assertEqual("DEN", json.loads(responses["espn_roster_DEN.json"])["team"]["abbreviation"])
            (generation / "espn_roster_DEN.json").write_bytes(b"changed")
            with self.assertRaisesRegex(ContractError, "hash mismatch"):
                source_capture.load_capture(generation)

    def test_league_and_team_collect_dated_facts(self):
        body, url, teams = f.practice_history("saturday")
        result = collect_team_practice(2026, f.WEEK, "DEN", teams, fetch=lambda target: (body, {}),
                                       observed_at=f.CLOCKS["saturday"], acquisition="synthetic")
        self.assertEqual(url, result["source_url"])
        self.assertIsNone(result["original_retrieved_at"])
        self.assertEqual({"DEN"}, {player["team"] for player in result["players"]})
        self.assertEqual(["DNP", "LP", "FP"], [o["practice_status"] for o in result["players"][0]["practice_observations"]])
        with self.assertRaisesRegex(ValueError, "configured team"):
            collect_team_practice(2026, f.WEEK, "DEN", {"DEN": {**teams["DEN"],
                "official_practice_url": "https://kc.fixture.invalid/team/injury-report/"}}, fetch=self.fail,
                observed_at=f.CLOCKS["saturday"], acquisition="synthetic")
        collected = capture_league(2026, f.WEEK, fetch=lambda _: (f.injury_document("wednesday"), {}),
                                   observed_at=f.CLOCKS["wednesday"])
        self.assertTrue(collected["facts"])
        self.assertEqual(64, len(collected["sha256"]))

    def test_cbs_injury_and_depth_with_espn_fallback(self):
        spec = dict(cbs_injuries="https://fixture.invalid/nfl/teams/denver/injuries/",
                    roster="roster", depth="https://fixture.invalid/nfl/teams/denver/depth-chart/",
                    depth_fallback="alternate-depth")
        # Private parser reads the slug from the third path element from the end.
        team_body = b'''<title>2026 Denver Injury</title><div class="TableBase">
            <div class="TeamLogoNameLockup"><a href="/nfl/teams/DEN/denver/">Denver</a></div>
            <table class="TableBase-table"><thead><tr><th>Player</th><th>Position</th><th>Updated</th>
            <th>Injury</th><th>Injury Status</th></tr></thead><tbody>
            <tr><td>No injuries to report.</td></tr></tbody></table></div>'''
        depth = "".join(f'<tr><td>{label}</td><td><span class="CellPlayerName--long">'
                        f'<a href="/nfl/players/{index}/fictional/">Fictional {label}</a>'
                        '</span></td><td></td><td></td></tr>'
                        for index, label in enumerate(("Quarterback", "Running Back", "Wide Receiver", "Tight End"), 1))
        cbs_depth = ('<title>2026 Denver Depth</title><table class="TableBase-table"><thead><tr>'
                     '<th>POS</th><th>Starter</th><th>Second</th><th>Third+</th></tr></thead>'
                     f'<tbody>{depth}</tbody></table>').encode()
        responses = {"league": team_body, spec["cbs_injuries"]: team_body, "roster": f.espn_document("DEN"),
                     spec["depth"]: cbs_depth, "alternate-depth": f.depth_document("DEN")}
        fetch = lambda url: (responses[url], {})
        teams = {"DEN": spec}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            league = collect_cbs_league(2026, f.WEEK, "league", teams, fetch=fetch, root=root)
            self.assertEqual({"DEN": []}, league)
            current = collect_roster_depth(2026, f.WEEK, "DEN", teams, fetch=fetch, root=root, league_injuries=league)
            self.assertEqual({"roster", "depth"}, set(current["sources"]))
            self.assertEqual(4, len(current["depth"]))
            responses[spec["depth"]] = b"Malformed chart"
            fallback = collect_roster_depth(2026, f.WEEK, "DEN", teams, fetch=fetch, root=root)
            self.assertEqual({"injuries_fallback", "roster", "depth_fallback"}, set(fallback["sources"]))


class EvidenceTests(unittest.TestCase):
    def test_discovery_quote_qualification_and_story_construction(self):
        url = "https://www.espn.com/nfl/story/fictional-injury"
        article = f'<meta property="article:published_time" content="{f.CLOCKS["wednesday"]}"><article>'
        quote = "Milo Traverse left the game with an ankle injury."
        article += quote + " The fictional recap describes the recorded sequence and provides no timetable for a return.</article>"
        responses = {"https://www.nfl.com/news/all-news": (b"<a href='/news/unknown'>Other report</a>", "https://unqualified.invalid/"),
                     "https://www.espn.com/espn/rss/nfl/news": (
                         f'<rss><channel><item><title>Milo Traverse injury</title><link>{url}</link></item></channel></rss>'.encode(),
                         "https://www.espn.com/espn/rss/nfl/news"),
                     url: (article.encode(), url)}
        fetch = responses.__getitem__
        context = {"teams": [], "games": [], "season": 2026, "as_of": f.CLOCKS["saturday"]}
        index = FreeDiscovery(context, fetch=fetch)
        self.assertEqual([url], [row["url"] for row in index.search("Milo Traverse injury")])
        self.assertTrue(any(row.get("unavailable") for row in index.log))
        document = acquire_document(url, fetch=fetch, as_of=f.CLOCKS["saturday"])
        key = player_key("Milo Traverse", "DEN", "RB")
        row = dict(key=key, name="Milo Traverse", team="DEN", position="RB")
        candidate = dict(claim_id="fictional-1", claim_type="injury_event", quote=quote,
                         player_name=row["name"], week=f.WEEK-1, text=quote, value="sustained_during_game")
        claim = qualify_claim(document, candidate, roster=[row])
        with self.assertRaisesRegex(ValueError, "literal quote"):
            qualify_claim(document, dict(candidate, quote="A fabricated phrase is not evidence."))
        fields = verify_fields([claim], roster=[row])
        case = make_case(row, [claim], fields, SimpleNamespace(season=2026, event_week=f.WEEK-1, report_week=f.WEEK),
                         dict(date="2026-09-27", away="DEN", home="KC", id="fictional-game"), {"cases": []},
                         clock=lambda: f.CLOCKS["saturday"])
        self.assertEqual([document["source_id"]], case["facts"]["source_ids"])
        self.assertEqual("Not confirmed", case["game_event"]["mechanism"]["text"])

    def test_staged_analyst_evidence_and_fallback(self):
        player = dict(zip(analyst_evidence.IDENTITY, ("p1", "fictional-1", "11", "Milo Traverse", "RB", "DEN")))
        player.update(projection="16", pos_rank=1, ppr_rank=1, flex_rank=1)
        metric = dict(player, exact=[20, 1], rank=1, tied=False, weeks=[3], games=1)
        empty = dict(window=[3], tables={})
        blocks = {"special6913": empty, "competition-evidence": {},
                  "tier-policy": {"focus_caps": {"RB": 10}, "display_thresholds": {"RB": [15, 10, 5]}},
                  "cohorts6912": dict(window=[3], tables={"RB": {"carries": [metric]}},
                      cards={"p1": metric}, teams={}, metrics={"carries": {"definition": "per appearance"}})}
        game = dict(week=3, game_id="fictional", team="DEN", position="RB", points=8,
                    components={"rush_yds": {"points": 8}}, raw={"carries": 20})
        args = dict(season=2026, report_week=4, cutoff=3, window=[3])
        evidence = analyst_evidence.assemble(blocks, {"valid": player}, {"p1": {3: game}},
                                             {"p1": {(3, "fictional"): {"carries": 20}}},
                                             {"p1": player}, self.fail, window=[3], early_weeks=[1, 2])
        evidence["missing"] = dict(evidence["valid"], reason="Missing qualified sample", weeks=[])
        book, proof = python_analyst.generate(evidence, {"comparison": "synthetic"}, **args)
        python_analyst.validate(book, proof, evidence, **args)
        self.assertIn("20 carries", book["players"]["valid"]["argument"])
        self.assertIn("provisional", book["players"]["valid"]["concern"])
        self.assertEqual("factual_fallback", book["players"]["missing"]["status"])
        book["players"]["valid"]["fingerprint"] = "changed"
        with self.assertRaisesRegex(ValueError, "Changed identity or evidence"):
            python_analyst.validate(book, proof, evidence, **args)

    def test_historical_writer_accepts_only_catalogue_choices(self):
        package = dict(identity={"name": "Milo Traverse", "position": "RB"}, key="fictional",
                       metrics={}, completed_window=[3], observed_weeks=[], games=0,
                       qualification="no_appearance", ranking={"pos_rank": 2, "ppr_rank": 3, "projection": 12},
                       tier="C", source_context={"ranking_snapshot": "fictional"}, ranking_week=4,
                       production=None, team={})
        unqualified = historical_v7_arguments.catalog(package)
        self.assertFalse(unqualified["model_eligible"])
        self.assertIn("No source-qualified appearance", historical_v7_writer.factual_fallback(unqualified)["argument"])
        terms = ("opening", "primary", "production", "metric_targets", "closing", "concern", "outlook")
        catalogue = dict(peer_id=None, primary_id="primary", stance="cautious", support_ids=list(terms[1:4]),
                         strong_support_ids=[], facts={"source": {}}, model_eligible=True,
                         claims={key: dict(fact_ids=["source"], variants=[f"Fictional {key}."] * 2) for key in terms})
        fallback = historical_v7_writer.factual_fallback(catalogue)
        self.assertEqual("python_verified_factual_fallback", fallback["method"])
        duplicate = dict(opening=0, primary=0, closing=0, support=[dict(id="production", variant=0)] * 2)
        with self.assertRaisesRegex(ValueError, "Duplicate supporting"):
            historical_v7_writer.validate(catalogue, duplicate)
