
"""Render the DEN Fantasy shell from independently admitted snapshots."""

import argparse
from html import escape
from uuid import UUID
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import os
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

TEMPLATE = Path(__file__).with_name("unified_template.html.in")
GENERATED = b"<!-- DEN Fantasy generated preview -->\n"
RANKING_BLOCKS = (
    "ranking-data", "ffp-v7-narratives", "ffp-v71-five-pilot", "tier-evidence",
    "competition-evidence", "redzone-grades697", "grading6911", "cohorts6912", "special6913",
)
POSITIONS = ("QB", "RB", "WR", "TE", "FLEX", "K", "DST")
IDENTITY_FIELDS = ("entity_id", "gsis_id", "espn_id", "name", "position", "team",
                   "projection", "pos_rank", "ppr_rank", "flex_rank")
LINK_NAMES = ("selected_claims.json", "five_cases.json")
PHASES = ("wednesday", "saturday")
GROUPS = ("key", "notable", "ongoing", "ir")
DIGEST = re.compile(r"[0-9a-f]{64}")


def encoded(value):
    """Stable UTF-8 JSON in presentation order, safe inside script elements."""
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", r"\u003c").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def make_snapshot(view, period, provenance, payload):
    header = {"schema_version": 1, "view": view, "period": period, "provenance": provenance,
              "payload_sha256": sha(encoded(payload))}
    return {**header, "generation_id": sha(encoded(header)), "payload": payload}


def identity_tuple(player):
    return tuple(player[key] for key in ("entity_id", "espn_id", "gsis_id"))


def display_identity(player, ranking):
    entity, espn, gsis = identity_tuple(player)
    if entity is None:
        require(player["identity_status"] == "unresolved" and espn is None and gsis is None,
                "Unresolved row asserts a provider identity")
        return
    namespace, _, permanent = entity.partition(":")
    require(namespace == ("dst" if player["position"] == "DST" else "athlete")
            and str(UUID(permanent)) == permanent, "Invalid permanent player identity")
    if namespace == "dst":
        require(player["team"] in ranking["logos"], "DST has no bound team logo")
    else:
        candidate = ranking["image_candidates"].get(entity)
        require(candidate is not None and identity_tuple(candidate) == identity_tuple(player),
                "Player identity differs from the admitted profile")


def ranked_rows(ranking, current, season, week):
    players = current["players"]
    eligible = {f"row:{i}" for i, player in enumerate(players) if player["eligible"] is True}
    receipts = [r for r in ranking["photo_identity_report"]["bindings"] if r["period"] == f"{season}:{week}"]
    photos = {r["index"]: r for r in receipts}
    require(len(photos) == len(receipts), "Duplicate photo-only binding")
    for index, player in enumerate(players):
        require(type(player["eligible"]) is bool and player["position"] in POSITIONS and player["position"] != "FLEX",
                "Invalid ranked row position or eligibility")
        display_identity(player, ranking)
        entity = player.get("photo_entity_id")
        if entity is not None:
            receipt = photos.get(index, {})
            candidate = ranking["image_candidates"].get(entity)
            require(candidate is not None and entity in ranking["images"] and bool(receipt)
                    and identity_tuple(receipt) == identity_tuple(candidate)
                    and all(receipt[key] == player[key] for key in ("name", "position", "team")),
                    "Unauthenticated photo-only binding")
    require(set(current["tier_members"]) == set(POSITIONS), "Invalid ranking position bindings")
    for position, members in current["tier_members"].items():
        require(len(set(members)) == len(members), "Duplicate ranking position index")
        for index in members:
            require(type(index) is int and f"row:{index}" in eligible
                    and (players[index]["position"] == position or
                         position == "FLEX" and players[index]["position"] in ("RB", "WR", "TE")),
                    "Tier entry points outside its eligible position")
    return eligible


def validate_rankings(payload, period):
    blocks = payload["blocks"]
    require(set(blocks) == set(RANKING_BLOCKS) | {"portfolio-analysis"}, "Rankings is missing a required display block")
    season, week, ceiling = (period[key] for key in ("season", "reporting_week", "completed_game_week"))
    require(0 <= ceiling < week, "Completed actuals cross the entering-week cutoff")
    rank = blocks["ranking-data"]
    require(rank["season"] == season and tuple(rank["positions"]) == POSITIONS
            and all(key in rank for key in ("images", "logos", "profile_generation", "evidence", "lookup_bundle")),
            "Rankings identity, tiers, actuals or assets are missing")
    defaults = rank["production"]
    require((defaults["default_season"], defaults["default_week"]) == (season, week),
            "Rankings default period differs from its snapshot")
    configured = rank["weeks"]
    require(configured and configured == sorted(set(configured)) and configured[-1] == week
            and all(type(saved) is int and 1 <= saved <= week for saved in configured)
            and set(rank["periods"]) == {f"{season}:{saved}" for saved in configured},
            "Ranking periods do not match the admitted reporting week")
    for saved in configured:
        current = rank["periods"][f"{season}:{saved}"]
        coverage = current["actual_coverage"]
        through = coverage["through_week"]
        require((current["season"], current["week"]) == (season, saved)
                and (not coverage["available"] and not current["actuals"] and through in (None, 0)
                     or coverage["available"] is True and type(through) is int
                     and 0 < through < saved and through <= ceiling),
                "Invalid historical period or actuals cutoff")
        if saved == week:
            require(current["version"] == period["ranking_generation"] and (through or 0) == ceiling,
                    "Rankings period, generation or completed-game coverage mismatch")
            eligible = ranked_rows(rank, current, season, saved)
            require(type(period["ranked_entries"]) is int and len(eligible) == period["ranked_entries"] > 0,
                    "Eligible ranked-entry count differs")
        for entity, actual in current["actuals"].items():
            require(actual["entity_id"] == entity, "Actual scoring is attached to a different entity")
            for appearance in actual["appearances"]:
                require(type(appearance["week"]) is int and 1 <= appearance["week"] <= through,
                        "Actual scoring crosses the completed-game cutoff")
    row = rank["periods"][f"{season}:{week}"]
    comparison = blocks["competition-evidence"]
    window = comparison["recent_window"]
    first, last = window["first_week"], window["last_week"]
    require((first is None and last is None and ceiling == 0) or
            (type(first) is int and type(last) is int and 1 <= first <= last == ceiling),
            "Invalid recent comparison window")
    weeks = list(range(first, last + 1)) if first is not None else []
    for name in ("tier-evidence", "competition-evidence", "redzone-grades697",
                 "grading6911", "cohorts6912", "special6913"):
        context = blocks[name]
        require((context["season"], context.get("week", context.get("ranking_week")), context["through_week"]) ==
                (season, week, ceiling), f"Incompatible completed-game window in {name}")
        if name in ("competition-evidence", "redzone-grades697", "grading6911", "cohorts6912"):
            require(all(context[field] == comparison[field] for field in
                        ("source_generation", "source_manifest_sha256", "source_csv_sha256")),
                    f"Incompatible usage source in {name}")
        if "recent_window" in context:
            require(context["recent_window"] == window, f"Incompatible comparison window in {name}")
        if name in ("cohorts6912", "special6913"):
            require(context["window"] == weeks, f"Incompatible cohort size in {name}")
        for family in context.get("families", {}):
            sample = [int(value) for value in family.split(",")]
            require(sample == sorted(set(sample)) and set(sample) <= set(weeks),
                    f"Out-of-period comparison family in {name}")
    for name, identities in (("cohorts6912", "cards"), ("special6913", "players")):
        block = blocks[name]
        for position, tables in block["tables"].items():
            for table in tables.values():
                seen = set()
                for record in table:
                    entity = record["entity_id"]
                    sample = record["weeks"]
                    require(entity not in seen and record["position"] == position and sample
                            and sample == sorted(set(sample)) and set(sample) <= set(weeks)
                            and record["games"] == len(sample), "Invalid comparison row, identity or observed week")
                    card = block[identities].get(entity)
                    if card:
                        require(all(record.get(key) == card.get(key) for key in ("entity_id", "espn_id", "gsis_id")),
                                "Comparison player differs from its identity card")
                    seen.add(entity)
    tier = blocks["tier-evidence"]
    require(tier["clarity"]["recent_window"] == window
            and tier["provenance"]["statistics_generation"] == comparison["source_generation"]
            and tier["provenance"]["usage_manifest"] == comparison["source_manifest_sha256"],
            "Tier data has a different comparison window or usage provenance")
    book = blocks["ffp-v7-narratives"]
    pilot_book = blocks["ffp-v71-five-pilot"]
    for edition in (book, pilot_book):
        require((edition["season"], edition["ranking_week"], edition["actuals_through_game_week"]) ==
                (season, week, ceiling), "Analyst period mismatch")
    people = book["players"]
    require(set(people) <= eligible, "Analyst row is outside the eligible Rankings rows")
    for key, draft in people.items():
        player = row["players"][int(key[4:])]
        ctx = draft["source_context"]
        require(draft["status"] in ("model_validated", "factual_fallback")
                and draft["validation"] == ("PASS" if draft["status"] == "model_validated" else "FACTUAL_FALLBACK")
                and all(draft["binding"][field] == player[field] for field in IDENTITY_FIELDS)
                and (draft["season"], draft["ranking_week"]) == (season, week)
                and set(draft["window"]) <= set(weeks) and draft["window"]
                and set(draft["weeks"]) <= set(draft["window"])
                and (ctx["ranking_snapshot"], ctx["usage_generation"], ctx["usage_manifest"], ctx["usage_csv"]) ==
                (period["ranking_generation"], comparison["source_generation"], comparison["source_manifest_sha256"],
                 comparison["source_csv_sha256"]), "Analyst content has a different row, period or evidence")
    for key, pilot in pilot_book["players"].items():
        require(key in people and all(pilot[k] == people[key][k] for k in
                    ("argument", "concern", "outlook", "narration", "binding", "window", "weeks", "source_context")),
                "V7.1 layout contains content outside the approved V7 book")
    links = payload["evidence_links"]
    require(set(links) == ({"selected_claims.json"} if people else set()) |
            ({"five_cases.json"} if pilot_book["players"] else set()), "Analyst evidence links differ from the content")
    for name, link in links.items():
        url = urlsplit(link)
        require(not url.scheme and not url.netloc and url.path == name
                and not any(c in link for c in ("<", ">", "'", '"', chr(92), chr(13), chr(10))),
                "Unsafe local Rankings evidence URL")


def aware_clock(value):
    clock = datetime.fromisoformat(value)
    require(clock.utcoffset() is not None, "Injury source clock must include its offset")
    return clock


def validate_injuries(data, period):
    expected = (period["season"], period["reporting_week"], period["completed_game_week"])
    require((data["season"], data["report_week"], data["completed_week"]) == expected, "Injuries period mismatch")
    require(period["completed_game_week"] < period["reporting_week"], "Injury football actuals exceed the as-of period")
    recent = period["recent_game_weeks"]
    require(isinstance(recent, list) and recent and recent == sorted(set(recent))
            and all(type(week) is int and 1 <= week <= expected[2] for week in recent),
            "Injuries recent-usage window is missing or past the as-of ceiling")
    phases = data["snapshots"]
    require(bool(phases) and set(phases) <= set(PHASES) and set(phases) == set(period["phases"]),
            "Snapshot phases are absent or ambiguous")
    clocks = {}
    for name, snapshot in phases.items():
        pin = period["phases"][name]
        rows = snapshot["players"]
        ids = {row["case_id"] for row in rows}
        require(len(rows) == len(ids) == pin["eligible"] and bool(ids), f"Incomplete or duplicate {name} Injury Board")
        require((snapshot["frozen_generation"], snapshot["report_sha256"], snapshot["intake_run_id"]) ==
                (pin["generation"], pin["report_sha256"], pin["intake_id"]), f"Unqualified {name} source metadata")
        require(snapshot["label"].casefold() == name and all(snapshot.get(k) for k in ("as_of", "intake_captured_at", "prepared_at", "sources")),
                f"Missing {name} clock or source evidence")
        intake, cutoff, prepared = (aware_clock(snapshot[k]) for k in ("intake_captured_at", "as_of", "prepared_at"))
        require(intake <= cutoff <= prepared and bool(DIGEST.fullmatch(pin["report_sha256"])),
                f"Invalid {name} clock order or report SHA-256")
        clocks[name] = (intake, cutoff, pin["generation"], pin["intake_id"])
        for row in rows:
            require(row["group"] in GROUPS and row["display_status"] and row["injury"] and "availability" in row,
                    f"Missing {name} injury classification or saved designation")
            match = row.get("matchup")
            require(not match or (match["season"], match["week"]) == expected[:2], f"Out-of-period {name} matchup")
            for person in [row, *row["beneficiaries"]]:
                player, photo = person["player"], person["photo"]
                require(all(player.get(k) for k in ("namespace", "id", "name", "team", "position")),
                        f"Missing {name} player identity")
                if photo["available"]:
                    require(data["portraits"][photo["path"]].startswith(("data:image/webp;", "data:image/png;", "data:image/jpeg;")),
                            f"Missing {name} portrait")
                require(all(1 <= item["week"] <= expected[2] for item in person["statistics"]["history"]),
                        f"{name} history extends past its own completed-game ceiling")


    if len(clocks) == 2:
        wednesday, saturday = (clocks[name] for name in PHASES)
        require(wednesday[1] < saturday[0] and wednesday[2] != saturday[2] and wednesday[3] != saturday[3],
                "Wednesday and Saturday need separate, ordered source generations")


def validate_snapshot(doc, view):
    require(doc["schema_version"] == 1 and doc["view"] == view, f"Wrong {view} snapshot schema or view")
    period = doc["period"]
    require(all(type(period[key]) is int for key in ("season", "reporting_week", "completed_game_week"))
            and 2000 <= period["season"] <= 2100 and 1 <= period["reporting_week"] <= 18
            and 0 <= period["completed_game_week"] <= 18, f"Invalid {view} period")
    require(isinstance(doc["provenance"], dict) and bool(doc["provenance"]), f"Missing {view} provenance metadata")
    expected = make_snapshot(view, period, doc["provenance"], doc["payload"])
    require(doc["payload_sha256"] == expected["payload_sha256"], f"{view} payload SHA-256 mismatch")
    require(doc["generation_id"] == expected["generation_id"], f"{view} snapshot generation mismatch")
    if view == "rankings":
        validate_rankings(doc["payload"], period)
    else:
        validate_injuries(doc["payload"], period)


def load_snapshot(path, view, expected_sha256):
    path = Path(path)
    raw = path.read_bytes()
    require(bool(DIGEST.fullmatch(expected_sha256)) and sha(raw) == expected_sha256,
            f"{view} file SHA-256 differs from the admitted hash")
    doc = json.loads(raw)
    validate_snapshot(doc, view)
    return doc


def atomic_file(path, content, *, immutable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".dashboard-", delete=False) as stream:
        staged = Path(stream.name)
        try:
            with stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            if immutable:
                try:
                    os.link(staged, path)
                except FileExistsError:
                    require(path.read_bytes() == content, f"Immutable snapshot conflict: {path}")
            else:
                os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def save_snapshot(root, document):
    view = document["view"]
    require(view in ("rankings", "injuries"), "Unknown snapshot view")
    validate_snapshot(document, view)
    path = Path(root) / view / document["generation_id"] / f"{view}.json"
    raw = encoded(document) + b"\n"
    atomic_file(path, raw, immutable=True)
    return {**summary(document, sha(raw)), "path": str(path)}


def summary(doc, digest):
    return {"generation_id": doc["generation_id"], "period": doc["period"],
            "payload_sha256": doc["payload_sha256"], "file_sha256": digest}


def compose(rankings_snapshot, injuries_snapshot, rankings_sha256, injuries_sha256, *, published=False):
    ranks = load_snapshot(rankings_snapshot, "rankings", rankings_sha256)
    require(bool(injuries_snapshot) == bool(injuries_sha256),
            "Injuries snapshot and SHA-256 must be supplied together")
    injuries = load_snapshot(injuries_snapshot, "injuries", injuries_sha256) if injuries_snapshot else None
    pair = {"rankings": summary(ranks, rankings_sha256),
            "injuries": summary(injuries, injuries_sha256) if injuries else None}
    scripts = {**ranks["payload"]["blocks"], "iu-data": injuries["payload"] if injuries else None,
               "dashboard-pair": pair}
    # Slot substitution occurs once over the data-free shell, never over payload text.
    shell = TEMPLATE.read_bytes()
    script = TEMPLATE.parent.parent / "product_demo" / "portfolio.js"
    shell = shell.replace(b"@@PORTFOLIO_SCRIPT@@", script.read_bytes())
    slots = re.findall(rb"@@DATA:([\w-]+)@@", shell)
    require(len(slots) == len(set(slots)) and {name.decode() for name in slots} == set(scripts),
            "Unexpected or ambiguous shell data slots")
    links = ranks["payload"]["evidence_links"]
    for filename in LINK_NAMES:
        uri = links.get(filename, "")
        marker = f"@@LINK:{filename}@@".encode()
        require(shell.count(marker) == 1, f"Missing shell evidence slot {filename}")
        shell = shell.replace(marker, uri.encode())
    review_kind = ranks["provenance"].get("review_kind")
    labels = {
        "synthetic_fixture": "SYNTHETIC DEMO ? FICTIONAL FOOTBALL DATA",
        "historical_performance": "HISTORICAL REPLAY · INDEPENDENT PERFORMANCE RANKINGS",
    }
    label = labels.get(review_kind, "STAGED REVIEW ? NOT PUBLISHED")
    if published:
        require(review_kind == "accepted_reporting_period", "Public dashboard requires accepted Rankings")
        label = "PUBLISHED SNAPSHOTS"
    require(shell.count(b"@@PREVIEW_LABEL@@") == 1, "Missing preview label slot")
    shell = shell.replace(b"@@PREVIEW_LABEL@@", escape(label).encode())
    html = GENERATED + re.sub(rb"@@DATA:([\w-]+)@@", lambda m: encoded(scripts[m[1].decode()]), shell)
    return html, pair


def render_unified_dashboard(rankings_snapshot, injuries_snapshot, output_path, *,
                             rankings_sha256, injuries_sha256=None, verify_only=False):
    """Authenticate supplied snapshots before replacing a generated preview atomically."""
    output = Path(output_path).resolve()
    require(output.suffix.lower() == ".html" and output != TEMPLATE.resolve(), "Select a generated .html output path")
    html, pair = compose(rankings_snapshot, injuries_snapshot, rankings_sha256, injuries_sha256)
    if verify_only:
        require(output.read_bytes() == html, "HTML differs from the verified dashboard inputs")
    else:
        if output.exists():
            with output.open("rb") as stream:
                require(stream.read(len(GENERATED)) == GENERATED, "Refusing to replace a file that was not generated by the dashboard renderer")
        atomic_file(output, html)
    return {"status": "verified" if verify_only else "rendered", "output": str(output),
            "html_sha256": sha(html), **pair}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("render", "verify"))
    parser.add_argument("--rankings", required=True, type=Path)
    parser.add_argument("--rankings-sha256", required=True)
    parser.add_argument("--injuries", type=Path)
    parser.add_argument("--injuries-sha256")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        info = render_unified_dashboard(args.rankings, args.injuries, args.output,
                    rankings_sha256=args.rankings_sha256, injuries_sha256=args.injuries_sha256,
                    verify_only=args.operation == "verify")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"Dashboard verification failed: {exc}\n")
    print(json.dumps(info))


if __name__ == "__main__":
    main()
