"""Build the stat-only historical viewer and link it from the existing Pages site."""
import argparse
from datetime import datetime
from html import escape
import json
from pathlib import Path

from .data import CC_BY, NFL_ARCHIVE, PHASES, export

HERE = Path(__file__).resolve().parent
DATA = HERE / "week09.json"
AFC = {"DEN": "Denver", "KC": "Kansas City", "LAC": "Los Angeles Chargers", "LV": "Las Vegas"}
TITLE = "2026 · Reporting Week 9"
RIGHTS = ("nflverse data, adapted by DEN Fantasy under CC BY 4.0. "
          "Player and team weekly statistics by nflverse/nflfastR; schedules maintained by Lee Sharpe.")
PORTFOLIO = (
    ("Real Historical NFL Rankings", "historical/index.html"),
    ("Complete Interactive Rankings and Injuries Demo", "index.html"),
    ("Weekly Performance Charts", "historical/charts.html"),
    ("Apache Airflow and PostgreSQL", "engineering/index.html#airflow"),
    ("Complete Engineering Walkthrough", "engineering/index.html"),
)


def safe_json(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")


def nav():
    targets = [(label, href.removeprefix("historical/") if href.startswith("historical/") else "../"+href)
               for label,href in PORTFOLIO]
    return "".join(f'<a href="{href}">{label}</a>' for label,href in targets)


def page(kind, title, content, payload=None):
    scripts = (f'<script id="football" type="application/json">{safe_json(payload or {})}</script>'
               '<script defer src="view.js"></script>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} | DEN Fantasy</title><link rel="stylesheet" href="style.css">{scripts}</head>
<body data-page="{kind}">
<header><div class="brand"><span aria-hidden="true">DF</span> DEN FANTASY / HISTORICAL REPLAY</div>
<nav class="nav" aria-label="Portfolio navigation">{nav()}</nav>
<p class="strip">{TITLE} · Historical football data and descriptive analysis</p></header>
<main><h1>{escape(title)}</h1>{content}</main>
<footer>{RIGHTS} <a href="{CC_BY}">CC BY 4.0</a> · <a href="sources.html">Data sources and eligibility</a></footer>
</body></html>"""


def injuries(data):
    buttons, panes = [], []
    schedule = data["next"]
    for index, (label, end) in enumerate(PHASES.items()):
        slug = label.lower()
        focus = datetime.fromisoformat(end)
        elapsed = {tuple(sorted((club,x["opp"]))) for club,x in schedule.items()
                   if datetime.fromisoformat(x["kickoff"]) <= focus}
        count = len(schedule)//2 - len(elapsed)
        buttons.append(f'<button data-phase="{slug}" aria-pressed="{str(index==0).lower()}">{label}</button>')
        date = focus.strftime("%B %d").replace(" 0"," ")
        panes.append(f'<article id="{slug}" class="panel"{" hidden" if index else ""}><h2>{label}, {date}</h2>'
                     f'<p>Reporting-phase reference. {count} scheduled Week 9 games had yet to kick off by the phase boundary, based on the retained schedule.</p>'
                     f'<p><a href="{NFL_ARCHIVE}">Open the official NFL Week 9 injury report</a>. The publisher link is a week-level reference and its current contents may differ from a dated phase capture.</p></article>')
    return (f'<p class="lead">The retained Week 9 review identified separate Wednesday and Saturday captures. This public view explains the phase boundary and links to the publisher.</p>'
            '<p class="note">Archive reference only. For injury classifications, beneficiary and return analysis, and supporting evidence, open the <a href="../index.html">complete synthetic dashboard</a> and select Injuries.</p>'
            f'<div class="tabs" id="phases" aria-label="Injury archive phase">{"".join(buttons)}</div>{"".join(panes)}'
            '<p><a href="afc-west.html">AFC West visuals and archive links</a></p>')


def afc(data):
    panels = []
    for club, name in AFC.items():
        matchup = data["next"].get(club)
        if matchup is None:
            panels.append(f'<article class="panel"><h2>{name}</h2><p>Bye on the retained schedule.</p></article>')
            continue
        leaders = sorted(
            (p for p in data["people"] if p["team"] == club and p["position"] in {"RB","WR","TE"}),
            key=lambda p:(-p["baseline"], p["name"]),
        )[:3]
        rows = "".join(f'<li>{escape(p["name"])} · {p["position"]} · {p["baseline"]:.2f} PPR/G · {len(p["history"])} GP</li>'
                       for p in leaders)
        opponent = matchup["opp"]
        at = "at" if matchup["side"] == "away" else "vs"
        local = datetime.fromisoformat(matchup["kickoff"]).strftime("%a %b %d · %I:%M %p").replace(" 0"," ")
        panels.append(f'<article class="panel"><span class="label">{club}</span><h2>{name} {at} {opponent}</h2>'
                      f'<p>{local} Eastern</p><h3>Observed skill-position scoring · through Week 8</h3><ul>{rows}</ul></article>')
    return ('<p class="lead">Original AFC West team cards pair the retained schedule with eligible completed-game player statistics. '
            'These cards replace restricted injury graphics with historical football context.</p>'
            f'<div class="grid">{"".join(panels)}</div><p><a href="injuries.html">Wednesday and Saturday injury archive references</a></p>')


def sources(data):
    rows = "".join(
        f'<tr><td><a href="{escape(row["url"],quote=True)}">{escape(name)}</a></td>'
        f'<td>{escape(row["retrieved_at"])}</td><td><code>{escape(row["sha256"])}</code></td></tr>'
        for name,row in data["sources"].items()
    )
    return f"""<p class="lead">Four retained nflverse releases supply the historical scope. The build selects a minimal field set, qualifies completed games and identities, and recomputes scores, ranks and aggregated metrics.</p>
<div class="table"><table><thead><tr><th>Source asset</th><th>Retained UTC retrieval</th><th>Input SHA-256</th></tr></thead><tbody>{rows}</tbody></table></div>
<p><a href="week09.json">Download adapted historical dataset</a>. Data adapted under <a href="{CC_BY}">CC BY 4.0</a>. See the <a href="https://github.com/nflverse#licensing">nflverse licensing statement</a>.</p>
<ul><li>Weekly player and team stats supply GSIS, position and qualified game fields. The schedule supplies matchups and the completed boundary. The Week 8 roster supplies team and position only.</li>
<li>Raw NFL, club and outlet injury material, provider projections and averages, roster headshots, team marks, third-party participation files and production artifacts are outside this release.</li>
<li>Player rankings use same-position recorded box-score appearances. A kicker appearance requires a field-goal or extra-point attempt. Scrimmage PPR excludes individual return and recovery scores. DST ranking is withheld because this reduced, approved input set does not prove the entire defense scoring policy.</li></ul>"""


def package(destination):
    destination.mkdir(parents=True, exist_ok=False)
    data = json.loads(DATA.read_bytes())
    board = ('<p class="lead">Rank by the mean over the last four qualifying completed appearances through Week 8. '
             'Smaller samples are marked. These independent historical performance rankings use completed-game scoring only. '
             'The separate synthetic demo shows provider consensus and full Injury Intelligence.</p>'
             '<p><a href="injuries.html">Week 9 injury archive reference</a> · <a href="afc-west.html">AFC West historical visuals</a></p>'
             '<nav class="tabs" id="positions" aria-label="Ranking position"></nav>'
             '<label><input id="rank-bands" type="checkbox" checked> Group into rank tiers</label>'
             '<section id="output" class="layout"></section>')
    graphs = ('<p class="lead">Actual fantasy points over the selected player’s qualifying appearances. '
              'Missing games and byes are skipped. Kicker charts use DEN kicking points.</p>'
              '<nav class="tabs" id="positions" aria-label="Chart position"></nav>'
              '<label>Player <select class="select" id="player-picker"></select></label><div id="output" class="grid"></div>')
    files = {
        "index.html":page("rankings","Real Historical NFL Rankings",board,data),
        "charts.html":page("charts","Weekly performance charts",graphs,data),
        "injuries.html":page("injuries","Historical injury archive",injuries(data)),
        "afc-west.html":page("afc","AFC West injury archive and context",afc(data)),
        "sources.html":page("sources","Historical data and attribution",sources(data)),
    }
    for name, html in files.items():
        (destination / name).write_text(html,encoding="utf-8",newline="\n")
    for name in ("style.css","view.js","week09.json"):
        (destination / name).write_bytes((HERE/name).read_bytes())


def add_to_site(site):
    product = site / "index.html"
    content = product.read_text(encoding="utf-8")
    first = '["Performance charts", "charts/index.html"],'
    last = '["Explore the engineering", "engineering/index.html"],'
    if content.count(first) != 1 or content.count(last) != 1:
        raise ValueError("Expected the existing synthetic dashboard links")
    primary = "\n    ".join(safe_json([label,href]) + "," for label,href in PORTFOLIO)
    content = content.replace(first, primary + '\n    ["Synthetic comparison charts", "charts/index.html"],')
    content = content.replace(last, '')
    package(site/"historical")
    product.write_text(content,encoding="utf-8",newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    option = parser.add_mutually_exclusive_group(required=True)
    option.add_argument("--site",type=Path,help="Add the historical demo to an existing local Pages build")
    option.add_argument("--export-from",type=Path,help="Check a retained archive against the committed licensed export")
    args = parser.parse_args()
    if args.export_from:
        result = (safe_json(export(args.export_from))+"\n").encode("utf-8")
        if json.loads(result) != json.loads(DATA.read_bytes()):
            raise ValueError("Retained archive differs from reviewed public data")
        print("Licensed historical export matches retained inputs")
    else:
        add_to_site(args.site)
        print(args.site/"historical/index.html")


if __name__ == "__main__":
    main()
