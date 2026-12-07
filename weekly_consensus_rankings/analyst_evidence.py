"""Extracted staged Analyst evidence assembly with caller-supplied periods."""
from collections import Counter
from fractions import Fraction

IDENTITY = ("entity_id", "gsis_id", "espn_id", "name", "position", "team")
RANK = ("projection", "pos_rank", "ppr_rank", "flex_rank")

def require(ok, message):
    if not ok:
        raise ValueError(message)


def canon(team):
    return {"JAC": "JAX", "WSH": "WAS", "LA": "LAR"}.get(team, team)


def agrees(ranked, actual, *, current_team=False):
    return bool(ranked["entity_id"] and ranked["entity_id"] == actual["entity_id"]
                and ranked["position"] == actual["position"]
                and (not current_team or canon(ranked["team"]) == canon(actual["team"]))
                and (ranked["position"] == "DST" or bool(ranked["gsis_id"]))
                and all(not ranked[field] or not actual.get(field) or str(actual[field]) == str(ranked[field])
                        for field in ("gsis_id", "espn_id"))
                and (ranked["position"] == "DST" or ranked["gsis_id"] == actual.get("gsis_id")))


def exact(row):
    return Fraction(*map(int, row["exact"]))


def display_tier(player, policy):
    position = player["position"]
    if position in ("K", "DST"):
        return player["grades"][position]
    if player["ppr_rank"] > policy["focus_caps"][position]:
        return "F"
    score = Fraction(player["projection"])
    return next((tier for tier, limit in zip("ABC", policy["display_thresholds"][position])
                 if score >= Fraction(str(limit))), "D")


def metric_fact(metric, row, population, definition):
    counts = Counter(exact(r) for r in population)
    value = exact(row)
    higher = definition.get("direction", "higher") != "lower"
    ahead = sum(cs for v, cs in counts.items() if v > value) if higher else sum(cs for v, cs in counts.items() if v < value)
    require((row["rank"], row["tied"]) == (ahead + 1, counts[value] > 1),
            f"Bad {metric} rank or tie: {row['entity_id']}")
    return {"value": str(value), "rank": row["rank"], "tied": row["tied"], "population": len(population),
            "weeks": row["weeks"], "denominator": "admitted metric denominator",
            "definition": definition.get("definition", definition.get("meaning", metric))}


PRIMARY = {"QB": "pass_attempts", "RB": "carries", "WR": "targets", "TE": "targets", "K": "fga", "DST": "sacks"}


SECONDARY = {"QB": "carries", "RB": "targets", "WR": "target_share", "TE": "target_share", "K": "pata", "DST": "takeaways"}


USEFUL = {"QB": ("pass_attempts", "carries", "passing_yards"),
          "RB": ("carries", "targets", "red_zone_carries", "inside10_carries", "red_zone"),
          "WR": ("targets", "target_share", "red_zone_targets", "inside10_targets"),
          "TE": ("targets", "target_share", "red_zone_targets", "inside10_targets"),
          "K": ("fga", "pata", "fg", "fpts"),
          "DST": ("sacks", "takeaways", "points_allowed", "fpts")}


def assemble(blocks, ranked, history, usage_by, master_by, special_values, *, window, early_weeks):
    cohorts, special, comparison = (blocks[k] for k in ("cohorts6912", "special6913", "competition-evidence"))
    require(cohorts["window"] == special["window"] == window, "Comparison window differs")
    tables = {**cohorts["tables"], **special["tables"]}
    index = {(pos, metric): {row["entity_id"]: row for row in table}
             for pos, metrics in tables.items() for metric, table in metrics.items() if metric in USEFUL[pos]}
    output = {}
    for key, player in ranked.items():
        entity, pos = player["entity_id"], player["position"]
        historic = history[entity]
        master = master_by.get(entity)
        if pos == "DST":
            corroboration = "team defense"
        elif not master:
            corroboration = "absent" if entity else "unresolved"
        else:
            corroboration = ("provider conflict" if any(player[field] and master.get(field) and
                             str(player[field]) != master[field] for field in ("gsis_id", "espn_id")) else "present")
        package = {"binding": {k: player[k] for k in (*IDENTITY, *RANK)}, "tier": display_tier(player, blocks["tier-policy"]),
                   "master_check": corroboration, "weeks": [], "metrics": {}, "early": [], "recent": [],
                   "teams": {}, "peer": None, "reason": None, "family_checks": 0}
        output[key] = package
        block = special if pos in ("K", "DST") else cohorts
        card = block["players" if pos in ("K", "DST") else "cards"].get(entity)
        if not entity:
            package["reason"] = "Unresolved statistical identity"
        elif corroboration == "provider conflict":
            package["reason"] = "Current master provider ID conflicts with the frozen binding"
        elif not card or card.get("state", "observed") != "observed":
            package["reason"] = "No qualified comparison appearance"
        elif not agrees(player, card, current_team=True):
            package["reason"] = "Frozen player and comparison identity or team disagree"
        if package["reason"]:
            continue
        weeks = card["weeks"]
        require(weeks == sorted(set(weeks)) and set(weeks) <= set(window) and len(weeks) == card["games"],
                f"Wrong sample: {key}")
        if any(w not in historic or canon(historic[w]["team"]) != canon(player["team"]) for w in weeks):
            package["reason"] = "Recent scoring does not bind to every comparison appearance"
            continue
        games = [historic[w] for w in weeks]
        paired = [usage_by[entity].get((g["week"], g["game_id"])) for g in games]
        if pos not in ("K", "DST") and any(r is None for r in paired):
            package["reason"] = "Recent usage is missing for at least one observed game"
            continue
        package["weeks"] = weeks
        for metric in USEFUL[pos]:
            row = index.get((pos, metric), {}).get(entity)
            if not row:
                continue
            require(row["weeks"] == weeks and row["games"] == len(weeks) and agrees(player, row, current_team=False),
                    f"Metric sample or identity differs: {key} {metric}")
            definition = special["metrics"][pos][metric] if pos in ("K", "DST") else cohorts["metrics"][metric]
            fact = metric_fact(metric, row, tables[pos][metric], definition)
            if pos in ("K", "DST"):
                require(sum(special_values(game)[metric] for game in games) / len(games) == exact(row),
                        f"Special-teams metric denominator differs: {key} {metric}")
                fact["denominator"] = len(games)
            elif metric == "target_share":
                require(all(r["targets"] != "" and r["team_targets"] != "" for r in paired),
                        "Target share includes undefined inputs")
                denominator = sum(Fraction(r["team_targets"]) for r in paired)
                require(denominator and sum(Fraction(r["targets"]) for r in paired) / denominator == exact(row),
                        "Target share does not use pooled team targets")
                fact["denominator"] = int(denominator)
            elif metric != "red_zone":
                source = {"pass_attempts": "attempts"}.get(metric, metric)
                values = [Fraction(r[source]) for r in paired if r.get(source, "") != ""]
                if len(values) != len(games) or sum(values) / len(values) != exact(row):
                    continue
                fact["denominator"] = len(games)
            else:
                if any(r["red_zone_carries"] == "" or r["red_zone_targets"] == "" for r in paired):
                    continue
                require(sum(Fraction(r["red_zone_carries"]) + Fraction(r["red_zone_targets"])
                            for r in paired) / len(games) == exact(row), "Red-zone metric differs")
                fact["denominator"] = len(games)
            package["metrics"][metric] = fact
        if PRIMARY[pos] not in package["metrics"] or not any(
                Fraction(package["metrics"][m]["value"]) > 0 for m in (PRIMARY[pos], SECONDARY[pos])
                if m in package["metrics"]):
            package["reason"] = "No positive qualified primary or complementary opportunity"
            continue
        if pos not in ("K", "DST"):
            team = cohorts["teams"].get(canon(player["team"]), {})
            table = team.get("metrics", {}).get(PRIMARY[pos], {})
            row = next((r for r in table.get("list", []) if r["entity_id"] == entity and r["eligible"]), None)
            if row and team.get("games") and sorted(row["weeks"]) == weeks:
                rate = Fraction(*map(int, row["exact_total"])) / team["games"]
                require(abs(float(rate) - row["per_game"]) < 1e-8, "Team-game denominator differs")
                package["teams"] = {"rank": row["rank"], "rate": str(rate), "games": team["games"],
                                    "game_ids": team["game_ids"], "denominator": "completed team games"}
        package["recent"] = [game_facts(game, p, special_values) for game, p in zip(games, paired)]
        package["early"] = [game_facts(historic[w], None, special_values) for w in early_weeks
                            if w in historic and canon(historic[w]["team"]) == canon(player["team"])]
    for key, pkg in output.items():
        if pkg["reason"] or len(pkg["weeks"]) < 2:
            continue
        p = pkg["binding"]
        pos = p["position"]
        primary = PRIMARY[pos]
        matches = []
        for other in output.values():
            q = other["binding"]
            if (other["reason"] or q["entity_id"] == p["entity_id"] or pos != q["position"]
                    or pkg["weeks"] != other["weeks"]):
                continue
            distance = abs(q["pos_rank"] - p["pos_rank"])
            if distance <= 8 and primary in other["metrics"]:
                matches.append((distance, q["pos_rank"], q["entity_id"], other))
        if matches:
            _, _, _, other = min(matches, key=lambda item: item[:3])
            pkg["peer"] = {"binding": other["binding"], "weeks": other["weeks"], "metrics": {
                m: other["metrics"][m] for m in (primary, SECONDARY[pos])
                if m in other["metrics"] and m in pkg["metrics"]}}
    return output


def game_facts(game, usage, special_values):
    pos = game["position"]
    fields = {name: Fraction(item["points"]) for name, item in game["components"].items()}
    points = Fraction(game["points"])
    require(sum(fields.values()) == points, "Scoring components do not add to the ledger")
    extra = {}
    if pos in ("K", "DST"):
        extra = special_values(game)
    else:
        raw = game["raw"]
        source = {"QB": "attempts", "RB": "carries", "WR": "targets", "TE": "targets"}[pos]
        value = (usage or raw).get(source)
        if value is not None and value != "":
            extra["opportunity"] = Fraction(value)
    return {"week": game["week"], "game_id": game["game_id"], "points": str(points),
            "components": {name: str(number) for name, number in fields.items()},
            "measures": {name: str(number) for name, number in extra.items()}}
