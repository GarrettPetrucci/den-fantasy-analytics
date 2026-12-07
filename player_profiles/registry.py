"""Explicit identity persistence. No default output path, network, or CSV exports."""
from contextlib import contextmanager
from dataclasses import dataclass, fields, is_dataclass, replace
from datetime import date, datetime, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import tempfile
from uuid import UUID, uuid5

from . import SCHEMA_VERSION
from .adapters.espn import load_rosters, parse_time
from .identity import (
    ContractError, EntityType, IdentityMapping, MatchStatus, text,
    validate_identity_registry, version,
)
from .schemas import SourceEvidence, verify_evidence_bytes


# Permanent enrollment namespace: changing it would change newly allocated IDs.
ENROLLMENT_NAMESPACE = UUID("852d7099-0f61-48fe-a607-e8485476c51c")


def permanent_id(provider, provider_id):
    """Only ESPN enrollment is automated; persist once and retain thereafter."""
    kind = {"espn_athlete": EntityType.ATHLETE, "espn_team": EntityType.DST}.get(provider)
    if kind is None:
        raise ContractError("Automatic enrollment requires an authenticated ESPN namespace")
    # Validate namespace and exact provider ID using the existing identity contract.
    IdentityMapping(provider, provider_id, MatchStatus.UNRESOLVED, reason="Enrollment validation")
    return f"{kind.value}:{uuid5(ENROLLMENT_NAMESPACE, provider + ':' + provider_id)}"


def primitive(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if is_dataclass(value):
        return {f.name: primitive(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, tuple):
        return [primitive(x) for x in value]
    return value


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def union_evidence(*groups):
    found = {}
    for source in (s for group in groups for s in group):
        key = (source.provider, source.source_id)
        if key in found and found[key] != source:
            raise ContractError(f"Conflicting evidence metadata: {key}")
        found[key] = source
    return tuple(found[key] for key in sorted(found))


@dataclass(frozen=True)
class RegistryEntry:
    mapping: IdentityMapping
    dob: date | None = None
    dob_evidence: tuple[SourceEvidence, ...] = ()
    source_urls: tuple[str, ...] = ()

    def __post_init__(self):
        validate_identity_registry((self.mapping,))
        if type(self.dob_evidence) is not tuple or any(not isinstance(s, SourceEvidence) for s in self.dob_evidence):
            raise ContractError("dob_evidence must be a tuple of SourceEvidence")
        if self.dob is not None:
            if (type(self.dob) is not date or not self.dob_evidence or
                    self.mapping.status is not MatchStatus.VERIFIED or
                    self.mapping.provider != "espn_athlete"):
                raise ContractError("DOB anchors require a verified ESPN athlete and evidence")
        elif self.dob_evidence:
            raise ContractError("DOB evidence without a DOB anchor")
        if type(self.source_urls) is not tuple or len(set(self.source_urls)) != len(self.source_urls):
            raise ContractError("source_urls must be a unique tuple")
        for url in self.source_urls:
            text(url, "source URL")
        union_evidence(self.mapping.evidence, self.dob_evidence)
        if self.dob is not None and any(self.dob > s.retrieved_at.date() for s in self.dob_evidence):
            raise ContractError("DOB anchor follows its source observation")


@dataclass(frozen=True)
class Quarantine:
    provider: str
    provider_id: str | None
    code: str
    reason: str
    source_id: str
    evidence: tuple[SourceEvidence, ...] = ()

    def __post_init__(self):
        for key in ("provider", "code", "reason", "source_id"):
            text(getattr(self, key), key)
        if self.provider_id is not None:
            IdentityMapping(self.provider, self.provider_id, MatchStatus.UNRESOLVED, reason=self.reason)
        if type(self.evidence) is not tuple or any(not isinstance(s, SourceEvidence) for s in self.evidence):
            raise ContractError("Quarantine evidence must be a tuple of SourceEvidence")


@dataclass(frozen=True)
class IdentityRegistry:
    entries: tuple[RegistryEntry, ...] = ()
    quarantine: tuple[Quarantine, ...] = ()
    revision: int = 0
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self):
        version(self.schema_version)
        if type(self.revision) is not int or self.revision < 0:
            raise ContractError("Invalid registry revision")
        if type(self.entries) is not tuple or any(not isinstance(e, RegistryEntry) for e in self.entries):
            raise ContractError("entries must be a tuple of RegistryEntry")
        if type(self.quarantine) is not tuple or any(not isinstance(q, Quarantine) for q in self.quarantine):
            raise ContractError("quarantine must be a tuple of Quarantine")
        validate_identity_registry(tuple(e.mapping for e in self.entries))
        # Quarantine may intentionally retain conflicting versions of a source.
        union_evidence(*(e.mapping.evidence + e.dob_evidence for e in self.entries))

    @property
    def mappings(self):
        return tuple(e.mapping for e in self.entries)


def registry_body(registry):
    body = primitive(registry)
    body["entries"] = sorted(body["entries"], key=lambda e: (e["mapping"]["provider"], e["mapping"]["provider_id"]))
    body["quarantine"] = sorted(body["quarantine"], key=canonical)
    return body


def encode(registry):
    # Re-run top-level validation even when supplied by callers rather than loaders.
    registry.__post_init__()
    body = registry_body(registry)
    envelope = dict(body=body, sha256=hashlib.sha256(canonical(body).encode("utf-8")).hexdigest())
    return (canonical(envelope) + "\n").encode("utf-8")


def decode(payload):
    def source(record):
        return SourceEvidence(**{**record, **{key: parse_time(record[key]) if record[key] is not None else None
                                             for key in ("retrieved_at", "effective_at", "published_at")}})

    def mapping(record):
        return IdentityMapping(**{**record, "status": MatchStatus(record["status"]),
                                  "evidence": tuple(source(s) for s in record["evidence"]),
                                  "candidate_entity_ids": tuple(record["candidate_entity_ids"])})

    try:
        envelope = json.loads(payload)
        if set(envelope) != {"body", "sha256"}:
            raise ContractError("Invalid registry envelope")
        body = envelope["body"]
        if hashlib.sha256(canonical(body).encode("utf-8")).hexdigest() != envelope["sha256"]:
            raise ContractError("Registry checksum mismatch")
        entries = tuple(RegistryEntry(mapping(e["mapping"]), date.fromisoformat(e["dob"]) if e["dob"] else None,
                                      tuple(source(s) for s in e["dob_evidence"]), tuple(e["source_urls"]))
                        for e in body["entries"])
        quarantine = tuple(Quarantine(**{**q, "evidence": tuple(source(s) for s in q["evidence"])})
                           for q in body["quarantine"])
        result = IdentityRegistry(entries, quarantine, body["revision"], body["schema_version"])
        if encode(result) != payload:
            raise ContractError("Registry has unknown fields or noncanonical content")
        return result
    except (KeyError, TypeError, ValueError, AttributeError, UnicodeError) as exc:
        raise ContractError(f"Invalid registry: {exc}") from exc


def paths(path):
    path = Path(path).absolute()
    backup = path.with_name(path.name + ".last-good")
    lock = path.with_name(path.name + ".lock")
    if any(p.is_symlink() for p in (path, backup, lock)):
        raise ContractError("Registry files cannot be symlinks")
    return path, backup, lock


def load_registry(path):
    path, backup, _ = paths(path)
    if path.exists():
        return decode(path.read_bytes())
    if backup.exists():
        raise ContractError("Registry is missing but a last-good copy exists; recover explicitly")
    return IdentityRegistry()


@contextmanager
def writer_lock(lock):
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ContractError("Registry writer lock exists; verify no writer is active before manual removal") from exc
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink()


def stage(path, payload):
    """Stage and verify on the destination filesystem; return a temporary path."""
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    pending = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        decode(pending.read_bytes())
        return pending
    except BaseException:
        pending.unlink(missing_ok=True)
        raise


def commit_registry(path, previous, proposed):
    """Validate, lock, compare expected bytes, back up, then atomically replace.

    Interrupted writers may leave a lock requiring manual inspection. Never reset
    a corrupt/missing primary to empty; recovery is an explicit separate action.
    """
    path, backup, lock = paths(path)
    candidate = encode(proposed)
    expected = encode(previous)
    if candidate != expected and proposed.revision != previous.revision + 1:
        raise ContractError("Registry revision must advance exactly once")
    # Existing bindings, DOB anchors and evidence cannot be discarded/reassigned.
    new_entries = {(e.mapping.provider, e.mapping.provider_id): e for e in proposed.entries}
    for old in previous.entries:
        new = new_entries.get((old.mapping.provider, old.mapping.provider_id))
        if new is None or (old.mapping.status is MatchStatus.VERIFIED and
                (new.mapping.entity_id != old.mapping.entity_id or new.mapping.status is not MatchStatus.VERIFIED)):
            raise ContractError("Cannot remove or reassign an established binding")
        if (old.dob is not None and new.dob != old.dob) or not set(old.mapping.evidence) <= set(new.mapping.evidence):
            raise ContractError("Cannot discard established identity anchors or evidence")
        if not set(old.dob_evidence) <= set(new.dob_evidence) or not set(old.source_urls) <= set(new.source_urls):
            raise ContractError("Cannot discard established provenance")
    if not set(previous.quarantine) <= set(proposed.quarantine):
        raise ContractError("Cannot discard quarantine history")
    with writer_lock(lock):
        current = path.read_bytes() if path.exists() else None
        if current is None:
            if backup.exists() or previous != IdentityRegistry():
                raise ContractError("Missing primary requires recovery; refusing a fresh registry")
        elif decode(current) != previous or current != expected:
            raise ContractError("Registry changed since planning; reload before retrying")
        if current == candidate:
            return False
        pending = stage(path, candidate)
        try:
            # On initial enrollment the validated candidate is also the recovery copy.
            recovery = stage(backup, current if current is not None else candidate)
            try:
                os.replace(recovery, backup)
            finally:
                recovery.unlink(missing_ok=True)
            os.replace(pending, path)
        finally:
            pending.unlink(missing_ok=True)
    return True


def recover_registry(path):
    """Explicitly restore validated backup bytes; never infer or regenerate IDs."""
    path, backup, lock = paths(path)
    with writer_lock(lock):
        if path.exists():
            try:
                return decode(path.read_bytes())  # Valid primary always wins.
            except ContractError:
                pass
        payload = backup.read_bytes()
        recovered = decode(payload)
        pending = stage(path, payload)
        try:
            os.replace(pending, path)
        finally:
            pending.unlink(missing_ok=True)
        return recovered


@dataclass(frozen=True)
class RegistryUpdate:
    registry: IdentityRegistry
    profiles: tuple
    added: int
    quarantined: int
    changed: bool


def reconcile(registry, result):
    """Plan a deterministic update from authenticated offline adapter results."""
    entries = {(e.mapping.provider, e.mapping.provider_id): e for e in registry.entries}
    quarantines = {canonical(primitive(q)): q for q in registry.quarantine}
    source_lookup = {s.source_id: s for s in result.sources}
    authenticated = {}
    accepted = []
    added = blocked = 0

    def quarantine(pid, code, reason, source_id, evidence):
        nonlocal blocked
        q = Quarantine("espn_athlete", pid, code, reason, source_id, evidence)
        quarantines[canonical(primitive(q))] = q
        blocked += 1

    for issue in result.unresolved:
        source = source_lookup.get(issue.source_id)
        quarantine(issue.espn_id, issue.code, issue.message, issue.source_id, (source,) if source else ())
    for profile in sorted(result.profiles, key=lambda p: p.identity.provider_id):
        incoming = profile.identity
        if incoming.provider != "espn_athlete" or incoming.status is not MatchStatus.VERIFIED:
            raise ContractError("Only verified ESPN roster profiles can be enrolled")
        # Authenticate the exact saved bytes again before permanent enrollment.
        for source in incoming.evidence:
            if source_lookup.get(source.source_id) != source:
                raise ContractError("Proposed mapping is not backed by this adapter result")
            cache_key = (source.locator, source.sha256)
            if cache_key not in authenticated:
                payload = Path(source.locator).read_bytes()
                verify_evidence_bytes(source, payload)
                document = json.loads(payload)
                from .roster_reconciliation import unique_archive_ids
                authenticated[cache_key] = unique_archive_ids(document)
            if incoming.provider_id not in authenticated[cache_key]:
                raise ContractError("Proposed ESPN ID is not unique in its authenticated archive")
            source.validate_cutoff(result.as_of)
        key = (incoming.provider, incoming.provider_id)
        old = entries.get(key)
        source_id = incoming.evidence[0].source_id
        if old is not None and (old.mapping.status is not MatchStatus.VERIFIED or old.mapping.entity_id != incoming.entity_id):
            quarantine(incoming.provider_id, "binding_conflict", "Existing mapping disagrees with proposed binding",
                       source_id, incoming.evidence)
            continue
        if old is not None and old.dob is not None and profile.biography.dob is not None and old.dob != profile.biography.dob:
            quarantine(incoming.provider_id, "dob_conflict", "DOB differs from established anchor; review required",
                       source_id, incoming.evidence)
            continue
        entity_id = old.mapping.entity_id if old else permanent_id(*key)
        dob = old.dob if old and old.dob is not None else profile.biography.dob
        dob_sources = tuple(s for p in profile.biography.provenance if p.field == "dob" for s in p.sources)
        try:
            merged = replace(old.mapping if old else incoming, entity_id=entity_id,
                             evidence=union_evidence(old.mapping.evidence if old else (), incoming.evidence))
            entry = RegistryEntry(merged, dob, union_evidence(old.dob_evidence if old else (), dob_sources),
                                  tuple(sorted(set((old.source_urls if old else ()) + (profile.source_url,)))))
            # Check collisions against every other provider binding before acceptance.
            validate_identity_registry(tuple(e.mapping for k, e in entries.items() if k != key) + (merged,))
        except ContractError as exc:
            quarantine(incoming.provider_id, "identity_conflict", str(exc), source_id, incoming.evidence)
            continue
        entries[key] = entry
        added += old is None
        accepted.append(replace(profile, identity=merged,
                                biography=replace(profile.biography, entity_id=entity_id),
                                weekly=replace(profile.weekly, entity_id=entity_id)))
    proposed = IdentityRegistry(tuple(entries[k] for k in sorted(entries)),
                                tuple(quarantines[k] for k in sorted(quarantines)), registry.revision)
    changed = registry_body(proposed) != registry_body(registry)
    if changed:
        proposed = replace(proposed, revision=registry.revision + 1)
    return RegistryUpdate(proposed, tuple(accepted), added, blocked, changed)


def refresh_registry(path, injury_root, **selection):
    """Explicit API: callers must supply a destination (tests use temporary paths)."""
    previous = load_registry(path)
    result = load_rosters(injury_root, existing_mappings=previous.mappings, **selection)
    update = reconcile(previous, result)
    commit_registry(path, previous, update.registry)
    return update
