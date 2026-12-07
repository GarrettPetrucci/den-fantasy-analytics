"""Bind fictional practice evidence and prepared football context for both phases."""
from decimal import Decimal
from hashlib import sha256
import json

from den_fantasy_website import render_unified as renderer
from weekly_injury_reports.claim_reconciliation import reconcile_narrative
from weekly_injury_reports.fantasy_impact import deterministic_relationship, select_impacts
from weekly_injury_reports.impact_diagnostics import source_opportunity
from weekly_injury_reports.injury_classifier import classify_fantasy_injury
from weekly_injury_reports.intake_sources import espn_depth, espn_roster
from weekly_injury_reports.official_team_practice import parse_team_practice_history
from weekly_injury_reports.report_status import merge_observations
from weekly_injury_reports.return_impact import select_return_impacts
from weekly_injury_reports.source_collection import capture_league
from weekly_injury_reports.injury_common import check_refs

from . import fixtures as f
from .dataflow import store


COLORS = {"DEN":{"primary":"#aa502e"},"KC":{"primary":"#a63c44"},
          "LV":{"primary":"#575865"},"LAC":{"primary":"#216b93"}}


def person(row, role, actuals):
    history=actuals.get(row["entity"],[])
    n=len(history)
    averages={key:float(sum(g["stats"][field] for g in history)/n) for key,field in
              (("ppr","fpts"),("carries","rush_att"),("targets","targets"))} if n else {}
    return {"player":{"namespace":"athlete","id":row["entity"].split(":")[1],"name":row["name"],
                      "team":row["team"],"position":row["position"]},
            "photo":{"available":False},"role":role,
            "statistics":{"history":[{"week":g["week"],"ppr":float(g["ppr"]),"state":"observed"} for g in history],
                          "observed_games":n,"averages":averages,"samples":dict.fromkeys(averages,n),
                          "source_ids":["fixture-weekly-stats"]}}


def impacts(phase, case, row, starter, teammate, actuals, projections, sources, absence):
    status=row["game_status"]
    partner=person(teammate,"RB2",actuals)
    projection=float(projections[teammate["name"]])
    if status=="No Game Designation":
        story={"case_id":case,"player":person(starter,"RB1",actuals)["player"],"season":f.SEASON,
               "current_availability":dict(row["availability"],presentation_state="RETURNING"),
               "section":"expected_to_play","returning_subtype":"missed_prior_game",
               "return_impact_policy":"projection_and_absence_role_v2",
               "prior_game_absence":{"confirmed":absence["participation"]=="inactive","week":absence["week"],
                                     "source_ids":["fixture-absence"]}}
        candidate={"player":partner["player"],"previous_projection":projection+4,
                   "upcoming":{"projection":projection},"availability":{"roster_status":"Active","current_role":"RB2","position":"RB"},
                   "absence_role":{"episode_id":case,"week":absence["week"],
                                   "source_ids":["fixture-depth","fixture-absence"]}}
        selected=select_return_impacts(story,[candidate],f.WEEK,sources)["selected"]
        if not selected:
            raise ValueError("Returning synthetic starter failed the original contraction gate")
        item=selected[0]
        return [{**partner,"mode":"RETURN_CONTRACTION","label":"Possible opportunity contraction",
                 "analysis":{"text":f"{item['prior_projection']:g} to {projection:g} projected PPR. "
                             "The temporary replacement role may contract as the starter returns."},
                 "observed_fact":{"text":"The saved depth fixture places the teammate in the temporary role during the confirmed absence."},
                 "source_ids":item["source_ids"]+["fixture-projections"]}]
    opportunity=source_opportunity(row["availability"])
    relationship=deterministic_relationship("RB","RB1","RB2")
    candidate={"player":partner["player"],"relationship":relationship,"same_team":True,
        "ranking_inputs":{"availability_tier":0,"upcoming_projection":projection,
                          "directness":0,"depth_rank":2,"stable_usage":partner["statistics"]["averages"]["carries"]},
        "causal_evidence":{"plausible":True},"own_availability":{"state":"HEALTHY"},
        "source_opportunity":opportunity}
    selected=select_impacts([candidate])
    if not selected:
        raise ValueError("Synthetic understudy failed the original beneficiary gate")
    return [{**partner,"mode":"EVIDENCE","label":"Conditional direct replacement",
             "analysis":{"text":"If the starter misses the game, the saved RB2 could inherit a portion of the carries."},
             "observed_fact":{"text":"The synthetic depth fixture lists this teammate directly behind the injured starter."},
             "source_ids":["fixture-depth","fixture-projections","fixture-weekly-stats",f"fixture-nfl-{phase}"]}]


def capture_injury(root, phase):
    """Store the two different fictional source shapes for an independent phase."""
    folder=root/"injury-fixtures"
    folder.mkdir(parents=True,exist_ok=True)
    league=folder/f"{phase}.html"
    practice=folder/f"{phase}-team.html"
    for path,body in ((league,f.injury_document(phase)),(practice,f.practice_history(phase)[0])):
        if path.is_file():
            if path.read_bytes()!=body:
                raise ValueError("Retained synthetic injury capture differs from its fixture")
        else:
            path.write_bytes(body)
    return league,practice


def phase_snapshot(root, phase, actuals, projections):
    clock=f.CLOCKS[phase]
    path,practice_path=capture_injury(root,phase)
    body=path.read_bytes()
    league=capture_league(f.SEASON,f.WEEK,fetch=lambda _: (body, {}),observed_at=clock)
    incoming=league["facts"]
    sid=f"fixture-nfl-{phase}"
    practice_id=f"fixture-team-{phase}"
    _,practice_url,registry=f.practice_history(phase)
    practice=parse_team_practice_history(practice_path.read_bytes(),f.SEASON,f.WEEK,practice_url,team_registry=registry)
    absence_raw=(root/"espn"/"fictional-absence.json").read_bytes()
    absence=json.loads(absence_raw)
    if (absence["starter"],absence["replacement"],absence["team"])!=(*f.FEATURED[:2],"DEN"):
        raise ValueError("Fictional prior absence cannot be bound to the intended teammate")
    den_depth=(root/"espn"/"DEN-depth.json").read_bytes()
    roles={p["player"]:p["role"] for p in espn_depth(den_depth,f.SEASON,"DEN")}
    if [roles.get(p) for p in f.FEATURED[:2]]!=["RB1","RB2"]:
        raise ValueError("Fictional depth report lost the starting/backup relationship")
    sources={sid:{"name":f"Synthetic league report · {phase.title()}","retrieved_at":clock,"sha256":league["sha256"]},
             practice_id:{"name":f"Synthetic team practice history · {phase.title()}","retrieved_at":clock,
                          "sha256":practice["source_sha256"]},
             "fixture-weekly-stats":{"name":"Synthetic nflverse box-score and participation fixture","retrieved_at":clock},
             "fixture-depth":{"name":"Synthetic ESPN-style team depth and roster context","retrieved_at":clock,
                              "sha256":sha256(den_depth).hexdigest()},
             "fixture-absence":{"name":"Authored fictional Week 3 participation and replacement record","retrieved_at":clock,
                                "sha256":sha256(absence_raw).hexdigest()},
             "fixture-projections":{"name":"Fixture-backed consensus and projection comparison","retrieved_at":clock}}
    rows=[]
    # The original deduplicator operates inside one player's observation stream.
    for raw in incoming:
        rows.extend(merge_observations([dict(raw,observed_at=clock,practice_date=clock[:10],
            practice_status=raw["practice_participation"],game_status=raw["game_designation"],
            source_ids=[sid],authority="official")],clock))
    known={p["name"]:p for p in f.roster()}
    players=[]
    for case_id, fact in enumerate(rows,1):
        player=known[fact["player_name"]]
        team=player["team"]
        roster=espn_roster((root/"espn"/f"{team}.json").read_bytes(),f.SEASON,f.WEEK,team)
        member=next(p for p in roster if p["espn_id"]==player["espn"] and p["player"]==player["name"])
        status=fact["game_status"]
        proj=Decimal(str(projections[player["name"]]))
        baseline=proj if proj>=8 else Decimal("11")  # Documented fictional pre-injury baseline.
        reserve=member["roster_status"]=="Injured Reserve"
        section,reason=classify_fantasy_injury(player["position"],player["position"]+"1",baseline,proj,
            new=player["name"]!=f.ONGOING,hard_negative=status in {"Out","Doubtful"} or not status and fact["practice_status"]=="DNP")
        if section is None:
            continue
        group="ir" if reserve else {"major":"key","notable":"notable","ongoing":"ongoing","expected_to_play":"notable"}[section]
        case=f"fictional-{case_id}"
        availability={"game_status":status,"practice_status":fact["practice_status"],
                      "practice_reason":fact["injury_description"],"authority":"official",
                      "roster_status":member["roster_status"],"reserve_status":"Injured Reserve" if reserve else ""}
        athlete_practice=next((p for p in practice["players"] if p["player"]==player["name"]),None)
        if athlete_practice:
            observations=merge_observations([dict(o,authority="official",source_ids=[practice_id])
                                             for o in athlete_practice["practice_observations"]],clock)
            availability["practice_reason"] += " · " + " → ".join(o["practice_status"] for o in observations)
        fact["availability"]=availability
        shown="Injured Reserve" if reserve else status or "Practice only"
        beneficiaries=impacts(phase,case,fact,player,known[f.FEATURED[1]],actuals,projections,sources,absence) if player["name"]==f.FEATURED[0] else []
        takeaway=(beneficiaries[0]["analysis"]["text"] if beneficiaries else
                  "Monitor the next official update. This report does not establish future playing time.")
        supplemental=[]
        attribution=""
        if phase=="saturday" and player["name"]==f.FEATURED[0]:
            for index,(when,value) in enumerate((("wednesday","Uncertain"),("saturday","Likely to dress")),1):
                ref=f"fixture-editorial-{when}"
                sources[ref]={"name":f"Authored fictional update · {value}",
                              "retrieved_at":f.CLOCKS[when],"published_at":f.CLOCKS[when]}
                supplemental.append({"claim_id":f"fictional-claim-{index}","claim_type":"latest_status",
                    "context_type":"EXPECTATION","value":value,"published_at":f.CLOCKS[when],"source_ids":[ref]})
            audit=reconcile_narrative(supplemental,official_status=availability)
            if audit["can_override_official"] or audit["pairs"][0]["category"]!="LATER_UPDATE":
                raise ValueError("Fictional supplemental update did not preserve official authority")
            store(root/"injuries"/"narrative-audit.json",audit)
            attribution=" Two attributed fictional updates are dated separately. The official designation governs."
        players.append({**person(player,player["position"]+"1",actuals),"case_id":case,"group":group,
            "injury":fact["injury_description"],"display_status":shown,"status_key":shown.lower().replace(" ","-"),
            "availability":availability,"source_ids":[sid]+([practice_id] if athlete_practice else []),
            "latest":{"status":shown,"source_ids":[sid]},
            "beneficiaries":beneficiaries,"saved_takeaway":{"text":takeaway},
            "supplemental_source_ids":[claim["source_ids"][0] for claim in supplemental],
            "saved_narrative":f"{player['name']} was {fact['practice_status']}. {shown}. {reason}. {takeaway}{attribution}",
            "matchup":{"season":f.SEASON,"week":f.WEEK,"away":f.RIVAL[team],"home":team,"date":f.KICKOFF}})
    for player in players:
        check_refs(player,sources)
    report=renderer.sha(renderer.encoded(players))
    data={"label":phase.title(),"players":players,"sources":sources,"as_of":clock,"intake_captured_at":clock,
          "prepared_at":clock,"intake_run_id":f"fixture-{phase}","frozen_generation":report,
          "report_sha256":report}
    pin={"generation":report,"report_sha256":report,"intake_id":data["intake_run_id"],"eligible":len(players)}
    store(root/"injuries"/f"{phase}.json",{"synthetic":True,**data})
    return data,pin


def injury_view(root, actuals, projections, phases):
    data,pins={},{}
    for phase in phases:
        data[phase],pins[phase]=phase_snapshot(root,phase,actuals,projections)
    period={"season":f.SEASON,"reporting_week":f.WEEK,"completed_game_week":max(f.OBSERVED),
            "recent_game_weeks":f.OBSERVED,"phases":pins}
    payload={"season":f.SEASON,"report_week":f.WEEK,"completed_week":max(f.OBSERVED),
             "snapshots":data,"colors":COLORS,"portraits":{}}
    return renderer.make_snapshot("injuries",period,{"review_kind":"synthetic_fixture"},payload)
