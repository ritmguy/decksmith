"""Collection-aware upgrade planning.

Ranks every recommendation the engine can make against one budget, so a $3.14
combo completion competes directly with a $10.34 land instead of living in a
separate list. Cards already in the collection cost nothing and are always
considered first.

Impact is deliberately a small integer with a stated reason rather than a
tuned score. The point is that a recommendation can be argued with: every
number below decomposes into a sentence the user can disagree with.
"""
from __future__ import annotations

import sqlite3

from . import combos, manafix

# Impact is 0-10. Anchors, not magic numbers:
#   10  wins the game outright
#    8  a colour the deck genuinely cannot cast its spells without
#    6  an infinite engine that needs the right board
#    4  incremental consistency
IMPACT_WIN = 10
IMPACT_MANA_CRITICAL = 8
IMPACT_COMBO = 6
IMPACT_MANA = 5
IMPACT_MINOR = 3

WIN_MARKERS = ("win the game", "loses the game", "wins the game")


def _land_items(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    plan = manafix.plan(conn, deck_id)
    worst = max(plan["deficits"].values(), default=0)
    out = []
    for p in plan["picks"]:
        # A land covering both short colours in a two-colour deck is worth more
        # than one covering half the problem.
        impact = IMPACT_MANA_CRITICAL if worst >= 8 else IMPACT_MANA
        if len(p["produces"]) < len(plan["deficits"]):
            impact -= 1
        impact -= 1 if p["tapped"] >= 1.0 else 0
        out.append({
            "kind": "land", "add": p["name"], "price": p["price"],
            "owned": p["owned"], "impact": max(1, impact),
            # In words (first-look L3): "covers BW; deck is short 12 B, 5 W".
            "why": f"makes {manafix.colours(p['produces'])}; you're short "
                   f"{manafix.shortfall(plan['deficits'])}",
            "mode": plan["mode"],
        })
    return out


def _combo_items(conn: sqlite3.Connection, deck_id: int,
                 max_bracket: int | None) -> list[dict]:
    from . import formats
    # Brackets are Commander's (S11). `one_away` still computes a floor for a
    # Modern combo, and the pick carried "takes this deck to bracket 4" onto a
    # 60-card deck that has no bracket to take anywhere.
    cmdr = formats.get(conn.execute("SELECT format FROM deck WHERE id=?",
                                    (deck_id,)).fetchone()[0]).has_commander
    plan = combos.plan(conn, deck_id, max_bracket=max_bracket if cmdr else None,
                       limit=12, ceiling=cmdr)
    out = []
    for c in plan["picks"]:
        produces = (c["produces"] or "").lower()
        impact = IMPACT_WIN if any(m in produces for m in WIN_MARKERS) else IMPACT_COMBO
        # A line anchored on the commander is always available; one in the 99
        # needs both halves drawn.
        if c["anchor"] == "commander":
            impact += 1
        out.append({
            "kind": "combo", "add": c["add"], "price": c["price"],
            "owned": c["owned"], "impact": min(10, impact),
            # Cutting at a fixed width lands mid-word ("Near-infinite dama").
            # Produced features are `;`-separated, so cut on that boundary.
            "why": f"completes {c['pieces']} → {_features(c['produces'], 2)}",
            "bracket": c["bracket_floor"] if cmdr else None, "anchor": c["anchor"],
        })
    return out


def deck_slots(conn: sqlite3.Connection, deck_id: int, swaps: int = 5) -> tuple[int, bool]:
    """(additions available, whether they require cuts).

    A budget is not the only limit: a 95-card Commander deck has room for
    exactly five cards. Recommending eleven inside budget is still wrong.
    """
    # This used to bail out for any non-Commander format -- `if fmt !=
    # "commander": return swaps, True` -- so a constructed deck got no slot
    # accounting at all, on top of counting sideboard cards toward a hardcoded
    # 100. `formats.slots` knows both the right size and the right zones.
    from . import formats
    empty, _ = formats.slots(conn, deck_id)
    return (empty, False) if empty else (swaps, True)


def _features(produced: str | None, keep: int = 2) -> str:
    """First `keep` produced features, whole. Never a half word."""
    parts = [x.strip() for x in (produced or "").split(";") if x.strip()]
    if not parts:
        return "an unnamed combo"
    shown = "; ".join(parts[:keep])
    return shown + (f" (+{len(parts) - keep} more)" if len(parts) > keep else "")


def plan(conn: sqlite3.Connection, deck_id: int,
                 budget: float | None = None,
                 max_bracket: int | None = None,
                 slots: int | None = None) -> dict:
    """Best use of a budget across every recommendation the engine makes.

    Ranked by impact per dollar. Owned cards sort first at any budget, because
    a free upgrade is strictly better than a paid one of equal impact -- the
    single most useful thing a collection unlocks.
    """
    items = _land_items(conn, deck_id) + _combo_items(conn, deck_id, max_bracket)
    # De-duplicate: the same card can complete several combos.
    seen, unique = set(), []
    for it in items:
        key = (it["kind"], it["add"])
        if key in seen:
            continue
        seen.add(key)
        it["cost"] = 0.0 if it["owned"] else (it["price"] or 0.0)
        unique.append(it)
    items = unique

    avail, needs_cut = deck_slots(conn, deck_id)
    limit_slots = avail if slots is None else slots

    if budget is None:
        ranked = sorted(items, key=lambda x: (-x["impact"], x["cost"]))
        picks = ranked[:limit_slots]
        return _with_swaps(conn, deck_id, {
            "budget": None, "spend": round(sum(i["cost"] for i in picks), 2),
            "picks": picks, "over_budget": ranked[limit_slots:],
            "slots": limit_slots, "needs_cut": needs_cut,
            "free_upgrades": sum(1 for p in picks if p["owned"]),
            "total_impact": sum(p["impact"] for p in picks)})

    # Exact 0/1 knapsack on whole cents.
    #
    # Ratio-greedy is the textbook approximation and it fails badly here: a
    # $0.18 card at impact 6 scores 33 while a $3.14 card that WINS THE GAME
    # scores 3.2, so a $25 budget would buy five marginal cards and skip the
    # win condition. Item counts are small (tens), so solve it properly.
    # Two constrained resources -- dollars AND deck slots -- so the DP carries
    # both axes. One-dimensional knapsack happily returns eleven cards for a
    # deck with room for five.
    cap = int(round(budget * 100))
    costs = [int(round(i["cost"] * 100)) for i in items]
    K = max(0, limit_slots)
    NEG = -1
    best = [[NEG] * (K + 1) for _ in range(cap + 1)]
    best[0][0] = 0
    keep = [[[False] * (K + 1) for _ in range(cap + 1)] for _ in items]
    for idx, it in enumerate(items):
        c, v = costs[idx], it["impact"]
        for cash in range(cap, c - 1, -1):
            for k in range(K, 0, -1):
                prev = best[cash - c][k - 1]
                if prev != NEG and prev + v > best[cash][k]:
                    best[cash][k] = prev + v
                    keep[idx][cash][k] = True
    # Best reachable (cash, k) cell
    bc = bk = 0
    for cash in range(cap + 1):
        for k in range(K + 1):
            if best[cash][k] > best[bc][bk]:
                bc, bk = cash, k
    chosen, cash, k = [], bc, bk
    for idx in range(len(items) - 1, -1, -1):
        if k and keep[idx][cash][k]:
            chosen.append(items[idx])
            cash -= costs[idx]
            k -= 1
    chosen.sort(key=lambda x: (-x["impact"], x["cost"]))
    picked = {id(x) for x in chosen}
    skipped = sorted((i for i in items if id(i) not in picked),
                     key=lambda x: (-x["impact"], x["cost"]))
    return _with_swaps(conn, deck_id, {
        "budget": budget, "spend": round(sum(i["cost"] for i in chosen), 2),
        "picks": chosen, "over_budget": skipped,
        "slots": limit_slots, "needs_cut": needs_cut,
        "free_upgrades": sum(1 for p in chosen if p["owned"]),
        "total_impact": sum(p["impact"] for p in chosen)})


def _with_swaps(conn: sqlite3.Connection, deck_id: int, plan: dict) -> dict:
    """Pair each recommendation with something to remove when the deck is full.

    A list of adds for a deck with no room is not actionable. Cut candidates
    come from manafix, which already withholds combo pieces so the plan cannot
    propose cutting a card another recommendation depends on.
    """
    # The deck's own bracket as comparisons read it (S9): "1-2" compares as 2.
    # `findings.upgrade_lists` names a pick's floor only when it is ABOVE this;
    # "takes this deck to bracket 2" on a bracket-3 deck takes it nowhere.
    from . import audit, formats
    row = conn.execute("SELECT format, detected_bracket FROM deck WHERE id=?",
                       (deck_id,)).fetchone()
    plan["deck_bracket"] = (audit.effective_bracket(row[1])
                            if row and formats.get(row[0]).has_commander else None)
    if not plan["needs_cut"] or not plan["picks"]:
        plan["swaps"] = []
        plan["unpaired_picks"] = []
        plan["unpaired"] = 0
        return plan
    cuts = manafix.cut_candidates(conn, deck_id, len(plan["picks"]))
    # `why` and `bracket` travel with the swap. They were dropped here, so a
    # full deck's list lost both what the card does and the bracket it takes
    # the deck to -- exactly the two things `findings.upgrade_lists` prints.
    # `owned` and `price` travel too (E3): a swap is a pick with a cut beside
    # it, and the page drew the owned tag and the price for picks only.
    plan["swaps"] = [
        {"add": a["add"], "kind": a["kind"], "cost": a["cost"],
         "price": a.get("price"), "owned": a.get("owned"),
         "impact": a["impact"], "why": a.get("why"),
         "bracket": a.get("bracket"), "cut": c["name"], "cut_reason":
             f"castable on curve only {c['p']:.0%} of the time"}
        for a, c in zip(plan["picks"], cuts)
    ]
    # The picks with no cut to pair. `cut_candidates` only names spells that
    # are HARD TO CAST, so a full deck whose spells all cast gets fewer cuts
    # than picks -- and the page printed `swaps` alone, so those picks simply
    # vanished (E3, reproduced 2026-09-15) behind an `unpaired` count nothing
    # rendered. Same row shape as `picks`; the reader chooses the cut.
    plan["unpaired_picks"] = plan["picks"][len(cuts):]
    plan["unpaired"] = len(plan["unpaired_picks"])
    return plan
