"""Build the portfolio demo from bundled synthetic inputs."""
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import shutil

from data_pipelines.player_usage.calculations import window_counts
from data_pipelines.shared.metrics import ratio
from weekly_fantasy_charts.fantasy_charts.calculations import summarize
from weekly_fantasy_charts.fantasy_charts.precision import dumps
from weekly_fantasy_charts.fantasy_charts.publication import staged_publication, week_output
from weekly_fantasy_charts.fantasy_charts.render import esc, render_html, render_svg

from . import fixtures

ROOT = Path(__file__).resolve().parents[1]
CHARTS = ROOT / "weekly_fantasy_charts"
POSITIONS = ("WR", "TE")
OUTPUT = week_output(CHARTS / "build" / "demo", fixtures.SEASON, fixtures.WEEKS[-1])
EXPECTED = ("index.html", "wr.html", "te.html", "wr.json", "te.json", "chart.css", "chart.js", "report.css")


def report_html(appearances):
    featured = appearances[0]
    ledger_rows = "".join(
        f"<tr><th scope='row'>{esc(label)}</th><td>{featured['ledger'][key]['count']}</td>"
        f"<td>{featured['ledger'][key]['rate']}</td><td>{Decimal(featured['ledger'][key]['points']):z.1f}</td></tr>"
        for key, label in (
            ("rec_rec", "Receptions"), ("rec_yds", "Receiving yards"),
            ("rec_td", "Receiving touchdowns"), ("fumble_lost", "Fumbles lost"),
        )
    )
    counts, _, _ = window_counts(fixtures.target_plays())
    team_targets = sum(stats["targets"] for stats in counts.values())
    names = {row[0]: row[1] for row in fixtures.PLAYERS}
    usage_rows = "".join(
        f"<tr><th scope='row'>{esc(names[player_id])}</th><td>{stats['targets']}</td>"
        f"<td>{ratio(Decimal(stats['targets']), team_targets):.1%}</td><td>{stats['red_zone_targets']}</td>"
        f"<td>{stats['inside10_targets']}</td></tr>"
        for (_, _, player_id), stats in counts.items()
    )
    return f"""<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Den Fantasy Analytics · Synthetic weekly report</title>
<link rel="stylesheet" href="chart.css"><link rel="stylesheet" href="report.css"></head>
<body><main class="report">
<header><a class="brand" aria-current="page" href="index.html">DEN FANTASY</a>
<nav aria-label="Positions"><a href="wr.html">WR chart</a><a href="te.html">TE chart</a></nav></header>
<section class="report-title"><p>SYNTHETIC DATA · WEEK 1</p><h1>Weekly analytics report</h1>
<p>Trace a fantasy score to its components and targets to their credited receivers.</p></section>
<div class="report-grid">
<section class="report-panel" aria-labelledby="scoring"><h2 id="scoring">Full-PPR scoring ledger</h2>
<p>{esc(featured['name'])} · {featured['position']} · {featured['team']}</p>
<p class="report-number">{featured['actual']:.1f} <span>PPR points</span></p>
<div class="table-wrap"><table><thead><tr><th scope="col">Component</th><th scope="col">Count</th>
<th scope="col">Rate</th><th scope="col">Points</th></tr></thead><tbody>{ledger_rows}</tbody></table></div></section>
<section class="report-panel" aria-labelledby="usage"><h2 id="usage">Team target distribution</h2>
<p>FOX offense vs. OWS defense</p>
<p class="report-number">{team_targets} <span>credited targets</span></p>
<div class="table-wrap"><table><thead><tr><th scope="col">Receiver</th><th scope="col">Targets</th>
<th scope="col">Share</th><th scope="col">Red zone</th><th scope="col">Inside 10</th></tr></thead>
<tbody>{usage_rows}</tbody></table></div></section>
</div>
<footer>DEN FANTASY · <a href="render_manifest.json">View publication manifest</a></footer>
</main></body></html>
"""


def build():
    appearances = list(fixtures.scored_appearances())
    metadata = {
        "season": fixtures.SEASON, "positions": POSITIONS, "available_weeks": fixtures.WEEKS,
        "requested_week": fixtures.WEEKS[-1],
        "availability_note": "Synthetic data. All players, teams, projections and game statistics are fictional.",
    }
    inputs = {"demo/fixtures.py": sha256(Path(fixtures.__file__).read_bytes()).hexdigest()}
    with staged_publication(
        OUTPUT, project="den-fantasy-analytics", season=fixtures.SEASON,
        week=fixtures.WEEKS[-1], expected=EXPECTED, inputs=inputs,
        metadata={"data": "synthetic", "positions": POSITIONS},
    ) as stage:
        (stage / "index.html").write_text(report_html(appearances), encoding="utf-8")
        for position in POSITIONS:
            chart = summarize(appearances, position, historical_actuals_only=True)
            svg = render_svg(chart, fixtures.SEASON, fixtures.WEEKS[-1], fixtures.WEEKS)
            (stage / f"{position.lower()}.html").write_text(render_html(chart, svg, metadata), encoding="utf-8")
            (stage / f"{position.lower()}.json").write_text(dumps(chart) + "\n", encoding="utf-8")
        for name in ("chart.css", "chart.js"):
            shutil.copyfile(CHARTS / "fantasy_charts" / "web" / name, stage / name)
        shutil.copyfile(ROOT / "demo" / "report.css", stage / "report.css")
    return OUTPUT / "current" / "index.html"


if __name__ == "__main__":
    print(build().relative_to(ROOT).as_posix())
