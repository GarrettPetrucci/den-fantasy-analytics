"""Map attributed, completed-game statistics into the native Rankings renderer."""
from collections import defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from den_fantasy_website import render_unified as renderer
from product_demo.rankings import COLORS, COLUMNS, dashboard_actuals, spotlight


def display_rows(data):
    players, identities, actuals, usage = [], {}, {}, []
    for person in data["people"]:
        gsis, pos, club = person["id"], person["position"], person["team"]
        entity = f"athlete:{uuid5(NAMESPACE_URL, 'https://github.com/nflverse/gsis/' + gsis)}"
        identity = {"entity_id": entity, "gsis_id": gsis, "espn_id": None}
        identities[entity] = identity
        players.append({
            **identity, "name": person["name"], "position": pos, "team": club,
            "opponent": data["next"].get(club, {}).get("opp"),
            "eligible": True, "identity_status": "verified", "match_method": "Week 8 roster GSIS identifier",
            "pos_rank": person["rank"], "ppr_rank": person["rank"], "flex_rank": person.get("flex_rank"),
            # The native display schema calls this slot projection. No projected value is supplied.
            "projection": person["baseline"], "grades": {}, "site_ranks": [],
            "source_points": [], "original": {}, "biography": {},
            "evidence": ["nflverse weekly player statistics and Week 8 roster"],
        })
        actuals[entity] = [{
            "week": game["week"], "ppr": game["points"],
            "stats": {"fpts": game["points"], "rush_att": game["carries"], "targets": game["targets"],
                      **{key: game.get(field, 0) for key, field in {
                          "pass_yds": "passing_yards", "pass_td": "passing_tds", "pass_int": "passing_interceptions",
                          "rush_yds": "rushing_yards", "rec_yds": "receiving_yards", "rec_rec": "receptions",
                      }.items()}},
        } for game in person["history"]]
        usage.extend({"entity_id": entity, "target_share": game["targets"] / game["team_targets"]
                      if game["team_targets"] else None} for game in person["history"] if pos != "K")
    players.sort(key=lambda player: (player["position"], player["pos_rank"], player["gsis_id"]))
    return players, identities, actuals, usage


def analysis_rows(players, actuals, data):
    groups = defaultdict(list)
    people = {person["id"]: person for person in data["people"]}
    for p in players:
        person = people[p["gsis_id"]]
        # Exclude pre-trade games from a current-team teammate comparison.
        same_team = all(g["team"] == p["team"] for g in person["history"])
        a = actuals[p["entity_id"]]
        weeks = tuple(g["week"] for g in a["appearances"])
        row = {"name": p["name"], "entity": p["entity_id"], "weeks": weeks,
               "ppr": round(a["averages"]["fpts"], 2), "carries": round(a["averages"]["rush_att"], 2),
               "targets": round(a["averages"]["targets"], 2)}
        groups[(p["position"], weeks)].append((p["team"] if same_team else None, row))
    result = {}
    for p in players:
        person = people[p["gsis_id"]]
        entity = p["entity_id"]
        history = person["history"]
        weeks = tuple(g["week"] for g in history)
        peers = sorted(groups[p["position"], weeks], key=lambda item: (-item[1]["ppr"], item[1]["name"]))
        context = data["defense"].get(p["opponent"], {}).get(p["position"])
        points = [g["points"] for g in history]
        unit = "kicking points" if p["position"] == "K" else "PPR"
        result[entity] = {
            "pros": f"Observed {p['projection']:.2f} {unit} per appearance across {len(points)} completed games.",
            "cons": (f"Observed scores ranged from {min(points):.2f} to {max(points):.2f} over this sample. "
                     + ("Fewer than four qualifying appearances." if len(points) < 4 else "The sample is four games.")),
            "outlook": f"Entering Week {data['week']}, ranked {p['pos_rank']} at {p['position']} by observed scoring average.",
            "team": [row for club, row in peers if club == p["team"] and row["entity"] != entity][:4]
                    if all(g["team"] == p["team"] for g in history) else [],
            "peers": [row for _, row in peers if row["entity"] != entity][:5],
            "matchup": {"opponent": p["opponent"], "games": context["games"], "ppr": round(context["points"], 2),
                        "targets": round(context["targets"], 2), "carries": round(context["carries"], 2)} if context else None,
        }
    return result


def snapshot(data, portraits=None):
    season, week, through = (data[key] for key in ("season", "week", "last_completed"))
    players, identities, games, usage = display_rows(data)
    actuals = dashboard_actuals(games, players)
    digest = renderer.sha(renderer.encoded(data))
    stats_sha = data["sources"]["stats_player_week_2026.csv"]["sha256"]
    window = {"first_week": 1, "last_week": through}
    context = {"season": season, "week": week, "through_week": through, "recent_window": window,
               "window": list(range(1, through+1)), "source_generation": digest,
               "source_manifest_sha256": digest, "source_csv_sha256": stats_sha, "families": {},
               "cards": {}, "players": {}, "tables": {}, "metrics": {}, "teams": {},
               "defaults": {pos: [] for pos in renderer.POSITIONS}, "policy": {"id": "historical"},
               "ranking_week": week}
    tier_members = {pos: [i for i, p in enumerate(players) if p["position"] == pos
                          or pos == "FLEX" and p["flex_rank"] is not None] for pos in renderer.POSITIONS}
    rank = {"season": season, "weeks": [week], "positions": renderer.POSITIONS, "historical": True,
            "images": {p["entity_id"]: "portraits/" + portraits[p["gsis_id"]]["file"]
                       for p in players if portraits and p["gsis_id"] in portraits},
            "image_candidates": identities, "photo_identity_report": {"bindings": []}, "logos": {},
            "team_names": {}, "profile_generation": "nflverse Week 8 roster", "lookup_bundle": "GSIS roster join",
            "profile_as_of": data["first_kickoff"], "profile_csv_sha256": data["sources"]["roster_2026.csv"]["sha256"],
            "evidence": [], "columns": COLUMNS, "experience_policy": "Biography is outside the historical export.",
            "production": {"default_season": season, "default_week": week},
            "grades": {"colors": COLORS, "thresholds": {pos: [] for pos in renderer.POSITIONS},
                       "caps": {pos: len(rows) for pos, rows in tier_members.items()},
                       "policy": "Groups show rank ranges.", "flex_policy": "FLEX ranks the same RB, WR and TE scoring inputs together."},
            "limitations": ["Box-score appearances only. Team marks and biography omitted."],
            "periods": {f"{season}:{week}": {"season": season, "week": week, "version": digest,
                         "players": players, "actuals": actuals, "tier_members": tier_members, "counts": {},
                         "actual_coverage": {"available": True, "through_week": through},
                         "provider_policy": {"inactive": [], "accepted": [], "historical": True}}}}
    book = {"season": season, "ranking_week": week, "actuals_through_game_week": through, "players": {}}
    blocks = {name: context.copy() for name in renderer.RANKING_BLOCKS}
    blocks.update({
        "ranking-data": rank, "ffp-v7-narratives": book, "ffp-v71-five-pilot": book,
        "tier-evidence": {**context, "players": spotlight(players, games, usage),
                          "clarity": {"schema_version": 1, "recent_window": window,
                                      "definitions": {"red_zone_max_yards": 20, "inside10_max_yards": 10}},
                          "provenance": {"statistics_generation": digest, "usage_manifest": digest}},
        "portfolio-analysis": analysis_rows(players, actuals, data),
    })
    pointer = {"season": season, "reporting_week": week, "completed_game_week": through,
               "ranked_entries": len(players), "ranking_generation": digest}
    return renderer.make_snapshot("rankings", pointer, {"review_kind": "historical_performance"},
                                  {"blocks": blocks, "evidence_links": {}})


def render(data, portraits=None):
    with TemporaryDirectory() as folder:
        source = Path(folder) / "historical.json"
        raw = renderer.encoded(snapshot(data, portraits))
        source.write_bytes(raw)
        html, _ = renderer.compose(source, None, renderer.sha(raw), None)
    if portraits:
        policy = b"img-src data:;"
        renderer.require(html.count(policy) == 1, "Historical image policy slot differs")
        html = html.replace(policy, b"img-src data: 'self' file:;", 1)
    return html.decode("utf-8")
