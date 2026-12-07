"""Export tests use disposable synthetic sources and separate output locations."""
import csv
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from player_profiles.exports import (
    CSV_FIELDS, build_bundle, current_bundle, export_profiles, recover_export, validate_bundle,
)
from player_profiles.identity import ContractError
from player_profiles.registry import IdentityRegistry, decode
from player_profiles.adapters.espn import load_rosters
from player_profiles.tests import test_registry as fixtures


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.RegistryTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.output_temp = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(self.output_temp.cleanup)
        self.output = Path(self.output_temp.name)
        self.injury = self.fixture.fixture.root

    def export(self):
        return export_profiles(self.injury, self.output)

    def rows(self, name):
        with (current_bundle(self.output) / name).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    def test_all_files_and_master_position_identity_consistency(self):
        report = self.export()
        self.assertTrue(report["validated"])
        self.assertEqual(report["counts"], {name: int(name in {"players_master.csv", "K.csv", "DST.csv"}) for name in CSV_FIELDS})
        master_rows = self.rows("players_master.csv")
        self.assertEqual(master_rows, [{key: row[key] for key in master_rows[0]} for row in self.rows("K.csv")])
        self.assertEqual(self.rows("K.csv")[0]["injury_description"], "")
        self.assertEqual(self.rows("K.csv")[0]["injury_freshness"], "unknown")
        master = self.rows("players_master.csv")[0]
        defense = self.rows("DST.csv")[0]
        self.assertEqual(master["position"], "K")
        self.assertEqual(master["source_position"], "PK")
        self.assertTrue(master["entity_id"].startswith("athlete:"))
        self.assertTrue(defense["entity_id"].startswith("dst:"))
        self.assertNotIn("dob", defense)
        self.assertNotIn("headshot_url", defense)
        self.assertEqual(master["experience_years"], "0")
        self.assertEqual(master["jersey"], "0")
        self.assertEqual(master["draft_undrafted"], "")

    def test_rerun_is_byte_identical(self):
        first = self.export()
        directory = current_bundle(self.output)
        before = {p.name: p.read_bytes() for p in directory.iterdir()}
        pointer = (self.output / "current.json").read_bytes()
        second = self.export()
        self.assertFalse(second["changed"])
        self.assertEqual(first["bundle_id"], second["bundle_id"])
        self.assertEqual(pointer, (self.output / "current.json").read_bytes())
        self.assertEqual(before, {p.name: p.read_bytes() for p in directory.iterdir()})

    def test_missing_fields_stay_blank_without_fake_age_or_draft(self):
        self.fixture.next_roster([dict(id="123", displayName="Unknown Biography")])
        report = self.export()
        row = self.rows("players_master.csv")[0]
        for name in ("dob", "age_as_of", "college", "height_inches", "experience_years", "headshot_url", "position", "draft_year"):
            self.assertEqual(row[name], "")
            self.assertEqual(report["missing"][name], 1)

    def test_trade_moves_position_and_preserves_ids_and_old_snapshot(self):
        self.export()
        old_directory = current_bundle(self.output)
        before = (old_directory / "players_master.csv").read_bytes()
        first_id = self.rows("players_master.csv")[0]["entity_id"]
        self.fixture.next_roster([fixtures.athlete(displayName="Renamed", position={"abbreviation": "WR"})], "BUF", "2")
        self.export()
        row = self.rows("WR.csv")[0]
        self.assertEqual(row["entity_id"], first_id)
        self.assertEqual(row["team"], "BUF")
        self.assertFalse(self.rows("K.csv"))
        self.assertEqual(before, (old_directory / "players_master.csv").read_bytes())

    def test_names_do_not_merge_identities(self):
        self.fixture.next_roster([fixtures.athlete(), fixtures.athlete("456")])
        self.export()
        self.assertEqual(len({r["entity_id"] for r in self.rows("players_master.csv")}), 2)

    def test_duplicate_player_ids_quarantined_not_exported(self):
        self.fixture.next_roster([fixtures.athlete(), fixtures.athlete()])
        report = self.export()
        self.assertEqual(report["counts"]["players_master.csv"], 0)
        self.assertEqual(report["current_quarantined"], 2)
        self.assertEqual(report["counts"]["DST.csv"], 1)

    def test_hash_tampering_is_detected(self):
        self.export()
        directory = current_bundle(self.output)
        (directory / "QB.csv").write_bytes(b"tampered")
        with self.assertRaisesRegex(ContractError, "hash/size"):
            validate_bundle(directory)

    def test_cross_file_membership_validated_even_with_updated_file_hash(self):
        self.export()
        directory = current_bundle(self.output)
        payload = (directory / "K.csv").read_bytes().splitlines(keepends=True)[0]
        (directory / "K.csv").write_bytes(payload)
        manifest = json.loads((directory / "manifest.json").read_bytes())
        manifest["files"]["K.csv"].update(sha256=hashlib.sha256(payload).hexdigest(), bytes=len(payload), rows=0)
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ContractError, "membership"):
            validate_bundle(directory)

    def test_failed_current_pointer_publication_keeps_csvs_and_registry_together(self):
        self.export()
        old = current_bundle(self.output)
        registry = (old / "registry.json").read_bytes()
        self.fixture.next_roster([fixtures.athlete(), fixtures.athlete("456")])
        original = os.replace

        def fail_current(src, dst):
            if Path(dst) == self.output / "current.json":
                raise OSError("publication failed")
            return original(src, dst)

        with patch("player_profiles.exports.os.replace", side_effect=fail_current), self.assertRaises(OSError):
            self.export()
        self.assertEqual(current_bundle(self.output), old)
        self.assertEqual(registry, (current_bundle(self.output) / "registry.json").read_bytes())
        self.assertFalse(list(self.output.glob(".stage-*")))
        self.assertFalse(list(self.output.glob(".pointer-*")))
        self.assertTrue(self.export()["validated"])

    def test_staging_disk_failure_preserves_current_export(self):
        self.export()
        old = current_bundle(self.output)
        self.fixture.next_roster([fixtures.athlete("456")])
        with patch("player_profiles.exports.os.fsync", side_effect=OSError("disk failure")), self.assertRaises(OSError):
            self.export()
        self.assertEqual(current_bundle(self.output), old)
        self.assertFalse(list(self.output.glob(".stage-*")))

    def test_recover_corrupt_pointer_from_validated_last_good(self):
        self.export()
        first = current_bundle(self.output)
        self.fixture.next_roster([fixtures.athlete("456")])
        self.export()
        (self.output / "current.json").write_bytes(b"broken")
        self.assertEqual(recover_export(self.output), first)
        self.assertEqual(current_bundle(self.output), first)

    def test_missing_current_with_backup_requires_recovery(self):
        self.export()
        (self.output / "current.json").unlink()
        with self.assertRaisesRegex(ContractError, "explicit recovery"):
            self.export()
        self.assertTrue(recover_export(self.output).is_dir())

    def test_bad_backup_does_not_replace_current(self):
        self.export()
        old = current_bundle(self.output)
        (self.output / "last-good.json").write_bytes(b"bad backup")
        self.assertEqual(recover_export(self.output), old)

    def test_deterministic_rows_independent_of_source_order(self):
        self.fixture.next_roster([fixtures.athlete(), fixtures.athlete("456")])
        result = load_rosters(self.injury)
        from dataclasses import replace
        first = build_bundle(IdentityRegistry(), result)
        second = build_bundle(IdentityRegistry(), replace(result, profiles=tuple(reversed(result.profiles))))
        self.assertEqual(first, second)

    def test_source_inputs_unchanged_and_destination_cannot_be_producer(self):
        before = {p: p.read_bytes() for p in self.injury.rglob("*") if p.is_file()}
        self.export()
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        with self.assertRaisesRegex(ContractError, "read-only injury"):
            export_profiles(self.injury, self.injury / "exports")
        self.assertFalse((self.injury / "exports").exists())

    def test_registry_contains_verified_team_and_athlete_mappings(self):
        self.export()
        registry = decode((current_bundle(self.output) / "registry.json").read_bytes())
        self.assertEqual({m.provider for m in registry.mappings}, {"espn_team", "espn_athlete"})


if __name__ == "__main__":
    unittest.main()
