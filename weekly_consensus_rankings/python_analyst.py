"""Argument selection, factual fallback and validation from the staged Python Analyst."""
from collections import Counter
from fractions import Fraction
from hashlib import sha256
import json
import re

from .analyst_evidence import PRIMARY, SECONDARY, require


def sha(raw):
    return sha256(raw).hexdigest()


def encode(value):
    return json.dumps(value, sort_keys=True, allow_nan=False).encode("utf-8")


def fmt(value):
    return f"{float(value):.2f}".rstrip("0").rstrip(".")


def sample(weeks):
    return "W" + "/".join(map(str, weeks))


def mean(values):
    return sum(values, Fraction()) / len(values)


POLICY = "3001-python-verified-analysis-1"


METRIC = {"pass_attempts": "pass attempts", "carries": "carries", "targets": "targets",
          "target_share": "team target share", "passing_yards": "passing yards",
          "red_zone_carries": "red-zone carries", "red_zone_targets": "red-zone targets",
          "inside10_carries": "carries inside the 10", "inside10_targets": "targets inside the 10",
          "fga": "field-goal attempts", "pata": "extra-point attempts", "sacks": "sacks",
          "takeaways": "takeaways", "points_allowed": "DST-charged points allowed"}


ROLE = {"QB": "passing volume", "RB": "rushing work", "WR": "receiving volume", "TE": "tight-end targets",
        "K": "field-goal chances", "DST": "pass-rush production"}


def points(games):
    return mean([Fraction(g["points"]) for g in games])


def value(metric):
    return Fraction(metric["value"])


def display_rate(metric, item):
    return fmt(value(item) * 100) + "%" if metric == "target_share" else fmt(value(item))


def membership(item):
    return f"{'tied ' if item['tied'] else ''}No. {item['rank']} of {item['population']}"


def top_tier(tier):
    return tier.startswith(("A", "S"))


def sentence_ceiling(tier):
    return 10 if top_tier(tier) else 7 if tier.startswith("B") else 5 if tier.startswith("C") else 3


def catalog(pkg):
    p = pkg["binding"]
    pos, weeks, m = p["position"], pkg["weeks"], pkg["metrics"]
    facts = {"metrics": m, "ranking": p, "sample": weeks}
    claims = {}

    def add(key, group, subject, score, text, refs, decision=None):
        claims[key] = dict(group=group, subject=subject, priority=score, text=text, refs=refs, decision=decision)

    def opportunity(metric, row):
        rate = display_rate(metric, row)
        if metric == "target_share":
            return f"{rate} of team targets in the observed games"
        return f"{rate} {METRIC[metric]} per appearance"

    recent, early = pkg["recent"], pkg["early"]
    primary, secondary = PRIMARY[pos], SECONDARY[pos]
    if not value(m[primary]) and secondary in m:
        primary = secondary
    metric = m[primary]
    add("role", "pro", "volume", 100,
        f"In {sample(weeks)}, the measured role averaged {opportunity(primary, metric)} "
        f"({membership(metric)} qualified {pos} entries).", ["metrics", "sample"])
    if secondary != primary and secondary in m and value(m[secondary]) > 0:
        alt = m[secondary]
        support = {
            "QB": "Those rushing chances provide a separate source of points alongside passing.",
            "RB": "Catches can return PPR points when rushing production is modest.",
            "WR": "That share describes how much of the passing game came his way.",
            "TE": "That share describes his place in the passing game.",
            "K": "Those are separate scoring chances from field goals.",
            "DST": "Takeaways add a scoring route alongside sacks.",
        }[pos]
        add("second_route", "pro", "secondary", 62 if pos in ("WR", "TE") else 72,
            f"The same sample supplied {opportunity(secondary, alt)}. {support}", ["metrics", "sample"])
    zone = {"RB": "red_zone_carries", "WR": "red_zone_targets", "TE": "red_zone_targets"}.get(pos)
    if zone in m and value(m[zone]) >= 1 and m[zone]["rank"] <= max(3, m[zone]["population"] / 3):
        close = "inside10_carries" if pos == "RB" else "inside10_targets"
        near = ""
        if close in m and value(m[close]) > 0:
            near = f" That included {display_rate(close, m[close])} {METRIC[close]} per appearance."
        add("scoring_zone", "pro", "zone", 76,
            f"The role included {opportunity(zone, m[zone])}, creating scoring chances.{near}", ["metrics"])
    team = pkg["teams"]
    if team and team["rank"] == 1 and metric["rank"] > 3 and primary == PRIMARY[pos]:
        facts["team"] = team
        add("team_standing", "pro", "team", 71,
            f"The player ranked first on {p['team']} in {METRIC[primary]} across {team['games']} completed team games. "
            "That is a team contribution result alongside the NFL rate per appearance.", ["team", "metrics"])

    n = len(recent)
    recent_points = points(recent)
    unit = "fantasy points" if pos in ("K", "DST") else "PPR points"
    facts["production"] = {"recent_weeks": weeks, "recent_per_appearance": str(recent_points),
                           "unit": unit, "early_weeks": [g["week"] for g in early]}
    if n == 1:
        add("one_game", "con", "sample", 110,
            f"Treat the workload and scoring as provisional because {sample(weeks)} is the only qualified recent appearance.",
            ["sample"],
            f"If a close choice depends on {ROLE[pos]} carrying over, favor the option with that role established over more games.")
    if n >= 2 and len(early) >= 3:
        before = points(early)
        earlier = sample([g["week"] for g in early])
        recent_games = sample(weeks)
        facts["production"]["early_per_appearance"] = str(before)
        role_field = PRIMARY[pos] if pos in ("K", "DST") else "opportunity"
        if all(role_field in g["measures"] for g in [*early, *recent]) and primary == PRIMARY[pos]:
            old_role = mean([Fraction(g["measures"][role_field]) for g in early])
            new_role = mean([Fraction(g["measures"][role_field]) for g in recent])
            facts["production"]["opportunity_split"] = {"metric": primary, "early": str(old_role), "recent": str(new_role)}
            if ((new_role > old_role and recent_points < before) or
                (new_role < old_role and recent_points > before)) and abs(recent_points - before) >= 2 and (
                    abs(new_role - old_role) >= max(Fraction(1, 2), old_role / 10)):
                role_up = new_role > old_role
                add("usage_scoring_split", "con", "production", 98,
                    f"{METRIC[primary].capitalize()} {'rose' if role_up else 'fell'} from {fmt(old_role)} to {fmt(new_role)} "
                    f"per appearance from {earlier} to {recent_games}, while {unit} moved from {fmt(before)} to {fmt(recent_points)}. "
                    + ("The workload held up better than the scoring." if role_up else
                       "The scoring improvement came with fewer of these opportunities."),
                    ["production"],
                    (f"If the alternatives show similar {ROLE[pos]}, give the better-supported scoring route more weight."
                     if role_up else
                     f"Favor a comparable option with steadier {ROLE[pos]} if the choice depends on the recent scoring gain continuing."))
        if abs(recent_points - before) >= 3:
            up = recent_points > before
            choices = {
                "QB": "Give this player the edge in a close choice if his documented passing volume exceeds the alternative’s and you need passing chances.",
                "RB": "If both backs have similar recent rushing work, favor the alternative with a stronger receiving route or better realized scoring.",
                "WR": "Use the measured targets when you need catch opportunities, and give a similarly involved receiver with better observed production a closer look.",
                "TE": "Give the measured tight-end target role priority over an alternative that needs a touchdown to contribute, while weighing the recent scoring drop against similarly involved options.",
                "K": "In a close kicker choice, weigh field-goal chances first if you want opportunities beyond extra points.",
                "DST": "If an alternative offers a similar pass rush, look for a stronger takeaway or points-allowed record before choosing between them.",
            }
            facts["production"]["decision_basis"] = f"Measured {ROLE[pos]} and historical scoring"
            add("scoring_change", "pro" if up else "con", "production", 49 if up else 78,
                f"Scoring averaged {fmt(recent_points)} {unit} per appearance in {recent_games}, "
                f"{'up' if up else 'down'} from {fmt(before)} in {earlier}.",
                ["production", "metrics"], None if up else choices[pos])
    if n >= 2:
        component = Counter()
        for game in recent:
            for name, amount in game["components"].items():
                component[name] += Fraction(amount)
        total = sum(Fraction(g["points"]) for g in recent)
        td = sum(amount for name, amount in component.items() if name.endswith(("_td", "_touchdowns")))
        if total > 0 and td > 0 and td / total >= Fraction(1, 3):
            facts["touchdowns"] = {"touchdown_points": str(td), "total": str(total), "weeks": weeks}
            add("td_concentration", "con", "touchdowns", 81,
                f"Touchdowns supplied {fmt(td)} of {fmt(total)} {unit} in the observed games. "
                f"The other scoring components supplied {fmt(total - td)} points across those appearances.",
                ["touchdowns"], "If two options have similar volume, prefer the one with stronger scoring evidence outside touchdowns.")
        if pos == "RB":
            receiving_fields = ("rec_yds", "rec_td", "rec_rec", "rec_2pt")
            receiving = sum(component[k] for k in receiving_fields)
            rushing = sum(component[k] for k in ("rush_yds", "rush_td", "rush_2pt"))
            facts["scoring_routes"] = {"rushing": str(rushing), "receiving": str(receiving), "games": n}
            if receiving / n >= 2 and rushing / n >= 2:
                add("rb_scoring_routes", "pro", "secondary", 79,
                    f"Rushing supplied {fmt(rushing / n)} PPR points per appearance and receiving supplied "
                    f"{fmt(receiving / n)}. Both contributed to the recent scores.", ["scoring_routes"])
            if early and len(early) >= 3:
                early_rec = mean([sum(Fraction(g["components"].get(k, 0)) for k in receiving_fields) for g in early])
                early_weeks = [g["week"] for g in early]
                if receiving / n - early_rec >= 2:
                    facts["scoring_routes"].update(early_receiving_per_appearance=str(early_rec), early_weeks=early_weeks)
                    add("receiving_improvement", "con", "secondary", 87,
                        f"Receiving rose from {fmt(early_rec)} PPR points per appearance in {sample(early_weeks)} "
                        f"to {fmt(receiving/n)} in {sample(weeks)}. Give that {n}-game improvement less weight than the established role.",
                        ["scoring_routes"],
                        "If you need dependable receiving production from this spot, favor a comparable back with catch volume established over more games.")
        if pos == "QB":
            cost = -component["pass_int"] - component["fumble_lost"]
            if cost >= 3:
                facts["turnovers"] = {"cost": str(cost), "weeks": weeks}
                add("turnover_cost", "con", "turnovers", 76,
                    f"Interceptions and lost fumbles cost {fmt(cost)} fantasy points across these appearances.",
                    ["turnovers"], "If another quarterback offers comparable passing chances, weigh the recorded turnover cost in that comparison.")

    peer = pkg["peer"]
    if peer and primary in peer["metrics"]:
        their = peer["metrics"][primary]
        q = peer["binding"]
        own_score, peer_score = value(metric), value(their)
        gap = abs(own_score - peer_score)
        if gap >= max(Fraction(1, 2), peer_score / 8):
            facts["peer"] = peer
            superior = own_score > peer_score
            rank_lower = q["pos_rank"] > p["pos_rank"]
            add("peer_case", "pro" if superior else "con", "peer", 73 if superior else (92 if rank_lower else 65),
                f"Against {q['name']} ({pos}{q['pos_rank']}) in the same observed weeks, the rates were "
                f"{display_rate(primary, metric)} and {display_rate(primary, their)} {METRIC[primary]} per appearance, respectively.",
                ["peer", "metrics", "sample"], None if superior else
                f"If you are choosing on {ROLE[pos]}, {q['name']} has the stronger measured case on that dimension.")
    forecast = Fraction(p["projection"])
    if n >= 2 and forecast - recent_points >= max(Fraction(3), forecast / 4):
        facts["production"]["saved_projection"] = str(forecast)
        add("projection_gap", "con", "production", 63,
            f"Recent scoring averaged {fmt(recent_points)} {unit} per appearance beside a {fmt(forecast)}-point published projection. "
            "The observed average and the published forecast describe different things.", ["production", "ranking"],
            "In a close choice, favor a comparable option with stronger measured scoring if you need more evidence behind the forecast.")

    if n >= 2 and not any(c["group"] == "con" for c in claims.values()):
        add("measured_limit", "con", "sample", 20,
            f"These {n} appearances describe recent opportunities, with limited evidence for how often the chances turn into points.",
            ["sample"], None)

    # Support-based outlooks apply when the sample yields a useful role but no eligible decision from the risks.
    if pos in ("WR", "TE") and "scoring_zone" in claims:
        add("receiving_and_zone", "outlook", "zone", 85,
            "In a close PPR choice, give this reception-and-red-zone role the edge over a touchdown-dependent option if you need more than one path to points.",
            ["metrics"])
    if pos == "RB" and "scoring_zone" in claims and "inside10_carries" in m and value(m["inside10_carries"]) > 0:
        add("inside10_outlook", "outlook", "zone", 85,
            "Use the documented inside-the-10 work to break a close rushing-role tie, and give the alternative’s catch volume more weight if you need receiving production.",
            ["metrics"])
    if secondary in m and value(m[secondary]) > 0 and pos in ("K", "DST"):
        add("special_outlook", "outlook", "secondary", 75,
            ("If the alternatives offer similar field-goal volume, use the documented extra-point opportunities to break the tie."
             if pos == "K" else
             "If the alternatives generate similar sack volume, weigh this defense’s documented takeaway production in the choice."),
            ["metrics"])
    add("generic_outlook", "outlook", "generic", 1,
        "Use the saved rank as context and look for stronger comparative evidence before moving the player up or down.",
        ["ranking"])
    return facts, claims


def sentences(text):
    return len(re.findall(r"(?<!No)[.!?](?:\s|$)", text))


def choose(pkg, claims):
    tier, n = pkg["tier"], len(pkg["weeks"])
    ceiling = sentence_ceiling(tier)
    pros = [("role", claims["role"]["text"])]
    risk = max((key for key, c in claims.items() if c["group"] == "con"), key=lambda k: claims[k]["priority"])
    cons = [(risk, claims[risk]["text"])]
    decision = claims[risk]["decision"]
    outlook_id = risk if decision else max((k for k, c in claims.items() if c["group"] == "outlook"),
                                           key=lambda k: claims[k]["priority"])
    outlook = decision or claims[outlook_id]["text"]
    if ceiling == 3 or n == 1:
        for i, text in enumerate([*map(lambda p: p[1], pros), cons[0][1], outlook]):
            if sentences(text) > 1:
                compact = re.split(r"(?<=[.!?])(?<!No\.)\s+", text, maxsplit=1)[0]
                if i == 0:
                    pros[0] = (pros[0][0], compact)
                elif i == 1:
                    cons[0] = (risk, compact)
                else:
                    outlook = compact
        return pros, cons, (outlook_id, outlook)
    used = {"volume", claims[risk]["subject"]}
    total = sum(sentences(t) for _, t in [*pros, *cons, (outlook_id, outlook)])
    order = sorted(claims, key=lambda k: -claims[k]["priority"])
    for key in order:
        option = claims[key]
        group, subject, text = option["group"], option["subject"], option["text"]
        if key == "role" or group == "outlook" or subject in used:
            continue
        destination, limit = (pros, 4 if top_tier(tier) else 2) if group == "pro" else (cons, 2 if top_tier(tier) else 1)
        if (group == "con" and option["priority"] < 72 or len(destination) >= limit
                or total + sentences(text) > ceiling):
            continue
        destination.append((key, text))
        used.add(subject)
        total += sentences(text)
    return pros, cons, (outlook_id, outlook)


def generate(evidence, meta, *, season, report_week, cutoff, window):
    book = {"schema_version": 1, "policy": POLICY, "season": season, "ranking_week": report_week,
            "actuals_through_game_week": cutoff, "calendar_window": window, "players": {}}
    proof = {}
    for key, pkg in evidence.items():
        p = pkg["binding"]
        if pkg["reason"]:
            facts = {"ranking": p, "missingness": pkg["reason"]}
            claims = {}
            pros = [("rank_only", f"The saved Week {report_week} consensus ranks this entry {p['position']}{p['pos_rank']} with a {p['projection']}-point projection.")]
            cons = [("qualified_missing", pkg["reason"] + ".")]
            outlook = ("abstain", "The qualified evidence does not support an individual lineup recommendation.")
            status, validation = "factual_fallback", "FACTUAL_FALLBACK"
        else:
            facts, claims = catalog(pkg)
            pros, cons, outlook = choose(pkg, claims)
            status, validation = "deterministic_validated", "PASS"
        argument, concern, conclusion = (" ".join(text for _, text in pros), " ".join(text for _, text in cons), outlook[1])
        book["players"][key] = {
            "key": key, "binding": p, "tier": pkg["tier"], "season": season, "ranking_week": report_week,
            "window": window, "weeks": pkg["weeks"], "games": len(pkg["weeks"]),
            "status": status, "validation": validation, "fallback_reason": pkg["reason"],
            "fingerprint": sha(encode(pkg)), "source_context": meta["comparison"],
            "argument": argument, "concern": concern, "outlook": conclusion,
            "narration": " ".join((argument, concern, conclusion)),
            "selected_claim_ids": [k for k, _ in [*pros, *cons, outlook]],
            "selected_facts": [{"text": claim, "definition": ("Authenticated weekly comparison or exact ledger"
                                if claim in claims else "Saved period ranking and evidence availability")}
                               for claim, _ in [*pros, *cons, outlook]],
        }
        proof[key] = {"facts": facts, "claims": claims, "pros": pros, "cons": cons, "outlook": outlook,
                      "sentences": sentences(book["players"][key]["narration"])}
    return book, proof


def validate(book, proof, packages, *, season, report_week, cutoff, window):
    require((book["season"], book["ranking_week"], book["actuals_through_game_week"]) == (season, report_week, cutoff),
            "Wrong analyst book period")
    rows = book["players"]
    require(set(rows) == set(packages) == set(proof), "Incomplete coverage")
    for key, row in rows.items():
        pkg, detail = packages[key], proof[key]
        require(row["fingerprint"] == sha(encode(pkg)) and row["binding"] == pkg["binding"],
                f"Changed identity or evidence: {key}")
        require(row["weeks"] == sorted(set(row["weeks"])) and set(row["weeks"]) <= set(window), "Cross-period sample")
        if pkg["reason"]:
            require(row["status"] == "factual_fallback" and not detail["claims"] and detail["outlook"][0] == "abstain",
                    "Unsupported fallback analysis")
            continue
        recent = pkg["recent"]
        require([g["week"] for g in recent] == row["weeks"] and all(g["week"] <= cutoff for g in pkg["early"]),
                "Inadmissible game")
        if len(row["weeks"]) == 1:
            require(detail["cons"][0][0] == "one_game" and "provisional" in row["concern"], "One-game qualifier missing")
        claims = detail["claims"]
        for k, text in [*detail["pros"], *detail["cons"], detail["outlook"]]:
            claim = claims[k]
            require(all(ref in detail["facts"] for ref in claim["refs"]) and text and (
                claim["text"].startswith(text) or (claim["decision"] or "").startswith(text)),
                f"Unsupported wording or unbound evidence: {key} {k}")
        if pkg["peer"]:
            require(pkg["peer"]["weeks"] == row["weeks"] and row["binding"]["position"] == pkg["peer"]["binding"]["position"]
                    and row["binding"]["entity_id"] != pkg["peer"]["binding"]["entity_id"], "Invalid direct peer")
        for fact in pkg["metrics"].values():
            require(fact["denominator"] > 0 and 1 <= fact["rank"] <= fact["population"] and fact["weeks"] == row["weeks"],
                    "Metric qualification differs")
        limit = sentence_ceiling(row["tier"])
        require(detail["sentences"] <= limit and all(row[k] for k in ("argument", "concern", "outlook")), "Depth or section failed")
        require(sum(1 for part in ("pros", "cons") for k, _ in detail[part] if k == detail["outlook"][0]) <= 1,
                "Outlook repeats multiple source sections")
