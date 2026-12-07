"""Persistent identity lifecycle tests in disposable synthetic fixture locations."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from player_profiles.adapters.espn import load_rosters
from player_profiles.identity import ContractError, IdentityMapping, MatchStatus
from player_profiles.registry import (
    IdentityRegistry, RegistryEntry, commit_registry, decode, encode, load_registry,
    permanent_id, reconcile, recover_registry, refresh_registry,
)
from player_profiles.tests import test_espn_adapter as fixtures

athlete = fixtures.athlete


class RegistryTests(unittest.TestCase):
    def setUp(self):
        # Reuse the existing synthetic archive builder, not its test execution.
        self.fixture = fixtures.ESPNAdapterTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.path = self.fixture.root / "registry.json"
        self.backup = self.path.with_name("registry.json.last-good")
        self.sequence = 0

    def refresh(self):
        return refresh_registry(self.path, self.fixture.root)

    def next_roster(self, rows, team="ARI", team_id="22"):
        """Append a new archive and source ID without replacing old evidence."""
        self.sequence += 1
        source_id = f"source-change-{self.sequence}"
        relative = f"saved/evidence/roster-{self.sequence}.json"
        document = deepcopy(self.fixture.document)
        document["team"] = dict(id=team_id, abbreviation=team)
        document["athletes"] = [{"items": rows}]
        payload = json.dumps(document).encode("utf-8")
        (self.fixture.root / relative).write_bytes(payload)
        source = deepcopy(self.fixture.manifest["sources"]["source-ari"])
        source.update(archive_path=relative, sha256=hashlib.sha256(payload).hexdigest(),
                      url=f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams/{team_id}/roster")
        self.fixture.manifest["sources"][source_id] = source
        self.fixture.manifest["teams"] = {team: {"roster_source": source_id}}
        self.fixture.save_manifest()

    def test_rerun_keeps_ids_bytes_revision_and_backup_unchanged(self):
        first = self.refresh()
        before = (self.path.read_bytes(), self.backup.read_bytes(), self.path.stat().st_mtime_ns)
        second = self.refresh()
        self.assertFalse(second.changed)
        self.assertEqual(first.registry, second.registry)
        self.assertEqual(before, (self.path.read_bytes(), self.backup.read_bytes(), self.path.stat().st_mtime_ns))
        self.assertEqual(first.profiles[0].identity.entity_id, second.profiles[0].identity.entity_id)

    def test_initial_enrollment_is_deterministic_independent_of_order(self):
        self.next_roster([athlete(), athlete("456")])
        result = load_rosters(self.fixture.root)
        first = reconcile(IdentityRegistry(), result)
        reverse = reconcile(IdentityRegistry(), replace(result, profiles=tuple(reversed(result.profiles))))
        self.assertEqual(encode(first.registry), encode(reverse.registry))
        self.assertEqual(first.profiles[0].identity.entity_id, permanent_id("espn_athlete", "123"))

    def test_trade_name_and_position_change_preserve_id_and_evidence(self):
        first = self.refresh()
        original = first.registry.entries[0]
        self.next_roster([athlete(displayName="Renamed Athlete", position={"abbreviation": "WR"})], "BUF", "2")
        second = self.refresh()
        entry = second.registry.entries[0]
        self.assertEqual(entry.mapping.entity_id, original.mapping.entity_id)
        self.assertEqual(second.profiles[0].weekly.team, "BUF")
        self.assertEqual(second.profiles[0].weekly.position, "WR")
        self.assertEqual(second.profiles[0].biography.entity_id, entry.mapping.entity_id)
        self.assertEqual(second.profiles[0].weekly.entity_id, entry.mapping.entity_id)
        self.assertTrue(set(original.mapping.evidence) < set(entry.mapping.evidence))
        self.assertEqual(len(entry.source_urls), 2)
        self.assertEqual(decode(self.backup.read_bytes()), first.registry)

    def test_missing_dob_does_not_erase_anchor(self):
        first = self.refresh()
        self.next_roster([athlete(dateOfBirth=None)])
        second = self.refresh()
        self.assertEqual(second.registry.entries[0].dob, first.registry.entries[0].dob)
        self.assertEqual(second.registry.entries[0].dob_evidence, first.registry.entries[0].dob_evidence)

    def test_absent_players_are_retained(self):
        first = self.refresh()
        self.next_roster([athlete("456")])
        second = self.refresh()
        self.assertEqual(len(second.registry.entries), 2)
        self.assertIn(first.registry.entries[0], second.registry.entries)

    def test_duplicate_ids_are_quarantined_without_overwriting_verified_mapping(self):
        first = self.refresh()
        self.next_roster([athlete(), athlete(displayName="Conflicting Name")])
        second = self.refresh()
        self.assertEqual(second.quarantined, 2)
        self.assertFalse(second.profiles)
        self.assertEqual(second.registry.entries, first.registry.entries)
        self.assertEqual(second.registry.quarantine[0].code, "duplicate_identity")
        self.assertTrue(second.registry.quarantine[0].evidence)
        again = self.refresh()
        self.assertFalse(again.changed)

    def test_conflicting_dob_is_quarantined(self):
        first = self.refresh()
        self.next_roster([athlete(dateOfBirth="1999-01-01T08:00Z")])
        second = self.refresh()
        self.assertFalse(second.profiles)
        self.assertEqual(second.registry.entries, first.registry.entries)
        self.assertEqual(second.registry.quarantine[0].code, "dob_conflict")

    def test_conflicting_binding_is_quarantined_in_plan(self):
        first = self.refresh()
        result = load_rosters(self.fixture.root, existing_mappings=first.registry.mappings)
        profile = result.profiles[0]
        conflict = replace(profile, identity=replace(profile.identity,
                           entity_id=permanent_id("espn_athlete", "999")))
        update = reconcile(first.registry, replace(result, profiles=(conflict,)))
        self.assertEqual(update.registry.entries, first.registry.entries)
        self.assertEqual(update.registry.quarantine[0].code, "binding_conflict")

    def test_duplicate_registry_binding_rejected(self):
        entry = self.refresh().registry.entries[0]
        with self.assertRaises(ContractError):
            IdentityRegistry((entry, replace(entry, mapping=replace(entry.mapping,
                entity_id=permanent_id("espn_athlete", "999")))))

    def test_same_name_different_provider_ids_get_distinct_entities(self):
        self.next_roster([athlete(), athlete("456")])
        result = self.refresh()
        self.assertEqual(len({e.mapping.entity_id for e in result.registry.entries}), 2)

    def test_dst_and_athlete_ids_are_separate_and_persist(self):
        profile = load_rosters(self.fixture.root).profiles[0]
        dst_id = permanent_id("espn_team", "123")
        self.assertTrue(dst_id.startswith("dst:"))
        self.assertNotEqual(dst_id, permanent_id("espn_athlete", "123"))
        entry = RegistryEntry(IdentityMapping("espn_team", "123", MatchStatus.VERIFIED,
                              entity_id=dst_id, evidence=profile.identity.evidence, basis="exact_provider_id"))
        previous = IdentityRegistry()
        commit_registry(self.path, previous, IdentityRegistry((entry,), revision=1))
        update = self.refresh()
        self.assertIn(entry, update.registry.entries)
        self.assertEqual(len(update.registry.entries), 2)

    def test_other_provider_stays_unresolved(self):
        entry = RegistryEntry(IdentityMapping("fantasypros", "123", MatchStatus.UNRESOLVED,
                              reason="No authenticated cross-provider evidence"))
        commit_registry(self.path, IdentityRegistry(), IdentityRegistry((entry,), revision=1))
        result = self.refresh()
        self.assertIn(entry, result.registry.entries)
        self.assertIsNone(entry.mapping.entity_id)
        with self.assertRaises(ContractError):
            permanent_id("fantasypros", "123")

    def test_registry_round_trip_preserves_provenance(self):
        result = self.refresh()
        self.assertEqual(load_registry(self.path), result.registry)
        self.assertEqual(encode(decode(self.path.read_bytes())), self.path.read_bytes())

    def test_commit_cannot_reassign_existing_id(self):
        previous = self.refresh().registry
        entry = previous.entries[0]
        wrong = replace(entry, mapping=replace(entry.mapping, entity_id=permanent_id("espn_athlete", "999")))
        before = self.path.read_bytes(), self.backup.read_bytes()
        with self.assertRaises(ContractError):
            commit_registry(self.path, previous, replace(previous, entries=(wrong,), revision=2))
        self.assertEqual(before, (self.path.read_bytes(), self.backup.read_bytes()))

    def test_commit_cannot_discard_entries_or_evidence(self):
        previous = self.refresh().registry
        before = self.path.read_bytes()
        with self.assertRaises(ContractError):
            commit_registry(self.path, previous, IdentityRegistry(revision=2))
        self.assertEqual(before, self.path.read_bytes())

    def test_stale_writer_cannot_overwrite_newer_revision(self):
        previous = self.refresh().registry
        result = load_rosters(self.fixture.root, existing_mappings=previous.mappings)
        self.next_roster([athlete(), athlete("456")])
        newer = self.refresh()
        with self.assertRaisesRegex(ContractError, "changed since planning"):
            commit_registry(self.path, previous, reconcile(previous, result).registry)
        self.assertEqual(load_registry(self.path), newer.registry)

    def test_writer_lock_never_guesses_stale_lock_is_safe(self):
        self.refresh()
        before = self.path.read_bytes(), self.backup.read_bytes()
        lock = self.path.with_name("registry.json.lock")
        lock.write_text("existing writer", encoding="utf-8")
        with self.assertRaisesRegex(ContractError, "writer lock"):
            self.refresh()
        self.assertTrue(lock.exists())
        self.assertEqual(before, (self.path.read_bytes(), self.backup.read_bytes()))

    def test_source_tampering_preserves_primary_and_backup(self):
        self.refresh()
        before = self.path.read_bytes(), self.backup.read_bytes()
        self.fixture.archive.write_bytes(b"tampered")
        with self.assertRaises(ContractError):
            self.refresh()
        self.assertEqual(before, (self.path.read_bytes(), self.backup.read_bytes()))

    def test_publish_failure_keeps_last_good_and_cleans_temporary_files(self):
        first = self.refresh()
        self.next_roster([athlete(), athlete("456")])
        real_replace = os.replace

        def fail_primary(src, dst):
            if Path(dst) == self.path:
                raise OSError("simulated publication failure")
            return real_replace(src, dst)

        with patch("player_profiles.registry.os.replace", side_effect=fail_primary), self.assertRaises(OSError):
            self.refresh()
        self.assertEqual(load_registry(self.path), first.registry)
        self.assertEqual(decode(self.backup.read_bytes()), first.registry)
        self.assertFalse(list(self.fixture.root.glob("*.tmp")))
        self.assertFalse(self.path.with_name("registry.json.lock").exists())

    def test_fsync_failure_preserves_both_registry_files(self):
        self.refresh()
        before = self.path.read_bytes(), self.backup.read_bytes()
        self.next_roster([athlete(), athlete("456")])
        with patch("player_profiles.registry.os.fsync", side_effect=OSError("disk failure")), self.assertRaises(OSError):
            self.refresh()
        self.assertEqual(before, (self.path.read_bytes(), self.backup.read_bytes()))
        self.assertFalse(list(self.fixture.root.glob("*.tmp")))

    def test_corrupt_primary_requires_explicit_recovery(self):
        first = self.refresh()
        self.next_roster([athlete(), athlete("456")])
        self.refresh()
        self.path.write_bytes(b"corrupt primary")
        with self.assertRaises(ContractError):
            load_registry(self.path)
        recovered = recover_registry(self.path)
        self.assertEqual(recovered, first.registry)
        self.assertEqual(load_registry(self.path), first.registry)
        # New enrollment remains deterministic even after recovery to the prior revision.
        rebuilt = self.refresh()
        self.assertIn(permanent_id("espn_athlete", "456"), {e.mapping.entity_id for e in rebuilt.registry.entries})

    def test_missing_primary_with_backup_cannot_silently_reset(self):
        first = self.refresh()
        self.path.unlink()
        with self.assertRaisesRegex(ContractError, "recover explicitly"):
            self.refresh()
        self.assertEqual(recover_registry(self.path), first.registry)

    def test_bad_backup_cannot_replace_corrupt_primary(self):
        self.refresh()
        self.path.write_bytes(b"bad primary")
        self.backup.write_bytes(b"bad backup")
        with self.assertRaises(ContractError):
            recover_registry(self.path)
        self.assertEqual(self.path.read_bytes(), b"bad primary")
        self.assertEqual(self.backup.read_bytes(), b"bad backup")

    def test_recovery_keeps_valid_primary(self):
        first = self.refresh()
        self.backup.write_bytes(b"bad backup")
        self.assertEqual(recover_registry(self.path), first.registry)

    def test_registry_checksum_rejects_changed_content(self):
        self.refresh()
        document = json.loads(self.path.read_bytes())
        document["body"]["revision"] += 1
        self.path.write_text(json.dumps(document), encoding="utf-8")
        with self.assertRaisesRegex(ContractError, "checksum"):
            load_registry(self.path)

    def test_recovery_publication_failure_leaves_both_files_untouched(self):
        self.refresh()
        self.path.write_bytes(b"damaged primary")
        before = self.path.read_bytes(), self.backup.read_bytes()
        with patch("player_profiles.registry.os.replace", side_effect=OSError("recovery failure")), self.assertRaises(OSError):
            recover_registry(self.path)
        self.assertEqual(before, (self.path.read_bytes(), self.backup.read_bytes()))
        self.assertFalse(list(self.fixture.root.glob("*.tmp")))

    def test_failed_initial_publication_requires_explicit_recovery(self):
        real_replace = os.replace

        def fail_primary(src, dst):
            if Path(dst) == self.path:
                raise OSError("initial publication failure")
            return real_replace(src, dst)

        with patch("player_profiles.registry.os.replace", side_effect=fail_primary), self.assertRaises(OSError):
            self.refresh()
        self.assertFalse(self.path.exists())
        with self.assertRaisesRegex(ContractError, "recover explicitly"):
            self.refresh()
        recovered = recover_registry(self.path)
        self.assertEqual(recovered.entries[0].mapping.entity_id, permanent_id("espn_athlete", "123"))

    def test_missing_identity_is_preserved_in_quarantine_with_evidence(self):
        self.next_roster([athlete(id=None)])
        result = self.refresh()
        self.assertFalse(result.profiles)
        self.assertFalse(result.registry.entries)
        self.assertEqual(result.registry.quarantine[0].code, "invalid_identity")
        self.assertIsNone(result.registry.quarantine[0].provider_id)
        self.assertTrue(result.registry.quarantine[0].evidence)
        self.assertEqual(load_registry(self.path), result.registry)

    def test_source_metadata_conflict_is_quarantined(self):
        first = self.refresh()
        # The same source ID must not silently acquire different evidence bytes.
        self.fixture.document["athletes"][0]["items"][0]["displayName"] = "Changed Name"
        self.fixture.save()
        result = self.refresh()
        self.assertFalse(result.profiles)
        self.assertEqual(result.registry.entries, first.registry.entries)
        self.assertEqual(result.registry.quarantine[0].code, "identity_conflict")

    def test_refresh_does_not_modify_source_inputs(self):
        inputs = {p: p.read_bytes() for p in self.fixture.root.rglob("*") if p.is_file()}
        self.refresh()
        self.assertEqual(inputs, {p: p.read_bytes() for p in inputs})


if __name__ == "__main__":
    unittest.main()
