"""Notes: claims about your games that the ENGINE counts (plans/game-memory.md B4).

A review (B3) explains one game and ends on "What to try", the model's opinion
from that game alone. A note is what one of those lines becomes when it is
worth counting across games: a claim in one plain sentence, and a query over
the game record that says, game by game (or turn by turn), whether the claim
applied there and whether it held (D36). The model writes both; the engine runs
the query and does every count. That is the rule the whole plan exists to keep:
the engine measures, the model explains. A note the model writes and a later
turn cites as evidence is the reverse, and it compounds (a misread game becomes
a note, the note gets cited, and the next review "confirms" it).

So:
- **The query runs read-only and reads only engine-built views** (D32): `games`,
  `turns`, `hand`, `opening`, `events`, `board`, with card names, types and mana
  value joined in. The member's file is `query_only` and an authorizer refuses
  any direct read of a table, so a note can neither write nor reach a deck,
  a brew, or anything but the record.
- **A second model checks every note before it counts for anything** (D33):
  it gets the claim, the query, its rows and three of the games, never the
  writer's reasoning, and is told to disprove it. It answers one question the
  count cannot: does the query count what the sentence MEANS? "Stuck in hand"
  counted as drawn-and-never-cast and as held-while-castable are different
  numbers (P1), and both queries run without error.
- **The count is the engine's** (D6): a hunch from 3 games where the note
  applies, a finding from 25 (`arenalog.MIN_GAMES`), the n always shown. "Held
  up" and "retired" are judged only on games played AFTER the note was written,
  the strongest test there is, since the writer never saw them.

Measured before building (2026-11-18, Chris's live file): 18 recorded games, 13
of them Mono Black Discard, so Discard notes can reach a hunch at once; "held
up" waits on a few more weeks of uploads. The first live "What to try" line
("when their board is light and your hand has discard, spend the mana") needed
the board, which the record did not keep until format 3 (D30).
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime, timezone

from . import arenagame as AG
from .arenalog import MIN_GAMES

MIN_HUNCH = 3             # D6: a hunch from 3 games where the note applies
MIN_FINDING = MIN_GAMES   # D6: a finding from 25
MIN_NEW = 3               # games played after a note, before it can hold up or retire
MAX_NOTES = 2             # D31: 0-2 notes from one review
QUERY_SECONDS = 3.0       # a note's query that runs longer is refused, not waited on
MAX_ROWS = 20000          # every turn of every game is ~a few thousand rows today

WRITER_MODEL = "claude-sonnet-5"    # D7's starting guess: a cheaper writer...
REVIEWER_MODEL = "claude-opus-5"    # ...checked by Opus. Both env-overridable.
WRITER_MAX_TOKENS = 8000
REVIEWER_MAX_TOKENS = 12000


class NoteError(ValueError):
    """A note's query that cannot be counted: it failed, broke the contract, or
    ran too long. The message is plain enough to show, and to hand back to the
    writer once (`write`)."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ====================================================================== views
#
# What a note's query can read (D32). Names are joined in, so a query says
# `card = 'Thoughtseize'`, never a grpId; the rest is the record's own columns
# under the names the writer's guide uses.

_VIEWS = {
    "games": """
        SELECT g.match_id, g.game,
               CASE WHEN m.deck_id THEN 'deck:' || m.deck_id
                    ELSE 'name:' || COALESCE(m.deck_name, '') END AS deck,
               m.deck_name, m.played_at, m.format,
               g.on_play, g.won, g.turns, g.mulligans, g.ended, g.conceded,
               g.life_you, g.life_them, g.record,
               g.record >= 2 AS has_combat, g.record >= 3 AS has_board
        FROM main.arena_game g JOIN main.arena_match m ON m.match_id = g.match_id
        WHERE g.complete = 1""",
    "turns": """
        SELECT match_id, game, turn, whose, life_you, life_them,
               lands AS lands_you, lands_left, spent_you, spent_them,
               CASE WHEN hand IS NULL THEN NULL ELSE json_array_length(hand) END AS hand_size
        FROM main.arena_turn""",
    "hand": """
        SELECT t.match_id, t.game, t.turn, c.name AS card, c.types, c.mv, c.fast
        FROM main.arena_turn t JOIN json_each(t.hand) j
        LEFT JOIN names c ON c.grp_id = j.value
        WHERE t.hand IS NOT NULL""",
    "opening": """
        SELECT g.match_id, g.game, c.name AS card, c.types, c.mv, c.fast
        FROM main.arena_game g JOIN json_each(g.opening) j
        LEFT JOIN names c ON c.grp_id = j.value
        WHERE g.opening IS NOT NULL""",
    "events": """
        SELECT e.match_id, e.game, e.seq, e.turn, e.who, e.kind,
               c.name AS card, c.types, c.mv, c.fast, e.mana, e.phase, e.zone,
               t.name AS target, e.target_who, e.amount, x.name AS cause
        FROM main.arena_event e
        LEFT JOIN names c ON c.grp_id = e.grp_id
        LEFT JOIN names t ON t.grp_id = e.target_grp
        LEFT JOIN names x ON x.grp_id = e.cause_grp""",
    "board": """
        SELECT b.match_id, b.game, b.turn, b.who, c.name AS card, b.types, c.mv,
               b.power, b.toughness, b.loyalty, b.tapped, b.token
        FROM main.arena_board b LEFT JOIN names c ON c.grp_id = b.grp_id""",
}

# The writer's and the reviewer's guide to the views. Every column a query can
# name is here, with what it means in the record's own terms (arenagame.py).
VIEW_GUIDE = """THE VIEWS (SQLite; the only things a query can read)

games: one row per recorded game the engine could follow completely.
  match_id, game (1 in best-of-one), deck (which deck: compare with :deck), deck_name (its MTGA name),
  played_at (ISO time), format, on_play (1 on the play, 0 on the draw), won (1/0), turns (both players'
  turns counted, so turn 2 can be your first), mulligans, ended (how: 'game', 'Concede', 'Timeout'...),
  conceded ('you', 'them' or NULL), life_you, life_them (at the end), record (the record's format),
  has_combat (1 when attacks, blocks, damage, targets and causes were recorded), has_board (1 when the
  board was recorded).
turns: one row per turn. whose ('you'/'them'), life_you, life_them (at the END of that turn),
  lands_you (your lands as your main phase began, before that turn's land drop; NULL on their turns),
  lands_left (your untapped lands as your turn ended; NULL on their turns), spent_you, spent_them
  (mana spent during that turn by each player, whoever's turn it was), hand_size (your hand size as
  your main phase began; NULL on their turns).
hand: your hand as each of YOUR main phases began (after your draw), one row per card:
  turn, card, types (the type line, e.g. 'Creature — Elf'), mv (mana value), fast (1 instant or flash,
  0 not, NULL unknown).
opening: the hand you kept, one row per card: card, types, mv, fast.
events: everything that happened, in order (seq), one row per thing:
  turn, who, kind, card, types, mv, fast, mana, phase, zone, target, target_who, amount, cause.
  kind is one of:
    draw, land (a land played), cast, discard (a card discarded from its owner's hand), destroy,
    exile, sacrifice, mill, died, countered, put, return, seek, moved: `who` is the card's OWNER,
      `zone` where it went, `cause` what did it (the spell or ability's card) when known.
    took: you took `card` from their hand with a discard spell (who = 'you').
    seen: `card` was seen in THEIR hand (revealed by your spell; who = 'them').
    unused: on your turn, `card` sat in your hand while you passed with enough untapped lands to cast
      it (who = 'you', mana = its cost). fast = 0 means you could have cast it and didn't; fast = 1
      means you held an instant or flash card with the mana up, usually a choice.
    attack: `card` attacked; target is the planeswalker it attacked, or NULL with target_who the player.
    block: `card` blocked; target is the attacker it blocked.
    combat_damage, damage: `card` dealt `amount` to target (a card) or to target_who (a player when
      target is NULL). damage is anything outside combat.
    target: `card` (a spell or ability's card) targeted target / target_who.
    activate: planeswalker `card` used an ability; amount is its loyalty cost (+1, -2).
    life: `who` is the player whose life changed by `amount` (negative = lost), beyond damage,
      with `card` its source when known.
  Combat kinds and `cause` exist only where games.has_combat = 1.
board: every permanent on the battlefield as each turn's first main phase began, both sides:
  turn, who (its controller: 'you'/'them'), card, types (e.g. 'Artifact Creature'), mv, power,
  toughness, loyalty, tapped (1/0), token (1/0). Exists only where games.has_board = 1.

Their hidden hand and draws are not in the record; neither is every option you had at every moment."""

# A query that reads these needs a record at least this new; games older than
# that would silently read as "doesn't apply" and shrink the denominator. The
# engine drops them and says how many (`count`'s `older`).
_NEEDS = ((3, re.compile(r"\bboard\b|\bhas_board\b", re.I)),
          (2, re.compile(r"'(attack|block|combat_damage|damage|target|activate|life)'"
                         r"|\bcause\b|\btarget(_who)?\b|\bhas_combat\b", re.I)))


def needs(query: str) -> int:
    """The record format a query needs, from what it names."""
    return max([fmt for fmt, rx in _NEEDS if rx.search(query or "")] or [1])


def _card_table(conn: sqlite3.Connection, resolve=None) -> list[tuple]:
    """(grp_id, name, types, mv, fast, token) for every card the member's records
    and played lists name, through the reader every Arena page uses."""
    ids: set[int] = set()
    for (h,) in conn.execute("SELECT hand FROM arena_turn WHERE hand IS NOT NULL"):
        ids.update(x for x in json.loads(h) if x is not None)
    tokens: dict = {}
    for o, t in conn.execute("SELECT opening, tokens FROM arena_game"):
        if o:
            ids.update(x for x in json.loads(o) if x is not None)
        if t:
            tokens.update(json.loads(t))
    for row in conn.execute("SELECT grp_id, target_grp, cause_grp FROM arena_event"):
        ids.update(x for x in row if x is not None)
    for (g,) in conn.execute("SELECT DISTINCT grp_id FROM arena_board WHERE grp_id IS NOT NULL"):
        ids.add(g)
    for (dc,) in conn.execute("SELECT deck_cards FROM arena_match"):
        ids.update(AG._main(dc))
    named = AG._cards(conn, ids, resolve, tokens)
    oids = sorted({c["oracle_id"] for c in named.values() if c.get("oracle_id")})
    facts: dict[str, tuple] = {}
    for i in range(0, len(oids), 500):
        part = oids[i:i + 500]
        for o, tl, mv in conn.execute(
                f"SELECT oracle_id, type_line, mana_value FROM card WHERE oracle_id IN "
                f"({','.join('?' * len(part))})", part):
            facts[o] = (tl, mv)
    out = []
    for g, c in named.items():
        tl, mv = facts.get(c.get("oracle_id"), (None, None))
        is_token = c.get("oracle_id") is None and str(g) in {str(k) for k in tokens}
        fast = None if c.get("fast") is None else int(bool(c["fast"]))
        out.append((g, c["name"], tl, None if mv is None else int(mv), fast, int(is_token)))
    return out


def _authorize(action, arg1, arg2, dbname, source):
    """Reads through a view, of the temp `names` table, and nothing else. A
    query that names `deck` or `arena_event` directly is refused here, so
    "a note reads only the record, through the views" is the database's rule."""
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        # `names` by name too: inside a correlated EXISTS over a view, SQLite
        # reports the read with no database and no view (the first combat
        # probe, 2026-11-18). It is this module's own temp table of names.
        ok = source or dbname == "temp" or arg1 == "names"
        return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_DENY


def open_query(conn: sqlite3.Connection, resolve=None) -> sqlite3.Connection:
    """Make `conn` (a member's file, corpus attached) the connection notes run
    on: the names table and the views are created, THEN it goes `query_only`
    and gets the authorizer. Temp objects cannot be made once `query_only` is
    on, so the order is the point. Use a connection for nothing else after.

    The names are read BEFORE the temp table exists, and it is not called
    `card`: a temp `card` shadows the corpus's for every unqualified read on
    this connection, including the reader's own (`no such column: oracle_id`,
    the first probe, 2026-11-18)."""
    rows = _card_table(conn, resolve)
    conn.execute("""CREATE TEMP TABLE IF NOT EXISTS names (
        grp_id INTEGER PRIMARY KEY, name TEXT, types TEXT, mv INTEGER,
        fast INTEGER, token INTEGER)""")
    conn.execute("DELETE FROM temp.names")
    conn.executemany("INSERT OR REPLACE INTO temp.names VALUES (?,?,?,?,?,?)", rows)
    for name, sql in _VIEWS.items():
        conn.execute(f"DROP VIEW IF EXISTS temp.{name}")
        conn.execute(f"CREATE TEMP VIEW {name} AS {sql}")
    conn.commit()
    conn.execute("PRAGMA query_only = ON")
    conn.set_authorizer(_authorize)
    return conn


def run(qconn: sqlite3.Connection, query: str, deck: str) -> list[dict]:
    """Run one note's query; its rows, checked against the contract (D36).

    The contract: columns `match_id`, `game`, `applies`, `held`, and optionally
    `turn` (a turn-level note). `applies` is 1 where the claim's condition is
    met, `held` 1 where its outcome then happened. `:deck` is bound to the
    note's deck."""
    q = (query or "").strip().rstrip(";").strip()
    if not q:
        raise NoteError("the query is empty")
    if ";" in q:
        raise NoteError("one statement only: the query has a ';' in it")
    deadline = time.monotonic() + QUERY_SECONDS
    qconn.set_progress_handler(lambda: int(time.monotonic() > deadline), 5000)
    try:
        cur = qconn.execute(q, {"deck": deck} if ":deck" in q else {})
        cols = [d[0].lower() for d in cur.description or []]
        raw = cur.fetchmany(MAX_ROWS + 1)
    except sqlite3.DatabaseError as e:
        msg = str(e)
        if "interrupted" in msg:
            raise NoteError(f"the query ran longer than {QUERY_SECONDS:g}s") from None
        if "prohibited" in msg or "not authorized" in msg:
            raise NoteError(f"{msg}: a query reads only the views "
                            f"({', '.join(_VIEWS)})") from None
        raise NoteError(msg) from None
    finally:
        qconn.set_progress_handler(None, 0)
    missing = [c for c in ("match_id", "game", "applies", "held") if c not in cols]
    if missing:
        raise NoteError(f"the query must return {', '.join(missing)} "
                        f"(it returned {', '.join(cols) or 'no columns'})")
    if len(raw) > MAX_ROWS:
        raise NoteError(f"the query returned more than {MAX_ROWS} rows")
    rows = [dict(zip(cols, r)) for r in raw]
    turned = "turn" in cols
    seen = set()
    for r in rows:
        r["applies"] = 1 if r["applies"] else 0
        r["held"] = None if not r["applies"] or r["held"] is None else (1 if r["held"] else 0)
        key = (r["match_id"], r["game"], r.get("turn") if turned else None)
        if key in seen:
            raise NoteError("the query returned the same game twice"
                            + (" for one turn" if turned else
                               "; return one row per game, or add a turn column"))
        seen.add(key)
    return rows


# ===================================================================== count

def count(qconn: sqlite3.Connection, query: str, deck: str, since: str | None) -> dict:
    """What the engine makes of a note's rows. `since` is when the note was
    written: games played after it are "new" (the held-up test).

    Rows are kept only for complete games of the note's deck whose record is
    new enough for what the query names (`needs`); `older` says how many of
    the deck's games were too old to count."""
    rows = run(qconn, query, deck)
    need = needs(query)
    meta = {(r[0], r[1]): r for r in qconn.execute(
        "SELECT match_id, game, played_at, record FROM games WHERE deck = ?", (deck,))}
    ok = {k for k, m in meta.items() if (m[3] or 1) >= need}
    unit = "turn" if any("turn" in r for r in rows[:1]) else "game"
    kept = [r for r in rows if (r["match_id"], r["game"]) in ok and r["applies"]]

    def tally(rs):
        games = {(r["match_id"], r["game"]) for r in rs}
        units = len(rs)
        held = sum(1 for r in rs if r["held"])
        held_games = {(r["match_id"], r["game"]) for r in rs if r["held"]}
        return {"games": len(games), "units": units, "held": held,
                "held_games": len(held_games)}

    new = [r for r in kept if since and (meta[(r["match_id"], r["game"])][2] or "") > since]
    return {"unit": unit, "needs": need,
            "deck_games": len(meta), "counted_games": len(ok), "older": len(meta) - len(ok),
            **tally(kept),
            "new": tally(new),
            "applies_in": sorted({f"{r['match_id']}/{r['game']}" for r in kept}),
            "held_in": sorted({f"{r['match_id']}/{r['game']}" for r in kept if r["held"]})}


def standing(status: str, c: dict | None) -> tuple[str, str]:
    """(word, why) for the page, in plain words (D35). `status` is the model's
    side or Chris's; the rest is read from the count, so a re-count can move a
    note up or down without anyone touching it."""
    if status == "dismissed":
        return "dismissed", "You dismissed it."
    if status == "rejected":
        return "rejected", "The checker didn't think the count matches the sentence."
    if not c:
        return "proposed", "Not counted yet."
    if c.get("error"):
        return "broken", f"Its count stopped working: {c['error']}"
    if status == "proposed":
        return "proposed", "Waiting for the checker."
    games, units, held = c["games"], c["units"], c["held"]
    word = "turns" if c["unit"] == "turn" else "games"
    if games < MIN_HUNCH:
        return "waiting", (f"It applies in {games} of your games so far; it needs "
                           f"{MIN_HUNCH} before it says anything.")
    if held * 2 <= units:
        return "retired", f"It held in only {held} of {units} {word}."
    nw = c.get("new") or {}
    if nw.get("games", 0) >= MIN_NEW:
        if nw["held"] * 2 > nw["units"]:
            return "held up", (f"It held in {nw['held']} of {nw['units']} {word} played "
                               f"after it was written.")
        return "retired", (f"Games played after it disagree: it held in {nw['held']} of "
                           f"{nw['units']} {word}.")
    if games >= MIN_FINDING:
        return "finding", f"{games} games is enough to call it a pattern."
    return "hunch", f"{games} games is a hunch, not a pattern: a finding needs {MIN_FINDING}."


# ===================================================================== store

def propose(conn: sqlite3.Connection, *, deck: str, match_id: str, game: int, claim: str,
            query: str, cards: list[str], writer: str | None, counted: dict) -> int:
    cur = conn.execute(
        """INSERT INTO arena_note (deck, at, match_id, game, claim, query, cards, writer,
               status, count, counted_at) VALUES (?,?,?,?,?,?,?,?, 'proposed', ?, ?)""",
        (deck, _now(), match_id, game, claim.strip(), query.strip(), json.dumps(cards or []),
         writer, json.dumps(counted), _now()))
    conn.commit()
    return cur.lastrowid


def judge(conn: sqlite3.Connection, note_id: int, accept: bool, reason: str,
          reviewer: str | None) -> None:
    conn.execute("UPDATE arena_note SET status=?, verdict=?, reviewer=? WHERE id=?",
                 ("checked" if accept else "rejected", (reason or "").strip(), reviewer, note_id))
    conn.commit()


def dismiss(conn: sqlite3.Connection, note_id: int) -> bool:
    cur = conn.execute("UPDATE arena_note SET status='dismissed' WHERE id=?", (note_id,))
    conn.commit()
    return cur.rowcount > 0


def refile(conn: sqlite3.Connection) -> int:
    """File each note under the deck its source game counts for NOW (B5).

    A note's `deck` is `arenagame.group_key` as it stood when the note was
    written. A deck that isn't in Decks is keyed by its MTGA name, and bringing
    it in re-links its matches to `deck:<id>` (`arenalog.rematch`). The note
    kept `name:...`, so its query counted 0 games and it went quiet. On
    chris, 2026-11-19, the one checked note (the land-drop hunch, 15 games)
    was filed under `name:Mono Black Discard`. Ask works on a deck page, so
    that note could reach Ask only once the deck was brought in, and bringing
    it in was what silenced it. Returns how many notes moved."""
    moved = 0
    for nid, deck, did, dname in conn.execute(
            """SELECT n.id, n.deck, m.deck_id, m.deck_name FROM arena_note n
                 JOIN arena_match m ON m.match_id = n.match_id""").fetchall():
        now = AG.group_key(did, dname)
        if now != deck:
            conn.execute("UPDATE arena_note SET deck=? WHERE id=?", (now, nid))
            moved += 1
    if moved:
        conn.commit()
    return moved


def recount(conn: sqlite3.Connection, qconn: sqlite3.Connection) -> dict:
    """Re-run every live note's query and keep what it counts (D35: at each
    upload and nightly; queries only, no model). A query that now fails is kept
    with its error, so the page says its count stopped working rather than
    showing the last good number as current. Notes are refiled first
    (`refile`), so a note counts the games of the deck its game belongs to."""
    refiled = refile(conn)
    done = failed = 0
    for nid, deck, q, at in conn.execute(
            "SELECT id, deck, query, at FROM arena_note WHERE status != 'dismissed'").fetchall():
        try:
            c = count(qconn, q, deck, at)
        except NoteError as e:
            c, failed = {"error": str(e)}, failed + 1
        conn.execute("UPDATE arena_note SET count=?, counted_at=? WHERE id=?",
                     (json.dumps(c), _now(), nid))
        done += 1
    conn.commit()
    return {"notes": done, "failed": failed, "refiled": refiled}


def made_from(conn: sqlite3.Connection, match_id: str, game: int, since: str) -> list[int]:
    """Notes already written from the review kept at `since`: a second press
    of the same review costs nothing."""
    return [r[0] for r in conn.execute(
        "SELECT id FROM arena_note WHERE match_id=? AND game=? AND at >= ?",
        (match_id, game, since))]


def notes(conn: sqlite3.Connection, deck: str | None = None) -> dict:
    """ArenaNotes: every note, newest first, with its standing in plain words."""
    where, args = ("WHERE deck = ?", (deck,)) if deck else ("", ())
    out = []
    for r in conn.execute(
            f"""SELECT id, deck, at, match_id, game, claim, query, cards, writer, status,
                       verdict, reviewer, count, counted_at FROM arena_note {where}
                ORDER BY at DESC, id DESC""", args):
        c = json.loads(r[12]) if r[12] else None
        word, why = standing(r[9], c)
        used, use = recalled(word, r[1])
        out.append({"id": r[0], "deck": r[1], "at": r[2],
                    "from": {"match_id": r[3], "n": r[4]} if r[3] else None,
                    "claim": r[5], "query": r[6], "cards": json.loads(r[7] or "[]"),
                    "writer": r[8], "status": r[9], "verdict": r[10], "reviewer": r[11],
                    "count": c, "counted_at": r[13], "standing": word, "why": why,
                    "recalled": used, "recall": use})
    return {"notes": out}


# ==================================================================== recall
#
# B5: checked notes go to Brew and Ask, with the engine's count, every turn --
# the MTGA record's reasoning (brew._mtga_lines): in front of the model, not
# behind a tool it might not call. Decided with Chris 2026-11-19:
# - K1 (c): notes with a count behind them (held up, finding, hunch) AND the
#   retired ones, in a block of their own that says they did NOT hold. A
#   retired note is still checked -- its count measures what its sentence
#   says -- so "cast Portable Hole when you can" holding on 1 of 6 turns is a
#   fact about how he plays, as long as it never reads as advice.
# - K2 (a): this deck's notes only (in Brew, also its original's). Counts are
#   per deck: a Discard count in an Affinity conversation mixes populations.
# - K3 (a): each note on the Match log says whether Brew and Ask use it.

USED = ("held up", "finding", "hunch")      # strongest first
AGAINST = ("retired",)
RECALL_MAX = 8                              # per block; notes are 0-2 a review


def recalled(word: str, deck: str) -> tuple[bool, str]:
    """(Brew and Ask see it, the sentence that says so) for one note's
    standing word and deck key. Brew and Ask both work on a deck in Decks, so
    a note filed under an MTGA name reaches neither until that deck is
    brought in (`refile` then moves it)."""
    if word in USED or word in AGAINST:
        if not deck.startswith("deck:"):
            name = deck.split(":", 1)[1] or "that deck"
            return False, (f"Brew and Ask can use it once {name} is in your decks: bring it "
                           "in from your MTGA log.")
        if word in AGAINST:
            return True, "Brew and Ask see it as a note that didn't hold."
        return True, "Brew and Ask use this note."
    return False, {
        "waiting": f"Brew and Ask use it once it applies in {MIN_HUNCH} games.",
        "proposed": "Brew and Ask use it once it passes the check.",
        "rejected": "Brew and Ask don't use it: it didn't pass the check.",
        "broken": "Brew and Ask don't use it while its count isn't working.",
        "dismissed": "Brew and Ask don't use notes you dismissed.",
    }.get(word, "Brew and Ask don't use it.")


def tally(c: dict) -> str:
    """The count in words, as the Match log says it (MatchNotes' `tally`)."""
    if c["unit"] == "turn":
        return (f"held on {c['held']} of {c['units']} turn{'s' if c['units'] != 1 else ''}, "
                f"in {c['games']} game{'s' if c['games'] != 1 else ''}")
    return f"held in {c['held']} of {c['units']} game{'s' if c['units'] != 1 else ''}"


def recall(conn: sqlite3.Connection, decks: list[str]) -> dict:
    """{use: [...], against: [...]}: the checked notes on these decks (group
    keys) that Brew and Ask see, strongest then newest first, at most
    RECALL_MAX each. Each is a `notes()` row. Reads the stored count: a
    re-count runs at every upload and nightly, never at turn time."""
    if not decks:
        return {"use": [], "against": []}
    try:
        rows = [n for d in dict.fromkeys(decks) for n in notes(conn, d)["notes"]]
    except sqlite3.OperationalError:            # a member file older than B4
        return {"use": [], "against": []}
    rows.sort(key=lambda n: n["at"], reverse=True)          # newest first...
    rank = {w: i for i, w in enumerate(USED)}
    use = sorted((n for n in rows if n["standing"] in USED and n["recalled"]),
                 key=lambda n: rank[n["standing"]])          # ...inside each strength
    against = [n for n in rows if n["standing"] in AGAINST and n["recalled"]]
    return {"use": use[:RECALL_MAX], "against": against[:RECALL_MAX]}


def recall_lines(conn: sqlite3.Connection, decks: list[str],
                 labels: dict[str, str] | None = None) -> list[str]:
    """The block Brew and Ask read: `recall`, in words. `labels` names a deck
    key that isn't the deck being talked about ("this build's original")."""
    r = recall(conn, decks)
    if not (r["use"] or r["against"]):
        return []
    labels = labels or {}

    def line(n):
        tag = f" (from {labels[n['deck']]})" if n["deck"] in labels else ""
        why = f" {n['why']}" if n["standing"] in ("held up", "retired") else ""
        return f"- {n['standing']}{tag}: \"{n['claim']}\" -- {tally(n['count'])}.{why}"

    out = ["\nNOTES FROM THE PLAYER'S OWN GAMES (checked notes about this deck on MTGA). "
           "Each sentence was proposed by an AI from one of the player's game reviews, and a "
           "second AI checked that its count measures what the sentence says. Every number is "
           "Whetstone's count over the player's recorded games, re-run at each upload: cite it "
           "as given, never stronger. A hunch (3 to 24 games) is a hunch: say so. A finding has "
           "25 games or more; \"held up\" means games played after the note was written agree. "
           "Bring a note up only where the question touches how they play this deck."]
    if r["use"]:
        out += [line(n) for n in r["use"]]
    if r["against"]:
        out.append("NOTES THAT DID NOT HOLD (checked, then the count went against them). The "
                   "sentence is NOT true of their games, so never give it as advice. You may say "
                   "what the count shows either way round (\"held on 1 of 6 turns\" is \"on 5 of "
                   "6 turns they didn't\"), at the same strength:")
        out += [line(n) for n in r["against"]]
    return out


# ==================================================================== models

def _text(provider, system: str, user: str, max_tokens: int) -> str:
    from .advisor import events
    chunks = []
    for ev in events(provider, [{"type": "text", "text": system}],
                     [{"role": "user", "content": user}], max_tokens):
        if ev.get("type") == "text" and ev.get("text"):
            chunks.append(ev["text"])
    return "".join(chunks)


def _json(text: str) -> dict:
    """The one JSON object a model was asked to answer with. Not a stream the
    page renders (that is the `delta` trap CLAUDE.md names); an internal call
    whose whole answer is the object, so taking the outermost braces is safe."""
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("the answer held no JSON object")
    return json.loads(text[a:b + 1])


WRITER_SYSTEM = """You turn a game review's "What to try" lines into NOTES the engine can count across a player's Magic: the Gathering Arena games.

A note is one claim in one plain sentence, and one SQLite query that says, for each game (or each turn) of this deck, whether the claim's condition was met there (`applies`) and whether its outcome then happened (`held`). The ENGINE counts the rows; you never count. So the claim must have the shape "When <condition>, <outcome>." and say what usually happens, never a number.

RULES
- 0 to {max_notes} notes. Only from a "What to try" line, or a "Turning points" line that suggests a habit. A line about one moment that no other game could repeat is not a note: skip it. Writing no notes is a fine answer.
- The condition and the outcome must both be things the record holds (below). If the record can't tell either, skip the line.
- The sentence is for the player: plain words, card names exact, no SQL words, under 25 words.
- The query reads ONLY the views below. Return columns: match_id, game, applies, held, and `turn` too when the claim is about turns rather than whole games. Return a row for every game (or turn) of the deck, with applies = 0 where the condition isn't met, so the engine and the checker can see both sides. `held` is 1 or 0 where applies = 1, NULL otherwise. One row per game (or per game and turn).
- Filter to the deck with `games.deck = :deck` (the engine binds it). Join everything else to `games` on match_id and game.
- `cards`: the exact names of the cards the claim is about (empty if none).
- A claim that needs the board must use the `board` view; one that needs combat must use the combat event kinds. The engine counts only games whose record has them.

{views}

ANSWER with ONLY this JSON object, nothing before or after it:
{{"notes": [{{"claim": "...", "cards": ["..."], "query": "SELECT ..."}}]}}"""

REVIEWER_SYSTEM = """You check one NOTE about a player's Magic: the Gathering Arena games before the engine counts it. Your job is to DISPROVE it. Accept only a note you could not break.

A note is a claim ("When <condition>, <outcome>.") and a SQLite query that marks, game by game (or turn by turn), whether the condition applied (`applies`) and whether the outcome happened (`held`). The engine counts the rows; you don't judge whether the claim is TRUE. You judge whether the query COUNTS WHAT THE SENTENCE MEANS, and whether its rows match the games.

REJECT when any of these is so:
- The query's `applies` is a different condition from the sentence's: wider, narrower, the wrong player ("you" vs "them"), the wrong turns (theirs counted as yours), the wrong moment (end of turn vs start), a different card or card type.
- Its `held` is a different outcome from the sentence's: e.g. "lost" counted as "conceded", "never cast" counted as "drawn and not cast that turn", "stuck" (could have cast, didn't) confused with "held" (an instant kept up on purpose).
- A row disagrees with the record of a game shown to you: the condition or the outcome isn't what that game shows.
- The sentence can't be checked from the record at all (hidden information, intent), or is true by definition.
Be concrete: name the game and the turn when a row is wrong.

{views}

ANSWER with ONLY this JSON object, nothing before or after it:
{{"verdict": "accept" or "reject", "reason": "one plain sentence a player can read"}}"""


def write(provider, *, review: str, record: str, deck: str, deck_name: str,
          qconn: sqlite3.Connection, since: str) -> list[dict]:
    """Notes from one kept review (D31): the writer's claims, each counted.

    A query that fails or breaks the contract goes back to the writer ONCE,
    with the engine's message, before the note is dropped. Returns
    [{claim, cards, query, count}] for the queries that ran; nothing stored."""
    system = WRITER_SYSTEM.format(max_notes=MAX_NOTES, views=VIEW_GUIDE)
    user = (f"The deck: {deck_name}.\n\nTHE REVIEW\n{review.strip()}\n\n"
            f"THE GAME IT REVIEWED (the record)\n{record.strip()}")
    got = _json(_text(provider, system, user, WRITER_MAX_TOKENS)).get("notes") or []
    out = []
    for n in got[:MAX_NOTES]:
        claim, query = (n.get("claim") or "").strip(), (n.get("query") or "").strip()
        if not claim or not query:
            continue
        try:
            c = count(qconn, query, deck, since)
        except NoteError as e:
            fix = (f"Your note \"{claim}\" has a query the engine could not run: {e}. "
                   f"Answer with the same JSON shape, holding only that note, fixed.\n\n"
                   f"The query was:\n{query}")
            try:
                again = (_json(_text(provider, system, user + "\n\n" + fix,
                                     WRITER_MAX_TOKENS)).get("notes") or [None])[0] or {}
                query = (again.get("query") or "").strip()
                c = count(qconn, query, deck, since)
            except (NoteError, ValueError):
                continue
        out.append({"claim": claim, "cards": [str(x) for x in n.get("cards") or []],
                    "query": query, "count": c})
    return out


def evidence(c: dict, k: int = 3) -> list[tuple[str, int]]:
    """The games the reviewer reads (D33): 2 where the note held and 1 where
    it applied and didn't, newest first; fewer when there are fewer."""
    held = [g for g in reversed(c.get("held_in") or [])]
    missed = [g for g in reversed(c.get("applies_in") or []) if g not in set(held)]
    pick = held[:2] + missed[:1]
    for g in held[2:] + missed[1:]:
        if len(pick) >= k:
            break
        pick.append(g)
    return [(g.rsplit("/", 1)[0], int(g.rsplit("/", 1)[1])) for g in pick[:k]]


def check(provider, *, claim: str, query: str, rows: list[dict], records: list[str]) -> dict:
    """The reviewer's verdict on one note (D33): {accept, reason}. It never sees
    the writer's reasoning, only what the note says and what the record holds."""
    system = REVIEWER_SYSTEM.format(views=VIEW_GUIDE)
    shown = "\n".join(
        f"{r['match_id'][:8]} game {r['game']}"
        + (f" turn {r['turn']}" if r.get("turn") is not None else "")
        + f": applies={r['applies']} held={'' if r['held'] is None else r['held']}"
        for r in rows[:400])
    user = (f"THE NOTE\nClaim: {claim}\n\nQuery:\n{query}\n\n"
            f"ITS ROWS (match id shortened to 8 characters)\n{shown}\n\n"
            + "\n\n".join(f"GAME {i + 1} OF {len(records)}, ITS RECORD\n{t.strip()}"
                          for i, t in enumerate(records)))
    v = _json(_text(provider, system, user, REVIEWER_MAX_TOKENS))
    verdict = str(v.get("verdict") or "").strip().lower()
    if verdict not in ("accept", "reject"):
        raise ValueError(f"the checker answered {verdict!r}, not accept or reject")
    return {"accept": verdict == "accept", "reason": str(v.get("reason") or "").strip()}


# ============================================================== orchestration

def check_note(conn: sqlite3.Connection, qconn: sqlite3.Connection, note_id: int,
               checker) -> dict:
    """Run the checker on one stored note and keep its verdict (D33), under the
    model that gave it. The games it reads are picked by `evidence` from a
    fresh count."""
    from . import advisor, gamereview as GR
    r = conn.execute("SELECT deck, claim, query, at FROM arena_note WHERE id=?",
                     (note_id,)).fetchone()
    if r is None:
        raise LookupError(f"no note {note_id}")
    deck, claim, query, at = r
    c = count(qconn, query, deck, at)
    rows = run(qconn, query, deck)
    records = []
    for m, k in evidence(c):
        g = AG.game(conn, m, k)
        if g is not None:
            records.append(GR.record_text(g))
    v = check(checker, claim=claim, query=query, rows=rows, records=records)
    judge(conn, note_id, v["accept"], v["reason"], advisor.answered_by(checker))
    return v


def make(conn: sqlite3.Connection, qconn: sqlite3.Connection, match_id: str, n: int,
         writer, checker) -> dict:
    """Notes from the review kept with one game (D31), each counted and then
    checked (D33). A second press of the same review returns what the first
    made and calls no model. A checker that fails leaves its note "proposed";
    the page can ask again (`check_note`).

    Each note keeps the model that answered. Until 2026-12-16 it kept the
    Claude name the route had asked for, which another provider ignores, so a
    note GLM wrote was filed as `claude-sonnet-5`'s."""
    from . import advisor, gamereview as GR
    kept = GR.kept(conn, match_id, n)
    if kept is None:
        raise LookupError("That game has no review to make notes from.")
    have = made_from(conn, match_id, n, kept["at"])
    if have:
        return {"made": have, "new": False, "errors": []}
    g = AG.game(conn, match_id, n)
    if g is None:
        raise LookupError(GR.NO_RECORD)
    deck = g["group"]
    deck_name = (g.get("deck") or {}).get("name") or g.get("deck_name") or "this deck"
    drafted = write(writer, review=kept["text"], record=GR.record_text(g), deck=deck,
                    deck_name=deck_name, qconn=qconn, since=_now())
    wrote = advisor.answered_by(writer)
    made, errors = [], []
    for d in drafted:
        nid = propose(conn, deck=deck, match_id=match_id, game=n, claim=d["claim"],
                      query=d["query"], cards=d["cards"], writer=wrote,
                      counted=d["count"])
        made.append(nid)
        try:
            check_note(conn, qconn, nid, checker)
        except Exception as e:      # the note stays proposed; the page can ask again
            errors.append(f"note {nid}: the checker didn't answer ({e})")
    return {"made": made, "new": True, "errors": errors}


def recount_member(user: str) -> dict:
    """`recount` for one member, on its own two connections: the member's file
    to write the counts, and a `query_only` one to run the queries on."""
    from . import db
    w = db.connect(user)
    try:
        if not w.execute("SELECT 1 FROM arena_note WHERE status != 'dismissed' LIMIT 1").fetchone():
            return {"notes": 0, "failed": 0, "refiled": 0}
        q = open_query(db.connect(user, corpus_readonly=True))
        try:
            return recount(w, q)
        finally:
            q.close()
    finally:
        w.close()
