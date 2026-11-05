"""Browsing the annotation corpus, for judging it rather than using it.

Every other reader here consumes annotations as fact. This one exists to ask
whether they ARE fact: 30,658 cards were annotated in one paid run, and the only
way that quality was ever checked was by writing throwaway scripts -- which is
how `sac_outlet` sat at P 0.60 unnoticed, and how a bad regex nearly condemned
`theft` on a 67% reading that was really 94%.

Three questions this answers, and they are the three the method keeps asking:

  * **How is each role doing?** Counts plus P/R/F1 against the hand baseline on
    the overlap.
  * **What does a role actually contain?** The cards, with their text, so a
    subclass can be eyeballed rather than inferred from a rate.
  * **Where do the run and the baseline disagree?** That list is a review
    queue, not a verdict -- a disagreement surviving many runs is evidence about
    the BASELINE.

Read-only. Corrections stay a deliberate act at the CLI, because the web app
opens the corpus read-only on purpose and a browsing page is not the place to
quietly rewrite the yardstick.
"""
from __future__ import annotations

import sqlite3

from .annotate import BASELINE_VERSION, SEEN, active_version
from .cardtext import faces_sql, fill_faces
from .roles import ADDED_AFTER_BASELINE, ROLES

_SUMMARY_CACHE: dict = {}


def _key(conn: sqlite3.Connection, ver: int):
    return (ver, conn.execute(
        "SELECT COUNT(*) FROM card_predicate WHERE version=?", (ver,)).fetchone()[0])


# How old each source is allowed to get before the page says so, in days.
# These are editorial, not measured -- but they are the reason the numbers are
# worth showing at all, and they encode real differences in cadence:
# `printings` carries PRICES, which move daily and drive every dollar figure in
# the upgrade block, while precons only change when WotC releases a product.
#
# `oracle` went daily on 2026-10-08 (plans/brew.md D28): legality comes only
# from it, and the stack being down from ~09-25 left all 285 Reality Fracture
# cards reading "not legal" six days after release. A 7-day bar would have
# called that state fresh.
#
# A full `source` key overrides its family: `metagame:historic` is magic.gg,
# ingested weekly because its events are weeks apart, so the family's 3 days
# would show it stale four days in seven.
#
# `arena-ids` is daily beside `printings` (plans/brew-import.md D55): a new set
# lands on Arena before Scryfall gives its cards an `arena_id` -- 268 FRA cards
# had none on 2026-10-15 -- and an unread id in an uploaded log is a card the
# member's field silently loses.
FRESH_DAYS = {
    "oracle": 2, "printings": 2, "arena-ids": 2, "precons": 45, "combos": 14,
    "metagame": 3, "metagame:historic": 8, "archetypes": 14,
}


def freshness(conn: sqlite3.Connection) -> list[dict]:
    """When each source last refreshed, and whether that is too long ago.

    Reads `ingest_log` ONLY. Comparing against the upstream commit is what
    `metagame.staleness()` is for, and it costs a GitHub request -- fine in a
    CLI, wrong on a page that renders on every visit.

    A source that has never logged reports `last: None` rather than being
    omitted: "we have no idea when this last ran" is the answer that actually
    prompted this, and hiding it would have kept it hidden.
    """
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    # A former `scripts/ingest.py` logged the Scryfall bulks under source "scryfall"
    # with the bulk name in `bulk_type`, while the CLI now logs them as
    # "oracle" and "printings". Fold the old rows onto the new names or the
    # page reports NEVER for two sources that plainly ran -- alarming, and
    # wrong, which is worse than either alone.
    LEGACY = {("scryfall", "oracle_cards"): "oracle",
              ("scryfall", "default_cards"): "printings"}
    # `last` is the last run that SUCCEEDED; `status` is the latest attempt.
    # They used to be the same row, so a failed run read as a fresh one: the
    # 2026-09-13 combos refresh failed and emptied the table, and this page
    # would have said "combos -- today". With the precon ingest now logging a
    # refusal as `failed` (plans/sweep-fixes.md S15), that would have turned
    # the guard into a false all-clear on exactly the source it protects.
    rows: dict[str, dict] = {}
    tried: dict[str, dict] = {}
    for src, bulk, cnt, fin, status in conn.execute(
            """SELECT source, bulk_type, row_count, finished_at, status
               FROM ingest_log ORDER BY finished_at"""):
        key = LEGACY.get((src, bulk), src)
        tried[key] = {"status": status, "at": fin, "detail": bulk}
        if status == "ok":
            rows[key] = {"source": key, "detail": bulk, "rows": cnt,
                         "last": fin}
    out = []
    for src in ("oracle", "printings", "arena-ids", "precons", "combos",
                *sorted(k for k in tried if k.startswith(("metagame:", "archetypes:")))):
        r = rows.get(src) or {"source": src, "detail": None, "rows": None,
                              "last": None}
        t = tried.get(src) or {}
        r = r | {"status": t.get("status"),
                 # Why the latest attempt failed, when it did; else None.
                 "failure": t.get("detail") if t.get("status") == "failed" else None,
                 "failed_at": t.get("at") if t.get("status") == "failed" else None}
        limit = FRESH_DAYS.get(src, FRESH_DAYS.get(src.split(":")[0], 14))
        age = None
        if r["last"]:
            try:
                age = (now - datetime.fromisoformat(r["last"])).total_seconds() / 86400
            except ValueError:
                age = None
        out.append(r | {"age_days": round(age, 1) if age is not None else None,
                        "limit_days": limit,
                        # Never logged is not "fresh". It is the loudest state.
                        "stale": True if age is None else age > limit})
    return out


# The sources the `cron` service refreshes -- every `ingest_log` source a line
# of `crontab` writes. `magnitude` is absent on purpose: it logs too, but only
# a person running `ingest magnitude` / `ingest all` ever writes it.
# `test_freshness` holds this against the crontab so the two cannot drift.
SCHEDULED = ("oracle", "printings", "arena-ids", "precons", "combos")
SCHEDULED_PREFIXES = ("metagame:", "archetypes:")

# Daily jobs run between 04:15 and 05:45 New York time, so a live cron logs an
# `ok` at most ~24h apart. 36h is one missed day plus slack for a slow run.
CRON_STALE_HOURS = 36


def cron_health(conn: sqlite3.Connection, now=None) -> dict:
    """Has the `cron` service run anything lately? `{last_ok_at, stale}`.

    **Why.** The cron container was DOWN from 2026-09-04 to 09-12 -- the deploy
    command named `web` alone, which never recreates `cron` -- and 37 jobs were
    missed with nothing on any page saying so. The per-source freshness rows
    did go stale, one limit at a time, but "printings 3d ago" reads as a slow
    source, not as a stopped machine. This is the one sentence that says the
    machine stopped.

    **What counts, honestly.** `ingest_log` cannot tell a scheduled run from a
    person typing the same command: there is no column for it, and supercronic
    invokes exactly what a shell would. So the proxy is the latest `ok` row
    from any source the crontab schedules (`SCHEDULED`). A manual refresh of
    one of those during an outage would hide the outage for up to 36 hours;
    that is the price of not guessing, and it is a rare act on this box.
    `failed` rows do not count: a cron whose every job fails for a day and a
    half is not refreshing anything either.

    Deliberately NOT part of `/healthz`: a cron outage must not make Docker
    restart-loop `web`, which is healthy.

    `now` is for tests replaying a moment in the log; callers omit it.
    """
    from datetime import datetime, timedelta, timezone
    marks = ",".join("?" * len(SCHEDULED))
    likes = " OR ".join("source LIKE ?" for _ in SCHEDULED_PREFIXES)
    # Parsed and compared as datetimes, not as strings: the rows mix
    # `+00:00` offsets with any naive stamp an older writer left.
    last = None
    for (fin,) in conn.execute(
            f"""SELECT finished_at FROM ingest_log
                WHERE status = 'ok' AND finished_at IS NOT NULL
                  AND (source IN ({marks}) OR {likes})""",
            (*SCHEDULED, *(p + "%" for p in SCHEDULED_PREFIXES))):
        try:
            at = datetime.fromisoformat(fin)
        except ValueError:
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        if last is None or at > last:
            last = at
    now = now or datetime.now(timezone.utc)
    return {"last_ok_at": last.isoformat() if last else None,
            "stale": last is None or now - last > timedelta(hours=CRON_STALE_HOURS)}


def role_summary(conn: sqlite3.Connection, version: int | None = None) -> dict:
    """Per-role counts at `version`, with agreement against the hand baseline.

    Scored only on the cards the baseline actually judged. A role added after
    the baseline was drawn has no measurable precision -- every card it tags is
    a false positive by construction -- so those are reported as unscored rather
    than as failing, which is what P 0.17 on `theft` really meant.
    """
    from .evaluate import score
    ver = version or active_version(conn)
    ck = _key(conn, ver)
    if ck in _SUMMARY_CACHE:
        return _SUMMARY_CACHE[ck]

    counts = dict(conn.execute(
        "SELECT predicate, COUNT(*) FROM card_predicate WHERE version=? GROUP BY predicate",
        (ver,)))
    covered = counts.pop(SEEN, 0)
    base_counts = dict(conn.execute(
        "SELECT predicate, COUNT(*) FROM card_predicate WHERE version=? GROUP BY predicate",
        (BASELINE_VERSION,)))
    base_counts.pop(SEEN, None)

    scored = score(conn, ver) if ver != BASELINE_VERSION else {}
    per = scored.get("per_role", {})

    rows = []
    for role in sorted(ROLES):
        m = per.get(role, {})
        support = m.get("support", 0)
        rows.append({
            "role": role,
            "count": counts.get(role, 0),
            "baseline": base_counts.get(role, 0),
            "support": support,
            # Two ways a score is not a fact: too few judged cards, or a role
            # the baseline predates and therefore never ruled on.
            "scored": support >= 25 and role not in ADDED_AFTER_BASELINE,
            "post_baseline": role in ADDED_AFTER_BASELINE,
            "precision": m.get("precision"), "recall": m.get("recall"),
            "f1": m.get("f1"), "fp": m.get("fp", 0), "fn": m.get("fn", 0),
            "definition": ROLES[role],
        })
    out = {"version": ver, "cards": covered, "roles": rows,
           "overlap": scored.get("scored", 0),
           "micro_f1": scored.get("micro_f1"),
           "exact": scored.get("exact_match")}
    _SUMMARY_CACHE[ck] = out
    return out


def cards(conn: sqlite3.Connection, role: str, version: int | None = None,
          q: str = "", view: str = "all", limit: int = 60,
          offset: int = 0) -> dict:
    """Cards carrying `role`, or disagreeing about it.

    `view`: all | fp (run says yes, baseline judged the card and said no)
            | fn (baseline says yes, run says no)
    """
    if role not in ROLES:
        raise ValueError(f"unknown role {role!r}")
    ver = version or active_version(conn)
    run = f"""SELECT oracle_id FROM card_predicate WHERE version={int(ver)} AND predicate=?"""
    base = f"""SELECT oracle_id FROM card_predicate
               WHERE version={BASELINE_VERSION} AND predicate=?"""
    judged = f"""SELECT oracle_id FROM card_predicate
                 WHERE version={BASELINE_VERSION} AND predicate='{SEEN}'"""
    if view == "fp":
        where = f"c.oracle_id IN ({run}) AND c.oracle_id IN ({judged}) " \
                f"AND c.oracle_id NOT IN ({base})"
        params = [role, role]
    elif view == "fn":
        where = f"c.oracle_id IN ({base}) AND c.oracle_id NOT IN ({run})"
        params = [role, role]
    else:
        where = f"c.oracle_id IN ({run})"
        params = [role]
    if q:
        where += (" AND (c.oracle_text LIKE ? COLLATE NOCASE OR c.name LIKE ? COLLATE NOCASE"
                  f" OR {faces_sql('c')})")
        params += [f"%{q}%", f"%{q}%", f"%{q}%"]

    total = conn.execute(
        f"SELECT COUNT(*) FROM card c WHERE {where}", params).fetchone()[0]
    rows = conn.execute(
        f"""SELECT c.oracle_id, c.name, c.mana_cost, c.type_line, c.oracle_text
            FROM card c WHERE {where} ORDER BY c.name LIMIT ? OFFSET ?""",
        [*params, limit, offset]).fetchall()

    ids = [r["oracle_id"] for r in rows]
    others: dict[str, list[str]] = {}
    if ids:
        marks = ",".join("?" * len(ids))
        for oid, pred in conn.execute(
                f"""SELECT oracle_id, predicate FROM card_predicate
                    WHERE version=? AND oracle_id IN ({marks}) AND predicate!=?""",
                (ver, *ids, SEEN)):
            others.setdefault(oid, []).append(pred)
    return {"role": role, "view": view, "q": q, "total": total,
            "limit": limit, "offset": offset,
            "definition": ROLES[role],
            # This page asks the reader to judge each card's tags against its
            # text, and showed "(no rules text)" for every double-faced one.
            "cards": [r | {"roles": sorted(others.get(r["oracle_id"], []))}
                      for r in fill_faces(conn, [dict(r) for r in rows])]}


def name_collisions(conn: sqlite3.Connection) -> list[dict]:
    """Names more than one card answers to in the SAME format. Should be empty.

    Scryfall never makes two cards of one name legal in one format: measured on
    the 2026-09-04 backup, 0 of the 203 rebalanced `A-X` / `X` pairs had both
    Historic-legal. When this corpus does, its own data has drifted -- on
    2026-10-08 it had 198 such pairs, because the morning's ingest flipped the
    originals to legal after Arena reverted every rebalance while the `A-`
    rows, gone from Scryfall, stayed frozen as legal (fixed by
    `scryfall.retire`). The same check catches the older family of this bug,
    a token or a Jumpstart divider claiming a real card's name, should one ever
    be given a legal row. A rebalance is read as its original's name, because
    that is what a decklist means by either.
    """
    from .names import rebalance_original
    seen: dict[tuple[str, str], dict[str, str]] = {}
    for oid, name, fmt in conn.execute("""
            SELECT c.oracle_id, c.name, l.format FROM card c
            JOIN legality l ON l.oracle_id = c.oracle_id
            WHERE l.status IN ('legal', 'restricted')"""):
        base = rebalance_original(name) or name
        seen.setdefault((base, fmt), {})[oid] = name
    return [{"name": base, "format": fmt, "cards": sorted(cards.values()),
             "n": len(cards)}
            for (base, fmt), cards in sorted(seen.items(), key=lambda kv: (kv[0][1], kv[0][0]))
            if len(cards) > 1]
