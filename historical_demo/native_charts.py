"""Render independent matched-game references with the original chart engine."""
from pathlib import Path

from weekly_fantasy_charts.fantasy_charts.calculations import DISPLAY_LIMITS, summarize
from weekly_fantasy_charts.fantasy_charts.precision import dumps
from weekly_fantasy_charts.fantasy_charts.render import render_html, render_svg


WEB = Path(__file__).resolve().parents[1] / "weekly_fantasy_charts" / "fantasy_charts" / "web"


def package(destination, data, write_index):
    destination.mkdir()
    weeks = list(range(data["week"] - 4, data["week"]))
    metadata = {
        "season": data["season"], "available_weeks": weeks, "positions": tuple(DISPLAY_LIMITS),
        "reference": "historical",
        "availability_note": "Real NFL data · matched Weeks 5–8. Each reference is the mean of two to four prior "
                             "qualifying appearances. nflverse data adapted under CC BY 4.0.",
    }
    for pos in DISPLAY_LIMITS:
        chart = summarize(data["chart_matches"], pos, historical_actuals_only=True)
        chart["reference"] = "historical"
        chart["players"] = [
            {**player, "quadrant": player["quadrant"].replace("PROJECTION", "REFERENCE")}
            for player in chart["players"]
        ]
        svg = render_svg(chart, data["season"], data["last_completed"], weeks)
        html = render_html(chart, svg, metadata)
        (destination / f"{pos.lower()}.html").write_text(html, encoding="utf-8", newline="\n")
        (destination / f"{pos.lower()}.json").write_text(
            dumps(chart, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    for asset in ("chart.js", "chart.css"):
        (destination / asset).write_bytes((WEB / asset).read_bytes())
    write_index(destination / "index.html")
