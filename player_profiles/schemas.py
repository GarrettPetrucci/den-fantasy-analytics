"""Validated in-memory contracts only: no collectors, storage, or producer imports."""
from dataclasses import dataclass, fields
from datetime import date, datetime
import hashlib
import re

from . import SCHEMA_VERSION
from .identity import ContractError, EntityType, text, validate_entity_id, version


def timestamp(value, label):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ContractError(f"{label} must be a timezone-aware datetime")


def integer(value, label, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ContractError(f"{label} must be an integer in {minimum}..{maximum}")


def optional_text(value, label):
    if value is not None:
        text(value, label)


@dataclass(frozen=True)
class SourceEvidence:
    source_id: str
    provider: str
    locator: str
    sha256: str
    retrieved_at: datetime
    effective_at: datetime
    published_at: datetime | None = None

    def __post_init__(self):
        for key in ("source_id", "provider", "locator"):
            text(getattr(self, key), key)
        if not isinstance(self.sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ContractError("sha256 must be a lowercase SHA-256 digest")
        timestamp(self.retrieved_at, "retrieved_at")
        timestamp(self.effective_at, "effective_at")
        if self.published_at is not None:
            timestamp(self.published_at, "published_at")
            if self.published_at > self.retrieved_at:
                raise ContractError("Publication cannot follow retrieval")

    def validate_cutoff(self, cutoff):
        timestamp(cutoff, "cutoff")
        if any(t > cutoff for t in (self.retrieved_at, self.effective_at, self.published_at)
               if t is not None):
            raise ContractError(f"Evidence {self.source_id} was not available by the cutoff")


def verify_evidence_bytes(evidence, payload):
    """Authenticate supplied bytes without reading files or accessing the network."""
    if not isinstance(evidence, SourceEvidence) or not isinstance(payload, bytes):
        raise ContractError("SourceEvidence and bytes required")
    if hashlib.sha256(payload).hexdigest() != evidence.sha256:
        raise ContractError(f"Source hash mismatch: {evidence.source_id}")


@dataclass(frozen=True)
class FieldProvenance:
    field: str
    sources: tuple[SourceEvidence, ...]

    def __post_init__(self):
        text(self.field, "field")
        if (type(self.sources) is not tuple or not self.sources or
                any(not isinstance(x, SourceEvidence) for x in self.sources)):
            raise ContractError("Field provenance requires a nonempty tuple of source evidence")


def provenance(record, required):
    if type(record.provenance) is not tuple or any(not isinstance(p, FieldProvenance) for p in record.provenance):
        raise ContractError("provenance must be a tuple of FieldProvenance")
    names = [p.field for p in record.provenance]
    if len(names) != len(set(names)):
        raise ContractError("Duplicate field provenance")
    allowed = {f.name for f in fields(record)} - {"provenance", "schema_version", "entity_id"}
    for parent in ("draft", "injury"):
        nested = getattr(record, parent, None)
        if nested is not None:
            allowed.remove(parent)
            allowed.update(f"{parent}.{f.name}" for f in fields(nested))
    if set(names) - allowed or required - set(names):
        raise ContractError("Unknown provenance field or missing provenance for a populated fact")
    for p in record.provenance:
        for source in p.sources:
            source.validate_cutoff(record.as_of)


@dataclass(frozen=True)
class DraftDetails:
    year: int | None = None
    round: int | None = None
    overall_pick: int | None = None
    team: str | None = None
    undrafted: bool | None = None

    def __post_init__(self):
        for key, low, high in (("year", 1900, 2200), ("round", 1, 50), ("overall_pick", 1, 1000)):
            if getattr(self, key) is not None:
                integer(getattr(self, key), key, low, high)
        optional_text(self.team, "draft team")
        if self.undrafted is not None and type(self.undrafted) is not bool:
            raise ContractError("undrafted must be bool or None")
        if self.undrafted is True and any(x is not None for x in (self.round, self.overall_pick, self.team)):
            raise ContractError("Undrafted status conflicts with draft selection fields")


def age_on(dob, as_of):
    """Completed birthdays; February 29 birthdays advance on March 1 in non-leap years."""
    if type(dob) is not date or type(as_of) is not date or dob > as_of:
        raise ContractError("DOB and as_of must be dates, with DOB no later than as_of")
    return as_of.year - dob.year - ((as_of.month, as_of.day) < (dob.month, dob.day))


@dataclass(frozen=True)
class MasterBiography:
    entity_id: str
    display_name: str
    as_of: datetime
    provenance: tuple[FieldProvenance, ...]
    aliases: tuple[str, ...] = ()
    dob: date | None = None
    birth_city: str | None = None
    birth_state: str | None = None
    birth_country: str | None = None
    college: str | None = None
    height_inches: float | None = None
    weight_pounds: float | None = None
    draft: DraftDetails | None = None
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self):
        version(self.schema_version)
        kind = validate_entity_id(self.entity_id)
        text(self.display_name, "display_name")
        timestamp(self.as_of, "as_of")
        if type(self.aliases) is not tuple:
            raise ContractError("aliases must be a tuple")
        for alias in self.aliases:
            text(alias, "alias")
        if len(set(self.aliases)) != len(self.aliases):
            raise ContractError("Duplicate aliases")
        for key in ("birth_city", "birth_state", "birth_country", "college"):
            optional_text(getattr(self, key), key)
        if self.dob is not None:
            age_on(self.dob, self.as_of.date())
        for key in ("height_inches", "weight_pounds"):
            value = getattr(self, key)
            if value is not None and (type(value) not in (int, float) or not 0 < value < 1000):
                raise ContractError(f"{key} must be a finite positive measurement")
        if self.draft is not None and not isinstance(self.draft, DraftDetails):
            raise ContractError("draft must be DraftDetails or None")
        if self.draft is not None and self.draft.year is not None and self.draft.year > self.as_of.year:
            raise ContractError("Draft year cannot follow biography as_of")
        athlete_fields = ("dob", "birth_city", "birth_state", "birth_country", "college", "height_inches", "weight_pounds", "draft")
        if kind is EntityType.DST and any(getattr(self, key) is not None for key in athlete_fields):
            raise ContractError("DST cannot have athlete biography fields")
        required = {"display_name"} | {key for key in athlete_fields if getattr(self, key) is not None}
        if self.draft is not None:
            required.remove("draft")
            required.update(f"draft.{f.name}" for f in fields(self.draft) if getattr(self.draft, f.name) is not None)
        if self.aliases:
            required.add("aliases")
        provenance(self, required)


@dataclass(frozen=True)
class InjuryState:
    """None means unknown, including when every field is None; never implies healthy."""
    description: str | None = None
    practice_status: str | None = None
    game_status: str | None = None
    reserve_status: str | None = None
    estimated_return_date: date | None = None
    return_classification: str | None = None

    def __post_init__(self):
        for key in ("description", "practice_status", "game_status", "reserve_status"):
            optional_text(getattr(self, key), key)
        if self.estimated_return_date is not None and type(self.estimated_return_date) is not date:
            raise ContractError("estimated_return_date must be a date or None")
        if self.return_classification not in {None, "estimated", "confirmed"}:
            raise ContractError("Return classification must be estimated, confirmed, or None")
        if (self.estimated_return_date is None) != (self.return_classification is None):
            raise ContractError("Return date and classification must be supplied together")


@dataclass(frozen=True)
class WeeklySnapshot:
    entity_id: str
    season: int
    report_week: int
    completed_through_week: int
    as_of: datetime
    provenance: tuple[FieldProvenance, ...]
    team: str | None = None
    position: str | None = None
    jersey: str | None = None
    experience_years: int | None = None
    experience_convention: str | None = None
    roster_status: str | None = None
    depth_role: str | None = None
    depth_rank: int | None = None
    injury: InjuryState | None = None
    headshot_url: str | None = None
    freshness: str = "unknown"
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self):
        version(self.schema_version)
        kind = validate_entity_id(self.entity_id)
        integer(self.season, "season", 2000, 2200)
        integer(self.report_week, "report_week", 1, 18)
        integer(self.completed_through_week, "completed_through_week", 0, self.report_week - 1)
        timestamp(self.as_of, "as_of")
        for key in ("team", "jersey", "experience_convention", "roster_status", "depth_role", "headshot_url"):
            optional_text(getattr(self, key), key)
        if self.position not in {None, "QB", "RB", "WR", "TE", "K", "DST"}:
            raise ContractError("Position must be a normalized fantasy position or None")
        if (self.position == "DST" and kind is not EntityType.DST) or (kind is EntityType.DST and self.position not in {None, "DST"}):
            raise ContractError("Position conflicts with entity namespace")
        if self.freshness not in {"current", "stale", "unknown"}:
            raise ContractError("Invalid freshness state")
        if self.experience_years is not None:
            integer(self.experience_years, "experience_years", 0, 100)
        if (self.experience_years is None) != (self.experience_convention is None):
            raise ContractError("Experience requires both a value and a documented convention")
        if self.depth_rank is not None:
            integer(self.depth_rank, "depth_rank", 1, 100)
        if self.injury is not None and not isinstance(self.injury, InjuryState):
            raise ContractError("injury must be InjuryState or None")
        if kind is EntityType.DST and any(getattr(self, key) is not None for key in
                ("jersey", "experience_years", "experience_convention", "injury", "headshot_url", "depth_role", "depth_rank")):
            raise ContractError("DST cannot have individual athlete state")
        required = {key for key in ("team", "position", "jersey", "experience_years", "experience_convention",
                    "roster_status", "depth_role", "depth_rank", "headshot_url") if getattr(self, key) is not None}
        if self.injury is not None:
            required.update(f"injury.{f.name}" for f in fields(self.injury) if getattr(self.injury, f.name) is not None)
        provenance(self, required)
