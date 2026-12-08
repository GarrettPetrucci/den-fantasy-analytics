"""Build a local synthetic product release and verify both dashboard pointers."""
import argparse
from html import escape
import json
from pathlib import Path
import shutil

from den_fantasy_website import render_unified as renderer
from den_fantasy_website.unified_dashboard_publication import DashboardPublication, digest, encoded
from weekly_fantasy_charts.fantasy_charts.calculations import summarize
from weekly_fantasy_charts.fantasy_charts.render import render_html, render_svg
from weekly_injury_reports.afc_west_layout import BG, LINE, MUTED, RED, Slide, compact_case

from . import fixtures as f
from .dataflow import capture, consensus, identities, statistical_views, store
from .injuries import injury_view
from .rankings import ranking_view


PROJECT=Path(__file__).resolve().parent.parent
DEFAULT=PROJECT/"build"/"product-demo"
CHARTS=("QB","RB","WR","TE","FLEX")


def committed_view(publisher, source, view):
    receipt=renderer.save_snapshot(source,view)
    path=Path(receipt["path"])
    admission={"generation":view["generation_id"],"sha256":receipt["file_sha256"]}
    def validate_view(expected, ref):
        if ref!=admission or expected!=view["view"]:
            raise ValueError("Unexpected synthetic snapshot admission")
        renderer.load_snapshot(path,expected,ref["sha256"])
        return path,ref["sha256"]
    prior=publisher.read_current()["pointer_sha256"]
    request={"schema_version":1,"operation":"3001" if view["view"]=="rankings" else "3004",
        "expected_pointer_sha256":prior,"approval":{"reference":"synthetic-offline-demo"},
        "inputs":{view["view"]:admission}}
    def compose(rankings, injuries, rank_hash, injury_hash, *, published=False):
        return renderer.compose(rankings,injuries,rank_hash,injury_hash,published=False)
    return publisher.promote(request,digest(encoded(request)),lambda:None,validate_view,compose)


def visuals(folder, injuries):
    phases=injuries["payload"]["snapshots"]
    titles={"wednesday":"Wednesday · Practice report","saturday":"Saturday · Game designations"}
    for phase,view in phases.items():
        slide=Slide("afc-west-"+phase)
        slide.draw.rectangle((0,0,1920,13),fill=RED)
        slide.text("label","DEN FANTASY / AFC WEST",(76,52,1780,128),54,bold=True)
        slide.text("phase",titles[phase],(76,133,1780,195),35,color=MUTED)
        by_team={r["player"]["team"]:r for r in view["players"]}
        for i,team in enumerate(f.TEAMS):
            left=76+(i%2)*902
            top=235+(i//2)*361
            slide.panel((left,top,left+858,top+324),border=LINE)
            slide.text("team-"+team,f.TEAM_NAMES[team].upper(),(left+25,top+17,left+827,top+66),34,bold=True)
            row=by_team.get(team)
            if row:
                subtitle=f"{row['player']['name']} · {row['injury']} · {row['display_status']}"
                note=row["saved_takeaway"]["text"]
            else:
                subtitle="No fictional case in this phase"
                note="The fixture leaves this club's card empty."
            slide.text("status-"+team,subtitle,(left+25,top+77,left+824,top+136),30,minimum=23)
            slide.text("analysis-"+team,note,(left+25,top+156,left+824,top+302),27,minimum=24,color=MUTED)
        slide.text("synthetic","SYNTHETIC DEMO · FICTIONAL CASES AND STATISTICS",(76,991,1700,1045),25,color=MUTED)
        slide.image.convert("RGB").save(folder/f"afc-west-{phase}.png")
        compact = Slide(f"afc-west-{phase}-compact")
        compact.draw.rectangle((0,0,1920,13),fill=RED)
        compact.text("label","DEN FANTASY / AFC WEST",(72,43,1848,121),54,bold=True)
        compact.text("title",titles[phase],(72,142,1848,204),48,bold=True)
        rows = [view["players"][0], *(row for row in view["players"][1:] if row["player"]["team"] in f.TEAMS)][:2]
        first = 230 + (782 - (250 * len(rows) + 16 * (len(rows)-1))) // 2
        for index, row in enumerate(rows):
            compact_case(compact, row, first + index * 266, index,
                         returning=phase=="saturday" and bool(row["beneficiaries"]))
        compact.text("scope","SYNTHETIC REPLAY · FICTIONAL REPORT AND ANALYSIS",(72,1022,1848,1053),18,color=MUTED)
        compact.image.convert("RGB").save(folder/f"afc-west-{phase}-compact.png")
    static_gallery(folder)


def static_gallery(folder):
    content="".join(
        f'<figure><img src="afc-west-{phase}{suffix}.png" alt="Synthetic AFC West {label.lower()} for {phase.title()}">'
        f'<figcaption>{phase.title()} {label.lower()}</figcaption></figure>'
        for suffix,label in (("-compact","compact case slide"),("","division summary"))
        for phase in ("wednesday","saturday")
    )
    (folder/"afc-west.html").write_text("""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Den Fantasy · AFC West</title>
<style>body{font:16px system-ui;background:#111318;color:white;margin:2rem auto;padding:0 1rem;max-width:1100px}a{color:#a3e1ce}img{width:100%;height:auto}figure{margin:1.5rem 0}</style>
<a href="den_fantasy.html">Return to Rankings | Injuries</a><h1>AFC West visuals</h1>
<p>Fictional reporting phases. The compact slides preserve the original case-card regions with authored evidence and neutral portrait slots.</p>"""+content+"</html>",encoding="utf-8")


def charts(folder, actuals, consensus_rows):
    fixture={(p["name"],p["position"],p["team"]):p for p in f.roster()}
    appearances=[]
    for ranked in consensus_rows:
        if ranked["Position"] not in CHARTS[:4]:
            continue
        p=fixture[ranked["Player Name"],ranked["Position"],ranked["Team"]]
        for game in actuals.get(p["entity"],[]):
            appearances.append({"player_id":p["entity"],"name":p["name"],"team":p["team"],
                  "position":p["position"],"week":game["week"],
                  "projected":ranked["Average Projected PPR Points"],"actual":game["ppr"]})
    folder.mkdir(exist_ok=True)
    for name in ("chart.css","chart.js"):
        shutil.copyfile(PROJECT/"weekly_fantasy_charts/fantasy_charts/web"/name,folder/name)
    metadata={"season":f.SEASON,"positions":CHARTS,"available_weeks":f.OBSERVED,
              "requested_week":3,"availability_note":"Synthetic retrospective display using the Week 4 fixture projection as a reference baseline for earlier scores. This is a comparison demonstration."}
    for position in CHARTS:
        chart=summarize(appearances,position,limit=10,historical_actuals_only=True)
        svg=render_svg(chart,f.SEASON,3,f.OBSERVED)
        rendered=render_html(chart,svg,metadata).replace('href="render_manifest.json"','href="../data/fixture-run.json"')
        (folder/f"{position.lower()}.html").write_text(rendered,encoding="utf-8")
        store(folder/f"{position.lower()}.json",chart)
    links=" · ".join(f'<a href="{p.lower()}.html">{escape(p)}</a>' for p in CHARTS)
    (folder/"index.html").write_text('<!doctype html><html lang="en"><meta charset="utf-8"><title>Den Fantasy · Charts</title>'
        '<link rel="stylesheet" href="chart.css"><main><h1>Performance charts</h1>'
        '<p><a href="../den_fantasy.html">Return to Rankings | Injuries</a></p>'
        '<p>Synthetic reporting-week baseline against three completed fictional weeks.</p><nav>'+links+'</nav></main></html>',
        encoding="utf-8")


def assemble(output, rows, actuals, usage, defense, *, source_files):
    owner=output/"data"
    projections={x["Player Name"]:x["Average Projected PPR Points"] for x in rows}
    rankings=ranking_view(rows,actuals,usage,defense,profile_sha256=digest((owner/"profiles.csv").read_bytes()))
    wed=injury_view(owner,actuals,projections,("wednesday",))
    both=injury_view(owner,actuals,projections,("wednesday","saturday"))
    views=DashboardPublication(owner/"publications",output/"den_fantasy.html")
    previous=views.read_current()["receipt"]
    if previous is None:
        previous=committed_view(views,owner/"input-snapshots",rankings)["receipt"]
    rank_ref=previous["views"]["rankings"]
    if rank_ref["generation_id"]!=rankings["generation_id"]:
        raise ValueError("This demo directory has different Rankings inputs. Select a fresh output.")
    injury_ref=previous["views"]["injuries"]
    if injury_ref is None:
        injury_ref=committed_view(views,owner/"input-snapshots",wed)["receipt"]["views"]["injuries"]
    if injury_ref["generation_id"]==wed["generation_id"]:
        committed_view(views,owner/"input-snapshots",both)
    final=views.read_current()
    pair=final["receipt"]["views"]
    if pair["rankings"]!=rank_ref or pair["injuries"]["generation_id"]!=both["generation_id"]:
        raise ValueError("This demo directory contains a different release. Select a fresh output.")
    visuals(output,both)
    charts(output/"charts",actuals,rows)
    store(owner/"fixture-run.json",{"synthetic":True,"source_files":source_files,
          "ranked_entries":len(rows),"usage_rows":len(usage),"defense_groups":len(defense["summary"]),
          "phases":list(both["payload"]["snapshots"]),"readback":final})
    return output/"den_fantasy.html"


def build(folder=DEFAULT):
    output=Path(folder).resolve()
    output.mkdir(parents=True,exist_ok=True)
    owner=output/"data"
    archive=capture(owner)
    identity=identities(owner,archive)
    rows=consensus(owner,identity)
    actuals,usage,defense=statistical_views(owner,archive,identity)
    return assemble(output,rows,actuals,usage,defense,source_files=len(archive.manifest["files"]))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=DEFAULT)
    print(build(parser.parse_args().output))
