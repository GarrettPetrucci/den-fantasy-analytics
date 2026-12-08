"""Admit only licensed, hash-verified fields from an explicit retained archive."""
import csv
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
import io
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from data_pipelines.shared.metrics import ppr, scalar
from data_pipelines.weekly_performance.adapter import team
from data_pipelines.weekly_performance.scoring import KICKING, ledger, total

SEASON, WEEK = 2026, 9
POSITIONS = ("QB", "RB", "WR", "TE", "K")
FLEX = {"RB", "WR", "TE"}
SOURCES = {
    "schedules.csv": "schedules/games.csv",
    "stats_player_week_2026.csv": "stats_player/stats_player_week_2026.csv",
    "stats_team_week_2026.csv": "stats_team/stats_team_week_2026.csv",
    "roster_2026.csv": "rosters/roster_2026.csv",
}
RELEASE = "https://github.com/nflverse/nflverse-data/releases/download/"
OFFENSE = ("passing_yards", "passing_tds", "passing_interceptions", "rushing_yards", "rushing_tds",
           "receiving_yards", "receiving_tds", "receptions", "passing_2pt_conversions",
           "rushing_2pt_conversions", "receiving_2pt_conversions", "sack_fumbles_lost",
           "rushing_fumbles_lost", "receiving_fumbles_lost")
USAGE = ("carries", "targets", "attempts")
KICKS = ("fg_made_0_19", "fg_made_20_29", "fg_made_30_39", "fg_made_40_49", "fg_made_50_59",
         "fg_made_60_", "pat_made", "fg_att", "pat_att")
PHASES = {
    "Wednesday": "2026-11-04T23:00:00-05:00",
    "Saturday": "2026-11-07T23:00:00-05:00",
}
NFL_ARCHIVE = "https://www.nfl.com/injuries/league/2026/reg9"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"


def retained(folder):
    """Open only the explicitly licensed files. Raw responses stay outside the export."""
    manifest = json.loads((folder / "sources.json").read_bytes())
    if manifest["season"] != SEASON:
        raise ValueError("Wrong season in source manifest")
    for name, endpoint in SOURCES.items():
        receipt = manifest["files"][name]
        raw = (folder / name).read_bytes()
        if receipt["url"] != RELEASE + endpoint or receipt["sha256"] != sha256(raw).hexdigest():
            raise ValueError(f"Unqualified source bytes: {name}")
        rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        yield name, list(rows), {key: receipt[key] for key in ("url", "sha256", "retrieved_at")}


def kickoff(row):
    return datetime.fromisoformat(f"{row['gameday']}T{row['gametime']}").replace(tzinfo=ZoneInfo("America/New_York"))


def integers(row, fields):
    return {key: int(row[key]) for key in fields}


def game_points(row):
    if row["position"] == "K":
        made = integers(row, KICKS)
        if made["fg_att"] + made["pat_att"] == 0:
            return None
        values = dict(zip(KICKING, (sum(made[key] for key in KICKS[:3]), made["fg_made_40_49"],
                                    made["fg_made_50_59"] + made["fg_made_60_"], made["pat_made"])))
        return total(ledger(values, KICKING))
    # Use the native offense-only rates over box-score fields. Recoveries and return TDs
    # require event-level attribution, so this public baseline leaves them outside its scope.
    return ppr(integers(row, OFFENSE))


def file_rows(rows, field):
    return (row for row in rows if row["season"] == str(SEASON) and row[field] == "REG")


def export(folder):
    tables, provenance = {}, {}
    for name, rows, receipt in retained(folder):
        tables[name], provenance[name] = rows, receipt
    games = [row for row in file_rows(tables["schedules.csv"], "game_type") if 1 <= int(row["week"]) <= WEEK]
    earlier = [row for row in games if int(row["week"]) < WEEK]
    upcoming = [row for row in games if int(row["week"]) == WEEK]
    if not upcoming or not earlier:
        raise ValueError("Retained schedule omits a required slate")
    cutoff = min(map(kickoff, upcoming))
    if max(datetime.fromisoformat(item["retrieved_at"]) for item in provenance.values()) >= cutoff:
        raise ValueError("Statistics snapshot must predate the first reporting-week kickoff")
    if any(not row["home_score"].isdigit() or not row["away_score"].isdigit()
           or kickoff(row) >= cutoff for row in earlier):
        raise ValueError("Completed-game slate is missing a final score")
    if any(row["home_score"] or row["away_score"] for row in upcoming):
        raise ValueError("Reporting-week results must be absent from the snapshot")
    schedule = {}
    for row in earlier:
        gid = row["game_id"]
        if gid in schedule:
            raise ValueError("Duplicate completed game")
        schedule[gid] = {"week":int(row["week"]), "home":team(row["home_team"]), "away":team(row["away_team"])}
    all_teams = {(gid, game[key]) for gid,game in schedule.items() for key in ("home","away")}
    team_targets = {}
    for row in file_rows(tables["stats_team_week_2026.csv"], "season_type"):
        if 1 <= int(row["week"]) < WEEK:
            key = (row["game_id"], team(row["team"]))
            if key in team_targets or key not in all_teams or schedule[key[0]]["week"] != int(row["week"]):
                raise ValueError("Unexpected team-game statistics")
            team_targets[key] = int(row["targets"])
    if set(team_targets) != all_teams:
        raise ValueError("Team target denominators do not cover the completed slate")

    roster = defaultdict(set)
    for row in file_rows(tables["roster_2026.csv"], "game_type"):
        if row["week"] == str(WEEK-1) and re.fullmatch(r"00-\d{7}", row["gsis_id"]):
            roster[row["gsis_id"]].add((team(row["team"]), row["position"]))

    appearances = defaultdict(list)
    names = {}
    seen = set()
    game_checks = Counter()
    defense = defaultdict(lambda:[Decimal(0),0,0])
    for row in file_rows(tables["stats_player_week_2026.csv"],"season_type"):
        if not 1 <= int(row["week"]) < WEEK:
            continue
        gid, club, opp = row["game_id"], team(row["team"]), team(row["opponent_team"])
        if (gid,club) not in all_teams or (gid,opp) not in all_teams or club == opp or int(row["week"]) != schedule[gid]["week"]:
            raise ValueError("Weekly player row conflicts with the final schedule")
        game_checks[gid,club] += 1
        pos, identifier = row["position"], row["player_id"]
        if pos not in POSITIONS or not re.fullmatch(r"00-\d{7}", identifier):
            continue
        if (identifier,gid) in seen:
            raise ValueError("Duplicate player-game")
        seen.add((identifier,gid))
        points = game_points(row)
        if points is None:
            continue
        workload = integers(row, USAGE)
        targets = workload["targets"]
        denom = team_targets[gid,club]
        if not 0 <= targets <= denom:
            raise ValueError("Player targets exceed the team denominator")
        names[identifier] = row["player_display_name"]
        game = {"week":int(row["week"]), "game":gid,"team":club,"opp":opp,"position":pos,
                "points":points,**workload,"team_targets":denom}
        if pos != "K":
            game.update(integers(row, ("passing_yards", "passing_tds", "passing_interceptions",
                                       "rushing_yards", "receiving_yards", "receptions")))
        appearances[identifier].append(game)
        if game["week"] >= WEEK-4 and pos != "K":
            aggregate = defense[opp,pos]
            aggregate[0] += points
            aggregate[1] += targets
            aggregate[2] += workload["carries"]
    if set(game_checks) != all_teams:
        raise ValueError("Player statistics do not cover the completed slate")

    future = {}
    for row in upcoming:
        for side, other in (("home","away"),("away","home")):
            club = team(row[f"{side}_team"])
            if club in future:
                raise ValueError("Duplicate upcoming team")
            future[club] = {"opp":team(row[f"{other}_team"]), "side":side, "kickoff":kickoff(row).isoformat()}
    defensive_games = Counter(club for (gid,club) in all_teams if schedule[gid]["week"] >= WEEK-4)
    people, chart_matches = [], []
    for identifier, rows in sorted(appearances.items()):
        if len(roster[identifier]) != 1:
            continue
        club, pos = next(iter(roster[identifier]))
        if pos not in POSITIONS or not names[identifier]:
            continue
        ordered = sorted((row for row in rows if row["position"] == pos), key=lambda x:(x["week"],x["game"]))
        history = ordered[-4:]
        if not history:
            continue
        people.append({"id":identifier,"name":names[identifier],"team":club,"position":pos,
                       "history":history,"baseline":sum(row["points"] for row in history)/len(history)})
        if pos == "K":
            continue
        for index, game in enumerate(ordered):
            prior = [row for row in ordered[max(0, index-4):index] if row["week"] < game["week"]]
            if game["week"] < WEEK-4 or len(prior) < 2:
                continue
            chart_matches.append({"player_id":identifier, "name":names[identifier], "position":pos,
                "team":game["team"], "week":game["week"], "actual":game["points"],
                "projected":sum(row["points"] for row in prior)/len(prior),
                "reference":[{"week":row["week"], "points":row["points"]} for row in prior]})
    for pos, group in group_positions(people).items():
        give_ranks(group, "rank")
    give_ranks([p for p in people if p["position"] in FLEX], "flex_rank")
    counts = Counter(row["week"] for row in schedule.values())
    defense_output = {}
    for club,n in sorted(defensive_games.items()):
        defense_output[club] = {}
        for pos in POSITIONS[:-1]:
            points, targets, carries = defense[club,pos]
            defense_output[club][pos] = {"games":n,"points":points/n,"targets":Decimal(targets)/n,"carries":Decimal(carries)/n}
    return scalar({"season":SEASON,"week":WEEK,"last_completed":WEEK-1, "first_kickoff":cutoff.isoformat(),
                   "sources":provenance,"license":CC_BY,"people":people,"next":future,
                   "completed_games":dict(sorted(counts.items())), "defense":defense_output,
                   "chart_matches":chart_matches})


def group_positions(people):
    return {pos:[p for p in people if p["position"] == pos] for pos in POSITIONS}


def give_ranks(people, field):
    prior, rank = None, None
    for index, person in enumerate(sorted(people,key=lambda p:(-p["baseline"],p["id"])),1):
        if prior != person["baseline"]:
            rank = index
        person[field] = rank
        prior = person["baseline"]
