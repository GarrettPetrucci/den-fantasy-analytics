"""One classifier for production reports and real-data AFC West QA."""
from .injury_common import POSITIONS
from .fantasy_relevance import MIN_PPR

RELEVANCE_POLICY = "episode_baseline_v4"

FANTASY_SECTIONS = ('major', 'notable', 'ongoing', 'expected_to_play')
FANTASY_POLICY = 'fantasy_first_v2'


def classify_fantasy_injury(position, role, baseline, current, *, new=False,
                            bye=False, has_game=True, hard_negative=False, current_week_evidence=True,
                            core_starter=False):
    """Current decisions only. Historical reports retain their saved classifier."""
    core_override = core_starter and current_week_evidence
    if position not in POSITIONS or not core_override and (baseline is None or baseline < MIN_PPR):
        return None, 'No saved projection baseline establishes 8 PPR relevance'
    if bye:
        return 'ongoing', 'Active/recent injury; team on BYE'
    if not hard_negative and has_game is True and (core_override or current is not None and current >= MIN_PPR):
        if not current_week_evidence:return None,'No supported current-week injury/practice or availability evidence'
        if core_override and (baseline is None or baseline < MIN_PPR or current is None or current < MIN_PPR):
            return 'expected_to_play', 'Validated current core starter and current-week evidence; minimum PPR override without hard contrary availability evidence'
        return 'expected_to_play', 'Current consensus >=8 PPR without hard contrary availability evidence'
    if not new:
        return 'ongoing', 'Earlier or unconfirmed-onset injury episode remains actionable'
    if role in {'QB1', 'RB1', 'TE1'} or role in {'WR1', 'WR2'} and baseline is not None and baseline >= 10:
        return 'major', 'New injury; qualifying pre-injury projection and primary depth role'
    # A new relevant injury must not vanish because pre-injury depth is missing.
    # Unknown depth is explicitly retained, never fabricated into a primary role.
    return 'notable', 'New injury; qualifying pre-injury projection; secondary or unconfirmed primary role'


def classify(position, order, projection):
    if position in {'K', 'DST'}:
        return 'EXCLUDED'
    if position not in POSITIONS:
        raise ValueError(f'Unknown position: {position}')
    section, _ = classify_fantasy_injury(position, f'{position}{order}' if order else None,
        projection, projection, new=True, hard_negative=True)
    return {'major':'MAJOR', 'notable':'NOTABLE'}.get(section, 'EXCLUDED')


def get_team_position_order(rows):
    """Distinct role slots ordered by points; equal projections use stable identity order.

    This tie-break makes QB1/RB2 boundaries deterministic, and is exposed in QA.
    Missing projections do not establish a fantasy role.
    """
    groups = {}
    output = {}
    for row in rows:
        groups.setdefault((row["team"], row["position"]), []).append(row)
    for members in groups.values():
        eligible = sorted((r for r in members if r["projection"] is not None), key=lambda r: (-r["projection"], r["key"]))
        for i, row in enumerate(eligible, 1):
            output[row["key"]] = i
    return output


def classify_rows(rows):
    orders = get_team_position_order(rows)
    return [dict(r, team_order=orders.get(r["key"]), team_role=f"{r['position']}{orders[r['key']]}" if r["key"] in orders else "Unknown",
                 classification=classify(r["position"], orders.get(r["key"]), r["projection"]),
                 relevance_policy=RELEVANCE_POLICY) for r in rows]


def episode_is_new(episode, event_week, report_week):
    onset = episode.get('initial_injury_week')
    # Use the established event-week boundary, not first_seen/article collection.
    return onset is not None and onset == event_week and onset < report_week
