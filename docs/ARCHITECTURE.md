# Architecture notes

## Working system

The working Den Fantasy system separates the completed game week used for actuals from the reporting period used for projections and injuries. Airflow runs the scheduled workflow, with PostgreSQL storing orchestration metadata. The Python launcher is the local entry point. Producer-specific validation determines whether a run can publish.

| Boundary | Inputs and decisions | Outputs |
| --- | --- | --- |
| Weekly actuals | Check nflverse game schedules, final scores, play-by-play, weekly statistics, snaps and identities. Hold incomplete games and unresolved scoring events. | Player and defense/special-teams scoring with component ledgers and lineage. |
| Identity | Bind permanent, namespaced entities to verified identifiers. Preserve timestamps and field-level evidence when provider records disagree or lack values. | A versioned registry, CSV exports and identifier mappings. |
| Usage and matchups | Derive game attribution, player opportunities and position groups from authenticated statistics and identity inputs. Sum counts before computing rolling rates. | Player-game and defense-position views with source lineage. |
| Rankings | Qualify provider snapshots for a reporting week and build consensus from saved inputs. Validate source coverage and retain source comparisons. | Versioned rankings and a rankings dashboard view. |
| Injuries | Seal independent intake before factual story preparation. Reconcile structured status with dated evidence. Optional local-model assistance is checked against the evidence. | Injury cases, report views and visual exports. Live acceptance is still in progress for documented lanes. |
| Presentation | Select approved producer artifacts and build chart and dashboard outputs. Coordinated and unified publications use their own commit and recovery mechanisms. | Static HTML, selected data views and immutable generations. |

## Offline portfolio path

The demo calls the scoring engine on fictional receiving statistics, matches appearances to fictional projections, and builds the weekly report and interactive charts. A separate synthetic play sample exercises the original credited-target, red-zone and inside-10 logic. Unit tests exercise aggregation by defensive opponent and offensive position. The bundled usage calculator also contains full-season completeness and identity gates, which would require a complete authenticated input set for a live run.

The public chart builder runs the existing layout, axis and routing code. It adapts the presentation to synthetic data and uses text team badges in place of distributed artwork. The snapshot omits the live launcher and collectors. The archived-roster adapter reads and validates local inputs, and its tests construct those inputs in temporary directories.

The chart publisher stages a complete package, verifies a replacement copy, then swaps the current directory while preserving the versioned copy. Tests inject a replacement failure and verify that the previous current publication is restored. This publisher’s rollback covers handled failures. The larger system also has journaled recovery for some publication workflows.
