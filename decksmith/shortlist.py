"""Shortlists: real cards the corpus knows, per role, for a model to build from.

Moved here from `advisor._shortlists` (brew-merge E2, 2026-11-05) because its
reader changed: Build's one-shot `build_deck` retired (Stage B, the same day),
and Brew's Build the rest (M2) fills a whole deck in one turn from the same
lists. A neutral module, so neither the Ask path nor Brew imports the other's
code for it. Ask's `corpus_context` reads `shortlists`, the block Build sent,
byte for byte (pinned against advisor's copy until that copy was deleted).

Retrieval rung 1 (see the plan): typed, calibrated SQL over the annotations
beats similarity for anything the roles cover, and it is the part of the
prompt the model's own weights cannot supply -- it has no way to know which
cards are in this collection, what they cost today, or what was printed after
its cutoff.

The rules, all Build's and each paid for by a measurement:
- inside the colour identity, when there is one;
- legal in the format (a retired card has no legality left, so it drops too);
- ordered by EDHREC rank, how often Commander decks play a card;
- a price CEILING, never a sort key (`by_role`'s comment says why);
- owned cards first when the member prefers them, in a reserved share of 8 of
  the 15, not the whole list.
"""
from __future__ import annotations

import json
import sqlite3

SHORTLIST_PER_ROLE = 15
OWNED_SLOTS = 8           # of the 15; the rest are reserved for cards you lack


def by_role(conn: sqlite3.Connection, identity: str | None, fmt: str, *,
            roles: list[str] | tuple[str, ...] | None = None,
            ceiling: float | None = None, prefer_owned: bool = False,
            exclude: list[str] | tuple[str, ...] | set[str] = (),
            game_changers: bool = True) -> dict[str, list[dict]]:
    """{role: [{name, price, owned, edhrec_rank}]}, up to SHORTLIST_PER_ROLE
    each, for the roles asked (default: every role `role_budget` bands).

    `identity` is WUBRG letters: "" is a COLOURLESS commander, and None means
    no colour filter at all (a 60-card deck, or a Commander deck with no
    commander yet). Build's `_shortlists` read "" as no filter, which a
    colourless commander would have reached; `shortlists` below keeps that
    reading for parity, and Build the rest passes None when it means none.

    `ceiling` is a price per card. `exclude` is oracle ids already in the
    draft: a singleton deck cannot take them twice, and a list of cards the
    deck already holds is fifteen slots of nothing. `game_changers=False`
    leaves Game Changers out, for a target bracket that allows none -- a
    shortlist that offers what the engine will refuse costs a redo.
    """
    from .annotate import active_version
    from .role_budget import TARGETS

    roles = list(roles if roles is not None else TARGETS)
    if not roles:
        return {}
    # A budget is a CEILING, not a sort key. Ordering by price ascending was
    # the first thing tried and it is measurably wrong: on a $150 WB deck it
    # answered "True Love's Kiss $0.11, Alien Symbiosis $0.16" for card
    # advantage where ranking by play rate answers "Sram, Archivist of Oghma,
    # Kor Spiritdancer". Cheapest-first shortlists the worst cards a
    # collection holds. So the budget CUTS the tail -- no single card may eat
    # more than an eighth of the deck -- and playability does the ordering.
    ident_clause = ("AND NOT EXISTS (SELECT 1 FROM json_each(c.color_identity) je "
                    "WHERE instr(?, je.value) = 0)" if identity is not None else "")
    price_clause = ("AND COALESCE((SELECT MIN(pr.price_usd) FROM corpus.printing pr "
                    "WHERE pr.oracle_id = c.oracle_id AND pr.price_usd > 0), 0) <= ?"
                    if ceiling else "")
    skip = sorted(set(exclude or ()))
    skip_clause = "AND c.oracle_id NOT IN (SELECT value FROM json_each(?))" if skip else ""
    gc_clause = "" if game_changers else "AND COALESCE(c.is_game_changer, 0) = 0"
    rows = conn.execute(f"""
        WITH cand AS (
          SELECT cp.predicate AS role, c.name, c.mana_cost, c.edhrec_rank,
                 (SELECT MIN(pr.price_usd) FROM corpus.printing pr
                   WHERE pr.oracle_id = c.oracle_id AND pr.price_usd > 0) AS price,
                 EXISTS(SELECT 1 FROM collection_item ci
                         WHERE ci.oracle_id = c.oracle_id) AS owned
          FROM card_predicate cp
          JOIN card c ON c.oracle_id = cp.oracle_id
          WHERE cp.version = ? AND cp.predicate IN ({','.join('?' * len(roles))})
            {ident_clause}
            {price_clause}
            {skip_clause}
            {gc_clause}
            AND EXISTS (SELECT 1 FROM legality l WHERE l.oracle_id = c.oracle_id
                         AND l.format = ? AND l.status = 'legal')
        ), ranked AS (
          -- Partition by owned as well as role: the two pools are ranked
          -- SEPARATELY so slots can be reserved for each below.
          SELECT *, ROW_NUMBER() OVER (PARTITION BY role, owned
                       ORDER BY COALESCE(edhrec_rank, 999999)) rn FROM cand
        )
        SELECT role, name, mana_cost, price, owned, edhrec_rank
          FROM ranked WHERE rn <= ? ORDER BY role, owned DESC, rn""",
        [active_version(conn), *roles, *([identity] if identity is not None else []),
         *([ceiling] if ceiling else []), *([json.dumps(skip)] if skip else []),
         fmt, SHORTLIST_PER_ROLE]).fetchall()

    # Reserve slots rather than sorting owned to the top. MEASURED on the real
    # Aurelia build: with `owned DESC` first and a 15-card cap, `protection`
    # came back 15 owned and ZERO new -- the collection holds 16 protection
    # cards in RW, so a deep role showed the model nothing it did not already
    # have, and the deck landed protection 9 against a 1-6 band. Owned still
    # gets the larger share; it no longer gets all of it. Short pools backfill
    # from the other side, so a role with 2 owned cards still shows 15.
    pools: dict[str, dict[int, list]] = {}
    for r in rows:
        pools.setdefault(r["role"], {0: [], 1: []})[r["owned"]].append(r)
    out: dict[str, list[dict]] = {}
    for role in roles:                      # in the order asked, not the SQL's
        pool = pools.get(role)
        if not pool:
            continue
        have, new = pool[1], pool[0]
        if prefer_owned:
            picks = have[:OWNED_SLOTS]                       # the reserved share
            kept = len(picks)
            picks = picks + new[:SHORTLIST_PER_ROLE - kept]  # then the best new
            if len(picks) < SHORTLIST_PER_ROLE:              # too few new: more owned
                picks += have[kept:][:SHORTLIST_PER_ROLE - len(picks)]
        else:
            picks = sorted(have + new,
                           key=lambda r: r["edhrec_rank"] or 999999)[:SHORTLIST_PER_ROLE]
        out[role] = [{"name": r["name"], "price": r["price"], "owned": bool(r["owned"]),
                      "edhrec_rank": r["edhrec_rank"]} for r in picks]
    return out


def line(c: dict) -> str:
    """One shortlisted card as the prompt says it: "Sol Ring *owned* $1.35"."""
    return (f"{c['name']}{' *owned*' if c['owned'] else ''}"
            + (f" ${c['price']:.2f}" if c["price"] else ""))


def text(lists: dict[str, list[dict]], identity: str | None) -> str:
    """The CANDIDATES block Build sent, word for word."""
    if not lists:
        return ""
    out = ["\nCANDIDATES THE CORPUS KNOWS -- real cards, legal in this format"
           + (", inside this identity" if identity else "")
           + ". You may use others, but these are guaranteed to exist and to "
             "resolve:"]
    for role, cards in lists.items():
        out.append(f"{role}: " + "; ".join(line(c) for c in cards))
    return "\n".join(out)


def shortlists(conn: sqlite3.Connection, identity: str, fmt: str,
               budget: float | None, prefer_owned: bool) -> str:
    """Build's `advisor._shortlists`, the same arguments and the same block:
    every role, a ceiling of the WHOLE budget / 8, "" read as no colour filter.
    Ask's `corpus_context` reads it, so Ask's prompt did not change when Build's
    copy was deleted (brew-merge Stage B)."""
    ceiling = float(budget) / 8 if budget else None
    from .role_budget import TARGETS
    lists = by_role(conn, identity or None, fmt, roles=list(TARGETS),
                    ceiling=ceiling, prefer_owned=prefer_owned)
    # Build listed roles in the SQL's order (alphabetical); the block is
    # compared byte for byte, so keep it.
    return text({r: lists[r] for r in sorted(lists)}, identity)
