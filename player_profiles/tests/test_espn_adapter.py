"""Synthetic archive fixtures only; tests do not read production datasets."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from player_profiles.adapters.espn import discover_pointer, load_rosters
from player_profiles.identity import ContractError, IdentityMapping, MatchStatus


def athlete(pid="123", **changes):
    row = dict(id=pid, displayName="Synthetic Athlete", position={"abbreviation": "PK"},
               dateOfBirth="2000-02-29T08:00Z", birthPlace={"city": "City", "country": "USA"},
               college={"name": "Synthetic College"}, height=72.0, displayHeight="6' 0\"",
               weight=200.0, displayWeight="200 lbs", experience={"years": 0}, jersey="0",
               headshot={"href": f"https://a.espncdn.com/i/headshots/nfl/players/full/{pid}.png"})
    row.update(changes)
    return row


class ESPNAdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.intake = self.root / "data/2026/week_06/intake"
        self.snapshot = self.intake / "custom_runs/run-example/snapshot.json"
        self.archive = self.root / "saved/evidence/unusual-roster-name.json"
        self.document = dict(status="success", timestamp="2026-10-18T19:00:00Z",
                             season={"year": 2026}, team={"id": "22", "abbreviation": "ARI"},
                             athletes=[{"items": [athlete()]}])
        self.manifest = dict(schema_version=2, run_id="run-example", season=2026, report_week=6, event_week=5,
                             captured_at="2026-10-18T20:00:00Z", metrics={"status": "validated"},
                             teams={"ARI": {"roster_source": "source-ari"}}, sources={
            "source-ari": dict(url="https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams/22/roster",
                               archive_path="saved/evidence/unusual-roster-name.json",
                               retrieved_at="2026-10-18T19:30:00Z", published_at=None)})
        self.save()

    def save(self):
        self.archive.parent.mkdir(parents=True, exist_ok=True)
        self.archive.write_text(json.dumps(self.document), encoding="utf-8")
        self.manifest["sources"]["source-ari"]["sha256"] = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.save_manifest()

    def save_manifest(self):
        self.snapshot.parent.mkdir(parents=True, exist_ok=True)
        self.snapshot.write_text(json.dumps(self.manifest), encoding="utf-8")
        (self.intake / "current.json").write_text(json.dumps(dict(
            run_id="run-example", sha256=hashlib.sha256(self.snapshot.read_bytes()).hexdigest())), encoding="utf-8")

    def load(self, **kwargs):
        return load_rosters(self.root, **kwargs)

    def test_discovered_paths_and_complete_extraction(self):
        result = self.load()
        self.assertEqual(result.archive_count, 1)
        self.assertEqual(Path(result.manifest), self.snapshot.resolve())
        profile = result.profiles[0]
        self.assertEqual(profile.identity.provider_id, "123")
        self.assertEqual(profile.position, "K")
        self.assertEqual(profile.source_position, "PK")
        self.assertEqual(profile.weekly.position, "K")
        self.assertEqual(profile.weekly.team, "ARI")
        self.assertEqual(profile.biography.dob.isoformat(), "2000-02-29")
        self.assertEqual(profile.biography.birth_city, "City")
        self.assertIsNone(profile.biography.birth_state)
        self.assertEqual(profile.biography.college, "Synthetic College")
        self.assertEqual(profile.biography.height_inches, 72)
        self.assertEqual(profile.biography.weight_pounds, 200)
        self.assertEqual(profile.weekly.experience_years, 0)
        self.assertEqual(profile.weekly.jersey, "0")
        self.assertEqual(profile.biography.provenance[0].sources[0].retrieved_at.hour, 19)
        self.assertEqual(profile.biography.provenance[0].sources[0].effective_at.hour, 19)
        self.assertEqual(profile.identity.evidence[0].locator, str(self.archive.resolve()))
        self.assertEqual(profile.identity.basis, "exact_provider_id")
        self.assertEqual(profile.position_provenance.field, "position")
        self.assertEqual(profile.position_provenance.sources, profile.identity.evidence)
        self.assertIn("teams/22/roster", profile.source_url)

    def test_missing_optional_values_remain_unknown(self):
        self.document["athletes"][0]["items"] = [{"id": "123", "displayName": "Name"}]
        self.save()
        p = self.load().profiles[0]
        for value in (p.biography.dob, p.biography.college, p.biography.draft,
                      p.weekly.jersey, p.weekly.experience_years, p.weekly.headshot_url,
                      p.position, p.weekly.injury):
            self.assertIsNone(value)

    def test_blank_optional_strings_become_none(self):
        self.document["athletes"][0]["items"] = [athlete(jersey=" ", college={"name": ""}, headshot={})]
        self.save()
        p = self.load().profiles[0]
        self.assertIsNone(p.biography.college)
        self.assertIsNone(p.weekly.jersey)
        self.assertIsNone(p.weekly.headshot_url)

    def test_nonfantasy_position_preserved_outside_fantasy_snapshot(self):
        self.document["athletes"][0]["items"] = [athlete(position={"abbreviation": "CB"})]
        self.save()
        result = self.load()
        self.assertEqual(result.profiles[0].position, "CB")
        self.assertIsNone(result.profiles[0].weekly.position)
        self.assertEqual(result.summary()["fantasy_position_players"], 0)

    def test_roster_status_retains_source_provenance(self):
        self.document["athletes"][0]["items"] = [athlete(status={"name": "Practice Squad"})]
        self.save()
        profile = self.load().profiles[0]
        self.assertEqual(profile.weekly.roster_status, "Practice Squad")
        proof = next(p for p in profile.weekly.provenance if p.field == "roster_status")
        self.assertEqual(proof.sources, profile.identity.evidence)

    def test_college_headshot_retains_exact_espn_identity(self):
        self.document["athletes"][0]["items"] = [athlete(headshot={
            "href": "https://a.espncdn.com/i/headshots/college-football/players/full/123.png"})]
        self.save()
        self.assertIn("college-football", self.load().profiles[0].weekly.headshot_url)

    def test_duplicate_id_quarantines_every_occurrence(self):
        self.document["athletes"][0]["items"] = [athlete(), athlete(displayName="Conflicting Name")]
        self.save()
        result = self.load()
        self.assertEqual(result.profiles, ())
        self.assertEqual(result.duplicates, ("123",))
        self.assertEqual(len(result.unresolved), 2)

    def test_same_name_different_ids_are_not_merged(self):
        self.document["athletes"][0]["items"] = [athlete(), athlete("456")]
        self.save()
        result = self.load()
        self.assertEqual(len(result.profiles), 2)
        self.assertNotEqual(result.profiles[0].identity.entity_id, result.profiles[1].identity.entity_id)

    def test_missing_id_is_unresolved_and_not_joined_by_name(self):
        self.document["athletes"][0]["items"] = [athlete(id=None), athlete("456")]
        self.save()
        result = self.load()
        self.assertEqual(len(result.profiles), 1)
        self.assertEqual(result.unresolved[0].code, "invalid_identity")

    def test_preexisting_verified_identity_is_reused(self):
        first = self.load().profiles[0].identity
        result = self.load(existing_mappings=(first,))
        self.assertEqual(result.profiles[0].identity.entity_id, first.entity_id)
        self.assertEqual(result.new_ephemeral_ids, 0)

    def test_unresolved_registry_is_preserved(self):
        prior = IdentityMapping("espn_athlete", "123", MatchStatus.UNRESOLVED, reason="Review pending")
        result = self.load(existing_mappings=(prior,))
        self.assertFalse(result.profiles)
        self.assertEqual(result.unresolved[0].code, "unresolved_registry")

    def test_other_provider_is_never_invented_from_alternate_ids(self):
        self.document["athletes"][0]["items"][0]["alternateIds"] = {"sdr": "123", "gsis": "unsupported"}
        self.save()
        self.assertEqual(self.load().profiles[0].identity.provider, "espn_athlete")

    def test_source_tampering_aborts(self):
        self.archive.write_bytes(b"changed")
        with self.assertRaisesRegex(ContractError, "hash mismatch"):
            self.load()

    def test_snapshot_tampering_aborts(self):
        self.snapshot.write_bytes(b"changed")
        with self.assertRaisesRegex(ContractError, "snapshot hash"):
            self.load()

    def test_missing_archive_never_falls_back(self):
        self.archive.unlink()
        with self.assertRaises(FileNotFoundError):
            self.load()

    def test_unbound_historical_sources_are_not_loaded(self):
        self.manifest["sources"]["old-unrelated"] = {"archive_path": "missing.raw", "sha256": "invalid"}
        self.save_manifest()
        self.assertEqual(self.load().archive_count, 1)

    def test_wrong_team_or_season_aborts(self):
        for field, value in (("team", {"id": "23", "abbreviation": "ARI"}), ("season", {"year": 2025})):
            with self.subTest(field=field):
                original = self.document[field]
                self.document[field] = value
                self.save()
                with self.assertRaises(ContractError):
                    self.load()
                self.document[field] = original

    def test_unsupported_or_unvalidated_manifest_aborts(self):
        self.manifest["metrics"]["status"] = "failed"
        self.save_manifest()
        with self.assertRaises(ContractError):
            self.load()

    def test_completed_week_requires_explicit_intake_context(self):
        del self.manifest["event_week"]
        self.save_manifest()
        with self.assertRaisesRegex(ContractError, "event_week"):
            self.load()

    def test_cutoff_blocks_late_retrieval_even_with_old_effective_time(self):
        with self.assertRaisesRegex(ContractError, "cutoff"):
            self.load(as_of="2026-10-18T19:15:00Z")

    def test_missing_payload_timestamp_reports_retrieval_fallback(self):
        del self.document["timestamp"]
        self.save()
        result = self.load()
        self.assertEqual(result.timestamp_fallbacks, 1)
        src = result.profiles[0].identity.evidence[0]
        self.assertEqual(src.effective_at, src.retrieved_at)

    def test_path_escape_rejected(self):
        self.manifest["sources"]["source-ari"]["archive_path"] = "../outside.raw"
        self.save_manifest()
        with self.assertRaisesRegex(ContractError, "archive_path"):
            self.load()

    def test_malformed_row_does_not_discard_valid_other_players(self):
        self.document["athletes"][0]["items"] = [athlete(height=-1), athlete("456")]
        self.save()
        result = self.load()
        self.assertEqual(len(result.profiles), 1)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.errors[0].espn_id, "123")

    def test_units_are_validated_without_guessing(self):
        self.document["athletes"][0]["items"] = [athlete(displayWeight="90 kg")]
        self.save()
        self.assertIn("units", self.load().errors[0].message)

    def test_headshot_other_athlete_is_rejected(self):
        self.document["athletes"][0]["items"] = [athlete(headshot={
            "href": "https://a.espncdn.com/i/headshots/nfl/players/full/999.png"})]
        self.save()
        self.assertTrue(self.load().errors)

    def test_default_discovery_and_explicit_missing_week(self):
        self.assertEqual(discover_pointer(self.root), self.intake / "current.json")
        with self.assertRaises(ContractError):
            discover_pointer(self.root, season=2025, week=1)
        with self.assertRaises(ContractError):
            discover_pointer(self.root, season=2026)

    def test_loader_does_not_write_source_tree(self):
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        result = self.load()
        after = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(result.summary()["coverage"]["espn_id"], 1)


if __name__ == "__main__":
    unittest.main()
