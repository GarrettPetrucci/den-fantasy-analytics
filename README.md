# Den Fantasy Analytics

Den Fantasy Analytics is a data engineering project that turns weekly football source feeds into traceable fantasy scores, player usage metrics, defensive matchup summaries, and interactive reports.

The **public repository** runs an offline demo with 16 fictional athletes across three weeks. It includes selected transformation, identity, validation, and publishing modules. The **privately maintained platform** runs the full ingestion pipelines, schedules them with Apache Airflow, and uses PostgreSQL 16 for Airflow metadata.

## Data engineering work

| Area | Implementation and verification |
| --- | --- |
| **Orchestration and scheduling** | Apache Airflow DAGs use dependency sensors, bounded readiness windows, and a shared writer pool. Airflow runs in WSL with PostgreSQL 16 for task, run, and schedule metadata. An isolated fixture verified Airflow-to-Windows worker execution on PostgreSQL, and migration readback verified the DAG inventory, seasonal schedule, and writer pool. |
| **ETL and data quality** | The platform archives source feeds, normalizes weekly and play-by-play data, reconciles player and team counts, and publishes scoring, usage, and defensive matchup outputs. Completeness checks validate game coverage and final scores. Downstream tasks verify source hashes and consume the exact upstream generation for the requested period. |
| **Automated identity resolution** | Permanent player UUIDs link verified provider IDs across datasets. The resolver checks identifier namespace, time scope, and evidence, and quarantines conflicting bindings for review. Public synthetic tests cover identity and archive contracts. |
| **Idempotency and recovery** | In the private platform, reruns can authenticate and reuse an exact committed result. Writer locks and expected-pointer checks guard promotion, and journals support recovery of selected interrupted workflows. The public chart publisher has a tested rollback path for a failed current-directory swap. |
| **Automated testing** | The public snapshot passes 145 synthetic tests covering scoring, identity, validation, aggregation, and publication. Browser verification covers the offline report and charts. |

The private deployment has verified setup and supervised integration checks. First unattended production readbacks were still pending for armed workflows at the documented checkpoint. See the [architecture notes](docs/ARCHITECTURE.md) for the workflow boundaries.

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

The demo uses Python 3.11, `Decimal`, Pillow, vanilla JavaScript, HTML/CSS, SVG, and `unittest`.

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
| **Implemented in the private platform** | Airflow scheduling, PostgreSQL metadata, source ingestion, completed-week scoring, player identity publication, coordinated usage and defense publication, rankings, and injury reporting. |
| **Experimental or pending acceptance** | Local-model-assisted injury research, broader injury publication, forward chart runs with qualified inputs, and outstanding unattended production readbacks. |

The earlier consensus-ranking dashboard is a separate project artifact. [Weekly PPR Consensus Rankings](https://github.com/GarrettPetrucci/weekly-ppr-consensus-rankings)

## Roadmap

Planned work includes more position and opportunity views, validated injury and eligibility joins across reporting phases, and a start/sit prototype built on those inputs.

## Data and licensing

The project uses the [MIT License](LICENSE). The demo fixtures and screenshots use fictional data. Pillow is installed separately under its MIT-CMU license. [Pillow on PyPI](https://pypi.org/project/pillow/12.3.0/)
