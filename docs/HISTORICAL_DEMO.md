# Historical Week 9 data eligibility

The historical edition reconstructs a descriptive board entering 2026 Reporting Week 9. The retained nflverse capture closed November 3 at 20:08:43 UTC for the four admitted files, after every Week 8 game was final and before the Week 9 opener on November 5 at 8:15 p.m. Eastern. The build verifies each named file against its retained SHA-256 and release URL, requires complete retained team coverage and final scores, and rejects a capture containing Week 9 results. The separate injury archive review found eligible phase records for Week 9 Wednesday and Saturday. Those records motivate the reporting period; their player status rows do not enter the distributed data.

| Material | Candidate treatment | Credit or restriction |
| --- | --- | --- |
| nflverse weekly player statistics and team statistics | Publish selected identifiers, public names, positions and player-game values needed for the independent baseline and matchup context. Team targets are denominators. Raw archives stay private. | CC BY 4.0, nflverse and nflfastR. The viewer lists source file URLs, UTC retrieval and SHA-256, and labels adaptation. [Player statistics](https://nflreadr.nflverse.com/reference/load_player_stats.html) · [Team statistics](https://nflreadr.nflverse.com/reference/load_team_stats.html) |
| nflverse schedule | Publish scoped scheduled opponents, kickoff timestamps, and completed game identifiers. Scores validate the boundary and are withheld from the exported records. No betting fields are selected. | CC BY 4.0, nflverse and schedule maintainer Lee Sharpe. [Schedule documentation](https://nflreadr.nflverse.com/reference/load_schedules.html) |
| nflverse weekly roster | Use observed Week 8 GSIS team and position only. The archive has no Week 9 roster and the viewer does not infer availability. Missing or conflicting team/position mappings are omitted. | CC BY 4.0, nflverse. The source URL and adapted fields are recorded on the data page. Provider IDs, headshot links, birth dates and other profile fields are excluded. [Weekly roster documentation](https://nflreadr.nflverse.com/reference/load_rosters_weekly.html) |
| DEN Fantasy transformations | Independent offense-only PPR, separate kicking points, competition ranking and defense-vs-position calculations. | Original project code remains MIT. Data and adaptations are separately attributed under CC BY 4.0. [nflverse licensing](https://github.com/nflverse#licensing) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| FantasyPros and Draft Sharks | Neither provider rows nor ranks, projection fields, averaged consensus values or proprietary derivative injury analysis appear in the historical package. | Existing fictional provider-shaped demo stays available for the original implementation. |
| NFL and team injury reports, ESPN/CBS reports and narrative evidence | Link to the NFL's Week 9 landing page and show two reporting-phase boundaries and scheduled-game counts. No raw reports, quotes, player-status tables, article summaries, case histories, injury-based ratings or beneficiary stories are redistributed. | No applicable redistribution grant was established for the retained captures. The publisher link is a week-level reference, with no guarantee that it preserves each phase. [NFL site terms](https://www.nfl.com/legal/terms/) |
| Snap counts, participation and charting | Show recorded carries, targets, pass attempts and target share from weekly statistics. Exclude FTN participation, PFR snap counts, event archives and role tags. | Dataset-specific rights and upstream terms may differ. The source reader never opens these files for this export. |
| Logos, portraits and private assets | Use text team abbreviations, the portfolio's neutral DF mark and individually reviewed Wikimedia Commons portraits in the historical Rankings view. The separate AFC West gallery uses authored fictional inputs. | The [image attribution manifest](../historical_demo/portraits/manifest.json) records individual credits and rights. Provider headshots, standalone team marks, private screenshots and recorded provider graphics stay outside the release. Historical photos may show uniforms or logos from earlier seasons. |

## Rankings and charts

Join weekly game rows by GSIS and regular-season game ID. Use a unique team and position in the retained Week 8 roster. Rank on the exact mean over the last four recorded same-position box-score appearances through Week 8, using one to three when fewer are available. A missing row or bye contributes no game. A recorded zero is a valid score. Kicker rows require at least one field-goal or extra-point attempt and use the original DEN kicking points. QB, RB, WR and TE use DEN offense-only full PPR with attributed scrimmage fumbles. Individual return and recovery touchdowns are excluded in this box-score-only edition. Team-defense scoring is outside the admitted inputs, so the DST position explains the gap without a ranking. FLEX pools RB, WR and TE. Exact ties share a competition rank before the next rank is skipped. Tier headers are rank bands.

Usage shows observed workloads and target share, leaving an empty denominator unavailable. Teammate comparisons require the same position, identical observed weeks, and the same retained team for every included appearance. Matchup context averages opposing position scoring and workload across the defense’s completed Weeks 5–8 games, including games with zero eligible position production.

The native QB, RB, WR, TE and FLEX charts match eligible Weeks 5–8 scoring with a per-game prior reference for each player. For a scored appearance, the reference averages two to four already completed qualifying appearances for that player and position. Same-week and later games are excluded; a scored appearance with insufficient prior history has no pair. Both displayed averages use the same matched appearances and the associated JSON lists every reference week and score. Native plot geometry, count-sensitive medians, labels, clipping, search, zoom and game inspection remain in use. The historical audience sees descriptive prior-game references, with no historical provider values or forward-lane availability filters.

### Offline review

Build the existing synthetic demo, stage its Pages output and add the historical edition.

~~~powershell
python -m product_demo.build
python -m product_demo.pages
python -m historical_demo.build --site build/pages
~~~

Open `build/pages/historical/index.html`. The committed reduced dataset builds offline. With an eligible retained source folder, `python -m historical_demo.build --export-from <archive>` recomputes and checks every published value without fetching anything.
