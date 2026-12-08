"""Cross-feed coverage probe extracted from the Windows readiness worker."""


def coverage(sources,season,week):
    """Coverage alone cannot authorize publication; the FFP gate follows."""
    selected=lambda name:[r for r in sources.rows(name) if r.get('season')==str(season) and r.get('week')==str(week)
                          and r.get('season_type','REG')=='REG' and r.get('game_type','REG')=='REG']
    games=selected('schedules.csv');expected={(g['game_id'],g[k]) for g in games for k in ('home_team','away_team')}
    player=selected(f'stats_player_week_{season}.csv');teams=selected(f'stats_team_week_{season}.csv')
    plays=selected(f'pbp_{season}.csv.gz');snaps=selected(f'snap_counts_{season}.csv')
    observed=lambda rows:{(r['game_id'],r['team']) for r in rows}
    missing={
        'team_statistics':sorted(expected-observed(teams)),
        'player_statistics':sorted(expected-observed(player)),
        'snap_team_games':sorted(expected-observed(snaps)),
        'play_by_play_games':sorted({g['game_id'] for g in games}-{r['game_id'] for r in plays}),
        'unfinished_games':[g['game_id'] for g in games if any(g.get(k) in ('','NA',None) for k in ('home_score','away_score'))]}
    counts={'scheduled_games':len(games),'final_score_games':len(games)-len(missing['unfinished_games']),
            'team_stat_rows':len(teams),'player_stat_rows':len(player),'pbp_rows':len(plays),'snap_rows':len(snaps),
            'expected_team_games':len(expected)}
    return {'counts':counts,'missing':missing,'coverage_complete':bool(games) and not any(missing.values())}
