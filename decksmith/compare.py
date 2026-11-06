"""Compare two decks, or two versions of one (plans/brew.md D26). Owned by P3.

One engine function behind both the AI lookup (`tools.compare`) and the compare
page, so the two can never disagree about what changed.

**Measured, not diffed by hand.** Each side goes through `measure`, a saved
deck as itself and a version through `measure.measure_cards` (the deck's own
format, archetype and Brew status, the version's cards), and `measures` is the
two results laid side by side, leaf by leaf. A path here is a path `measure`
answers: `test_compare` holds every one of them to `measure.metric`, so a risk
recorded against "sources.U" (D13) reads the same number on this page.
"""
from __future__ import annotations

import sqlite3

from . import measure as M
from . import versions

_KINDS = ("deck", "version")


def parse_ref(ref: str) -> tuple[str, int]:
    """"deck:12" -> ("deck", 12); "version:5" -> ("version", 5). ValueError
    on anything else. "draft" is resolved by `compare`, not here."""
    kind, sep, num = (ref or "").strip().partition(":")
    kind, num = kind.strip().lower(), num.strip()
    if not sep or kind not in _KINDS or not num.isdigit():
        raise M.NotFound(f"not a deck or version reference: {ref!r} "
                         f"(use \"deck:<id>\", \"version:<id>\" or \"draft\")")
    return kind, int(num)


def _pasted_side(conn: sqlite3.Connection, ref: str, draft: int | None
                 ) -> tuple[dict, list, dict] | None:
    """A list that is not a deck (plans/brew-import.md D46/D47): "list:A", a
    list pasted into this Brew build, or "field:7", a deck in the member's own
    field. Measured as if it were the draft's list (`measure_cards`), so its
    numbers line up leaf by leaf with the draft's -- the only deck there is to
    lend a format and archetype. None for any other ref."""
    import json
    kind, sep, key = (ref or "").strip().partition(":")
    kind, key = kind.strip().lower(), key.strip()
    if not sep or kind not in ("list", "field"):
        return None
    if draft is None:
        raise M.NotFound(f"\"{kind}:\" only means something inside a Brew build")
    if kind == "list":
        row = conn.execute("SELECT * FROM brew_list WHERE deck_id=? AND label=?",
                           (draft, key.upper())).fetchone()
        if not row:
            raise M.NotFound(f"no pasted list {key!r} in this build")
        name = row["name"] or f"pasted list {row['label']}"
        head = {"ref": f"list:{row['label']}", "name": name, "at": row["at"],
                "deck_id": draft, "label": row["label"], "reason": "pasted"}
    else:
        row = conn.execute("SELECT * FROM field_deck WHERE id=?",
                           (int(key) if key.isdigit() else -1,)).fetchone()
        if not row:
            raise M.NotFound(f"no deck {key!r} in the player's field")
        if not row["complete"]:
            # D54: a named deck is its name and a few key cards, not a list;
            # measured, it would read as a ten-card deck.
            names = ", ".join(c["name"] for c in json.loads(row["cards"] or "[]")) or "none"
            raise M.NotFound(f"{row['name']} in the player's field is a deck they named, "
                             f"not a list, so it cannot be measured (key cards: {names})")
        head = {"ref": f"field:{row['id']}", "name": row["name"], "at": row["seen_at"],
                "deck_id": draft, "label": row["name"], "reason": "field"}
    # The command zone too (brew-merge E1): a pasted Commander list keeps its
    # commander, and measured without it a full deck reads 99.
    cards = [{"oracle_id": c["oracle_id"], "zone": c["zone"], "quantity": c["quantity"]}
             for c in json.loads(row["cards"] or "[]")
             if c["zone"] in ("main", "side", "commander")]
    return head, cards, M.measure_cards(conn, draft, cards)


def _side(conn: sqlite3.Connection, ref: str, draft: int | None,
          pending: dict | None = None) -> tuple[dict, list, dict]:
    """(header, cards, measurement) for one ref. Raises NotFound (a
    ValueError) for an id this member's database does not hold.

    "draft" inside a Brew turn is the draft as the turn leaves it: the cards
    it has pencilled and a deck it is starting from, which `deck_card` does
    not hold until the turn ends (`brew.measure_draft`)."""
    if (ref or "").strip().lower() == "draft":
        if draft is None:
            raise M.NotFound("\"draft\" only means something inside a Brew build")
        from . import brew
        if brew._has_pending(pending):
            row = M._deck_row(conn, draft)
            head = {"ref": f"deck:{draft}", "name": row["name"], "at": None,
                    "updated_at": row["updated_at"], "deck_id": draft,
                    "label": None, "reason": None, "this_turn": brew.THIS_TURN}
            return (head, brew._draft_cards(conn, draft, pending),
                    brew.measure_draft(conn, draft, pending))
        ref = f"deck:{draft}"
    pasted = _pasted_side(conn, ref, draft)
    if pasted is not None:
        return pasted
    kind, n = parse_ref(ref)
    if kind == "deck":
        row = M._deck_row(conn, n)
        cards = versions._list(conn, n)
        # `at` is None for a deck: the Comparison contract (types.ts) reads a
        # null `at` as "as it is now", and the page labelled every live deck
        # "version saved <date>" while this carried its `updated_at`.
        head = {"ref": f"deck:{n}", "name": row["name"], "at": None,
                "updated_at": row["updated_at"],
                "deck_id": n, "label": None, "reason": None}
        return head, cards, M.measure(conn, n)
    v = versions.get(conn, n)
    row = M._deck_row(conn, v["deck_id"])
    head = {"ref": f"version:{n}", "name": row["name"], "at": v["at"],
            "deck_id": v["deck_id"], "label": v["label"], "reason": v["reason"]}
    return head, v["cards"], M.measure_cards(conn, v["deck_id"], v["cards"])


def _names(conn: sqlite3.Connection, ids: set[str]) -> dict[str, str]:
    if not ids:
        return {}
    ids_ = sorted(ids)
    return dict(conn.execute(
        f"SELECT oracle_id, name FROM card WHERE oracle_id IN ({','.join('?' * len(ids_))})",
        ids_))


def card_moves(conn: sqlite3.Connection, a: list[dict], b: list[dict]) -> dict:
    """{in, out}: what going from `a` to `b` adds and takes away, per zone,
    in copies. A playset trimmed to two is `out` 2, not a changed row, because
    "what do I need to pull from the binder" is the question a list answers."""
    def held(cards):
        out: dict[tuple[str, str], int] = {}
        for c in cards:
            k = (c["oracle_id"], c["zone"])
            out[k] = out.get(k, 0) + c["quantity"]
        return out
    ha, hb = held(a), held(b)
    names = _names(conn, {o for o, _ in ha} | {o for o, _ in hb})
    moves: dict[str, list] = {"in": [], "out": []}
    for k in set(ha) | set(hb):
        d = hb.get(k, 0) - ha.get(k, 0)
        if d:
            moves["in" if d > 0 else "out"].append(
                {"name": names.get(k[0], k[0]), "qty": abs(d), "zone": k[1]})
    for side in moves.values():
        side.sort(key=lambda c: (c["zone"] != "main", c["zone"], c["name"]))
    return moves


# The sections `measures` walks, in the order a reader scans a deck. Within
# castability only the probability is a measurement of the CARD; its `have`
# is `sources.<colour>` again, and `need`/`turn` are facts about the card that
# do not move. `size.target` is the format's, and `band`s are the population's.
_SECTIONS = ("size", "lands", "curve", "sources", "castability", "wincons",
             "roles", "themes", "wildcards")
_SKIP = {"target", "band", "turn", "have", "need"}


def leaves(m: dict) -> list[tuple[str, float]]:
    """Every numeric leaf of a `measure` result as (dotted path, value), named
    the way `measure.metric` reads them: list items by their card or subject,
    number lists by index."""
    out: list[tuple[str, float]] = []

    def walk(node, path: str) -> None:
        if isinstance(node, bool) or node is None:
            return
        if isinstance(node, (int, float)):
            out.append((path, node))
        elif isinstance(node, dict):
            for k, v in node.items():
                if k not in _SKIP:
                    walk(v, f"{path}.{k}")
        elif isinstance(node, list):
            for i, item in enumerate(node):
                if isinstance(item, dict):
                    name = item.get("card") or item.get("subject")
                    if name:
                        walk({k: v for k, v in item.items()
                              if isinstance(v, (int, float))}, f"{path}.{name}")
                else:
                    walk(item, f"{path}.{i}")

    for section in _SECTIONS:
        walk(m.get(section), section)
    return out


def _round(v: float | None) -> float | None:
    if v is None:
        return None
    return round(v, 3) if isinstance(v, float) else v


def measure_moves(ma: dict, mb: dict) -> list[dict]:
    """[{metric, a, b, delta}] over the union of both sides' leaves, in
    `_SECTIONS` order. A card only one side casts reads None on the other
    and has no delta: "absent" is not "0% castable"."""
    la, lb = dict(leaves(ma)), dict(leaves(mb))
    order = [p for p, _ in leaves(ma)]
    order += [p for p, _ in leaves(mb) if p not in la]
    rank = {s: i for i, s in enumerate(_SECTIONS)}
    order.sort(key=lambda p: rank[p.split(".", 1)[0]])
    out = []
    for p in order:
        a, b = la.get(p), lb.get(p)
        out.append({"metric": p, "a": _round(a), "b": _round(b),
                    "delta": _round(b - a) if a is not None and b is not None else None})
    return out


def compare(conn: sqlite3.Connection, a: str, b: str,
            draft: int | None = None, pending: dict | None = None) -> dict:
    """`a`/`b` are refs; "draft" means deck `draft` (the Brew tool's own
    build) and is a ValueError without one. Returns a Comparison:
    {a: {ref, name, at}, b: {...}, cards: {in: [{name, qty, zone}], out: [...]},
    measures: [{metric, a, b, delta}]} where `measures`
    walks the same keys as `tools.measure` (curve, sources, roles, themes,
    wildcards, castability), so a risk's metric path means the same here.

    Direction is a -> b: `cards.in` is what b has that a does not, and each
    `delta` is b minus a. Each side also carries `deck_id`, `label` and
    `reason` (None for a deck), which the page needs to say what a version is.
    """
    ha, ca, ma = _side(conn, a, draft, pending)
    hb, cb, mb = _side(conn, b, draft, pending)
    return {"a": ha, "b": hb, "cards": card_moves(conn, ca, cb),
            "measures": measure_moves(ma, mb)}
