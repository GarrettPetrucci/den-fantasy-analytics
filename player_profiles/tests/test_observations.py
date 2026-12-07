"""Frozen synthetic injury evidence; no production data or producer imports."""
from copy import deepcopy
from dataclasses import replace
from datetime import date
import hashlib
import json
from pathlib import Path
import unittest

from player_profiles.adapters.espn import load_rosters
from player_profiles.exports import current_bundle, export_profiles
from player_profiles.identity import ContractError
from player_profiles.observations import load_observations, validate_observation_export
from player_profiles.tests import test_exports as fixtures


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ExportTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.source = self.fixture.fixture.fixture
        self.source.document["athletes"][0]["items"][0]["position"] = {"abbreviation": "QB"}
        self.source.save()
        for kind in ("injuries", "depth", "practice", "returns"):
            self.add_source(kind)
        self.player = dict(espn_id="123", player="Synthetic Athlete", team="ARI", position="QB", injury="Ankle",
                           game_status="Questionable", practice_status="LP", reserve_status=None,
                           status_updated_at="2026-10-18T19:00:00Z", date_precision="publisher_timestamp",
                           current_role="QB1", depth_rank=1, conflicts=[], source_ids=["injuries", "depth"],
                           practice_observations=[dict(practice_date="2026-10-18", practice_status="LP", source_ids=["practice"])])
        self.source.manifest["players"] = [self.player]
        self.source.manifest["depth_charts"] = []
        self.source.manifest["teams"]["ARI"].update(depth_snapshot_at="2026-10-18T19:00:00Z", depth_source_mode="CURRENT")
        self.save()

    def add_source(self, kind):
        relative = "saved/evidence/" + kind + ".json"
        payload = json.dumps(dict(kind=kind, fixture=True)).encode()
        (self.source.root / relative).write_bytes(payload)
        self.source.manifest["sources"][kind] = dict(
            name=kind + " / ARI", url="https://example.invalid/" + kind,
            archive_path=relative, sha256=hashlib.sha256(payload).hexdigest(),
            retrieved_at="2026-10-18T19:20:00Z", published_at=None)

    def save(self):
        self.source.save_manifest()

    def load(self):
        return load_observations(self.source.root, load_rosters(self.source.root))

    def fields(self):
        return self.load().records.get("123", {})

    def export(self, **kwargs):
        return export_profiles(self.source.root, self.fixture.output, **kwargs)

    def add_return(self):
        meta = self.source.manifest["sources"]["returns"]
        proof = dict(source_id="returns", archive_path=meta["archive_path"], sha256=meta["sha256"],
                     retrieved_at=meta["retrieved_at"], original_retrieved_at=meta["retrieved_at"],
                     acquisition="live", http_date=meta["retrieved_at"], http_age_seconds="0")
        row = dict(espn_id="123", player="A different display name", team="ARI", position="QB",
                   observation_id="return-123", identity_match_basis="provider_id", identity_match_status="MATCHED",
                   estimated_return_date="2026-11-01", raw_return_date="Nov 1", date_state="valid",
                   injury_status="Questionable", source_evidence=[proof])
        self.source.manifest["espn_estimated_returns"] = dict(collection_status="collected",
            current_observation_ids={"not-used-for-identity": ["return-123"]}, observations=[row])
        self.save()
        return row

    def test_exact_id_matches_even_when_display_name_differs(self):
        self.player["player"] = "Changed display name"
        self.save()
        fields = self.fields()
        self.assertEqual(fields["injury_description"][0].value, "Ankle")
        self.assertEqual(fields["depth_rank"][0].value, 1)
        self.assertEqual(fields["practice_status"][0].observation_date, date(2026, 10, 18))
        self.assertEqual(self.load().source_metadata["injuries"]["url"], "https://example.invalid/injuries")

    def test_same_name_without_id_does_not_match(self):
        self.player.pop("espn_id")
        self.save()
        self.assertFalse(self.fields())
        self.assertEqual(self.load().diagnostics[0]["code"], "missing_espn_id")

    def test_wrong_team_or_position_does_not_match(self):
        self.player["team"] = "BUF"
        self.save()
        self.assertFalse(self.fields())
        self.assertEqual(self.load().diagnostics[0]["code"], "identity_context_conflict")

    def test_duplicate_status_rows_are_not_arbitrarily_selected(self):
        self.source.manifest["players"].append(deepcopy(self.player))
        self.save()
        self.assertFalse(self.fields())
        self.assertTrue(any(d["code"] == "duplicate_status_identity" for d in self.load().diagnostics))

    def test_conflicting_injury_field_is_unknown_but_depth_survives(self):
        self.player["conflicts"] = [dict(field="injury", values=["Ankle", "Knee"])]
        self.save()
        fields = self.fields()
        self.assertNotIn("injury_description", fields)
        self.assertIn("depth_role", fields)

    def test_conflicting_latest_practice_observations_remain_unknown(self):
        self.player["practice_observations"].append(dict(practice_date="2026-10-18", practice_status="DNP", source_ids=["practice"]))
        self.save()
        self.assertNotIn("practice_status", self.fields())

    def test_stale_injury_and_fallback_depth_are_explicitly_labeled(self):
        self.player["status_updated_at"] = "2026-10-01T12:00:00Z"
        self.source.manifest["teams"]["ARI"]["depth_source_mode"] = "LAST_KNOWN_GOOD"
        self.save()
        fields = self.fields()
        self.assertEqual(fields["injury_description"][0].freshness, "stale")
        self.assertEqual(fields["depth_role"][0].freshness, "stale")

    def test_yearless_source_text_is_preserved_without_inventing_a_date(self):
        self.player["status_updated_at"] = "Sun, Oct 18"
        self.player["date_precision"] = "publisher_text_without_year"
        self.save()
        observation = self.fields()["game_status"][0]
        self.assertEqual(observation.freshness, "unknown")
        self.assertIn("Sun, Oct 18", observation.details_json)
        self.assertIsNone(observation.observed_at)

    def test_future_source_is_rejected_per_field(self):
        self.source.manifest["sources"]["injuries"]["retrieved_at"] = "2026-10-18T21:00:00Z"
        self.save()
        fields = self.fields()
        self.assertNotIn("injury_description", fields)
        self.assertIn("depth_role", fields)

    def test_future_observation_rejected_even_when_marked_stale(self):
        self.source.manifest["teams"]["ARI"].update(depth_snapshot_at="2026-10-19T00:00:00Z", depth_source_mode="LAST_KNOWN_GOOD")
        self.save()
        self.assertNotIn("depth_role", self.fields())

    def test_future_practice_date_is_not_selected(self):
        self.player["practice_observations"].append(dict(practice_date="2026-10-19", practice_status="DNP", source_ids=["practice"]))
        self.save()
        self.assertEqual(self.fields()["practice_status"][0].value, "LP")

    def test_future_practice_publication_clock_is_rejected(self):
        self.player["practice_observations"][0]["source_published_at"] = "2026-10-19T00:00:00Z"
        self.save()
        self.assertNotIn("practice_status", self.fields())

    def test_date_only_practice_update_is_preserved_without_invented_time(self):
        self.player["practice_observations"][0]["source_updated_at"] = "2026-10-17"
        self.save()
        observation = self.fields()["practice_status"][0]
        self.assertIn('"source_updated_at":"2026-10-17"', observation.details_json)
        self.assertEqual(observation.value, "LP")

    def test_conflicting_depth_field_cannot_be_reintroduced_from_another_row(self):
        self.player["conflicts"] = [dict(field="current_role", values=["QB1", "QB2"])]
        self.source.manifest["depth_charts"] = [dict(espn_id="123", team="ARI", position="QB", role="QB1", depth_rank=1,
            captured_at="2026-10-18T19:00:00Z", source_ids=["depth"])]
        self.save()
        self.assertNotIn("depth_role", self.fields())

    def test_snapshot_after_cutoff_supplies_no_earlier_knowledge(self):
        result = load_rosters(self.source.root)
        from datetime import timedelta
        result = replace(result, as_of=result.as_of - timedelta(seconds=1))
        enriched = load_observations(self.source.root, result)
        self.assertFalse(enriched.records)
        self.assertEqual(enriched.diagnostics[0]["code"], "snapshot_after_cutoff")

    def test_standalone_depth_requires_explicit_espn_id(self):
        self.player["current_role"] = None
        self.player["depth_rank"] = None
        row = dict(player="Synthetic Athlete", cbs_id="any", team="ARI", position="QB", role="QB2", depth_rank=2,
                   source_ids=["depth"], captured_at="2026-10-18T19:00:00Z")
        self.source.manifest["depth_charts"] = [row]
        self.save()
        self.assertNotIn("depth_role", self.fields())
        row["espn_id"] = "123"
        self.save()
        self.assertEqual(self.fields()["depth_role"][0].value, "QB2")

    def test_future_return_value_is_allowed_but_classified_as_estimate(self):
        self.add_return()
        fields = self.fields()
        self.assertEqual(fields["estimated_return_date"][0].value, date(2026, 11, 1))
        self.assertEqual(fields["return_classification"][0].value, "estimated")
        self.assertEqual(fields["estimated_return_date"][0].classification, "estimated")

    def test_unverified_return_identity_is_not_used(self):
        row = self.add_return()
        row["identity_match_basis"] = "exact_name_team_position"
        self.save()
        self.assertNotIn("estimated_return_date", self.fields())

    def test_return_future_original_clock_is_rejected(self):
        row = self.add_return()
        row["source_evidence"][0]["original_retrieved_at"] = "2026-10-19T00:00:00Z"
        self.save()
        self.assertNotIn("estimated_return_date", self.fields())

    def test_return_cache_age_does_not_reset_freshness(self):
        row = self.add_return()
        row["source_evidence"][0]["http_age_seconds"] = str(48 * 3600)
        self.save()
        self.assertEqual(self.fields()["estimated_return_date"][0].freshness, "stale")

    def test_conflicting_return_dates_are_not_chosen(self):
        row = self.add_return()
        other = deepcopy(row)
        other.update(observation_id="other", estimated_return_date="2026-12-01")
        state = self.source.manifest["espn_estimated_returns"]
        state["observations"].append(other)
        state["current_observation_ids"]["not-used-for-identity"].append("other")
        self.save()
        self.assertNotIn("estimated_return_date", self.fields())
        self.assertNotIn("return_classification", self.fields())

    def test_no_injury_data_is_unknown_including_kickers(self):
        self.source.document["athletes"][0]["items"][0]["position"] = {"abbreviation": "PK"}
        self.source.save()
        report = self.export()
        row = self.fixture.rows("K.csv")[0]
        self.assertEqual(row["injury_description"], "")
        self.assertEqual(row["injury_freshness"], "unknown")
        self.assertEqual(report["observations"]["coverage"]["K"]["fields"]["depth_role"], 0)

    def test_biography_only_export_does_not_depend_on_injury_archives(self):
        self.export()
        master = (current_bundle(self.fixture.output) / "players_master.csv").read_bytes()
        (self.source.root / self.source.manifest["sources"]["injuries"]["archive_path"]).write_bytes(b"unavailable injury evidence")
        export_profiles(self.source.root, self.fixture.output, include_observations=False)
        self.assertEqual(master, (current_bundle(self.fixture.output) / "players_master.csv").read_bytes())
        self.assertFalse((current_bundle(self.fixture.output) / "observations.json").exists())

    def test_tampered_injury_source_does_not_replace_accepted_export(self):
        self.export()
        pointer = (self.fixture.output / "current.json").read_bytes()
        (self.source.root / self.source.manifest["sources"]["injuries"]["archive_path"]).write_bytes(b"bad hash")
        with self.assertRaises(ContractError):
            self.export()
        self.assertEqual(pointer, (self.fixture.output / "current.json").read_bytes())

    def test_frozen_collection_path_uses_documented_read_only_migration(self):
        metadata = self.source.manifest["sources"]["injuries"]
        original = self.source.root / metadata["archive_path"]
        target = self.source.root / "_internal/collections/example.raw"
        target.parent.mkdir(parents=True)
        target.write_bytes(original.read_bytes())
        original.unlink()
        metadata["archive_path"] = "collections/example.raw"
        self.save()
        observation = self.fields()["injury_description"][0]
        self.assertEqual(Path(observation.sources[0].locator), target.resolve())

    def test_csv_and_provenance_validation_preserves_observation_dates(self):
        self.add_return()
        report = self.export()
        self.assertTrue(report["validated"])
        row = self.fixture.rows("QB.csv")[0]
        self.assertEqual(row["practice_observation_date"], "2026-10-18")
        self.assertEqual(row["return_classification"], "estimated")
        directory = current_bundle(self.fixture.output)
        document = json.loads((directory / "observations.json").read_bytes())
        document["records"][row["entity_id"]]["fields"]["estimated_return_date"][0]["classification"] = "confirmed"
        context = json.loads((directory / "manifest.json").read_bytes())
        with self.assertRaisesRegex(ContractError, "cannot become confirmed"):
            validate_observation_export(json.dumps(document), [row], context)


if __name__ == "__main__":
    unittest.main()
