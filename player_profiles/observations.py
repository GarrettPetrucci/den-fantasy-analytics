"""Read-only injury/depth observations, separate from biography and identity storage.

The hash-pinned validated intake's explicit ESPN-owned player rows are the join
boundary. Standalone rows without ESPN IDs are never linked by name/CBS ID.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
from pathlib import Path

from .adapters.espn import TEAM_ALIASES, inside, optional_string, parse_time
from .identity import ContractError, text
from .registry import canonical, primitive
from .schemas import FieldProvenance, InjuryState, SourceEvidence, WeeklySnapshot, integer, verify_evidence_bytes


MAX_AGE_HOURS = 24
VALUE_FIELDS = ("injury_description", "game_status", "practice_status", "reserve_status",
                "depth_role", "depth_rank", "estimated_return_date", "return_classification")
OBSERVATION_COLUMNS = VALUE_FIELDS + ("injury_freshness", "practice_freshness", "depth_freshness", "return_freshness",
                                    "practice_observation_date", "observations_ref")
INJURY_FIELDS = {"injury_description": "description", "game_status": "game_status", "practice_status": "practice_status",
                 "reserve_status": "reserve_status", "estimated_return_date": "estimated_return_date",
                 "return_classification": "return_classification"}


@dataclass(frozen=True)
class Observation:
    value: object
    sources: tuple[SourceEvidence, ...]
    freshness: str
    observed_at: datetime | None = None
    observation_date: date | None = None
    classification: str = "reported"
    details_json: str = "{}"


@dataclass(frozen=True)
class Enrichment:
    records: dict
    diagnostics: tuple
    inputs: tuple
    cutoff: datetime
    matched_by_kind: dict
    source_metadata: dict


def freshness(cutoff, observed=None, observation_date=None, forced_stale=False):
    clock = observed
    if clock is None and observation_date is not None:
        clock = datetime.combine(observation_date, time.min, timezone.utc)
    if clock is not None and clock > cutoff:
        raise ContractError("Observation follows requested cutoff")
    if forced_stale:
        return "stale"
    if clock is None:
        return "unknown"
    return "stale" if cutoff - clock > timedelta(hours=MAX_AGE_HOURS) else "current"


def source_from_record(record):
    values = dict(record)
    for key in ("retrieved_at", "effective_at", "published_at"):
        values[key] = parse_time(values[key]) if values[key] is not None else None
    return SourceEvidence(**values)


def load_observations(injury_root, result):
    root = Path(injury_root).resolve()
    manifest_path = inside(root, Path(result.manifest))
    payload = manifest_path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != result.manifest_sha256:
        raise ContractError("Injury snapshot hash changed")
    snapshot = json.loads(payload)
    profiles = {p.identity.provider_id: p for p in result.profiles}
    diagnostics = []
    inputs = {str(manifest_path): result.manifest_sha256}
    candidates = defaultdict(lambda: defaultdict(list))
    source_cache = {}
    blocked = set()
    matches = defaultdict(set)

    def diagnostic(code, pid=None, field=None):
        diagnostics.append(dict(code=code, espn_id=pid, field=field))

    def authenticate(source_id, override=None):
        metadata = snapshot.get("sources", {}).get(source_id)
        if not isinstance(metadata, dict) or not metadata.get("sha256"):
            raise ContractError("Source lacks authenticated archive metadata")
        relative = Path(metadata.get("archive_path", ""))
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ContractError("Invalid injury source archive path")
        archive = inside(root, root / relative)
        # Frozen references retain the producer's pre-migration collections path.
        # Follow its documented read-only relocation, never guess by basename.
        if not archive.is_file() and relative.parts[0] == "collections":
            archive = inside(root, root / "_internal" / relative)
        cache_key = (source_id, metadata["sha256"])
        if cache_key not in source_cache:
            retrieved = parse_time(metadata["retrieved_at"])
            published = parse_time(metadata["published_at"]) if metadata.get("published_at") else None
            effective = parse_time(metadata["updated_at"]) if metadata.get("updated_at") else retrieved
            source = SourceEvidence(source_id, "injury_intake", str(archive), metadata["sha256"], retrieved, effective, published)
            verify_evidence_bytes(source, archive.read_bytes())
            source_cache[cache_key] = source
            inputs[str(archive)] = source.sha256
        source = source_cache[cache_key]
        source.validate_cutoff(result.as_of)
        if override:
            if override.get("sha256") != source.sha256 or override.get("archive_path") != metadata["archive_path"]:
                raise ContractError("Observation source reference conflicts with intake metadata")
            for key in ("retrieved_at", "original_retrieved_at", "payload_timestamp", "source_published_at",
                        "injury_update_at", "http_date"):
                if override.get(key) and parse_time(override[key]) > result.as_of:
                    raise ContractError("Source clock follows cutoff")
        return source

    def bind(row, field):
        pid = row.get("espn_id")
        if not pid:
            diagnostic("missing_espn_id", None, field)
            return None
        profile = profiles.get(str(pid))
        if profile is None:
            diagnostic("unmatched_espn_id", str(pid), field)
            return None
        if (TEAM_ALIASES.get(row.get("team"), row.get("team")) != profile.weekly.team or
                ("K" if row.get("position") == "PK" else row.get("position")) != profile.position):
            diagnostic("identity_context_conflict", str(pid), field)
            return None
        matches[field].add(str(pid))
        return str(pid)

    def add(pid, field, value, source_ids, *, observed=None, observed_date=None, forced_stale=False,
            details=None, overrides=None, classification="reported"):
        if value is None or value == "":
            return
        try:
            if field == "depth_rank":
                integer(value, "depth_rank", 1, 100)
            elif field == "estimated_return_date":
                if type(value) is not date:
                    raise ContractError("Return value must be a date")
            else:
                text(value, field)
            sources = tuple(authenticate(sid, (overrides or {}).get(sid)) for sid in sorted(set(source_ids)))
            if not sources:
                raise ContractError("Missing field source references")
            if observed_date is not None and observed_date > result.as_of.date():
                raise ContractError("Observation date follows cutoff")
            state = freshness(result.as_of, observed, observed_date, forced_stale)
            candidates[pid][field].append(Observation(value, sources, state, observed, observed_date,
                                                       classification, canonical(details or {})))
        except ContractError as exc:
            # Hash failures and path escapes are source-integrity failures, not missing facts.
            if "hash mismatch" in str(exc) or "escapes" in str(exc) or "conflicts with intake" in str(exc):
                raise
            diagnostic("rejected_evidence: " + str(exc), pid, field)

    if parse_time(snapshot["captured_at"]) > result.as_of:
        diagnostic("snapshot_after_cutoff")
        return Enrichment({}, tuple(diagnostics), tuple(sorted(inputs.items())), result.as_of, {}, {})

    players = snapshot.get("players", [])
    counts = Counter(str(p["espn_id"]) for p in players if p.get("espn_id"))
    for index, row in enumerate(players):
        pid = bind(row, "player_status")
        if pid is None:
            continue
        if counts[pid] != 1:
            diagnostic("duplicate_status_identity", pid)
            continue
        conflicts = {c.get("field") for c in row.get("conflicts", [])}
        raw_date = row.get("status_updated_at")
        observed = None
        if isinstance(raw_date, str) and len(raw_date) >= 10 and raw_date[4:5] == "-":
            try:
                observed = parse_time(raw_date)
            except ContractError:
                pass
        ids = [sid for sid in row.get("source_ids", []) if snapshot.get("sources", {}).get(sid, {}).get("sha256")
               and not snapshot["sources"][sid].get("name", "").startswith("depth")]
        details = dict(basis="validated_intake_espn_id", field_path=f"players[{index}]", record=row,
                       status_updated_at_raw=raw_date, date_precision=row.get("date_precision"))
        for source_field, output in (("injury", "injury_description"), ("game_status", "game_status"), ("reserve_status", "reserve_status")):
            if source_field in conflicts:
                diagnostic("conflicting_field", pid, output)
                blocked.add((pid, output))
                continue
            add(pid, output, row.get(source_field), ids, observed=observed,
                forced_stale=bool(row.get("reserve_status_stale")) if source_field == "reserve_status" else False,
                details=details)
        sessions = row.get("practice_observations", []) or ([row["practice_observation"]] if row.get("practice_observation") else [])
        valid_dates = []
        for session in sessions:
            try:
                session_date = date.fromisoformat(session["practice_date"])
            except (KeyError, TypeError, ValueError):
                diagnostic("invalid_practice_date", pid, "practice_status")
                continue
            if session_date > result.as_of.date():
                diagnostic("future_practice_observation", pid, "practice_status")
                continue
            valid_dates.append((session_date, session))
        if "practice_status" in conflicts:
            diagnostic("conflicting_field", pid, "practice_status")
            blocked.add((pid, "practice_status"))
        elif valid_dates:
            latest = max(day for day, _ in valid_dates)
            for day, session in valid_dates:
                if day == latest:
                    try:
                        for key in ("source_published_at", "source_updated_at"):
                            value = session.get(key)
                            if not value:
                                continue
                            # Existing practice records can carry a date-only update.
                            # Validate that date without inventing a timezone or time.
                            later = date.fromisoformat(value) > result.as_of.date() if len(value) == 10 else parse_time(value) > result.as_of
                            if later:
                                raise ContractError("Practice source timestamp follows cutoff")
                    except (ContractError, ValueError, TypeError):
                        diagnostic("future_or_invalid_practice_clock", pid, "practice_status")
                        continue
                    add(pid, "practice_status", session.get("practice_status"), session.get("source_ids", []),
                        observed_date=day, details=dict(details, practice_observation=session), classification="reported_participation")
        # Roles are imported from explicit ESPN-owned normalized player rows only.
        depth_ids = [sid for sid in row.get("source_ids", []) if snapshot.get("sources", {}).get(sid, {}).get("name", "").startswith("depth")]
        team_context = snapshot.get("teams", {}).get(row.get("team"), {})
        depth_time = parse_time(team_context["depth_snapshot_at"]) if team_context.get("depth_snapshot_at") else None
        fallback = team_context.get("depth_source_mode") == "LAST_KNOWN_GOOD"
        for source_field, output in (("current_role", "depth_role"), ("depth_rank", "depth_rank")):
            if source_field in conflicts:
                diagnostic("conflicting_field", pid, output)
                blocked.add((pid, output))
            else:
                add(pid, output, row.get(source_field), depth_ids, observed=depth_time,
                    forced_stale=fallback, details=dict(details, depth_context=team_context))

    for index, row in enumerate(snapshot.get("depth_charts", [])):
        # No fallback to player_key, names, or CBS IDs, even for identical names.
        pid = bind(row, "standalone_depth")
        if pid is None:
            continue
        observed = parse_time(row["captured_at"]) if row.get("captured_at") else None
        for source_field, output in (("role", "depth_role"), ("depth_rank", "depth_rank")):
            add(pid, output, row.get(source_field), row.get("source_ids", []), observed=observed,
                forced_stale=row.get("depth_source_mode") == "LAST_KNOWN_GOOD",
                details=dict(field_path=f"depth_charts[{index}]", record=row))

    returns = snapshot.get("espn_estimated_returns", {})
    if returns and returns.get("collection_status") != "collected":
        diagnostic("return_collection_not_validated")
    current_ids = {oid for values in returns.get("current_observation_ids", {}).values() for oid in values} if returns.get("collection_status") == "collected" else set()
    for row in returns.get("observations", []):
        if row.get("observation_id") not in current_ids:
            continue
        pid = bind(row, "estimated_return_date")
        if pid is None:
            continue
        if row.get("identity_match_basis") != "provider_id" or row.get("identity_match_status") != "MATCHED":
            diagnostic("unverified_return_identity", pid, "estimated_return_date")
            continue
        overrides = {s["source_id"]: s for s in row.get("source_evidence", [])}
        clocks = [parse_time(s[key]) for s in overrides.values() for key in ("http_date", "payload_timestamp", "injury_update_at") if s.get(key)]
        observed = min(clocks) if clocks else None
        forced_stale = any(s.get("acquisition") != "live" for s in overrides.values())
        # HTTP cache age must not reset the source clock on a later retrieval.
        for item in overrides.values():
            if item.get("http_age_seconds") is not None:
                age = int(item["http_age_seconds"])
                if age < 0:
                    forced_stale = True
                elif item.get("retrieved_at"):
                    cache_clock = parse_time(item["retrieved_at"]) - timedelta(seconds=age)
                    observed = min(observed, cache_clock) if observed else cache_clock
        details = dict(basis="provider_id", record=row, confirmation_category="espn_estimate_only",
                       official_confirmation_status="not_evaluated")
        args = dict(observed=observed, forced_stale=forced_stale, details=details, overrides=overrides)
        add(pid, "game_status", row.get("injury_status"), overrides, **args)
        if row.get("date_state") == "valid" and row.get("estimated_return_date"):
            target = date.fromisoformat(row["estimated_return_date"])
            add(pid, "estimated_return_date", target, overrides, classification="estimated", **args)
            add(pid, "return_classification", "estimated", overrides, classification="estimated", **args)

    records = {}
    for pid, fields in sorted(candidates.items()):
        chosen = {}
        for field, options in sorted(fields.items()):
            if (pid, field) in blocked:
                continue
            if len({canonical(primitive(o.value)) for o in options}) != 1:
                diagnostic("conflicting_observations", pid, field)
                continue
            # Preserve every supporting observation, not just the chosen CSV value.
            chosen[field] = tuple(options)
        records[pid] = chosen
    # A conflicted return date cannot retain an isolated classification.
    for fields in records.values():
        if "estimated_return_date" not in fields:
            fields.pop("return_classification", None)
    used_sources = {s.source_id for fields in records.values() for options in fields.values()
                    for option in options for s in option.sources}
    return Enrichment(records, tuple(diagnostics), tuple(sorted(inputs.items())), result.as_of,
                      {kind: len(ids) for kind, ids in sorted(matches.items())},
                      {sid: snapshot["sources"][sid] for sid in sorted(used_sources)})


def enrich_profile(profile, fields):
    """Build a changing WeeklySnapshot; biography and identity stay untouched."""
    injury = {}
    proof = list(profile.weekly.provenance)
    values = {}
    for field, options in fields.items():
        value = options[0].value
        sources = tuple({s: None for o in options for s in o.sources})
        if field in INJURY_FIELDS:
            target = INJURY_FIELDS[field]
            injury[target] = value
            proof.append(FieldProvenance("injury." + target, sources))
        else:
            values[field] = value
            proof.append(FieldProvenance(field, sources))
    weekly = replace(profile.weekly, injury=InjuryState(**injury) if injury else None,
                     provenance=tuple(proof), **values)
    weekly.__post_init__()
    return weekly


def flatten_fields(fields, entity_id):
    row = {field: options[0].value for field, options in fields.items()}
    for name, keys in (("injury", ("injury_description", "game_status", "reserve_status")),
                       ("practice", ("practice_status",)), ("depth", ("depth_role", "depth_rank")),
                       ("return", ("estimated_return_date",))):
        states = [o.freshness for key in keys for o in fields.get(key, ())]
        row[name + "_freshness"] = "stale" if "stale" in states else "unknown" if not states or "unknown" in states else "current"
    dates = [o.observation_date for o in fields.get("practice_status", ()) if o.observation_date]
    row["practice_observation_date"] = max(dates) if dates else None
    row["observations_ref"] = entity_id
    return row


def serialize_enrichment(enrichment, profiles):
    records = {}
    for profile in profiles:
        if profile.position not in {"QB", "RB", "WR", "TE", "K"}:
            continue
        fields = enrichment.records.get(profile.identity.provider_id, {})
        enrich_profile(profile, fields)  # Existing injury/provenance contracts apply.
        records[profile.identity.entity_id] = dict(espn_id=profile.identity.provider_id, team=profile.weekly.team,
                                                  position=profile.position, fields={k: primitive(v) for k, v in fields.items()})
    return dict(schema_version=1, cutoff=primitive(enrichment.cutoff), max_age_hours=MAX_AGE_HOURS,
                inputs=dict(enrichment.inputs), records=records, diagnostics=list(enrichment.diagnostics),
                matched_by_kind=enrichment.matched_by_kind,
                source_metadata=enrichment.source_metadata,
                note="Freshness is evaluated at the frozen cutoff, never implied current at viewing time")


def validate_observation_export(payload, position_rows, context):
    """Validate portable observation metadata and CSV fields without live I/O."""
    document = json.loads(payload)
    if document.get("schema_version") != 1 or document.get("cutoff") != context["as_of"] or document.get("max_age_hours") != MAX_AGE_HOURS:
        raise ContractError("Observation schema/cutoff/policy mismatch")
    rows = {row["entity_id"]: row for row in position_rows}
    if set(document["records"]) != set(rows):
        raise ContractError("Observation record membership mismatch")
    cutoff = parse_time(document["cutoff"])
    for entity_id, record in document["records"].items():
        row = rows[entity_id]
        if any(record[key] != row[column] for key, column in (("espn_id", "espn_id"), ("team", "team"), ("position", "position"))):
            raise ContractError("Observation identity/context disagrees with CSV")
        fields = {}
        proof = []
        injury, depth = {}, {}
        if set(record["fields"]) - set(VALUE_FIELDS):
            raise ContractError("Unknown observation field")
        for field, options in record["fields"].items():
            if not options:
                raise ContractError("Empty observation evidence")
            parsed = []
            for option in options:
                value = option["value"]
                if field == "estimated_return_date":
                    value = date.fromisoformat(value)
                sources = tuple(source_from_record(s) for s in option["sources"])
                observed = parse_time(option["observed_at"]) if option["observed_at"] else None
                day = date.fromisoformat(option["observation_date"]) if option["observation_date"] else None
                observed_state = freshness(cutoff, observed, day)
                if option["freshness"] not in {"current", "stale", "unknown"} or (option["freshness"] == "current" and observed_state != "current"):
                    raise ContractError("Stale/unknown observation mislabeled current")
                for source in sources:
                    source.validate_cutoff(cutoff)
                    original_source = document["source_metadata"].get(source.source_id)
                    if (not original_source or original_source.get("sha256") != source.sha256 or
                            parse_time(original_source["retrieved_at"]) != source.retrieved_at):
                        raise ContractError("Observation source metadata disagrees with field evidence")
                details = json.loads(option["details_json"])
                original = details.get("record", {})
                if str(original.get("espn_id")) != row["espn_id"]:
                    raise ContractError("Observation evidence lacks the same explicit ESPN ID")
                if option["classification"] not in {"reported", "reported_participation", "estimated", "confirmed"}:
                    raise ContractError("Unknown observation classification")
                if field in {"estimated_return_date", "return_classification"} and option["classification"] != "estimated":
                    raise ContractError("ESPN return estimate cannot become confirmed")
                parsed.append(Observation(value, sources, option["freshness"], observed, day,
                                          option["classification"], option["details_json"]))
            if len({canonical(primitive(o.value)) for o in parsed}) != 1:
                raise ContractError("Conflicting accepted observations")
            fields[field] = tuple(parsed)
            target = "injury." + INJURY_FIELDS[field] if field in INJURY_FIELDS else field
            proof.append(FieldProvenance(target, tuple({s: None for o in parsed for s in o.sources})))
            if field in INJURY_FIELDS:
                injury[INJURY_FIELDS[field]] = parsed[0].value
            else:
                depth[field] = parsed[0].value
        WeeklySnapshot(entity_id, int(row["season"]), int(row["report_week"]), int(row["completed_through_week"]), cutoff,
                       tuple(proof), injury=InjuryState(**injury) if injury else None, **depth)
        expected = flatten_fields(fields, entity_id)
        for field in OBSERVATION_COLUMNS:
            value = expected.get(field)
            if row[field] != ("" if value is None else str(primitive(value))):
                raise ContractError(f"Observation CSV/evidence mismatch: {field}")
    coverage = {}
    for position in ("QB", "RB", "WR", "TE", "K"):
        selected = [r for r in position_rows if r["position"] == position]
        coverage[position] = dict(players=len(selected), fields={field: sum(bool(r[field]) for r in selected) for field in VALUE_FIELDS},
                                  freshness={kind: dict(Counter(r[kind + "_freshness"] for r in selected))
                                             for kind in ("injury", "practice", "depth", "return")})
    return dict(coverage=coverage, matched_by_kind=document.get("matched_by_kind", {}),
                diagnostic_counts=dict(Counter(d["code"] for d in document["diagnostics"])),
                unresolved_by_kind=dict(Counter(d["field"] for d in document["diagnostics"]
                                                if d["code"] in {"missing_espn_id", "unmatched_espn_id", "identity_context_conflict"})),
                diagnostics=document["diagnostics"], input_files=len(document["inputs"]),
                max_age_hours=MAX_AGE_HOURS)
