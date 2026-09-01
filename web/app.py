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
The Jinja templates it replaced remain under `web/templates/` for reference
until a cleanup pass removes them.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import (audit as A, budget as B, corpus as CO, db, edit as E,  # noqa: E402
                       findings as F, sideboard as S)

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
    return {"user": user or db.resolve_user(user), "users": db.users()}


# --------------------------------------------------------------- deck data

def _decks(conn):
    """The deck list is a triage view, not a directory.

    Colour identity and the latest run's error/warn counts both already exist,
    and without them this page cannot answer the only question a reader brings
    to it: which deck needs attention.
    """
    decks = [dict(r) for r in conn.execute(
        """SELECT d.id, d.name, d.format, d.detected_bracket,
                  COALESCE(SUM(dc.quantity), 0) cards
           FROM deck d LEFT JOIN deck_card dc ON dc.deck_id = d.id
           GROUP BY d.id ORDER BY d.name""")]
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


_TYPE_BUCKETS = (("Land", "Lands"), ("Creature", "Creatures"),
                 ("Planeswalker", "Planeswalkers"), ("Instant", "Instants"),
                 ("Sorcery", "Sorceries"), ("Artifact", "Artifacts"),
                 ("Enchantment", "Enchantments"), ("Battle", "Battles"))
_GROUP_ORDER = ("Commander", "Creatures", "Planeswalkers", "Instants",
                "Sorceries", "Artifacts", "Enchantments", "Battles", "Other",
                "Lands", "Sideboard", "Maybeboard")


def _bucket(c) -> str:
    if c["zone"] == "commander":
        return "Commander"
    if c["zone"] == "side":
        return "Sideboard"
    if c["zone"] == "maybe":
        return "Maybeboard"
    # Front face decides, and Land wins over Creature so Dryad Arbor files
    # where a deck sheet expects it.
    t = c["type_line"].split("//")[0]
    for needle, label in _TYPE_BUCKETS:
        if needle in t:
            return label
    return "Other"


def _groups(cards) -> list[dict]:
    """The deck sheet order: commander first, spells by type, lands last."""
    by: dict[str, list] = {}
    for c in cards:
        by.setdefault(_bucket(c), []).append(c)
    return [{"label": g, "cards": by[g],
             "n": sum(c["quantity"] for c in by[g])}
            for g in _GROUP_ORDER if g in by]


def _curve(cards) -> dict:
    """Nonland mana values, mainboard plus commander, 7+ folded together."""
    buckets = [0] * 8
    for c in cards:
        if c["zone"] not in ("main", "commander"):
            continue
        if "Land" in c["type_line"].split("//")[0]:
            continue
        buckets[min(int(c["mana_value"] or 0), 7)] += c["quantity"]
    return {"buckets": buckets, "top": max(buckets) or 1}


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

    # The baselines are MEASURED from the 190 precons, never typed in.
    st = A.deck_stats(conn, deck_id)
    base = A.baselines(conn)
    trim = lambda v: f"{round(v, 1):g}"   # "lands 38.0" is noise as precision
    strip = [("lands", st["lands"], trim(base["lands"])),
             ("ramp", st["ramp"], trim(base["ramp"])),
             ("mana sources", st["sources"], trim(base["sources"])),
             ("avg cost", f"{st['avg_mv']:.2f}", f"{base['avg_mv']:.2f}"),
             ("tutors", st["tutors"], trim(base["tutors"])),
             ("salt", f"{st['salt']:.1f}", f"{base['salt']:.1f}"),
             ("combos", st["combos"], None)]
    cards = E.cards(conn, deck_id)
    return _j(_base(user) | {
        "deck": dict(row),
        "identity": sorted(A.deck_identity(conn, deck_id),
                           key=lambda c: "WUBRG".index(c)),
        "stats": st, "strip": strip,
        "runs": all_runs, "current": current,
        "compared_to": against or prior, "changes": changes,
        "findings": findings,
        "groups": _groups(cards), "curve": _curve(cards),
        "cmdr": next((c for c in cards if c["zone"] == "commander"), None),
    })


# --------------------------------------------------------------------- api

@app.get("/api/meta")
def meta(user: str | None = Query(None)):
    _conn(user)
    return _base(user)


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
    plan = B.upgrade_plan(conn, deck_id, budget=budget, max_bracket=bracket)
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
        # pod already talks about it.
        conn.execute("UPDATE deck SET name=? WHERE id=?",
                     (result["commander"].split(",")[0], result["deck_id"]))
        conn.commit()
    A.persist(conn, result["deck_id"], A.audit(conn, result["deck_id"]))
    dname = conn.execute("SELECT name FROM deck WHERE id=?",
                         (result["deck_id"],)).fetchone()[0]
    return _j(result | {"name": dname})


@app.get("/api/sideboard")
def api_sideboard(user: str | None = Query(None), fmt: str = Query("modern"),
                  colors: str = Query("WUBRG")):
    """The field, not your deck. Identical for every user."""
    conn = _conn(user)
    colors = "".join(c for c in colors.upper() if c in "WUBRG") or "WUBRG"
    return _j({"fmt": fmt, "colors": colors,
               "field": S.field_weights(conn, fmt, 15),
               "demand": S.role_demand(conn, fmt),
               "plan": S.plan(conn, colors, fmt),
               "matchups": S.matchup_power(conn, fmt)})


@app.get("/api/corpus")
def api_corpus(user: str | None = Query(None)):
    return _j(CO.role_summary(_conn(user)))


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
