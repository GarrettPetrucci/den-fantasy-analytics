"""DST event eligibility, certified conversion returns and actionable holds."""
import re
from .adapter import active, flag, number, td_kind, team
from .scoring import ValidationHold


class DSTEventHold(ValidationHold):
    def __init__(self, events):
        super().__init__('rare DST scoring/PA event policy requires review')
        self.events = events


def review(play, event_type, missing):
    scorer = (team(play.get('td_team')) if flag(play,'touchdown') else
              team(play.get('defteam')) if event_type in ('defensive_conversion_return','ordinary_safety_score_conflict') else None)
    return dict(game_id=play.get('game_id'), play_id=play.get('play_id'),
                event_type=event_type, affected_teams=[team(play.get('home_team')), team(play.get('away_team'))],
                scoring_team=scorer, missing_policy_or_evidence=missing)


def conversion_candidate(p):
    return (flag(p,'defensive_two_point_conv') or flag(p,'defensive_extra_point_conv') or
            p.get('two_point_conv_result') == 'return')


def conversion_return(p, previous):
    """Certify one two-point return from try context and independent score views.

    Flag names do not determine the original try type. NFL feeds can mark a PAT
    return defensive_two_point_conv. Multiple success indicators name one event.
    """
    if p.get('play_deleted') == '1' or not conversion_candidate(p):
        return False
    if not active(p):
        if (number(p,'posteam_score_post') != number(p,'posteam_score') or
                number(p,'defteam_score_post') != number(p,'defteam_score')):
            raise ValidationHold('nullified conversion has a score transition')
        return False
    offense, defense = team(p.get('posteam')), team(p.get('defteam'))
    pat, two = flag(p,'extra_point_attempt'), flag(p,'two_point_attempt')
    if (previous is None or not offense or not defense or offense == defense or
        {offense,defense} != {team(p.get('home_team')),team(p.get('away_team'))} or pat == two or
        (pat and (p.get('play_type') != 'extra_point' or p.get('extra_point_result') not in ('blocked','failed','aborted'))) or
        (two and (p.get('play_type') not in ('pass','run') or p.get('two_point_conv_result') not in ('return','','NA') or
                  p.get('extra_point_result') not in ('','NA',None))) or
        p.get('two_point_conv_result') in ('success','failure','safety') or
        any(flag(p,k) for k in ('touchdown','safety','pass_touchdown','rush_touchdown','return_touchdown',
            'kickoff_attempt','punt_attempt','punt_blocked','field_goal_attempt','own_kickoff_recovery_td')) or
        p.get('field_goal_result') == 'blocked' or p.get('two_point_conv_result') == 'safety'):
        raise ValidationHold('conversion requires consistent PAT/two-point context and no TD/safety/other kick')
    side = 'home' if defense == team(p['home_team']) else 'away'
    other = 'away' if side == 'home' else 'home'
    if (number(p,'defteam_score_post')-number(p,'defteam_score') != 2 or
        number(p,'posteam_score_post') != number(p,'posteam_score') or
        number(p,'defteam_score') != number(previous,f'total_{side}_score') or
        number(p,'posteam_score') != number(previous,f'total_{other}_score') or
        number(p,'defteam_score_post') != number(p,f'total_{side}_score') or
        number(p,'posteam_score_post') != number(p,f'total_{other}_score')):
        raise ValidationHold('conversion score evidence must show exactly two points to the defense and zero to offense')
    return True


def conversion_events(plays):
    retained = [p for p in plays if p.get('play_deleted') != '1']
    return [p for i,p in enumerate(retained) if conversion_return(p,retained[i-1] if i else None)]


def ordinary_scoreless_context(p):
    """Require explicit ordinary-play context; absent evidence is not a zero."""
    if not active(p) or p.get('play_deleted')!='0' or p.get('play_type') not in ('pass','run'):
        return False
    offense,defense=team(p.get('posteam')),team(p.get('defteam'))
    if not offense or not defense or offense==defense or {offense,defense}!={team(p.get('home_team')),team(p.get('away_team'))}:
        return False
    if any(p.get(k)!='0' for k in ('extra_point_attempt','two_point_attempt','touchdown','safety','fumble_out_of_bounds')):
        return False
    try:
        home=number(p,'posteam_score_post') if offense==team(p['home_team']) else number(p,'defteam_score_post')
        away=number(p,'posteam_score_post') if offense==team(p['away_team']) else number(p,'defteam_score_post')
        return (number(p,'posteam_score_post')==number(p,'posteam_score') and
                number(p,'defteam_score_post')==number(p,'defteam_score') and
                home==number(p,'total_home_score') and away==number(p,'total_away_score'))
    except ValidationHold:
        return False


def confirmed_opponent_recovery(p, code, player_id, player_rows, team_rows):
    """The new interpretations require exact-GSIS player and team counter agreement."""
    if player_rows is None or team_rows is None:return False
    def selected(r):
        return (r.get('season')==p.get('season') and r.get('week')==p.get('week') and
                r.get('season_type')=='REG' and r.get('game_id')==p.get('game_id') and team(r.get('team'))==code)
    players=[r for r in player_rows if selected(r)];teams=[r for r in team_rows if selected(r)]
    actor=[r for r in players if r.get('player_id')==player_id]
    if len(teams)!=1 or len(actor)!=1 or len({r.get('player_id') for r in players})!=len(players):return False
    try:
        values=[number(r,'fumble_recovery_opp') for r in players];total=number(teams[0],'fumble_recovery_opp')
        return (all(v>=0 and v==v.to_integral_value() for v in values) and total==sum(values) and
                number(actor[0],'fumble_recovery_opp')>0)
    except ValidationHold:
        return False


def interception_return_fumble_recovered_by_offense(p, *, player_rows=None, team_rows=None):
    """One interception and one opponent recovery; retain aggregate OPP-REC basis.

    This does not create a second interception, a TD, or new points-allowed policy.
    Other offensive-unit recovery patterns remain subject to review.
    """
    if not ordinary_scoreless_context(p) or not all(flag(p,k) for k in ('interception','fumble','fumble_lost')):
        return False
    return (p.get('play_type')=='pass' and team(p.get('return_team'))==team(p['defteam']) and
            team(p.get('fumbled_1_team'))==team(p['defteam']) and
            team(p.get('fumble_recovery_1_team'))==team(p['posteam']) and
            bool(re.fullmatch(r'00-[0-9]{7}',p.get('interception_player_id') or '')) and
            p.get('fumbled_1_player_id')==p['interception_player_id'] and
            bool(re.fullmatch(r'00-[0-9]{7}',p.get('fumble_recovery_1_player_id') or '')) and
            p['fumble_recovery_1_player_id']!=p['interception_player_id'] and
            not any(p.get(k) for k in ('fumbled_2_team','fumbled_2_player_id','fumble_recovery_2_team','fumble_recovery_2_player_id')) and
            confirmed_opponent_recovery(p,team(p['posteam']),p['fumble_recovery_1_player_id'],player_rows,team_rows))


def terminal_recovery_beyond_two_slots(p, *, player_rows=None, team_rows=None):
    """Recognize a corroborated three-fumble lateral play whose CSV slots saturate.

    Text alone cannot supply credit. Require native loss/drive/lateral evidence,
    two matching own recoveries, a defensive GSIS participant, unchanged scores,
    an exact third terminal opponent recovery, and matching individual/team
    recovery counters. The adapter also reconciles the final event count.
    """
    if not ordinary_scoreless_context(p) or p.get('interception')!='0' or not all(flag(p,k) for k in ('fumble','fumble_lost','lateral_recovery')):
        return False
    if p.get('drive_end_transition')!='FUMBLE':return False
    offense,defense=team(p['posteam']),team(p['defteam'])
    description=p.get('desc') or ''
    fumbles=list(re.finditer(r'\bFUMBLES\b',description,re.I))
    recovered=list(re.finditer(r'\bRECOVERED by ([A-Z]{2,3})-(?:[0-9]+-)?([A-Za-z][A-Za-z.\x27-]*)\b',description,re.I))
    if len(fumbles)!=3 or len(recovered)!=3 or recovered[-1].start()<fumbles[-1].end():return False
    for index in (1,2):
        if (team(p.get(f'fumbled_{index}_team'))!=offense or
                team(p.get(f'fumble_recovery_{index}_team'))!=offense or
                team(recovered[index-1][1])!=offense or
                recovered[index-1][2]!=p.get(f'fumble_recovery_{index}_player_name') or
                not re.fullmatch(r'00-[0-9]{7}',p.get(f'fumbled_{index}_player_id') or '') or
                not re.fullmatch(r'00-[0-9]{7}',p.get(f'fumble_recovery_{index}_player_id') or '')):
            return False
    if team(recovered[-1][1])!=defense:return False
    name=recovered[-1][2]
    actors={p[prefix+'_player_id'] for prefix in ('forced_fumble_player_1','forced_fumble_player_2','solo_tackle_1','solo_tackle_2')
            if team(p.get(prefix+'_team'))==defense and p.get(prefix+'_player_name')==name and
               re.fullmatch(r'00-[0-9]{7}',p.get(prefix+'_player_id') or '')}
    return len(actors)==1 and confirmed_opponent_recovery(p,defense,next(iter(actors)),player_rows,team_rows)


def event_reviews(plays, *, player_rows=None, team_rows=None):
    """Inspect non-deleted events without equating a try return with a TD/safety.

    Either conversion flag supplies one candidate to certify, never two awards.
    Result strings also detect try safeties when the general safety flag is absent.
    """
    result = []
    for index,p in enumerate(plays):
        if p.get('play_deleted') == '1':
            continue
        if conversion_candidate(p):
            try:
                conversion_return(p,plays[index-1] if index else None)
            except ValidationHold as exc:
                result.append(review(p,'defensive_conversion_return',str(exc)))
        elif active(p) and (flag(p,'extra_point_attempt') or flag(p,'two_point_attempt')):
            try:
                unexplained = number(p,'defteam_score_post') != number(p,'defteam_score')
            except ValidationHold:
                unexplained = True
            if unexplained:
                result.append(review(p,'unattributed_try_score',
                    'Defensive try score lacks a successful conversion indicator; establish event and score attribution'))
        if ((flag(p,'safety') and (flag(p,'two_point_attempt') or flag(p,'extra_point_attempt'))) or
                p.get('extra_point_result') == 'safety' or p.get('two_point_conv_result') == 'safety'):
            result.append(review(p,'try_safety',
                'Den one-point try-safety fantasy credit and points-allowed policy; verify NFL score transition'))
        elif flag(p,'safety'):
            try:
                consistent = (team(p.get('posteam')) != team(p.get('defteam')) and
                    {team(p.get('posteam')),team(p.get('defteam'))} == {team(p.get('home_team')),team(p.get('away_team'))} and
                    number(p,'defteam_score_post')-number(p,'defteam_score') == 2 and
                    number(p,'posteam_score_post') == number(p,'posteam_score'))
            except ValidationHold:
                consistent = False
            if not consistent:
                result.append(review(p,'ordinary_safety_score_conflict',
                    'Two points to the defense, none to the offense, and consistent team attribution are required'))
        if active(p):
            kicks = sum(flag(p,k) or p.get(result_field) == 'blocked' for k,result_field in
                (('punt_attempt','_none'),('field_goal_attempt','field_goal_result'),('extra_point_attempt','extra_point_result')))
            if kicks > 1 or (flag(p,'kickoff_attempt') and kicks):
                result.append(review(p,'contradictory_kick_types',
                    'Establish the single actual kick type; contradictory kick flags cannot certify block or TD credit'))
        if flag(p,'touchdown') and td_kind(p) == 'unsupported':
            result.append(review(p,'unsupported_touchdown',
                'TD unit/team/recovery attribution and PA policy; blocked-FG/own-kickoff returns remain unapproved'))
        if active(p) and not flag(p,'kickoff_attempt') and not flag(p,'punt_attempt') and not interception_return_fumble_recovered_by_offense(p,player_rows=player_rows,team_rows=team_rows) and any(
                p.get(f'fumble_recovery_{i}_team') == p.get('posteam') and
                p.get(f'fumbled_{i}_team') == p.get('defteam') and
                p.get(f'fumble_recovery_{i}_team') for i in (1,2)):
            result.append(review(p,'offensive_recovery_of_opponent_fumble',
                'Den DST credit for a recovery by the offensive unit after an opponent turnover requires review'))
        if p.get('play_type') == 'no_play' and not flag(p,'safety') and any(
                flag(p,k) or p.get(k) == 'blocked' for k in
                ('touchdown','sack','interception','fumble','punt_blocked','field_goal_result','extra_point_result')):
            # Nullified stale event flags supply no credit. A score transition on
            # such a row is contradictory evidence, not permission to discard a score.
            try:
                changed = (number(p,'posteam_score_post') != number(p,'posteam_score') or
                           number(p,'defteam_score_post') != number(p,'defteam_score'))
            except ValidationHold:
                changed = True
            if changed:
                result.append(review(p,'nullified_event_score_conflict',
                    'A no_play row has missing/changed score evidence; establish whether the event stands'))
    return result


def unlocated_conversion_reviews(plays, rows):
    """A team conversion counter must not disappear when its PBP flags are absent."""
    result = []
    for row in rows:
        code = team(row['team'])
        if number(row,'def_2pt_made') and not any(
                team(p.get('defteam')) == code and p.get('play_deleted') != '1' and
                (flag(p,'defensive_two_point_conv') or flag(p,'defensive_extra_point_conv') or
                 p.get('two_point_conv_result') == 'return') for p in plays):
            result.append(dict(game_id=row['game_id'],play_id=None,event_type='unlocated_defensive_conversion',
                affected_teams=[code,team(row['opponent_team'])],scoring_team=code,
                missing_policy_or_evidence='Positive team def_2pt_made lacks PBP return evidence; obtain play/score attribution'))
    return result


def component_events(plays, code, *, player_rows=None, team_rows=None):
    """Nullified plays cannot credit stats; non-deleted penalty safeties survive."""
    live = [p for p in plays if active(p)]
    ordinary = [p for p in live if not flag(p,'extra_point_attempt') and not flag(p,'two_point_attempt')]
    retained = [p for p in plays if p.get('play_deleted') != '1']
    return dict(
        sacks=[p['play_id'] for p in ordinary if flag(p,'sack') and team(p['defteam']) == code],
        interceptions=[p['play_id'] for p in ordinary if flag(p,'interception') and team(p['defteam']) == code],
        safeties=[p['play_id'] for p in retained if flag(p,'safety') and team(p['defteam']) == code],
        blocked_kicks=[p['play_id'] for p in live if team(p['defteam']) == code and
                       (flag(p,'punt_blocked') or p.get('field_goal_result') == 'blocked' or p.get('extra_point_result') == 'blocked')],
        fumble_recoveries=[p['play_id'] for p in ordinary for i in (1,2)
            if team(p.get(f'fumble_recovery_{i}_team')) == code and p.get(f'fumbled_{i}_team') and
               team(p[f'fumbled_{i}_team']) != code] +
            [p['play_id'] for p in ordinary if team(p.get('defteam'))==code and terminal_recovery_beyond_two_slots(p,player_rows=player_rows,team_rows=team_rows)])
