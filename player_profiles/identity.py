"""Immutable IDs and explicit provider bindings. No name-based matching."""
from dataclasses import dataclass
from enum import Enum
import re
from uuid import UUID, uuid4

from . import SCHEMA_VERSION


class ContractError(ValueError):
    """Input violates a Player Profiles contract."""


class EntityType(str, Enum):
    ATHLETE = "athlete"
    DST = "dst"


class MatchStatus(str, Enum):
    VERIFIED = "verified"
    UNRESOLVED = "unresolved"
    CONFLICT = "conflict"


def text(value, label):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ContractError(f"{label} must be nonempty, trimmed text; use None for unknown")


def version(value):
    if type(value) is not int or value != SCHEMA_VERSION:
        raise ContractError(f"Unsupported schema_version: {value!r}")


def validate_entity_id(value):
    text(value, "entity_id")
    try:
        namespace, identifier = value.split(":")
        kind = EntityType(namespace)
        parsed = UUID(identifier)
        if str(parsed) != identifier or parsed.int == 0:
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise ContractError("entity_id must be athlete:<canonical UUID> or dst:<canonical UUID>") from exc
    return kind


def new_entity_id(kind):
    if not isinstance(kind, EntityType):
        raise ContractError("An explicit EntityType is required")
    return f"{kind.value}:{uuid4()}"


@dataclass(frozen=True)
class IdentityMapping:
    provider: str
    provider_id: str
    status: MatchStatus
    entity_id: str | None = None
    evidence: tuple = ()
    basis: str | None = None
    reason: str | None = None
    candidate_entity_ids: tuple[str, ...] = ()
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self):
        from .schemas import SourceEvidence

        version(self.schema_version)
        text(self.provider, "provider")
        text(self.provider_id, "provider_id")
        if not re.fullmatch(r"[a-z][a-z0-9_]*", self.provider):
            raise ContractError("provider must be a canonical lowercase namespace")
        if not isinstance(self.status, MatchStatus):
            raise ContractError("Explicit MatchStatus required")
        if self.provider in {"espn_athlete", "espn_team"} and not re.fullmatch(r"[1-9][0-9]*", self.provider_id):
            raise ContractError("ESPN IDs must be positive ASCII decimals without leading zeros")
        if type(self.evidence) is not tuple or any(not isinstance(x, SourceEvidence) for x in self.evidence):
            raise ContractError("evidence must be a tuple of SourceEvidence")
        if type(self.candidate_entity_ids) is not tuple:
            raise ContractError("candidate_entity_ids must be a tuple")
        for candidate in self.candidate_entity_ids:
            validate_entity_id(candidate)
        if len(set(self.candidate_entity_ids)) != len(self.candidate_entity_ids):
            raise ContractError("Duplicate identity candidates")
        if self.status is MatchStatus.VERIFIED:
            kind = validate_entity_id(self.entity_id)
            if not self.evidence or self.basis not in {"exact_provider_id", "reviewed_crosswalk"}:
                raise ContractError("Verified mappings require evidence and an authenticated ID basis")
            if self.reason is not None or self.candidate_entity_ids:
                raise ContractError("Verified mappings cannot carry unresolved candidates or reasons")
            if ((self.provider == "espn_athlete" and kind is not EntityType.ATHLETE) or
                    (self.provider == "espn_team" and kind is not EntityType.DST)):
                raise ContractError("ESPN provider namespace conflicts with entity type")
        else:
            if self.entity_id is not None or self.basis is not None:
                raise ContractError("Unverified mappings cannot assert a resolved identity")
            text(self.reason, "unresolved reason")


def validate_identity_registry(mappings, *, as_of=None):
    """Reject duplicate bindings and competing current IDs in each namespace."""
    provider_keys = set()
    entity_keys = set()
    for mapping in mappings:
        if not isinstance(mapping, IdentityMapping):
            raise ContractError("Registry entries must be IdentityMapping records")
        if as_of is not None:
            for evidence in mapping.evidence:
                evidence.validate_cutoff(as_of)
        key = (mapping.provider, mapping.provider_id)
        if key in provider_keys:
            raise ContractError(f"Duplicate or conflicting provider binding: {key}")
        provider_keys.add(key)
        if mapping.status is MatchStatus.VERIFIED:
            key = (mapping.entity_id, mapping.provider)
            if key in entity_keys:
                raise ContractError(f"Multiple current provider IDs for entity: {key}")
            entity_keys.add(key)
