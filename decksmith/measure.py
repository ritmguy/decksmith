"""A deck measured as one dict, for the Brew model and for comparison
(plans/brew.md). Owned by P3b.

`measure`'s top-level keys are a CONTRACT: `brew_risk.metric` stores dotted
paths into its result (D13), and `compare` walks the same keys (D26). See the
docstring of `tools.measure` for the shape.

**Nothing here is computed for the first time.** Every number is the one the
deck page already shows, read through the function that page reads it from:
`audit.deck_stats` and `stat_baselines` (the strip), `mana` (castability),
`role_budget` (the role bands), `mechanics.themes` (the themes panel),
`audit.audit` (the findings). A second implementation is how the model and the
page would come to disagree about the same deck -- the sweep lesson this
codebase keeps re-learning.

**Findings are FRESH, never the last persisted run.** A Brew draft changes
every turn, and a persisted run is a snapshot of whenever the deck was last
audited: memory `persisted-findings-go-stale` records screenshot verification
passing against findings that no longer described the deck. `audit.audit`
warm is 0.06-0.4s on the live decks (measured 2026-10-08: 194 Modern 0.06s,
211 Standard 0.09s, 196 Commander 0.39s), so running it in memory on every call
costs less than one model token stream, and nothing is written -- a read tool
must never write (tools.py: that is what makes a failed turn retryable).

**A list that is not a saved deck** (a version, D25) is measured by building a
throwaway member database holding just that deck -- an in-memory file with the
corpus attached read-only -- and running the SAME `_measure` on it. Not a
temporary deck inside the member's own file under a SAVEPOINT: a dozen engine
modules run under `_measure`, any one `conn.commit()` among them would make the
temporary deck permanent, and the savepoint would hold the member's write lock
for the whole measurement. Not a measure-from-rows reimplementation either:
that is the second copy of every number this module exists not to have. The
scratch file costs ~50ms (deck 194 warm, 2026-10-08: 0.21s as a list against
0.14s as itself) and cannot leak anything into the member's database, because
it is not the member's database.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

from . import archetypes, audit, brew, db, formats, mana, mechanics, role_budget, sheet
from .findings import SEVERITY_ORDER
from .formats import SIZE_ZONES
from .tools import ToolError


class NotFound(ToolError, ValueError):
    """A deck or version id this member's database does not hold.

    Both bases on purpose. The model asking for `deck:999` is a mistake it can
    correct, so `tools.call` must hand it back as a tool result (ToolError),
    not crash the turn. A web route asking for it wants a 404, and catches the
    `ValueError` the compare contract promises. The connection is the member's
    own file, so "not found" and "not yours" are the same answer (db.py)."""


def _deck_row(conn: sqlite3.Connection, deck_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM deck WHERE id=?", (deck_id,)).fetchone()
    if not row:
        raise NotFound(f"no deck {deck_id} in this library")
    return row


def _brew_status(conn: sqlite3.Connection, deck_id: int) -> str | None:
    """`brew.status` for this deck, or None when it is not a Brew build -- or
    when the database predates the table (`connect_shared`'s in-memory user,
    a file not yet migrated)."""
    try:
        row = conn.execute("SELECT status FROM brew WHERE deck_id=?",
                           (deck_id,)).fetchone()
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        return None
    return row[0] if row else None


def target_library(conn: sqlite3.Connection, deck_id: int,
                   rules: formats.Format) -> int:
    """The library this deck WILL be drawn from: its maindeck, or the format's
    size when it is still short of it.

    `mana.library_size` is the right number for a finished deck and the wrong
    one for a draft. A 16-card Brew core with no lands is a 16-card library to
    the hypergeometric, and every probability it gives describes a deck that
    will never be played. Measured against the size it is being built TO, the
    same sources give a number that only rises as sources are added -- which
    is what D13 needs, since a risk re-raises when its number gets worse. For a
    finished deck the two are identical. Commander's commander starts in the
    command zone, so its library is the size minus that zone (99), as
    `library_size` already says.
    """
    lib = mana.library_size(conn, deck_id)
    cmd = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM deck_card WHERE deck_id=? AND zone='commander'",
        (deck_id,)).fetchone()[0]
    return max(lib, rules.deck_size - cmd)


def _castability(conn: sqlite3.Connection, deck_id: int, pop: int) -> list[dict]:
    """`mana.castability`, re-read at `pop` when the deck is short of it.

    The binding colour and pip count are mana.py's choice; only the
    probability and the sources it would need are re-evaluated at the size the
    deck is being built to (see `target_library`). For a full deck nothing is
    re-evaluated and the rows are the deck page's own.
    """
    lib = mana.library_size(conn, deck_id)
    out = []
    for r in mana.castability(conn, deck_id):
        p, need = r["p"], r["want"]
        if pop != lib:
            seen = mana.cards_seen(r["turn"])
            p = mana.p_have(r["pips"], seen, r["have"], pop)
            need = mana.sources_needed(r["pips"], seen, pop)
        out.append({"card": r["name"], "pips": r["color"] * r["pips"],
                    "colour": r["color"], "turn": r["turn"], "p": round(p, 3),
                    "have": r["have"], "need": need})
    out.sort(key=lambda r: (r["p"], r["card"]))
    return out


def _roles(conn: sqlite3.Connection, deck_id: int, fmt: str,
           cls: dict | None) -> dict:
    """{role: {n, band}} and the band's population, in the unit the audit's
    ROLE_BUDGET finding reads: copies of the maindeck in a constructed format
    (four Fatal Push are four slots of removal), distinct cards across main
    and commander in Commander.

    Every role the deck holds is listed, not only the banded ones, so
    `counterspell` -- which has no band anywhere -- still has a number for a
    risk to be recorded against. `band` is None where no population gives one:
    a constructed deck the matcher could not place, or an archetype under
    `role_budget.MIN_FIELD_N` decks.
    """
    if formats.get(fmt).population == formats.FIELD:
        counts = role_budget.role_counts(conn, deck_id, copies=True, zone="main")
        bud = (role_budget.evaluate_field(conn, deck_id, fmt, cls["archetype"])
               if cls and cls["kind"] in ("archetype", "declared") else None)
    else:
        counts = role_budget.role_counts(conn, deck_id)
        bud = role_budget.evaluate(conn, deck_id)
    bands = {r["role"]: [r["low"], r["high"]] for r in (bud or {}).get("rows") or []}
    return {role: {"n": counts.get(role, 0), "band": bands.get(role)}
            for role in sorted(set(counts) | set(bands))}


def _themes(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    """`mechanics.themes`, compact: the model needs what the deck is built
    around and whether it is fed, not the forty card names behind each count
    (the deck page has those)."""
    return [{"subject": t["subject"], "label": t["label"],
             "payoffs": t["payoffs"], "enablers": t["enablers"],
             "underfed": t["underfed"]}
            for t in mechanics.themes(conn, deck_id)["themes"]]


def _pairings(conn: sqlite3.Connection, deck_id: int, themes: list[dict]) -> list[dict]:
    """`mechanics.pairings`, minus the subjects `themes` already reports: what
    one card wants and which others feed it. The model saw themes only, and
    lost how cards coordinate -- brew 218 cut every Thopter its three
    Retrofitter Foundries could sacrifice, and Mox Amber's legends one at a
    time, with a theme reading of "artifacts" in front of it the whole way."""
    return mechanics.pairings(conn, deck_id, skip={t["subject"] for t in themes})


def _wildcards(conn: sqlite3.Connection, deck_id: int) -> dict | None:
    """The Arena cost (D16), or None until `wildcards.deck_cost` exists.

    P1 writes it during the same parallel build; until it lands it raises
    `NotImplementedError`, and a measurement that crashed on that would take
    every other number down with it. None is the honest "not computed yet".
    """
    from . import wildcards
    try:
        return wildcards.deck_cost(conn, deck_id)
    except NotImplementedError:
        return None


def _population(sb: dict, rules: formats.Format) -> tuple[int, str, bool]:
    """(n, label, reliable) for the population the deck's bands come from.

    The same baseline the deck page's strip reads (`audit.stat_baselines`), so
    the model is told the population the page prints. RELIABLE means a band
    was read from a population big enough to mean something:

      * constructed -- the deck's OWN archetype, with at least
        `role_budget.MIN_FIELD_N` decks. A format-wide band is not reliable
        even at 15,409 decks: S5 measured Modern `sources` at 17-42 across
        the field, a band that calls nearly anything typical.
      * Commander -- the precon/player population, at `audit.MIN_POPULATION`.

    Historic has no field until P1's magic.gg ingest lands, so it reads 0 and
    unreliable rather than borrowing Modern's.
    """
    n = sb.get("n") or 0
    if not n:
        return 0, f"no {rules.name} tournament field is loaded", False
    if rules.population == formats.FIELD:
        if sb.get("archetype"):
            return n, sb["label"], n >= role_budget.MIN_FIELD_N
        return n, (f"{sb['label']}, format-wide: no archetype matched, so the "
                   f"bands span every deck in the format"), False
    return n, sb.get("label") or "", n >= audit.MIN_POPULATION


def _measure(conn: sqlite3.Connection, deck_id: int) -> dict:
    """The measurement itself, on whichever database holds the deck."""
    row = _deck_row(conn, deck_id)
    fmt = row["format"]
    rules = formats.get(fmt)
    s = audit.deck_stats(conn, deck_id, fmt=fmt)
    side = conn.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM deck_card WHERE deck_id=? AND zone='side'",
        (deck_id,)).fetchone()[0]

    cls = (archetypes.classify_deck(conn, deck_id, fmt)
           if rules.population == formats.FIELD else None)
    sb = audit.stat_baselines(conn, deck_id, fmt)
    bands = sb.get("bands") or {}
    n, label, reliable = _population(sb, rules)

    # The curve the deck page draws (`sheet.curve`, copies, modal_dfcs as the
    # spells they also are) beside the average the strip prints and bands
    # (`deck_stats`, one per distinct nonland card -- the unit the field's
    # band was taken in). Two definitions, both the page's own.
    cards = [dict(r) for r in conn.execute(
        """SELECT dc.zone, dc.quantity, c.type_line, c.mana_value
           FROM deck_card dc JOIN card c USING(oracle_id) WHERE dc.deck_id=?""",
        (deck_id,))]
    curve = sheet.curve(cards)

    findings = sorted(audit.audit(conn, deck_id),
                      key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["code"]))
    themes = _themes(conn, deck_id)
    return {
        "deck": {"id": row["id"], "name": row["name"], "format": fmt},
        "size": {"main": s["size"], "side": side, "target": rules.deck_size},
        "lands": {"n": s["lands"], "band": list(bands["lands"]) if "lands" in bands else None},
        "curve": {"buckets": curve["buckets"], "avg": round(s["avg_mv"], 2),
                  "band": list(bands["avg_mv"]) if "avg_mv" in bands else None},
        "sources": mana.source_counts(conn, deck_id),
        "castability": _castability(conn, deck_id, target_library(conn, deck_id, rules)),
        "roles": _roles(conn, deck_id, fmt, cls),
        "themes": themes,
        "pairings": _pairings(conn, deck_id, themes),
        "wildcards": _wildcards(conn, deck_id),
        # How likely a win condition shows up, for a Brew build: brew 216
        # banked on 4 copies of two cards, 52.8% to have seen one by turn 4.
        # A path like any other, so a risk can be recorded on it (D13).
        "wincons": brew.wincon_numbers(conn, deck_id),
        "findings": [{"code": f["code"], "severity": f["severity"],
                      "claim": f["claim"]} for f in findings],
        "population": n,
        "population_label": label,
        "reliable": reliable,
        "archetype": cls,
        "draft": audit.draft_under_size(conn, deck_id, rules, s["size"]),
        **_commander_numbers(conn, deck_id, fmt, rules, s),
    }


def _commander_numbers(conn: sqlite3.Connection, deck_id: int, fmt: str,
                       rules: formats.Format, s: dict) -> dict:
    """`bill` and `bracket` for a Commander deck (brew-merge M9): paths like
    any other, so a Brew risk kept over a budget or above a target bracket is
    re-raised on evidence (D13) the way `sources.U` is. `bill` is the paper
    cost at each card's cheapest printing (absent in Brawl, which is crafted:
    `wildcards`); `bracket` the one `audit.detect_bracket` reads, as a number
    (1 is "1-2"). A 60-card deck has neither: no bracket (S11), and its bill
    is the page's business, not a measurement."""
    if not rules.has_commander:
        return {}
    from . import brew
    out = {"bracket": audit.detect_bracket(
        conn, s, audit.combos_present(conn, deck_id, fmt=fmt))[0]}
    if fmt not in brew._ARENA:
        out["bill"] = brew.bill_usd(conn, [
            {"oracle_id": o, "zone": z, "quantity": q} for o, z, q in conn.execute(
                "SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?",
                (deck_id,))])
    return out


def measure(conn: sqlite3.Connection, deck_id: int) -> dict:
    """One of the member's decks, measured now. Raises NotFound for an id this
    member's database does not hold."""
    return _measure(conn, deck_id)


def _corpus_path(conn: sqlite3.Connection) -> str:
    """The corpus file THIS connection reads -- the tests attach a temporary
    copy, and measuring a version against a different corpus than the deck
    it is compared with would make every delta partly a corpus difference."""
    rows = {r[1]: r[2] for r in conn.execute("PRAGMA database_list")}
    return rows.get("corpus") or str(db.CORPUS_PATH)


def _scratch(conn: sqlite3.Connection) -> sqlite3.Connection:
    """An empty member database in memory with the same corpus attached
    read-only: `db.connect_shared`'s shape, on this connection's corpus."""
    s = db._tune(sqlite3.connect(":memory:"))
    s.executescript(db.USER_SCHEMA_PATH.read_text())
    s.execute("ATTACH DATABASE ? AS corpus", (f"file:{_corpus_path(conn)}?mode=ro",))
    return s


@contextmanager
def scratch_deck(conn: sqlite3.Connection, deck_id: int, cards: list[dict],
                 notes: list[dict] | None = None) -> Iterator[sqlite3.Connection]:
    """A throwaway member database in which deck `deck_id` holds `cards`
    ([{oracle_id, zone, quantity}]) and nothing else changed: any engine read
    run on the connection it yields sees the deck "as if".

    The deck lends what is not a card -- its name, format, declared
    archetype and Brew status, thesis and each card's filing -- and the
    member's collection comes along, so a land plan's "owned" reads the same
    either way. `notes` ({oracle_id, zone, package, kind, why}) are laid over
    the deck's own filings: a Brew turn's pencilled adds are filed as they
    were proposed, so a card filed `wincon` this turn counts in `wincons`
    before the turn has written anything (brew-polish item 6a).

    Built for versions (D25), and since 2026-10-13 for a Brew turn's own
    proposal too: brew 218's `start_from` turn measured an EMPTY draft,
    because every read went to `deck_card` and the started deck was not in it
    until the turn ended. ~50ms, closed on exit, never the member's file.
    """
    row = _deck_row(conn, deck_id)
    merged: dict[tuple[str, str], int] = {}
    for c in cards:
        k = (c["oracle_id"], c.get("zone") or "main")
        merged[k] = merged.get(k, 0) + int(c.get("quantity") or 0)
    s = _scratch(conn)
    try:
        s.execute("""INSERT INTO deck (id, name, format, source, archetype,
                                       created_at, updated_at)
                     VALUES (?,?,?,?,?,?,?)""",
                  (row["id"], row["name"], row["format"], row["source"],
                   row["archetype"], row["created_at"], row["updated_at"]))
        s.executemany("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)"
                      " VALUES (?,?,?,?)",
                      [(deck_id, o, z, q) for (o, z), q in merged.items() if q > 0])
        status = _brew_status(conn, deck_id)
        if status:
            # The thesis and each card's filing come too, so a version's
            # `wincons` counts by today's thesis: "how many win-con copies
            # did this list have", read the same way on both sides.
            b = conn.execute("SELECT thesis FROM brew WHERE deck_id=?", (deck_id,)).fetchone()
            s.execute("INSERT INTO brew (deck_id, status, thesis, created_at, updated_at)"
                      " VALUES (?,?,?,'','')", (deck_id, status, b[0]))
            s.executemany(
                "INSERT INTO deck_card_note (deck_id, oracle_id, zone, package, kind, why)"
                " VALUES (?,?,?,?,?,?)",
                conn.execute("SELECT deck_id, oracle_id, zone, package, kind, why"
                             " FROM deck_card_note WHERE deck_id=?", (deck_id,)).fetchall())
        for n in notes or []:
            s.execute(
                """INSERT INTO deck_card_note (deck_id, oracle_id, zone, package, kind, why)
                   VALUES (?,?,?,?,?,?)
                   ON CONFLICT(deck_id, oracle_id, zone) DO UPDATE SET
                     package=excluded.package, kind=excluded.kind, why=excluded.why""",
                (deck_id, n["oracle_id"], n.get("zone") or "main", n.get("package"),
                 n.get("kind"), n.get("why")))
        s.executemany("INSERT INTO collection_item (oracle_id, quantity) VALUES (?,?)",
                      conn.execute("""SELECT oracle_id, SUM(quantity) FROM collection_item
                                      WHERE oracle_id IS NOT NULL GROUP BY oracle_id""").fetchall())
        s.commit()
        yield s
    finally:
        s.close()


def measure_cards(conn: sqlite3.Connection, deck_id: int,
                  cards: list[dict]) -> dict:
    """Deck `deck_id` measured as if `cards` ([{oracle_id, zone, quantity}])
    were its list: a saved version (D25) measured exactly as the deck itself
    would be (`scratch_deck`)."""
    with scratch_deck(conn, deck_id, cards) as s:
        return _measure(s, deck_id)


def metric(result: dict, path: str) -> float | None:
    """A dotted path into a `measure` result ("sources.U",
    "roles.counterspell.n"), or None when the path does not exist.

    Lists are addressed by what their items are called, not by position:
    "castability.Counterspell.p", "themes.tokens.payoffs" -- a position moves
    every time the list is re-sorted, and a risk saved against "the third
    worst card" would silently start tracking a different one. A list of
    plain numbers (`curve.buckets.2`) is addressed by index. Card names hold
    dots ("Dr. Julius Jumblemorph") and commas, so a name is matched against
    the longest run of segments that names an item, not one segment.
    Matching ignores case, because the path is written by a model.

    A bool is not a measurement, so it reads None rather than 1.0.

    A path that ends on a dict with a numeric `n` reads that `n`: "lands" is
    `lands.n`, "roles.removal_spot" its count. Brew 218's turn 7 tried to
    record a risk on `lands` and was told measure had no number there, when
    the number the person was overruling was right under it (2026-10-13).
    """
    parts = (path or "").split(".")
    node, i = result, 0
    while i < len(parts):
        nxt = None
        if isinstance(node, dict):
            for j in range(len(parts), i, -1):
                key = ".".join(parts[i:j])
                hit = key if key in node else next(
                    (k for k in node if str(k).casefold() == key.casefold()), None)
                if hit is not None:
                    nxt, i = node[hit], j
                    break
        elif isinstance(node, list):
            seg = parts[i]
            if seg.isdigit() and all(not isinstance(x, (dict, list)) for x in node):
                if int(seg) < len(node):
                    nxt, i = node[int(seg)], i + 1
            else:
                for j in range(len(parts), i, -1):
                    key = ".".join(parts[i:j]).casefold()
                    item = next((x for x in node if isinstance(x, dict) and key in {
                        str(x.get(f) or "").casefold()
                        for f in ("card", "subject", "name", "code")}), None)
                    if item is not None:
                        nxt, i = item, j
                        break
        if nxt is None:
            return None
        node = nxt
    if isinstance(node, dict) and isinstance(node.get("n"), (int, float)):
        node = node["n"]
    if isinstance(node, bool) or not isinstance(node, (int, float)):
        return None
    return float(node)


def _brew_ids(conn: sqlite3.Connection) -> set[int]:
    try:
        return {r[0] for r in conn.execute("SELECT deck_id FROM brew")}
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        return set()


def my_decks(conn: sqlite3.Connection) -> dict:
    """The member's library (D23), newest change first: what a deck is called,
    what it is, and how big, so the model can pick one to read with `deck`.

    `archetype` is what the deck page would call it -- the person's own
    declaration, else the matcher's when it is sure -- and None for a colour
    bucket, which is not an archetype (`archetypes.classify_deck`). Commander
    decks have no archetype; their commander says what they are.

    Main decks only (brew-apply.md D43): a brew OF a deck is left out. Decks
    217 and 218 both answered "my Affinity deck", which sent the model to
    "if two of their decks could be meant, ask which" over a copy the person
    never meant. A brew with no original (216, The Theorist) IS a deck and
    stays, flagged `brew`.
    """
    from . import brew as B
    brews = _brew_ids(conn)
    copies = set(B.originals(conn))
    zones = ",".join("?" * len(SIZE_ZONES))
    out = []
    for r in conn.execute(f"""
            SELECT d.id, d.name, d.format, d.updated_at,
                   (SELECT COALESCE(SUM(quantity), 0) FROM deck_card
                     WHERE deck_id=d.id AND zone IN ({zones})) main,
                   (SELECT COALESCE(SUM(quantity), 0) FROM deck_card
                     WHERE deck_id=d.id AND zone='side') side,
                   (SELECT group_concat(c.name, ' & ') FROM deck_card dc
                     JOIN card c USING(oracle_id)
                     WHERE dc.deck_id=d.id AND dc.zone='commander') commander
            FROM deck d ORDER BY d.updated_at DESC, d.id DESC""",
            SIZE_ZONES).fetchall():
        if r["id"] in copies:
            continue
        arch = None
        try:
            rules = formats.get(r["format"])
        except ValueError:
            rules = None
        if rules and rules.population == formats.FIELD:
            cls = archetypes.classify_deck(conn, r["id"], r["format"])
            arch = cls["archetype"] if cls["kind"] in ("archetype", "declared") else None
        out.append({"id": r["id"], "name": r["name"], "format": r["format"],
                    "archetype": arch, "commander": r["commander"],
                    "cards": r["main"], "side": r["side"],
                    "updated_at": r["updated_at"], "brew": r["id"] in brews})
    return {"decks": out}


def deck(conn: sqlite3.Connection, deck_id: int) -> dict:
    """One of the member's decks: `measure`'s result with the list beside it,
    so a path that means something in `measure` means the same here.

    The list is compact -- name, count, zone, cost, type -- because this goes
    to a model; the deck page has the art and the roles.
    """
    from .cardtext import cost_sql
    out = _measure(conn, deck_id)
    row = _deck_row(conn, deck_id)
    out["deck"] |= {"updated_at": row["updated_at"],
                    "brew": _brew_status(conn, deck_id) is not None}
    out["cards"] = [dict(r) for r in conn.execute(
        f"""SELECT c.name, dc.quantity qty, dc.zone, {cost_sql('c')} cost,
                   c.type_line type
            FROM deck_card dc JOIN card c USING(oracle_id) WHERE dc.deck_id=?
            ORDER BY dc.zone <> 'commander', dc.zone, c.mana_value, c.name""",
        (deck_id,))]
    return out
