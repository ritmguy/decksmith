"""JSON API over the engine, plus the built Svelte SPA. Read-only by default.

`web/` imports `decksmith`; never the reverse. That is the same relationship
`scripts/` already has, and it is what keeps the README's rule -- *the engine
MUST NOT import a web framework* -- literally true rather than reinterpreted.

**Read-only, and enforced rather than promised.** Every GET opens the corpus
with `corpus_readonly=True`, so a bug in a handler cannot write the shared card
data. The user's own database is writable because audits persist findings;
re-auditing, deck edits and imports are the only writes this app does.

**Auth is the network.** This is served on a tailnet, so reaching it is the
authentication and there is no login to build. `?user=` selects whose decks are
shown; it is a convenience for switching, NOT a security boundary, and it must
not become one without real sessions in front of it.

**The UI is a Svelte SPA** built from `webapp/` into `web/dist` (see
`build-npm.sh`); this module serves its static shell for every non-API path.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import (advisor, archetypes as AR, audit as A, upgrade as B,  # noqa: E402
                       role_budget as BU, corpus as CO, db, edit as E,
                       findings as F, formats as FM, metagame as MG, sheet,
                       sideboard as S)

app = FastAPI(title="whetstone (decksmith)")

DIST = Path(__file__).parent / "dist"
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")),
          name="static")
if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(DIST / "assets")), name="assets")


def _j(x):
    """sqlite Rows -> dicts, recursively. The engine mostly returns dicts, but
    'mostly' is not a serialization contract."""
    if isinstance(x, sqlite3.Row):
        return {k: _j(x[k]) for k in x.keys()}
    if isinstance(x, dict):
        return {k: _j(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_j(v) for v in x]
    return x


def _conn(user: str | None):
    try:
        return db.connect(user, corpus_readonly=True)
    except SystemExit as e:                    # resolve_user refuses to guess
        raise HTTPException(status_code=400, detail=str(e))


def _writable(user, deck_id):
    conn = db.connect(user)
    if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
        raise HTTPException(404, f"no deck {deck_id} for this user")
    return conn


def _base(user):
    return {"user": user or db.resolve_user(user), "users": db.users(),
            # The UI renders LLM affordances only when this is true.
            "llm": advisor.available()}


# --------------------------------------------------------------- deck data

def _decks(conn):
    """The deck list is a triage view, not a directory.

    Colour identity and the latest run's error/warn counts both already exist,
    and without them this page cannot answer the only question a reader brings
    to it: which deck needs attention.
    """
    # `source` is 'llm' for decks the builder drafted and 'web' for pasted
    # ones -- provenance the tile shows, and the reason it is selected here.
    decks = [dict(r) for r in conn.execute(
        """SELECT d.id, d.name, d.format, d.detected_bracket, d.source,
                  COALESCE(d.updated_at, d.created_at) updated_at,
                  COALESCE(SUM(dc.quantity), 0) cards
           FROM deck d LEFT JOIN deck_card dc ON dc.deck_id = d.id
           GROUP BY d.id
           ORDER BY COALESCE(d.updated_at, d.created_at) DESC, d.name""")]
    sev = {}
    for did, s, n in conn.execute(
            """SELECT f.deck_id, f.severity, COUNT(*) FROM finding f
               WHERE f.run_id = (SELECT run_id FROM finding
                                 WHERE deck_id = f.deck_id
                                 ORDER BY created_at DESC LIMIT 1)
               GROUP BY f.deck_id, f.severity"""):
        sev.setdefault(did, {})[s] = n
    for d in decks:
        d["identity"] = sorted(A.deck_identity(conn, d["id"]),
                               key=lambda c: "WUBRG".index(c))
        counts = sev.get(d["id"], {})
        d["errors"] = counts.get("error", 0)
        d["warns"] = counts.get("warn", 0)
        d["audited"] = bool(counts)
    # The commander's art is how a player recognises their deck -- one bounded
    # scan per deck, lazy-loaded, which keeps the Scryfall exception narrow.
    cmd: dict[int, tuple[str, str]] = {}
    for did, cname, oid in conn.execute(
            """SELECT dc.deck_id, c.name, dc.oracle_id FROM deck_card dc
               JOIN card c USING(oracle_id) WHERE dc.zone='commander'
               ORDER BY c.name"""):
        cmd.setdefault(did, (cname, oid))
    art = E.printings(conn, [oid for _, oid in cmd.values()])
    for d in decks:
        cname, oid = cmd.get(d["id"], (None, None))
        d["commander"] = cname
        p = art.get(oid)
        d["art"] = p["image_normal"] if p else None
    return decks


def _deck_bundle(conn, user, deck_id: int, run: str | None = None,
                 against: str | None = None) -> dict:
    """Everything the deck page shows, in one payload. Mutations return the
    same bundle so the client never assembles staleness from parts."""
    row = conn.execute("SELECT * FROM deck WHERE id=?", (deck_id,)).fetchone()
    if not row:
        raise HTTPException(404, f"no deck {deck_id} for this user")

    all_runs = F.runs(conn, deck_id)
    findings = F.for_run(conn, deck_id, run)
    current = run or (all_runs[0]["run_id"] if all_runs else None)

    # The default comparison is the one people actually want: what changed
    # since last time.
    prior = next((r["run_id"] for r in all_runs if r["run_id"] != current), None)
    changes = (F.diff(conn, deck_id, against or prior, current)
               if (against or prior) and current else None)

    # The baselines are MEASURED, never typed in -- from the 190 precons for
    # Commander and from the ingested tournament field for constructed. A deck
    # is only ever shown against its own format's population.
    st = A.deck_stats(conn, deck_id, fmt=row["format"])
    base = A.baselines(conn, row["format"])
    trim = lambda v: f"{round(v, 1):g}"   # "lands 38.0" is noise as precision
    # The word under each number names the population it is drawn from. It was
    # the literal "precon" in the template, which went on saying "precon" while
    # a Modern deck was being compared to 13,000 tournament decks.
    rules = A.formats.get(row["format"])
    # PER ROW. A Commander deck's mana is measured against the 190 precons and
    # its curve, salt and tutors against 812 player decks, so one word for the
    # whole strip would be wrong for four of the six numbers. The literal
    # "precon" here already went stale once, for every Modern deck.
    def word_for(stat):
        if rules.population != A.formats.PRECON:
            return "field"
        # Read off the per-stat label rather than assumed from PLAYER_STATS:
        # with no player sample ingested every statistic falls back to the
        # precons, and the word has to follow the number.
        return "player" if "player" in A._population(base, stat) else "precon"

    # One object per cell, not a positional 4-tuple (C1). The verdict is a
    # MEASUREMENT -- position against the band the population's own rule
    # draws (D14) -- computed here, never by a model (D8). `low`/`high` are
    # carried so the reader can check the word against the range; the strip
    # itself prints the word and a direction, never a meter (D1).
    bands = base.get("bands") or {}

    def cell(key, label, raw, show, show_base):
        band = bands.get(key) if base["n"] else None
        low, high = band if band else (None, None)
        return {"key": key, "label": label, "value": show(raw),
                # nothing to compare against: show no ghost
                "base": show_base(base[key]) if base["n"] else None,
                "who": word_for(key) if base["n"] else "",
                "low": low, "high": high,
                "verdict": A.stat_verdict(raw, low, high)}

    two = lambda v: f"{v:.2f}"
    one = lambda v: f"{v:.1f}"
    strip = [cell("lands", "lands", st["lands"], str, trim),
             cell("ramp", "ramp", st["ramp"], str, trim),
             cell("sources", "mana sources", st["sources"], str, trim),
             cell("avg_mv", "avg cost", st["avg_mv"], two, two),
             cell("tutors", "tutors", st["tutors"], str, trim),
             cell("salt", "salt", st["salt"], one, one),
             # Combos have no population median and no band, so no verdict.
             {"key": "combos", "label": "combos", "value": str(st["combos"]),
              "base": None, "who": "", "low": None, "high": None,
              "verdict": None}]
    cards = E.cards(conn, deck_id)
    # The sideboard DESCRIBES, it does not judge (D11): there is no sideboard
    # population -- `_field_baselines` is maindeck-only by design -- so this
    # carries no baseline and no verdict. It exists because `deck_stats` now
    # measures the maindeck alone, and deck 194's 15 cards would otherwise
    # vanish from every number on the page. None when the format has no
    # sideboard or the deck has no `side` cards, so the page draws nothing.
    sideboard = None
    if rules.sideboard and any(c["zone"] == "side" for c in cards):
        sb = A.deck_stats(conn, deck_id, fmt=row["format"], zones=("side",))
        sideboard = {"size": sb["size"], "lands": sb["lands"],
                     "avg_mv": sb["avg_mv"], "salt": sb["salt"],
                     "curve": sheet.curve(cards, zones=("side",))}
    # Which archetype's decks this one is measured against, and what else it
    # could be. Only for FIELD formats: a Commander deck is compared to the
    # precons as a whole and has no archetype to pick. `candidates` is capped
    # at the archetypes big enough to read a band from -- offering a name that
    # then yields no band would send someone round the same loop twice.
    arch = None
    if rules.population == A.formats.FIELD:
        cls = AR.classify_deck(conn, deck_id, row["format"])
        arch = cls | {"declared": AR.declared(conn, deck_id),
                      "candidates": AR.candidates(conn, row["format"],
                                                  BU.MIN_FIELD_N)}
        # A clean pass is a payload field, NOT a finding (D7, D13). The audit
        # gates on `if off:`, so a deck whose every role sat inside its
        # archetype's band emitted nothing and "Nothing to flag" was
        # indistinguishable from "Modern isn't supported yet" -- deck 194,
        # clean against 418 Boros Energy decks, read as unmeasured. A finding
        # with an `ok` severity was rejected because every count (tab, tiles,
        # nErr/nWarn) and the run diff would have to learn to exclude it.
        # `n` is the archetype deck count the band was drawn from.
        bud = (BU.evaluate_field(conn, deck_id, row["format"], cls["archetype"])
               if cls["kind"] in ("archetype", "declared") else None)
        clean = bool(bud and bud["usable"]
                     and all(r["status"] == "ok" for r in bud["rows"]))
        arch["pass"] = ({"archetype": bud["archetype"], "n": bud["n"],
                         "roles": [r["role"] for r in bud["rows"]]}
                        if clean else None)
    return _j(_base(user) | {
        "deck": dict(row), "archetype": arch, "sideboard": sideboard,
        "identity": sorted(A.deck_identity(conn, deck_id),
                           key=lambda c: "WUBRG".index(c)),
        "stats": st, "strip": strip,
        # What the ghosted numbers are drawn from. `who` is per-cell in
        # `strip`, because Commander draws mana and curve from different
        # populations; `label` names the mix and is the ONE caption printed
        # under the strip (D1). `labels` is per-stat and is populated for
        # every measured format now (C2) -- it was `{}` for Modern.
        "baseline": {"label": base["label"], "n": base["n"],
                     "labels": base.get("labels") or {}},
        "runs": all_runs, "current": current,
        "compared_to": against or prior, "changes": changes,
        "findings": findings,
        "groups": sheet.groups(cards), "curve": sheet.curve(cards),
        "cmdr": next((c for c in cards if c["zone"] == "commander"), None),
    })


# --------------------------------------------------------------------- api

@app.get("/api/meta")
def meta(user: str | None = Query(None)):
    _conn(user)
    return _base(user)


@app.get("/api/formats")
def api_formats(user: str | None = Query(None)):
    """Every format the engine knows, and whether it can MEASURE a deck in it.

    Import offered two formats and BuildDeck three, 650px apart on one page,
    while `formats.py` registers eight; a Standard player picked "Modern" and
    was measured against 13,534 Modern decks with confidence. Which formats
    are measurable is a fact the SERVER owns -- the format table crossed with
    whether a population above `MIN_POPULATION` exists -- so both selects read
    it from here and neither hardcodes a format again (D3). Brawl is measured
    against the Commander populations on purpose (D15).

    Cheap: `baselines()` is cached per format, and an un-ingested field costs
    one COUNT.
    """
    conn = _conn(user)
    out = []
    for key, f in FM.FORMATS.items():
        b = A.baselines(conn, key)
        measured = b["n"] >= A.MIN_POPULATION
        out.append({"key": key, "name": f.name, "deck_size": f.deck_size,
                    "has_commander": f.has_commander,
                    "sideboard": f.sideboard > 0, "measured": measured,
                    "population": b["label"] if measured else None,
                    "n": b["n"]})
    return _j(out)


@app.get("/api/decks")
def api_decks(user: str | None = Query(None)):
    conn = _conn(user)
    return _j(_base(user) | {"decks": _decks(conn)})


@app.get("/api/deck/{deck_id}")
def api_deck(deck_id: int, user: str | None = Query(None),
             run: str | None = Query(None), against: str | None = Query(None)):
    return _deck_bundle(_conn(user), user, deck_id, run, against)


@app.post("/api/deck/{deck_id}/audit")
def api_audit(deck_id: int, user: str | None = Query(None)):
    """The one write a read never triggers: re-run the audit, persist, and
    hand back the whole fresh bundle."""
    conn = _writable(user, deck_id)
    A.persist(conn, deck_id, A.audit(conn, deck_id))
    return _deck_bundle(_conn(user), user, deck_id)


@app.post("/api/deck/{deck_id}/rename")
def api_rename_deck(deck_id: int, user: str | None = Query(None),
                    name: str = Query(...)):
    """Rename a deck.

    A POST and not the DELETE-style treatment: renaming is reversible, so it
    needs no confirm step, and re-auditing is pointless — nothing a finding
    measures depends on the name. It returns the fresh bundle anyway, so the
    client swaps whole state rather than patching a field it happens to know
    about.
    """
    conn = _writable(user, deck_id)
    try:
        E.rename_deck(conn, deck_id, name)
    except E.EditError as e:
        raise HTTPException(400, str(e))
    return _deck_bundle(_conn(user), user, deck_id)


@app.post("/api/deck/{deck_id}/archetype")
def api_set_archetype(deck_id: int, user: str | None = Query(None),
                      archetype: str = Query("")):
    """Say which archetype a constructed deck is, or send "" to clear it.

    The matcher is right about most decks and silently wrong about some, and a
    wrong archetype is worse than none: the roles get compared against a real
    population that is not this deck's. So the guess is always overridable, and
    the override is always clearable back to the guess.

    A re-audit follows the write, because the bands the last run was measured
    against are exactly what just changed.
    """
    conn = _writable(user, deck_id)
    row = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()
    if not row:
        raise HTTPException(404, f"no deck {deck_id} for this user")
    if A.formats.get(row["format"]).population != A.formats.FIELD:
        raise HTTPException(400, f"{row['format']} decks have no archetype")
    try:
        AR.declare(conn, deck_id, archetype or None, row["format"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    A.persist(conn, deck_id, A.audit(conn, deck_id))
    return _deck_bundle(_conn(user), user, deck_id)


@app.delete("/api/deck/{deck_id}")
def api_delete_deck(deck_id: int, user: str | None = Query(None)):
    """Remove a deck. The one destructive route, and it is deliberately not a
    POST: a DELETE cannot be reached by a stray form or a prefetch."""
    conn = _writable(user, deck_id)
    try:
        return _j(E.delete_deck(conn, deck_id))
    except E.EditError as e:
        raise HTTPException(400, str(e))


@app.get("/api/deck/{deck_id}/search")
def api_search(deck_id: int, user: str | None = Query(None), q: str = Query("")):
    conn = _conn(user)
    return _j({"results": E.search(conn, q, deck_id=deck_id)})


def _mutate(user, deck_id, fn):
    conn = _writable(user, deck_id)
    try:
        fn(conn)
    except E.EditError as e:
        raise HTTPException(400, str(e))
    # The previous run described a deck that no longer exists; re-audit before
    # answering so the bundle the client swaps in is never stale.
    A.persist(conn, deck_id, A.audit(conn, deck_id))
    return _deck_bundle(_conn(user), user, deck_id)


@app.post("/api/deck/{deck_id}/cards")
def api_add_card(deck_id: int, oracle_id: str = Query(...),
                 zone: str = Query("main"), user: str | None = Query(None)):
    return _mutate(user, deck_id,
                   lambda c: E.add_card(c, deck_id, oracle_id, zone=zone))


@app.post("/api/deck/{deck_id}/cards/remove")
def api_remove_card(deck_id: int, oracle_id: str = Query(...),
                    zone: str = Query("main"), user: str | None = Query(None)):
    # The list shows every zone, so the client says which one it is removing
    # from -- defaulting to `main` once made the commander unremovable.
    return _mutate(user, deck_id,
                   lambda c: E.remove_card(c, deck_id, oracle_id, 1, zone))


@app.get("/api/deck/{deck_id}/upgrade")
def api_upgrade(deck_id: int, user: str | None = Query(None),
                budget: float | None = Query(None), bracket: int | None = Query(None)):
    conn = _conn(user)
    if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
        raise HTTPException(404, f"no deck {deck_id} for this user")
    plan = B.plan(conn, deck_id, budget=budget, max_bracket=bracket)
    return _j({"plan": plan, "blocks": F.upgrade_lists(plan),
               "budget": budget, "bracket": bracket})


@app.get("/api/card/{oracle_id}")
def api_card(oracle_id: str, user: str | None = Query(None)):
    """One card's art and text, fetched when a deck row is first opened.

    Deferring this is not cosmetic: 89 card scans is ~7 MB, and only the row
    someone opens deserves its image.
    """
    conn = _conn(user)
    row = conn.execute(
        """SELECT oracle_id, name, type_line, oracle_text, mana_cost
           FROM card WHERE oracle_id=?""", (oracle_id,)).fetchone()
    if not row:
        raise HTTPException(404, "no such card")
    art = E.printings(conn, [oracle_id]).get(oracle_id)
    from decksmith.annotate import SEEN, active_version
    roles = sorted(pred for (pred,) in conn.execute(
        """SELECT predicate FROM card_predicate WHERE oracle_id=? AND version=?""",
        (oracle_id, active_version(conn))) if pred != SEEN)
    return _j({"c": dict(row), "print": art, "roles": roles})


@app.post("/api/import")
async def api_import(request: Request, user: str | None = Query(None)):
    """Create a deck from a pasted list, audit it, and report -- including the
    lines that resolved to nothing, because a typo swallowed silently would
    surface later as a deck mysteriously one card short."""
    body = await request.json()
    name = (body.get("name") or "").strip()
    fmt = body.get("format") or "commander"
    text = body.get("decklist") or ""
    conn = db.connect(user)
    try:
        result = E.import_text(conn, name or "New deck", fmt, text)
    except E.EditError as e:
        raise HTTPException(400, str(e))
    if result["commander"] and not name:
        # "Aurelia, Exemplar of Justice" names the deck "Aurelia" -- how the
        # pod already talks about it. But several builds of one commander is
        # the most common Commander case, and it produced two tiles called
        # "Aurelia" with the same art, pips and card count. A taken short
        # name falls back to the FULL commander name, which is more use to a
        # player than "Aurelia (2)"; only when that is taken too does a
        # number go on.
        full = result["commander"]
        taken = lambda n: conn.execute(
            "SELECT 1 FROM deck WHERE name=? AND id!=?",
            (n, result["deck_id"])).fetchone() is not None
        auto = full.split(",")[0]
        if taken(auto):
            auto, i = full, 2
            while taken(auto):
                auto, i = f"{full} ({i})", i + 1
        conn.execute("UPDATE deck SET name=? WHERE id=?",
                     (auto, result["deck_id"]))
        conn.commit()
    A.persist(conn, result["deck_id"], A.audit(conn, result["deck_id"]))
    dname = conn.execute("SELECT name FROM deck WHERE id=?",
                         (result["deck_id"],)).fetchone()[0]
    return _j(result | {"name": dname})


@app.post("/api/deck/{deck_id}/ask")
async def api_ask(deck_id: int, request: Request, user: str | None = Query(None)):
    """Stream advice about one deck as SSE.

    All database reads happen in advisor.ask() before streaming starts --
    the response generator runs on another thread, and SQLite connections
    do not cross threads.
    """
    if not advisor.available():
        raise HTTPException(503, "no LLM provider is configured")
    body = await request.json()
    conn = _conn(user)                         # read-only; advice never writes
    if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
        raise HTTPException(404, f"no deck {deck_id} for this user")
    try:
        stream = advisor.ask_events(conn, deck_id, body.get("question"),
                                    body.get("history"))
    except ValueError as e:
        raise HTTPException(400, str(e))

    def sse():
        try:
            for ev in stream:
                # Reasoning is never part of the answer, so it never rides on
                # `delta` -- the drawer appends deltas into the reply it
                # renders, and thinking there would print as the answer.
                key = "thinking" if ev["type"] == "thinking" else "delta"
                yield f"data: {json.dumps({key: ev['text']})}\n\n"
            yield 'data: {"done": true}\n\n'
        except Exception as e:                 # surfaced in the drawer, not a 500
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
    return StreamingResponse(sse(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


@app.post("/api/build")
async def api_build(request: Request, user: str | None = Query(None)):
    """Have the model draft a deck; the engine verifies and lands it.

    The connection is opened INSIDE the generator on purpose. `ask` can hoist
    every read ahead of the iterator, but a build writes AFTER the model
    answers, so the writes cannot be lifted out -- and a connection made on
    the request thread would then be used on the streaming one. Making it
    where it is used keeps the rule that matters: a SQLite connection never
    crosses a thread. Everything that can fail cheaply (unknown user, missing
    brief, unknown format) is checked here first, so those stay real HTTP
    errors instead of arriving as text inside a 200.
    """
    if not advisor.available():
        raise HTTPException(503, "no LLM provider is configured")
    body = await request.json()
    spec = {
        "commander": (body.get("commander") or "").strip(),
        "theme": (body.get("theme") or "").strip(),
        "format": (body.get("format") or "commander").lower(),
        "budget": body.get("budget"),
        "bracket": body.get("bracket"),
        "prefer_owned": bool(body.get("prefer_owned")),
        "name": (body.get("name") or "").strip(),
    }
    if not spec["commander"] and not spec["theme"]:
        raise HTTPException(400, "name a commander or a theme to build around")
    if spec["format"] not in FM.FORMATS:
        raise HTTPException(400, f"unknown format {spec['format']!r}")
    _conn(user)                                # a stranger's ?user= is a 400 here

    def sse():
        conn = db.connect(user)                # writable: the landing writes
        try:
            for event in advisor.build_deck(conn, spec):
                yield f"data: {json.dumps(_j(event))}\n\n"
            yield 'data: {"done": true}\n\n'
        except Exception as e:                 # surfaced in the page, not a 500
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        finally:
            conn.close()
    return StreamingResponse(sse(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


@app.get("/api/sideboard")
def api_sideboard(user: str | None = Query(None), fmt: str = Query("modern"),
                  colors: str = Query("WUBRG")):
    """The constructed field, not your deck. Identical for every user.

    Commander is deliberately absent: it has no sideboard and no tournament
    field to measure, and pretending otherwise is the category error
    `/api/command-zone` exists to avoid.

    Everything the page shows arrives here in ONE payload. Its `$effect`
    refetches the lot whenever a parameter changes, so a second endpoint would
    buy a second loading path and nothing else.
    """
    conn = _conn(user)
    colors = "".join(c for c in colors.upper() if c in "WUBRG") or "WUBRG"

    # `breakdown` rather than `field_weights`: same rows, plus the count of
    # decks with a winning record. Share answers "who will I face", win rate
    # answers "who is beating people", and the second is why this is here.
    #
    # `winners_only=False` on purpose -- with it True, `share` still divides by
    # the format's UNFILTERED total, so it reads as share-of-all-decks while
    # claiming to be share-of-winners. The rate is derived instead, exactly as
    # the CLI does it: `winning` is a COUNT, never a rate.
    field = []
    for r in AR.breakdown(conn, fmt, 15, winners_only=False):
        field.append(r | {"win_rate": r["winning"] / r["decks"]
                          if r["decks"] else None})

    # Four months of ingest are otherwise visible only as a snapshot; this is
    # the one reading that says which way the format is moving.
    staples = MG.playrate(conn, fmt, zone="main", limit=20)
    # A wide limit, because these are looked up BY NAME: the top-20 by overall
    # play rate are not the top-20 among winners, and a short list would leave
    # holes in the column.
    winners = MG.playrate(conn, fmt, zone="main", limit=400, winners_only=True)
    wshare = {r["name"]: r["share"] for r in winners}
    # `pool` rides on every row, so a third query for it was re-running the
    # whole winners-only scan to read one integer -- 271ms of a 1.8s page.
    wpool = winners[0]["pool"] if winners else 0
    for r in staples:
        r["win_share"] = wshare.get(r["name"])

    # What the switcher may offer is what has actually been INGESTED, not the
    # format table: Pauper is a legal format and a dead page. Ingest Pioneer
    # and it appears here on its own.
    ingested = [r[0] for r in conn.execute(
        """SELECT e.format FROM meta_event e GROUP BY e.format
           ORDER BY COUNT(*) DESC""")]
    return _j({"fmt": fmt, "colors": colors, "formats": ingested,
               "field": field,
               "trend": MG.trend(conn, fmt, 6),
               "staples": staples, "winner_pool": wpool,
               "demand": S.role_demand(conn, fmt),
               "plan": S.plan(conn, colors, fmt),
               "matchups": S.matchup_power(conn, fmt)})


@app.get("/api/command-zone")
def api_command_zone(user: str | None = Query(None)):
    """The Commander yardstick, made inspectable -- and the pod's decks on it.

    Explicitly NOT a metagame page. There is no Commander tournament field to
    measure, and inventing one would repeat the category error the audit was
    just fixed for: 190 WotC precons are a designed product line, not a field.
    Everything here names the population it came from for that reason.

    It composes engine functions only -- no new engine code -- and hands back
    `rows` already in BandsShape's `{label, value, low, high, status}` shape so
    the page does no key translation.

    Cost: `evaluate()` runs per deck. At pod scale (a handful of decks) that is
    nothing; this route is what gets slow first if a deck list ever grows.
    """
    conn = _conn(user)
    base = A.baselines(conn, "commander")
    targets = BU.effective_targets(conn)
    # The bands with no needle: what a Commander deck runs, before any deck is
    # laid against it. `value` is absent rather than 0 -- a needle pinned at
    # zero would read as a measurement.
    bands = [{"label": role, "low": lo, "high": hi, "source": src}
             for role, (lo, hi, src) in targets.items()]

    decks = []
    for row in conn.execute("SELECT id, name, format FROM deck ORDER BY name"):
        if not FM.get(row["format"]).has_commander:
            continue                     # the Modern decks are not on this ruler
        ev = BU.evaluate(conn, row["id"])
        decks.append({
            "id": row["id"], "name": row["name"],
            "stats": A.deck_stats(conn, row["id"], fmt=row["format"]),
            "coverage": ev["coverage"], "nonland": ev["nonland"],
            "usable": ev["usable"],
            # F._bands does exactly this translation for the ROLE_BUDGET
            # finding; it is lifted into `findings.band_rows` so both callers
            # share one definition of the shape rather than two copies of it.
            "rows": F.band_rows(ev["rows"])})
    # The footnote's numbers, read live rather than typed into the template
    # (D6): precon vs player medians for the six strip statistics, plus the
    # three counts that were being confused for one another on screen.
    return _j(_base(user) | {"baseline": base, "bands": bands, "decks": decks,
                             "comparison": A.commander_comparison(conn)})


@app.get("/api/corpus")
def api_corpus(user: str | None = Query(None)):
    conn = _conn(user)
    return _j(CO.role_summary(conn) | {"freshness": CO.freshness(conn)})


@app.get("/api/corpus/{role}")
def api_corpus_role(role: str, user: str | None = Query(None),
                    q: str = Query(""), view: str = Query("all"),
                    offset: int = Query(0)):
    conn = _conn(user)
    try:
        data = CO.cards(conn, role, q=q, view=view, offset=max(0, offset))
    except ValueError as e:
        raise HTTPException(404, str(e))
    summary = next((r for r in CO.role_summary(conn)["roles"]
                    if r["role"] == role), None)
    return _j(data | {"summary": summary})


# ------------------------------------------------------------------- shell

# The five colours on a card back. Inline SVG: no asset, no external request.
_FAVICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="7" fill="#191C20"/>'
    '<circle cx="16" cy="8.5" r="3.4" fill="#D9CB8F"/>'
    '<circle cx="23.6" cy="13.7" r="3.4" fill="#3B78C4"/>'
    '<circle cx="20.8" cy="22.6" r="3.4" fill="#6E6A78"/>'
    '<circle cx="11.2" cy="22.6" r="3.4" fill="#B8402F"/>'
    '<circle cx="8.4" cy="13.7" r="3.4" fill="#2F7D52"/></svg>')


@app.get("/favicon.svg", include_in_schema=False)
def favicon():
    return Response(_FAVICON, media_type="image/svg+xml",
                    headers={"Cache-Control": "max-age=86400"})


@app.get("/healthz")
def healthz():
    conn = db.connect(corpus_readonly=True)
    return {"ok": True,
            "cards": conn.execute("SELECT COUNT(*) FROM card").fetchone()[0],
            "users": db.users()}


@app.get("/{full_path:path}", include_in_schema=False)
def spa(full_path: str):
    """Every non-API path serves the SPA shell; the client routes from there."""
    if full_path.startswith(("api/", "static/", "assets/")):
        raise HTTPException(404)
    shell = DIST / "index.html"
    if not shell.exists():
        return Response("UI build missing — run ./build-npm.sh install && "
                        "./build-npm.sh run build", status_code=503,
                        media_type="text/plain")
    return FileResponse(shell)
