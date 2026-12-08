# Den Fantasy Analytics

**[Explore the product](https://garrettpetrucci.github.io/den-fantasy-analytics/)** · **[Explore the engineering](https://garrettpetrucci.github.io/den-fantasy-analytics/engineering/)**

Den Fantasy helps fantasy football managers decide who to start, who might inherit an injured player's workload, and how a returning starter could change the depth chart. The unified dashboard brings together weekly Rankings, Wednesday and Saturday injury reports, player usage, and defensive matchups.

This portfolio release runs the original unified dashboard shell and selected Python pipelines on **fictional data**. It includes an offline build and a manual Airflow fixture DAG. The private deployment runs the full provider acquisition, publication, and scheduled operations.

The engineering walkthrough follows all 11 operations from provider capture, player identity and scoring through consensus, Injury Intelligence and independently versioned publication. It includes actual Airflow screenshots from a saved synthetic run, explains PostgreSQL metadata and WSL worker dispatch, and shows where historical AI and staged Analyst work fit. To preview it locally after the offline build, run `python -m product_demo.pages` and open `build/pages/engineering/index.html`.

## Engineering in one view

![DEN Fantasy architecture showing the source, transformation, and publication dependencies across all 11 operations](docs/screenshots/engineering-architecture.png)

![Apache Airflow task graph for the successful seven-task synthetic fixture replay](engineering/assets/airflow-graph.png)

The Airflow image shows the saved synthetic replay. [Production orchestration, PostgreSQL, and acceptance](docs/ARCHITECTURE.md#execution-and-recovery) are documented separately.

## Product walkthrough

**Rankings.** Open a position or a player on the tier board to inspect the original consensus projection, fictional evidence behind the outlook, exact-week teammate and positional comparisons, and the defensive matchup. Use the chart links to explore all five fantasy positions.

![Den Fantasy Rankings tab with fictional projections, tier board, player detail and analysis](docs/screenshots/product-rankings.png)

**Injuries.** Switch from Wednesday to Saturday in the same dashboard. Fictional starter Milo Traverse progresses from DNP to full practice and no game designation. The same teammate changes from a conditional replacement candidate to a possible workload contraction. Open the sources to see which fixture supported each conclusion. The replay also renders two AFC West report slides.

![Den Fantasy Injuries tab with the fictional Saturday return case and its evidence](docs/screenshots/product-injuries.png)

## Run the offline release

Use Python 3.11 and a browser. Setup installs Pillow, Beautiful Soup, and Windows time-zone data. The demo uses local fixtures and requires no provider credentials, Airflow, or model.

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m product_demo.build
~~~

Open the printed HTML path. It defaults to `build/product-demo/den_fantasy.html`. Keep that folder together so the dashboard can open its associated outputs. Use `--output build/another-review` for a fresh replay. On Linux or macOS use `python3.11` to create the environment and `.venv/bin/python` for the last two commands.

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

The project uses the [MIT License](LICENSE). All demo responses, player identities, evidence, and screenshots were authored or generated for this replay. The [source boundaries](docs/SOURCE_BOUNDARIES.md) describe provider handling and asset provenance. The existing [rankings artifact](https://github.com/GarrettPetrucci/weekly-ppr-consensus-rankings) and [Mini HQ project](https://github.com/GarrettPetrucci/mini-hq-python-orchestrator) remain separate.
