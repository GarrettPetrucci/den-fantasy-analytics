# Den Fantasy Analytics

Den Fantasy helps fantasy football managers compare weekly rankings, understand player usage and matchups, and see how injuries affect lineup choices. It began as a Python script for finding the best full-PPR lineup from a completed week and grew into a privately maintained platform with **11 data and reporting operations**.

The **public portfolio** runs an offline demo with 16 fictional athletes across three weeks. It includes selected Python transformation, identity, quality, and publication code. The **private platform** runs live-source ETL and orchestrates Windows Python workers through Apache Airflow in WSL, with PostgreSQL 16 storing scheduler metadata.

## Engineering highlights

- **Orchestration and ETL.** A supervised Airflow run verified seven nflverse feeds and published 430 scoring records, 375 player-game usage rows, and 112 weekly defense-position rows. The shared usage and defense generation pinned the exact scoring output and verified both products before completing.
- **Identity and data quality.** Permanent player UUIDs link verified provider IDs. The platform checks game coverage, final scores, source freshness, and identity scope. It preserves observed zeros, flags missing inputs, and withholds conflicting assignments.
- **Publication and recovery.** The platform stages immutable generations, checks the expected current pointer, and verifies output hashes. Exact committed results can be reused on rerun. The public demo includes a tested rollback for a failed publication swap.

Read the [platform architecture and operation map](docs/ARCHITECTURE.md), [engineering case studies](docs/ENGINEERING_DECISIONS.md), or [AI and analytics evaluation](docs/AI_AND_ANALYTICS.md).

On December 7, 2026, four DAGs covering six operations were unpaused. Earlier supervised acceptance is documented separately. The live PostgreSQL metadata check showed zero scheduled runs for this deployment at that point.

## Offline demo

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

## Explore the code

| Area | What to read |
| --- | --- |
| Weekly metrics | [Exact-decimal PPR scoring](data_pipelines/weekly_performance/scoring.py), [player usage](data_pipelines/player_usage/calculations.py), and [defense vs. position](data_pipelines/defense_vs_position/calculations.py) |
| Identity | [Namespaced ID lookup](player_profiles/id_map.py), [identity contracts](player_profiles/identity.py), and [registry reconciliation](player_profiles/registry.py) |
| Output | [Synthetic demo entry point](demo/build.py), [chart layout](weekly_fantasy_charts/fantasy_charts/layout.py), and [versioned publisher](weekly_fantasy_charts/fantasy_charts/publication.py) |

## Testing and validation

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s player_profiles/tests -q
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -q
```

The snapshot passed **145 tests** with synthetic inputs. They cover identity contracts, archive verification, registry and export behavior, scoring validation, game matching, target credit, defensive aggregation, manifest integrity, and publication rollback. Browser checks covered both chart positions, search, player count, keyboard details, zoom and reset, and narrow-screen scrolling.

## Related projects and roadmap

The earlier [consensus rankings dashboard](https://github.com/GarrettPetrucci/weekly-ppr-consensus-rankings) and historical [Mini HQ orchestrator](https://github.com/GarrettPetrucci/mini-hq-python-orchestrator) have their own repositories. Planned work includes broader opportunity and matchup views and a start/sit prototype based on validated inputs.

## Data and licensing

The project uses the [MIT License](LICENSE). The demo fixtures and screenshots use fictional data. Pillow is installed separately under its MIT-CMU license. [Pillow on PyPI](https://pypi.org/project/pillow/12.3.0/)
