"""Project validated synthetic consensus and stats into the native dashboard schema."""
from base64 import b64encode
from collections import defaultdict
from io import BytesIO

from PIL import Image
from den_fantasy_website import render_unified as r
from data_pipelines.shared.metrics import scalar
from weekly_consensus_rankings.provider_policy import current
from weekly_fantasy_charts.fantasy_charts.precision import dumps

from . import fixtures as f


COLORS={"S":"#236354","A+":"#368276","A":"#437799","B":"#7085a0","C":"#988750","D":"#805964"}
COLUMNS={
    "QB":[("pass_yds","PASS YDS"),("pass_td","PASS TD"),("pass_int","INT")],
    "RB":[("rush_att","CARRIES"),("rush_yds","RUSH YDS"),("targets","TGT")],
    "WR":[("targets","TGT"),("rec_rec","REC"),("rec_yds","REC YDS")],
    "TE":[("targets","TGT"),("rec_rec","REC"),("rec_yds","REC YDS")],
    "FLEX":[("targets","TGT"),("rush_att","CARRIES"),("rec_yds","REC YDS")],
    "K":[], "DST":[],
}


def fallback_badge():
    data=BytesIO()
    Image.new("RGB",(24,24),"#467369").save(data,format="PNG")
    return "data:image/png;base64,"+b64encode(data.getvalue()).decode("ascii")


def rows_for_display(consensus):
    people = {(p["name"],p["position"],p["team"]):p for p in f.roster()}
    identity={}
    players=[]
    for row in consensus:
        pos,team=row["Position"],row["Team"]
        if pos=="DST":
            p=next(record for record in people.values() if record["position"]==pos and record["team"]==team)
        else:
            p=people[(row["Player Name"],pos,team)]
        projected=float(row["Average Projected PPR Points"])
        rk=row["PPR Rank"]
        grade=("S","A+","A","B","C","D")[min(5,(rk-1)//2)]
        player={k:p[k] for k in ("name","position","team")}
        player.update(entity_id=p["entity"],espn_id=p["espn"],gsis_id=p["gsis"],
            eligible=row["Eligible"],identity_status="verified",match_method="fixture provider crosswalk",
            pos_rank=row["Position Rank"],ppr_rank=rk,flex_rank=row.get("FLEX Rank") or None,projection=projected,
            grades={pos:grade,**({"FLEX":grade} if pos in ("RB","WR","TE") else {})},
            opponent=row["Opponent"],site_ranks=[row["FantasyPros Rank"] or None,row["Draft Sharks Rank"] or None,None],
            source_points=[row["FantasyPros Points"] or None,row["Draft Sharks Points"] or None,None],
            source_average=row["Average Website Rank"],source_count=row["Point Source Count"],
            original={},biography={},evidence=["Synthetic provider documents and explicit identity bindings"])
        identity[p["entity"]]={k:player[k] for k in ("entity_id","espn_id","gsis_id")}
        players.append(player)
    return players,identity


def dashboard_actuals(actuals, players):
    output={}
    for player in players:
        entity=player["entity_id"]
        history=actuals.get(entity,[])
        if not history:
            continue
        totals={k:sum(g["stats"][k] for g in history) for k in history[0]["stats"]}
        output[entity]={**player,"games":len(history),"known_games":len(history),
            "totals":totals,"averages":{k:float(v)/len(history) for k,v in totals.items()},
            "appearances":[{"week":g["week"],"ppr":g["ppr"]} for g in history]}
    for pos in r.POSITIONS:
        subset=[v for v in output.values() if v["position"]==pos or pos=="FLEX" and v["position"] in ("RB","WR","TE")]
        for mode in ("total","average"):
            bucket="totals" if mode=="total" else "averages"
            key=f"rank_{mode}"+("_flex" if pos=="FLEX" else "")
            for rank,entry in enumerate(sorted(subset,key=lambda v:(-v[bucket]["fpts"],v["name"])),1):
                entry[key]=rank
    return output


def supplemental(players, actuals, usage, defense):
    teams=defaultdict(list)
    peers=defaultdict(list)
    for player in players:
        key=player["entity_id"]
        info=actuals.get(key)
        if info is None:
            continue
        sample=[g["week"] for g in info["appearances"]]
        row={"name":player["name"],"team":player["team"],"entity":key,"weeks":sample,
            "ppr":round(info["averages"]["fpts"],2),
            "targets":round(info["averages"]["targets"],2),"carries":round(info["averages"]["rush_att"],2)}
        teams[player["team"],player["position"]].append(row)
        peers[player["position"],tuple(sample)].append(row)
    matchups={(x["defense"],x["position"]):x for x in defense["summary"]}
    projected={}
    for p in players:
        entity=p["entity_id"]
        info=actuals.get(entity)
        context=matchups.get((p["opponent"],p["position"]))
        if info:
            weeks=tuple(g["week"] for g in info["appearances"])
            teammate=[t for t in teams[p["team"],p["position"]] if tuple(t["weeks"])==weeks and t["entity"]!=entity]
            rivals=sorted([t for t in peers[p["position"],weeks] if t["entity"]!=entity],
                          key=lambda row:(-row["ppr"],row["name"]))
            opportunities=[u for u in usage if u["entity_id"]==entity]
            shares=[u["target_share"] for u in opportunities if u["target_share"] is not None]
            own=info["averages"]["fpts"]
            primary=("touches through carries" if p["position"]=="RB" else
                     "receiving opportunities" if p["position"] in ("WR","TE") else "completed-game scoring")
            pros=(f"Observed {own:.1f} PPR per game over {len(weeks)} matched appearances. "
                  + (f"Mean target share was {sum(shares)/len(shares):.1%} across qualified appearances."
                     if p["position"] in ("WR","TE") and shares else f"The ledger retains {primary} by game."))
            cons_p=("Average is based on only two matched appearances." if len(weeks)<3 else
                    "The observed sample covers three games. Roles and scoring opportunities can change.")
            outlook=(f"Consensus projects {p['projection']:.1f} PPR. Compare that projection with the same-position "
                     "peers and the opponent profile below before making a lineup choice.")
        else:
            teammate,rivals=[],[]
            pros="Both provider rankings and projection inputs remain visible in the comparison export."
            cons_p="No verified player-game scoring was supplied for this synthetic row."
            outlook="Use the saved projection as provisional context."
        projected[entity]={"pros":pros,"cons":cons_p,"outlook":outlook,
            "team":teammate[:4],"peers":rivals[:5],
            "matchup":{"opponent":p["opponent"],"games":context["games"],
                       "ppr":round(context["ppr_points_per_game"],2),
                       "targets":round(context["targets_per_game"],2),
                       "carries":round(context["carries_per_game"],2)} if context else None}
    return projected


def spotlight(players, actuals, usage):
    evidence={}
    for player in players:
        entity=player["entity_id"]
        history=actuals.get(entity,[])
        if not history:
            continue
        sample=[row for row in usage if row["entity_id"]==entity]
        weeks=[row["week"] for row in history]
        metrics={}
        for key in ("red_zone_carries","red_zone_targets","inside10_carries","inside10_targets"):
            measured=[row[key] for row in sample if key in row]
            if measured:
                total=sum(measured)
                metrics[key]={"total":total,"per_game":total/len(measured),
                              "games":len(measured),"observed_games":len(weeks)}
        shares=[row["target_share"] for row in sample if row["target_share"] is not None]
        by_field={"recent_ppr":"fpts","carries":"rush_att","targets":"targets","receptions":"rec_rec",
                  "passing_yards":"pass_yds","rush_yards":"rush_yds"}
        means={key:sum(row["stats"][field] for row in history)/len(history)
               for key,field in by_field.items()}
        means["target_share"]=sum(shares)/len(shares) if shares else None
        evidence[entity]={"entity_id":entity,"espn_id":player["espn_id"],"gsis_id":player["gsis_id"],
            "history":[{"week":row["week"],"points":row["ppr"]} for row in history],
            "opportunity_weeks":[{"week":w} for w in weeks],
            "stats":means,"clarity":{"position":player["position"],"observed_games":len(weeks),
                                     "observed_weeks":weeks,"metrics":metrics}}
    return evidence


def ranking_view(consensus, actuals, usage, defense, *, profile_sha256):
    players,identity=rows_for_display(consensus)
    actual=dashboard_actuals(actuals,players)
    season,week,through=f.SEASON,f.WEEK,max(f.OBSERVED)
    generation=r.sha(r.encoded(consensus))
    pointer={"season":season,"reporting_week":week,"completed_game_week":through,
             "ranked_entries":sum(p["eligible"] for p in players),"ranking_generation":generation}
    tiers={pos:[n for n,p in enumerate(players) if p["eligible"] and pos in p["grades"]] for pos in r.POSITIONS}
    rank={"season":season,"positions":r.POSITIONS,"weeks":[week],"images":{},
          "image_candidates":identity,"photo_identity_report":{"bindings":[]},"logos":{
              p["team"]:fallback_badge() for p in players if p["position"]=="DST"},
          "team_names":f.TEAM_NAMES,"profile_generation":"synthetic-profile-replay","lookup_bundle":"synthetic-provider-crosswalk",
          "profile_as_of":f.PREKICK,"profile_csv_sha256":profile_sha256,
          "evidence":[],"experience_policy":"Fictional athletes have no verified biography or experience.",
          "production":{"default_season":season,"default_week":week},"columns":COLUMNS,
          "grades":{"colors":COLORS,"thresholds":{pos:[] for pos in r.POSITIONS},
                    "caps":{pos:len(tiers[pos]) for pos in r.POSITIONS},
                    "policy":"Synthetic board tiers use display rank bands. Consensus ranks and points come from the original engine.",
                    "flex_policy":"Synthetic FLEX board uses the original RB/WR/TE rankings export."},
          "limitations":["All datasets are hand-authored fictional samples.","Tier bands are for the synthetic display."],
          "periods":{f"{season}:{week}":{"season":season,"week":week,"version":generation,"players":players,
             "actuals":actual,"actual_coverage":{"available":True,"through_week":through},"tier_members":tiers,
             "counts":{},"provider_policy":current()}}}
    window={"first_week":1,"last_week":through}
    lineage={"source_generation":r.sha(dumps(usage).encode()),"source_manifest_sha256":r.sha(dumps(actual).encode()),
             "source_csv_sha256":r.sha(r.encoded(defense))}
    context={"season":season,"week":week,"ranking_week":week,"through_week":through,
             "recent_window":window,**lineage,"families":{},"cards":{},"players":{},"tables":{},"metrics":{},
             "defaults":{pos:[] for pos in r.POSITIONS},"teams":{},
             "policy":{"id":"synthetic","approval":"fixture","minimum_games":2},
             "window":f.OBSERVED}
    book={"season":season,"ranking_week":week,"actuals_through_game_week":through,"players":{}}
    blocks={name:dict(context) for name in r.RANKING_BLOCKS}
    blocks.update({"ranking-data":rank,"ffp-v7-narratives":book,"ffp-v71-five-pilot":book,
        "tier-evidence":{**context,"players":spotlight(players,actuals,usage),
                         "clarity":{"schema_version":1,"recent_window":window,
                                    "definitions":{"red_zone_max_yards":20,"inside10_max_yards":10}},
                         "provenance":{"statistics_generation":lineage["source_generation"],
                                       "usage_manifest":lineage["source_manifest_sha256"]}}})
    blocks["portfolio-analysis"]=supplemental(players,actual,usage,defense)
    return r.make_snapshot("rankings",pointer,{"review_kind":"synthetic_fixture"},
                           scalar({"blocks":blocks,"evidence_links":{}}))
