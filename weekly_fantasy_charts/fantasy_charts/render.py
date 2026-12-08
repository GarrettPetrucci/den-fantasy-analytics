"""The weekly chart SVG and interactive HTML, configured for synthetic data."""
import html
from collections import Counter

from .layout import Canvas, canvas_for, place, text_width
from .scales import signed_value, ticks, tick_step
from .view import prepare_scene
from .precision import dumps

WIDTH, HEIGHT = 1800, 1200
LEFT, TOP, RIGHT, BOTTOM = 150, 210, 1720, 1000
AXIS_LABEL_PADDING = 8


def esc(value):
    return html.escape(str(value), quote=True)


def intersects(a, b, gap=2):
    return a[0] < b[0]+b[2]+gap and a[0]+a[2]+gap > b[0] and a[1] < b[1]+b[3]+gap and a[1]+a[3]+gap > b[1]


def player_labels(players):
    def surname(name):
        parts = name.split()
        if parts[-1].strip('.').lower() in {'jr', 'sr', 'ii', 'iii', 'iv', 'v'}:
            parts.pop()
        return ' '.join(parts[-2:]) if len(parts) > 1 and parts[-2] == 'St.' else parts[-1]
    names = [surname(p['name']) for p in players]
    counts = Counter(names)
    labels = [p['name'][0] + '. ' + s if counts[s] > 1 else s for p, s in zip(players, names)]
    duplicate = Counter(labels)
    return [p['name'] if duplicate[label] > 1 else label for p, label in zip(players, labels)]


# Compatibility helper for callers of the original layout API.
def place_labels(points, labels, cutoff_x, zero_y=(TOP+BOTTOM)/2):
    return place(points, labels, cutoff_x, zero_y, Canvas())


def period_label(weeks):
    if weeks == list(range(1, max(weeks)+1)):
        return f'Weeks 1–{max(weeks)}'
    return 'Weeks ' + ', '.join(map(str, weeks))


def integer_ticks(lower, upper, pixels=RIGHT-LEFT):
    return ticks(lower, upper, tick_step(lower, upper, pixels))


def minor_ticks(lower, upper, pixels):
    if pixels/(upper-lower) < 18:
        return []
    major = integer_ticks(lower, upper, pixels)
    return [value for value in ticks(lower, upper, 1) if value not in major]


def path_data(points):
    return 'M'+' L'.join(f'{x:.3f},{y:.3f}' for x,y in points) if points else ''


def plot_markup(scene, players, names, *, historical_actuals_only=False, reference="projection"):
    c=scene['canvas']; left,top,right,bottom=c.left,c.top,c.right,c.bottom
    xmin,xmax,ymin,ymax=(scene[k] for k in ('xmin','xmax','ymin','ymax'))
    cutoff,zero=scene['cutoff'],scene['zero']
    sx=lambda x:left+(x-xmin)/(xmax-xmin)*(right-left)
    sy=lambda y:bottom-(y-ymin)/(ymax-ymin)*(bottom-top)
    parts=[]
    for ident,x,y,w,h,color in (
        ('q2-fill',left,top,cutoff-left,zero-top,'#fbf4e4'),
        ('q1-fill',cutoff,top,right-cutoff,zero-top,'#edf5e8'),
        ('q3-fill',left,zero,cutoff-left,bottom-zero,'#f4eded'),
        ('q4-fill',cutoff,zero,right-cutoff,bottom-zero,'#ecf1f5')):
        parts.append(f'<rect id="{ident}" x="{x:.3f}" y="{y:.3f}" width="{w:.3f}" height="{h:.3f}" fill="{color}"/>')
    xstep=tick_step(xmin,xmax,right-left,preferred=1,minimum_pixels=52)
    ystep=tick_step(ymin,ymax,bottom-top)
    for value in ticks(xmin,xmax,1 if (right-left)/(xmax-xmin)>=18 else xstep):
        major=value%2==0
        parts.append(f'<path class="{"major-grid" if major else "minor-grid"}" d="M{sx(value):.3f} {top}V{bottom}" stroke="{"#d9ded7" if major else "#e6e8e2"}" stroke-width="{1 if major else .65}"/>')
    for value in ticks(xmin,xmax,xstep):
        parts.append(f'<text class="axis-tick x-tick" x="{sx(value):.3f}" y="{bottom+30}" text-anchor="middle" font-size="18">{value}</text>')
    for value in ticks(ymin,ymax,1 if (bottom-top)/(ymax-ymin)>=18 else ystep):
        major=value%ystep==0
        parts.append(f'<path class="{"major-grid" if major else "minor-grid"}" d="M{left} {sy(value):.3f}H{right}" stroke="{"#d9ded7" if major else "#e6e8e2"}" stroke-width="{1 if major else .65}"/>')
    for value in ticks(ymin,ymax,ystep):
        label='0' if value==0 else f'{value:+d}'
        parts.append(f'<text class="axis-tick y-tick" x="{left-20}" y="{sy(value)+6:.3f}" text-anchor="end" font-size="18">{label}</text>')
    parts.extend([
        f'<path id="zero-line" d="M{left} {zero:.3f}H{right}" stroke="#617264" stroke-width="2.5"/>',
        f'<path id="median-line" d="M{cutoff:.3f} {top}V{bottom}" stroke="#617264" stroke-width="2.5" stroke-dasharray="9 7"/>'])
    headings = (('Q2 · LOW BASELINE','Q1 · HIGH BASELINE','Q3 · LOW BASELINE','Q4 · HIGH BASELINE')
                if historical_actuals_only else ('Q2 · SELL HIGH','Q1 · HOLD','Q3 · AVOID','Q4 · BUY LOW'))
    above, below = ('ABOVE PROJECTION','BELOW PROJECTION') if historical_actuals_only else ('ABOVE EXPECTED','BELOW EXPECTED')
    if reference == "historical":
        above, below = "ABOVE REFERENCE", "BELOW REFERENCE"
    for title,subtitle,x,y,color in (
        (headings[0],above,left+18,top+29,'#8c641a'),
        (headings[1],above,cutoff+18,top+29,'#32602a'),
        (headings[2],below,left+18,bottom-40,'#85534d'),
        (headings[3],below,cutoff+18,bottom-40,'#355b75')):
        parts.append(f'<text class="quadrant-heading" x="{x:.3f}" y="{y}" fill="{color}" font-weight="750" font-size="24">{title}</text><text x="{x:.3f}" y="{y+23}" fill="{color}" font-size="14">{subtitle}</text>')
    parts.append(f'<rect id="median-badge" x="{cutoff-111:.3f}" y="{bottom+44}" width="222" height="30" rx="10" fill="#244a36"/><text id="median-label" x="{cutoff:.3f}" y="{bottom+65}" fill="white" text-anchor="middle" font-weight="700" font-size="16">Median: {scene["median"]:.2f} PPR/G</text>')
    parts.append('<g class="connectors" pointer-events="none" fill="none" stroke="#5d7067" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">')
    for p,route,target in zip(players,scene['paths'],scene['attachments']):
        tx,ty,tw,th=target
        edge=('left' if abs(route[-1][0]-tx)<.01 else 'right' if abs(route[-1][0]-tx-tw)<.01 else 'top' if abs(route[-1][1]-ty)<.01 else 'bottom') if route else 'omitted'
        parts.append(f'<path class="player-mark connector" data-id="{esc(p["player_id"])}" data-attachment="{edge}" data-omitted="{str(not route).lower()}" d="{path_data(route)}"/>')
    parts.append('</g><g class="coordinates" pointer-events="none">')
    for p,(x,y),direction in zip(players,scene['points'],scene['directions']):
        parts.append(f'<g class="player-mark marker" data-id="{esc(p["player_id"])}" data-outlier="{direction}"><circle class="coordinate" cx="{x:.3f}" cy="{y:.3f}" r="4.8" fill="{"#f6f6f0" if direction else "#123d64"}" stroke="{"#123d64" if direction else "#f6f6f0"}" stroke-width="{1.8 if direction else 1.3}"/>')
        if direction:
            tip=y-13*direction
            parts.append(f'<path class="outlier-arrow" d="M{x-4:.3f} {tip+4*direction:.3f}L{x:.3f} {tip:.3f}L{x+4:.3f} {tip+4*direction:.3f} M{x:.3f} {tip:.3f}V{y-5*direction:.3f}" fill="none" stroke="#123d64" stroke-width="1.8"/>')
        parts.append('</g>')
    parts.append('</g>')
    for p,name,(x,y),box in zip(players,names,scene['points'],scene['boxes']):
        bx,by,bw,bh=box
        value=signed_value(p['difference'])
        color='#56645b' if value=='0.0' else '#47724d' if p['difference']>0 else '#98605b'
        reference_label = "Prior-game reference" if reference == "historical" else "Projected"
        difference_label = "Over reference" if reference == "historical" else "Over projection"
        detail=f'{p["name"]} · {p["team"]} · {p["position"]} | {reference_label} {p["projected"]:.2f} | Actual {p["actual"]:.2f} | {difference_label} {p["difference"]:+.2f} | {p["matched_games"]} matched games'
        parts.extend([
            f'<g class="player" pointer-events="bounding-box" data-id="{esc(p["player_id"])}" tabindex="0" role="button" aria-label="{esc(detail)}" data-box="{bx:.3f},{by:.3f},{bw},{bh}" data-coordinate="{x:.3f},{y:.3f}">',
            f'<title>{esc(detail)}</title><rect x="{bx:.3f}" y="{by+3:.3f}" width="23" height="21" rx="4" fill="#244a36"/><text x="{bx+11.5:.3f}" y="{by+16.5:.3f}" font-size="8" font-weight="700" fill="#fff" text-anchor="middle">{esc(p["team"])}</text>',
            f'<text class="player-name" x="{bx+28:.3f}" y="{by+19:.3f}" font-size="18" font-weight="600" paint-order="stroke fill" stroke="#f6f6f0" stroke-width="1.4" stroke-opacity="0.9" stroke-linejoin="round">{esc(name)} <tspan class="player-value" fill="{color}">{value}</tspan></text></g>'])
    return '\n'.join(parts)


def render_svg(chart, season, requested_week, weeks, scene=None):
    names=player_labels(chart['players'])
    scene=scene or prepare_scene(chart['players'],names,chart['position'])
    c=scene['canvas']; bottom=c.bottom
    missing=[w for w in range(1,requested_week+1) if w not in weeks]
    availability=f'Requested through Week {requested_week} · unavailable actual weeks: '+', '.join(map(str,missing)) if missing else 'SYNTHETIC DATA'
    historical = chart.get('historical_actuals_only', False)
    reference = chart.get("reference", "projection")
    observed = reference == "historical"
    x_title = "Prior-game reference PPR/G" if observed else "Projected PPR/G"
    y_title = "PPR Over Reference/G" if observed else "PPR Over Projection/G"
    if historical:
        availability = f'SYNTHETIC DATA · WEEKS 1–{requested_week}'
    attributes=' '.join(f'data-{key}="{scene[key]}"' for key in ('xmin','xmax','ymin','ymax','cutoff','zero'))
    priority = chart.get('selection_policy') == 'starter_priority'
    selection = f"{chart['position']}1 priority · {len(chart['players'])} players" if priority else f"Top {len(chart['players'])} by projected PPR/G"
    depth_note = f'<text x="{c.width-60}" y="86" text-anchor="end" font-size="14" fill="#56645b">Depth W{chart["depth_report_week"]} · as of {esc(chart["selection_as_of"])}</text>' if priority else ''
    if historical:
        depth_note = f'<text x="{c.width-60}" y="86" text-anchor="end" font-size="14" fill="#56645b">Fictional athletes and teams</text>'
    if observed:
        availability = 'REAL NFL DATA · PERIOD-CORRECT REFERENCE'
        selection = f"Top {len(chart['players'])} by mean reference"
        depth_note = ''
    headline = "PRIOR-GAME REFERENCE vs. PERFORMANCE" if observed else "PROJECTED PPR vs. PERFORMANCE"
    footer = ("Each reference uses two to four earlier appearances for the same player."
              if observed else "Projections and game statistics are fictional. Actuals are computed from the bundled scoring rules.")
    edition = str(season) if observed else f"{season} demo"
    relative_to = "reference" if observed else "projection"
    return '\n'.join([
        f'<svg xmlns="http://www.w3.org/2000/svg" class="chart" viewBox="0 0 {c.width} {c.height}" width="{c.width}" height="{c.height}" role="img" aria-labelledby="chart-title chart-description" {attributes} data-left="{c.left}" data-right="{c.right}" data-top="{c.top}" data-bottom="{bottom}">',
        f'<title id="chart-title">{x_title} vs. {y_title}</title>',
        f'<desc id="chart-description">{chart["position"]}; {season}; {esc(period_label(weeks))}; {len(chart["players"])} players. Signed labels show true values; outlined arrow markers indicate vertical display clipping.</desc>',
        f'<rect width="{c.width}" height="{c.height}" fill="#f6f6f0"/><rect width="{c.width}" height="10" fill="#244a36"/>',
        '<rect x="48" y="34" width="58" height="58" rx="12" fill="#244a36"/><text x="77" y="71" text-anchor="middle" fill="#fff" font-family="Segoe UI,Arial,sans-serif" font-size="22" font-weight="800">DF</text>',
        '<g font-family="Segoe UI,Arial,sans-serif" fill="#192b21">',
        '<text x="120" y="62" fill="#244a36" font-weight="800" font-size="24">DEN FANTASY</text>',
        '<text x="120" y="86" fill="#647367" font-size="13" letter-spacing="2">WEEKLY FANTASY CHARTS</text>',
        f'<text x="48" y="140" font-size="40" font-weight="800">{headline}</text>',
        f'<text id="chart-subtitle" x="50" y="176" font-size="22" fill="#56645b">{edition} · {esc(period_label(weeks))} · {chart["position"]} · {selection}</text>',
        f'<text x="{c.width-60}" y="64" text-anchor="end" font-size="16" fill="#56645b">{esc(availability)}</text>',
        depth_note,
        '<g id="plot-content">',plot_markup(scene,chart['players'],names,historical_actuals_only=historical,reference=reference),'</g>',
        f'<text x="{(c.left+c.right)/2}" y="{bottom+98}" text-anchor="middle" font-size="24" font-weight="700">{x_title}</text>',
        f'<text transform="translate(52 {(c.top+bottom)/2}) rotate(-90)" text-anchor="middle" font-size="23" font-weight="700">{y_title}</text>',
        f'<text id="outlier-legend" x="50" y="{bottom+130}" font-size="16" fill="#56645b">Outlined ↑ / ↓ marker: actual value exceeds the visible Y scale. Signed player labels always show actual over-{relative_to}/G.</text>',
        f'<path d="M48 {bottom+145}H{c.width-50}" stroke="#ccd4c9"/>',
        f'<text x="50" y="{bottom+168}" font-size="16" fill="#56645b">{footer}</text>',
        f'<text x="50" y="{bottom+190}" font-size="15" fill="#56645b">Actual PPR/G − {"reference" if observed else "projected"} PPR/G · both averages use the same matched appearances</text>',
        '</g></svg>'])

def render_html(chart, svg, metadata, default_scene=None):
    names = player_labels(chart['players'])
    reference = chart.get("reference", "projection")
    observed = reference == "historical"
    methodology = ("Scores use the attributed nflverse weekly box scores and DEN scrimmage PPR rules. "
                   "The independent reference is the mean of two to four earlier qualifying appearances for the player. "
                   "Actual and reference averages use the same matched games."
                   if observed else "Scores use the project's full-PPR ledger, including receptions, yardage and touchdowns. "
                   "Each player average uses the same matched appearances for projection and actual points. "
                   "The synthetic fixtures include zero and negative scores.")
    comparison = "a prior-game reference" if observed else "a fictional projection"
    receipt_link = '<a href="../sources.html">Data attribution and source hashes</a>' if observed else '<a href="render_manifest.json">Publication manifest</a>'
    home = "../charts.html" if observed else "index.html"
    column = "Reference/G" if observed else "Projected/G"
    views = {}
    for count in range(1, len(chart['players'])+1):
        scene = default_scene if count == len(chart['players']) and default_scene is not None else prepare_scene(chart['players'][:count], names[:count], chart['position'])
        views[count] = dict(markup=plot_markup(scene, chart['players'][:count], names[:count],
                            historical_actuals_only=chart.get('historical_actuals_only', False), reference=reference),
                            **{k:scene[k] for k in ('xmin','xmax','ymin','ymax','median','cutoff','zero','metrics')})
    data = dict(chart=chart, metadata=metadata, views=views)
    encoded = dumps(data, ensure_ascii=True).replace('<', '\\u003c')
    nav = ' '.join(f'<a href="{pos.lower()}.html" {"aria-current=page" if pos == chart["position"] else ""}>{pos}</a>' for pos in metadata['positions'])
    rows = ''.join(f'<tr data-id="{esc(p["player_id"])}"><td>{esc(p["name"])}</td><td>{p["team"]}</td><td>{p["position"]}</td><td>{p["projected"]:.2f}</td><td>{p["actual"]:.2f}</td><td>{p["difference"]:+.2f}</td><td>{p["matched_games"]}</td><td>{", ".join(map(str,p["matched_weeks"]))}</td><td class="quadrant-cell">{esc(p["quadrant"])}</td></tr>' for p in chart['players'])
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Den Fantasy · {chart['position']} · {metadata['season']} {esc(period_label(metadata['available_weeks']))}</title><link rel="stylesheet" href="chart.css"></head>
<body><main><header><a class="brand" href="{home}">DEN FANTASY <span>WEEKLY CHARTS</span></a><nav aria-label="Position">{nav}</nav></header>
<div class="notice">{esc(metadata['availability_note'])}</div>
<div class="tools"><label>Players <input id="player-count" type="number" min="1" max="{chart['count']}" value="{chart['count']}"></label><span id="count-status" role="status">Showing {chart['count']} of {chart['count']}</span><label>Zoom <input id="zoom" type="range" min="1" max="3" step="0.25" value="1"></label><button id="reset">Reset view</button><label>Find a player <input id="search" type="search" placeholder="Name or team"></label><span id="matches" role="status"></span></div>
<p class="hint">Hover or focus a player for stats. Click to keep details open. Zoom and scroll to inspect clusters. Every label stays visible.</p>
<div class="viewport" tabindex="0" aria-label="Scrollable chart">{svg}</div>
<aside id="details" aria-live="polite">Select a player to inspect matched weeks and weekly scores.</aside><div id="tooltip" role="tooltip" hidden></div>
<details><summary>Methodology and data coverage</summary><p>{methodology}</p><p id="median-method">Median cutoff belongs to the currently displayed players: {chart['median']:.4f} PPR/G.</p><p>The axes and connectors adapt to the selected player count. Outlined markers indicate values beyond the visible Y range. Quadrants describe performance relative to {comparison}.</p><p><a href="{chart['position'].lower()}.json">Calculated data and matched weeks</a> ? {receipt_link}</p></details>
<details><summary>All displayed players and matched games</summary><div class="table-wrap"><table><thead><tr><th>Player</th><th>Team</th><th>Pos</th><th>{column}</th><th>Actual/G</th><th>Over/G</th><th>Games</th><th>Weeks</th><th>Quadrant</th></tr></thead><tbody>{rows}</tbody></table></div></details>
<footer>DEN FANTASY · {metadata['season']} · {esc(period_label(metadata['available_weeks']))} · {esc(chart['position'])}</footer></main>
<script id="chart-data" type="application/json">{encoded}</script><script src="chart.js"></script></body></html>'''
