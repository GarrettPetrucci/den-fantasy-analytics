# Engineering decisions and case studies

## From a lineup script to a scheduled platform

The first Python utility assembled the best full-PPR lineup from a completed week. Consensus rankings, target share, and injury reports added forward-looking context for lineup decisions. The project grew separate ingestion, scoring, identity, statistics, and presentation paths as those products began to share inputs.

Mini HQ grew out of the need to launch and monitor local producers, schedule selected work, and retain execution history through a Python/Tkinter application. It used SQLite, isolated Windows subprocesses and writer leases. This history explains why the later platform kept the producer boundary and filesystem locks while moving the scheduling clock and dependency management to a dedicated orchestrator. [Historical Mini HQ project](https://github.com/GarrettPetrucci/mini-hq-python-orchestrator)

Airflow first ran a synthetic Windows dispatch, then an authenticated frozen scoring replay and a shared statistics replay. The isolated dependency tests blocked statistics when prior scoring failed verification. A later supervised run authenticated seven live feeds across 14 final games and published 430 scoring rows, 375 player-game usage rows and 112 weekly defense-position rows. Both statistics products traced to the same new scoring generation. Six prior-week scoring CSVs and 453 ledger records matched the frozen reference after the scoring and identity fixes.

The production control plane moved to PostgreSQL 16 from the Airflow SQLite development backend. Migration checks verified the DAG inventory, 65 finite pilot occurrences, the writer pool, and 32 unchanged canonical artifact preimages. Hash-checked SQLite archives were kept for metadata rollback. Football publication recovery uses its own journals. The Mini HQ cutover disabled unattended overlap, verified cross-process exclusion and retained its manual route and run history. [Apache Airflow database guidance](https://airflow.apache.org/docs/apache-airflow/3.4.0/howto/set-up-database.html)

## Difficult cases and what changed

| Problem | Implemented response and evidence |
| --- | --- |
| **Wrong provider IDs and identical names** | Preserve the established UUID when verified GSIS and ESPN evidence corroborate it. Treat provider namespaces, season, effective date and game/roster context as part of the match. Retain a verified scoring row when an independent snap attribution remains unresolved and outside the required output scope. Synthetic regressions cover same-name players on different teams, ambiguous candidates and competing provider bindings. The registry rejects overlap and duplicate bindings before they can silently assign the wrong player. |
| **Staggered roster updates** | Qualify NFL roster observations by time and season before preferring them for team, status, jersey and corroborated position. Conflicting current assignments require dated official transaction and team roster evidence tied to the retained capture. In one reviewed transfer, those records and a verified ID bridge resolved a stale provider assignment without changing the player's UUID. The profile rollout authenticated an 878-player master and preserved established bindings. |
| **Expired signed download redirects and incomplete feeds** | Retry from the canonical release route so each attempt receives a fresh asset redirect. Bound attempts, enforce size and response completeness, and keep temporary signed URLs out of error summaries. Tests simulate expired signatures and incomplete responses. At the dataset level, cross-check schedules, results, play-by-play and weekly statistics. Hold missing or inconsistent coverage before publishing. |
| **Defensive scoring and lateral attribution** | A scoreless interception return with a subsequent fumble can produce an interception for one team and a legitimate opponent-fumble recovery for the other. Reconcile event order, recovery credit and official totals before scoring it. For laterals, preserve official passing, receiving and rushing yardage credit in their separate lanes and use play-by-play to identify the original credited target or carry. The statistics pilot retained six lateral plays in its coverage evidence and reproduced credited opportunities without approximating yardage from the play total. |
| **Partial publication and duplicate execution** | Commit scoring and shared statistics as separately verifiable stages. If a scoring commit survived an interruption, verify its exact intent and source lineage before resuming the two downstream statistics outputs. Preserve prior versions and reject competing writes with locks and expected-pointer checks. Tests for the public chart publisher inject a swap failure and verify restoration of the prior package. The private recovery path additionally uses durable journals and authenticated receipts. |
| **A delayed dashboard view** | Keep Rankings and Injuries as independent immutable snapshots. Publishing one view binds the exact hash of its companion. A private injury return-path run exercised two consumer branches and verified that each dashboard output preserved the same Rankings hash. |

## Selected scale and what it measures

| Measurement | Scope |
| --- | --- |
| 11 operation contracts | Private data producers and presentation jobs across weekly scoring, identities, consensus, injuries, usage, defense and dashboards |
| 430 scoring rows, 375 player-game usage rows, 112 weekly defense-position rows | One verified supervised week, with 128 season-to-date defense-position groups in the same readback |
| 878 player-master entries | One authenticated profile generation after the roster precedence rollout |
| 160 automated tests | Published portfolio release on synthetic data and isolated fixtures |

These are observed run and artifact counts. They describe separate verification scopes.
