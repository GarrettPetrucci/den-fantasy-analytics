"""Author synthetic responses at the original parser boundaries."""
import csv
import gzip
from html import escape
from io import StringIO
import json
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

from data_pipelines.weekly_performance.sources import routes
from weekly_consensus_rankings import draftshark_projections as sharks, fantasypros_projections as pros
from weekly_consensus_rankings.weekly_consensus import POSITIONS

SEASON, WEEK = 2026, 4
OBSERVED = [1, 2, 3]
PREKICK = "2026-10-02T18:00:00+00:00"
KICKOFF = "2026-10-04T20:00:00+00:00"
CLOCKS = {"wednesday": "2026-09-30T19:00:00+00:00", "saturday": "2026-10-03T19:00:00+00:00"}
TEAMS = ("DEN", "KC", "LV", "LAC")
RIVAL = dict(DEN="KC", KC="DEN", LV="LAC", LAC="LV")
FEATURED = ("Milo Traverse", "Avery Switchback", "Cedar Beacon", "Ellis Lantern")
RESERVE = "Sky Summit"
ONGOING = "Robin Briar"
TEAM_NAMES = {"DEN":"Denver", "KC":"Kansas City", "LAC":"Los Angeles", "LV":"Las Vegas"}


def roster():
    result = []
    for lane, position in enumerate(POSITIONS):
        teams = TEAMS * 3 if position != "DST" else (
            "DEN", "KC", "LV", "LAC", "ATL", "BUF", "ARI", "BAL", "DAL", "CHI", "DET", "CLE"
        )
        for index, team in enumerate(teams):
            ident = lane * 100 + index + 1
            name = f"{position.title()} Prospect {index + 1:02d}"
            if position == "RB" and index in (0, 4):
                name = FEATURED[0 if index == 0 else 1]
            if position == "WR" and index == 1:
                name = FEATURED[2]
            if position == "TE" and index == 2:
                name = FEATURED[3]
            if position == "WR" and index == 3:
                name = RESERVE
            if position == "WR" and index == 7:
                name = ONGOING
            namespace = "dst" if position == "DST" else "athlete"
            result.append(dict(name=name, position=position, team=team, index=index,
                entity=f"{namespace}:{uuid5(NAMESPACE_URL, 'den-fantasy-fictional/' + str(ident))}",
                gsis=f"00-{ident:07d}" if position != "DST" else None,
                espn=str(80000+ident) if position != "DST" else None,
                fp=90000+ident, ds=95000+ident))
    return result


def points(player):
    pos, i = player["position"], player["index"]
    top = {"QB":24, "RB":21, "WR":18, "TE":14, "K":10, "DST":12}[pos]
    return Decimal(top) - Decimal("0.8") * i


def fantasypros_document(position, players):
    rows = [
        dict(player_id=p["fp"],player_name=p["name"],player_position_id=position,
             player_team_id=p["team"],player_opponent_id=RIVAL.get(p["team"],""),
             player_game_status="scheduled" if p["team"] in RIVAL else "",
             r2p_pts=str(points(p)),rank_ecr=p["index"]+1)
        for p in players
    ]
    if position == "RB":
        rows.append(dict(rows[0]))  # Exact repeated render of a single synthetic record.
    blob = dict(sport="NFL",ranking_type_name="weekly",position_id=position,year=SEASON,week=WEEK,
        scoring="PPR" if position in {"RB","WR","TE"} else "STD",count=len(rows),players=rows)
    return "<script>var ecrData = " + json.dumps(blob) + ";</script>"


def draft_sharks_document(position, players):
    config = dict(basePath="weekly-rankings",week=WEEK,fantasyPosition=sharks.POSITIONS[position],
                  pprScoring="ppr",superflex=False,selectedScoringConfig={"pprScoring":"ppr"})
    rows = []
    for p in players:
        if position == "RB" and p["index"] == 11:
            continue  # A single absent player is distinct from a missing position/provider.
        matchup = RIVAL.get(p["team"],"")
        if p["team"] in ("DEN","LV"):
            matchup = "@" + matchup
        # DS Proj is the native source ranking basis, 3D is the consensus point input.
        fields = {"matchup":matchup,"weekly3dPts":points(p)+Decimal("1.2"),
                  "weeklyPts":points(p)+Decimal("3.2"),"consensusWeeklyPts":"",
                  "weeklyFloorPts":"","weeklyCeilingPts":""}
        fields_html = "".join(f'<td data-attribute="{k}">{v}</td>' for k,v in fields.items())
        tag = "DEF" if position=="DST" else position
        rows.append(f'<tbody data-player-row="1" data-fantasy-position="{tag}" data-player-name="{escape(p["name"])}" data-key="{p["ds"]}">'
                    f'<tr><td class="rank">{p["index"]+1}</td><td><span class="player-details-group__team-name">{p["team"]}</span></td>'
                    f'{fields_html}</tr></tbody>')
    return f'<title>{SEASON} Week {WEEK}</title><script>var appData={json.dumps(config)};</script><time datetime="{PREKICK}"></time><table>{"".join(rows)}</table>'


def provider_rows():
    result = []
    for position in POSITIONS:
        players = [p for p in roster() if p['position']==position]
        fp = pros.parse_page(fantasypros_document(position, players),position,SEASON,WEEK)
        for row in fp:
            row.update({"Rankings Page Points":row["Projected PPR Points"],
                        "Projection Source URL":row["Source URL"],"Projection Updated At":PREKICK,
                        "Retrieved At UTC":PREKICK,"Source Updated At UTC":PREKICK})
        doc,_,updated = sharks.validate_page(draft_sharks_document(position, players),position,SEASON,WEEK)
        ds = [sharks.parse_player(node,position,SEASON,WEEK,updated,PREKICK) for node in sharks.row_nodes(doc)]
        result.append((pros.assign_ranks(fp),sharks.assign_ranks(ds)))
    return result


def box_scores():
    """Small fictional receiving/rushing/passing line for every non-DST row."""
    for player in roster():
        if player["position"]=="DST":
            continue
        for week in OBSERVED:
            pos, i = player["position"], player["index"]
            if pos=="RB" and i in (0,5,8) and week==3:
                continue
            yield dict(season=SEASON, week=week, season_type="REG",
                game_id=f"{SEASON}_{week:02d}_"+"_".join(sorted((player['team'],RIVAL[player['team']]))),
                team=player["team"], opponent_team=RIVAL.get(player["team"],"BUF"), player_id=player["gsis"],
                position=pos, receptions=(3+(i+week)%5 if pos in ("WR","TE","RB") else 0),
                targets=(5+(i+week)%6 if pos in ("WR","TE","RB") else 0),
                carries=(14+(i+week)%6 if pos=="RB" else 0),
                receiving_yards=(27+((i+week)*9)%68 if pos in ("WR","TE","RB") else 0),
                receiving_tds=int(pos in ("WR","TE","RB") and (i+week)%3==0),
                rushing_yards=(48+((i+week)*7)%48 if pos=="RB" else 0),
                rushing_tds=int(pos=="RB" and (i+week)%3==0),
                passing_yards=(195+((i+week)*11)%105 if pos=="QB" else 0),
                passing_tds=(1+(i+week)%3 if pos=="QB" else 0),
                passing_interceptions=int(pos=="QB" and i%4==1), field_goals=int(pos=="K")*2)


def csv_bytes(rows):
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8")


def nflverse_transport():
    players = [dict(gsis_id=p["gsis"],espn_id=p["espn"],display_name=p["name"],
                    team=p["team"],position=p["position"]) for p in roster() if p["gsis"]]
    stats = list(box_scores())
    games = sorted({(r["game_id"],r["week"],*sorted((r["team"],r["opponent_team"]))) for r in stats})
    plays = []
    for stat in stats:
        for count, field in ((stat["targets"],"pass"),(stat["carries"],"run")):
            for index in range(count):
                plays.append(dict(game_id=stat["game_id"],week=stat["week"],play_id=len(plays)+1,
                    posteam=stat["team"],defteam=stat["opponent_team"], play_type=field,
                    pass_attempt=int(field=="pass"),rush_attempt=int(field=="run"),
                    receiver_player_id=stat["player_id"] if field=="pass" else "",
                    rusher_player_id=stat["player_id"] if field=="run" else "",
                    yardline_100=(9,17,44,63)[index%4]))
    rows = {"schedules.csv":[dict(game_id=g,week=w,season=SEASON,home_team=t,away_team=o) for g,w,t,o in games],
            "players.csv":players, f"roster_{SEASON}.csv":players,
            f"stats_player_week_{SEASON}.csv":stats,
            f"stats_team_week_{SEASON}.csv":[dict(game_id=g,week=w,team=t) for g,w,t,_ in games],
            f"pbp_{SEASON}.csv.gz":plays,
            f"snap_counts_{SEASON}.csv":[dict(game_id=r["game_id"],pfr_player_id=f"fictional-{r['player_id']}",offense_snaps=27) for r in stats]}
    by_url = {url:csv_bytes(rows[name]) for name,url in routes(SEASON).items()}
    for name,url in routes(SEASON).items():
        if name.endswith(".gz"):
            by_url[url] = gzip.compress(by_url[url],mtime=0)
    return lambda url: (by_url[url],PREKICK)


def espn_document(team):
    members=[dict(id=p["espn"], displayName=p["name"], position={"abbreviation":p["position"]},
                  status={"name":"Injured Reserve" if p["name"]==RESERVE else "Active"}) for p in roster()
             if p["team"]==team and p["position"] in {"QB","RB","WR","TE"}]
    return json.dumps(dict(status="success",season={"year":SEASON},team={"abbreviation":team},
                           athletes=[{"items":members}])).encode()


def depth_document(team):
    lineup={}
    for pos in ("QB","RB","WR","TE"):
        lineup[pos]={"position":{"abbreviation":pos},"athletes":[
            {"id":p["espn"],"displayName":p["name"]} for p in roster()
            if p["team"]==team and p["position"]==pos]}
    return json.dumps(dict(status="success",season={"year":SEASON},team={"abbreviation":team},
        depthchart=[{"name":"Fictional offensive formation","positions":lineup}])).encode()


def injury_document(phase):
    saturday=phase=="saturday"
    headers = "".join(f"<th>{v}</th>" for v in ("Player","Position","Injuries","Practice Status","Game Status"))
    def table(rows):
        body="".join("<tr>"+"".join(f"<td>{escape(v)}</td>" for v in row)+"</tr>" for row in rows)
        return f"<table><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table>"
    def game(away,home,left,right):
        teams="".join(f'<span class="nfl-c-matchup-strip__team-abbreviation">{t}</span>' for t in (away,home))
        return f'<section class="nfl-o-injury-report__unit" data-final-report="{"true" if saturday else "false"}">{teams}{table(left)}{table(right)}</section>'
    full="Full Participation in Practice"
    limited="Limited Participation in Practice"
    no="Did Not Participate In Practice"
    return (f"<title>Injuries Week {WEEK} | {SEASON} Season</title><h2>Sunday, October 4</h2>"+
        game("DEN","KC",[(FEATURED[0],"RB","Ankle",full if saturday else no,"")],
             [(FEATURED[2],"WR","Shoulder",limited if saturday else no,"Questionable" if saturday else "")])+
        game("LV","LAC",[(FEATURED[3],"TE","Knee",no,"Out" if saturday else "")],
            [(RESERVE,"WR","Foot",no,"Out"),(ONGOING,"WR","Hamstring",no,"Doubtful" if saturday else "")])).encode()


def practice_history(phase):
    """Handwritten official team table structure, with non-resolving hosts."""
    saturday=phase=="saturday"
    url="https://den.fixture.invalid/team/injury-report/"
    config={team:{"official_site":f"https://{team.lower()}.fixture.invalid/",
                  "depth":f"https://fixture.invalid/{faux}/depth/chart"}
            for team,faux in (("DEN","Denver"),("KC","Kansas City"))}
    days=["Wed","Thu","Fri"] if saturday else ["Wed"]
    columns="".join(f"<th>{v}</th>" for v in ("Player","Position","Injury",*days,"Game Status"))
    def table(code,name,values):
        row="".join(f"<td>{escape(v)}</td>" for v in values)
        return (f'<div class="nfl-o-injury-report__container"><span class="nfl-o-injury-report__club-name">{name}</span>'
                f'<span class="nfl-o-injury-report__club-logo" data-placeholder="/clubs/logos/{code}"></span>'
                f'<table><thead>{columns}</thead><tbody><tr>{row}</tr></tbody></table></div>')
    game=json.dumps([dict(Title="Denver at Kansas City",NflSeason=SEASON,Week=WEEK,StartTime=KICKOFF,GameId="demo-den-kc")])
    body=(f'<link rel="canonical" href="{url}"><script>var nationalGames={game};</script>'+
          table("DEN","Denver",(FEATURED[0],"RB","Ankle",*(["DNP","LP","FP"] if saturday else ["DNP"]),""))+
          table("KC","Kansas City",(FEATURED[2],"WR","Shoulder",*(["DNP","LP","LP"] if saturday else ["DNP"]),
                                   "QUESTIONABLE" if saturday else "")))
    return body.encode(),url,config
