"""Read manifest-selected, hash-verified ESPN roster archives; never fetch or write."""
from collections import Counter
from dataclasses import dataclass, fields
from datetime import date, datetime
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import parse_qs, urlsplit

from ..identity import (
    ContractError, EntityType, IdentityMapping, MatchStatus, new_entity_id,
    validate_identity_registry,
)
from ..schemas import (
    FieldProvenance, MasterBiography, SourceEvidence, WeeklySnapshot,
    timestamp, verify_evidence_bytes,
)


FANTASY_POSITIONS = {"QB", "RB", "WR", "TE", "K"}
TEAM_ALIASES = {"AZ": "ARI", "LA": "LAR", "JAC": "JAX", "WSH": "WAS"}


def parse_time(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        timestamp(result, "source timestamp")
        return result
    except (AttributeError, TypeError, ValueError) as exc:
        raise ContractError(f"Invalid aware timestamp: {value!r}") from exc


def read_json(payload):
    try:
        return json.loads(payload)
    except (ValueError, UnicodeError) as exc:
        raise ContractError("Invalid archived JSON") from exc


def inside(root, path):
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise ContractError(f"Source path escapes injury project: {path}")
    return resolved


def discover_pointer(root, season=None, week=None):
    """Discover available season/week pointers; default to the greatest pair."""
    root = Path(root)
    if (season is None) != (week is None):
        raise ContractError("Supply both season and week, or neither")
    found = []
    for path in root.glob("data/*/week_*/intake/current.json"):
        try:
            pair = (int(path.parents[2].name), int(path.parents[1].name.removeprefix("week_")))
        except ValueError:
            continue
        if season is None or pair == (season, week):
            found.append((pair, path))
    if not found:
        raise ContractError("No matching saved intake/current.json; no refresh was attempted")
    return max(found, key=lambda item: item[0])[1]


@dataclass(frozen=True)
class RosterProfile:
    biography: MasterBiography
    identity: IdentityMapping
    weekly: WeeklySnapshot
    source_position: str | None
    position: str | None
    position_provenance: FieldProvenance | None
    source_url: str


@dataclass(frozen=True)
class Issue:
    source_id: str
    row: int
    espn_id: str | None
    code: str
    message: str


@dataclass(frozen=True)
class DryRunResult:
    profiles: tuple[RosterProfile, ...]
    unresolved: tuple[Issue, ...]
    errors: tuple[Issue, ...]
    duplicates: tuple[str, ...]
    pointer: str
    manifest: str
    manifest_sha256: str
    run_id: str
    season: int
    report_week: int
    as_of: datetime
    archive_count: int
    rows_read: int
    new_ephemeral_ids: int
    timestamp_fallbacks: int
    sources: tuple[SourceEvidence, ...] = ()

    def summary(self):
        coverage = Counter()
        for profile in self.profiles:
            for field in fields(profile.biography):
                if field.name in {"dob", "birth_city", "birth_state", "birth_country", "college",
                                  "height_inches", "weight_pounds"} and getattr(profile.biography, field.name) is not None:
                    coverage[field.name] += 1
            for field in ("team", "experience_years", "jersey", "headshot_url"):
                if getattr(profile.weekly, field) is not None:
                    coverage[field] += 1
            coverage["espn_id"] += 1
            coverage["name"] += 1
            if profile.position is not None:
                coverage["position"] += 1
        names = ("espn_id", "name", "position", "team", "dob", "birth_city", "birth_state", "birth_country",
                 "college", "height_inches", "weight_pounds", "experience_years", "jersey", "headshot_url")
        return dict(
            mode="offline_read_only_dry_run", pointer=self.pointer, manifest=self.manifest,
            manifest_sha256=self.manifest_sha256, run_id=self.run_id,
            season=self.season, report_week=self.report_week, as_of=self.as_of.isoformat(),
            verified_archives=self.archive_count, rows_read=self.rows_read, players=len(self.profiles),
            positions=dict(sorted(Counter(p.position or "unknown" for p in self.profiles).items())),
            fantasy_position_players=sum(p.position in FANTASY_POSITIONS for p in self.profiles),
            coverage={name: coverage[name] for name in names},
            duplicate_ids=list(self.duplicates), duplicate_id_count=len(self.duplicates),
            unresolved_count=len(self.unresolved), unresolved=[vars(x) for x in self.unresolved],
            error_count=len(self.errors), errors=[vars(x) for x in self.errors], new_ephemeral_ids=self.new_ephemeral_ids,
            timestamp_fallbacks=self.timestamp_fallbacks,
            identity_note="New entity IDs are in-memory only; no registry or cross-provider mappings are written.",
        )


def optional_string(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ContractError("Expected text or null")
    return value.strip() or None


def object_field(row, key):
    value = row.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ContractError(f"{key} must be an object or null")
    return value


def measurement(row, value_key, display_key):
    value = row.get(value_key)
    if value is None:
        return None
    if type(value) not in (int, float) or not 0 < value < 1000:
        raise ContractError(f"Invalid {value_key}")
    display = row.get(display_key)
    if not isinstance(display, str):
        raise ContractError(f"Missing unit evidence: {display_key}")
    if value_key == "height":
        match = re.fullmatch(r'''(\d+)'\s*(\d+(?:\.\d+)?)"''', display)
        expected = int(match[1]) * 12 + float(match[2]) if match else None
    else:
        match = re.fullmatch(r"(\d+(?:\.\d+)?) lbs", display)
        expected = float(match[1]) if match else None
    if expected is None or abs(expected - value) > 0.01:
        raise ContractError(f"Conflicting or unsupported units: {display_key}")
    return float(value)


def extract(row, team, source, source_url, season, week, completed_week, cutoff, entity_id):
    """Construct foundation records only after payload authentication."""
    espn_id = row.get("id")
    name = optional_string(row.get("displayName"))
    if name is None:
        raise ContractError("Missing displayName")
    identity = IdentityMapping("espn_athlete", espn_id, MatchStatus.VERIFIED,
                               entity_id=entity_id, evidence=(source,), basis="exact_provider_id")
    birth = object_field(row, "birthPlace")
    dob = optional_string(row.get("dateOfBirth"))
    if dob is not None:
        try:
            dob = parse_time(dob).date() if "T" in dob else date.fromisoformat(dob)
        except ValueError as exc:
            raise ContractError("Invalid dateOfBirth") from exc
    values = dict(display_name=name, dob=dob,
                  birth_city=optional_string(birth.get("city")), birth_state=optional_string(birth.get("state")),
                  birth_country=optional_string(birth.get("country")),
                  college=optional_string(object_field(row, "college").get("name")),
                  height_inches=measurement(row, "height", "displayHeight"),
                  weight_pounds=measurement(row, "weight", "displayWeight"))
    proof = lambda values: tuple(FieldProvenance(k, (source,)) for k, v in values.items() if v is not None)
    biography = MasterBiography(entity_id, as_of=cutoff, provenance=proof(values), **values)
    source_position = optional_string(object_field(row, "position").get("abbreviation"))
    position = "K" if source_position == "PK" else source_position
    if position == "DST":
        raise ContractError("An ESPN athlete cannot be a DST entity")
    experience = object_field(row, "experience").get("years")
    headshot = optional_string(object_field(row, "headshot").get("href"))
    if headshot is not None:
        url = urlsplit(headshot)
        if (url.scheme != "https" or url.hostname != "a.espncdn.com" or
                url.path not in {f"/i/headshots/{sport}/players/full/{espn_id}.png"
                                 for sport in ("nfl", "college-football")} or url.query or url.fragment):
            raise ContractError("Headshot is not the exact ESPN athlete image")
    weekly_values = dict(team=team, position=position if position in FANTASY_POSITIONS else None,
                         jersey=optional_string(row.get("jersey")), experience_years=experience,
                         roster_status=optional_string(object_field(row, "status").get("name")),
                         experience_convention="ESPN experience.years (upstream convention)" if experience is not None else None,
                         headshot_url=headshot)
    weekly = WeeklySnapshot(entity_id, season, week, completed_week, cutoff,
                            provenance=proof(weekly_values), **weekly_values)
    return RosterProfile(biography, identity, weekly, source_position, position,
                         FieldProvenance("position", (source,)) if position else None, source_url)


def load_rosters(injury_root, *, season=None, week=None, as_of=None, existing_mappings=()):
    """Return in-memory profiles; source-integrity failures abort before extraction.

    Team roster_source references select archives, excluding inherited source history.
    Missing references fail explicitly; this adapter never guesses a replacement file.
    """
    root = Path(injury_root).resolve()
    existing_mappings = tuple(existing_mappings)
    pointer_path = inside(root, discover_pointer(root, season, week))
    pointer = read_json(pointer_path.read_bytes())
    run_id = pointer.get("run_id")
    if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_+.-]+", run_id):
        raise ContractError("Invalid intake run_id")
    matches = [inside(root, p) for p in pointer_path.parent.rglob("snapshot.json") if p.parent.name == run_id]
    if len(matches) != 1:
        raise ContractError("Expected exactly one snapshot matching the selected pointer run_id")
    manifest_path = matches[0]
    payload = manifest_path.read_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    if digest != pointer.get("sha256"):
        raise ContractError("Intake snapshot hash differs from current.json")
    manifest = read_json(payload)
    if (manifest.get("schema_version") != 2 or manifest.get("run_id") != run_id or
            manifest.get("metrics", {}).get("status") != "validated"):
        raise ContractError("Unsupported or unvalidated intake snapshot")
    season, week = manifest["season"], manifest["report_week"]
    completed_week = manifest.get("event_week")
    if week == 1 and completed_week is None:
        completed_week = 0
    if type(completed_week) is not int or completed_week != week - 1:
        raise ContractError("Missing or incompatible intake event_week context")
    if (str(season) != pointer_path.parents[2].name or f"week_{week:02d}" != pointer_path.parents[1].name):
        raise ContractError("Manifest season/week disagrees with discovered pointer")
    captured = parse_time(manifest["captured_at"])
    cutoff = parse_time(as_of) if isinstance(as_of, str) else (as_of or captured)
    timestamp(cutoff, "as_of")
    validate_identity_registry(existing_mappings, as_of=cutoff)
    existing = {m.provider_id: m for m in existing_mappings if m.provider == "espn_athlete"}
    archived_rows = []
    archive_count = fallbacks = 0
    source_ids = set()
    sources = []
    teams = manifest.get("teams")
    if not isinstance(teams, dict) or not teams:
        raise ContractError("Snapshot has no team roster bindings")
    for team, binding in sorted(teams.items()):
        source_id = binding.get("roster_source")
        source_meta = manifest.get("sources", {}).get(source_id)
        if not isinstance(source_meta, dict) or source_id in source_ids:
            raise ContractError(f"Missing or reused roster source for {team}")
        source_ids.add(source_id)
        url = urlsplit(source_meta.get("url", ""))
        match = re.fullmatch(r"/apis/site/v2/sports/football/nfl/teams/([1-9][0-9]*)/roster", url.path)
        if url.scheme != "https" or url.hostname != "site.api.espn.com" or not match:
            raise ContractError(f"Not an ESPN roster source: {source_id}")
        if "season" in parse_qs(url.query) and parse_qs(url.query)["season"] != [str(season)]:
            raise ContractError("Roster URL season mismatch")
        relative = source_meta.get("archive_path")
        if not isinstance(relative, str) or Path(relative).is_absolute() or ".." in Path(relative).parts:
            raise ContractError("Invalid archive_path")
        archive = inside(root, root / relative)
        raw = archive.read_bytes()
        # Authenticate bytes before parsing; effective_at is refined from the payload below.
        retrieved = parse_time(source_meta.get("retrieved_at"))
        published = parse_time(source_meta["published_at"]) if source_meta.get("published_at") else None
        source = SourceEvidence(source_id, "espn_athlete", str(archive), source_meta.get("sha256"),
                                retrieved, retrieved, published)
        verify_evidence_bytes(source, raw)
        document = read_json(raw)
        if document.get("status") != "success" or document.get("season", {}).get("year") != season:
            raise ContractError(f"Roster status/season mismatch: {source_id}")
        raw_team = document.get("team", {})
        if (str(raw_team.get("id")) != match[1] or
                TEAM_ALIASES.get(raw_team.get("abbreviation"), raw_team.get("abbreviation")) != team):
            raise ContractError(f"Roster team mismatch: {source_id}")
        effective = parse_time(document["timestamp"]) if document.get("timestamp") else retrieved
        fallbacks += not bool(document.get("timestamp"))
        source = SourceEvidence(source_id, "espn_athlete", str(archive), source.sha256,
                                retrieved, effective, published)
        source.validate_cutoff(cutoff)
        sources.append(source)
        if retrieved > captured:
            raise ContractError("Roster was retrieved after intake capture")
        groups = document.get("athletes")
        if not isinstance(groups, list) or not groups:
            raise ContractError(f"Roster lacks athlete groups: {source_id}")
        count = 0
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("items"), list):
                raise ContractError(f"Malformed roster athlete group: {source_id}")
            for row in group["items"]:
                archived_rows.append((row, team, source, source_meta["url"], count))
                count += 1
        if not count:
            raise ContractError(f"Empty roster: {source_id}")
        archive_count += 1
    id_counts = Counter(row.get("id") for row, _, _, _, _ in archived_rows
                        if isinstance(row, dict) and isinstance(row.get("id"), str))
    duplicates = tuple(sorted(k for k, v in id_counts.items() if v > 1))
    profiles, unresolved, errors = [], [], []
    allocated = 0
    for row, team, source, source_url, index in archived_rows:
        pid = row.get("id") if isinstance(row, dict) else None
        if not isinstance(pid, str) or not re.fullmatch(r"[1-9][0-9]*", pid):
            unresolved.append(Issue(source.source_id, index, None, "invalid_identity", "Missing or invalid ESPN ID"))
            continue
        if pid in duplicates:
            unresolved.append(Issue(source.source_id, index, pid, "duplicate_identity", "All occurrences quarantined; no first-wins match"))
            continue
        prior = existing.get(pid)
        if prior is not None and prior.status is not MatchStatus.VERIFIED:
            unresolved.append(Issue(source.source_id, index, pid, "unresolved_registry", prior.reason))
            continue
        try:
            entity_id = prior.entity_id if prior else new_entity_id(EntityType.ATHLETE)
            profile = extract(row, team, source, source_url, season, week, completed_week, cutoff, entity_id)
            profiles.append(profile)
            allocated += prior is None
        except (ContractError, TypeError, ValueError) as exc:
            issue = Issue(source.source_id, index, pid, "invalid_record", str(exc))
            unresolved.append(issue)
            errors.append(issue)
    validate_identity_registry(tuple(p.identity for p in profiles), as_of=cutoff)
    return DryRunResult(tuple(profiles), tuple(unresolved), tuple(errors), duplicates,
                        str(pointer_path), str(manifest_path), digest, run_id, season, week,
                        cutoff, archive_count, len(archived_rows), allocated, fallbacks, tuple(sources))
