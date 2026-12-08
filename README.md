# Den Fantasy Analytics

Den Fantasy combines weekly fantasy football rankings, injury analysis, player usage, and matchup evidence. The portfolio offers two independent experiences. The historical view uses real NFL data and an independent performance ranking. The complete interactive demo uses fictional data to exercise the original provider-consensus and Injury Intelligence workflows.

1. [Real Historical NFL Rankings](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/)
2. [Complete Interactive Rankings and Injuries Demo](https://garrettpetrucci.github.io/den-fantasy-analytics/)
3. [Weekly Performance Charts](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/charts.html)
4. [Apache Airflow and PostgreSQL](https://garrettpetrucci.github.io/den-fantasy-analytics/engineering/#airflow)
5. [Complete Engineering Walkthrough](https://garrettpetrucci.github.io/den-fantasy-analytics/engineering/)

## Real Historical NFL Rankings

The 2026 Week 9 view ranks real players by average scoring across their last four qualifying completed appearances through Week 8. These are independent historical performance rankings based on eligible nflverse statistics and DEN Fantasy scoring. The FantasyPros and Draft Sharks consensus methodology is demonstrated separately in the complete synthetic product. [Open historical rankings](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/) · [Historical methodology, eligibility, and attribution](docs/HISTORICAL_DEMO.md)

![Historical Week 9 ranking board and observed player game log](docs/screenshots/historical-rankings.png)

The [historical injury archive](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/injuries.html) provides phase context and links to the official report. The [AFC West historical visuals](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/afc-west.html) show observed football context. For injury classifications, beneficiary and return analysis, and supporting evidence, use the [complete demo](https://garrettpetrucci.github.io/den-fantasy-analytics/) and select **Injuries**.


## Complete Interactive Rankings and Injuries Demo

**Synthetic data.** This demo opens the original unified dashboard and runs the genuine FantasyPros and Draft Sharks parsing, identity reconciliation, and consensus calculation against fictional inputs. [Open the complete interactive demo](https://garrettpetrucci.github.io/den-fantasy-analytics/).

**Rankings.** Open a position or a player on the tier board to inspect the original consensus projection, fictional evidence behind the outlook, exact-week teammate and positional comparisons, and the defensive matchup. Use the chart links to explore all five fantasy positions.

![Den Fantasy Rankings tab with fictional projections, tier board, player detail and analysis](docs/screenshots/product-rankings.png)

**Injuries.** Switch from Wednesday to Saturday in the same dashboard. Fictional starter Milo Traverse progresses from DNP to full practice and no game designation. The same teammate changes from a conditional replacement candidate to a possible workload contraction. Open the sources to see which fixture supported each conclusion. The replay also renders two AFC West report slides.

![Den Fantasy Injuries tab with the fictional Saturday return case and its evidence](docs/screenshots/product-injuries.png)

## Weekly Performance Charts

Select a position and player to see actual fantasy points across recorded appearances. The historical charts include no projected series. The separate synthetic charts show the original matched-window comparison interaction using fictional inputs. [Historical charts](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/charts.html) · [Synthetic charts](https://garrettpetrucci.github.io/den-fantasy-analytics/charts/)

![Actual-only historical fantasy performance chart and its game-level data](docs/screenshots/historical-charts.png)

## Apache Airflow and PostgreSQL

The private platform uses Airflow for orchestration and PostgreSQL for run and task metadata. Football datasets and publication snapshots are file artifacts. The graph shows the successful synthetic replay in its isolated metadata store. [Airflow walkthrough](https://garrettpetrucci.github.io/den-fantasy-analytics/engineering/#airflow) · [Production architecture and acceptance](docs/ARCHITECTURE.md#execution-and-recovery) · [Runnable fixture DAG](orchestration/README.md)

![Apache Airflow task graph for the successful seven-task synthetic fixture replay](engineering/assets/airflow-graph.png)

## Complete Engineering Walkthrough

Follow all 11 operations from provider capture through independent Rankings and Injuries publication. The walkthrough covers data quality, recovery, identity resolution, and the historical AI and staged Analyst work. [Open the engineering walkthrough](https://garrettpetrucci.github.io/den-fantasy-analytics/engineering/).

![DEN Fantasy architecture showing the source, transformation, and publication dependencies across all 11 operations](docs/screenshots/engineering-architecture.png)

## Run the offline release

Use Python 3.11 and a browser. Setup installs Pillow, Beautiful Soup, and Windows time-zone data. The demo uses local fixtures and requires no provider credentials, Airflow, or model.

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m product_demo.build
.\.venv\Scripts\python.exe -m product_demo.pages
.\.venv\Scripts\python.exe -m historical_demo.build --site build/pages
~~~

Open `build/pages/index.html` for the complete synthetic product or `build/pages/historical/index.html` for the historical rankings. Keep the Pages folder together. On Linux or macOS, create the environment with `python3.11` and use `.venv/bin/python` for the remaining commands.

The [original smaller analytics demo](demo/build.py) remains available with `python -m demo.build`.

## Explore the implementation

| Area | Start here |
| --- | --- |
| Source acquisition and identity | [nflverse acquisition and archive validation](data_pipelines/weekly_performance/sources.py), [ESPN/CBS parsers](weekly_injury_reports/intake_sources.py), [identity ledger](player_profiles/id_map.py) |
| Consensus | [FantasyPros parser and collector](weekly_consensus_rankings/fantasypros_projections.py), [Draft Sharks parser and collector](weekly_consensus_rankings/draftshark_projections.py), [combined ranks and projections](weekly_consensus_rankings/weekly_consensus.py) |
| Injury Intelligence | [League injury report](weekly_injury_reports/official_nfl.py), [team practice history](weekly_injury_reports/official_team_practice.py), [beneficiary selection](weekly_injury_reports/fantasy_impact.py), [return and contraction selection](weekly_injury_reports/return_impact.py) |
| Product and reliability | [Unified renderer](den_fantasy_website/render_unified.py), [journaled dashboard publisher](den_fantasy_website/unified_dashboard_publication.py), [product runner](product_demo/build.py), [manual Airflow DAG](orchestration/dags/den_fantasy_fixture.py) |

The [operation inventory](docs/OPERATION_INVENTORY.md) maps all 11 private operations to their inputs, outputs, and portfolio coverage. [Airflow replay instructions](orchestration/README.md) explain how to run the fixture DAG. [Architecture](docs/ARCHITECTURE.md), [engineering decisions](docs/ENGINEERING_DECISIONS.md), and [AI evaluation](docs/AI_AND_ANALYTICS.md) describe the private platform and acceptance boundaries.

The [provider and evidence guide](docs/SOURCE_BOUNDARIES.md) traces ESPN, CBS, official injury reports, and supplementary discovery through collection, claim validation, and story construction. The [Analyst implementation guide](docs/AI_AND_ANALYTICS.md#implementation-in-this-repository) links the historical V7 and staged deterministic Python source and explains which path powers the offline dashboard.

## Validation

~~~powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s player_profiles/tests -q
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -q
~~~

The release verifies the provider inputs and crosswalk, exercises independent Rankings and Injuries publication, and checks rollback and duplicate-run handling. The portable DAG runs on fixture files, using the same digest-and-readback pattern with an isolated metadata store. The private Airflow deployment uses PostgreSQL for orchestration metadata.

## Data and license

The project uses the [MIT License](LICENSE). The synthetic demo uses authored fictional responses, identities, and evidence. The historical data adaptation is attributed separately under CC BY 4.0. [Historical eligibility and attribution](docs/HISTORICAL_DEMO.md). The [source boundaries](docs/SOURCE_BOUNDARIES.md) describe provider handling and asset provenance. The existing [rankings artifact](https://github.com/GarrettPetrucci/weekly-ppr-consensus-rankings) and [Mini HQ project](https://github.com/GarrettPetrucci/mini-hq-python-orchestrator) remain separate.
