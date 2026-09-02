"""Sideboard analysis from tournament results.

Sideboarding is optimisation against a weighted opponent field, so it needs
two things: what you are likely to face, and what actually performs against it.

**What the data supports, and what it does not.** One month of Modern gives 405
matches across ~30 archetypes -- the largest single pairing is 9 matches. That
is far too thin for archetype-vs-archetype win rates, and reporting them would
be inventing precision. `matchup_power()` states the requirement instead of
guessing.

What IS supported at this sample size:
  * field weights -- what share of the metagame each archetype is
  * per-archetype sideboard profiles (Eldrazi alone has 412 decks)
  * within-archetype lift: among decks of one archetype, do those running a
    given sideboard card post better records? Uses Standings W/L, which covers
    1,856 decks against the 1,263 that string-parsing found.
"""
from __future__ import annotations

import re
import sqlite3

MIN_DECKS = 25          # below this an archetype's sideboard is anecdote
MIN_CARD_DECKS = 8      # below this a lift number is noise


def _key(name: str) -> str:
    """Fold a name to something a person can actually type.

    MTGOFormatData writes `GoryoReanimator`; nobody enters that from memory.
    Case and separators are dropped, so `goryo reanimator` finds it.
    """
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _name_key(name: str) -> str:
    """Fold a printed card name to a key both spellings of a split card share.

    MTGO decklists write `Wear/Tear`; the corpus stores `Wear // Tear`. That one
    mismatch was 762 Modern sideboard slots -- more than any single annotation
    gap -- so normalise rather than teaching each caller both spellings.
    """
    return re.sub(r"\s*//\s*|/", "//", name.strip().lower())


_INDEX_CACHE: dict = {}


def _name_index(conn: sqlite3.Connection) -> dict[str, tuple]:
    """Printed name -> (oracle_id, name, color_identity), preferring the legal one.

    222 names in the corpus map to more than one oracle_id -- Alchemy rebalances
    and functional reprints. `Pick Your Poison` has one row with 18 legality
    rows and one with none, and taking whichever SQLite happened to yield first
    resolved 114 sideboard slots onto the version that is not in the annotation
    scope, which then read as an annotation gap. Order by legality so the
    playable printing claims the name.

    Cached on the card count: this scans all 38,627 cards with a legality join,
    and `plan()` calls it alongside `role_demand()`, which made the sideboard
    page 1.8s. An ingest changes the count and invalidates it.
    """
    key = conn.execute("SELECT COUNT(*) FROM card").fetchone()[0]
    if key in _INDEX_CACHE:
        return _INDEX_CACHE[key]
    idx: dict[str, tuple] = {}
    for oid, nm, ci in conn.execute("""
            SELECT c.oracle_id, c.name, c.color_identity FROM card c
            LEFT JOIN (SELECT oracle_id, COUNT(*) n FROM legality
                       WHERE status='legal' GROUP BY oracle_id) l
                   ON l.oracle_id = c.oracle_id
            ORDER BY COALESCE(l.n, 0) DESC"""):
        idx.setdefault(_name_key(nm), (oid, nm, ci))
    _INDEX_CACHE[key] = idx
    return idx


def archetypes(conn: sqlite3.Connection, fmt: str = "modern") -> list[dict]:
    """Every archetype held for a format, most-played first."""
    return [{"archetype": r[0], "kind": r[1], "decks": r[2]} for r in conn.execute(
        """SELECT d.archetype, d.archetype_kind, COUNT(*) n FROM meta_deck d
           JOIN meta_event e ON e.id=d.event_id
           WHERE e.format=? AND d.archetype IS NOT NULL
           GROUP BY d.archetype ORDER BY n DESC""", (fmt,))]


def resolve(conn: sqlite3.Connection, name: str,
            fmt: str = "modern") -> tuple[str | None, list[str]]:
    """(exact archetype name, near misses).

    Returns the near misses even on a hit, so a caller can say which of
    `Eldrazi` / `EldraziRamp` it picked. An unresolved name must not fall
    through to the queries -- they answer an empty profile rather than an
    error, which reads as "this archetype brings no sideboard cards".
    """
    held = archetypes(conn, fmt)
    k = _key(name)
    exact = next((a["archetype"] for a in held if _key(a["archetype"]) == k), None)
    near = [a["archetype"] for a in held
            if a["archetype"] != exact and k and k in _key(a["archetype"])]
    return exact, near[:8]


def field_weights(conn: sqlite3.Connection, fmt: str = "modern",
                  limit: int = 15) -> list[dict]:
    """Metagame share -- what you are actually likely to sit across from."""
    total = conn.execute("""SELECT COUNT(*) FROM meta_deck d
        JOIN meta_event e ON e.id=d.event_id WHERE e.format=?""", (fmt,)).fetchone()[0]
    rows = conn.execute("""SELECT d.archetype, d.archetype_kind, COUNT(*) n
        FROM meta_deck d JOIN meta_event e ON e.id=d.event_id
        WHERE e.format=? AND d.archetype IS NOT NULL
        GROUP BY d.archetype ORDER BY n DESC LIMIT ?""", (fmt, limit)).fetchall()
    return [{"archetype": r[0], "kind": r[1], "decks": r[2],
             "share": r[2] / total if total else 0} for r in rows]


def profile(conn: sqlite3.Connection, archetype: str, fmt: str = "modern",
            limit: int = 15, zone: str = "side") -> dict:
    """What decks of this archetype actually bring, by share of decks.

    `zone` defaults to the sideboard because that is what this page asks; the
    deck builder passes `main` to read the archetype's actual maindeck.
    """
    n = conn.execute("""SELECT COUNT(*) FROM meta_deck d JOIN meta_event e ON e.id=d.event_id
        WHERE e.format=? AND d.archetype=?""", (fmt, archetype)).fetchone()[0]
    rows = conn.execute("""
        SELECT m.card_name, COUNT(DISTINCT m.deck_id) decks,
               SUM(m.count)*1.0/COUNT(DISTINCT m.deck_id) avg
        FROM meta_deck_card m JOIN meta_deck d ON d.id=m.deck_id
        JOIN meta_event e ON e.id=d.event_id
        WHERE e.format=? AND d.archetype=? AND m.zone=?
        GROUP BY m.card_name ORDER BY decks DESC LIMIT ?""",
        (fmt, archetype, zone, limit)).fetchall()
    return {"archetype": archetype, "decks": n, "reliable": n >= MIN_DECKS,
            "cards": [{"name": r[0], "decks": r[1],
                       "share": r[1] / n if n else 0, "avg_copies": round(r[2], 2)}
                      for r in rows]}


def lift(conn: sqlite3.Connection, archetype: str, fmt: str = "modern",
         limit: int = 12) -> dict:
    """Within one archetype, do decks running a sideboard card do better?

    Compares match win rate for decks that ran the card against those that did
    not, holding archetype constant. Holding archetype constant is the point --
    otherwise the comparison just rediscovers that good archetypes win.
    """
    pool = conn.execute("""
        SELECT d.id, s.wins, s.losses FROM meta_deck d
        JOIN meta_event e ON e.id=d.event_id
        JOIN meta_standing s ON s.event_id=d.event_id AND s.player=d.player
        WHERE e.format=? AND d.archetype=? AND s.wins IS NOT NULL
          AND (s.wins + COALESCE(s.losses,0)) > 0""", (fmt, archetype)).fetchall()
    if len(pool) < MIN_DECKS:
        return {"archetype": archetype, "decks": len(pool), "reliable": False,
                "cards": [], "note": f"only {len(pool)} decks with results"}

    rate = {d: w / (w + l) for d, w, l in pool}
    base = sum(rate.values()) / len(rate)
    ids = ",".join("?" * len(rate))
    rows = conn.execute(f"""
        SELECT card_name, GROUP_CONCAT(DISTINCT deck_id) FROM meta_deck_card
        WHERE zone='side' AND deck_id IN ({ids}) GROUP BY card_name""",
        tuple(rate)).fetchall()

    out = []
    for name, csv in rows:
        with_ids = {int(x) for x in csv.split(",")}
        if len(with_ids) < MIN_CARD_DECKS or len(with_ids) == len(rate):
            continue
        w = sum(rate[i] for i in with_ids) / len(with_ids)
        without = [rate[i] for i in rate if i not in with_ids]
        wo = sum(without) / len(without)
        out.append({"name": name, "decks_with": len(with_ids),
                    "wr_with": w, "wr_without": wo, "lift": w - wo})
    out.sort(key=lambda x: -x["lift"])
    return {"archetype": archetype, "decks": len(rate), "reliable": True,
            "baseline_wr": base, "cards": out[:limit]}


def matchup_power(conn: sqlite3.Connection, fmt: str = "modern") -> dict:
    """Whether the data can support archetype-vs-archetype win rates yet.

    Reports the requirement rather than producing a number the sample cannot
    justify. Roughly 100 matches per pairing are needed before a win rate is
    worth acting on.
    """
    rows = conn.execute("""
        SELECT d1.archetype a, d2.archetype b, COUNT(*) n FROM meta_match m
        JOIN meta_deck d1 ON d1.event_id=m.event_id AND d1.player=m.player1
        JOIN meta_deck d2 ON d2.event_id=m.event_id AND d2.player=m.player2
        JOIN meta_event e ON e.id=m.event_id
        WHERE e.format=? AND m.winner IS NOT NULL
        GROUP BY a, b ORDER BY n DESC""", (fmt,)).fetchall()
    total = sum(r[2] for r in rows)
    best = rows[0][2] if rows else 0
    return {"matches": total, "pairings": len(rows), "largest_pairing": best,
            "usable": best >= 100,
            "note": (f"largest pairing has {best} matches; ~100 needed. "
                     f"Ingest more months: `decksmith meta ingest YYYY MM modern`.")}


# ---------------------------------------------------------------- role demand
#
# The first consumer of the roles that nothing read: `graveyard_hate`, `stax`,
# `counterspell`. Everything above answers "what does the field play"; this
# answers "what is the field's sideboard FOR", which is the question you
# actually sideboard against.

def _identity(raw: str | None) -> set[str]:
    return set((raw or "").replace('"', "").strip("[]").replace(",", " ").split())


# Both of these read the whole ingested field and are the same for every user;
# `/api/sideboard` requested them once per page load and paid ~530ms for it.
# Fingerprinted on the meta_deck_card row count AND the annotation count, since
# a role reading changes when either the decks or the annotations do.
_DEMAND_CACHE: dict = {}


def _field_key(conn: sqlite3.Connection) -> tuple:
    return (conn.execute("SELECT COUNT(*) FROM meta_deck_card").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM card_predicate").fetchone()[0])


def role_demand(conn: sqlite3.Connection, fmt: str = "modern") -> dict:
    """Share of sideboard SLOTS the field devotes to each role.

    Weighted by copies, not by distinct cards: four Leyline of the Void is four
    slots of graveyard hate, and counting it once would understate it.

    `coverage` is not decoration. Roles come from the annotation run with the
    widest coverage, and an unannotated card contributes nothing -- so a low
    coverage silently reports every role as smaller than it is. Report it next
    to the numbers.

    Reads `active_version()`, not `BASELINE_VERSION`: pinning to the 5,889-card
    hand pass would leave coverage stuck at 93.5% no matter how many cards a
    corpus run annotates, which is the opposite of what this number is for.
    """
    from .annotate import active_version
    ck = ("demand", fmt) + _field_key(conn)
    if ck in _DEMAND_CACHE:
        return _DEMAND_CACHE[ck]
    rows = conn.execute("""
        SELECT m.card_name, SUM(m.count) FROM meta_deck_card m
        JOIN meta_deck d ON d.id=m.deck_id JOIN meta_event e ON e.id=d.event_id
        WHERE e.format=? AND m.zone='side' GROUP BY m.card_name""", (fmt,)).fetchall()
    if not rows:
        return {"format": fmt, "slots": 0, "annotated": 0, "coverage": 0.0, "roles": []}

    idx = _name_index(conn)
    roles_of: dict[str, set[str]] = {}
    for oid, pred in conn.execute(
            "SELECT oracle_id, predicate FROM card_predicate WHERE version=?",
            (active_version(conn),)):
        if pred != "_annotated":
            roles_of.setdefault(oid, set()).add(pred)
        else:
            roles_of.setdefault(oid, set())

    total = sum(n for _, n in rows)
    covered = 0
    tally: dict[str, int] = {}
    for name, n in rows:
        hit = idx.get(_name_key(name))
        oid = hit[0] if hit else None
        if oid is None or oid not in roles_of:
            continue
        covered += n
        for r in roles_of[oid]:
            tally[r] = tally.get(r, 0) + n
    out = [{"role": r, "slots": n, "share": n / covered if covered else 0}
           for r, n in sorted(tally.items(), key=lambda x: -x[1])]
    out = {"format": fmt, "slots": total, "annotated": covered,
            "coverage": covered / total if total else 0.0, "roles": out}
    _DEMAND_CACHE[ck] = out
    return out


def plan(conn: sqlite3.Connection, colors: str, fmt: str = "modern",
         per_role: int = 4) -> dict:
    """Sideboard cards castable in `colors`, grouped by what the field demands.

    Ordered by field play rate within each role. This is a READING of the
    metagame, not a solved sideboard: it says the field spends 18% of its
    sideboard on graveyard hate and here is the graveyard hate you can cast.
    It does not know your deck's own weaknesses -- nothing here has seen it.
    """
    from .annotate import active_version
    ck = ("plan", fmt, "".join(sorted(set(colors.upper()) & set("WUBRG"))),
          per_role) + _field_key(conn)
    if ck in _DEMAND_CACHE:
        return _DEMAND_CACHE[ck]
    want = set(colors.upper()) & set("WUBRG")
    dem = role_demand(conn, fmt)
    slots = dict(conn.execute("""
        SELECT m.card_name, SUM(m.count) FROM meta_deck_card m
        JOIN meta_deck d ON d.id=m.deck_id JOIN meta_event e ON e.id=d.event_id
        WHERE e.format=? AND m.zone='side' GROUP BY m.card_name""", (fmt,)))
    # One pass over `card` rather than a SELECT per sideboard name: there are
    # ~530 distinct sideboard cards and the per-name lookup made `plan` the
    # slowest call in the module.
    ident = _name_index(conn)
    cards = {}
    for name, n in slots.items():
        row = ident.get(_name_key(name))
        if not row or not _identity(row[2]) <= want:
            continue
        cards[row[0]] = {"name": row[1], "slots": n}
    if cards:
        ids = ",".join("?" * len(cards))
        for oid, pred in conn.execute(
                f"""SELECT oracle_id, predicate FROM card_predicate
                    WHERE version=? AND predicate!='_annotated'
                      AND oracle_id IN ({ids})""",
                (active_version(conn), *cards)):
            cards[oid].setdefault("roles", set()).add(pred)

    groups = []
    for r in dem["roles"]:
        picks = sorted((c for c in cards.values() if r["role"] in c.get("roles", ())),
                       key=lambda c: -c["slots"])[:per_role]
        if picks:
            # `roles` is the working set this function selects WITH; naming the
            # two fields the caller gets keeps it from riding out to the API,
            # which is exactly what it was doing.
            groups.append({**r, "cards": [{"name": c["name"], "slots": c["slots"]}
                                          for c in picks]})
    out = {"colors": "".join(sorted(want, key="WUBRG".index)) or "colorless",
            "format": fmt, "coverage": dem["coverage"], "groups": groups}
    _DEMAND_CACHE[ck] = out
    return out
