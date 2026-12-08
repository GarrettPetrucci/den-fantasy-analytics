# DEN Fantasy Analytics

DEN Fantasy is a weekly fantasy football research product. It combines rankings, completed-game performance, workload, opponent context and injury evidence in one dashboard. A manager can compare players at the same position, see what supported a ranking, and examine how a starter's absence or return could change a teammate's workload.

The engineering work spans multi-provider ETL, permanent player identity, exact scoring and reconciliation, Apache Airflow orchestration, PostgreSQL run metadata and recoverable publication. The portfolio includes a **502-player historical replay** and a **complete synthetic Rankings and Injuries replay** of the original product. The engineering walkthrough connects both to the larger private system.

[Real Historical NFL Rankings](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/) · [Complete Interactive Rankings and Injuries Demo](https://garrettpetrucci.github.io/den-fantasy-analytics/) · [Weekly Performance Charts](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/charts.html) · [Apache Airflow and PostgreSQL](https://garrettpetrucci.github.io/den-fantasy-analytics/engineering/#airflow) · [Complete Engineering Walkthrough](https://garrettpetrucci.github.io/den-fantasy-analytics/engineering/)

![DEN Fantasy 11-operation architecture, from source acquisition to the product](docs/screenshots/engineering-architecture.png)

## Contents

1. [Project Overview](#project-overview)
2. [System Architecture](#system-architecture)
3. [Rankings Dashboard](#rankings-dashboard)
4. [Weekly Performance Charts](#weekly-performance-charts)
5. [Injury Intelligence](#injury-intelligence)
6. [AFC West Injury Reports](#afc-west-injury-reports)
7. [Apache Airflow and PostgreSQL](#apache-airflow-and-postgresql)
8. [Data Acquisition and ETL](#data-acquisition-and-etl)
9. [Consensus Rankings Methodology](#consensus-rankings-methodology)
10. [Rankings Analyst and AI](#rankings-analyst-and-ai)
11. [Engineering Challenges](#engineering-challenges)
12. [Testing and Reliability](#testing-and-reliability)
13. [Run the Project and Data Licensing](#run-the-project-and-data-licensing)

## Project Overview

DEN Fantasy grew from recurring weekly rankings and reports into a platform with explicit data and publication contracts. The original goal was to bring provider rankings, scoring and availability research into one weekly workflow. The current system preserves the evidence behind each result so a correction can be reviewed and applied to the affected product independently.

| Experience | What it shows |
| --- | --- |
| Real historical replay | 2026 reporting Week 9. Real NFL identities, scoring through Week 8, independent rankings, matchup context and matched-game charts. An injury archive page links to the publisher. |
| Complete synthetic product | Authored fictional inputs exercise provider parsing, consensus, two injury phases, teammate and position comparisons, return analysis, chart controls and AFC West report slides. |
| Engineering walkthrough | The production topology, actual implementation references, synthetic Airflow run and boundaries for supervised, installed, historical and staged work. |

The core is Python with CSV/JSON artifacts, Beautiful Soup parsers, Pillow report rendering and a native HTML/CSS/JavaScript dashboard and SVG charts. Airflow coordinates the private jobs, PostgreSQL records orchestration metadata, and GitHub Pages serves only the generated offline portfolio.

## System Architecture

Scoring, identity and the reporting-week consensus meet at the Rankings dashboard. Weekly scoring also feeds usage and defensive context. Phase-qualified Injury Data supplies Injury Stories and the availability context for the private forward-chart lane. The Injury Dashboard and AFC West visuals consume admitted stories. Rankings and Injuries have independent immutable snapshots under the same public-facing HTML.

| Operation | Inputs and admission | Transform, output and product contribution | Verified scope |
| --- | --- | --- | --- |
| **2001 Weekly Performance** | Pinned nflverse game, player, team, roster, snap and PBP releases. Check hashes, schedule finals and participant coverage. | Attribute events and calculate full PPR, kicking and DST. Emit player/game and team/game ledgers to statistics and consumers. [Capture](data_pipelines/weekly_performance/sources.py) · [Scoring](data_pipelines/weekly_performance/scoring.py) | Supervised production scoring and public fixture replay. |
| **2002 Player Profiles** | ESPN roster/profile/depth responses and dated nflverse identities. Validate provider and roster evidence. | Maintain permanent UUIDs, source ID crosswalks, a dated player master and quarantines. Establish joins for scoring and Rankings. [ESPN adapter](player_profiles/adapters/espn.py) · [Identity map](player_profiles/id_map.py) | Private generated registry. Public transport and identity contracts with fictional inputs. |
| **2003 Consensus Rankings** | FantasyPros R2P and Draft Sharks 3D Proj, with six source positions, reporting period and freshness checked. | Reconcile source identity, preserve source rank/points, calculate eligible source means and tied position/FLEX ranks. Feed Rankings, Injury Stories and the original chart reference. [Consensus](weekly_consensus_rankings/weekly_consensus.py) | Native calculation replayed. Scheduled live acceptance has its own gates. |
| **2004 Injury Data** | Official league and team practice reports plus ESPN, CBS and qualified supplemental context. Enforce reporting phase and publisher provenance. | Normalize practice and game designations, distinguish unpublished sources from empty evidence, seal phase-labeled intake. [League](weekly_injury_reports/official_nfl.py) · [Team](weekly_injury_reports/official_team_practice.py) | Dedicated private DAG. Both public phases use fixture responses and native parsing. |
| **2005 Injury Stories** | Qualified 2004 intake, observed scoring and usage, role and consensus evidence. | Classify availability, apply replacement and return gates, reconcile claims and assemble source-backed stories. Feed 3003/3004. [Classification](weekly_injury_reports/injury_classifier.py) · [Stories](weekly_injury_reports/story_construction.py) | Installed return-path correction after isolated replay. Public fictional cases exercise selected rules. |
| **2006 Player Usage** | Accepted 2001 statistics and play/roster evidence with exact actor links and pinned predecessors. | Reconcile carries and targets, calculate team shares and field-position splits at player/game grain. [Usage](data_pipelines/player_usage/calculations.py) | Joint supervised release with 2007. Public replay exercises the same credited-play rules. |
| **2007 Defensive Statistics** | Qualified statistical generation, usage and schedule crosswalk. | Group allowed statistics by defense and offensive position; validate game/opportunity denominators and aggregation. Feed matchup context. [Defense](data_pipelines/defense_vs_position/calculations.py) | Supervised joint release; native fixture aggregation. |
| **3001 Rankings Dashboard** | 2002 identities, 2003 rankings and eligible 2001/2006/2007 evidence. Check all versions and the completed-week cutoff. | Render list, tier, presentation, details and evidence panels; preserve the admitted Injuries view. [Unified renderer](den_fantasy_website/render_unified.py) | Private canonical view. Native public shell takes real historical or synthetic inputs. Staged Analyst stays separate. |
| **3002 Weekly Performance Charts** | Completed 2001 scores and matching pregame 2003 references; the private forward view also qualifies same-phase 2004 context. | Match identical player-games and compute signed differences, median cutoffs and adaptive label layout. [Calculations](weekly_fantasy_charts/fantasy_charts/calculations.py) · [Layout](weekly_fantasy_charts/fantasy_charts/layout.py) | Genuine layout and controls. Public historical view uses a prior-game reference; synthetic charts preserve the fictional comparison setup. |
| **3003 AFC West Visuals** | Accepted 2005 cases and linked 2004 intake. Check slide assets, scope and text bounds. | Render readable phase-specific visual reports by category. [Layout primitives](weekly_injury_reports/afc_west_layout.py) | Private return path replayed. Public fictional reports use native primitives for two summary slides. |
| **3004 Injury Dashboard** | Current eligible 2005 stories, phase-linked evidence and the existing Rankings snapshot. Check period and hashes. | Publish phase tabs, severity classes, evidence and relationships while preserving Rankings by digest. [Publisher](den_fantasy_website/unified_dashboard_publication.py) | Installed return-path correction. Public fixture replay validates preservation and recovery. |

The [operation inventory](docs/OPERATION_INVENTORY.md) identifies private entry points and the matching public code. The [architecture notes](docs/ARCHITECTURE.md) explain release boundaries and acceptance.

## Rankings Dashboard

The historical replay brings real NFL data into the native Rankings layout. Start with the list for search, position and team filters and sortable ranks. Open the tier board for recent scoring, selected-player cards, comparison panes and presentation mode. Player details show qualified history and identity provenance. The historical rank bands group numerical ranks without assigning a predictive grade.

The ranking value is the mean of up to four qualifying same-position appearances through Week 8. One- to three-game samples retain their actual denominator. Ties use competition ranks, and FLEX pools RB, WR and TE. Kicker ranks use DEN kicking points. Historical DST scoring, provider ranks, biographies, snap-dependent grades and other unsupported fields are withheld. The full synthetic demo keeps the original provider columns and supports the seven position tabs.

The historical PROS, CONS and OVERALL OUTLOOK describe the observed sample, spread and rank. Teammate and positional comparisons bind matching observed weeks. A Week 9 opponent profile reports allowed scoring and opportunity through Week 8, without adjusting a player's rank. The original deterministic Analyst and historical V7 are linked below with separate status.

![Original tier board and evidence layout with real Week 9 historical data](docs/screenshots/historical-rankings.png)

[Open real historical rankings](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/) · [Open synthetic rankings](https://garrettpetrucci.github.io/den-fantasy-analytics/) · [Native template](den_fantasy_website/unified_template.html.in) · [Historical adapter](historical_demo/native_rankings.py)

Historical portraits use individually reviewed Wikimedia Commons photographs. Other players have neutral placeholders. The [image attribution manifest](historical_demo/portraits/manifest.json) records the identity, photographer, original file, license and changes for each photo.

## Weekly Performance Charts

The native comparison charts support **QB, RB, WR, TE and FLEX**. The horizontal axis measures the mean reference. The vertical axis measures actual scoring minus the reference over the same matched games. Player count, zoom, search, tooltips and pinned weekly detail support inspection without changing the underlying scores. Changing the display count recomputes the visible median cutoff and annotation layout. Outlined arrows indicate display clipping while labels retain the signed value.

For each eligible Week 5–8 appearance, the real replay compares actual scoring with the player's average over two to four appearances that ended before that game. A Week 7 marker can therefore use Weeks 3–6 scores if all four qualified, and Week 7 itself contributes only to the actual side. Pairing and eligibility are explicit in the exported data. The reference is independent and descriptive. The original fictional projection chart remains available separately. The public historical charts use actual-only player admission and avoid private starter and injury-based filters.

![Native running back comparison chart comparing actual points with a prior-game reference](docs/screenshots/historical-charts.png)

[Open historical charts](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/charts.html) · [Open synthetic charts](https://garrettpetrucci.github.io/den-fantasy-analytics/charts/) · [Chart calculations](weekly_fantasy_charts/fantasy_charts/calculations.py) · [Public chart adapter](historical_demo/native_charts.py)

## Injury Intelligence

Wednesday captures early practice participation and may have no game designation yet. Saturday is admitted as a separate snapshot with its own as-of time and evidence. Official availability and observed participation take precedence for those facts. Supplemental research qualifies publisher, player, phase and context before it can support a quotation or explanatory claim. Qualification retains the source and literal support. Conflicting or weak evidence can leave a claim unresolved.

**Worked fictional example.** In the Wednesday fixture, starter Milo Traverse is DNP. The saved depth response places Avery Switchback directly behind him at RB2. The fixture reports 16 carries and seven targets per game over three observed games for Avery. If Milo misses the game, the replacement gate admits Avery as a conditional candidate. On Saturday, full practice and a blank game designation inform the separate return case. The teammate's previously expanded opportunities may contract. The story keeps reported facts, missing designations and conditional workload effects separate, with case and beneficiary source references in the dashboard.

![Native Injury Intelligence view with the fictional Saturday return and evidence](docs/screenshots/product-injuries.png)

The synthetic replay exercises classification and both conditional paths with authored documents and deterministic explanations. The historical archive supplies Wednesday and Saturday boundaries and a publisher link. It leaves report text and historical player-level injury analysis outside this package.

[Open complete demo and select Injuries](https://garrettpetrucci.github.io/den-fantasy-analytics/) · [Historical archive](https://garrettpetrucci.github.io/den-fantasy-analytics/historical/injuries.html) · [Worked evidence and sources](docs/SOURCE_BOUNDARIES.md) · [Beneficiary gates](weekly_injury_reports/fantasy_impact.py) · [Return gates](weekly_injury_reports/return_impact.py) · [Claim validation](weekly_injury_reports/claim_validation.py)

## AFC West Injury Reports

The private output generates presentation slides from the same admitted phase and story set as the dashboard. It arranges cases by reporting category and checks the canvas and typography before publishing. The gallery shows the original compact-card regions for Wednesday opportunity analysis and Saturday return analysis with authored fixtures and neutral portrait slots. It also retains both original public division summaries. The full per-case private broadcast sequence, third-party imagery, publisher text and audio stay outside the public package.

![Synthetic Saturday report using the AFC West compact case layout](docs/screenshots/afc-west-saturday.png)

[Open AFC West gallery](https://garrettpetrucci.github.io/den-fantasy-analytics/afc-west.html) · [Layout code](weekly_injury_reports/afc_west_layout.py) · [Fixture render](product_demo/build.py)

## Apache Airflow and PostgreSQL

Airflow coordinates season-aware reporting periods, task ordering, source readiness, bounded retry and independent publication. PostgreSQL stores scheduler/task metadata, run state, pools and scheduling history. Scoring ledgers, source captures and immutable product generations live in the file archive. A shared single-slot writer pool limits competition between scheduled Airflow writers, while application-level locks protect critical operations outside the scheduler. A Windows/WSL bridge runs the native workers against the private workspace.

| Lane | Responsibilities |
| --- | --- |
| Weekly refresh | 2001 first, then linked 2006 and 2007. Check source readiness, seal predecessor lineage and read committed results back. |
| Profiles and rankings | 2002 identity before 2003 weekly consensus. Period gates keep close-to-kickoff outputs in the correct reporting week. |
| Injury evidence | 2004 phase-qualified intake before 2005 stories. Wednesday and Saturday have independent readiness and admission. |
| Dashboard and visuals | 3001 and 3004 update separate views. 3002/3003 require the appropriate accepted statistical and injury inputs. |

![Isolated synthetic Apache Airflow replay and task graph](engineering/assets/airflow-graph.png)

<details>
<summary>Inventory, supervised evidence and migration</summary>

The retained private inventory records 18 loaded DAGs, including active lanes, fixture and isolated pilots, and paused staged jobs. It records four unpaused DAGs and one shared writer slot. Relevant entry points include the weekly data refresh, Profiles/Rankings, dashboard evidence, injury evidence and visuals DAGs. The source readiness sensor checks the eligible period and source receipts before dependent operations. The season timetable and WSL/Windows bridge keep scheduling policy distinct from execution.

A supervised weekly replay admitted 430 scoring rows, 375 usage rows and 112 defense-position rows. That evidence predates the reviewed PostgreSQL metadata inventory. The later database migration audit checked 65 finite pilot occurrences and 32 unchanged canonical artifact preimages. The recorded production metadata snapshot did not contain successful run rows to reproduce as a screenshot. The graph shown here is from the separate, successful synthetic fixture replay. Unattended production acceptance remains pending.

Mini HQ previously supplied a menu, explicit execution and operational visibility. Airflow took over scheduling and dependency coordination in reviewed lanes. The Mini HQ site generator and website synchronizer remain historical or separate tools, along with manual best-lineup, team-share and media workflows.

</details>

[Airflow walkthrough](https://garrettpetrucci.github.io/den-fantasy-analytics/engineering/#airflow) · [Fixture DAG and run instructions](orchestration/README.md) · [Season timetable](orchestration/reference/timetable.py) · [Source readiness](orchestration/reference/source_readiness.py) · [Private execution and recovery design](docs/ARCHITECTURE.md#execution-and-recovery)

## Data Acquisition and ETL

| Provider | Collection and normalization | Portfolio evidence |
| --- | --- | --- |
| nflverse | Release endpoints for schedules, scoring, snap, roster and PBP feeds. The archive validates response bytes and hashes, then reconciles game finality and identity across feed grains. | [Capture and archive adapter](data_pipelines/weekly_performance/sources.py) · [Historical four-asset export](historical_demo/data.py) |
| ESPN | Roster, athlete profile and depth-chart requests use explicit teams and an injectable transport. Parse identity fields and preserve roster and depth observations separately. | [ESPN adapter](player_profiles/adapters/espn.py) · [Injury intake](weekly_injury_reports/intake_sources.py) |
| FantasyPros | Collect rankings-page HTML and parse its embedded ranks and R2P field by position. | [Collector and parser](weekly_consensus_rankings/fantasypros_projections.py) |
| Draft Sharks | Collect weekly pages, extract 3D Proj, and retain DS Proj as a separate source measure. | [Collector and parser](weekly_consensus_rankings/draftshark_projections.py) |
| Official NFL | Collect and parse matchup injury pages, qualify season and week, and map status separately from practice. | [League collector](weekly_injury_reports/official_nfl.py) |
| Official teams | Discover or target dated team practice reports, parse practice rows and establish club/phase ownership. Private routing covers additional formats and teams. | [Team practice adapter](weekly_injury_reports/official_team_practice.py) |
| CBS and supplemental research | Parse CBS context and depth responses, bound discovery, fetch eligible documents, and check claims against source snippets and authority. | [Intake](weekly_injury_reports/intake_sources.py) · [Discovery](weekly_injury_reports/research_providers/discovery.py) · [Reconciliation](weekly_injury_reports/claim_reconciliation.py) |

A permanent UUID anchors an athlete across provider-specific identifiers and dated roster changes. Use a qualified direct identifier before any fallback; ambiguous names or conflicting assignments go to review. Player/game scoring and usage preserve known zero versus missing evidence. Team denominators attach to the same game and roll up to the defensive position window. The historical replay admits only released input fields with pinned checksums and an explicit prekick boundary.

## Consensus Rankings Methodology

The source values are **FantasyPros rankings-page R2P** and **Draft Sharks 3D Proj**. DS Proj is retained separately and participates in the established Draft Sharks source-rank method. The current two-source consensus excludes Yahoo. After source and position checks, the identity bridge attaches qualified rows to the same player. The engine averages admitted point sources at full precision, assigns competition ranks and constructs FLEX from RB, WR and TE.

For example, two fictional values of 14.0 and 16.0 mean 15.0 PPR. A missing individual value can leave a one-source projection under the eligibility policy, with the source count recorded. An absent, stale or malformed required source is a period-level admission problem. Sorting and display filters keep saved ranks. The real historical rankings run their own completed-game calculation.

[Consensus implementation](weekly_consensus_rankings/weekly_consensus.py) · [Provider policy](weekly_consensus_rankings/provider_policy.py) · [Synthetic source comparison CSV](https://garrettpetrucci.github.io/den-fantasy-analytics/data/consensus/source_comparison.csv)

## Rankings Analyst and AI

The Analyst explains a saved rank by assembling exact-week scoring, role and comparison evidence. Historical V7 built a catalog of supported arguments, asked a local model to choose from allowed facts and wording, and verified the resulting text. Insufficient evidence or invalid text selected the factual fallback. A 528-entry V7 replay admitted 386 model-selected entries and used 142 fallbacks.

The Gemma writing trial exposed denominator and goal-line wording errors. A separate 11-case Ollama comparison tested GPT-OSS 20B and Qwen 3.5 9B alongside V7 and deterministic Python. Qwen and Python each averaged 8.1/10 on that small rubric. The staged Python Analyst subsequently produced 315 validated cards and 62 factual fallbacks in a 377-entry shadow. Production adoption and fresh-period acceptance remain pending. The public offline dashboards use deterministic adapters; no model runs during the build.

[Historical argument builder](weekly_consensus_rankings/historical_v7_arguments.py) · [Historical writer](weekly_consensus_rankings/historical_v7_writer.py) · [Evidence assembly](weekly_consensus_rankings/analyst_evidence.py) · [Staged Python Analyst](weekly_consensus_rankings/python_analyst.py) · [Optional injury Ollama interface](weekly_injury_reports/research_providers/ollama_local.py) · [Experiment records](docs/AI_AND_ANALYTICS.md)

## Engineering Challenges

| Challenge | Implemented response |
| --- | --- |
| Provider identifiers and name ambiguity | Preserve provider namespaces and dates. Require acceptable binding evidence for permanent UUIDs; quarantine unresolved identity. |
| Weekly statistics can arrive late or be corrected | Pin source generations, validate each game against the schedule, reconcile aggregation, and hold until period gates pass. |
| Partial evidence changes analytical meaning | Track qualification and denominators separately. Preserve a played zero, an unobserved game and a low-sample fact as distinct cases. |
| A late injury edition should preserve the approved ranking | Compose with the exact admitted Rankings digest; promote only after verifying the newly assembled artifact and its independent snapshots. |
| Multiple writers and interrupted publication | Serialize work with pools and locks, verify immutable artifacts by SHA-256, and use a journal with readback and rollback. |

[Engineering decisions](docs/ENGINEERING_DECISIONS.md) · [Publication primitives](den_fantasy_website/publication_primitives.py)

## Testing and Reliability

Tests exercise provider contracts and evidence precedence, deterministic scoring and reconciliation, cutoff and identity validation, filtered product state, immutable generations and publication recovery. The synthetic replay seals both injury phases. Its Saturday update preserves the exact Rankings hash. A simulated interruption tests journal recovery and repeat-run handling. Browser checks inspect the native list, tier, presentation, player details, charts and evidence dialogs on desktop and mobile.

Airflow retries are bounded at the orchestration layer. Publication acquires a writer lock, verifies independent snapshots, stages the combined artifact and reads it back before promoting its pointer. Repeating the same inputs produces the same generation. The journal records what was in progress so an interrupted promotion can restore a verified predecessor or finish publishing one reviewed pair.

[Regression tests](tests/) · [Identity tests](player_profiles/tests/) · [Dashboard publication](den_fantasy_website/unified_dashboard_publication.py)

## Run the Project and Data Licensing

Use Python 3.11 and a browser. Install the dependencies, then run the three build steps in a clean checkout. On Linux or macOS, use the corresponding `.venv/bin/python` executable.

~~~powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m product_demo.build
.\.venv\Scripts\python.exe -m product_demo.pages
.\.venv\Scripts\python.exe -m historical_demo.build --site build/pages
.\.venv\Scripts\python.exe -B -m unittest discover -s player_profiles/tests -q
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -q
~~~

Open `build/pages/index.html` for the complete synthetic product, or `build/pages/historical/index.html` for the historical replay. Keep the Pages folder together. The build reads tracked fixtures and the attributed historical export locally. For the isolated Airflow exercise, use the separate fixture DAG instructions.

The source is under the [MIT License](LICENSE). Historical statistics and schedule fields are adapted from four retained nflverse releases under CC BY 4.0. Data attribution and input hashes accompany the site. The admitted photographs retain their individual licenses. Provider projections and their averages, raw league/club/outlet report content, private research and production artifacts, provider headshots and standalone team marks are excluded. The demo's fictional documents and original calculations are isolated from the historical payload. The separate Mini HQ and historical weekly rankings repositories retain their own history.

[Historical methodology and source rights](docs/HISTORICAL_DEMO.md) · [Source boundaries](docs/SOURCE_BOUNDARIES.md) · [Complete engineering walkthrough](https://garrettpetrucci.github.io/den-fantasy-analytics/engineering/) · [Mini HQ](https://github.com/GarrettPetrucci/mini-hq-python-orchestrator)
