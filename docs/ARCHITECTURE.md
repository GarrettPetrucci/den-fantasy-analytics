# Platform architecture

Den Fantasy joins completed-game performance with upcoming-week projections and phased injury evidence. A reporting week identifies the upcoming slate. It generally uses the previous completed game week for actuals. The distinction matters because injuries, projections and final statistics arrive on different clocks.

## End-to-end data flow

```mermaid
flowchart LR
    NFL["nflverse weekly feeds"] --> PERF["2001 · Weekly performance"]
    NFL --> ID["2002 · Player profiles"]
    ESPN["ESPN rosters and biography"] --> ID
    PERF --> STATS["2006 + 2007 · Shared statistical generation"]
    ID --> STATS
    PERF -->|schedule and kickoff| CONS["2003 · Consensus rankings"]
    PROVIDERS["FantasyPros and Draft Sharks"] --> CONS
    NEWS["Official injury sources and qualified secondary evidence"] --> INTAKE["2004 · Injury intake"]
    INTAKE --> STORIES["2005 · Factual injury stories"]
    STATS --> STORIES
    PERF --> STORIES
    CONS --> STORIES
    PERF --> RANK["3001 · Rankings snapshot"]
    CONS --> RANK
    STATS --> RANK
    ID --> RANK
    PERF --> CHARTS["3002 · Weekly charts"]
    CONS --> CHARTS
    INTAKE --> CHARTS
    STORIES --> AFC["3003 · AFC West visuals"]
    STORIES --> INJ["3004 · Injuries snapshot"]
    INTAKE --> AFC
    INTAKE --> INJ
    RANK --> WEB["Unified dashboard"]
    INJ --> WEB
```

Arrows show data contracts. A consumer can reuse an authenticated generation without rerunning its producer. Weekly scoring uses the available approved identity inputs. Profiles qualification can use approved scoring history. The two operations have separate schedules.

| Operation | Responsibility and output |
| --- | --- |
| **2001 · Weekly Performance** | Capture seven nflverse inputs: schedule, weekly player stats, weekly team stats, play-by-play, snaps, player metadata and rosters. Validate final games and cross-feed coverage. Publish a scoring ledger and position CSVs for the completed week. |
| **2002 · Player Profiles** | Reconcile nflverse and ESPN roster evidence into a versioned player master and provider ID map. Preserve verified identities across roster changes and hold conflicting bindings. |
| **2003 · Consensus Rankings** | Collect FantasyPros and Draft Sharks rankings and projections for the reporting week. Check provider coverage, freshness and the kickoff boundary using a qualified schedule. Publish versioned consensus and source comparisons. Yahoo belongs to the historical inputs. |
| **2004 · Independent Injury Data** | Capture and qualify phase-specific official injury and practice evidence, supplemented by approved roster, depth and return sources. Verify coverage across all 32 teams and retain the raw evidence and a sealed intake receipt. This lane can run while football statistics or consensus are delayed. |
| **2005 · Factual Injury Stories** | Join the exact same-phase intake with accepted scoring, usage, matchup and consensus generations. Reconcile event and availability facts and explain potential beneficiary roles with qualified evidence. Seal the result for visual consumers. |
| **2006 · Player Usage** | Derive player-game targets, carries, opportunity shares, snaps and scoring-zone splits, using qualified game attribution and provider identity. Publish alongside 2007 under one shared commit. |
| **2007 · Defense vs. Position** | Group allowed statistics by defensive opponent and offensive position. Build weekly and eligible season-to-date views, summing counts before computing rates. |
| **3001 · Rankings Dashboard** | Build a Rankings snapshot from consensus, completed scoring and statistics, and qualified player identities. Preserve any authenticated Injuries companion when composing the dashboard. |
| **3002 · Weekly Charts** | Compare qualified pregame projections with observed scoring. The forward injury-aware path also requires exact phase-matched depth and availability evidence. Render and validate QB, RB, WR, TE and FLEX packages. |
| **3003 · AFC West Visuals** | Build the scoped injury report and slides from sealed 2005 stories and their linked phase-specific intake. |
| **3004 · Injuries Dashboard** | Build the all-team Injuries snapshot from the sealed phase-specific story and intake. Compose the dashboard with an independently authenticated Rankings companion. |

### Data modeling and quality boundaries

- **Raw evidence.** Store immutable source captures with retrieval metadata and SHA-256 digests. Enforce the requested season, week, phase and information cutoff at the producer or consumer that owns each definition.
- **Normalized facts.** Scoring uses a component ledger at player- or team-unit game grain. Player usage preserves game, offensive team and player identity. Defense statistics use game, defending team and offensive position, with weighted rates calculated from the underlying counts. Byes create no game observations.
- **Identities.** Permanent UUIDs anchor downstream joins. Names can identify candidates for review. Verified, namespaced provider keys and time-appropriate evidence decide whether rows can join. Under the nflverse-first roster policy, qualified NFL roster evidence owns time-sensitive assignments. ESPN contributes identity and biography evidence and can fill qualified gaps. Conflicting current assignments require dated, corroborating evidence.
- **Published data.** A consumer binds the exact generation, period and content hashes. Rankings and Injuries each retain their own immutable snapshot, provenance and period label. A promotion updates one view and carries the other by reference. A shared dashboard writer verifies both inputs and records the combined HTML in a journaled publication.

## Execution and recovery

```mermaid
flowchart LR
    TASK["Windows Task Scheduler"] --> SUP["WSL service supervisor"]
    SUP --> AF["Airflow scheduler and LocalExecutor"]
    SUP --> PG[("PostgreSQL 16")]
    AF <-->|DAG and task metadata| PG
    AF --> WAIT["Rescheduling sensors and period checks"]
    WAIT --> POOL["Shared one-slot writer pool"]
    POOL --> WIN["Windows Python via WSL interop"]
    WIN --> DATA["Evidence, transforms, staged outputs"]
    DATA --> COMMIT["Producer lock and expected-pointer check"]
    COMMIT --> VERIFY["Journaled commit and authenticated readback"]
    VERIFY -->|small status and digest receipts| AF
```

The private deployment uses Airflow 3.4 with LocalExecutor on Ubuntu under WSL2. PostgreSQL stores Airflow's DAG, task, run and scheduling metadata. Football archives and publication artifacts are file-based. The bridge calls the existing Windows interpreter with the requested context and binds a run to its Windows worker and result receipt. This preserved source collectors, filesystem contracts, Windows locks and renderer dependencies during migration.

The finite Eastern-time calendar and task sensors keep work bound to its original occurrence. The weekly lane waits for completed-game and source readiness inside a 36-hour outer window. Ranking collection retains a kickoff buffer. Factual injury processing binds the original reporting phase and an intake completed within six hours. Reservations can wait without holding a writer slot. The shared pool serializes publication work in Airflow, while producer locks protect manual and other cross-process paths.

The publisher prepares and hashes complete artifacts before checking the expected current pointer. An exact verified commit can satisfy a duplicate request without reacquiring data. A known scoring-only commit can resume its dependent statistics under matching intent or reviewed recovery. Uncertain journals, changed inputs and competing writes stop for reconciliation. Retained-artifact promotion can reuse authenticated bytes without rerendering. See the [failure cases](ENGINEERING_DECISIONS.md).

Windows Task Scheduler starts and watches the WSL supervisor. The supervisor coordinates PostgreSQL readiness and the Airflow services, with duplicate-start protection. Supervised headless startup, process failure recovery and WSL restart were verified. Cold boot before interactive sign-in remained an open test at the latest documented host acceptance.

## Verified status on December 7, 2026

| Scope | Evidence and limits |
| --- | --- |
| **Supervised production** | A manually triggered completed-week run in November verified the 2001 publication and both 2006/2007 readbacks, then verified the predecessor week against its original authority. |
| **Current scheduler** | Read-only health and PostgreSQL checks showed healthy services, four unpaused DAGs covering 2001, 2002, 2003, 2006, 2007 and 3001, a one-slot writer pool, and zero scheduled runs in the active metadata database. The first enabled events were set for December 8–9. |
| **Pending scheduled lanes** | DAGs for 2004, 2005, 3002, 3003 and 3004 were paused. The injury return-path correction passed isolated 2005/3003/3004 checks and was installed. Live same-phase injury acceptance and canonical readbacks are separate. The forward chart lane still requires a qualified package with completed actuals and matching eligibility evidence. |
| **Analyst** | The deterministic Rankings Analyst passed a private archived-period replay and remained a staged adoption candidate. [AI and analytics evidence](AI_AND_ANALYTICS.md) |

## Runnable portfolio boundary

The [public demo](../README.md#run-the-project-and-data-licensing) runs the unified Rankings and Injuries dashboard on synthetic provider inputs. It exercises original parsers and calculations, verifies dated evidence and individual snapshot hashes, and produces interactive charts and an AFC West gallery. The second historical view runs on scoped and attributed completed-game statistics. Selected original collectors and the manual Airflow fixture DAG are inspectable. The private installation, active calendars and authorizations, full production intake and live data remain separately maintained.

```mermaid
flowchart LR
    A["Fictional box scores"] --> B["Exact-decimal PPR ledger"]
    C["Fictional projections"] --> D["Matched player weeks"]
    B --> D
    D --> CH["QB, RB, WR, TE and FLEX charts"]
    E["Fictional plays"] --> R["Weekly report and target shares"]
    B --> R
    CH --> P["Unified dashboard and local visual outputs"]
    R --> P
```
