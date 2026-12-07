# Den Fantasy Analytics

Den Fantasy Analytics turns weekly football statistics into traceable fantasy scores, player usage metrics, defensive matchup summaries, and interactive charts. The engineering goal is to make each result explainable from its inputs and to withhold incomplete or conflicting results before they replace a prior publication.

This work-in-progress portfolio snapshot includes analytics and validation modules from the larger Den Fantasy workspace. The offline demo uses 16 fictional athletes across three weeks and computes results from synthetic projections, box-score counts, and play records.

## Demo

**Weekly report.** Inspect the component ledger behind a full-PPR score and see how targets are distributed among receivers. The target-share denominator is the team’s credited targets.

![Synthetic weekly analytics report showing a player scoring ledger and team target distribution](docs/screenshots/weekly-report.png)

**Projection comparison.** Switch between WR and TE, change the player count, search by name or team, and focus or select a point for matched-week details. The plot recomputes its visible median and connector layout for each player count.

![Synthetic wide receiver chart with projected PPR per game on the horizontal axis and points above projection per game on the vertical axis](docs/screenshots/projection-chart.png)

## Run locally

Use Python 3.11 and a web browser. Setup downloads Pillow from PyPI. The demo itself runs offline and requires no credentials or database.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m demo.build
```

On macOS or Linux, the equivalent interpreter commands are `python3.11 -m venv .venv` and `.venv/bin/python` for the last two steps. The verified environment was Windows with Python 3.11.9.

Open the file printed by the build in your browser. The build creates a local versioned package under `weekly_fantasy_charts/build/demo/` with HTML, chart data, and a SHA-256 manifest. The report links to both charts and the current manifest.

## Architecture and workflows

```mermaid
flowchart LR
    A[Synthetic box scores] --> B[Decimal PPR ledger]
    P[Synthetic projections] --> C[Matched player weeks]
    B --> C
    B --> R[Weekly report]
    D[Synthetic plays] --> E[Credited targets and field-position splits]
    E --> R
    C --> F[Position summaries and SVG scenes]
    F --> G[Interactive chart pages and JSON]
    R --> H[Staged local publication]
    G --> H
    H --> I[Versioned package and verified current copy]
```

The public stack is Python 3.11, `Decimal`, Pillow for chart label metrics, vanilla JavaScript, HTML/CSS, SVG, and `unittest`. The working system also uses an interactive Python launcher, Airflow for scheduled execution, PostgreSQL for scheduler metadata, and optional local Ollama for injury-story research. The [architecture notes](docs/ARCHITECTURE.md) cover the working system’s source and publication boundaries.

| Source | What to review |
| --- | --- |
| [Scoring](data_pipelines/weekly_performance/scoring.py) | Exact component ledgers for offense, kicking and defense/special teams. Missing or invalid inputs raise a validation hold. |
| [Player usage](data_pipelines/player_usage/calculations.py) and [defense vs. position](data_pipelines/defense_vs_position/calculations.py) | Credited targets and carries, red-zone and inside-10 splits, game attribution, and defensive window rates calculated from summed numerators and denominators. |
| [Player profiles](player_profiles/identity.py) and [registry](player_profiles/registry.py) | Stable identities, provider namespaces, hash-checked evidence, field-level provenance, and registry reconciliation. |
| [Chart layout](weekly_fantasy_charts/fantasy_charts/layout.py) and [browser interactions](weekly_fantasy_charts/fantasy_charts/web/chart.js) | Deterministic label placement, obstacle-aware connector routing, and keyboard-accessible player details. |
| [Chart publication](weekly_fantasy_charts/fantasy_charts/publication.py) | Staging, writer exclusion, a file-hash manifest, versioned output, and restoration after handled swap failures. |

## Testing and validation

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s player_profiles/tests -q
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -q
```

The snapshot passed **145 tests** with synthetic inputs. They cover identity contracts, archive verification, registry and export behavior, scoring validation, game matching, target credit, defensive aggregation, manifest integrity, and publication rollback. Browser checks covered both chart positions, search, player count, keyboard details, zoom and reset, and narrow-screen scrolling.

## Development status

| Status | Scope |
| --- | --- |
| **Implemented and verified in this snapshot** | Offline weekly report and WR/TE charts, component scoring, selected usage calculations, synthetic defensive aggregation, identity and archive contracts, and local package publication. |
| **Implemented in the working system** | Completed-week data collection and scoring; coordinated usage and defense publication; player identity publication; consensus rankings; independent injury intake and factual story preparation; static and unified dashboards; best-PPR lineup and target-share outputs. The portfolio verification covers the bundled workflows. |
| **Experimental or pending acceptance** | Local-model-assisted injury research, broader injury publication, forward chart runs with qualified inputs, and scheduled production acceptance for documented workflows. |
| **Planned** | Broader opportunity and matchup coverage, improved injury-to-usage integration, and a start/sit tool grounded in validated inputs. |

The earlier consensus-ranking dashboard is a separate project artifact. [Weekly PPR Consensus Rankings](https://github.com/GarrettPetrucci/weekly-ppr-consensus-rankings)

## Roadmap

- Expand verified chart examples to QB, RB, and FLEX and exercise denser layouts.
- Extend matchup and opportunity views with explicit denominator and missing-data rules.
- Validate injury and eligibility joins across reporting phases before using them in recommendations.
- Use validated projections, role and usage signals, and matchups to prototype start/sit analysis.

## Data and licensing

The demo fixtures and screenshots use fictional data. The snapshot contains no downloaded provider datasets, team logos, headshots, or font files. Pillow is installed separately under its MIT-CMU license. A project license has yet to be selected. [Pillow on PyPI](https://pypi.org/project/pillow/12.3.0/)
