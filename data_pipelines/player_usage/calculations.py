"""Validated usage, PBP opportunities, snap bridges and 2001 reconciliation.

No file writes, collection or publication. Input evidence is supplied explicitly.
"""
from data_pipelines.shared.metrics import *
from data_pipelines.shared.validation import validate_games
from player_profiles.id_map import resolve

def usage_identity(ledger,gsis,explicit,season):
    """Resolve the permanent GSIS identity; absence is not a provider conflict."""
    entity=resolve(ledger,'gsis',gsis,season)
    if entity is None:return None,None
    espn={r['provider_id'] for r in ledger['bindings'] if r['provider']=='espn_athlete' and r['entity_id']==entity}
    if len(espn)>1:raise ValidationHold('Competing verified ESPN bindings: '+gsis)
    espn_id=next(iter(espn)) if espn else None
    if explicit and espn_id is None:
        if len(explicit)>1:raise ValidationHold('Competing unverified source ESPN claims: '+gsis)
        claimed_entity=resolve(ledger,'espn_athlete',next(iter(explicit)),season)
        if claimed_entity is not None and claimed_entity!=entity:raise ValidationHold('Source ESPN identity belongs to another permanent entity: '+gsis)
    if explicit and espn_id is not None and espn_id not in explicit:raise ValidationHold('Source ESPN IDs contradict verified FFP identity: '+gsis)
    return entity,espn_id


def scoped_snaps(inputs,snaps,ledger):
    """Consume authenticated 2001 attributions; do not perform another match."""
    import json
    from hashlib import sha256
    result={};observations=set()
    for resolution in getattr(inputs,'snap_identity_resolutions',()):
        scope=resolution['scope'];gsis=resolution['gsis_id']
        if resolution.get('status')!='verified' or resolution.get('method')!='verified_composite' or resolution.get('alias_ownership_changed') is not False:
            raise ValidationHold('Unverified scoped snap attribution')
        if scope['season']!=inputs.season or scope['week'] not in inputs.weeks or scope['provider']!='pfr':
            raise ValidationHold('Scoped snap attribution context mismatch')
        if resolve(ledger,'gsis',gsis,inputs.season)!=resolution['entity_id']:
            raise ValidationHold('Scoped snap attribution contradicts canonical GSIS')
        snap=snaps.get((scope['game_id'],scope['team'],scope['source_identifier']))
        if not snap or scope['source_sha256']!=inputs.manifest['files'][scope['file']]['sha256'] or sha256(json.dumps(snap,sort_keys=True).encode()).hexdigest()!=scope['observation_sha256']:
            raise ValidationHold('Scoped snap attribution does not match exact pinned observation')
        key=scope['game_id'],scope['team'],gsis
        observation=scope['game_id'],scope['team'],scope['source_identifier']
        if key in result or observation in observations:raise ValidationHold('Duplicate scoped snap attribution')
        observations.add(observation)
        result[key]=snap
    return result


def offensive_position(box_position, snap):
    """Use game-specific offensive role for a two-way player; never current team."""
    box = position(box_position)
    snap_pos = position(snap.get('position', '')) if snap else ''
    snap_pos = 'RB' if snap_pos == 'HB' else snap_pos
    if box not in POSITIONS and snap and number(snap, 'offense_snaps') > 0 and snap_pos in POSITIONS:
        return snap_pos, 'positive_offensive_snaps_game_role'
    return box, 'weekly_player_statistics'

def play_opportunities(play):
    """Initial credited target/carry only; lateral recipients get no new opportunity."""
    if not active(play) or flag(play, 'two_point_attempt'):
        return []
    result = []
    receiver = play.get('receiver_player_id')
    rusher = play.get('rusher_player_id')
    if flag(play, 'pass_attempt') and not flag(play, 'sack') and not flag(play, 'qb_spike') and receiver not in MISSING:
        result.append((receiver, 'targets'))
    if flag(play, 'rush_attempt') and not flag(play, 'sack') and rusher not in MISSING:
        result.append((rusher, 'carries'))
    return result

def window_counts(plays):
    counts = defaultdict(Counter)
    events, missing_yardline = [], []
    for play in plays:
        for gsis, metric in play_opportunities(play):
            key = game_id(play['game_id']), team(play['posteam']), gsis
            counts[key][metric] += 1
            yardline = play.get('yardline_100')
            if yardline in MISSING:
                missing_yardline.append(dict(game_id=key[0], team=key[1], gsis_id=gsis, play_id=play['play_id']))
                continue
            y = number(play, 'yardline_100')
            if not 0 <= y <= 100:
                raise ValidationHold('Invalid yardline_100')
            if y <= 20:
                counts[key]['red_zone_' + metric] += 1
            if y <= 10:
                counts[key]['inside10_' + metric] += 1
            events.append(dict(game_id=key[0], team=key[1], defense=team(play['defteam']),
                               gsis_id=gsis, week=int(play['week']), play_id=play['play_id'],
                               metric=metric, yardline_100=int(y)))
    return counts, events, missing_yardline

def calculate(inputs, *, compatibility=None):
    sources=inputs
    ledger=inputs.identity
    SEASON,WEEKS=inputs.season,inputs.weeks
    rows = [r for r in sources.rows(f'stats_player_week_{SEASON}.csv') if selected(r,season=SEASON,weeks=WEEKS)]
    raw_players = unique(rows, lambda r: (game_id(r['game_id']), team(r['team']), r['player_id']), 'player game')
    raw_teams = unique([r for r in sources.rows(f'stats_team_week_{SEASON}.csv') if selected(r,season=SEASON,weeks=WEEKS)],
                       lambda r: (game_id(r['game_id']), team(r['team'])), 'team game')
    plays = [r for r in sources.rows(f'pbp_{SEASON}.csv.gz') if selected(r,season=SEASON,weeks=WEEKS)]
    schedules = sources.rows('schedules.csv')
    games, coverage = validate_games(schedules, plays, raw_teams,season=SEASON,weeks=WEEKS)
    team_meta = defaultdict(list)
    for r in sources.rows('teams.csv'):
        team_meta[team(r['team_abbr'])].append(r)
    team_identities = []
    for code in sorted({team(g[f]) for g in games.values() for f in ('home_team','away_team')}):
        ids = {r['team_id'] for r in team_meta[code] if r['team_id'] not in MISSING}
        if len(ids) != 1:
            raise ValidationHold('No unique explicit nflverse team identifier: ' + code)
        team_identities.append(dict(team=code, nflverse_team_id=next(iter(ids)),
                                    source_abbreviations=sorted({r['team_abbr'] for r in team_meta[code]})))
    if set(raw_teams) != {(gid, team(g[f])) for gid, g in games.items() for f in ('home_team', 'away_team')}:
        raise ValidationHold('Unexpected team statistics game')
    discrepancies = []
    for (gid, code), row in raw_teams.items():
        people = [p for (g, t, _), p in raw_players.items() if (g, t) == (gid, code)]
        for field in BOX_FIELDS:
            actual, expected = sum((number(p, field) for p in people), ZERO), number(row, field)
            if actual != expected:
                discrepancies.append(dict(kind='player_team_totals', game_id=gid, team=code, field=field,
                                          player_sum=actual, team_total=expected))
    if discrepancies:
        raise ValidationHold('Player/team statistics do not reconcile; no statistical outputs built')
    counts, events, missing_yardline = window_counts(plays)
    by_game = defaultdict(list)
    for play in plays:
        gid = game_id(play['game_id'])
        by_game[gid].append(play)
        if play_opportunities(play) and {team(play['posteam']), team(play['defteam'])} != {team(games[gid]['home_team']), team(games[gid]['away_team'])}:
            raise ValidationHold('Opportunity offense/defense does not match scheduled game')
    if missing_yardline:
        raise ValidationHold('Missing field position for a supported opportunity')
    # Count coverage must agree before any derived field-position metric is released.
    for key in set(raw_players) | set(counts):
        for field in ('targets', 'carries'):
            expected = number(raw_players[key], field) if key in raw_players else ZERO
            actual = Decimal(counts[key][field])
            if expected != actual:
                discrepancies.append(dict(kind='pbp_opportunities', game_id=key[0], team=key[1], gsis_id=key[2],
                                          field=field, player_total=expected, pbp_total=actual))
    if discrepancies:
        raise ValidationHold('PBP target/carry definitions disagree with box; no derived outputs built')
    official_box_count = len(raw_players)
    # Reuse verified 2001 participation expansion rather than building a new zero-game pipeline.
    historical = []
    for week in WEEKS:
        for pos in POSITIONS:
            records = inputs.historical(week,pos)
            historical.extend(records)
            for old in records:
                key = game_id(old['game_id']), team(old['team']), old['gsis_id']
                if key in raw_players or not old['raw'].get('_snap_only'):
                    continue
                if key[0] not in games or old['week'] != int(games[key[0]]['week']):
                    raise ValidationHold('2001 zero-participation game context mismatch')
                old_raw = historical_raw(old)
                if any(number(old_raw, f) for f in BOX_FIELDS):
                    raise ValidationHold('Nonzero 2001 row absent from current box')
                raw_players[key] = dict(old_raw, season=str(SEASON), week=str(week), season_type='REG')
    player_meta = sources.rows('players.csv')
    roster = sources.rows(f'roster_{SEASON}.csv')
    gsis_pfr, pfr_gsis, gsis_espn = defaultdict(set), defaultdict(set), defaultdict(set)
    quarantined_pfr = getattr(inputs, 'quarantined_pfr', ())
    disputed_espn = getattr(inputs, 'disputed_espn_claims', ())
    for row in player_meta + roster:
        gsis = row.get('gsis_id')
        if gsis in MISSING:
            continue
        # Season roster provides active-era corroboration; retired metadata cannot join snaps.
        if row.get('last_season') and int(row['last_season']) < SEASON:
            continue
        if row.get('pfr_id') and row['pfr_id'] not in quarantined_pfr:
            gsis_pfr[gsis].add(row['pfr_id'])
            pfr_gsis[row['pfr_id']].add(gsis)
        if row.get('espn_id'):
            gsis_espn[gsis].add(row['espn_id'])
    snaps = unique([r for r in sources.rows(f'snap_counts_{SEASON}.csv') if selected(r, 'game_type',season=SEASON,weeks=WEEKS)],
                   lambda r: (game_id(r['game_id']), team(r['team']), r['pfr_player_id']), 'snap player/game')
    for (gid, code, _), snap in snaps.items():
        if gid not in games or code not in {team(games[gid]['home_team']), team(games[gid]['away_team'])} or team(snap['opponent']) == code:
            raise ValidationHold('Unexpected snap game/team')
        if {code, team(snap['opponent'])} != {team(games[gid]['home_team']), team(games[gid]['away_team'])} or snap['pfr_game_id'] != games[gid]['pfr']:
            raise ValidationHold('Snap opponent/game-ID mismatch')
    scoped=scoped_snaps(inputs,snaps,ledger)
    scoped_aliases={(gid,code,row['pfr_player_id']):gsis for (gid,code,gsis),row in scoped.items()}
    identity_rows, usage, missing_snaps, position_differences = [], [], [], []
    for (gid, code, gsis), row in sorted(raw_players.items()):
        metrics = numeric(row, BOX_FIELDS)
        metrics['scrimmage_fumbles_lost'] = sum((metrics[f] for f in ('sack_fumbles_lost', 'rushing_fumbles_lost', 'receiving_fumbles_lost')), ZERO)
        if not 0 <= metrics['scrimmage_fumbles_lost'] <= metrics['fumbles_lost_total']:
            raise ValidationHold('Scrimmage fumble components exceed all-phase total')
        metrics['offensive_recovery_tds'] = Decimal(sum(offensive_recovery_td(p, gsis, code) for p in by_game[gid]))
        if metrics['offensive_recovery_tds'] > metrics['fumble_recovery_tds']:
            raise ValidationHold('PBP offensive recovery touchdowns exceed player box')
        pos = position(row['position'])
        if pos not in POSITIONS and not any(metrics[f] for f in ('attempts', 'targets', 'carries', 'receptions')):
            continue
        game = games.get(gid)
        if not game or row['week'] != game['week'] or {code, team(row['opponent_team'])} != {team(game['home_team']), team(game['away_team'])}:
            raise ValidationHold('Player game/team/opponent/week mismatch')
        source_claims = gsis_espn.get(gsis, set())
        explicit = {espn for espn in source_claims if (int(row['week']),gsis,espn) not in disputed_espn}
        entity, espn_id = usage_identity(ledger,gsis,explicit,SEASON)
        if entity is None:
            identity_rows.append(dict(gsis_id=gsis, game_id=gid, team=code, status='unresolved', entity_id=None))
            continue
        pfrs = gsis_pfr.get(gsis, set())
        candidates = [p for p in pfrs if pfr_gsis[p] == {gsis}]
        pfr = candidates[0] if len(candidates) == 1 else None
        snap = snaps.get((gid, code, pfr)) if pfr else None
        snap_status = 'verified_explicit_pfr_bridge' if snap else 'unavailable_no_unique_pfr_bridge' if not pfr else 'unavailable_missing_player_snap_row'
        scoped_snap=scoped.get((gid,code,gsis))
        if scoped_snap:
            if snap is not None and snap!=scoped_snap:raise ValidationHold('Direct and scoped snap attributions conflict')
            pfr=scoped_snap['pfr_player_id'];snap=scoped_snap;snap_status='verified_game_scoped_composite'
        if snap:
            snap_pos = 'RB' if position(snap['position']) == 'HB' else position(snap['position'])
            if snap_pos != pos:
                position_differences.append(dict(game_id=gid, gsis_id=gsis, box_position=pos, snap_position=snap['position']))
            snap_count, snap_share = number(snap, 'offense_snaps'), number(snap, 'offense_pct')
            if snap_count < 0 or snap_count != snap_count.to_integral_value() or not 0 <= snap_share <= 1:
                raise ValidationHold('Invalid offensive snap count/share')
        else:
            snap_count, snap_share = None, None
            missing_snaps.append(dict(game_id=gid, team=code, gsis_id=gsis, pfr_id=pfr, reason=snap_status))
        pos, position_basis = offensive_position(row['position'], snap)
        target_denominator = number(raw_teams[gid, code], 'targets')
        values = {f: Decimal(counts[gid, code, gsis][f]) for f in WINDOW_FIELDS}
        r = dict(schema_version=1, season=SEASON, season_type='REG', week=int(row['week']), game_id=gid,
                 entity_id=entity, gsis_id=gsis, espn_id=espn_id, pfr_id=pfr, player_name=row['player_display_name'],
                 team=code, opponent_team=team(row['opponent_team']), position=pos, source_position=row['position'],
                 position_basis=position_basis,
                 statistics_basis='2001_verified_zero_statistics_and_positive_participation' if row.get('_snap_only') else 'nflverse_weekly_player_statistics',
                 **metrics, **values, target_share=ratio(metrics['targets'], target_denominator),
                 team_targets=target_denominator, source_target_share=number(row, 'target_share') if row.get('target_share') not in MISSING else None,
                 offense_snaps=snap_count, offense_snap_share=snap_share, snap_status=snap_status,
                 catch_rate=ratio(metrics['receptions'], metrics['targets']),
                 yards_per_target=ratio(metrics['receiving_yards'], metrics['targets']),
                 yards_per_reception=ratio(metrics['receiving_yards'], metrics['receptions']),
                 yards_per_carry=ratio(metrics['rushing_yards'], metrics['carries']),
                 passing_yards_per_attempt=ratio(metrics['passing_yards'], metrics['attempts']),
                 ppr_points=ppr(metrics), routes_run=None, route_participation=None,
                 route_status='unavailable_not_in_verified_sources', identity_status='verified_2002_registry' if espn_id else 'verified_2001_gsis_registry')
        if r['source_target_share'] is not None and r['target_share'] is not None and abs(r['source_target_share']-r['target_share']) > Decimal('0.000001'):
            discrepancies.append(dict(kind='source_target_share', game_id=gid, gsis_id=gsis,
                                      source=r['source_target_share'], calculated=r['target_share']))
        identity_rows.append(dict(gsis_id=gsis, game_id=gid, team=code, status='verified', entity_id=entity,
                                  espn_id=espn_id, source_espn_ids=sorted(source_claims), pfr_id=pfr,
                                  extra_source_aliases=sorted(source_claims-{espn_id})))
        usage.append(r)
    unresolved = [r for r in identity_rows if r['status'] != 'verified']
    if unresolved:
        raise ValidationHold('Unresolved player identities; no defensive aggregation released')
    # Compare exact overlapping metrics with 2001's already-authenticated ledgers.
    overlap_fields = BOX_FIELDS
    current = {(r['week'], r['game_id'], r['gsis_id']): r for r in usage}
    comparisons, historical_missing, historical_only = 0, [], []
    for week in WEEKS:
        for pos in POSITIONS:
            records = inputs.historical(week,pos)
            for old in records:
                key = week, game_id(old['game_id']), old['gsis_id']
                r = current.get(key)
                if r is None:
                    historical_only.append(dict(week=week, gsis_id=old['gsis_id'], game_id=old['game_id'],
                                                reason=old.get('participation'), raw_snap_only=old['raw'].get('_snap_only', False)))
                    continue
                if old['entity_id'] != r['entity_id'] or team(old['team']) != r['team'] or team(old['opponent']) != r['opponent_team']:
                    raise ValidationHold('2001/2002/player-game identity disagreement')
                if old['position'] != r['position']:
                    if compatibility is None:raise ValidationHold('2001/2002/player-game identity disagreement')
                    compatibility.reconcile_position(r,old)
                for field in overlap_fields:
                    if field not in old['raw']:
                        historical_missing.append(dict(week=week, gsis_id=r['gsis_id'], field=field))
                        continue
                    actual, saved = r[field], number(old['raw'], field)
                    comparisons += 1
                    if actual != saved:
                        discrepancies.append(dict(kind='2001_overlap', week=week, game_id=r['game_id'], gsis_id=r['gsis_id'], field=field, pilot=actual, saved=saved))
                comparisons += 1
                if compatibility is not None:
                    compatibility.reconcile_target_share(r,old)
                elif r['target_share'] != ratio(Decimal(old['raw']['targets']), Decimal(old['target_share_denominator'])):
                    discrepancies.append(dict(kind='2001_target_share', week=week, gsis_id=r['gsis_id']))
                old_values = numeric(historical_raw(old), BOX_FIELDS)
                old_values['offensive_recovery_tds'] = Decimal(old['statistics'].get('offensive_recovery_td', '0'))
                old_scrimmage = ppr(old_values)
                if r['ppr_points'] != old_scrimmage:
                    discrepancies.append(dict(kind='2001_scrimmage_ppr', week=week, gsis_id=r['gsis_id']))
                if Decimal(old['points']) != old_scrimmage:
                    discrepancies.append(dict(kind='2001_full_ppr_scope', week=week, gsis_id=r['gsis_id'],
                                              full_2001=Decimal(old['points']), scrimmage_pilot=r['ppr_points'],
                                              reason='2001 full scoring includes return touchdowns and all fumbles lost; pilot isolates scrimmage scoring'))
    snap_only = []
    for (gid, code, pfr), snap in snaps.items():
        if position(snap['position']) in POSITIONS and number(snap, 'offense_snaps') > 0:
            ids = set(pfr_gsis.get(pfr, set()))
            if (gid,code,pfr) in scoped_aliases:ids.add(scoped_aliases[gid,code,pfr])
            if len(ids) != 1 or (gid, code, next(iter(ids))) not in raw_players:
                snap_only.append(dict(game_id=gid, team=code, pfr_id=pfr, source_position=snap['position'],
                                      offense_snaps=number(snap, 'offense_snaps'), reason='not_in_player_box_population'))

    unexpected=[d for d in discrepancies if d['kind']!='2001_full_ppr_scope']
    if unexpected:
        error=ValidationHold('Unresolved statistical discrepancies: '+str(scalar(unexpected)))
        error.discrepancies=scalar(unexpected)
        raise error
    report=dict(season=SEASON,weeks=WEEKS,games=len(games),
        games_per_week=dict(Counter(int(g['week']) for g in games.values())),player_rows=len(usage),
        unique_players=len({r['gsis_id'] for r in usage}),positions=dict(Counter(r['position'] for r in usage)),
        official_player_team_comparisons=len(raw_teams)*len(BOX_FIELDS),pbp_target_carry_comparisons=official_box_count*2,
        historical_metric_comparisons=comparisons,historical_missing_fields=historical_missing,
        historical_rows_outside_box_population=historical_only,identity_unresolved=unresolved,
        missing_snaps=missing_snaps,position_differences=position_differences,
        teams_reconciled=len(team_identities),snap_only_rows_outside_population=snap_only,
        missing_yardline=missing_yardline,zero_statistics_rows_reused_from_2001=sum(bool(r.get('_snap_only')) for r in raw_players.values()),
        discrepancy_count=len(discrepancies),discrepancy_kinds=dict(Counter(r['kind'] for r in discrepancies)),
        lateral_plays=[dict(game_id=p['game_id'],play_id=p['play_id']) for p in plays if flag(p,'lateral_reception') or flag(p,'lateral_rush')],
        excluded_no_play=sum(not active(p) for p in plays),excluded_conversion_plays=sum(flag(p,'two_point_attempt') for p in plays))
    if compatibility is not None:report['historical_compatibility']=compatibility.report()
    return dict(usage=usage,games=games,coverage=coverage,events=events,identity_rows=identity_rows,
                team_identities=team_identities,discrepancies=discrepancies,validation=report)
