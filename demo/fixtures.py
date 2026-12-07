"""Handwritten fictional players, teams, projections and receiving statistics."""
from decimal import Decimal

from data_pipelines.weekly_performance.scoring import OFFENSE, player_score

SEASON = 2026
WEEKS = [1, 2, 3]

# Each appearance gives projected points, catches, receiving yards, touchdowns
# and fumbles lost. None means the player did not appear that week.
PLAYERS = (
    ("demo-01", "Indigo Quill", "FOX", "WR", ((18, 8, 96, 1, 0), (17, 9, 110, 1, 0), (19, 7, 78, 1, 0))),
    ("demo-02", "Cedar Orbit", "OWS", "WR", ((17, 5, 66, 0, 0), (16, 7, 53, 0, 0), (17, 5, 76, 0, 0))),
    ("demo-03", "Rowan Kite", "STG", "WR", ((15, 7, 72, 1, 0), (15, 5, 92, 0, 0), (14, 5, 80, 0, 0))),
    ("demo-04", "Ash Meridian", "HER", "WR", ((13, 6, 66, 0, 0), None, (15, 8, 70, 1, 0))),
    ("demo-05", "River Vale", "FOX", "WR", ((13, 5, 58, 0, 0), (14, 6, 52, 1, 0), (12, 4, 46, 0, 0))),
    ("demo-06", "Sage Lantern", "OWS", "WR", ((12, 1, 6, 0, 0), (11, 2, 25, 0, 0), (13, 3, 44, 1, 0))),
    ("demo-07", "Briar North", "STG", "WR", ((11, 8, 100, 1, 0), (10, 4, 58, 0, 0), (11, 6, 88, 1, 0))),
    ("demo-08", "Hollis Drift", "HER", "WR", ((10, 4, 25, 0, 0), (9, 4, 60, 0, 0), (10, 3, 28, 0, 0))),
    ("demo-09", "Lumen Lake", "FOX", "WR", ((8, 4, 56, 0, 0), (9, 4, 56, 0, 0), (7, 4, 56, 0, 0))),
    ("demo-10", "Aster Stone", "OWS", "WR", ((8, 0, 0, 0, 0), (7, 0, 0, 0, 1), (8, 4, 37, 0, 0))),
    ("demo-11", "Harbor Flint", "STG", "WR", ((6, 3, 41, 0, 0), (8, 4, 68, 0, 0), (6, 4, 54, 0, 0))),
    ("demo-12", "Sky Marlow", "HER", "WR", ((5, 1, 7, 0, 0), (6, 3, 18, 0, 0), (5, 0, 0, 0, 0))),
    ("demo-13", "Reed Fable", "FOX", "TE", ((11, 6, 70, 1, 0), (10, 5, 44, 0, 0), (10, 4, 58, 0, 0))),
    ("demo-14", "Finch Grove", "OWS", "TE", ((9, 4, 61, 0, 0), (9, 5, 40, 0, 0), (8, 4, 55, 0, 0))),
    ("demo-15", "Fern Echo", "STG", "TE", ((8, 2, 20, 0, 0), (7, 2, 35, 0, 0), (8, 4, 30, 0, 0))),
    ("demo-16", "Winter Cove", "HER", "TE", ((5, 3, 39, 0, 0), (6, 4, 44, 0, 0), (6, 3, 28, 0, 0))),
)


def scored_appearances():
    for player_id, name, team, position, appearances in PLAYERS:
        for week, line in zip(WEEKS, appearances, strict=True):
            if line is None:
                continue
            projected, catches, yards, touchdowns, fumbles = line
            stats = dict.fromkeys(OFFENSE, 0)
            stats.update(rec_rec=catches, rec_yds=yards, rec_td=touchdowns, fumble_lost=fumbles)
            actual, ledger = player_score(stats)
            yield {
                "player_id": player_id, "name": name, "team": team, "position": position,
                "week": week, "projected": Decimal(projected), "actual": actual, "ledger": ledger,
            }


def target_plays():
    receivers = [("demo-01", y) for y in (56, 37, 25, 18, 11, 9, 4)]
    receivers += [("demo-05", y) for y in (70, 37, 22, 17, 12, 8)]
    receivers += [("demo-13", y) for y in (65, 52, 29, 19, 7)]
    return [
        {
            "game_id": "2026_01_OWS_FOX", "posteam": "FOX", "defteam": "OWS",
            "week": "1", "play_id": str(index), "play_type": "pass",
            "pass_attempt": "1", "receiver_player_id": receiver, "yardline_100": str(yardline),
        }
        for index, (receiver, yardline) in enumerate(receivers, start=1)
    ]
