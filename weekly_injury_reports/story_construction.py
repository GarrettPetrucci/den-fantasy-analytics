"""Build an injury episode from qualified claims, retaining previous evidence."""
from copy import deepcopy
import re

from .claim_validation import fingerprint, missing_questions
from .injury_common import normalize, now, player_key, timestamp
from .injury_semantics import injury_label, structured_event

def latest_status(case, report_week, as_of=None):
    """Historical builds exclude status changes recorded for a later report week."""
    updates = [u for u in case["status_updates"] if u["report_week"] <= report_week
               and (as_of is None or timestamp(u["effective_at"]) <= timestamp(as_of))]
    if not updates:
        return None
    current = deepcopy(max(updates, key=lambda u: (u["report_week"], timestamp(u["effective_at"]))))
    if current["status"] == "NEW" and report_week > case["initial_injury_week"] + 1:
        # Aging an unresolved case is lifecycle bookkeeping, not a new health claim.
        current["status"] = "ONGOING"
        current["lifecycle_basis"] = "Previously tracked unresolved case"
    return current


def identity(row, backend):
    for case in backend["cases"]:
        p = case["player"]
        if player_key(p["name"], p["team"], p["position"]) == row["key"]:
            return deepcopy(p)
    for observation in backend.get("observations", []):
        if player_key(observation.get("player_name", ""), observation.get("team", ""), observation.get("position", "")) == row["key"] and observation.get("player_id"):
            return {"id": observation["player_id"], "namespace": observation.get("player_id_namespace") or "nfl_profile_slug",
                    "name": row["name"], "team": row["team"], "position": row["position"]}
    return {"id": "den_" + fingerprint(row["key"])[:20], "namespace": "name_team_position",
            "name": row["name"], "team": row["team"], "position": row["position"]}


def field_value(fields, name, fallback):
    field = fields.get(name)
    if not field:
        return fallback
    if field["status"] == "conflicting":
        return field["text"]
    if name == "exited_game" and field["value"].lower() in {"true", "yes"}:
        return "Exited the game"
    if name == "injury_type" and field["value"].lower() in {"foot", "ankle", "hamstring", "knee", "shoulder", "groin", "wrist"}:
        return field["value"].capitalize() + " injury"
    if name == "expected_return" and re.search(r"\b(?:could|may|might|possible)\b", field.get("text", ""), re.I):
        return field["text"]
    return field["value"]


def make_case(row, claims, fields, context, game, backend, old=None, *, clock=now):
    """Complete supported current facts; retain previous evidence snapshots."""
    player = deepcopy(old["player"]) if old else identity(row, backend)
    event_week = old["initial_injury_week"] if old else context.event_week
    injury = field_value(fields, "injury_type", "Injury details not confirmed")
    body = field_value(fields, "body_part", "unconfirmed")
    case_id = old["case_id"] if old else f"{player['team'].lower()}_{player['id']}_{context.season}_w{event_week:02d}_{normalize(body)}"
    facts_ids = sorted({s for name, f in fields.items() if name in {"injury_type", "injury_event", "exited_game", "returned_to_game", "mechanism", "event_quarter"} for s in f["source_ids"]})
    if old:
        case = deepcopy(old)
        case["history"] = old.get("history", []) + [{k: v for k, v in old.items() if k != "history"}]
    else:
        returned = field_value(fields, "returned_to_game", "unknown")
        case = {"case_id": case_id, "player": player, "season": context.season, "initial_injury_week": event_week,
                "initial_injury_date": game["date"][:10], "event_type": fields["injury_event"]["value"],
                "facts": {"injury": injury, "date": game["date"][:10], "game": f"{game['away']} at {game['home']} / {game['date'][:10]}",
                    "body_part": body, "game_id": game["id"], "source_ids": facts_ids,
                    "game_exit": field_value(fields, "exited_game", "Exit details not reported"),
                    "return_status": "Returned to the game" if returned == "true" else "Did not return to the game" if returned == "false" else "Return not reported",
                    "returned": True if returned == "true" else False if returned == "false" else None,
                    "status_detail": field_value(fields, "initial_game_status", "Same-game status not reported"),
                    "mechanism": {"text": field_value(fields, "mechanism", "Mechanism not confirmed"), "source_ids": fields.get("mechanism", {}).get("source_ids", [])}},
                "observations": [], "status_updates": [], "history": [], "impacted_players": [], "team_context": [],
                "fantasy_takeaway": {"type": "analysis", "text": "Monitor the latest availability update.", "source_ids": facts_ids}}
    # The previous episode snapshot remains in history. Newly verified details
    # may complete current facts; conflicting fields stay explicit, never guessed.
    case['game_event']=structured_event(fields)
    for key,target in (('injury_type','injury'),('body_part','body_part'),('exited_game','game_exit'),('initial_game_status','status_detail')):
        if key in fields:
            case['facts'][target]=field_value(fields,key,'Not confirmed')
    case['facts']['injury']=injury_label(case['facts']['injury'])
    for key,target in (('event_quarter','occurred'),('event_time','exit_clock')):
        if key in fields:case['facts'][target]=field_value(fields,key,'Not confirmed')
    if 'returned_to_game' in fields:
        returned=normalize(str(field_value(fields,'returned_to_game','unknown')))
        case['facts'].update(returned=True if returned in {'true','yes'} else False if returned in {'false','no'} else None,
                             return_status='Returned to the game' if returned in {'true','yes'} else 'Did not return to the game' if returned in {'false','no'} else 'Return not confirmed')
    elif any(c.get('claim_type')=='returned_to_game' for c in [*claims,*(old.get('claims',[]) if old else [])]):
        case['facts'].update(returned=None,return_status='Return not confirmed')
    if 'mechanism' in fields:
        case['facts']['mechanism']={'text':field_value(fields,'mechanism','Mechanism not confirmed'),'source_ids':fields['mechanism']['source_ids']}
    case['facts']['source_ids']=list(dict.fromkeys([*case['facts']['source_ids'],*facts_ids]))
    previous = latest_status(case, context.report_week) if old else None
    status = "ONGOING" if old and event_week != context.event_week else "NEW"
    if previous and previous["status"] == "CLOSED":
        return case
    current_return_ids = {c["claim_id"] for c in claims if c["claim_type"] == "returning" and c["week"] == context.report_week}
    returning = fields.get("returning", {}) if current_return_ids.intersection(fields.get("returning", {}).get("claim_ids", [])) else {}
    closed = fields.get("closed", {})
    if returning.get("status") == "verified" and normalize(returning.get("value", "")) not in {"false", "no", "uncertain"}:
        status = "RETURNING"
    if closed.get("status") == "verified" and normalize(closed.get("value", "")) not in {"false", "no", "uncertain"}:
        status = "CLOSED"
    ids = sorted({s for f in fields.values() for s in f["source_ids"]}) or case["facts"]["source_ids"]
    update = {"report_week": context.report_week, "effective_at": clock(), "evidence_date_precision": "research_retrieval",
              "status": status, "text": field_value(fields, "latest_status", "No new confirmed availability update"),
              "source_ids": ids, "expected_return": field_value(fields, "expected_return", "No confirmed timetable")}
    dated_status = [c.get("effective_at") for c in claims if c["claim_id"] in fields.get("latest_status", {}).get("claim_ids", []) and c.get("effective_at")]
    if dated_status:
        update["source_date"] = max(d[:10] for d in dated_status)
    # Retrieval timestamps are explicitly labelled; no publication clock is invented.
    if not previous or any(previous.get(k) != update[k] for k in ("status", "text", "expected_return", "source_ids")):
        case["status_updates"].append(update)
    case.update(claims=list(claims), fields=fields, data_as_of=clock(), last_researched_at=clock(),
                research_status_reason={'missing_questions':missing_questions(fields,claims),'missing_fields':[k for k in ('injury_type','event_quarter','exited_game','returned_to_game','mechanism','latest_status','expected_return') if k not in fields], 'conflicting_fields':[k for k,v in fields.items() if v['status']=='conflicting']},
                first_researched_at=case.get("first_researched_at") or clock(),
                research_history=case.get("research_history", []) + [{"researched_at": clock(), "report_week": context.report_week, "claims": [c["claim_id"] for c in claims]}],
                review={"status": "pending", "reviewer": None, "reviewed_at": None}, automated=True)
    case["observations"] = list({fingerprint(o): o for o in [*case.get("observations", []), *({"kind": "researched_claim", "claim_id": c["claim_id"], "source_ids": c["source_ids"]} for c in claims)]}.values())
    if status == "CLOSED":
        case["closed_at"] = clock()
    return case
