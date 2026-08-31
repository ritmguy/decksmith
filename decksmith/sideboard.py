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

import sqlite3

MIN_DECKS = 25          # below this an archetype's sideboard is anecdote
MIN_CARD_DECKS = 8      # below this a lift number is noise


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
            limit: int = 15) -> dict:
    """What decks of this archetype actually bring, by share of decks."""
    n = conn.execute("""SELECT COUNT(*) FROM meta_deck d JOIN meta_event e ON e.id=d.event_id
        WHERE e.format=? AND d.archetype=?""", (fmt, archetype)).fetchone()[0]
    rows = conn.execute("""
        SELECT m.card_name, COUNT(DISTINCT m.deck_id) decks,
               SUM(m.count)*1.0/COUNT(DISTINCT m.deck_id) avg
        FROM meta_deck_card m JOIN meta_deck d ON d.id=m.deck_id
        JOIN meta_event e ON e.id=d.event_id
        WHERE e.format=? AND d.archetype=? AND m.zone='side'
        GROUP BY m.card_name ORDER BY decks DESC LIMIT ?""",
        (fmt, archetype, limit)).fetchall()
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
