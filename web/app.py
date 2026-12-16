"""JSON API over the engine, plus the built Svelte SPA. Read-only by default.

`web/` imports `decksmith`; never the reverse. That is the same relationship
`scripts/` already has, and it is what keeps the README's rule -- *the engine
MUST NOT import a web framework* -- literally true rather than reinterpreted.

**Read-only, and enforced rather than promised.** Every GET opens the corpus
with `corpus_readonly=True`, so a bug in a handler cannot write the shared card
data. The user's own database is writable because audits persist findings;
re-auditing, deck edits, imports, brews and saved versions are the only writes
this app does.

**Accounts, not the network** (Chris, 2026-09-15; `plans/multi-user.md`). This
used to say "reaching it is the authentication and there is no login to build",
with `?user=` choosing whose decks to show. The app is reachable from the LAN
as well as the tailnet, and the pod wanted private decks, so that stopped being
true. Now a signed session cookie says who is asking, and the signed-in person
IS the owner of every read and write: there is no parameter left that names
anybody else. `_SessionGate` refuses every `/api/` request without one, so a
route added later cannot forget to check. The engine side is `decksmith/auth.py`.

**The UI is a Svelte SPA** built from `webapp/` into `web/dist` (see
`build-npm.sh`); this module serves its static shell for every non-API path.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import sys
import threading
from contextlib import asynccontextmanager
import time
from pathlib import Path
from typing import Callable, Generator

from http.cookies import SimpleCookie
from urllib.parse import urlsplit

# anyio is not a new dependency: it is Starlette's own concurrency layer, the
# thing `StreamingResponse` already drives every sync generator through.
import anyio
import anyio.from_thread
import anyio.lowlevel
from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import (advisor, archetypes as AR, arenagame as AG, arenalog as AL,  # noqa: E402
                       audit as A, auth, brew, compare, upgrade as B, role_budget as BU,
                       corpus as CO, db, edit as E, field as FD, findings as F,
                       formats as FM, gamenotes as GN, gamereview as GR, mechanics as ME, metagame as MG,
                       names as N, prices,
                       scanner as SC, sheet, sideboard as S, usage, versions)


def _warm_baselines(stop: threading.Event | None = None) -> None:
    """Build the population caches a deck page and a Brew turn read, once,
    at startup -- IN THE BACKGROUND since 2026-10-08.

    Measured 2026-09-12 on a freshly restarted container: the landing page came
    back in 0.12s and **the first deck view took 4.2s for Modern, 1.6s for
    Commander** -- almost all of it `audit.baselines()` filling its cache
    (2,549ms for Modern, which aggregates 13,534 tournament decks, against
    1,159ms for Commander's 1,004 precons and player decks). Neither cost is
    deck-specific, which is why the SECOND deck came back in 0.2s.

    It ran SYNCHRONOUSLY in `lifespan` until 2026-10-08, because a background
    thread tried first made a request arriving mid-warm recompute the same
    baselines alongside it (**6.6s**, against 4.2s with no warmer). That was
    the right trade at ~6s of warm-up. It grew: ~14-18s once the mechanics
    populations joined (2026-09-18), then the Brew caches, and **28.8s**
    measured on 2026-10-08 (20.4s on that afternoon's deploy) -- half a
    minute after every deploy in which the site refused connections
    outright, a worse first impression than one slow deck page. So it runs on
    a daemon thread now and the server accepts requests at once. A request
    that lands mid-warm computes what it needs alongside the warmer, which
    is the 6.6s case: slower than a warm page, far quicker than waiting out
    the whole warm-up.

    What made the background affordable is 4b of plans/brew-polish.md: the
    caches used to go cold again between requests (`db.corpus_epoch` moved
    whenever SQLite deleted and recreated an empty WAL), so a warmer only
    ever bought the first few requests. Now a warm cache stays warm until the
    corpus really changes.

    Its OWN connection, opened and closed on the warm thread: sqlite
    connections do not cross threads (CLAUDE.md). `stop` is checked between
    steps, so a shutdown -- in production the process exit, in the test
    suite a `with TestClient(app)` closing -- ends it within one step rather
    than leaving it filling caches behind the next test.

    Per format rather than one try around the loop: a format with no ingested
    population must not stop the others being warmed. Failures are printed and
    swallowed -- a cold cache is slow, but a warmer that raises would take the
    whole app down for a performance optimisation.
    """
    stop = stop or threading.Event()
    t0 = time.perf_counter()
    try:
        conn = db.connect_shared()                    # needs no user: see connect_shared
    except Exception as e:                            # never fatal
        print(f"[warm] skipped: {e}", flush=True)
        return
    from decksmith import manabase as MB, reach as RE

    def brew_field(fmt):
        RE._field(conn, fmt)
        MB._field_lands(conn, fmt)

    # (label, thunk), in the order a first visit needs them: the deck page's
    # baselines and role targets, then its themes, then Brew's lookups.
    steps = [(fmt, lambda f=fmt: A.baselines(conn, f)) for fmt in FM.FORMATS]
    steps.append(("targets", lambda: BU.effective_targets(conn)))
    # What a deck's themes are unusual AGAINST, on every deck page since
    # 2026-09-18. Cold: Commander 1.0s, Standard 1.1s, Modern 3.1s (14,854
    # decks); a format with no field returns at once. Brawl shares
    # Commander's and costs nothing the second time.
    steps += [(f"mechanics {fmt}", lambda f=fmt: ME.population(conn, f))
              for fmt in FM.FORMATS]
    # Brew's lookups (plans/brew.md). Cold, the first `reach` after a deploy
    # cost ~3.0s and the first `measure` on a Modern deck 6s (once 17.8s under
    # load), all of it these three caches; warm, 0.05s and 0.14s. A model
    # waiting on a tool is a person waiting on a turn, so pay it here.
    steps.append(("reach roles", lambda: RE._roles(conn)))
    steps += [(f"brew {fmt}", lambda f=fmt: brew_field(f))
              for fmt, rules in FM.FORMATS.items() if rules.population == FM.FIELD]
    try:
        for label, step in steps:
            _Busy.wait_idle(stop)
            if stop.is_set():
                print(f"[warm] stopped before {label}", flush=True)
                return
            try:
                step()
            except Exception as e:
                print(f"[warm] {label}: {e}", flush=True)
    finally:
        conn.close()
    print(f"[warm] baselines ready in {time.perf_counter() - t0:.1f}s", flush=True)
    _refresh_findings(stop)


def _refresh_findings(stop: threading.Event) -> None:
    """Re-audit every member's decks whose findings are stale -- after a
    deploy, all of them (plans/stale-findings.md). Here and in the hourly
    cron, never in a GET: `api_audit` is the one write a read never triggers.

    After the warm-up, because an audit reads the same baselines; between
    decks it waits out live requests like every warm step, and a shutdown
    stops it after the current deck. Each member's file on its own connection,
    opened on this thread. A deck whose findings did not change is stamped,
    not re-run, so the page's history stays a record of changes."""
    t0 = time.perf_counter()

    def between() -> bool:
        _Busy.wait_idle(stop)
        return not stop.is_set()

    for user in db.users():
        if stop.is_set():
            return
        try:
            conn = db.connect(user, corpus_readonly=True)
        except Exception as e:                        # never fatal
            print(f"[warm] findings {user}: {e}", flush=True)
            continue
        try:
            got = A.refresh_stale(conn, between)
        except Exception as e:
            print(f"[warm] findings {user}: {e}", flush=True)
            continue
        finally:
            conn.close()
        if got:
            tally: dict[str, int] = {}
            for v in got.values():
                k = v if v in ("same", "new") else "failed"
                tally[k] = tally.get(k, 0) + 1
            print(f"[warm] findings {user}: {len(got)} stale decks re-audited "
                  f"({', '.join(f'{n} {k}' for k, n in sorted(tally.items()))}) "
                  f"in {time.perf_counter() - t0:.1f}s", flush=True)


class _Busy:
    """Counts the API requests in flight, so the warm-up steps aside for them.

    A request that lands mid-warm builds what it needs itself, and while the
    warmer builds something else beside it the two share one GIL. Measured
    2026-10-08 on a copy of the live data, Modern deck 194's page 1s into
    the warm-up: **10.3s** with the warmer running on, **7.5s** when it
    waits between steps while a request is in flight, against 6.2s with no
    warmer at all. Whatever the request built, the warmer then finds cached.
    It waits BETWEEN steps only -- a step already running finishes -- and a
    long Brew stream holds it off for its length, which costs nothing: the
    turn's own lookups fill the caches they use.

    Pure ASGI, like `_SessionGate`, so a streaming response counts until its
    last chunk is sent.
    """
    _n = 0
    _idle = threading.Condition()

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            await self.app(scope, receive, send)
            return
        with _Busy._idle:
            _Busy._n += 1
        try:
            await self.app(scope, receive, send)
        finally:
            with _Busy._idle:
                _Busy._n -= 1
                _Busy._idle.notify_all()

    @classmethod
    def wait_idle(cls, stop: threading.Event) -> None:
        with cls._idle:
            while cls._n and not stop.is_set():
                cls._idle.wait(timeout=0.5)


@asynccontextmanager
async def lifespan(_: FastAPI):
    """`lifespan`, not the deprecated `@app.on_event("startup")`. Starts the
    warm-up on its own thread and yields at once (see `_warm_baselines`);
    on shutdown it asks the warmer to stop after its current step."""
    stop = threading.Event()
    threading.Thread(target=_warm_baselines, args=(stop,), name="warm",
                     daemon=True).start()
    try:
        yield
    finally:
        stop.set()


app = FastAPI(title="whetstone (decksmith)", lifespan=lifespan)
app.add_middleware(_Busy)

COOKIE = "ws_session"
_MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


class _SessionGate:
    """Every `/api/` request needs a session, except `/api/auth/*` (D13).

    A middleware rather than only a per-route dependency, so the rule is
    structural: a route added next month is behind the login whether or not
    its author remembered. Pure ASGI rather than `BaseHTTPMiddleware`, which
    wraps the response and has history with streaming ones -- and four of
    these routes are SSE.

    It also refuses a cross-site write (D14). SameSite=Lax already keeps the
    cookie off a cross-site POST; checking `Origin` against `Host` is the
    second lock, and it covers `/api/auth/login` itself.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith("/api/"):
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1"): v.decode("latin-1")
                   for k, v in scope.get("headers", [])}
        origin = headers.get("origin")
        if (scope.get("method") in _MUTATING and origin
                and urlsplit(origin).netloc != headers.get("host")):
            return await JSONResponse({"detail": "cross-site request refused"},
                                      status_code=403)(scope, receive, send)
        if not path.startswith("/api/auth/"):
            user = auth.current_user(_cookie(headers.get("cookie")))
            if not user:
                return await JSONResponse({"detail": "signed out"},
                                          status_code=401)(scope, receive, send)
            scope.setdefault("state", {})["user"] = user
        return await self.app(scope, receive, send)


def _cookie(raw: str | None) -> str | None:
    if not raw:
        return None
    jar = SimpleCookie()
    try:
        jar.load(raw)
    except Exception:
        return None
    return jar[COOKIE].value if COOKIE in jar else None


app.add_middleware(_SessionGate)


def _me(request: Request) -> str:
    """The signed-in person -- the owner of everything the route touches."""
    user = getattr(request.state, "user", None)
    if not user:                               # unreachable behind the gate
        raise HTTPException(401, "signed out")
    return user

DIST = Path(__file__).parent / "dist"
app.mount("/static", StaticFiles(directory=str(Path(__file__).parent / "static")),
          name="static")
if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(DIST / "assets")), name="assets")

# tesseract.js and its WASM core, 9.5MB served from the data mount rather than
# baked into the image (D1). Mounted only when the directory exists, so a
# deployment that has not seeded them 404s honestly instead of handing the
# browser the SPA shell to eval as JavaScript.
if SC.ASSET_DIR.is_dir():
    app.mount("/scan", StaticFiles(directory=str(SC.ASSET_DIR)), name="scan")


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


def _conn(user: str, readonly: bool = True):
    # `db.connect` raises SystemExit for a user whose file is gone. Behind the
    # session gate that means the file was removed mid-session; unhandled, it
    # would reach the client as a 500, so every route connects through here.
    try:
        return db.connect(user, corpus_readonly=readonly)
    except SystemExit as e:
        raise HTTPException(status_code=400, detail=str(e))


def _writable(user, deck_id):
    conn = _conn(user, readonly=False)
    if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
        raise HTTPException(404, f"no deck {deck_id} for this user")
    return conn


def _base(user):
    # `users` is gone (D2): decks are private, so the list of who else has an
    # account is not this page's business either.
    return {"user": user, "admin": auth.admin(user),
            # The UI renders LLM affordances only when this is true.
            "llm": advisor.available(),
            # The SERVER half of the camera gate (Decision B). It knows whether
            # the OCR assets exist; only the BROWSER knows whether the camera
            # API is reachable, which needs a secure context and cannot be
            # inferred from the request. Both gates, or a scan button that
            # silently does nothing -- the one outcome to avoid, because it
            # reads as broken rather than as unavailable.
            "scan": SC.assets_ready(),
            # Whose money every price in the answer is (plans/regional-
            # settings.md D7): the page writes this symbol, never its own `$`.
            # `money`, not `price`: routes answer `_base(user) | {...}`, and
            # Brew's state carries a numeric `price` that would overwrite it.
            "money": prices.of_member(user).payload()}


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
    # A brew OF a deck leaves the Decks list (brew-apply D43, Chris: "I
    # don't want to clutter the main list page"). The page filters on this
    # rather than the server dropping the row, because Compare's picker reads
    # the same list and still offers brews, after the main decks.
    copies = brew.originals(conn)
    for d in decks:
        d["brew_of"] = copies.get(d["id"])
    # The run the deck page opens on, not the newest run that found something
    # (deck 194's tile read a run five weeks older than its page; F.latest_counts).
    sev = F.latest_counts(conn)
    for d in decks:
        # Identity for Commander, cast colours for a 60-card deck (item 3).
        d["identity"] = A.deck_colours(conn, d["id"], d["format"])
        counts = sev.get(d["id"])
        d["errors"] = counts["errors"] if counts else 0
        d["warns"] = counts["warns"] if counts else 0
        d["audited"] = counts is not None
        # A tile with no commander art leads with what the deck IS (UI revamp
        # Stage 5): its lands and avg cost, and -- in a format with a field --
        # the archetype the engine reads it as. Four of Chris's ten decks were
        # a grey box with the format's name across it.
        d["lands"] = d["avg_mv"] = d["archetype"] = None
        try:
            # Only where a tile has no art to lead with: `deck_stats` is ~55ms a
            # deck, and the six Commander tiles keep their commander's scan.
            if FM.get(d["format"]).has_commander:
                continue
            st = A.deck_stats(conn, d["id"], fmt=d["format"])
            d["lands"], d["avg_mv"] = st.get("lands"), st.get("avg_mv")
            if FM.get(d["format"]).population == A.formats.FIELD:
                cls = AR.classify_deck(conn, d["id"], d["format"])
                if cls.get("kind") in ("archetype", "declared"):
                    d["archetype"] = cls.get("archetype")
        except Exception as e:      # a tile must not take the Decks page down
            print(f"[decks] tile facts for deck {d['id']} failed: {e}", flush=True)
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
    # Each deck's MTGA record over the last week (M13): a raw W-L, null when
    # the deck played no match in the window. One read for every tile.
    try:
        week = AL.week_records(conn)
    except Exception as e:          # a tile must not take the Decks page down
        print(f"[decks] the week's MTGA records failed: {e}", flush=True)
        week = {}
    for d in decks:
        d["arena"] = week.get(d["id"])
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
    # `stat_baselines`, not `baselines`: the strip and the stat findings read
    # ONE baseline (S5), which for a constructed deck is its own archetype
    # when that archetype has enough decks behind it.
    base = A.stat_baselines(conn, deck_id, row["format"])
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
            # Which of the two field populations (S5); the caption under the
            # strip names the archetype and its deck count.
            return "archetype" if base.get("archetype") else "field"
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
             # Salt is EDHREC's measure of a casual COMMANDER table (S11):
             # nothing judges it in a format without one, and the audit has
             # never emitted SALT_HIGH there, so the cell was a verdict with
             # no finding behind it.
             *([cell("salt", "salt", st["salt"], one, one)]
               if rules.has_commander else []),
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
        # No salt: a sideboard only exists in formats without a commander,
        # and salt means nothing there (S11).
        sideboard = {"size": sb["size"], "lands": sb["lands"],
                     "avg_mv": sb["avg_mv"],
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
    # One bracket, spelled one way (S9). `deck.detected_bracket` stays for
    # compatibility; `label` is what every surface prints and `effective` is
    # what every comparison uses. All three null for a format with no bracket.
    detected = row["detected_bracket"] if rules.has_commander else None
    bracket = {"detected": detected, "label": A.bracket_label(detected),
               "effective": A.effective_bracket(detected)}
    return _j(_base(user) | {
        "deck": dict(row), "archetype": arch, "sideboard": sideboard,
        "bracket": bracket,
        # Commander's colour identity, or the colours a 60-card deck casts
        # (brew-polish item 3: brew 216, Dimir, read U B G for one Tamiyo).
        "identity": A.deck_colours(conn, deck_id, row["format"]),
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
        # What the deck is doing, read off its own cards (`mechanics.themes`).
        # In the BUNDLE, not a route of its own: an edit returns this same
        # payload, so a card added to a graveyard deck moves the count with it.
        # `reliable: false` (no population for this format, or no
        # `card_mechanic`) and the page draws nothing.
        "themes": ME.themes(conn, deck_id),
        # Where the deck's Brew build stands, for the chip beside `versions`
        # (brew-polish item 2). Three reads by deck id, no audit. Null with no
        # provider: the chip links to a workspace that would answer 503.
        "brew": brew.chip(conn, deck_id) if advisor.available() else None,
        # The brews started from this deck (brew-apply D43): they left the
        # Decks list, so this is where they are found -- "2 brews" on the meta
        # line -- and where "Continue brew" finds the open one (D42). Not
        # behind the provider: with the AI off they are still decks, and this
        # is the one way back to them.
        "brews": brew.brews_of(conn, deck_id),
        "compare": _compare_preset(conn, deck_id),
        # The "on MTGA" line (D57, D59): this deck's results from the member's
        # uploaded logs, by the version MTGA played. Not behind the provider:
        # a result needs no AI. Null when no match is this deck, and at once
        # for a member with none -- every edit answers with this bundle.
        "mtga": AL.for_deck(conn, deck_id),
    })


def _compare_preset(conn, deck_id: int) -> dict:
    """The deck page's Compare button, preset to the obvious pair (D36).

    Brew live test 2 never found Compare: it was reachable only from a
    version row under `versions`. A person asking "what did the AI change?"
    means one of three pairs, and the preset answers each in one tap:
    a brew that came in from a deck reads from its base, the `start` version
    (D31) or the list it last applied (brew-apply D41);
    a deck a brew was started from reads against that brew, the newest if
    there are several; anything else opens the picker with this deck on b.
    No provider check: Compare has no AI on it, so it stays with the AI off."""
    base = brew._base(conn, deck_id)
    if base:
        return {"a": f"version:{base['id']}", "b": f"deck:{deck_id}"}
    brewed = conn.execute(
        """SELECT deck_id FROM brew WHERE json_extract(seed, '$.deck_id') = ?
           AND deck_id <> ? ORDER BY created_at DESC, deck_id DESC LIMIT 1""",
        (deck_id, deck_id)).fetchone()
    if brewed:
        return {"a": f"deck:{deck_id}", "b": f"deck:{brewed[0]}"}
    return {"a": None, "b": f"deck:{deck_id}"}


# --------------------------------------------------------------------- api

# -------------------------------------------------------------------- auth

_AUTH_STATUS = {"invalid": 400, "taken": 409, "denied": 401, "throttled": 429}


def _auth_error(e: auth.AuthError) -> JSONResponse:
    body = {"detail": str(e)}
    headers = {}
    if e.retry_after:
        body["retry_after"] = e.retry_after
        headers["Retry-After"] = str(e.retry_after)
    return JSONResponse(body, status_code=_AUTH_STATUS[e.kind], headers=headers)


def _over_https(request: Request) -> bool:
    """Whether the BROWSER's side of this request was HTTPS.

    The app itself only ever speaks plain HTTP; Caddy and `tailscale serve`
    both end the TLS and say so in X-Forwarded-Proto. The header is believed
    from anyone, on purpose: all it decides here is whether the caller's own
    cookie is marked Secure, so a client that lies only signs itself out."""
    sent = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return "https" in (request.url.scheme, sent)


def _signed_in(request: Request, name: str, session_epoch: int, admin: bool) -> JSONResponse:
    """The session cookie (D9). HttpOnly: the page never needs to read it.
    Lax, so a deck link pasted into the group chat opens signed in. Secure
    exactly when the browser came over HTTPS: on plain HTTP a Secure cookie
    would simply never be sent back, and nobody could stay signed in."""
    resp = JSONResponse({"user": name, "admin": admin})
    resp.set_cookie(COOKIE, auth.issue(name, session_epoch),
                    max_age=auth.SESSION_SECONDS, httponly=True,
                    samesite="lax", path="/", secure=_over_https(request))
    return resp


# Sync `def` on purpose: scrypt is ~50ms of CPU, which belongs on the
# threadpool, not on the event loop every other request is waiting on.
@app.get("/api/auth/signup")
def api_signup_state():
    """Whether the sign-in page offers "Create account" (`auth.signup_open`).
    Under `/api/auth/`, so the signed-out page can ask."""
    return {"open": auth.signup_open()}


@app.post("/api/auth/signup")
def api_signup(request: Request, body: dict = Body(...)):
    # The page hides the form when sign-up is closed, but the page is not
    # the lock: a POST from anywhere else is refused here before a file exists.
    if not auth.signup_open():
        return JSONResponse(
            {"detail": "new accounts are made by whoever runs Whetstone -- ask them for one"},
            status_code=403)
    try:
        name, ep = auth.signup(body.get("name"), body.get("password"))
    except auth.AuthError as e:
        return _auth_error(e)
    return _signed_in(request, name, ep, False)


@app.post("/api/auth/login")
def api_login(request: Request, body: dict = Body(...)):
    try:
        name, ep, admin = auth.login(body.get("name"), body.get("password"))
    except auth.AuthError as e:
        return _auth_error(e)
    return _signed_in(request, name, ep, admin)


@app.post("/api/auth/logout")
def api_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE, path="/")
    return resp


@app.get("/api/auth/me")
def api_auth_me(request: Request):
    user = auth.current_user(request.cookies.get(COOKIE))
    if not user:
        return JSONResponse({"detail": "signed out"}, status_code=401)
    return {"user": user, "admin": auth.admin(user)}


@app.post("/api/auth/password")
def api_password(request: Request, body: dict = Body(...)):
    """Change your own password. The new epoch signs out every OTHER device;
    this one gets a fresh cookie. Rules live in `auth.change_password`."""
    user = auth.current_user(request.cookies.get(COOKIE))
    if not user:
        return JSONResponse({"detail": "signed out"}, status_code=401)
    try:
        ep, admin = auth.change_password(user, body.get("current"), body.get("new"))
    except auth.AuthError as e:
        if e.kind == "denied":
            return JSONResponse({"detail": "your current password is wrong"},
                                status_code=401)
        return _auth_error(e)
    return _signed_in(request, user, ep, admin)


# How long a market change may spend re-checking decks before it answers.
# Measured 2026-12-10 on Chris's 13: 0.07-0.7s a deck once the format's
# baselines are warm, 3.3s for the first Modern deck that builds them. What
# is left over is stale by `audit.stale`'s market rule, so the startup warmer
# or the hourly cron finishes it.
MARKET_RECHECK_S = 20.0


@app.post("/api/account/market")
def api_market(body: dict = Body(...), user: str = Depends(_me)):
    """Choose the market every price is read in (D2, D5): TCGplayer dollars
    or Cardmarket euros. The stored findings that carry money (a land plan,
    a combo completion) are re-checked here, so the next deck page agrees
    with the setting rather than with the one before it."""
    conn = _conn(user)
    try:
        try:
            prices.choose(conn, str(body.get("market") or ""))
        except ValueError as e:
            raise HTTPException(400, str(e))
        until = time.monotonic() + MARKET_RECHECK_S
        got = A.refresh_stale(conn, lambda: time.monotonic() < until)
        left = len(A.stale_decks(conn))
    finally:
        conn.close()
    return _base(user) | {"rechecked": len(got), "left": left}


@app.get("/api/admin/usage")
def api_admin_usage(user: str = Depends(_me)):
    """Every member's model usage, in tokens (D5, D16). The one route that
    reads other people's files, and it reads `llm_usage` only."""
    if not auth.admin(user):
        raise HTTPException(403, "admins only")
    return {"members": usage.summary()}


def _provider(effort: str | None = None):
    """The configured chain, at `effort` when one is given -- a brew's effort
    is set per build, on the page (D12). None is every other route: the chat
    default, called exactly as before."""
    # ValueError too: a non-Anthropic provider with no model configured raises
    # it, and uncaught that was a 500 while `llm` still read true.
    try:
        if effort is None:
            return advisor.default_provider()
        return advisor.default_provider(effort=effort)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(503, str(e))


def _record_usage(user: str, route: str, provider, ok: bool) -> None:
    """Log what a streamed call spent (D16). Called from the SSE generator's
    `finally`, so the connection is opened HERE, on the streaming thread
    (guardrail 10). Never raises: a failed log line must not turn a delivered
    answer into an error."""
    rows = list(getattr(provider, "usage", None) or [])
    if not rows:
        return
    try:
        conn = db.connect(user)
        try:
            usage.record(conn, route, rows, ok=ok)
        finally:
            conn.close()
    except Exception as e:
        print(f"[usage] {user} {route}: not recorded: {e}", flush=True)


def _opener(user: str) -> Callable[[], sqlite3.Connection]:
    """How a streaming generator opens ITS OWN connection to this member's
    file (guardrail 10), handed to the engine rather than a connection.

    The corpus is attached READ-ONLY. The Brew turn is the first code path
    whose reads are chosen by a model; D10 makes every lookup tool read-only
    and its one write (the batch) member-side, and this makes the shared half
    of that structural, the way every GET already is.

    `db.connect` raises SystemExit for a file that vanished mid-session. On
    the streaming thread that would end the stream with no word, past the
    generator's `except Exception`; as a RuntimeError it arrives as `error`.
    """
    def connect() -> sqlite3.Connection:
        try:
            return db.connect(user, corpus_readonly=True)
        except SystemExit as e:
            raise RuntimeError(str(e)) from None
    return connect


def _pinned(chunks: Generator[str, None, None]):
    """Run a sync SSE generator start to finish on ONE thread of its own.

    `StreamingResponse` drives a sync generator through
    `iterate_in_threadpool`: one `anyio.to_thread.run_sync(next, ...)` PER
    CHUNK, each on whichever worker is idle. Measured 2026-10-08, four
    concurrent streams of six steps each: every stream ran on 2-4 different
    threads. A generator that opens a SQLite connection and uses it across
    its yields -- what guardrail 10's "connect inside it" asks of the Brew
    turn, whose read tools run between events -- then touches it from a
    thread that did not make it, and sqlite3 raises mid-turn. Quiet traffic
    hides it (the last idle worker is reused); one other request at the same
    moment is enough.

    So the generator is pinned: a dedicated thread runs it, and the event
    loop receives its chunks through a memory stream. Its `finally` blocks --
    the turn's connection closing, `_record_usage` -- run on that thread too.
    A client that goes away closes the receiving end; the next send fails,
    and the producer closes the generator, on its own thread, and stops.
    The buffer is unbounded so the model's stream never waits on a slow
    phone; a turn's events are small and bounded by the model's own output.

    Ask's turn holds its lookups' connection the same way and is pinned too
    (brew-merge K). `api_build` was, until Build retired (Stage B, 2026-11-05).
    """
    async def relay():
        send, receive = anyio.create_memory_object_stream(math.inf)
        token = anyio.lowlevel.current_token()

        def produce():
            try:
                for chunk in chunks:
                    try:
                        anyio.from_thread.run(send.send, chunk, token=token)
                    except Exception:          # the reader, or its loop, is gone
                        break
            finally:
                chunks.close()                 # its `finally` runs HERE
                try:
                    anyio.from_thread.run(send.aclose, token=token)
                except Exception:
                    pass

        threading.Thread(target=produce, name="sse-pinned", daemon=True).start()
        try:
            async for chunk in receive:
                yield chunk
        finally:
            receive.close()
    return relay()


@app.get("/api/meta")
def meta(user: str = Depends(_me)):
    conn = _conn(user)
    # `arena`: the nav shows Match log only once a member has added a log
    # (plans/game-memory.md D3, Chris): pod members who don't play Arena never
    # see it. Here, not in `_base`, which every API answer carries.
    return _base(user) | {
        "arena": conn.execute("SELECT 1 FROM arena_upload LIMIT 1").fetchone() is not None}


@app.get("/api/formats")
def api_formats(user: str = Depends(_me)):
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
def api_decks(user: str = Depends(_me)):
    conn = _conn(user)
    return _j(_base(user) | {"decks": _decks(conn)})


@app.get("/api/deck/{deck_id}")
def api_deck(deck_id: int, user: str = Depends(_me),
             run: str | None = Query(None), against: str | None = Query(None)):
    return _deck_bundle(_conn(user), user, deck_id, run, against)


@app.post("/api/deck/{deck_id}/audit")
def api_audit(deck_id: int, user: str = Depends(_me)):
    """The one write a read never triggers: re-run the audit, persist, and
    hand back the whole fresh bundle."""
    conn = _writable(user, deck_id)
    A.persist(conn, deck_id, A.audit(conn, deck_id))
    return _deck_bundle(_conn(user), user, deck_id)


@app.post("/api/deck/{deck_id}/rename")
def api_rename_deck(deck_id: int, user: str = Depends(_me),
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
def api_set_archetype(deck_id: int, user: str = Depends(_me),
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
def api_delete_deck(deck_id: int, user: str = Depends(_me)):
    """Remove a deck. The one destructive route, and it is deliberately not a
    POST: a DELETE cannot be reached by a stray form or a prefetch."""
    conn = _writable(user, deck_id)
    try:
        return _j(E.delete_deck(conn, deck_id))
    except E.EditError as e:
        raise HTTPException(400, str(e))


@app.get("/api/deck/{deck_id}/export")
def api_export_deck(deck_id: int, user: str = Depends(_me)):
    """The deck as pasteable text -- `text/plain`, not JSON.

    Whetstone measures a deck; it is not where the deck lives. The list has to
    be able to leave for Moxfield, Archidekt or Arena in the dialect those
    paste boxes read, and `E.format_decklist` writes the one `parse_decklist`
    reads back, so a deck can also make the round trip home unchanged.

    Text on the wire because a decklist IS text: wrapping 100 lines in JSON
    only for the browser to unwrap them buys nothing, and this way the URL
    itself is something a person can open, read and save.
    """
    conn = _conn(user)
    row = conn.execute("SELECT name FROM deck WHERE id=?", (deck_id,)).fetchone()
    if not row:
        raise HTTPException(404, f"no deck {deck_id} for this user")
    # ASCII-only slug: an HTTP header field is latin-1 at best, so a deck
    # named after "Lim-Dul the Necromancer" (with the u it is actually
    # printed with) would raise on the way out. The filename is a
    # convenience; the body is the payload.
    keep = "".join(c if c.isascii() and c.isalnum() else "-" for c in row["name"].lower())
    slug = "-".join(p for p in keep.split("-") if p) or "deck"
    # `inline`, not `attachment`: opening the URL should SHOW the list. The
    # filename is only there for the reader who then saves it.
    return Response(E.format_decklist(E.cards(conn, deck_id)),
                    media_type="text/plain; charset=utf-8",
                    headers={"content-disposition": f'inline; filename="{slug}.txt"'})


@app.get("/api/deck/{deck_id}/search")
def api_search(deck_id: int, user: str = Depends(_me), q: str = Query("")):
    conn = _conn(user)
    return _j({"results": E.search(conn, q, deck_id=deck_id)})


# A bound on one edit, not on a deck. 999 is past anything a real list holds
# (the largest legal entry is a basic land count, and 56 Forest is already
# absurd) and it keeps a fat-fingered or hand-crafted query from writing a
# quantity the audit then has to reason about.
MAX_QTY = 999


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
                 zone: str = Query("main"),
                 qty: int = Query(1, ge=1, le=MAX_QTY),
                 user: str = Depends(_me)):
    """Add `qty` copies to `zone`.

    Both parameters existed on `E.add_card` from the day it was written and
    neither was ever exposed. The cost was not theoretical: the browser could
    say `one copy, into main` and nothing else, so **a 4-of took four round
    trips and four full re-audits**, and the `commander` zone was unreachable
    -- remove a commander and no affordance in the app could put one back.
    """
    return _mutate(user, deck_id,
                   lambda c: E.add_card(c, deck_id, oracle_id,
                                        quantity=qty, zone=zone))


@app.post("/api/deck/{deck_id}/cards/remove")
def api_remove_card(deck_id: int, oracle_id: str = Query(...),
                    zone: str = Query("main"),
                    qty: int = Query(1, ge=1, le=MAX_QTY),
                    user: str = Depends(_me)):
    # The list shows every zone, so the client says which one it is removing
    # from -- defaulting to `main` once made the commander unremovable.
    return _mutate(user, deck_id,
                   lambda c: E.remove_card(c, deck_id, oracle_id, qty, zone))


@app.post("/api/deck/{deck_id}/cards/swap")
def api_swap_card(deck_id: int, out: str = Query(...), into: str = Query(...),
                  zone: str = Query("main"),
                  qty: int = Query(1, ge=1, le=MAX_QTY),
                  user: str = Depends(_me)):
    """Cut one card for another in a single mutation.

    One route because `_mutate` re-audits per call: as two, the audit in the
    middle measures a 100-card deck at 99 and reports every size-dependent band
    against it. `out` and `into` rather than `from`/`to` -- `from` is a Python
    keyword and FastAPI reads the parameter name.
    """
    return _mutate(user, deck_id,
                   lambda c: E.swap_card(c, deck_id, out, into,
                                         zone=zone, quantity=qty))


# ------------------------------------------------------------------------
# Plain `def`, not `async def`, for the routes that read a JSON body and then
# do synchronous SQLite or CPU work -- the two paste routes here, import, and
# both scan routes (S18). An `async def` route runs ON the event loop, so
# its work blocks every other request in the process: reproduced 2026-09-15,
# one garbage scan resolve made a 5ms `GET /api/meta` take 2.57s for everyone.
# FastAPI runs a plain `def` on its threadpool instead. Each opens its own
# connection inside the call, so no connection crosses a thread.

@app.post("/api/deck/{deck_id}/paste/preview")
def api_paste_preview(deck_id: int, body: dict = Body(...),
                      user: str = Depends(_me)):
    """What a pasted list would change about this deck. Writes nothing.

    A separate route from the apply, and not a flag on it, because the whole
    point is that the two are separated BY A HUMAN. There is no undo in this
    application; a mis-pasted list that replaced a deck outright would destroy
    it with nothing to restore from.
    """
    conn = _conn(user)
    if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
        raise HTTPException(404, f"no deck {deck_id} for this user")
    try:
        return _j(E.diff_text(conn, deck_id, body.get("decklist") or ""))
    except E.EditError as e:
        raise HTTPException(400, str(e))


@app.post("/api/deck/{deck_id}/paste")
def api_paste(deck_id: int, body: dict = Body(...),
              user: str = Depends(_me)):
    """Make this deck BE the pasted list, and say what that did.

    `import_text` only ever CREATES, so re-pasting an edited list made a SECOND
    deck -- this user already has two called "Aurelia" from the same root
    cause. Shaped like `/api/scan/land`: the bundle under `deck`, the report
    beside it, because the client swaps whole state and reads the report once.
    """
    text = body.get("decklist") or ""
    applied: dict = {}

    def go(conn):
        nonlocal applied
        applied = E.replace_from_text(conn, deck_id, text)

    bundle = _mutate(user, deck_id, go)
    return _j({"deck": bundle, "applied": applied})


@app.get("/api/deck/{deck_id}/upgrade")
def api_upgrade(deck_id: int, user: str = Depends(_me),
                budget: float | None = Query(None), bracket: int | None = Query(None)):
    conn = _conn(user)
    if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
        raise HTTPException(404, f"no deck {deck_id} for this user")
    # A ceiling is a Commander rule (S11). `?bracket=` on a Modern deck is
    # ignored rather than refused: the page hides the select for it, and a
    # stale query string should still get a plan, not an error.
    fmt = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0]
    if not FM.get(fmt).has_commander:
        bracket = None
    elif bracket is not None:
        # "1-2" is sent as 2 (S9). A ceiling of 1 hid EVERY combo, because no
        # combo's floor is below 2 (`combos.bracket_floor`); an old link or a
        # hand-typed query still gets the ceiling it meant.
        bracket = max(bracket, 2)
    plan = B.plan(conn, deck_id, budget=budget, max_bracket=bracket)
    # Cards that fit what the deck is DOING (`mechanics.suggest`), beside the
    # picks that fix what it LACKS. The budget is a ceiling on them and never
    # their order: Chris, choosing this, "budget is less a factor".
    blocks = F.upgrade_lists(plan)
    fits = F.fit_lists(ME.suggest(conn, deck_id, max_price=budget))
    _actionable(conn, deck_id, blocks + fits)
    return _j({"plan": plan, "blocks": blocks, "fits": fits,
               "budget": budget, "bracket": bracket})


def _actionable(conn, deck_id: int, lists: list[dict]) -> None:
    """Give every Upgrades row what the page needs to ACT on it, in place
    (plans/deck-panel.md B1-B3). Until 2026-10-16 the rows were text: a player
    read "Basking Broodscale" and typed it into the Cards tab by hand.

    - `oracle_id`, so the row opens the card and Add can add it. The theme
      suggestions arrive with one; the plan's picks carry only a name (`add`),
      so those resolve here, through the same index a pasted list uses.
    - `cut_oracle_id` beside a paired swap's `cut`, so Add starts with the
      engine's cut chosen.
    - `brew_cut` ({qty, at}) on a brew, for a card the build took out in a
      kept batch -- so the panel can say so instead of offering it back blind.
    """
    idx = None
    def resolve(name):
        nonlocal idx
        if idx is None:
            idx = N.index(conn)
        return N.resolve_in(idx, name)
    cuts = brew.kept_cuts(conn, deck_id)
    for b in lists:
        for c in b.get("cards") or []:
            if not c.get("oracle_id") and c.get("name"):
                oid = resolve(c["name"])
                if oid:
                    c["oracle_id"] = oid
            if c.get("cut") and not c.get("cut_oracle_id"):
                oid = resolve(c["cut"])
                if oid:
                    c["cut_oracle_id"] = oid
            if c.get("oracle_id") in cuts:
                c["brew_cut"] = cuts[c["oracle_id"]]


@app.get("/api/card/{oracle_id}")
def api_card(oracle_id: str, user: str = Depends(_me)):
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
    # "(no rules text)" was what the viewer said for every double-faced, split
    # and adventure card -- Journey to Eternity in deck 196 among them -- because
    # their text lives on `card_face` (first-look B1).
    from decksmith.cardtext import fill_faces
    card = fill_faces(conn, [dict(row)])[0]
    art = E.printings(conn, [oracle_id]).get(oracle_id)
    from decksmith.annotate import SEEN, active_version
    roles = sorted(pred for (pred,) in conn.execute(
        """SELECT predicate FROM card_predicate WHERE oracle_id=? AND version=?""",
        (oracle_id, active_version(conn))) if pred != SEEN)
    return _j({"c": card, "print": art, "roles": roles})


@app.post("/api/import")
def api_import(body: dict = Body(...), user: str = Depends(_me)):
    """Create a deck from a pasted list, audit it, and report -- including the
    lines that resolved to nothing, because a typo swallowed silently would
    surface later as a deck mysteriously one card short."""
    return _import_deck(user, (body.get("name") or "").strip(),
                        body.get("format") or "commander",
                        body.get("decklist") or "")


def _import_deck(user, name: str, fmt: str, text: str):
    """The whole import: create, name, audit, report.

    Factored out for the scanner (D2), which lands a new deck through this
    exact path -- so a misread card fails identically to a typo and the
    unresolved-lines reporting already covers it, with nothing new to write.
    """
    conn = _conn(user, readonly=False)
    try:
        result = E.import_text(conn, name or "New deck", fmt, text)
    except E.EditError as e:
        raise HTTPException(400, str(e))
    if not name:
        # A pasted list may carry its own name in an Arena `About` block --
        # the exporter on the deck page does not write one, but Arena and
        # Moxfield both do, and a list that says what it is called should
        # arrive called that.
        #
        # Otherwise: "Aurelia, Exemplar of Justice" names the deck "Aurelia",
        # which is how the pod already talks about it. Several builds of one
        # commander is the most common Commander case, so a taken short name
        # falls back to the FULL commander name -- more use to a player than
        # "Aurelia (2)" -- and only then does `unique_deck_name` number it.
        auto = E.parse_deck_name(text) or (
            result["commander"].split(",")[0] if result["commander"] else "")
        if auto:
            if conn.execute("SELECT 1 FROM deck WHERE name=? AND id!=?",
                            (auto, result["deck_id"])).fetchone():
                auto = result["commander"] or auto
            conn.execute(
                "UPDATE deck SET name=? WHERE id=?",
                (E.unique_deck_name(conn, auto, exclude_id=result["deck_id"]),
                 result["deck_id"]))
            conn.commit()
    A.persist(conn, result["deck_id"], A.audit(conn, result["deck_id"]))
    # A deck brought in from the MTGA log (or pasted, or scanned) may be one
    # its past matches were played with. Link them now rather than at the next
    # upload, so its record, games and notes are on it the moment it lands:
    # the notes are what Brew and Ask read (game-memory B5), and both need the
    # deck in Decks. 0.11 s for chris's 38 matches; nothing without a log.
    if AL.rematch(conn)["decks"]:
        GN.recount_member(user)
    dname = conn.execute("SELECT name FROM deck WHERE id=?",
                         (result["deck_id"],)).fetchone()[0]
    # What the audit that just ran actually found. Without it the one moment
    # a deck is created is the one moment this app says nothing about it.
    return _j(result | {"name": dname,
                        "findings": F.counts(conn, result["deck_id"])})


# ------------------------------------------------------------------ scanner

@app.post("/api/scan/resolve")
def api_scan_resolve(body: dict = Body(...), user: str = Depends(_me)):
    """One OCR'd title -> the cards it might be, and whether to trust the best.

    The hot path: the phone calls this several times a second while a card is
    being lined up, and **nothing but a string crosses the wire** -- no image,
    so no image library on the server and no widening of `advisor.Provider`.
    Its cost is measured where it is spent, in `scanner.resolve_name`; a plain
    `def` so that cost lands on the threadpool, not the event loop (S18).

    `accepted` is the server's answer, not the client's, and the client must
    not second-guess it. A focus gate in the browser once refused to OCR a
    perfectly legible card against a threshold invented from a measurement of
    something else; the engine decides, and the client does not pre-judge.
    """
    text = (body.get("text") or "").strip()
    conn = _conn(user)
    hits = SC.resolve_name(conn, text, top=SC.SCAN_PICK_MAX)
    return _j({"hits": [{"score": sc, "oracle_id": oid, "name": nm}
                        for sc, oid, nm in hits],
               "accepted": bool(hits) and hits[0][0] <= SC.SCAN_MAX_SCORE,
               "threshold": SC.SCAN_MAX_SCORE})


@app.post("/api/scan/land")
def api_scan_land(body: dict = Body(...), user: str = Depends(_me)):
    """Put a finished scan somewhere: a new deck, or the deck already open.

    Two entry points, one scanner (D2). The scanner component does not know
    which -- it accumulates names and the caller says where they go:

        {"names": [...], "commander": "..."}      -> a new deck
        {"names": [...], "deck_id": 196}          -> that deck

    The new-deck path builds a decklist and hands it to the SAME import the
    paste box uses, rather than a second write path that would drift from it.
    `*CMDR*` marks the commander because it works regardless of which section
    vocabulary a dialect uses.
    """
    names = [n for n in (body.get("names") or []) if isinstance(n, str) and n.strip()]
    if not names:
        raise HTTPException(400, "nothing scanned")
    cmdr = (body.get("commander") or "").strip()

    if body.get("deck_id") is None:
        lines = [f"1 {n}" + (" *CMDR*" if n == cmdr else "") for n in names]
        return _import_deck(user, (body.get("name") or "").strip(),
                            body.get("format") or "commander", "\n".join(lines))

    deck_id = int(body["deck_id"])
    conn = _writable(user, deck_id)
    # Resolved by NAME through the same helper the paste box uses, so an
    # unresolvable name comes back reported rather than silently dropped --
    # a misread card fails here exactly like a typo.
    entries = [(1, n, "commander" if n == cmdr else "main") for n in names]
    resolved, unresolved = E.resolve_entries(conn, entries)
    added = 0
    for qty, oid, zone, _cname in resolved:
        try:
            E.add_card(conn, deck_id, oid, qty, zone)
            added += qty
        except E.EditError as e:                 # a full command zone, say
            unresolved.append(str(e))
    A.persist(conn, deck_id, A.audit(conn, deck_id))
    return _j({"deck_id": deck_id, "cards": added, "unresolved": unresolved,
               "deck": _deck_bundle(_conn(user), user, deck_id)})


@app.post("/api/deck/{deck_id}/ask")
def api_ask(deck_id: int, body: dict = Body(...), user: str = Depends(_me)):
    """Stream advice about one deck as SSE, on the engine's tool loop
    (brew-merge M4): the contract's `delta`, `thinking`, `tool`, `handoff`,
    `stage: retry` and `error`, framed exactly as `advisor.ask_events` yields
    them, and `done`, which is this route's.

    Two connections on two threads, never one shared (guardrail 10):

    1. The deck's CONTEXT -- the measurements, the findings, the corpus
       around it, the cards the question names -- is read HERE, on the
       request thread, before the stream starts. This connection is the
       read-only `_conn` and is closed before the stream starts.
    2. The lookups the model asks for run on a connection the stream opens
       through `_opener`, on the one thread `_pinned` runs it on, and
       `ask_events` makes it `query_only`: Ask never writes (M4), and a
       handoff is only a check -- the brew is made when the person presses
       the button, by `POST /api/brew`.

    A truncated answer is SAID: it ends with an `error` after its text, the
    one contract slot for "something is wrong with what you are reading", so
    the drawer keeps the partial answer and puts a line under it.

    A plain `def`, like the five S18 converted (2026-09-15): as `async def`
    its reads before the stream ran on the event loop and stalled every other
    request while they did. The body arrives through `Body`.
    """
    if not advisor.available():
        raise HTTPException(503, "no LLM provider is configured")
    conn = _conn(user)                         # read-only; advice never writes
    try:
        if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
            raise HTTPException(404, f"no deck {deck_id} for this user")
        provider = _provider()
        try:
            stream = advisor.ask_events(conn, deck_id, body.get("question"),
                                        body.get("history"), provider=provider,
                                        connect=_opener(user))
        except ValueError as e:
            raise HTTPException(400, str(e))
    finally:
        conn.close()

    def sse():
        ok = False
        try:
            for ev in stream:
                # `done` belongs to the route, sent once and last. Reasoning
                # arrives as `thinking`, never `delta`: the drawer appends
                # deltas into the reply it renders.
                if ev.get("done"):
                    continue
                yield f"data: {json.dumps(_j(ev))}\n\n"
            ok = True
            yield 'data: {"done": true}\n\n'
        except Exception as e:                 # surfaced in the drawer, not a 500
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        finally:
            _record_usage(user, "ask", provider, ok)
    # Pinned for the same reason as the Brew turn (`_pinned`): the lookups'
    # connection lives across the model's whole stream.
    return StreamingResponse(_pinned(sse()), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


# -------------------------------------------------------------------- brew
#
# plans/brew.md: building a deck WITH the model (D3) -- Commander and 60-card
# since plans/brew-merge.md (M1). Every route is a thin adapter over
# `decksmith/brew.py`, whose docstring lists them, and the shapes are the
# `Brew*` types in types.ts. Plain `def` throughout for the reason above the
# paste routes (S18): an `async def` route runs ON the event loop, and every
# one of these reads SQLite. Three older streaming routes are still `async
# def`; that is a queued sweep item, and this does not add a fourth.

_BREW_STATUSES = ("draft", "done")
# The command zone joined with brew-merge E1: a Commander brew pencils its
# commander like any card, so it is struck, reopened and applied like one.
_BREW_ZONES = ("main", "side", "commander")


def _brew_gate() -> None:
    """Graceful absence (plans/brew.md, Defaults): with no provider Brew has
    no nav entry (`llm: false` in `_base()`), and each route says why rather
    than half-working -- a brew without the model is the deck page with
    extra steps, and a button that silently fails reads as broken."""
    if not advisor.available():
        raise HTTPException(503, "no LLM provider is configured")


def _a_deck(conn, deck_id: int) -> None:
    if not conn.execute("SELECT 1 FROM deck WHERE id=?", (deck_id,)).fetchone():
        raise HTTPException(404, f"no deck {deck_id} for this user")


def _a_brew(conn, deck_id: int) -> sqlite3.Row:
    """The brew row, or 404. One answer for "not a brew" and "not yours":
    deck ids are per member file, so another member's id names nothing in
    this one -- the same tenancy-by-construction as every deck route."""
    row = conn.execute("SELECT deck_id, effort FROM brew WHERE deck_id=?",
                       (deck_id,)).fetchone()
    if not row:
        raise HTTPException(404, f"no brew {deck_id} for this user")
    return row


def _a_batch(conn, deck_id: int, body: dict) -> int:
    """`body["batch_id"]`, checked to be one of THIS brew's batches. A batch
    id is per file like a deck id, but a batch of another brew in the same
    file is still the wrong batch, so it is a 404 here rather than whatever
    the engine makes of it."""
    bid = body.get("batch_id")
    if isinstance(bid, bool) or not isinstance(bid, int):
        raise HTTPException(400, "batch_id is a batch's number")
    if not conn.execute("SELECT 1 FROM brew_batch WHERE id=? AND deck_id=?",
                        (bid, deck_id)).fetchone():
        raise HTTPException(404, f"no batch {bid} in brew {deck_id}")
    return bid


def _bo(v) -> int:
    # `True == 1` in Python, so a JSON `true` would otherwise read as Bo1.
    if isinstance(v, bool) or v not in (1, 3):
        raise HTTPException(400, "bo is 1 or 3: best of one, or best of three")
    return v


def _effort(v) -> str:
    if not isinstance(v, str) or v not in brew.EFFORTS:
        raise HTTPException(400, f"effort is one of {', '.join(brew.EFFORTS)}")
    return v


def _brew_settings(body: dict, create: bool = False) -> dict:
    """The brew-merge settings a create or patch carries, their SHAPE checked
    (types.ts `BrewStart`, `BrewPatch`): `budget` dollars or null, `bracket`
    1-5 or null, `prefer_owned` a boolean; on create also `commander` (a
    card's name) and `from_ask`. Only what was sent is passed on -- null
    included, which clears a budget or target -- so the engine's defaults
    stay the engine's. What the values MEAN (a commander that can lead, a
    bracket on a format that has none) is `brew`'s ValueError."""
    out: dict = {}
    if "budget" in body:
        v = body["budget"]
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))
                              or not v > 0):
            raise HTTPException(400, "budget is a number of dollars, more than 0")
        if v is not None or not create:
            out["budget"] = v
    if "bracket" in body:
        v = body["bracket"]
        if v is not None and (isinstance(v, bool) or not isinstance(v, int)
                              or not 1 <= v <= 5):
            raise HTTPException(400, "bracket is 1 to 5")
        if v is not None or not create:
            out["bracket"] = v
    if body.get("prefer_owned") is not None:
        if not isinstance(body["prefer_owned"], bool):
            raise HTTPException(400, "prefer_owned is true or false")
        out["prefer_owned"] = body["prefer_owned"]
    if not create:
        return out
    if body.get("commander") is not None:
        v = body["commander"]
        if not isinstance(v, str) or not v.strip():
            raise HTTPException(400, "commander is a card's name")
        out["commander"] = v.strip()
    if body.get("from_ask") is not None:
        v = body["from_ask"]
        if (not isinstance(v, dict) or not isinstance(v.get("transcript"), list)
                or not isinstance(v.get("handoff"), dict)):
            raise HTTPException(400, "from_ask is {transcript, handoff}, from Ask")
        out["from_ask"] = v
    return out


def _reaudit(conn, deck_id: int) -> None:
    """What `_mutate` does after an edit, for the Brew writes that change the
    deck's cards or how it is judged: the deck page reads PERSISTED findings,
    so without this its "full audit" link opens the deck as it was.

    Synchronous, and cheap once the caches are warm. "A strike takes ~2.5s"
    (P5's figure) was this audit on COLD caches: re-measured 2026-10-08 on a
    copy of the live data, warm 13ms for brew 216 (Historic), 68ms for
    Modern deck 194, 108ms for Standard 211; cold, 93ms, 2,599ms and
    1,316ms. The strike route end to end is ~28ms warm. Caches went cold
    between requests because `db.corpus_epoch` moved whenever SQLite
    recreated an empty WAL (4b, fixed there), so deferring the persisted
    audit would have hidden that bug rather than removed the cost, and left
    the deck page reading findings about a deck that no longer exists."""
    A.persist(conn, deck_id, A.audit(conn, deck_id))


def _brew_state(conn, user: str, deck_id: int) -> dict:
    """BrewState: `_base()` plus the engine's state. Every Brew mutation
    answers with it, so the page swaps whole state rather than patching."""
    return _j(_base(user) | brew.state(conn, deck_id))


@app.get("/api/brew")
def api_brews(user: str = Depends(_me)):
    """Every brew this member has, newest first (BrewSummary)."""
    _brew_gate()
    return _j({"brews": brew.listing(_conn(user))})


@app.get("/api/brew/openers")
def api_brew_openers(user: str = Depends(_me)):
    """The start page's three suggestions (brew-merge M5), moved from
    Build's `/api/build/openers` (retired with Build in Stage B): a
    Commander starter first, then the archetypes the real field registers
    most (`brew.openers`). Declared before `/api/brew/{deck_id}`, which
    would otherwise read "openers" as a deck id and answer 422."""
    _brew_gate()
    return _j({"openers": brew.openers(_conn(user))})


@app.post("/api/brew")
def api_brew_create(body: dict = Body(...), user: str = Depends(_me)):
    """Start a brew from a seed (D6) and answer with its deck id.

    Commander and Brawl are built here too since brew-merge M1 (the refusal
    that sent them to the Build page is gone). Refused before anything is
    written: an unknown format, a seed that is not one of the five kinds, and
    a setting the page could not have sent -- `bo`, `effort`, `commander`
    (a card's name), `budget` (dollars), `bracket` (1-5), `prefer_owned`,
    `from_ask` ({transcript, handoff}, Ask's handoff, M4). A valid `bo` on a
    Commander format is dropped, not refused (api.ts `BrewStart`): there is
    nothing to choose there. An absent `bo` or `effort` is NOT filled in
    here: the defaults are `brew.create`'s, by frame (M10), and effort's is
    the server-side one DECKSMITH_BREW_EFFORT changes (D12), so a default
    written into this route would quietly override it. With `from_ask` and a
    deck that already has an open brew, the engine answers THAT brew's id.
    """
    _brew_gate()
    fmt = str(body.get("format") or "").strip().lower()
    if not fmt:
        raise HTTPException(400, "say which format to brew in")
    rules = FM.FORMATS.get(fmt)
    if rules is None:
        raise HTTPException(400, f"unknown format {body.get('format')!r}")
    opts = {}
    if body.get("bo") is not None:
        bo = _bo(body["bo"])
        if not rules.has_commander:
            opts["bo"] = bo
    if body.get("effort") is not None:
        opts["effort"] = _effort(body["effort"])
    opts |= _brew_settings(body, create=True)
    # The seed's SHAPE is checked here (D6's kinds); what is in it -- a card
    # that resolves, a list seed's deck in this member's file (D23), a
    # commander that can lead -- is `brew.create`'s, whose ValueError is the
    # 400 below.
    seed = body.get("seed")
    if not isinstance(seed, dict) or seed.get("kind") not in brew.SEED_KINDS:
        raise HTTPException(400, "a brew starts from a card, an idea, "
                                 "a list, an archetype or a commander")
    name = body.get("name")
    if name is not None and not isinstance(name, str):
        raise HTTPException(400, "a name is text")
    conn = _conn(user, readonly=False)
    try:
        deck_id = brew.create(conn, seed, fmt, name=(name or "").strip() or None,
                              **opts)
    except (ValueError, E.EditError) as e:
        raise HTTPException(400, str(e))
    return {"deck_id": deck_id}


@app.post("/api/brew/read")
def api_brew_read(body: dict = Body(...), user: str = Depends(_me)):
    """What a box's text would read as, BEFORE it is sent (BrewListRead): the
    decklists in it and the runs that looked like one but did not read
    (plans/brew-import.md D45). Writes nothing; costs no AI call. The start
    box and the message box both ask it, so a player sees "60 main, 15
    sideboard" -- or the names that did not read -- before pressing Start.
    The parse is the server's, the same one the turn uses: there is no second
    parser in the page to disagree with it.

    `reads` (brew-merge M6) is what the WORDS ask for -- the format, a
    commander, Bo1/Bo3, a $ budget -- for the "Reads as Commander · Meren of
    Clan Nel Toth · $100" line (`brew.read_intent`). Still no AI call, still
    no write: the start page asks it as the player types (~400ms debounce)."""
    _brew_gate()
    text = body.get("text")
    if not isinstance(text, str):
        raise HTTPException(400, "text is the box's text")
    fmt = str(body.get("format") or "").strip().lower() or None
    if fmt and fmt not in FM.FORMATS:
        raise HTTPException(400, f"unknown format {body.get('format')!r}")
    conn = _conn(user)
    found = E.find_lists(conn, text[:40_000], fmt)
    return _j({"lists": [{"name": l["name"] or None, "main": l["main"], "side": l["side"],
                          "unresolved": l["unresolved"]} for l in found["lists"]],
               "near": found["near"],
               "reads": brew.read_intent(conn, text[:4_000])})


@app.get("/api/brew/{deck_id}")
def api_brew(deck_id: int, user: str = Depends(_me)):
    _brew_gate()
    conn = _conn(user)
    _a_brew(conn, deck_id)
    return _brew_state(conn, user, deck_id)


@app.patch("/api/brew/{deck_id}")
def api_brew_update(deck_id: int, body: dict = Body(...),
                    user: str = Depends(_me)):
    """The settings a brew keeps (bo, effort, status; budget, bracket and
    prefer_owned since brew-merge E1) and its thesis.

    The thesis is editable at any time, and any field of it, `job.mine`
    included (D5, D14) -- so it is passed through whole and partial, never
    reshaped here. Marking a brew done re-audits: the draft-aware audit holds
    size and land findings back only while it is a draft (plans/brew.md,
    Defaults), so "done" is exactly when they start to count. `bo` on a
    Commander brew is the engine's 400: one game, no sideboard.
    """
    _brew_gate()
    fields: dict = {}
    if "bo" in body:
        fields["bo"] = _bo(body["bo"])
    if "effort" in body:
        fields["effort"] = _effort(body["effort"])
    fields |= _brew_settings(body)
    if "status" in body:
        if body["status"] not in _BREW_STATUSES:
            raise HTTPException(400, "status is draft or done")
        fields["status"] = body["status"]
    if "thesis" in body:
        if not isinstance(body["thesis"], dict):
            raise HTTPException(400, "thesis is an object of the fields to change")
        fields["thesis"] = body["thesis"]
    # 4d: Bo1 has no sideboarding (and keeps at most a 7-card wishboard, D53),
    # but switching never clears the sideboard by itself --
    # the page asks "clear the 15?" and sends this only on a yes.
    if body.get("clear_side") is not None:
        if not isinstance(body["clear_side"], bool):
            raise HTTPException(400, "clear_side is true or false")
        fields["clear_side"] = body["clear_side"]
    conn = _conn(user, readonly=False)
    _a_brew(conn, deck_id)
    if fields:
        try:
            moved = brew.update(conn, deck_id, **fields)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if "status" in fields or moved:
            _reaudit(conn, deck_id)
    return _brew_state(conn, user, deck_id)


@app.post("/api/brew/{deck_id}/turn")
def api_brew_turn(deck_id: int, body: dict = Body(...),
                  user: str = Depends(_me)):
    """One turn of the conversation, as SSE.

    Two connections on two threads, never one shared (guardrail 10):

    1. `brew.turn_setup` runs HERE, on the request thread, on a writable
       connection: it reads everything the turn needs and marks the
       pencilled batches kept, because sending a message is what keeps them
       (D11). Committed and closed before the stream starts, so the
       generator's own connection sees the kept batches and no lock is left
       held across threads.
    2. `brew.turn_events` opens its OWN connection through `connect`, on the
       one thread `_pinned` runs it on, because its read tools run as the
       model asks and its batch is written at the end of the turn.

    The provider is built BEFORE the setup, so a 503 leaves the pencilled
    batches pencilled, and at the brew's own effort (D12). Events are framed
    exactly as `turn_events` yields them -- the new `tool`, `batch`, `thesis`
    and `risk`, and `{"stage": "retry"}` when the chain falls through (D10)
    -- and `done` is this route's, as on every streaming route.

    `{"fill": true}` with no `message` is Build the rest (M2, brew-merge
    E2): the engine works out the empty slots itself, saves the member's
    line as "Build the rest", and streams `{"stage": "filling", "slots": N}`
    first. One shape per turn: words OR a fill, never both, so a page that
    sent both is a bug that shows rather than one half silently dropped.
    """
    _brew_gate()
    fill = body.get("fill", False)
    if not isinstance(fill, bool):
        raise HTTPException(400, "fill is true or false")
    message = body.get("message")
    if fill and message not in (None, ""):
        raise HTTPException(400, "Build the rest takes no message")
    if not fill and (not isinstance(message, str) or not message.strip()):
        raise HTTPException(400, "say something to start the turn")
    conn = _conn(user, readonly=False)
    try:
        row = _a_brew(conn, deck_id)
        provider = _provider(effort=row["effort"])
        try:
            plan = (brew.turn_setup(conn, deck_id, "", fill=True) if fill
                    else brew.turn_setup(conn, deck_id, message.strip()))
        except ValueError as e:
            raise HTTPException(400, str(e))
        conn.commit()
    finally:
        conn.close()
    connect = _opener(user)

    def sse():
        ok = False
        try:
            for ev in brew.turn_events(plan, provider, connect=connect):
                # `done` belongs to the route, sent once and last, whether or
                # not the engine also says it.
                if ev.get("done"):
                    continue
                yield f"data: {json.dumps(_j(ev))}\n\n"
            ok = True
            yield 'data: {"done": true}\n\n'
        except Exception as e:                 # surfaced in the page, not a 500
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        finally:
            _record_usage(user, "brew", provider, ok)
    return StreamingResponse(_pinned(sse()), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


@app.post("/api/brew/{deck_id}/strike")
def api_brew_strike(deck_id: int, body: dict = Body(...),
                    user: str = Depends(_me)):
    """Strike one pencilled card, or strike it again to undo (D11). Striking
    an add takes the card out of the deck and striking a remove puts it back,
    so the deck's cards change and it is re-audited, as `_mutate` does --
    ~28ms end to end with warm caches (2026-10-08; see `_reaudit`)."""
    _brew_gate()
    oracle_id, zone = body.get("oracle_id"), body.get("zone")
    if not isinstance(oracle_id, str) or not oracle_id:
        raise HTTPException(400, "oracle_id names the card to strike")
    if zone not in _BREW_ZONES:
        raise HTTPException(400, "zone is main, side or commander")
    conn = _conn(user, readonly=False)
    _a_brew(conn, deck_id)
    batch_id = _a_batch(conn, deck_id, body)
    try:
        brew.strike(conn, deck_id, batch_id, oracle_id, zone)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _reaudit(conn, deck_id)
    return _brew_state(conn, user, deck_id)


@app.post("/api/brew/{deck_id}/reopen")
def api_brew_reopen(deck_id: int, body: dict = Body(...),
                    user: str = Depends(_me)):
    """Put a kept batch back under the pencil (D5: nothing committed is
    locked). No card moves, so no re-audit; the next turn is told which
    batch is open."""
    _brew_gate()
    conn = _conn(user, readonly=False)
    _a_brew(conn, deck_id)
    batch_id = _a_batch(conn, deck_id, body)
    try:
        brew.reopen(conn, deck_id, batch_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _brew_state(conn, user, deck_id)


@app.post("/api/brew/{deck_id}/keep")
def api_brew_keep(deck_id: int, body: dict | None = Body(None),
                  user: str = Depends(_me)):
    """Keep all (M11): keep what is pencilled without sending a message --
    every open batch, or only `batch_id`, checked to be this brew's as strike
    and reopen check it. A kept batch is a no-op. No card moves, so no
    re-audit, as reopen; the engine answers with the state itself."""
    _brew_gate()
    conn = _conn(user, readonly=False)
    _a_brew(conn, deck_id)
    batch_id = _a_batch(conn, deck_id, body) if (body or {}).get("batch_id") is not None \
        else None
    try:
        return _j(_base(user) | brew.keep(conn, deck_id, batch_id))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/brew/{deck_id}/apply")
def api_brew_apply_preview(deck_id: int, user: str = Depends(_me)):
    """What Apply would do, changing nothing (BrewApply): the original's
    list against the brew's, the copies still pencilled, and a conflict if
    the original moved since the brew last matched it (brew-apply D41). The
    page asks before it writes over somebody's main deck, so it reads this
    first. A brew with no original is a 400: there is nothing to apply to."""
    _brew_gate()
    conn = _conn(user)
    _a_brew(conn, deck_id)
    try:
        return _j(brew.preview(conn, deck_id))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/brew/{deck_id}/apply")
def api_brew_apply(deck_id: int, body: dict | None = Body(None),
                   user: str = Depends(_me)):
    """Apply the brew to the deck it came from (D38): BrewState plus `apply`,
    the BrewApply of what happened. A conflict without `force` writes
    nothing and answers `applied: false` with the conflict, for the page to
    show with "Overwrite anyway" -- the original moved between the preview
    and the press, or the page skipped the preview. The original is audited
    by the engine, as "Update from list" is; the brew's own cards do not
    move, so it is not."""
    _brew_gate()
    force = (body or {}).get("force", False)
    if not isinstance(force, bool):
        raise HTTPException(400, "force is true or false")
    conn = _conn(user, readonly=False)
    _a_brew(conn, deck_id)
    try:
        done = brew.apply(conn, deck_id, force=force)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return _j(_brew_state(conn, user, deck_id) | {"apply": done})


# --------------------------------------------------------------- MTGA log
#
# plans/brew-import.md D50, D51, D56-D59. The member's Player.log comes in on
# the Brew page, is read here and dropped: only derived facts are kept, in
# their own file. NOT behind the provider gate -- reading a log costs no model
# call, and the deck page's "on MTGA" line has to work with the AI off.
# Shapes: the MTGA section of webapp/src/lib/types.ts.

@app.post("/api/mtga/log")
def api_mtga_log(body: dict = Body(...), user: str = Depends(_me)):
    """MtgaLogBody -> MtgaUpload. The page reads each file's TEXT and posts it
    as JSON: multipart would need `python-multipart`, a new dependency. The
    text is never written, logged or answered back (D50); an error names the
    file, never its contents."""
    files = body.get("files")
    if not isinstance(files, list) or not files:
        raise HTTPException(400, "Choose Player.log (and Player-prev.log) to add.")
    if len(files) > AL.MAX_UPLOAD_FILES:
        raise HTTPException(413, f"That's {len(files)} files at once. Add up to "
                                 f"{AL.MAX_UPLOAD_FILES} logs at a time.")
    pairs = []
    for f in files:
        if not (isinstance(f, dict) and isinstance(f.get("text"), str)
                and isinstance(f.get("name", ""), str)):
            raise HTTPException(400, "Each log has to be sent as text: choose the .log "
                                     "files themselves.")
        pairs.append((f.get("name") or "Player.log", f["text"]))
    if sum(len(t) for _, t in pairs) > AL.MAX_UPLOAD_CHARS:
        raise HTTPException(413, "That's more than 60 MB of logs at once. Add Player.log "
                                 "and Player-prev.log on their own, or older logs a few "
                                 "at a time.")
    out = AL.upload(_conn(user), pairs)
    # New games move every note's count (D35), and so does a match the upload
    # re-linked to a deck brought in since (B5: `refile`). Re-run them now,
    # queries only: 0.09 s for chris's 4 notes, and nothing when there are none.
    GN.recount_member(user)
    return _j(out)


@app.get("/api/mtga")
def api_mtga(user: str = Depends(_me)):
    """MtgaStatus: the line under "Add your MTGA log"."""
    return _j(AL.status(_conn(user)))


# The Match log (plans/game-memory.md B2): your games, and one game turn by
# turn. Reads only; the record is written by an upload (B1).

@app.get("/api/arena/stats")
def api_arena_stats(user: str = Depends(_me)):
    """ArenaStats: "How you're playing", per deck and for all decks (B2b)."""
    return _j(AG.stats(_conn(user)))


@app.get("/api/arena/games")
def api_arena_games(deck: int | None = None, user: str = Depends(_me)):
    """ArenaGames, newest first; `?deck=` keeps one deck's games."""
    return _j(AG.games(_conn(user), deck_id=deck))


@app.get("/api/arena/game/{match_id}/{n}")
def api_arena_game(match_id: str, n: int, user: str = Depends(_me)):
    """ArenaGame: one game, turn by turn, with its kept review (B3, D13) and
    `llm`, which says whether a Review button can work: this payload has no
    `_base`, and the Match log reads nothing else when a game opens."""
    conn = _conn(user)
    g = AG.game(conn, match_id, n)
    if g is None:
        raise HTTPException(404, GR.NO_RECORD)
    return _j(g | {"review": GR.kept(conn, match_id, n), "llm": advisor.available()})


@app.post("/api/arena/game/{match_id}/{n}/review")
def api_arena_review(match_id: str, n: int, user: str = Depends(_me)):
    """Review one recorded game (plans/game-memory.md B3), streamed as SSE:
    the contract's `delta`, `thinking`, `tool`, `stage: retry` and `error`,
    framed as `gamereview.review_events` yields them, and `done`, which is
    this route's.

    Ask's two connections on two threads (guardrail 10): the game, its 60 and
    its card text are read HERE on the read-only `_conn`, closed before the
    stream starts; the model's lookups run on a connection the stream opens
    through `_opener` on the one thread `_pinned` runs it on, `query_only`
    for the turn. The review is KEPT (D13) only once the stream has ended
    cleanly, on a writable connection opened on that same streaming thread:
    a review cut off at the length limit ends in `error` and nothing is kept,
    and "review again" replaces what was. Metered as route `review` (D24), at
    its own effort, `DECKSMITH_REVIEW_EFFORT` (D15), high unless turned down.
    """
    if not advisor.available():
        raise HTTPException(503, "no LLM provider is configured")
    provider = _provider(os.environ.get("DECKSMITH_REVIEW_EFFORT", "high"))
    conn = _conn(user)
    try:
        try:
            stream = GR.review_events(conn, match_id, n, provider, connect=_opener(user))
        except LookupError as e:
            raise HTTPException(404, str(e))
    finally:
        conn.close()

    def sse():
        ok = False
        said: list[str] = []
        failed = False
        try:
            for ev in stream:
                if ev.get("done"):
                    continue
                if ev.get("stage") == "retry":
                    said.clear()               # the page throws away what it showed
                if ev.get("delta"):
                    said.append(ev["delta"])
                if ev.get("error"):
                    failed = True
                yield f"data: {json.dumps(_j(ev))}\n\n"
            ok = True
            text = "".join(said).strip()
            if not failed and text:
                rows = list(getattr(provider, "usage", None) or [])
                model = rows[-1].get("model") if rows else None
                w = db.connect(user)
                try:
                    GR.keep(w, match_id, n, text, model)
                finally:
                    w.close()
            yield 'data: {"done": true}\n\n'
        except Exception as e:                 # surfaced on the page, not a 500
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
        finally:
            _record_usage(user, "review", provider, ok)
    return StreamingResponse(_pinned(sse()), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


# Notes (plans/game-memory.md B4, D30-D36): claims from a kept review that the
# engine counts. The writer (Sonnet) and the checker (Opus) are each their own
# metered route; the counting is queries only.

def _note_provider(model_var: str, model: str, effort_var: str, effort: str):
    try:
        return advisor.default_provider(effort=os.environ.get(effort_var, effort),
                                        model=os.environ.get(model_var, model))
    except (RuntimeError, ValueError) as e:
        raise HTTPException(503, str(e))


def _note_models():
    return (os.environ.get("DECKSMITH_NOTE_WRITER_MODEL", GN.WRITER_MODEL),
            os.environ.get("DECKSMITH_NOTE_CHECKER_MODEL", GN.REVIEWER_MODEL))


def _notes(conn, deck: str | None) -> dict:
    """ArenaNotes, with `llm`: notes are counted by the engine and show with
    the AI off, but nothing that makes or checks one is drawn then."""
    return _j(GN.notes(conn, deck) | {"llm": advisor.available()})


@app.get("/api/arena/notes")
def api_arena_notes(deck: str | None = None, user: str = Depends(_me)):
    """ArenaNotes: every note, or one deck's (`arenagame.group_key`)."""
    return _notes(_conn(user), deck)


@app.post("/api/arena/game/{match_id}/{n}/notes")
def api_arena_make_notes(match_id: str, n: int, user: str = Depends(_me)):
    """ArenaNotesMade: notes from this game's kept review (D31), each counted,
    then checked (D33). Plain `def`, not a stream: two short calls, and the
    page shows a line while it waits. A second press of the same review calls
    no model. Metered as `note-write` and `note-check`."""
    if not advisor.available():
        raise HTTPException(503, "no LLM provider is configured")
    wm, cm = _note_models()
    writer = _note_provider("DECKSMITH_NOTE_WRITER_MODEL", GN.WRITER_MODEL,
                            "DECKSMITH_NOTE_WRITER_EFFORT", "medium")
    checker = _note_provider("DECKSMITH_NOTE_CHECKER_MODEL", GN.REVIEWER_MODEL,
                             "DECKSMITH_NOTE_CHECKER_EFFORT", "high")
    conn = _conn(user)
    q = GN.open_query(_conn(user))
    ok = False
    try:
        try:
            made = GN.make(conn, q, match_id, n, writer, checker,
                           writer_model=wm, checker_model=cm)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except Exception as e:
            raise HTTPException(502, f"The AI couldn't make notes: {e}")
        ok = True
        deck = (AG.game(conn, match_id, n) or {}).get("group")
        return _notes(conn, deck) | _j(made)
    finally:
        q.close()
        conn.close()
        _record_usage(user, "note-write", writer, ok)
        _record_usage(user, "note-check", checker, ok)


@app.post("/api/arena/note/{note_id}/check")
def api_arena_check_note(note_id: int, user: str = Depends(_me)):
    """Ask the checker again about a note left "proposed" (its first check failed)."""
    if not advisor.available():
        raise HTTPException(503, "no LLM provider is configured")
    _, cm = _note_models()
    checker = _note_provider("DECKSMITH_NOTE_CHECKER_MODEL", GN.REVIEWER_MODEL,
                             "DECKSMITH_NOTE_CHECKER_EFFORT", "high")
    conn = _conn(user)
    q = GN.open_query(_conn(user))
    ok = False
    try:
        try:
            GN.check_note(conn, q, note_id, checker, cm)
        except LookupError as e:
            raise HTTPException(404, str(e))
        except Exception as e:
            raise HTTPException(502, f"The checker didn't answer: {e}")
        ok = True
        deck = conn.execute("SELECT deck FROM arena_note WHERE id=?", (note_id,)).fetchone()[0]
        return _notes(conn, deck)
    finally:
        q.close()
        conn.close()
        _record_usage(user, "note-check", checker, ok)


@app.post("/api/arena/note/{note_id}/dismiss")
def api_arena_dismiss_note(note_id: int, user: str = Depends(_me)):
    """Chris has the last word on any note (D35): dismissed is kept, not deleted."""
    conn = _conn(user)
    if not GN.dismiss(conn, note_id):
        raise HTTPException(404, f"no note {note_id}")
    deck = conn.execute("SELECT deck FROM arena_note WHERE id=?", (note_id,)).fetchone()[0]
    return _notes(conn, deck)


@app.post("/api/mtga/opponent/{field_id}")
def api_mtga_name(field_id: int, body: dict = Body(...), user: str = Depends(_me)):
    """MtgaNameBody -> MtgaNamed: an unplaced opponent named once (D56), and
    which build of that name it was (plans/opponents.md O3): `build` is "new"
    or a build's id, `label` names a new build."""
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise HTTPException(400, "Say what deck it was.")
    build, label = body.get("build"), body.get("label")
    if build is not None and build != "new" and not isinstance(build, int):
        raise HTTPException(400, "A build is \"new\" or one of the name's builds.")
    if label is not None and not isinstance(label, str):
        raise HTTPException(400, "A build's name has to be text.")
    try:
        return _j(AL.named(_conn(user), field_id, name, build=build, label=label))
    except KeyError:
        raise HTTPException(404, f"no opponent {field_id} from your MTGA log")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/mtga/opponents")
def api_mtga_opponents(format: str | None = Query(None), user: str = Depends(_me)):
    """MtgaOpponents (plans/opponents.md D1, D2): every deck faced on MTGA with
    its builds and record -- the Match log's Opponents section, the dialog's
    Opponents tab and the naming step's list of names. A read; no AI."""
    return _j(AL.opponents(_conn(user), format.strip().lower() if format else None))


@app.post("/api/mtga/opponent/{field_id}/drop")
def api_mtga_drop(field_id: int, user: str = Depends(_me)):
    """"Don't know" (UI revamp U6): this opponent is never asked about again,
    and its match stays in the record."""
    try:
        return _j(FD.drop(_conn(user), field_id))
    except LookupError:
        raise HTTPException(404, f"no opponent {field_id} from your MTGA log")
    except ValueError as e:
        raise HTTPException(400, str(e))


# ------------------------------------------------- your field, tidied (U6)
#
# Thin: `decksmith/field.py` holds the rules. Called from the MTGA dialog's
# Your field tab, and from a Brew turn's proposal when the member presses it
# -- the press is the yes; Brew never calls these itself.

@app.get("/api/field")
def api_field(format: str | None = Query(None), user: str = Depends(_me)):
    """{entries: FieldEntry[], archetypes: string[]}: the member's pasted and
    named decks, and -- for a format -- the archetype names the field knows,
    which the MTGA dialog's name box offers beside the member's own (U6). The
    box suggests; it never corrects what is typed."""
    conn = _conn(user)
    known = ([r["archetype"] for r in AR.breakdown(conn, format, 40)
              if r["archetype"] and r.get("kind") != "unmatched"] if format else [])
    return _j({"entries": FD.entries(conn, format), "archetypes": known})


@app.get("/api/field/{fmt}/record")
def api_field_record(fmt: str, user: str = Depends(_me)):
    """FieldRecord (brew-merge M7): the decks this member faced on MTGA in
    `fmt` and their result against each, for Sideboard's "Your field". The
    member's own file only, on a read-only connection; no AI. A format with
    no matches is an empty record, not a 404: the page shows the upload."""
    return _j(AL.field_record(_conn(user), fmt.strip().lower()))


def _field_call(fn, *args):
    try:
        return _j(fn(*args))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/field/{field_id}/rename")
def api_field_rename(field_id: int, body: dict = Body(...), user: str = Depends(_me)):
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise HTTPException(400, "Give the deck a name.")
    return _field_call(FD.rename, _conn(user), field_id, name)


@app.post("/api/field/{field_id}/merge")
def api_field_merge(field_id: int, body: dict = Body(...), user: str = Depends(_me)):
    other = body.get("other")
    if not isinstance(other, int):
        raise HTTPException(400, "Say which deck to merge it with.")
    name = body.get("name")
    if name is not None and not isinstance(name, str):
        raise HTTPException(400, "The name has to be text.")
    return _field_call(FD.merge, _conn(user), field_id, other, name)


@app.post("/api/field/{field_id}/forget")
def api_field_forget(field_id: int, user: str = Depends(_me)):
    return _field_call(FD.forget, _conn(user), field_id)


# Builds (plans/opponents.md O3, D6): each moves whole builds, so each undoes
# another -- "make it a build of" is undone by "make it its own deck".
@app.post("/api/field/{field_id}/build-of")
def api_field_build_of(field_id: int, body: dict = Body(...), user: str = Depends(_me)):
    name = body.get("name")
    if not isinstance(name, str) or not name.strip():
        raise HTTPException(400, "Say which deck it's a build of.")
    return _field_call(FD.make_build_of, _conn(user), field_id, name)


@app.post("/api/field/{field_id}/own-deck")
def api_field_own_deck(field_id: int, body: dict = Body(...), user: str = Depends(_me)):
    name = body.get("name")
    if name is not None and not isinstance(name, str):
        raise HTTPException(400, "The name has to be text.")
    return _field_call(FD.own_deck, _conn(user), field_id, name)


@app.post("/api/field/{field_id}/label")
def api_field_label(field_id: int, body: dict = Body(...), user: str = Depends(_me)):
    label = body.get("label")
    if label is not None and not isinstance(label, str):
        raise HTTPException(400, "A build's name has to be text.")
    return _field_call(FD.label_build, _conn(user), field_id, label)


# ---------------------------------------------------- versions and compare
#
# D25/D26. For ANY deck, not only Brew's, and NOT behind the provider gate:
# versions are saved on re-import with no model involved, and the compare
# page "shows it without the AI" (D26). The 503 belongs to Brew alone.

@app.get("/api/deck/{deck_id}/versions")
def api_versions(deck_id: int, user: str = Depends(_me)):
    conn = _conn(user)
    _a_deck(conn, deck_id)
    return _j({"versions": versions.listing(conn, deck_id)})


@app.post("/api/deck/{deck_id}/versions")
def api_save_version(deck_id: int, body: dict | None = Body(None),
                     user: str = Depends(_me)):
    """"Save this version", by hand (D25). The body is optional -- a bare
    POST saves an unlabelled version -- and the answer is the DeckVersion as
    listed, so the page shows what was stored, not what it sent."""
    label = (body or {}).get("label")
    if label is not None and not isinstance(label, str):
        raise HTTPException(400, "a label is text")
    conn = _writable(user, deck_id)
    vid = versions.save(conn, deck_id, "manual", (label or "").strip() or None)
    saved = next((v for v in versions.listing(conn, deck_id) if v["id"] == vid),
                 None)
    if saved is None:
        raise HTTPException(500, f"version {vid} was saved but is not listed")
    return _j(saved)


# The table each compare ref names. Both live in the member's own file, so a
# ref can only ever reach this member's decks: tenancy by construction.
_REF_TABLES = {"deck": "deck", "version": "deck_version"}


@app.get("/api/compare")
def api_compare(a: str = Query(""), b: str = Query(""),
                user: str = Depends(_me)):
    """Two decks, or two versions of one, side by side (D26): cards in and
    out, and how every measurement moved -- the same function the model's
    `compare` lookup calls, so the page and the model cannot disagree.

    A ref is `deck:<id>` or `version:<id>`. One that does not parse
    (`draft` included: that is the Brew tool's own build, not something a URL
    can name) is a 400; one that parses but names nothing in this member's
    file is a 404, as a deck id would be.
    """
    conn = _conn(user)
    refs = []
    for ref in (a.strip(), b.strip()):
        # Our own sentence, not the engine's: `parse_ref`'s offers "draft",
        # which the model's lookup can use and a URL cannot.
        bad = f'compare takes "deck:<id>" or "version:<id>", not {ref!r}'
        try:
            kind, rid = compare.parse_ref(ref)
        except ValueError:
            raise HTTPException(400, bad) from None
        if kind not in _REF_TABLES:
            raise HTTPException(400, bad)
        if not conn.execute(f"SELECT 1 FROM {_REF_TABLES[kind]} WHERE id=?",
                            (rid,)).fetchone():
            raise HTTPException(404, f"no {kind} {rid} for this user")
        refs.append(ref)
    try:
        return _j(compare.compare(conn, *refs))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/sideboard")
def api_sideboard(user: str = Depends(_me), format: str = Query("modern"),
                  colors: str = Query("WUBRG")):
    # `format` shadows the builtin inside this function only, which is the
    # price of naming the QUERY PARAM the same thing the JSON bodies already
    # call it. `fmt` stays the engine's word -- `formats.get(fmt)` -- and does
    # not have to leak into the URL. Renamed 2026-09-12: this was the last
    # `fmt` on the wire, against `format` in all three POST bodies.
    fmt = format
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
    # Which way each archetype is moving, for the field bars' direction mark
    # (UI revamp M1 b). `trend` already computes it -- first month to the last
    # COMPLETE one -- but returns only the six rows its table shows, and the
    # field lists fifteen. Read once more, wide; same names, same arithmetic.
    moves = {t["archetype"]: t["change"]
             for t in MG.trend(conn, fmt, 15)["rows"]}
    # A format whose results were never published (Historic: one magic.gg
    # event, all 109 decks NULL wins) has no winning records to rate, so the
    # rate is None, not 0% down every row (`metagame.recorded`; Stage B).
    scored = MG.recorded(conn, fmt)
    for r in AR.breakdown(conn, fmt, 15, winners_only=False):
        field.append(r | {"win_rate": r["winning"] / r["decks"]
                          if r["decks"] and scored else None,
                          "change": moves.get(r["archetype"])})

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
    return _j({"format": fmt, "colors": colors, "formats": ingested,
               "field": field,
               "trend": MG.trend(conn, fmt, 6),
               "staples": staples, "winner_pool": wpool,
               "demand": S.role_demand(conn, fmt),
               "plan": S.plan(conn, colors, fmt),
               "matchups": S.matchup_power(conn, fmt)})


@app.get("/api/field/list")
def api_field_list(user: str = Depends(_me), format: str = Query(...),
                   archetype: str = Query(...)):
    """One real list behind a field bar (plans/field-lists.md): the
    archetype's most typical recent list, its flex cards marked. Identical
    for every user, like `/api/sideboard`; `fieldlist.representative`'s
    docstring carries the measurement that chose "most typical"."""
    from decksmith import fieldlist as FL
    if format not in FM.FORMATS:
        raise HTTPException(400, f"unknown format {format!r}")
    out = FL.representative(_conn(user), format, archetype)
    if out is None:
        raise HTTPException(404, f"no {format} lists for {archetype!r}")
    return _j(out)


@app.post("/api/field/list/{meta_deck_id}/import")
def api_field_list_import(meta_deck_id: int, body: dict = Body(default={}),
                          user: str = Depends(_me)):
    """A field list, as a new deck of the member's (field-lists D5).

    The format is the list's own event's, never the client's: a Modern list
    landing as a Commander deck would be audited against the precons. The
    text goes through the paste path (`_import_deck`), so the audit runs and
    a name that did not resolve is reported by name, as a paste would."""
    from decksmith import fieldlist as FL
    got = FL.decklist(_conn(user), meta_deck_id)
    if got is None:
        raise HTTPException(404, f"no field list {meta_deck_id}")
    fmt, archetype, text = got
    if fmt not in FM.FORMATS:
        raise HTTPException(400, f"{fmt!r} is not a format a deck can be")
    name = (str(body.get("name") or "").strip() or archetype or "Field list")
    name = name[:E.MAX_DECK_NAME]
    # Named, so `_import_deck` does not auto-name it; numbered here instead,
    # because a second "Eldrazi" is the expected case, not an accident.
    name = E.unique_deck_name(_conn(user), name)
    return _import_deck(user, name, fmt, text)


@app.get("/api/command-zone")
def api_command_zone(user: str = Depends(_me)):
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
    bands = [{"label": role, "role": role, "low": lo, "high": hi, "source": src}
             for role, (lo, hi, src) in targets.items()]

    decks = []
    for row in conn.execute("SELECT id, name, format FROM deck ORDER BY name"):
        if not FM.get(row["format"]).has_commander:
            continue                     # the Modern decks are not on this ruler
        ev = BU.evaluate(conn, row["id"])
        decks.append({
            "id": row["id"], "name": row["name"],
            # The block's edge is drawn in the deck's colours (UI revamp R1 c),
            # the same identity the deck tile and deck page read.
            "identity": A.deck_colours(conn, row["id"], row["format"]),
            # The newest labelled version, to tell two decks of one name apart
            # in the decks x roles table (UI revamp Stage 3): the pod has two
            # called "Aurelia" (193, 195), same commander, same 37 lands. None
            # when no version was ever labelled -- the page falls back to the
            # deck's avg cost, the one number that differs.
            "label": (conn.execute(
                """SELECT label FROM deck_version WHERE deck_id = ?
                   AND label IS NOT NULL AND label != '' ORDER BY at DESC, id DESC
                   LIMIT 1""", (row["id"],)).fetchone() or [None])[0],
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
def api_corpus(user: str = Depends(_me)):
    conn = _conn(user)
    # `cron` says whether the scheduler is running at all (S17) -- here and
    # NOT in /healthz, where a cron outage would restart-loop `web`.
    return _j(CO.role_summary(conn) | {"freshness": CO.freshness(conn),
                                       "cron": CO.cron_health(conn)})


@app.get("/api/corpus/{role}")
def api_corpus_role(role: str, user: str = Depends(_me),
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
    conn = db.connect_shared()
    # No `users` (D2): this route is unauthenticated, and who has an account
    # is not something to hand anyone who can reach the port.
    return {"ok": True,
            "cards": conn.execute("SELECT COUNT(*) FROM card").fetchone()[0]}


@app.get("/{full_path:path}", include_in_schema=False)
def spa(full_path: str):
    """Every non-API path serves the SPA shell; the client routes from there."""
    if full_path.startswith(("api/", "static/", "assets/", "scan/")):
        raise HTTPException(404)
    shell = DIST / "index.html"
    if not shell.exists():
        return Response("UI build missing — run ./build-npm.sh install && "
                        "./build-npm.sh run build", status_code=503,
                        media_type="text/plain")
    return FileResponse(shell)
