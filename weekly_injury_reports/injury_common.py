"""Shared period and normalization contracts from the injury pipeline."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re

PROJECT = Path(__file__).resolve().parent.parent


ROOT = PROJECT / "weekly_injury_reports"


POSITIONS = {"QB", "RB", "WR", "TE"}


@dataclass(frozen=True)
class WeekContext:
    season: int
    report_week: int

    def __post_init__(self):
        if not 2000 <= self.season <= 2100 or not 1 <= self.report_week <= 18:
            raise ValueError("Use season 2000-2100 and report week 1-18.")

    @property
    def event_week(self):
        """Week 1 has no previous regular-season game week; never construct Week 0."""
        return self.report_week - 1 if self.report_week > 1 else None


def now():
    return datetime.now(timezone.utc).isoformat()


def timestamp(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError(f"Timestamp requires a timezone: {value}")
    return result


def normalize(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())


def team_code(value):
    return {"JAC": "JAX", "WSH": "WAS"}.get(value, value)


def player_key(name, team, position):
    return f"{normalize(name)}:{team_code(team)}:{position}"


def read_json(path, default=None):
    return json.loads(Path(path).read_text(encoding="utf-8-sig")) if Path(path).exists() else default


def check_refs(value, sources):
    if isinstance(value, dict):
        for identifier in value.get("source_ids", []):
            if identifier not in sources:
                raise ValueError(f"Unknown source ID: {identifier}")
        for child in value.values():
            check_refs(child, sources)
    elif isinstance(value, list):
        for child in value:
            check_refs(child, sources)
