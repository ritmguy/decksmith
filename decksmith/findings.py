"""Findings, normalised into four shapes any renderer can draw.

**The problem this solves.** `finding.evidence` is a JSON blob whose structure
is different for every code, and the terminal renderer was a 30-line if/elif
chain reaching into each one. A card you could add is spelled three ways across
four codes -- `options[].add`, `picks[].name`, bare strings in `candidates[]` --
and its price is `price` here and `cost` there. With one consumer that is
untidy. With two it is a silent bug: rename a key and the web view renders an
empty box while the terminal keeps working.

Sorting the live codes by what their evidence *is* rather than what it is called,
there are only four shapes:

    card_list   things you could add or cut, each with a name and maybe a price
    table       rows of measurements with columns
    bands       a value against an expected range
    prose       the claim, optionally with bullets

So every renderer needs four cases, not twenty, and a new finding code needs no
renderer work anywhere -- it declares a kind and gets drawn.

**Normalising on READ, not on write.** Nothing about the stored format changes,
so the 360 findings already persisted stay readable and no migration is needed.
The drift this invites is caught by `test_findings.py`, which asserts every code
the engine can emit maps to a known kind and produces a non-empty payload.
"""
from __future__ import annotations

import json
import sqlite3

from . import prices

CARD_LIST, TABLE, BANDS, PROSE = "card_list", "table", "bands", "prose"

# Which shape each finding code draws as. A code absent here renders as prose,
# but the test suite requires every emitted code to be declared, so absence is
# a failure rather than a default.
KINDS = {
    "COMBO_ONE_AWAY": CARD_LIST,
    "COMBO_OVER_BRACKET": CARD_LIST,
    "COMBO_PRESENT": CARD_LIST,
    "MANA_PLAN": CARD_LIST,
    "COMMANDER_AMBIGUOUS": CARD_LIST,
    "ANTI_SYNERGY_SHROUD": CARD_LIST,
    "MANA_STRAINED": TABLE,
    "MANA_UNCASTABLE": TABLE,
    "ROLE_BUDGET": BANDS,
    "MANA_SOURCES_LOW": BANDS,
    "DECK_SIZE": BANDS,
    "BRACKET_DETECTED": PROSE,
    "COMMANDER": PROSE,
    "MENTOR_REACH": PROSE,
    "PLAN_SUPPORTED": PROSE,
    "PLAN_UNSUPPORTED": PROSE,
    "ROLE_BUDGET_UNAVAILABLE": PROSE,
    "COLOR_IDENTITY": PROSE,
    "CURVE_VS_MANA": PROSE,
    "SALT_HIGH": PROSE,
    # Emitted when a format has no reference population to compare against.
    "NO_BASELINE": PROSE,
    # `legality.problems`, on every deck (S2). A list of cards, each with the
    # reason it is not allowed, so they draw as cards rather than a sentence.
    "ILLEGAL_CARD": CARD_LIST,
    "COPY_LIMIT": CARD_LIST,
    # A previewed card is not an illegal one -- see `legality.unreleased`. It
    # draws as a card list too, because the useful part is which cards and the
    # date each one lands.
    "UNRELEASED_CARD": CARD_LIST,
    # A Brew draft under size (plans/brew.md, the draft-aware audit): what
    # `audit.DRAFT_HELD` is holding back, in words, in place of the findings.
    "BREW_DRAFT": PROSE,
}

SEVERITY_ORDER = {"error": 0, "warn": 1, "info": 2}


def _card(name, price=None, owned=None, tag=None, detail=None,
          oracle_id=None, cut=None) -> dict:
    """One row of a `card_list`. `oracle_id` and `cut` ride only when known, so
    a finding's payload is byte-for-byte what it was: they are for the
    Upgrades rows, which a player can now open and add (plans/deck-panel.md
    B1/B2), and an Add needs the card's id, not its name."""
    out = {"name": name, "price": price, "owned": owned,
           "tag": tag, "detail": detail}
    if oracle_id:
        out["oracle_id"] = oracle_id
    if cut:
        out["cut"] = cut
    return out


def _spellbook(tag: str | None) -> str | None:
    """`Spicy` -> `Spellbook: Spicy`. A bare "Exhibition" or "Ruthless" in a
    box beside a price read as Whetstone's own verdict; it is Commander
    Spellbook's power rating for the combo, and says so (first-look)."""
    return f"Spellbook: {tag}" if tag else None


def _effects(produced: str | None) -> str:
    """A combo's results, whole, on the `;` boundary -- `upgrade._features`,
    the rule the Upgrades tab already used. The finding cut at 70 characters
    and printed "Infinite creature ETB; Infin" (first-look B6)."""
    from .upgrade import _features
    return _features(produced, 2)


def _card_list(code: str, ev: dict) -> dict:
    items, note = [], None
    if code == "COMBO_ONE_AWAY":
        for o in ev.get("options", []):
            items.append(_card(o.get("add"), o.get("price"), o.get("owned"),
                               _spellbook(o.get("tag")),
                               f"with {o.get('with','')} → {_effects(o.get('produces'))}"))
        if ev.get("spend") is not None:
            note = f"{prices.carried(ev).money(ev['spend'])} to complete all of them"
    elif code == "COMBO_OVER_BRACKET":
        for o in ev.get("options", []):
            items.append(_card(o.get("add"), tag=_spellbook(o.get("tag")),
                               detail=f"needs bracket {o.get('bracket')}"))
    elif code == "COMBO_PRESENT":
        for k in ev.get("combos", []):
            items.append(_card(k.get("pieces"), tag=_spellbook(k.get("tag")),
                               detail=_effects(k["produces"]) if k.get("produces") else None))
    elif code == "MANA_PLAN":
        cuts = ev.get("cuts") or []
        for i, x in enumerate(ev.get("picks", [])):
            cut = cuts[i]["name"] if i < len(cuts) else None
            items.append(_card(x.get("name"), x.get("price"), x.get("owned"),
                               x.get("produces"),
                               f"cut {cut}" if cut else None))
        d = ev.get("deficits") or {}
        if d:
            from .manafix import shortfall
            note = f"you're short {shortfall(d)}"
    elif code == "COMMANDER_AMBIGUOUS":
        items = [_card(n) for n in ev.get("candidates", [])]
        note = "more than one card can command this deck"
    elif code in ("ILLEGAL_CARD", "COPY_LIMIT", "UNRELEASED_CARD"):
        items = [_card(c.get("name"), detail=c.get("detail"))
                 for c in ev.get("cards", [])]
    elif code == "ANTI_SYNERGY_SHROUD":
        items = [_card(n) for n in ev.get("shroud_sources", [])]
        alts = ev.get("hexproof_alternatives") or []
        note = ("locks out %d equipment / %d auras" %
                (ev.get("equipment", 0), ev.get("auras", 0)))
        if alts:
            note += " — hexproof instead: " + ", ".join(alts[:3])
    return {"kind": CARD_LIST, "cards": items, "note": note}


def _table(code: str, ev: dict) -> dict:
    note = None
    if code == "MANA_UNCASTABLE":
        from .manafix import colour_name
        # One column in words where two held `B×1 0` and `12`. The pip count
        # is already the cost column; what the reader lacks is the colour, how
        # many sources of it the deck runs, and how many the spell needs. Four
        # columns also stop the phone clipping the fifth header to "WA".
        cols = ["castable", "card", "cost", "sources"]
        rows = [[f"{r['p']:.0%}", r["name"], r["cost"],
                 f"{r.get('have', '')} {colour_name(r.get('color', ''))}"
                 f" · needs {r.get('want', '')}"]
                for r in ev.get("spells", [])]
        src = ev.get("sources") or {}
        note = ("your sources: "
                + ", ".join(f"{v} {colour_name(k)}" for k, v in src.items())
                if src else None)
    else:                                            # MANA_STRAINED
        cols = ["castable", "card", "cost"]
        rows = [[f"{r['p']:.0%}", r["name"], r["cost"]]
                for r in ev.get("spells", [])]
    return {"kind": TABLE, "columns": cols, "rows": rows, "note": note}


def band_rows(rows: list[dict]) -> list[dict]:
    """`role_budget.evaluate()` rows -> the shape the band meter renders.

    The two disagree on names -- `role`/`count` there, `label`/`value` in the
    meter -- and two callers now need the translation: the ROLE_BUDGET finding
    and the Command Zone page. One definition, so they cannot drift apart.
    """
    return [{"label": r["role"], "role": r["role"], "value": r["count"],
             "low": r["low"], "high": r["high"],
             "status": r.get("status", "ok"),
             # Absent, not null, when the role has no mechanical counterpart or
             # magic.db was never imported -- the meter tests for presence.
             **({"magnitude": r["magnitude"]} if r.get("magnitude") else {})}
            for r in rows]


def _bands(code: str, ev: dict) -> dict:
    rows, note = [], None
    if code == "ROLE_BUDGET":
        from .role_budget import COVERAGE_GATE
        rows = band_rows(ev.get("rows", []))
        note = ev["rows"][0].get("source") if ev.get("rows") else None
        # Why this band's count is not the strip's. Deck 196's page said "814
        # player decks" under the strip and "809 player decks" here: the role
        # bands count only decks whose cards are tagged past the coverage gate
        # (ui-ux-5b D6's "812", re-measured as new cards arrive untagged). Both
        # numbers are right, so the caption says which is which (first-look K4).
        if note:
            note = f"{note} (the ones whose cards are at least {COVERAGE_GATE:.0%} tagged)"
        if ev.get("nonland"):
            # "62/63 annotated" -- an engine word, and a fraction of what?
            note = (f"roles known for {ev.get('coverage')} of {ev['nonland']} "
                    f"nonland cards · {note}")
    elif code == "MANA_SOURCES_LOW":
        # The band the strip reads (S5). A finding stored before 2026-09-15
        # carries only the median, which is what drew as the low edge then.
        base = ev.get("baseline") or 0
        low = ev["low"] if ev.get("low") is not None else round(base)
        rows = [{"label": "mana sources", "role": None, "value": ev.get("have", 0),
                 "low": low, "high": ev.get("high"), "status": "low"}]
        note = f"{ev.get('lands',0)} lands + {ev.get('ramp',0)} ramp"
    elif code == "DECK_SIZE":
        want = ev.get("want")
        rows = [{"label": f"{ev.get('format','deck')} size", "role": None,
                 "value": ev.get("have"), "low": want, "high": want,
                 "status": "low" if (ev.get("have") or 0) < (want or 0) else "high"}]
    return {"kind": BANDS, "rows": rows, "note": note}


def _prose(code: str, ev: dict) -> dict:
    bullets = []
    if code == "BRACKET_DETECTED":
        bullets = list(ev.get("reasons") or [])
    elif code == "MENTOR_REACH":
        bullets = [f"{ev.get('at_base', 0):.0%} of creatures at printed power "
                   f"{ev.get('base_power')}",
                   f"{ev.get('at_pumped', 0):.0%} once pumped to "
                   f"{ev.get('pumped_power')}"]
    elif code == "PLAN_SUPPORTED":
        # "floor 25%" was the engine's word for the density a plan needs.
        bullets = [f"{ev.get('count')} of {ev.get('of')} nonland cards "
                   f"({ev.get('density', 0):.0%}); the check looks for at least "
                   f"{ev.get('floor', 0):.0%}"]
    elif code == "BREW_DRAFT":
        # What is waiting, never the held numbers: "-44" and "0 lands" are
        # exactly what a draft is spared from reading.
        bullets = [f"waiting: {w}" for w in ev.get("waiting") or []]
    return {"kind": PROSE, "bullets": bullets, "note": None}


_BUILDERS = {CARD_LIST: _card_list, TABLE: _table, BANDS: _bands, PROSE: _prose}


def normalise(row) -> dict:
    """One finding row -> {code, layer, severity, claim, kind, payload}."""
    code = row["code"]
    # Two callers, two representations: rows read back from `finding` carry
    # evidence as a JSON string, while `audit()` hands over live Finding dicts
    # that never went through the database. Swallowing the mismatch into an
    # empty payload would silently blank the terminal renderer.
    ev = row["evidence"] if "evidence" in row.keys() else {}
    if isinstance(ev, str):
        try:
            ev = json.loads(ev) if ev else {}
        except ValueError:
            ev = {}
    elif not isinstance(ev, dict):
        ev = {}
    kind = KINDS.get(code, PROSE)
    payload = _BUILDERS[kind](code, ev)
    return {"code": code, "layer": row["layer"], "severity": row["severity"],
            "claim": row["claim"], "kind": kind, "payload": payload,
            "id": row["id"] if "id" in row.keys() else None}


# ------------------------------------------------------------------ reading

def runs(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    """Every audit run for a deck, newest first.

    `run_id` has snapshotted each audit since the table was created, which is
    what makes run-over-run comparison free rather than a feature to build.
    `checked_at` is when the run was last confirmed current: `audit.refresh`
    stamps a run instead of adding an identical one, so "Last checked" reads
    this while the history keeps `created_at`.
    """
    return [dict(r) for r in conn.execute(
        """SELECT r.run_id, r.created_at,
                  COALESCE(r.checked_at, r.created_at) checked_at,
                  COUNT(f.id) n,
                  COALESCE(SUM(f.severity='error'), 0) errors,
                  COALESCE(SUM(f.severity='warn'), 0) warns
           FROM deck_run r LEFT JOIN finding f ON f.run_id = r.run_id
           WHERE r.deck_id=? GROUP BY r.run_id, r.created_at, r.checked_at
           ORDER BY r.created_at DESC""", (deck_id,))]


def latest_counts(conn: sqlite3.Connection) -> dict[int, dict]:
    """{deck_id: {errors, warns, n}} for each deck's newest run, every deck at
    once: the Decks page's tiles, which must read the run the deck page opens on.

    The newest run comes from deck_run, as in `for_run`. The tiles used to ask
    `finding` which run was newest, which answers with the last run that found
    something. Deck 194's newest run (2026-10-13, 6ae63dc3) found nothing, so its
    tile read 2026-09-02's run instead (ad5c1e2a). That run was info-only, so the
    tile showed 0/0 by coincidence: it would have shown that old run's errors
    just the same. A deck with a run is audited even when the run found nothing;
    `n` is 0 then, and the tile says "nothing flagged", not "not checked yet".
    """
    out: dict[int, dict] = {}
    for did, sev, n in conn.execute(
            """SELECT r.deck_id, f.severity, COUNT(f.id) FROM deck_run r
               LEFT JOIN finding f ON f.run_id = r.run_id
               WHERE r.run_id = (SELECT run_id FROM deck_run WHERE deck_id = r.deck_id
                                 ORDER BY created_at DESC LIMIT 1)
               GROUP BY r.deck_id, f.severity"""):
        c = out.setdefault(did, {"errors": 0, "warns": 0, "n": 0})
        c["n"] += n
        if sev == "error":
            c["errors"] = n
        elif sev == "warn":
            c["warns"] = n
    return out


def for_run(conn: sqlite3.Connection, deck_id: int,
            run_id: str | None = None) -> list[dict]:
    """Normalised findings for one run; the latest run when none is named.

    "Latest" comes from deck_run, not from the newest finding row: a clean run
    has no finding rows at all, and asking the finding table which run is
    newest would answer with the last run that happened to find something.
    """
    if run_id is None:
        row = conn.execute(
            "SELECT run_id FROM deck_run WHERE deck_id=? ORDER BY created_at DESC LIMIT 1",
            (deck_id,)).fetchone()
        if not row:
            return []
        run_id = row[0]
    rows = conn.execute(
        "SELECT * FROM finding WHERE deck_id=? AND run_id=?",
        (deck_id, run_id)).fetchall()
    out = [normalise(r) for r in rows]
    out.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), f["code"]))
    return out


def diff(conn: sqlite3.Connection, deck_id: int,
         run_a: str, run_b: str) -> dict:
    """What changed between two runs, by finding code.

    Codes only, not claims: a claim carries live numbers ("$59.58") that move on
    every price refresh, so comparing them would report noise as change.
    """
    def codes(rid):
        return {r[0]: r[1] for r in conn.execute(
            "SELECT code, claim FROM finding WHERE deck_id=? AND run_id=?",
            (deck_id, rid))}
    a, b = codes(run_a), codes(run_b)
    return {"resolved": sorted(set(a) - set(b)),
            "appeared": sorted(set(b) - set(a)),
            "persisting": sorted(set(a) & set(b))}


# ---------------------------------------------------------------- upgrades

def counts(conn, deck_id: int, run: str | None = None) -> dict:
    """How many findings, by the two severities a reader acts on.

    Exists because a deck that has just been CREATED said nothing about
    itself: the build and the import both ended on "100 cards" and a link,
    while the audit that ran on landing sat unread one page away. This app
    measures; the moment it makes a deck is the worst possible moment to go
    quiet about what it measured.
    """
    rows = for_run(conn, deck_id, run)
    return {"errors": sum(1 for r in rows if r["severity"] == "error"),
            "warns": sum(1 for r in rows if r["severity"] == "warn"),
            "total": len(rows)}


# An unpaired pick on a full deck. `manafix.cut_candidates` names only spells
# that are hard to cast, so "no cut" means the deck's spells all cast -- which
# is worth saying rather than leaving the row looking like a plain addition.
_YOUR_CALL = "cut: your call — none of your spells is hard to cast"
# The same fact, said ONCE, when no row in the block has a cut (K2). Deck 196
# printed `_YOUR_CALL` on all five rows, where it read as five separate
# remarks about castability rather than one about the deck.
_YOUR_CALL_NOTE = ("Whetstone names a cut only for a spell that's hard to cast, "
                   "and none of yours is — so each cut is your call.")


# What a suggested card DOES for the theme, from the fact that qualified it
# (`mechanics` D2: the relationship is named from where the word sat in the
# parse). A reason a player can disagree with, like every other row on this tab.
_FIT_GIVES = {
    "graveyard": "fills your graveyard", "death": "a sacrifice outlet",
    "sacrifice": "a sacrifice outlet", "lifegain": "gains you life",
    "landfall": "puts extra lands into play", "counters": "puts +1/+1 counters on",
    "etb": "has an enter effect to reuse", "discard": "a discard outlet",
    "attack": "an extra combat", "tokens": "makes creature tokens",
    # P2 mapped `draw` (plans/brew.md D17); without this a draw enabler on the
    # Upgrades fit list carried an empty reason.
    "draw": "draws you extra cards",
}
_FIT_WANTS = {"trigger": "triggers on {x}", "scales": "grows with {x}",
              "recursion": "gets {x} back", "tutor": "finds {x}",
              "supports": "makes {x} better", "cost": "spends {x}",
              "condition": "turns on with {x}", "keyword": "cares about {x}"}


# "gets the graveyard back" is what the template makes of a zone.
_FIT_WANTS_GRAVEYARD = {"recursion": "brings cards back from your graveyard",
                        "scales": "grows with your graveyard",
                        "keyword": "can be cast from your graveyard",
                        "cost": "spends cards in your graveyard",
                        "condition": "turns on with a full graveyard"}


def _fit_why(payoffs: bool, c: dict, label: str) -> str:
    if payoffs:
        if c.get("via") == "etb":
            return "reuses your enter effects"
        if c.get("via") == "graveyard" and c["how"] in _FIT_WANTS_GRAVEYARD:
            return _FIT_WANTS_GRAVEYARD[c["how"]]
        return _FIT_WANTS.get(c["how"], "").format(x=label)
    if c["how"] == "makes":
        return f"makes {label}"
    return _FIT_GIVES.get(c.get("via"), "")


def fit_lists(suggestions: list[dict]) -> list[dict]:
    """`mechanics.suggest` as `card_list` blocks, for the same renderer the
    upgrade picks use. One block per list: "enablers for the graveyard"."""
    out = []
    for th in suggestions:
        shown_in_theme: set[str] = set()
        for l in th["lists"]:
            payoffs = l["role"] == "payoffs"
            # The deck page's words where they differ ("blink effects"), but
            # not "attack payoffs for attacking".
            if th["subject"] == "etb":
                title = "blink effects" if payoffs else "cards with enter effects to blink"
            else:
                title = f"{'payoffs' if payoffs else 'enablers'} for {th['label']}"
            cards = []
            for c in l["cards"]:
                # A card that both makes tokens and rewards them is offered
                # once, in whichever list the deck needs first.
                if c["name"] in shown_in_theme:
                    continue
                shown_in_theme.add(c["name"])
                why = _fit_why(payoffs, c, th["label"])
                if c.get("peers"):
                    n = c["peers"]
                    why += (f"{' · ' if why else ''}in {n:,} {th.get('archetype') or 'similar'}"
                            f" deck{'' if n == 1 else 's'}")
                cards.append(_card(c["name"], c["price"], c["owned"], None, why or None,
                                   oracle_id=c.get("oracle_id")))
            shown, of = len(cards), l["of"]
            if not cards:
                continue
            out.append({
                "title": title, "kind": CARD_LIST,
                "note": (f"The {shown} most played of {of:,} that fit · {th['ranked_by']}."
                         if of > shown else f"{th['ranked_by'].capitalize()}."),
                "light": bool(th["underfed"] and not payoffs), "cards": cards})
    return out


def upgrade_lists(plan: dict) -> list[dict]:
    """An upgrade plan as the same `card_list` shape a finding uses.

    `upgrade.plan()` is not a finding -- it optimises a budget across every
    recommendation rather than reporting one -- but its output IS a list of
    cards with a price, an owned flag and a reason, so it draws with the
    renderer that already exists rather than earning a fifth one.
    """
    def card(x, cut=None, cut_why=None):
        why = (x.get("why") or "").strip()
        if cut is _YOUR_CALL:
            why = _YOUR_CALL + (f" · {why}" if why else "")
        elif cut:
            why = f"cut {cut}" + (f" — {cut_why}" if cut_why else "") + (f" · {why}" if why else "")
        # The bracket floor rode in the payload unshown, and the plan dropped
        # it here. Deck 196 reads as bracket 1 and at default settings every
        # pick was a combo completion, three of them bracket 4 -- a pod that
        # agrees a bracket before the game needs this in the sentence, not in
        # a key the page never read (D2).
        # Only when it RAISES the deck (S9). The deck's bracket compares as
        # `effective` ("1-2" is 2), and every combo floor is at least 2, so a
        # bracket-1-2 deck was warned that floor-2 picks took it "to bracket
        # 2" -- a move no pod would call a move.
        mine = plan.get("deck_bracket")
        if x.get("bracket") and (mine is None or x["bracket"] > mine):
            floor = f"takes this deck to bracket {x['bracket']}"
            why = f"{why} · {floor}" if why else floor
        # The engine's cut as DATA too, not only inside the sentence, so Add can
        # start with it filled in (B2). `_YOUR_CALL` is a remark, not a card.
        return _card(x.get("add"), x.get("cost", x.get("price")), x.get("owned"),
                     x.get("kind"), why or None,
                     cut=cut if cut and cut is not _YOUR_CALL else None)

    out = []
    if plan.get("swaps") or plan.get("unpaired_picks"):
        # ONE block for a full deck (S10): the paired swaps, then the picks no
        # cut could be found for. They used to be two different fates -- the
        # swaps drawn, the unpaired picks dropped from the page entirely.
        paired = plan.get("swaps") or []
        cards = [card(s, s.get("cut"), s.get("cut_reason")) for s in paired]
        # Per row only where it tells unpaired picks apart from paired ones;
        # with nothing paired, the block note says it once (K2).
        cards += [card(x, _YOUR_CALL if paired else None)
                  for x in plan.get("unpaired_picks") or []]
        # No note: the Upgrades panel prints "Your deck is full — for each
        # card you add, take one out." as its summary directly above this
        # block (S10, W4), and the note repeated the sentence verbatim under
        # it. Every row still carries its own cut.
        # "swaps" is a lie when nothing paired: deck 196 draws five rows that
        # all read "cut: your call" under a heading promising swaps (seen on
        # the deployed build, 2026-09-15). The heading follows the rows.
        title = "swaps" if paired else "what to add"
        out.append({"title": title, "kind": CARD_LIST,
                    "note": None if paired else _YOUR_CALL_NOTE,
                    "cards": cards})
    elif plan.get("picks"):
        out.append({"title": "picks", "kind": CARD_LIST, "note": None,
                    "cards": [card(x) for x in plan["picks"]]})
    if plan.get("over_budget"):
        # Two different constraints, and conflating them hides which one binds:
        # a $0.40 card skipped by a $25 plan was crowded out of a SLOT.
        cap = plan.get("budget")
        cheap = sum(1 for x in plan["over_budget"]
                    if cap is None or x["cost"] <= cap)
        # "no slots left" was untrue on a full deck, which never had slots: its
        # list is capped at `upgrade.deck_slots`' 5 swaps, and that cap is what
        # crowded these out (first-look L4).
        n = plan.get("slots") or 0
        limit = (f"past the {n} swap{'' if n == 1 else 's'} shown" if plan.get("needs_cut")
                 else f"past your {n} empty slot{'' if n == 1 else 's'}")
        why = limit if cheap == len(plan["over_budget"]) else f"{limit}, or over budget"
        out.append({"title": f"next best ({why})", "kind": CARD_LIST,
                    "note": None,
                    "cards": [card(x) for x in plan["over_budget"][:8]]})
    return out
