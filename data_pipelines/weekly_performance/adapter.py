"""Shared normalization and play attribution for weekly statistics."""
from collections import Counter

from .scoring import ValidationHold, dec


def team(value):
    return {'LA':'LAR','JAC':'JAX','WSH':'WAS'}.get(value,value)


def game_id(value):
    return '_'.join(team(part) for part in value.split('_'))


def position(value):
    return {'FB':'RB','PK':'K'}.get(value,value)


def number(row, key):
    if key not in row or row[key] in ('',None,'NA','NaN'):
        raise ValidationHold(f'Missing required {key}')
    return dec(row[key])


def active(play):
    return play.get('play_deleted') != '1' and play.get('play_type') != 'no_play'


def flag(play, field):
    return play.get(field) == '1'


def td_kind(play):
    if not flag(play,'touchdown') or not active(play):
        return None
    if flag(play,'own_kickoff_recovery_td') or play.get('field_goal_result') == 'blocked':
        return 'unsupported'
    if flag(play,'punt_blocked'):
        if not active(play):
            return None  # A nullified punt cannot supply a block or touchdown.
        kicking, receiving = team(play.get('posteam')), team(play.get('defteam'))
        actor = play.get('td_player_id')
        if (not flag(play,'punt_attempt') or play.get('play_type') != 'punt' or
            not kicking or not receiving or kicking == receiving or
            {kicking, receiving} != {team(play.get('home_team')), team(play.get('away_team'))} or
            team(play.get('td_team')) != receiving or actor in (None, '', 'NA', 'NaN') or
            any(flag(play,k) for k in ('kickoff_attempt','extra_point_attempt','two_point_attempt',
                'field_goal_attempt','pass_touchdown','rush_touchdown','own_kickoff_recovery',
                'fumble','interception','lateral_return','lateral_recovery')) or
            any(play.get(f'fumbled_{i}_team') or
                (play.get(f'fumble_recovery_{i}_team') and team(play[f'fumble_recovery_{i}_team']) != receiving) or
                (play.get(f'fumble_recovery_{i}_player_id') and play[f'fumble_recovery_{i}_player_id'] != actor)
                for i in (1,2))):
            return 'unsupported'
        # nflverse can omit recovery fields/return_touchdown for this event;
        # the credited TD actor/team, score transition and team totals must agree.
        return 'special'
    if flag(play,'kickoff_attempt') or flag(play,'punt_attempt'):
        if any(flag(play,k) for k in ('pass_touchdown','rush_touchdown')):
            return 'unsupported'  # A fake is a scrimmage play, not an actual return.
        return 'special'
    if team(play['td_team']) == team(play['defteam']) and (flag(play,'fumble') or flag(play,'interception')):
        return 'defensive'
    if team(play['td_team']) == team(play['posteam']):
        return 'offensive'
    return 'unsupported'


def offensive_recovery_td(play, gsis, code):
    """A scrimmage TD credited to the recoverer of a teammate's fumble."""
    return (td_kind(play) == 'offensive' and flag(play,'fumble') and
            play.get('td_player_id') == gsis and team(play.get('td_team')) == code and
            not any(flag(play,k) for k in ('pass_touchdown','rush_touchdown','return_touchdown',
                'kickoff_attempt','punt_attempt','field_goal_attempt','extra_point_attempt',
                'two_point_attempt','lateral_return','lateral_recovery','interception')) and
            any(team(play.get(f'fumbled_{i}_team')) == code and
                play.get(f'fumbled_{i}_player_id') not in (None,'','NA','NaN',gsis) and
                team(play.get(f'fumble_recovery_{i}_team')) == code and
                play.get(f'fumble_recovery_{i}_player_id') == gsis for i in (1,2)))


def validate_blocked_punt_td(play, previous):
    """Certify six points for the receiving team and none for the kicking team."""
    validate_dst_td_score(play, previous, 'blocked-punt TD')


def validate_dst_td_score(play, previous, event):
    """Reconcile the scoring side's six-point change with both score representations."""
    if previous is None:
        raise ValidationHold(f'{event} has no preceding score evidence')
    scoring = team(play['defteam'])
    side = 'home' if scoring == team(play['home_team']) else 'away'
    other = 'away' if side == 'home' else 'home'
    if (number(play,'defteam_score_post')-number(play,'defteam_score') != 6 or
        number(play,'posteam_score_post') != number(play,'posteam_score') or
        number(play,f'total_{side}_score')-number(previous,f'total_{side}_score') != 6 or
        number(play,f'total_{other}_score') != number(previous,f'total_{other}_score') or
        number(play,'defteam_score') != number(previous,f'total_{side}_score') or
        number(play,'posteam_score') != number(previous,f'total_{other}_score') or
        number(play,'defteam_score_post') != number(play,f'total_{side}_score') or
        number(play,'posteam_score_post') != number(play,f'total_{other}_score')):
        raise ValidationHold(f'{event} score progression mismatch')


def recovery_td_slots(play, code):
    """Match the credited TD actor to an explicit recovery slot."""
    actor = play.get('td_player_id')
    if not actor or actor in ('NA', 'NaN'):
        return []
    return [slot for slot in (1, 2) if team(play.get(f'fumble_recovery_{slot}_team')) == code
            and play.get(f'fumble_recovery_{slot}_player_id') == actor and play.get(f'fumbled_{slot}_team')]


def kickoff_fumble_tds(plays, code, row, players, gid):
    """Certify kick-unit TDs reported in the fumble-recovery stat lane."""
    certified = {}
    for index, play in enumerate(plays):
        if not (flag(play, 'kickoff_attempt') and flag(play, 'fumble') and
                td_kind(play) == 'special' and team(play['td_team']) == code):
            continue
        receiving = team(play.get('return_team'))
        slots = recovery_td_slots(play, code)
        if (play.get('play_type') != 'kickoff' or not flag(play, 'special_teams_play')
                or not flag(play, 'fumble_lost') or not flag(play, 'return_touchdown')
                or receiving != team(row['opponent_team']) or receiving == code
                or team(play['posteam']) != receiving or team(play['defteam']) != code
                or {receiving, code} != {team(play['home_team']), team(play['away_team'])}
                or any(flag(play, field) for field in (
                    'own_kickoff_recovery', 'interception', 'lateral_return', 'lateral_recovery',
                    'two_point_attempt', 'touchback', 'kickoff_fair_catch', 'kickoff_downed', 'kickoff_out_of_bounds'))
                or len(slots) != 1 or team(play.get(f'fumbled_{slots[0]}_team')) != receiving
                or play.get(f'fumbled_{slots[0]}_player_id') in (None, '', 'NA', 'NaN', play['td_player_id'])
                or any(play.get(f'{prefix}_{3 - slots[0]}_team') for prefix in ('fumbled', 'fumble_recovery'))):
            raise ValidationHold('kickoff fumble TD requires exact opponent recovery and scoring-team evidence')
        validate_dst_td_score(play, plays[index - 1] if index else None, 'kickoff fumble TD')
        certified[play['play_id']] = play['td_player_id']

    if certified:
        recovery_totals = Counter(play['td_player_id'] for play in plays if
                                  td_kind(play) is not None and flag(play, 'fumble') and
                                  team(play['td_team']) == code and recovery_td_slots(play, code))
        if number(row, 'fumble_recovery_tds') != sum(recovery_totals.values()) or any(
                (gid, code, actor) not in players or
                number(players[gid, code, actor], 'fumble_recovery_tds') != recovery_totals[actor]
                for actor in set(certified.values())):
            raise ValidationHold('kickoff fumble TD scorer/team recovery-touchdown totals disagree')
    return set(certified)
