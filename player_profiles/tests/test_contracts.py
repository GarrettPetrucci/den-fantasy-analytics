from dataclasses import FrozenInstanceError, replace
from datetime import date, datetime, timedelta, timezone
import hashlib
import unittest

from player_profiles.identity import (
    ContractError, EntityType, IdentityMapping, MatchStatus, new_entity_id,
    validate_entity_id, validate_identity_registry,
)
from player_profiles.schemas import (
    DraftDetails, FieldProvenance, InjuryState, MasterBiography, SourceEvidence,
    WeeklySnapshot, age_on, verify_evidence_bytes,
)


AS_OF = datetime(2026, 10, 18, 20, tzinfo=timezone.utc)
ATHLETE = "athlete:11111111-1111-4111-8111-111111111111"
OTHER = "athlete:22222222-2222-4222-8222-222222222222"
DST = "dst:33333333-3333-4333-8333-333333333333"
PAYLOAD = b"synthetic provider identity evidence"


def evidence(**changes):
    args = dict(source_id="synthetic-roster", provider="espn_athlete",
                locator="fixture:roster", sha256=hashlib.sha256(PAYLOAD).hexdigest(),
                retrieved_at=AS_OF, effective_at=AS_OF - timedelta(hours=1))
    args.update(changes)
    return SourceEvidence(**args)


def proof(*names, source=None):
    return tuple(FieldProvenance(name, (source or evidence(),)) for name in names)


def mapping(**changes):
    args = dict(provider="espn_athlete", provider_id="123", status=MatchStatus.VERIFIED,
                entity_id=ATHLETE, evidence=(evidence(),), basis="exact_provider_id")
    args.update(changes)
    return IdentityMapping(**args)


def biography(**changes):
    args = dict(entity_id=ATHLETE, display_name="Synthetic Athlete", as_of=AS_OF,
                provenance=proof("display_name"))
    args.update(changes)
    return MasterBiography(**args)


def snapshot(**changes):
    args = dict(entity_id=ATHLETE, season=2026, report_week=6,
                completed_through_week=5, as_of=AS_OF, provenance=())
    args.update(changes)
    return WeeklySnapshot(**args)


class IdentityTests(unittest.TestCase):
    def test_new_ids_have_distinct_explicit_namespaces(self):
        ids = {new_entity_id(EntityType.ATHLETE) for _ in range(10)}
        self.assertEqual(len(ids), 10)
        self.assertTrue(all(validate_entity_id(x) is EntityType.ATHLETE for x in ids))
        self.assertIs(validate_entity_id(new_entity_id(EntityType.DST)), EntityType.DST)

    def test_name_team_and_provider_keys_are_not_entity_ids(self):
        for value in ("player:123", "athlete:123", "name:NYJ:RB", "espn:123", "", None):
            with self.subTest(value=value), self.assertRaises(ContractError):
                validate_entity_id(value)

    def test_records_are_immutable(self):
        with self.assertRaises(FrozenInstanceError):
            mapping().entity_id = OTHER

    def test_duplicate_and_conflicting_provider_ids_fail(self):
        for second in (mapping(), mapping(entity_id=OTHER)):
            with self.subTest(second=second), self.assertRaises(ContractError):
                validate_identity_registry((mapping(), second))

    def test_competing_current_ids_for_same_provider_fail(self):
        with self.assertRaises(ContractError):
            validate_identity_registry((mapping(), mapping(provider_id="456")))

    def test_namespaced_provider_ids_can_overlap(self):
        validate_identity_registry((mapping(), mapping(provider="fantasypros")))

    def test_provider_namespace_is_canonical_and_id_is_text(self):
        for change in ({"provider": "ESPN Athlete"}, {"provider_id": 123}, {"provider_id": "abc"}):
            with self.subTest(change=change), self.assertRaises(ContractError):
                mapping(**change)

    def test_alternate_spellings_cannot_bypass_espn_id_collision_checks(self):
        for value in ("0123", "0", "１２３", "+123", "123 "):
            with self.subTest(value=value), self.assertRaises(ContractError):
                mapping(provider_id=value)

    def test_verified_identity_requires_proof_and_id_basis(self):
        for change in ({"evidence": ()}, {"basis": "exact_name_team_position"}, {"entity_id": None}):
            with self.subTest(change=change), self.assertRaises(ContractError):
                mapping(**change)

    def test_athlete_and_team_provider_namespaces_cannot_cross(self):
        with self.assertRaises(ContractError):
            mapping(entity_id=DST)
        with self.assertRaises(ContractError):
            mapping(provider="espn_team")
        mapping(provider="espn_team", entity_id=DST)

    def test_unresolved_and_conflict_keep_candidates_without_binding(self):
        for status in (MatchStatus.UNRESOLVED, MatchStatus.CONFLICT):
            row = IdentityMapping("draftsharks", "123", status, reason="No authenticated bridge",
                                  candidate_entity_ids=(ATHLETE, OTHER))
            self.assertIsNone(row.entity_id)
            validate_identity_registry((row,))

    def test_unverified_cannot_assert_entity_or_omit_reason(self):
        for kwargs in ({"entity_id": ATHLETE, "reason": "Unproven"}, {}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ContractError):
                IdentityMapping("draftsharks", "123", MatchStatus.UNRESOLVED, **kwargs)

    def test_identity_evidence_must_respect_replay_cutoff(self):
        with self.assertRaises(ContractError):
            validate_identity_registry((mapping(),), as_of=AS_OF - timedelta(seconds=1))


class BiographyTests(unittest.TestCase):
    def test_unknown_biography_and_draft_are_nullable(self):
        row = biography()
        self.assertIsNone(row.dob)
        self.assertIsNone(row.draft)
        self.assertIsNone(DraftDetails().undrafted)

    def test_populated_fields_require_individual_provenance(self):
        with self.assertRaises(ContractError):
            biography(college="Synthetic College")
        biography(college="Synthetic College", provenance=proof("display_name", "college"))

    def test_empty_and_sentinel_measurements_are_not_unknown(self):
        for change in ({"college": ""}, {"height_inches": 0}, {"weight_pounds": float("nan")},
                       {"height_inches": True}, {"weight_pounds": float("inf")}):
            with self.subTest(change=change), self.assertRaises(ContractError):
                biography(**change)

    def test_age_before_on_and_after_birthday(self):
        dob = date(2000, 10, 18)
        self.assertEqual(age_on(dob, date(2026, 10, 17)), 25)
        self.assertEqual(age_on(dob, date(2026, 10, 18)), 26)
        self.assertEqual(age_on(dob, date(2026, 10, 19)), 26)

    def test_leap_day_age_convention(self):
        self.assertEqual(age_on(date(2000, 2, 29), date(2025, 2, 28)), 24)
        self.assertEqual(age_on(date(2000, 2, 29), date(2025, 3, 1)), 25)

    def test_future_dob_and_datetime_instead_of_date_fail(self):
        for dob in (date(2027, 1, 1), AS_OF):
            with self.subTest(dob=dob), self.assertRaises(ContractError):
                biography(dob=dob, provenance=proof("display_name", "dob"))

    def test_unknown_draft_is_distinct_from_undrafted(self):
        self.assertIsNone(DraftDetails().undrafted)
        self.assertIs(DraftDetails(undrafted=True).undrafted, True)
        with self.assertRaises(ContractError):
            DraftDetails(undrafted=True, round=1)
        with self.assertRaises(ContractError):
            DraftDetails(round=True)

    def test_each_draft_field_has_its_own_provenance(self):
        draft = DraftDetails(year=2020, round=2)
        with self.assertRaises(ContractError):
            biography(draft=draft, provenance=proof("display_name", "draft.year"))
        biography(draft=draft, provenance=proof("display_name", "draft.year", "draft.round"))

    def test_dst_has_team_identity_without_athlete_biography(self):
        biography(entity_id=DST, display_name="Synthetic Defense")
        with self.assertRaises(ContractError):
            biography(entity_id=DST, college="College")


class ProvenanceAndSnapshotTests(unittest.TestCase):
    def test_matching_hash_passes_and_changed_bytes_fail(self):
        verify_evidence_bytes(evidence(), PAYLOAD)
        with self.assertRaises(ContractError):
            verify_evidence_bytes(evidence(), PAYLOAD + b"changed")

    def test_source_timestamp_and_hash_validation(self):
        for change in ({"sha256": "invalid"}, {"retrieved_at": datetime(2026, 10, 18)},
                       {"published_at": AS_OF + timedelta(seconds=1)}):
            with self.subTest(change=change), self.assertRaises(ContractError):
                evidence(**change)

    def test_cutoff_includes_equal_timestamps_and_timezone_equivalents(self):
        evidence().validate_cutoff(AS_OF)
        evidence().validate_cutoff(AS_OF.astimezone(timezone(timedelta(hours=-4))))

    def test_late_retrieval_cannot_backfill_historical_snapshot(self):
        late = evidence(retrieved_at=AS_OF + timedelta(days=1))
        with self.assertRaises(ContractError):
            snapshot(team="NYJ", provenance=proof("team", source=late))

    def test_future_effective_date_cannot_enter_snapshot(self):
        future = evidence(effective_at=AS_OF + timedelta(seconds=1))
        with self.assertRaises(ContractError):
            snapshot(team="NYJ", provenance=proof("team", source=future))

    def test_injury_unknown_does_not_assert_healthy(self):
        self.assertIsNone(snapshot().injury)
        self.assertIsNone(snapshot(injury=InjuryState()).injury.game_status)
        self.assertEqual(snapshot().freshness, "unknown")

    def test_injury_fields_require_separate_evidence(self):
        injury = InjuryState(description="Ankle", game_status="Questionable")
        with self.assertRaises(ContractError):
            snapshot(injury=injury, provenance=proof("injury.description"))
        snapshot(injury=injury, provenance=proof("injury.description", "injury.game_status"))

    def test_future_return_estimate_is_not_future_observation(self):
        injury = InjuryState(estimated_return_date=date(2026, 11, 1), return_classification="estimated")
        snapshot(injury=injury, provenance=proof("injury.estimated_return_date", "injury.return_classification"))
        with self.assertRaises(ContractError):
            InjuryState(estimated_return_date=date(2026, 11, 1))

    def test_report_week_and_completed_games_remain_distinct(self):
        self.assertEqual(snapshot().completed_through_week, 5)
        snapshot(report_week=1, completed_through_week=0)
        for completed in (6, -1, True):
            with self.subTest(completed=completed), self.assertRaises(ContractError):
                snapshot(completed_through_week=completed)

    def test_current_and_historical_team_states_are_independent(self):
        old = snapshot(team="NYJ", provenance=proof("team"))
        new = replace(old, team="BUF")
        self.assertEqual(old.team, "NYJ")
        self.assertEqual(new.team, "BUF")

    def test_kicker_supported_and_dst_cannot_receive_athlete_state(self):
        snapshot(position="K", provenance=proof("position"))
        snapshot(entity_id=DST, position="DST", provenance=proof("position"))
        with self.assertRaises(ContractError):
            snapshot(entity_id=DST, injury=InjuryState())
        with self.assertRaises(ContractError):
            snapshot(position="PK", provenance=proof("position"))

    def test_experience_requires_convention_and_zero_is_valid(self):
        with self.assertRaises(ContractError):
            snapshot(experience_years=0)
        snapshot(experience_years=0, experience_convention="provider years",
                 provenance=proof("experience_years", "experience_convention"))

    def test_unknown_schema_versions_fail(self):
        for build in (biography, snapshot, mapping):
            for value in (2, True):
                with self.subTest(build=build.__name__, value=value), self.assertRaises(ContractError):
                    build(schema_version=value)

    def test_mutable_collections_and_duplicate_provenance_fail(self):
        with self.assertRaises(ContractError):
            biography(aliases=[])
        with self.assertRaises(ContractError):
            biography(provenance=proof("display_name", "display_name"))
        with self.assertRaises(ContractError):
            FieldProvenance("team", [evidence()])


if __name__ == "__main__":
    unittest.main()
