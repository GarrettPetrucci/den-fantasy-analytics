"""Offline CSV bundles with an embedded registry and atomic current pointer."""
from collections import Counter
import csv
from dataclasses import replace
from datetime import date
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from . import SCHEMA_VERSION
from .adapters.espn import load_rosters, parse_time
from .identity import ContractError, EntityType, IdentityMapping, MatchStatus, validate_entity_id
from .registry import (
    IdentityRegistry, Quarantine, RegistryEntry, canonical, decode, encode,
    permanent_id, primitive, reconcile, registry_body, union_evidence, writer_lock,
)
from .schemas import (
    DraftDetails, FieldProvenance, MasterBiography, SourceEvidence, WeeklySnapshot, age_on,
    verify_evidence_bytes,
)
from .observations import (
    OBSERVATION_COLUMNS, flatten_fields, load_observations, serialize_enrichment,
    validate_observation_export,
)


POSITIONS = ("QB", "RB", "WR", "TE", "K")
CONTEXT = ("schema_version", "season", "report_week", "completed_through_week", "as_of", "freshness", "provenance_ref")
MASTER_FIELDS = (
    "entity_id", "entity_type", "espn_id", "name", "position", "source_position", "team",
    "dob", "age_as_of", "birth_city", "birth_state", "birth_country", "college",
    "height_inches", "weight_pounds", "experience_years", "experience_convention",
    "jersey", "roster_status", "headshot_url", "draft_year", "draft_round",
    "draft_overall_pick", "draft_team", "draft_undrafted",
) + CONTEXT
DST_FIELDS = ("entity_id", "entity_type", "espn_team_id", "name", "position", "team") + CONTEXT
CSV_FIELDS = {"players_master.csv": MASTER_FIELDS, **{p + ".csv": MASTER_FIELDS for p in POSITIONS}, "DST.csv": DST_FIELDS}


def csv_fields(enriched):
    return {**CSV_FIELDS, **{p + ".csv": MASTER_FIELDS + OBSERVATION_COLUMNS for p in POSITIONS}} if enriched else CSV_FIELDS


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def json_bytes(value):
    return (canonical(value) + "\n").encode("utf-8")


def cell(value):
    if value is None:
        return ""
    if type(value) is bool:
        return "true" if value else "false"
    return str(primitive(value))


def csv_bytes(columns, rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n", extrasaction="raise")
    writer.writeheader()
    writer.writerows({k: cell(row.get(k)) for k in columns} for row in rows)
    return stream.getvalue().encode("utf-8")


def source_key(source):
    return source.provider + ":" + source.source_id


def extract_teams(previous, result):
    """Team identities come from authenticated roster envelopes, never athletes."""
    entries = {(e.mapping.provider, e.mapping.provider_id): e for e in previous.entries}
    metadata_bytes = Path(result.manifest).read_bytes()
    if digest(metadata_bytes) != result.manifest_sha256:
        raise ContractError("Source manifest changed during export")
    metadata = json.loads(metadata_bytes)["sources"]
    candidates = []
    for source in result.sources:
        payload = Path(source.locator).read_bytes()
        verify_evidence_bytes(source, payload)
        document = json.loads(payload)
        team = document["team"]
        team_source = replace(source, provider="espn_team")
        candidates.append((str(team["id"]), team, team_source))
    counts = Counter(pid for pid, _, _ in candidates)
    accepted, quarantines = [], []
    for pid, team, source in sorted(candidates, key=lambda item: item[0]):
        old = entries.get(("espn_team", pid))
        reason = None
        if counts[pid] > 1:
            reason = "Duplicate ESPN team identity; all occurrences quarantined"
        elif old and old.mapping.status is not MatchStatus.VERIFIED:
            reason = "Existing team identity is unresolved"
        if reason:
            quarantines.append(Quarantine("espn_team", pid, "team_identity_conflict", reason, source.source_id, (source,)))
            continue
        entity_id = old.mapping.entity_id if old else permanent_id("espn_team", pid)
        try:
            mapping = IdentityMapping("espn_team", pid, MatchStatus.VERIFIED, entity_id,
                                      union_evidence(old.mapping.evidence if old else (), (source,)),
                                      old.mapping.basis if old else "exact_provider_id")
            code = team["abbreviation"]
            code = {"AZ": "ARI", "LA": "LAR", "JAC": "JAX", "WSH": "WAS"}.get(code, code)
            name = team.get("displayName") or team["abbreviation"]
            biography = MasterBiography(entity_id, name, result.as_of, (FieldProvenance("display_name", (source,)),))
            weekly = WeeklySnapshot(entity_id, result.season, result.report_week, result.report_week - 1,
                                    result.as_of, (FieldProvenance("team", (source,)), FieldProvenance("position", (source,))),
                                    team=code, position="DST")
            urls = (old.source_urls if old else ()) + (metadata[source.source_id]["url"],)
            entry = RegistryEntry(mapping, source_urls=tuple(sorted(set(urls))))
            entries[("espn_team", pid)] = entry
            accepted.append((biography, weekly, mapping))
        except ContractError as exc:
            quarantines.append(Quarantine("espn_team", pid, "team_identity_conflict", str(exc), source.source_id, (source,)))
    return tuple(entries[k] for k in sorted(entries)), tuple(accepted), tuple(quarantines)


def build_bundle(previous, result, observations=None):
    update = reconcile(previous, result)
    entries, teams, team_quarantine = extract_teams(update.registry, result)
    pending = {canonical(primitive(q)): q for q in update.registry.quarantine + team_quarantine}
    registry = IdentityRegistry(entries, tuple(pending[k] for k in sorted(pending)), previous.revision)
    if registry_body(registry) != registry_body(previous):
        registry = replace(registry, revision=previous.revision + 1)
    rows = {name: [] for name in CSV_FIELDS}
    columns = csv_fields(observations is not None)
    provenance = dict(schema_version=SCHEMA_VERSION, records={}, sources={})
    manifest_payload = Path(result.manifest).read_bytes()
    if digest(manifest_payload) != result.manifest_sha256:
        raise ContractError("Source manifest changed during export")
    manifest_sources = json.loads(manifest_payload)["sources"]

    def evidence(source):
        key = source_key(source)
        record = primitive(source)
        record["source_url"] = manifest_sources.get(source.source_id, {}).get("url")
        prior = provenance["sources"].get(key)
        if prior is not None and prior != record:
            raise ContractError("Conflicting field provenance source")
        provenance["sources"][key] = record
        return key

    def record_provenance(entity_id, mapping, field_groups):
        field_map = {}
        for name, sources in field_groups.items():
            field_map[name] = sorted({evidence(s) for s in sources})
        provenance["records"][entity_id] = dict(identity=primitive(mapping), fields=field_map)

    def context(weekly):
        return dict(schema_version=SCHEMA_VERSION, season=weekly.season, report_week=weekly.report_week,
                    completed_through_week=weekly.completed_through_week, as_of=primitive(weekly.as_of),
                    freshness=weekly.freshness, provenance_ref=weekly.entity_id)

    for profile in sorted(update.profiles, key=lambda p: p.identity.entity_id):
        bio, weekly, mapping = profile.biography, profile.weekly, profile.identity
        # Validate the same existing contracts immediately before flattening.
        bio.__post_init__()
        weekly.__post_init__()
        row = dict(entity_id=bio.entity_id, entity_type="athlete", espn_id=mapping.provider_id,
                   name=bio.display_name, position=profile.position, source_position=profile.source_position,
                   **{key: getattr(bio, key) for key in ("dob", "birth_city", "birth_state", "birth_country", "college", "height_inches", "weight_pounds")},
                   age_as_of=age_on(bio.dob, result.as_of.date()) if bio.dob else None,
                   **{key: getattr(weekly, key) for key in ("team", "experience_years", "experience_convention", "jersey", "roster_status", "headshot_url")},
                   **context(weekly))
        for key in ("year", "round", "overall_pick", "team", "undrafted"):
            row["draft_" + key] = getattr(bio.draft, key) if bio.draft else None
        field_map = {"entity_id": mapping.evidence, "espn_id": mapping.evidence}
        for item in bio.provenance + weekly.provenance:
            key = "name" if item.field == "display_name" else item.field.replace("draft.", "draft_")
            field_map[key] = item.sources
        if profile.position_provenance:
            field_map["position"] = profile.position_provenance.sources
            field_map["source_position"] = profile.position_provenance.sources
        if bio.dob:
            field_map["age_as_of"] = field_map["dob"]
        record_provenance(bio.entity_id, mapping, field_map)
        rows["players_master.csv"].append(row)
        if profile.position in POSITIONS:
            extra = flatten_fields(observations.records.get(mapping.provider_id, {}), bio.entity_id) if observations is not None else {}
            rows[profile.position + ".csv"].append(dict(row, **extra))
    for bio, weekly, mapping in sorted(teams, key=lambda t: t[0].entity_id):
        row = dict(entity_id=bio.entity_id, entity_type="dst", espn_team_id=mapping.provider_id,
                   name=bio.display_name, position="DST", team=weekly.team, **context(weekly))
        rows["DST.csv"].append(row)
        sources = mapping.evidence
        record_provenance(bio.entity_id, mapping, {key: sources for key in ("entity_id", "espn_team_id", "name", "position", "team")})
    payloads = {name: csv_bytes(columns[name], data) for name, data in rows.items()}
    if observations is not None:
        payloads["observations.json"] = json_bytes(serialize_enrichment(observations, update.profiles))
    payloads["registry.json"] = encode(registry)
    payloads["provenance.json"] = json_bytes(provenance)
    manifest = dict(schema_version=SCHEMA_VERSION, season=result.season, report_week=result.report_week,
                    completed_through_week=result.report_week - 1, as_of=primitive(result.as_of), run_id=result.run_id,
                    input_manifest=result.manifest, input_manifest_sha256=result.manifest_sha256,
                    input_pointer=result.pointer, registry_revision=registry.revision,
                    current_quarantined=update.quarantined + len(team_quarantine),
                    cumulative_quarantine=len(registry.quarantine), files={})
    manifest["export_schema_version"] = 2 if observations is not None else 1
    for name, payload in payloads.items():
        meta = dict(sha256=digest(payload), bytes=len(payload))
        if name in rows:
            meta.update(rows=len(rows[name]), columns=list(columns[name]))
        manifest["files"][name] = meta
    payloads["manifest.json"] = json_bytes(manifest)
    return payloads


def validate_bundle(directory):
    """Read-back validation, including cross-file memberships and registry IDs."""
    directory = Path(directory)
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if type(manifest.get("schema_version")) is not int or manifest["schema_version"] != SCHEMA_VERSION:
        raise ContractError("Unsupported export schema")
    enriched = manifest.get("export_schema_version", 1) == 2
    if manifest.get("export_schema_version", 1) not in {1, 2}:
        raise ContractError("Unsupported CSV export schema")
    columns_by_file = csv_fields(enriched)
    expected = set(CSV_FIELDS) | {"registry.json", "provenance.json"} | ({"observations.json"} if enriched else set())
    if set(manifest["files"]) != expected or {p.name for p in directory.iterdir()} != expected | {"manifest.json"}:
        raise ContractError("Unexpected bundle file inventory")
    for name, meta in manifest["files"].items():
        payload = (directory / name).read_bytes()
        if digest(payload) != meta["sha256"] or len(payload) != meta["bytes"]:
            raise ContractError(f"Output hash/size mismatch: {name}")
    registry = decode((directory / "registry.json").read_bytes())
    if registry.revision != manifest["registry_revision"]:
        raise ContractError("Registry revision mismatch")
    mappings = {(m.provider, m.provider_id): m for m in registry.mappings}
    proof = json.loads((directory / "provenance.json").read_bytes())
    if proof.get("schema_version") != SCHEMA_VERSION:
        raise ContractError("Unsupported provenance schema")
    all_rows = {}
    for name, columns in columns_by_file.items():
        with (directory / name).open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != list(columns) or manifest["files"][name]["columns"] != list(columns):
                raise ContractError(f"CSV schema mismatch: {name}")
            data = list(reader)
        if len(data) != manifest["files"][name]["rows"]:
            raise ContractError(f"CSV row count mismatch: {name}")
        ids = [r["entity_id"] for r in data]
        if len(ids) != len(set(ids)) or ids != sorted(ids):
            raise ContractError(f"Duplicate or unsorted entity IDs: {name}")
        all_rows[name] = data
    master = {r["entity_id"]: r for r in all_rows["players_master.csv"]}
    defense = {r["entity_id"]: r for r in all_rows["DST.csv"]}
    if set(master) & set(defense) or set(proof["records"]) != set(master) | set(defense):
        raise ContractError("Athlete/DST provenance or identity overlap")
    provider_seen = set()
    source_cache = {}
    for row in list(master.values()) + list(defense.values()):
        is_dst = row["entity_type"] == "dst"
        provider = "espn_team" if is_dst else "espn_athlete"
        pid = row["espn_team_id" if is_dst else "espn_id"]
        mapping = mappings.get((provider, pid))
        kind = validate_entity_id(row["entity_id"])
        if (kind is not (EntityType.DST if is_dst else EntityType.ATHLETE) or
                row["entity_type"] not in {"athlete", "dst"} or
                mapping is None or mapping.status is not MatchStatus.VERIFIED or mapping.entity_id != row["entity_id"]):
            raise ContractError("CSV ID does not match a verified registry binding")
        if (provider, pid) in provider_seen:
            raise ContractError("Duplicate CSV provider ID")
        provider_seen.add((provider, pid))
        for key in ("schema_version", "season", "report_week", "completed_through_week", "as_of"):
            if row[key] != str(manifest[key]):
                raise ContractError(f"Inconsistent cutoff/context: {key}")
        if not row["name"] or not row["team"] or row["provenance_ref"] != row["entity_id"]:
            raise ContractError("Missing required CSV fact or provenance reference")
        if row["freshness"] not in {"unknown", "stale", "current"}:
            raise ContractError("Invalid freshness")
        record = proof["records"][row["entity_id"]]
        if record["identity"] != primitive(mapping):
            raise ContractError("Identity provenance disagrees with registry")
        for key, value in row.items():
            if not value or key in set(CONTEXT) | {"entity_type"}:
                continue
            refs = record["fields"].get(key)
            if not refs:
                raise ContractError(f"Missing field provenance: {key}")
            for ref in refs:
                source_data = dict(proof["sources"][ref])
                source_data.pop("source_url")
                for field in ("retrieved_at", "effective_at", "published_at"):
                    source_data[field] = parse_time(source_data[field]) if source_data[field] is not None else None
                source = SourceEvidence(**source_data)
                source.validate_cutoff(parse_time(row["as_of"]))
                if source_key(source) != ref or source not in mapping.evidence:
                    raise ContractError("Field evidence disagrees with verified mapping provenance")
                source_cache[ref] = source
        if is_dst:
            if row["position"] != "DST":
                raise ContractError("DST position mismatch")
        else:
            if row["position"] != ("K" if row["source_position"] == "PK" else row["source_position"]):
                raise ContractError("Incorrect position normalization")
            if row["dob"]:
                if str(age_on(date.fromisoformat(row["dob"]), parse_time(row["as_of"]).date())) != row["age_as_of"]:
                    raise ContractError("Age disagrees with DOB/cutoff")
            elif row["age_as_of"]:
                raise ContractError("Age without DOB")
            for key in ("height_inches", "weight_pounds"):
                if row[key] and not 0 < float(row[key]) < 1000:
                    raise ContractError("Invalid measurement")
            if bool(row["experience_years"]) != bool(row["experience_convention"]):
                raise ContractError("Missing experience convention")
            if row["experience_years"] and not 0 <= int(row["experience_years"]) <= 100:
                raise ContractError("Invalid experience")
            draft = {key: row["draft_" + key] for key in ("year", "round", "overall_pick", "team", "undrafted")}
            if draft["undrafted"] not in {"", "true", "false"}:
                raise ContractError("Invalid nullable draft boolean")
            details = DraftDetails(**{
                **{key: int(draft[key]) if draft[key] else None for key in ("year", "round", "overall_pick")},
                "team": draft["team"] or None,
                "undrafted": None if not draft["undrafted"] else draft["undrafted"] == "true",
            }) if any(draft.values()) else None
            bio_values = {key: row[key] or None for key in ("birth_city", "birth_state", "birth_country", "college")}
            bio_values.update(display_name=row["name"], dob=date.fromisoformat(row["dob"]) if row["dob"] else None,
                              height_inches=float(row["height_inches"]) if row["height_inches"] else None,
                              weight_pounds=float(row["weight_pounds"]) if row["weight_pounds"] else None, draft=details)
            bio_names = {"name": "display_name", **{key: key for key in bio_values if key != "display_name"}}
            bio_proof = tuple(FieldProvenance(bio_names.get(key, key.replace("draft_", "draft.")),
                                              tuple(source_cache[ref] for ref in refs))
                              for key, refs in record["fields"].items() if key in bio_names or key.startswith("draft_"))
            MasterBiography(row["entity_id"], as_of=parse_time(row["as_of"]), provenance=bio_proof, **bio_values)
        weekly_keys = ("team", "position") if is_dst else ("team", "position", "jersey", "experience_years", "experience_convention", "roster_status", "headshot_url")
        weekly_values = {key: row[key] or None for key in weekly_keys}
        if not is_dst:
            weekly_values["position"] = row["position"] if row["position"] in POSITIONS else None
            weekly_values["experience_years"] = int(row["experience_years"]) if row["experience_years"] else None
        weekly_proof = tuple(FieldProvenance(key, tuple(source_cache[ref] for ref in record["fields"][key]))
                             for key, value in weekly_values.items() if value is not None)
        WeeklySnapshot(row["entity_id"], int(row["season"]), int(row["report_week"]),
                       int(row["completed_through_week"]), parse_time(row["as_of"]), weekly_proof,
                       freshness=row["freshness"], **weekly_values)
    for position in POSITIONS:
        expected_rows = [r for r in all_rows["players_master.csv"] if r["position"] == position]
        projected = [{key: row[key] for key in MASTER_FIELDS} for row in all_rows[position + ".csv"]]
        if projected != expected_rows:
            raise ContractError(f"Position membership or facts differ from master: {position}")
    coverage = {key: sum(bool(r[key]) for r in master.values()) for key in MASTER_FIELDS}
    report = dict(validated=True, counts={name: len(data) for name, data in all_rows.items()},
                coverage=coverage, missing={key: len(master) - count for key, count in coverage.items()},
                duplicate_ids=[], current_quarantined=manifest["current_quarantined"],
                cumulative_quarantine=manifest["cumulative_quarantine"], as_of=manifest["as_of"])
    if enriched:
        report["observations"] = validate_observation_export((directory / "observations.json").read_bytes(),
                                                          [row for p in POSITIONS for row in all_rows[p + ".csv"]], manifest)
    return report


def pointer_bytes(bundle_id):
    return json_bytes(dict(schema_version=SCHEMA_VERSION, bundle="bundles/" + bundle_id, manifest_sha256=bundle_id))


def resolve_pointer(root, payload):
    pointer = json.loads(payload)
    identifier = pointer.get("manifest_sha256", "")
    if (pointer.get("schema_version") != SCHEMA_VERSION or not re.fullmatch(r"[0-9a-f]{64}", identifier) or
            pointer.get("bundle") != "bundles/" + identifier):
        raise ContractError("Invalid export pointer")
    directory = Path(root) / "bundles" / identifier
    if directory.is_symlink() or not directory.resolve().is_relative_to(Path(root).resolve()):
        raise ContractError("Export bundle escapes its root")
    if digest((directory / "manifest.json").read_bytes()) != identifier:
        raise ContractError("Export manifest hash mismatch")
    validate_bundle(directory)
    return directory


def current_bundle(root):
    root = Path(root)
    return resolve_pointer(root, (root / "current.json").read_bytes())


def atomic_pointer(path, payload):
    fd, name = tempfile.mkstemp(prefix=".pointer-", dir=path.parent)
    pending = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        if pending.read_bytes() != payload:
            raise ContractError("Pointer read-back mismatch")
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def recover_export(root):
    root = Path(root)
    with writer_lock(root / ".export.lock"):
        if (root / "current.json").exists():
            try:
                return current_bundle(root)
            except (ContractError, OSError, ValueError, KeyError, TypeError):
                pass
        payload = (root / "last-good.json").read_bytes()
        directory = resolve_pointer(root, payload)
        atomic_pointer(root / "current.json", payload)
        return directory


def export_profiles(injury_root, output_root, *, include_observations=True, **selection):
    """Explicit destination only. Registry and seven CSVs publish as one bundle."""
    root = Path(output_root).resolve()
    if root.is_relative_to(Path(injury_root).resolve()):
        raise ContractError("Export destination must be outside the read-only injury project")
    root.mkdir(exist_ok=True)
    current = root / "current.json"
    backup = root / "last-good.json"
    if any(p.is_symlink() for p in (current, backup, root / "bundles", root / ".export.lock")):
        raise ContractError("Export control paths cannot be symlinks")
    before = current.read_bytes() if current.exists() else None
    if before is None and backup.exists():
        raise ContractError("Missing current export requires explicit recovery")
    old_directory = resolve_pointer(root, before) if before is not None else None
    previous = decode((old_directory / "registry.json").read_bytes()) if old_directory else IdentityRegistry()
    result = load_rosters(injury_root, existing_mappings=previous.mappings, **selection)
    observations = load_observations(injury_root, result) if include_observations else None
    payloads = build_bundle(previous, result, observations)
    identifier = digest(payloads["manifest.json"])
    candidate = pointer_bytes(identifier)
    stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=root))
    try:
        for name, payload in payloads.items():
            with (stage / name).open("xb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
        report = validate_bundle(stage)
        with writer_lock(root / ".export.lock"):
            now = current.read_bytes() if current.exists() else None
            if now != before or (now is None and backup.exists()):
                raise ContractError("Export changed during staging; reload before retrying")
            if now is not None:
                resolve_pointer(root, now)
            bundles = root / "bundles"
            bundles.mkdir(exist_ok=True)
            destination = bundles / identifier
            if destination.exists():
                resolve_pointer(root, candidate)
            else:
                os.replace(stage, destination)
            if now != candidate:
                atomic_pointer(backup, now if now is not None else candidate)
                atomic_pointer(current, candidate)
        report.update(bundle_path=str(destination), bundle_id=identifier, changed=before != candidate)
        return report
    finally:
        # Only remove the specifically allocated staging directory within this root.
        if stage.exists():
            if stage.resolve().parent != root or not stage.name.startswith(".stage-") or stage.is_symlink():
                raise ContractError("Unsafe staging cleanup path")
            shutil.rmtree(stage)
