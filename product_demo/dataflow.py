"""Run genuine collectors' contracts and calculators against limited fictional inputs."""
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from data_pipelines.defense_vs_position.calculations import calculate
from data_pipelines.player_usage.calculations import window_counts
from data_pipelines.shared.metrics import ADDITIVE, ratio, scalar
from data_pipelines.weekly_performance import scoring, sources
from player_profiles.id_map import Ledger, resolve
from weekly_consensus_rankings import draftshark_projections, fantasypros_projections, weekly_consensus
from weekly_fantasy_charts.fantasy_charts.precision import dumps
from weekly_injury_reports.intake_sources import espn_depth, espn_roster

from . import fixtures as f


def store(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(dumps(value)+"\n",encoding="utf-8")


def capture(root):
    owner=root/"nflverse"
    archive=sources.Sources(owner) if (owner/"sources.json").is_file() else sources.acquire(owner,f.SEASON,fetch=f.nflverse_transport())
    for team in f.TEAMS:
        path=root/"espn"/f"{team}.json"
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(f.espn_document(team))
        espn_roster(path.read_bytes(),f.SEASON,f.WEEK,team)
        depth=path.with_name(f"{team}-depth.json")
        depth.write_bytes(f.depth_document(team))
        espn_depth(depth.read_bytes(),f.SEASON,team)
    store(root/"espn"/"fictional-absence.json",{"season":f.SEASON,"week":3,"team":"DEN",
          "starter":f.FEATURED[0],"participation":"inactive","replacement":f.FEATURED[1]})
    return archive


def identities(root, archive):
    known={p["gsis"]:p for p in f.roster() if p["gsis"]}
    espn={str(p["espn_id"]):p for team in f.TEAMS
          for p in espn_roster((root/"espn"/f"{team}.json").read_bytes(),f.SEASON,f.WEEK,team)}
    ledger=Ledger(f.PREKICK)
    for row in archive.rows("players.csv"):
        p=known[row["gsis_id"]]
        confirming=espn.get(row["espn_id"])
        if confirming and (confirming["team"],confirming["player"])!=(row["team"],row["display_name"]):
            raise ValueError("Fictional cross-provider roster evidence conflicts")
        proof={"fixture":"nflverse player identity","source_sha256":archive.manifest["files"]["players.csv"]["sha256"]}
        ledger.add(p["entity"],"gsis",row["gsis_id"],proof)
        if confirming:
            ledger.add(p["entity"],"espn_athlete",row["espn_id"],{**proof,"fixture":"paired nflverse/ESPN evidence"})
        for namespace,key in (("fantasypros","fp"),("draft_sharks","ds")):
            ledger.add(p["entity"],namespace,str(p[key]),{"fixture":"explicit synthetic provider crosswalk"})
    result={"bindings":ledger.ordered(),"certificates":ledger.certificates}
    store(root/"identity.json",result)
    (root/"profiles.csv").write_bytes(f.csv_bytes([
        {"entity_id":p["entity"],"player":p["name"],"position":p["position"],
         "team":p["team"],"gsis_id":p["gsis"]} for p in known.values()
    ]))
    return result


def consensus(root, identity):
    by_provider=f.provider_rows()
    fp=[p for left,_ in by_provider for p in left]
    ds=[p for _,right in by_provider for p in right]
    for provider in (fp,ds):
        for row in provider:
            if datetime.fromisoformat(row["Source Updated At UTC"]) > datetime.fromisoformat(f.KICKOFF):
                raise ValueError("Fictional projection is after the kickoff cutoff")
    inputs=root/"provider-csv"
    fp_path=inputs/"fantasypros_projections.csv"
    ds_path=inputs/"draftshark_projections.csv"
    inputs.mkdir(parents=True,exist_ok=True)
    fantasypros_projections.save_csv(fp,fp_path)
    draftshark_projections.save_csv(ds,ds_path)
    groups=weekly_consensus.load_sources(inputs,f.SEASON,f.WEEK,{})
    # Attach the separately verified crosswalk to the original source groups.
    # The consensus engine still owns all scores, spread checks, and ranking.
    by_entity={}
    for key, group in groups.items():
        if key[0]=="DST":
            by_entity[key]=group
            continue
        names={"FantasyPros":"fantasypros","Draft Sharks":"draft_sharks"}
        refs={resolve(identity,names[src],str(row["player_id"])) for src,row in group.items()}
        if len(refs)!=1 or None in refs:
            raise ValueError(f"Ambiguous or missing provider bindings for synthetic {key[0]} row")
        entity=next(iter(refs))
        if entity in by_entity:
            raise ValueError("Duplicate verified consensus entity across source groups")
        by_entity[entity]=group
    output=root/"consensus"
    output.mkdir(exist_ok=True)
    rows=weekly_consensus.combine(groups,f.SEASON,f.WEEK,1,True)
    weekly_consensus.write_outputs([
        ("consensus_rankings.csv",weekly_consensus.BASE_FIELDS,rows),
        ("source_comparison.csv",weekly_consensus.COMPARISON_FIELDS,rows),
        ("flex_rankings.csv",weekly_consensus.FLEX_FIELDS,weekly_consensus.flex_rows(rows))
    ],output)
    return rows


def statistical_views(root, archive, identity):
    results={}
    data=archive.rows(f"stats_player_week_{f.SEASON}.csv")
    plays=archive.rows(f"pbp_{f.SEASON}.csv.gz")
    credited,_,missing=window_counts(plays)
    if missing:
        raise ValueError("Synthetic opportunity record missed a field-position input")
    usage=[]
    for row in data:
        entity=resolve(identity,"gsis",row["player_id"],f.SEASON)
        if not entity:
            raise ValueError("A synthetic player-game lost its stable identity")
        ints={key:int(row[key]) for key in ("week","receptions","targets","carries","receiving_yards",
              "receiving_tds","rushing_yards","rushing_tds","passing_yards","passing_tds","passing_interceptions","field_goals")}
        values=dict.fromkeys(scoring.OFFENSE,0)
        values.update(pass_yds=ints["passing_yards"],pass_td=ints["passing_tds"],pass_int=ints["passing_interceptions"],
            rush_yds=ints["rushing_yards"],rush_td=ints["rushing_tds"],
            rec_yds=ints["receiving_yards"],rec_rec=ints["receptions"],rec_td=ints["receiving_tds"])
        kick=dict.fromkeys(scoring.KICKING,0)
        kick["fg_40_49"]=ints["field_goals"]
        points,ledger=scoring.player_score(values,kick if row["position"]=="K" else None)
        observed=credited[row["game_id"],row["team"],row["player_id"]]
        if any(observed[key]!=ints[key] for key in ("targets","carries")):
            raise ValueError("PBP opportunities do not reconcile to the synthetic box score")
        stats={**values,"targets":ints["targets"],"rush_att":ints["carries"],"fpts":points}
        results.setdefault(entity,[]).append({"week":ints["week"],"ppr":points,"stats":stats,"ledger":ledger})
        if row["position"] in ("QB","RB","WR","TE"):
            normalized=dict.fromkeys(ADDITIVE,Decimal(0))
            for key in normalized:
                normalized[key]=Decimal(ints.get(key,observed.get(key,0)))
            normalized.update(game_id=row["game_id"],week=ints["week"],team=row["team"],
                opponent_team=row["opponent_team"],position=row["position"],entity_id=entity,ppr_points=points)
            usage.append(normalized)
    team_totals=defaultdict(Decimal)
    for item in usage:
        team_totals[item["game_id"],item["team"]]+=item["targets"]
    for item in usage:
        item["target_share"]=ratio(item["targets"],team_totals[item["game_id"],item["team"]])
    games={r["game_id"]:r for r in archive.rows("schedules.csv")}
    defense=scalar(calculate(usage,games,season=f.SEASON,weeks=f.OBSERVED))
    store(root/"score-ledgers.json",results)
    store(root/"player-usage.json",usage)
    store(root/"defense-position.json",defense)
    return results,usage,defense
