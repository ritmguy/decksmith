"""HTTP adapter over the engine. Read-only.

`web/` imports `decksmith`; never the reverse. That is the same relationship
`scripts/` already has, and it is what keeps the README's rule -- *the engine
MUST NOT import a web framework* -- literally true rather than reinterpreted.

**Read-only, and enforced rather than promised.** Every request opens the corpus
with `corpus_readonly=True`, so a bug in a handler cannot write the shared card
data. The user's own database is writable because audits persist findings, and
re-auditing is the one write this app does.

**Auth is the network.** This is served on a tailnet, so reaching it is the
authentication and there is no login to build. `?user=` selects whose decks are
shown; it is a convenience for switching, NOT a security boundary, and it must
not become one without real sessions in front of it.
"""
from __future__ import annotations

import sys
from pathlib import Path

import re
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import (audit as A, budget as B, corpus as CO, db, edit as E,  # noqa: E402
                       findings as F, sideboard as S)

app = FastAPI(title="decksmith")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
# htmx is served from here, not a CDN. A CDN `integrity` hash that did not match
# meant the browser silently blocked the script and every interactive control on
# every page was dead -- while the tests, which call the endpoints directly,
# all passed. Local also means the page works with no internet, which matters
# for a tailnet app used on a phone at a game shop.
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")),
          name="static")

_MANA = re.compile(r"\{([^}]{1,3})\}")


def mana(value) -> Markup:
    """`{1}{W}{W}` -> coloured pips. Costs are the subject's own notation, and
    leaving them as literal braces is where the page would read as a dump."""
    s = escape(str(value))
    if "{" not in s:
        return Markup(s)
    return Markup(_MANA.sub(
        lambda m: f'<i class="ms ms-{m.group(1) if m.group(1) in "WUBRG" else "C"}">'
                  f'{m.group(1)}</i>', s))


def ago(iso: str) -> str:
    """Runs are identified by hex. A time is what tells them apart."""
    try:
        t = datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return ""
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    secs = (datetime.now(timezone.utc) - t).total_seconds()
    for limit, div, unit in ((60, 1, "s"), (3600, 60, "m"),
                             (86400, 3600, "h"), (2592000, 86400, "d")):
        if secs < limit:
            return f"{int(secs // div)}{unit} ago"
    return t.strftime("%d %b")


def nice(value) -> str:
    """`removal_spot` -> `removal spot`. The engine's identifiers are stable
    API; the pod reading the page is not an audience for underscores."""
    return str(value).replace("_", " ")


_CAMEL = re.compile(r"(?<=[A-Za-z0-9])(?=[A-Z][a-z])|(?<=[a-z0-9])(?=[A-Z])")


def arch(value) -> str:
    """`GoryoReanimator` -> `Goryo Reanimator`, display-only. The canonical
    MTGOFormatData string stays canonical everywhere but the reader's eye."""
    return _CAMEL.sub(" ", str(value))


templates.env.filters["mana"] = mana
templates.env.filters["ago"] = ago
templates.env.filters["nice"] = nice
templates.env.filters["arch"] = arch


def _conn(user: str | None):
    try:
        return db.connect(user, corpus_readonly=True)
    except SystemExit as e:                    # resolve_user refuses to guess
        raise HTTPException(status_code=400, detail=str(e))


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


def _ctx(request, user, **kw):
    return {"request": request, "user": user or db.resolve_user(user),
            "users": db.users(), **kw}


@app.get("/", response_class=HTMLResponse)
def index(request: Request, user: str | None = Query(None)):
    conn = _conn(user)
    return templates.TemplateResponse(
        request, "index.html", _ctx(request, user, decks=_decks(conn)))


@app.get("/deck/{deck_id}", response_class=HTMLResponse)
def deck(request: Request, deck_id: int, user: str | None = Query(None),
         run: str | None = Query(None), against: str | None = Query(None)):
    conn = _conn(user)
    row = conn.execute("SELECT * FROM deck WHERE id=?", (deck_id,)).fetchone()
    if not row:
        raise HTTPException(404, f"no deck {deck_id} for this user")

    all_runs = F.runs(conn, deck_id)
    findings = F.for_run(conn, deck_id, run)
    current = run or (all_runs[0]["run_id"] if all_runs else None)

    # A run is only worth comparing against another run, and the default
    # comparison is the one people actually want: what changed since last time.
    prior = None
    for r in all_runs:
        if r["run_id"] != current:
            prior = r["run_id"]
            break
    changes = (F.diff(conn, deck_id, against or prior, current)
               if (against or prior) and current else None)

    # The baselines are MEASURED from the 190 precons. They were briefly typed
    # into the template as constants, which meant the page would keep asserting
    # them after a re-ingest changed the corpus underneath.
    st = A.deck_stats(conn, deck_id)
    base = A.baselines(conn)
    # Medians of 190 decks are fractional only sometimes: sources really is
    # 45.5, but "lands 38.0" is noise pretending to be precision.
    trim = lambda v: f"{round(v, 1):g}"
    strip = [("lands", st["lands"], trim(base["lands"])),
             ("ramp", st["ramp"], trim(base["ramp"])),
             ("mana sources", st["sources"], trim(base["sources"])),
             ("avg cost", f"{st['avg_mv']:.2f}", f"{base['avg_mv']:.2f}"),
             ("tutors", st["tutors"], trim(base["tutors"])),
             ("salt", f"{st['salt']:.1f}", f"{base['salt']:.1f}"),
             ("combos", st["combos"], None)]
    return templates.TemplateResponse(request, "deck.html", _ctx(
        request, user, deck=dict(row), stats=st, strip=strip,
        identity=sorted(A.deck_identity(conn, deck_id),
                        key=lambda c: "WUBRG".index(c)),
        findings=findings, runs=all_runs, current=current,
        cards=(deck_cards := E.cards(conn, deck_id)),
        groups=_groups(deck_cards), curve=_curve(deck_cards),
        cmdr=next((c for c in deck_cards if c["zone"] == "commander"), None),
        q="",
        **_plan(conn, deck_id, None, None),
        compared_to=against or prior, changes=changes,
        layers=["diagnosis", "measurement", "prescription"]))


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


def _plan(conn, deck_id, spend, bracket):
    plan = B.upgrade_plan(conn, deck_id, budget=spend, max_bracket=bracket)
    return {"plan": plan, "blocks": F.upgrade_lists(plan),
            "spend": spend, "bracket": bracket}


@app.get("/deck/{deck_id}/upgrade", response_class=HTMLResponse)
def upgrade(request: Request, deck_id: int, user: str | None = Query(None),
            budget: float | None = Query(None), bracket: int | None = Query(None)):
    """The upgrade block on its own, so changing a budget re-fetches only it."""
    conn = _conn(user)
    if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
        raise HTTPException(404, f"no deck {deck_id} for this user")
    return templates.TemplateResponse(request, "_upgrade.html", _ctx(
        request, user, deck={"id": deck_id}, **_plan(conn, deck_id, budget, bracket)))


@app.post("/deck/{deck_id}/audit", response_class=HTMLResponse)
def reaudit(request: Request, deck_id: int, user: str | None = Query(None)):
    """Re-run the audit and return the findings block for HTMX to swap in.

    The one write. Uses a normal connection -- findings are the user's own data
    -- while the corpus stays read-only for every other request.
    """
    conn = db.connect(user)
    if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
        raise HTTPException(404, f"no deck {deck_id} for this user")
    fs = A.audit(conn, deck_id)
    A.persist(conn, deck_id, fs)
    return templates.TemplateResponse(request, "_findings.html", _ctx(
        request, user, findings=F.for_run(conn, deck_id), changes=None,
        layers=["diagnosis", "measurement", "prescription"]))


# ------------------------------------------------------------------- editing
# Mutations re-audit and then announce `deckChanged`; the findings and upgrade
# blocks listen for it and refetch themselves. That keeps the loop -- change a
# card, see which flags move -- without the mutation route having to know what
# else is on the page.

def _changed(request, user, deck_id, conn):
    """Answer the mutation immediately; let the audit catch up separately.

    Re-auditing inside the mutation made adding a card a >2s round trip, because
    the audit walks combos before anything renders. The card list is the part
    the person is looking at, so it returns at once and `deckChanged` sends the
    findings and upgrade blocks to refetch -- and THAT request re-audits.
    """
    cs = E.cards(conn, deck_id)
    r = templates.TemplateResponse(request, "_cards.html", _ctx(
        request, user, deck={"id": deck_id}, cards=cs, groups=_groups(cs),
        curve=_curve(cs), q=""))
    r.headers["HX-Trigger"] = "deckChanged"
    return r


def _writable(user, deck_id):
    conn = db.connect(user)
    if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
        raise HTTPException(404, f"no deck {deck_id} for this user")
    return conn


@app.get("/deck/{deck_id}/cards", response_class=HTMLResponse)
def deck_cards(request: Request, deck_id: int, user: str | None = Query(None)):
    conn = _conn(user)
    cs = E.cards(conn, deck_id)
    return templates.TemplateResponse(request, "_cards.html", _ctx(
        request, user, deck={"id": deck_id}, cards=cs, groups=_groups(cs),
        curve=_curve(cs), q=""))


@app.get("/deck/{deck_id}/search", response_class=HTMLResponse)
def deck_search(request: Request, deck_id: int, user: str | None = Query(None),
                q: str = Query("")):
    conn = _conn(user)
    return templates.TemplateResponse(request, "_search.html", _ctx(
        request, user, deck={"id": deck_id}, q=q,
        results=E.search(conn, q, deck_id=deck_id)))


@app.post("/deck/{deck_id}/cards", response_class=HTMLResponse)
def add_card(request: Request, deck_id: int, oracle_id: str = Query(...),
             user: str | None = Query(None)):
    conn = _writable(user, deck_id)
    try:
        E.add_card(conn, deck_id, oracle_id)
    except E.EditError as e:
        raise HTTPException(400, str(e))
    return _changed(request, user, deck_id, conn)


@app.post("/deck/{deck_id}/cards/remove", response_class=HTMLResponse)
def remove_card(request: Request, deck_id: int, oracle_id: str = Query(...),
                zone: str = Query("main"), user: str | None = Query(None)):
    conn = _writable(user, deck_id)
    try:
        # The list shows every zone, so the button has to say which one it is
        # removing from -- defaulting to `main` made the commander unremovable.
        E.remove_card(conn, deck_id, oracle_id, 1, zone)
    except E.EditError as e:
        raise HTTPException(400, str(e))
    return _changed(request, user, deck_id, conn)


@app.get("/card/{oracle_id}", response_class=HTMLResponse)
def card(request: Request, oracle_id: str, user: str | None = Query(None)):
    """One card's art and text, fetched when a deck row is first opened.

    Deferring this is not cosmetic: 89 card scans is ~7 MB. `loading="lazy"`
    was doing that job, and a closed `<details>` -- which the code claimed was
    deferring it -- turns out NOT to; with eager loading all 89 fetch on page
    load. Loading the body on demand makes the deferral a property of the
    markup rather than of a browser heuristic, and it is testable.
    """
    conn = _conn(user)
    row = conn.execute(
        """SELECT oracle_id, name, type_line, oracle_text, mana_cost
           FROM card WHERE oracle_id=?""", (oracle_id,)).fetchone()
    if not row:
        raise HTTPException(404, "no such card")
    art = E.printings(conn, [oracle_id]).get(oracle_id)
    # The roles moved off the closed row and into this body: 89 rows of role
    # hints made the sheet two lines tall per card, and the person who wants
    # to know WHY a card is here has already opened it.
    from decksmith.annotate import SEEN, active_version
    roles = sorted(pred for (pred,) in conn.execute(
        """SELECT predicate FROM card_predicate WHERE oracle_id=? AND version=?""",
        (oracle_id, active_version(conn))) if pred != SEEN)
    return templates.TemplateResponse(request, "_card.html", _ctx(
        request, user, c=dict(row), print=art, roles=roles))


@app.get("/deck/{deck_id}/findings", response_class=HTMLResponse)
def deck_findings(request: Request, deck_id: int, user: str | None = Query(None),
                  reaudit: int = Query(0)):
    """`reaudit=1` is the post-mutation path: the deck moved, so the previous
    run is stale and rendering it would show an audit of a deck that no longer
    exists."""
    if reaudit:
        w = _writable(user, deck_id)
        A.persist(w, deck_id, A.audit(w, deck_id))
    conn = _conn(user)
    return templates.TemplateResponse(request, "_findings.html", _ctx(
        request, user, deck={"id": deck_id}, findings=F.for_run(conn, deck_id),
        changes=None, layers=["diagnosis", "measurement", "prescription"]))


@app.get("/import", response_class=HTMLResponse)
def import_page(request: Request, user: str | None = Query(None)):
    _conn(user)                                # resolve or 400, chrome needs it
    return templates.TemplateResponse(request, "import.html", _ctx(
        request, user, result=None, error=None, name="", fmt="commander",
        decklist=""))


@app.post("/import", response_class=HTMLResponse)
async def import_post(request: Request, user: str | None = Query(None)):
    """Create a deck from a pasted list, audit it, and report -- including the
    lines that resolved to nothing, because a typo swallowed silently would
    surface later as a deck mysteriously one card short."""
    # Parsed by hand: this Starlette refuses request.form() without the
    # python-multipart package even for urlencoded bodies, and a stdlib parse
    # beats a new dependency in a service with three of them.
    from urllib.parse import parse_qs
    form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
    name = (form.get("name") or "").strip()
    fmt = form.get("format") or "commander"
    text = form.get("decklist") or ""
    conn = db.connect(user)
    try:
        result = E.import_text(conn, name or "New deck", fmt, text)
    except E.EditError as e:
        return templates.TemplateResponse(request, "import.html", _ctx(
            request, user, result=None, error=str(e), name=name, fmt=fmt,
            decklist=text))
    if result["commander"] and not name:
        # "Aurelia, Exemplar of Justice" names the deck "Aurelia" -- how the
        # pod already talks about it.
        conn.execute("UPDATE deck SET name=? WHERE id=?",
                     (result["commander"].split(",")[0], result["deck_id"]))
        conn.commit()
    A.persist(conn, result["deck_id"], A.audit(conn, result["deck_id"]))
    dname = conn.execute("SELECT name FROM deck WHERE id=?",
                         (result["deck_id"],)).fetchone()[0]
    return templates.TemplateResponse(request, "import.html", _ctx(
        request, user, result=result | {"name": dname}, error=None, name=name,
        fmt=fmt, decklist=""))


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


@app.get("/sideboard", response_class=HTMLResponse)
def sideboard(request: Request, user: str | None = Query(None),
              fmt: str = Query("modern"), colors: str = Query("WUBRG")):
    """The field, not your deck.

    Read-only over the metagame tables, which are shared corpus data -- this
    page is identical for every user, and needs a connection only because the
    template chrome names one.
    """
    conn = _conn(user)
    colors = "".join(c for c in colors.upper() if c in "WUBRG") or "WUBRG"
    demand = S.role_demand(conn, fmt)
    return templates.TemplateResponse(request, "sideboard.html", _ctx(
        request, user, fmt=fmt, colors=colors,
        field=S.field_weights(conn, fmt, 15),
        demand=demand,
        plan=S.plan(conn, colors, fmt),
        matchups=S.matchup_power(conn, fmt)))


# -------------------------------------------------------------------- corpus
# Judging the annotations rather than using them. Read-only on purpose: the web
# connection opens the corpus read-only, and a browsing page is not where the
# yardstick should get quietly rewritten.

@app.get("/corpus", response_class=HTMLResponse)
def corpus(request: Request, user: str | None = Query(None)):
    return templates.TemplateResponse(request, "corpus.html", _ctx(
        request, user, **CO.role_summary(_conn(user))))


@app.get("/corpus/{role}", response_class=HTMLResponse)
def corpus_role(request: Request, role: str, user: str | None = Query(None),
                q: str = Query(""), view: str = Query("all"),
                offset: int = Query(0)):
    conn = _conn(user)
    try:
        data = CO.cards(conn, role, q=q, view=view, offset=max(0, offset))
    except ValueError as e:
        raise HTTPException(404, str(e))
    summary = next((r for r in CO.role_summary(conn)["roles"] if r["role"] == role), None)
    return templates.TemplateResponse(request, "corpus_role.html", _ctx(
        request, user, summary=summary, **data))


@app.get("/healthz")
def healthz():
    conn = db.connect(corpus_readonly=True)
    return {"ok": True,
            "cards": conn.execute("SELECT COUNT(*) FROM card").fetchone()[0],
            "users": db.users()}
