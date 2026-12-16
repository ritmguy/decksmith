"""decksmith command line.

    decksmith ingest [oracle|predicates|printings|arena-ids|precons|combos
                      |magnitude|mechanics|all] [--force]
                                             oracle re-runs the rule pass
                                             (predicates) after it; --force:
                                             replace the precons or combos
                                             even when the fetch came back thin
    decksmith ingest arena-db <Raw_CardDatabase_*.mtga>
                                             Arena's own card ids, for the few
                                             17lands and Scryfall lack; the
                                             file is read, never kept
    decksmith import <manabox.csv>
    decksmith arena add <folder or Player.log>...
    decksmith arena recount            # every member's notes, queries only
                                             add MTGA logs as the web upload
                                             does: matches, your field and each
                                             game's turn-by-turn record; one
                                             upload per folder
    decksmith commander <deck_id> "<card name>"
    decksmith decks
    decksmith audit [deck_id]
    decksmith upgrade <deck_id> [budget] [--bracket N]
    decksmith annotate [estimate|decks|corpus|collect <id>|validate]
    decksmith meta [ingest YYYY MM [format] | staples [main|side] | archetypes
                    | classify | verify | status]
    decksmith meta ingest historic [YYYY-MM-DD]
                                             Historic from magic.gg (default:
                                             the last 12 months); a date also
                                             walks the older event pages
    decksmith user [list | add <name>]        one database per person
    decksmith user passwd <name>             set or reset a web password
    decksmith user admin <name> [off]        the web usage page (admins only)
    decksmith serve [host] [port]            the web app (default :8811)
    decksmith annotations export [file]      back up the hand pass + paid runs
                                             (default data/db/backup/
                                             annotations-latest.json.gz)
    decksmith annotations ship [file]        the snapshot a clone imports:
                                             hand baseline + active pass only
                                             (default data/annotations.json.gz,
                                             the git-tracked file)
    decksmith annotations import <file>      load any export; rows on cards
                                             this corpus lacks are skipped
    decksmith corpus status                  live counts -- do not type these
                                             into prose, they rot
    decksmith magnitude [import]             how-much quantities from magic.db;
                                             bare, prints the disagreement queue
    decksmith mechanics <deck_id>            what the deck wants and supplies,
                                             and which of that is a theme
    decksmith mechanics fit <deck_id> "<card>"...
                                             how well each card suits THIS deck
    decksmith mechanics import               rebuild card_mechanic from magic.db
    decksmith mechanics crosscheck           where Forge's scripts and the parse
                                             disagree about what a card sweeps
    decksmith sideboard [field | profile <archetype> | lift <archetype>
                        | matchups | demand | plan <colors>] [format]
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import db, prices

# The format a metagame subcommand assumes when argv does not say. A CLI may
# reasonably default -- unlike a measuring function, a person can see what they
# typed and correct it. Modern because it is the constructed format with the
# deepest ingested field; it was written out twelve separate times.
DEFAULT_FMT = "modern"

# The co-worker's parsed-card artifact. An input, not a product: it has no
# upstream and cannot be regenerated, so it lives beside the corpus rather
# than being downloaded into it. See docs/SOURCES.md.
MAGIC_DB = db.DB_DIR / "magic.db"


def _ingest(args):
    from . import arenacards, mtgjson, predicates, scryfall, spellbook
    force = "--force" in args
    args = [a for a in args if a != "--force"]
    what = args[0] if args else "all"
    # Ingest writes the shared corpus and belongs to no user, so it opens the
    # corpus as `main` -- bare table names here mean corpus tables.
    conn = db.connect_corpus()
    db.init_schema(conn)
    # Migrations live in db.apply_migrations: ordered by NUMBER (glob returned
    # 003, 002, 006, 004, 005, 008, 007 on this repo) and gated on
    # `PRAGMA user_version`, so they stop re-running once stamped.
    mig = db.apply_migrations(conn)
    for name, err in mig["failed"]:
        print(f"[migration] {name}: {err}", file=sys.stderr)
    if mig["applied"]:
        print(f"[migrations] {mig['from']} -> {mig['to']}: "
              f"{', '.join(mig['applied'])}")

    # EVERY source logs, and this path especially: the compose `ingest` service
    # runs `ingest all` through here, while a former `scripts/ingest.py` was what
    # used to do the logging -- so the two Scryfall rows in `ingest_log` came
    # from the script, and precons, combos and archetypes had no recorded
    # cadence at all. "When did this last refresh?" was unanswerable from the
    # data for three of the four sources.
    #
    # A `failed` row carries its REASON in `bulk_type` (the column `freshness()`
    # already reports as `detail`) -- `ingest_log` has no reason column, and a
    # bare "failed" sends whoever reads it to the cron container's logs, which
    # do not survive a recreate. The source's own bulk name stays as a prefix.
    refused = []

    def run(label, fn, bulk_type=None, updated=None):
        started = scryfall._now()
        print(f"[{label}]")
        try:
            n = fn()
        except arenacards.SourceDown as e:
            # Partly done: the other sources' rows were written. Logged as a
            # failure all the same, so the source shows its age, and `ingest
            # all` goes on -- the Match log is the only reader of these ids.
            scryfall.log(conn, label, _reason(bulk_type, e), updated, None,
                         started, "failed")
            print(f"  PARTLY DONE: {e}", file=sys.stderr)
            refused.append(label)
            return None
        except (mtgjson.Refused, predicates.Refused, spellbook.Refused) as e:
            # A refusal is the guard WORKING: nothing was changed, so it is
            # logged and reported without a traceback, and `ingest all` goes
            # on to the next source. The exit code still says it failed.
            scryfall.log(conn, label, _reason(bulk_type, e), updated, None,
                         started, "failed")
            print(f"  REFUSED: {e}", file=sys.stderr)
            refused.append(label)
            return None
        except Exception as e:
            scryfall.log(conn, label, _reason(bulk_type, e), updated, None,
                         started, "failed")
            raise
        scryfall.log(conn, label, bulk_type, updated() if callable(updated) else updated,
                     n if isinstance(n, int) else None, started)
        return n

    if what in ("oracle", "all"):
        p, u = scryfall.download("oracle_cards")
        run("oracle", lambda: scryfall.ingest_oracle(conn, p), "oracle_cards", u)
        # A card the run retired leaves the name index, so tournament rows
        # that named it repoint to what replaced it -- the 53 AC12 slots on a
        # reverted `A-` card, 2026-10-08. Idempotent; costs ~1s when nothing moved.
        from . import metagame
        r = metagame.reresolve(conn)
        if r.get("names_fixed") or r.get("names_repointed"):
            print(f"    reresolved: {r['names_fixed']} names fixed, "
                  f"{r['names_repointed']} repointed")
    if what in ("oracle", "predicates", "all"):
        # The rule pass (tutors, extra turns, mass land denial) reads only
        # card text, so it follows the run that brings new cards, every
        # night. It had no caller at all until 2026-11-20, and 34 rows were
        # missing, every one on a card first printed since 2026-09-12 --
        # H.M.S. Bounty's extra turns, which bracket detection reads, among
        # them. ~5s and deterministic. `ingest predicates` runs it alone,
        # after a rule change, and then needs the network only if this
        # install has never fetched the creature types.
        if what != "predicates" or not predicates.CREATURE_TYPES:
            print(f"    {predicates.refresh_creature_types()}")
        run("predicates", lambda: sum(predicates.annotate_corpus(conn).values()),
            predicates.SOURCE)
    if what in ("printings", "all"):
        p, u = scryfall.download("default_cards")
        run("printings", lambda: scryfall.ingest_printings(conn, p), "default_cards", u)
    if what in ("arena-ids", "all"):
        # After `printings`: it reads the dump that run downloaded, plus
        # 17lands' card list. What a Player.log's card ids are (D55); 17 of
        # the 153 in Chris's first log had no Scryfall `arena_id`.
        got = {}

        def arena_ids():
            got.update(arenacards.refresh(conn))
            if got["down"]:
                raise arenacards.SourceDown(
                    "; ".join(f"{s} unreachable ({why})" for s, why in got["down"].items())
                    + " -- Scryfall's ids were refreshed and 17lands' kept as they were")
            return got["rows"]
        run("arena-ids", arena_ids, "17lands cards.csv + scryfall arena_id")
        if got:
            print(f"    {got['rows']:,} ids, {got['unresolved']:,} not resolved; "
                  + ", ".join(f"{s} {v['rows']:,}" for s, v in got["by_source"].items()))
    if what == "arena-db":
        # By hand, never cron: the 260 MB file is on the player's machine.
        if len(args) < 2:
            print("usage: decksmith ingest arena-db <Raw_CardDatabase_*.mtga>")
            return 1
        got = {}

        def arena_db():
            got.update(arenacards.ingest_db(conn, Path(args[1])))
            return got["read"]
        run("arena-db", arena_db, Path(args[1]).name[:60])
        if got:
            print(f"    {got['read']:,} cards read: {got['added']:,} new ids, "
                  f"{got['improved']:,} now named, {got['already_named']:,} already "
                  f"named, {got['unresolved']:,} not resolved")
    if what in ("precons", "all"):
        # No DELETE here any more: `ingest_precons` fetches everything first and
        # replaces the population in one transaction, or refuses (see its
        # docstring -- this line used to empty the corpus BEFORE the fetch).
        run("precons", lambda: mtgjson.ingest_precons(conn, force=force).get("decks"),
            "mtgjson_precon")
    if what in ("combos", "all"):
        # Fetches the export when Spellbook's copy is newer than the one on
        # disk; until 2026-12-10 this re-read an August file every Sunday.
        # `updated` is the export's own date, so the log says what was loaded.
        sb = {}

        def combos():
            path, sb["exported"], _ = spellbook.download()
            return spellbook.ingest(conn, path, force=force).get("combos")
        run("combos", combos, "spellbook", lambda: sb.get("exported"))
    if what in ("magnitude", "all"):
        # magic.db is an INPUT that cannot be re-downloaded -- no upstream, the
        # pipeline is a co-worker's. Running it here is what makes the derived
        # `card_magnitude` rebuildable, which is the condition on corpus tables.
        # Absent file: reports 0 and moves on, like any other optional source.
        from . import magnitude
        run("magnitude", lambda: magnitude.import_from(conn, MAGIC_DB).get("cards"),
            "magic.db")
    if what in ("mechanics", "all"):
        # The same input read a second way: `magnitude` takes five quantities
        # off the flat index, this takes what each card cares about off the
        # JSON readings. Separate tables, so either can be rebuilt alone.
        from . import mechanics
        run("mechanics", lambda: mechanics.import_from(conn, MAGIC_DB).get("cards"),
            "magic.db")
    return 1 if refused else 0


def _reason(bulk_type, e: BaseException) -> str:
    """`bulk_type` for a failed `ingest_log` row: the bulk name, then why."""
    why = f"{type(e).__name__}: {e}"
    return (f"{bulk_type} -- {why}" if bulk_type else why)[:500]


def _magnitude(args):
    """Where decksmith's annotations and magic.db's tags disagree.

    A review queue, not a verdict -- `evaluate.py` already frames it that way.
    Two independent annotators converge where a concept is crisp
    (`counterspell` 85%) and diverge where it is subjective (`stax` 16%), and
    the gradient itself is the finding.
    """
    from . import magnitude
    conn = db.connect_corpus()
    if args and args[0] == "import":
        print(f"  {magnitude.import_from(conn, MAGIC_DB)}")
        return 0
    if not MAGIC_DB.exists():
        print(f"no magic.db at {MAGIC_DB}"); return 1
    for pred, tag, both, ds, mb in magnitude.disagreements(conn, MAGIC_DB):
        union = both + ds + mb
        print(f"  {pred:<16} vs {tag:<18} agree {both:>5}"
              f"  ds-only {ds:>5}  magic.db-only {mb:>5}"
              f"  {100.0*both/union if union else 0:>5.1f}%")
    return 0


def _mechanics(args):
    """What a deck is doing, read off its cards rather than a declared archetype.

    The least-used surface (the web UI is the primary face), so this prints
    what the engine returns and adds nothing: it is here to check a reading by
    eye before a number reaches the deck page.
    """
    from . import mechanics
    if args and args[0] == "import":
        # Logged exactly as `ingest mechanics` logs it: a re-import moves every
        # theme and pairing a finding reads, and staleness is "checked before
        # the last ingest" (plans/stale-findings.md). The 2026-10-13 re-import
        # of 483 corrected readings went through here and wrote no row.
        from . import scryfall
        conn = db.connect_corpus()
        db.apply_migrations(conn)
        started = scryfall._now()
        got = mechanics.import_from(conn, MAGIC_DB)
        scryfall.log(conn, "mechanics", "magic.db", None, got.get("cards"), started)
        print(f"  {got}")
        return 0
    if args and args[0] == "crosscheck":
        # A review queue, like bare `decksmith magnitude`: counts, then the
        # most played card on each side of a disagreement, to read by hand.
        conn = db.connect_corpus()
        got = mechanics.crosscheck(conn, MAGIC_DB)
        rank = dict(conn.execute("SELECT name, edhrec_rank FROM card WHERE edhrec_rank IS NOT NULL"))
        top = lambda ns: "; ".join(sorted(ns, key=lambda n: rank.get(n, 10 ** 9))[:5])
        print(f"  {'sweeps':<14}{'both':>6}{'ours':>6}{'forge':>7}")
        for sub, r in sorted(got.items(), key=lambda kv: -len(kv[1]["both"]))[:12]:
            print(f"  {sub:<14}{len(r['both']):>6}{len(r['ours_only']):>6}{len(r['forge_only']):>7}")
            for k in ("ours_only", "forge_only"):
                if r[k]:
                    print(f"      {k.replace('_', ' '):<11}{top(r[k])}")
        return 0
    want_fit = bool(args) and args[0] == "fit"
    args = args[1:] if want_fit else args
    if not args or not args[0].isdigit():
        print('usage: decksmith mechanics <deck_id> | fit <deck_id> "<card>"...'
              " | import"); return 1
    conn = db.connect()
    deck_id = int(args[0])
    prof = mechanics.deck_profile(conn, deck_id)
    if not prof["subjects"]:
        print("no mechanic facts for this deck -- run `decksmith ingest mechanics`")
        return 1
    if not want_fit:
        print(f"deck {deck_id} ({prof['format']}): {prof['read']} of {prof['cards']}"
              f" cards read; population {prof['population']:,} decks"
              + ("" if prof["reliable"] else "  -- NO POPULATION, counts only"))
        print(f"themes: {', '.join(prof['themes']) or '(none clears the bar)'}")
        print(f"  {'subject':<14}{'wants':>6}{'pct':>6}{'supply':>8}{'pct':>6}"
              "     * theme   + unusually full of it")
        for r in prof["subjects"]:
            if not (r["theme"] or r["heavy"] or r["wants"] >= 2):
                continue
            pct = lambda v: f"{100 * v:>5.0f}%" if v is not None else f"{'-':>6}"
            mark = "*" if r["theme"] else "+" if r["heavy"] else " "
            print(f"{mark} {r['subject']:<14}{r['wants']:>6}"
                  f"{pct(r['wants_pct'])}{r['supply']:>8}{pct(r['supply_pct'])}"
                  f"   {'UNDERFED  ' if r['underfed'] else ''}"
                  f"{'; '.join(r['want_cards'][:6])}")
            if r["sweep_cards"] and (r["theme"] or r["heavy"]):
                print(f"    sweeps your own: {'; '.join(r['sweep_cards'])}")
        return 0
    from .magnitude import name_index
    idx = name_index(conn)
    ids = {idx[n]: n for n in args[1:] if n in idx}
    for n in args[1:]:
        if n not in idx:
            print(f"  ? {n}: no such card")
    res = mechanics.fit(conn, deck_id, ids, profile=prof)
    for oid, r in sorted(res.items(), key=lambda kv: -kv[1]["score"]):
        why = ([f"feeds {x['subject']} ({x['how']}"
                f"{', underfed' if x['underfed'] else ''})" for x in r["feeds"]]
               + [f"shares {x['subject']} ({x['how']})" for x in r["shares"]]
               + [f"fed by {x['supply']} {x['subject']} ({x['how']}"
                  f"{', broad' if x['weak'] else ''})" for x in r["fed_by"]]
               + [f"SWEEPS your {x['supply']} {x['subject']}" for x in r["against"]])
        print(f"  {r['score']:>3}  {ids[oid]:<32}"
              f"{'; '.join(why) or ('nothing to say' if r['read'] else 'never read')}")
    return 0


def _corpus(args):
    """The live counts, so prose does not have to carry them.

    Every number in README.md was typed by hand and ~15 of them had rotted by
    2026-09-04: "284 tests" against 404, Modern "13,277" against 13,534,
    Eldrazi "412 decks" against 1,524, "~460MB" against a corpus that had
    grown past 600MB. They rot because `cron` refreshes the data daily and
    nothing refreshes the sentence. The fix is not to correct them; it is to
    stop writing them down.
    """
    from . import magnitude
    conn = db.connect_corpus()
    one = lambda sql, *a: (conn.execute(sql, a).fetchone() or [0])[0] or 0
    ver = conn.execute("PRAGMA user_version").fetchone()[0]

    print(f"corpus  {db.CORPUS_PATH}")
    size = db.CORPUS_PATH.stat().st_size / 1e6 if db.CORPUS_PATH.exists() else 0
    print(f"  {'size':<22}{size:,.0f} MB   (schema v{ver})")
    for label, sql in (
            ("cards", "SELECT COUNT(*) FROM card"),
            ("printings", "SELECT COUNT(*) FROM printing"),
            ("sets", "SELECT COUNT(DISTINCT set_code) FROM printing"),
            ("combos", "SELECT COUNT(*) FROM combo"),
            ("precon decks", "SELECT COUNT(*) FROM deck WHERE source='mtgjson_precon'"),
            ("player decks", "SELECT COUNT(*) FROM deck WHERE source='archidekt'")):
        print(f"  {label:<22}{one(sql):,}")

    from .annotate import active_version
    av = active_version(conn)
    print(f"  {'annotated cards':<22}{one('SELECT COUNT(DISTINCT oracle_id) FROM card_predicate WHERE version=?', av):,}"
          f"   (annotation v{av})")
    # Two different numbers have both been called "roles" in the docs. The
    # taxonomy the LLM pass is asked for is `roles.ROLES`; what is actually IN
    # the corpus also carries the rule:v1 families (tutor_broad, tutor_typed,
    # tutor_land, extra_turn, mass_land_denial, stax_tax), which the model is
    # never asked for. Naming both is the only way the pair stops being
    # confused for one another.
    from .roles import ROLES
    preds = one("SELECT COUNT(DISTINCT predicate) FROM card_predicate"
                ' WHERE predicate<>"_annotated"')
    print(f"  {'LLM roles (taxonomy)':<22}{len(ROLES):,}")
    print(f"  {'predicates in corpus':<22}{preds:,}   (incl. rule:v1 families)")
    print(f"  {'magnitudes':<22}{one('SELECT COUNT(*) FROM card_magnitude') if _has(conn, 'card_magnitude') else 0:,}")
    print(f"  {'mechanic facts':<22}{one('SELECT COUNT(*) FROM card_mechanic WHERE side<>?', '_read') if _has(conn, 'card_mechanic') else 0:,}")
    cols = {d[0] for d in conn.execute("SELECT * FROM card LIMIT 0").description}
    if "retired_at" in cols:
        print(f"  {'retired cards':<22}{one('SELECT COUNT(*) FROM card WHERE retired_at IS NOT NULL'):,}"
              "   (no longer on Scryfall; kept for old lists)")
    from .arenacards import status as arena_status
    ar = arena_status(conn)
    if ar is not None:
        print(f"  {'arena card ids':<22}{ar['rows']:,}   ("
              + ", ".join(f"{s} {v['rows']:,}" for s, v in ar["by_source"].items())
              + f"; {ar['unresolved']:,} not resolved)")
    from .corpus import name_collisions
    clash = name_collisions(conn)
    print(f"  {'name collisions':<22}{len(clash):,}"
          + ("   (should be 0: " + "; ".join(f"{c['name']} in {c['format']}"
                                            for c in clash[:3])
             + (" ...)" if len(clash) > 3 else ")") if clash else ""))

    print("metagame")
    rows = conn.execute("""SELECT e.format, COUNT(DISTINCT e.id), COUNT(DISTINCT d.id),
             MIN(e.date), MAX(e.date)
        FROM meta_event e LEFT JOIN meta_deck d ON d.event_id=e.id
        GROUP BY e.format ORDER BY 3 DESC""").fetchall()
    for fmt, events, decks, lo, hi in rows or []:
        print(f"  {fmt:<22}{decks:,} decks / {events:,} events   {lo} .. {hi}")
    if not rows:
        print("  (none ingested)")
    return 0


def _has(conn, table: str) -> bool:
    return bool(conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name=?",
        (table,)).fetchone()[0])


def _import(args):
    from . import manabox
    if not args:
        print("usage: decksmith import <manabox.csv>"); return 1
    conn = db.connect()
    s = manabox.import_csv(conn, args[0])
    for k, v in s.items():
        if k != "unmatched_names":
            print(f"  {k:<14} {v}")
    if s.get("unmatched_names"):
        print(f"  unmatched: {s['unmatched_names']}")
    return 0


def _commander(args):
    conn = db.connect()
    row = conn.execute("""SELECT c.oracle_id, c.name, c.can_command FROM deck_card dc
        JOIN card c USING(oracle_id) WHERE dc.deck_id=? AND c.name=?""",
        (int(args[0]), args[1])).fetchone()
    if not row:
        print(f"{args[1]!r} not in deck {args[0]}"); return 1
    if not row[2]:
        print(f"{row[1]!r} cannot legally be a commander"); return 1
    conn.execute("UPDATE deck_card SET zone='main' WHERE deck_id=? AND zone='commander'", (args[0],))
    conn.execute("UPDATE deck_card SET zone='commander' WHERE deck_id=? AND oracle_id=?",
                 (args[0], row[0]))
    conn.commit()
    print(f"  deck {args[0]}: commander = {row[1]}")
    return 0


def _decks(args):
    conn = db.connect()
    print(f"{'id':>4}  {'format':<10} {'cards':>5}  {'source':<16} name")
    for r in conn.execute("""SELECT d.id, d.format, COALESCE(SUM(dc.quantity),0), d.source, d.name
            FROM deck d LEFT JOIN deck_card dc ON dc.deck_id=d.id
            WHERE d.source!='mtgjson_precon' GROUP BY d.id ORDER BY d.id"""):
        print(f"{r[0]:>4}  {r[1]:<10} {r[2]:>5}  {r[3] or '':<16} {r[4]}")
    return 0


def _audit(args):
    import subprocess
    root = Path(__file__).resolve().parent.parent
    return subprocess.call([sys.executable, str(root / "scripts" / "audit.py"), *args])


def _annotate(args):
    import subprocess
    root = Path(__file__).resolve().parent.parent
    return subprocess.call([sys.executable, str(root / "scripts" / "annotate.py"), *args])


def _upgrade(args):
    from . import upgrade
    if not args:
        print("usage: decksmith upgrade <deck_id> [budget] [--bracket N]")
        return 1
    did = int(args[0])
    cash = float(args[1]) if len(args) > 1 and not args[1].startswith("--") else None
    ceil = None
    if "--bracket" in args:
        ceil = int(args[args.index("--bracket") + 1])
    conn = db.connect()
    name = conn.execute("SELECT name FROM deck WHERE id=?", (did,)).fetchone()
    if not name:
        print(f"no deck {did}")
        return 1
    p = upgrade.plan(conn, did, budget=cash, max_bracket=ceil)
    m = prices.market(conn).money          # the member's market, as on the page
    lab = m(cash) if cash is not None else "unlimited"
    print(f"{name[0]} — budget {lab}"
          + (f", bracket ceiling {ceil}" if ceil else ""))
    print(f"  {len(p['picks'])}/{p['slots']} slots used, {m(p['spend'])} spent, "
          f"impact {p['total_impact']}, {p['free_upgrades']} already owned\n")
    if p["swaps"]:
        for sw in p["swaps"]:
            tag = "OWNED" if sw["cost"] == 0 else m(sw["cost"])
            print(f"   + {sw['add'][:30]:<30} {tag:>8}  [{sw['impact']}] {sw['kind']}")
            print(f"     - {sw['cut'][:30]:<30} {sw['cut_reason']}")
        # A full deck's picks do not all pair with a cut: `swaps` only covers
        # the ones where a spell was hard enough to cast to name as the cut.
        # Printing `swaps` alone dropped the rest off the page entirely (E3,
        # the CLI half -- the web view had the same hole).
        for x in p.get("unpaired_picks") or []:
            tag = "OWNED" if x["owned"] else m(x["cost"])
            print(f"   + {x['add'][:30]:<30} {tag:>8}  [{x['impact']}] {x['kind']}")
            print(f"     - cut: your call — none of your spells is hard to cast")
    else:
        for x in p["picks"]:
            tag = "OWNED" if x["owned"] else m(x["cost"])
            print(f"   + {x['add'][:30]:<30} {tag:>8}  [{x['impact']}] {x['kind']}")
            print(f"     {x['why'][:74]}")
    if p["over_budget"]:
        # Distinguish the two constraints: a $0.40 card skipped by a $25 plan
        # was crowded out of a deck SLOT, not priced out.
        cheap = sum(1 for x in p["over_budget"] if cash is None or x["cost"] <= cash)
        why = ("no slots left" if cheap == len(p["over_budget"])
               else "no slots or budget left")
        print(f"\n   next best ({why}):")
        for x in p["over_budget"][:3]:
            note = "affordable" if (cash is None or x["cost"] <= cash) else "over budget"
            print(f"     {x['add'][:30]:<30} {m(x['cost']):>8}  [{x['impact']}]  {note}")
    return 0


def _meta_historic(args):
    """`meta ingest historic [YYYY-MM-DD]`: the Historic field, from magic.gg.

    The same verb as every other format's field on purpose. The crontab line
    and `ingest_log` source (`metagame:historic`) then read exactly like
    Modern's, so `corpus.cron_health`, the Corpus page and the test that holds
    the crontab against `corpus.SCHEDULED` all count it without knowing
    magic.gg exists. Only the source differs: MTGODecklistCache holds no Arena
    event, so the month form would fetch nothing, and is refused.

    Opens the corpus directly, like `ingest`: no user is needed to write it.
    """
    from . import magicgg
    rest = [a for a in args if a != "historic"]
    if args[0] != "historic" or len(rest) > 1:
        print("usage: decksmith meta ingest historic [YYYY-MM-DD]\n"
              "  magic.gg publishes events, not months: the date is how far back"
              " to read (default: 12 months)")
        return 1
    since = rest[0] if rest else None
    st = magicgg.ingest(db.connect_corpus(), since=since)
    how = (f"walked {len(st['events_read'])} event pages" if st["walked"]
           else "index only")
    print(f"[historic, magic.gg since {st['since']}]  {st['pages']} decklist pages, {how}")
    print(f"  {st['events']} events, {st['decks']} decks written, "
          f"{st['unmatched']} unmatched cards, {st['pruned']} events pruned")
    print(f"  field now {st['held']} decks, newest event {st['newest'] or '-'}")
    if st["unmatched_names"]:
        print(f"  unmatched: {', '.join(st['unmatched_names'])}")
    if st["pages_failed"]:
        print(f"  pages that failed: {', '.join(st['pages_failed'])}")
    if st["kept"]:
        print(f"  left as held (a page on record could not be read): "
              f"{', '.join(st['kept'])}")
    return 0


def _meta(args):
    from . import metagame
    sub = args[0] if args else "status"
    # Before `db.connect()`, which needs a user: a corpus ingest belongs to
    # nobody, and the cron must not depend on how many user files exist.
    if sub == "ingest" and "historic" in args[1:]:
        return _meta_historic(args[1:])
    if sub == "classify" and args[1:2] == ["historic"]:
        # `classify_all` rewrites EVERY deck of the format, and with no
        # MTGOFormatData definitions for Historic each one would become
        # `unmatched` with no name -- 109 WotC archetype labels gone.
        print("  historic is not classified: each magic.gg deck carries "
              "WotC's own archetype\n  (its `subtitle`), and MTGOFormatData "
              "has no Historic definitions to match against")
        return 1
    # The corpus as `main`, never a member's file: every `meta` subcommand
    # reads and writes corpus tables only. With `db.connect()` here, the
    # second member file (pattrick, 2026-11-17 21:33) made `resolve_user()`
    # refuse, and every Modern/Standard ingest and classify cron job exited
    # before writing a row from 2026-11-18 until the fix (found 2026-11-20).
    conn = db.connect_corpus()

    if sub == "ingest":
        y, m, fmt = _meta_ingest_target(args)
        print(f"[{fmt}, {y}-{m:02d}]")
        st = metagame.ingest_month(conn, y, m, fmt)
        print(f"  source {st['sha'][:8]} @ {st['sha_date']}   unmatched {st['unmatched']}")
        return 0

    if sub == "reresolve":
        # The index improves; the raw names never change. Re-running this after
        # a corpus refresh is how a name that was unknowable becomes a card.
        r = metagame.reresolve(conn)
        print(f"  resolved {r['names_fixed']} previously-unmatched names; "
              f"{r['names_left']} still unknown ({r['slots_left']} slots)")
        # Repointed rows are the half the old line could not report: a row that
        # resolved to the WRONG playable card looks resolved. 333 rows across
        # 332 decks sat on the Mystery Booster `Pick Your Poison` (2026-09-15).
        if r.get("names_repointed"):
            print(f"  repointed {r['names_repointed']} onto the right card: "
                  + ", ".join(r["repointed"][:10]))
        for n in r["left"][:20]:
            print(f"    {n}")
        return 0

    if sub == "staples":
        zone = args[1] if len(args) > 1 else "side"
        fmt = args[2] if len(args) > 2 else DEFAULT_FMT
        s = metagame.summary(conn, fmt)
        print(f"{fmt}: {s['events']} events, {s['decks']:,} decks, "
              f"{s['from'][:10] if s['from'] else '?'} .. {s['to'][:10] if s['to'] else '?'}\n")
        rows = metagame.playrate(conn, fmt, zone, limit=20)
        win = {r["name"]: r["share"] for r in
               metagame.playrate(conn, fmt, zone, limit=200, winners_only=True)}
        print(f"  {'share':>6} {'winners':>8}  card                            copies")
        for r in rows:
            w = win.get(r["name"])
            delta = f"{w:7.1%}" if w is not None else "      -"
            print(f"  {r['share']:6.1%} {delta:>8}  {r['name'][:30]:<30}  {r['avg_copies']}x")
        return 0

    if sub == "classify":
        from . import archetypes as A
        fmt = args[1] if len(args) > 1 else DEFAULT_FMT
        defs, sha = A.fetch(fmt.capitalize())
        A.store(conn, defs, sha, fmt)
        from .scryfall import log as _log, _now
        _started = _now()
        st = A.classify_all(conn, fmt)
        _log(conn, f"archetypes:{fmt}", "classify", None,
             sum(st.values()), _started)
        tot = sum(st.values()) or 1
        print(f"  {len(defs)} definitions @ {sha[:8]}")
        for k in ("archetype", "fallback", "unmatched"):
            print(f"  {k:<11} {st[k]:>6,}  {st[k]/tot:6.1%}")
        return 0

    if sub == "archetypes":
        from . import archetypes as A
        fmt = args[1] if len(args) > 1 else DEFAULT_FMT
        # magic.gg publishes no results, so a Historic deck's wins are NULL,
        # not zero; "0%" down the column would read as every archetype losing.
        scored = conn.execute("""SELECT COUNT(*) FROM meta_deck d
            JOIN meta_event e ON e.id = d.event_id
            WHERE e.format = ? AND d.wins IS NOT NULL""", (fmt,)).fetchone()[0]
        print(f"  {'share':>6} {'decks':>6} {'win%':>6}  archetype")
        for r in A.breakdown(conn, fmt, limit=20):
            wr = (f"{r['winning'] / r['decks']:6.0%}" if scored and r["decks"]
                  else f"{'-':>6}")
            print(f"  {r['share']:6.1%} {r['decks']:>6} {wr} {MARK.get(r['kind'], ' ')}"
                  f" {r['archetype'][:42]}")
        print("\n  ~ colour fallback (similarity bucket)   ? unclassified")
        return 0

    if sub == "verify":
        fmt = args[1] if len(args) > 1 else DEFAULT_FMT
        v = metagame.verify(conn, fmt)
        print(f"  {v['primary_reachable']}/{v['checked']} sampled events confirmed "
              f"against mtgo.com (the primary source)\n")
        for e in v["events"]:
            ok = "OK " if e["primary_status"] == 200 else f"{e['primary_status']}"
            print(f"   [{ok}] {e['event'][:44]:<44} {e['decks_held']} decks held")
        return 0

    st = metagame.staleness(conn)
    print(f"  events held   : {st['events']}")
    print(f"  newest event  : {st['newest_event']}")
    print(f"  last ingest   : {st['last_ingest']}")
    print(f"  upstream head : {st['upstream_sha'][:8] if st['upstream_sha'] else '?'}"
          f" @ {st['upstream_date']}")
    return 0


def _meta_ingest_target(args) -> tuple[int, int, str]:
    """(year, month, format) for `meta ingest [YYYY MM] [format]`.

    No date means the CURRENT month, so a scheduled job can be written once
    instead of being rewritten every time the month rolls over -- which is
    the failure mode of every cron line that hardcodes a date. One parse,
    because `_job_source` must name the same format the ingest logs under.
    """
    if len(args) > 2 and args[1].isdigit() and args[2].isdigit():
        return int(args[1]), int(args[2]), (args[3] if len(args) > 3 else DEFAULT_FMT)
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    return now.year, now.month, (args[1] if len(args) > 1 else DEFAULT_FMT)


MARK = {"archetype": " ", "fallback": "~", "unmatched": "?"}


def _sideboard(args):
    from . import sideboard as S
    # The corpus as `main`, like `_meta`: every query here is the tournament
    # field (`meta_*`), the card table and the annotations -- no member table.
    # `db.connect()` made it refuse outright once a second member file
    # existed (2026-11-17), the same family as the cron outage.
    conn = db.connect_corpus()
    sub = args[0] if args else "field"
    rest = args[1:]

    def _named(argv):
        """(archetype, format) from `<name...> [format]`.

        Archetype names carry spaces (`Boros Energy`), so an unquoted name
        arrives as several argv entries. A trailing token is only taken as the
        format when the name resolves without it.
        """
        if not argv:
            return None, DEFAULT_FMT
        if len(argv) > 1:
            head, tail = " ".join(argv[:-1]), argv[-1]
            if S.resolve(conn, head, tail)[0]:
                return head, tail
        return " ".join(argv), DEFAULT_FMT

    if sub == "field":
        fmt = rest[0] if rest else DEFAULT_FMT
        rows = S.field_weights(conn, fmt, limit=15)
        if not rows:
            print(f"  no {fmt} decks classified — run `decksmith meta classify {fmt}`")
            return 1
        held = sum(a["decks"] for a in S.archetypes(conn, fmt))
        print(f"  {fmt}: {held:,} classified decks, top {len(rows)} of the field\n")
        print(f"  {'share':>6} {'decks':>6}   archetype")
        for r in rows:
            print(f"  {r['share']:6.1%} {r['decks']:>6} {MARK[r['kind']]} {r['archetype'][:42]}")
        print("\n  ~ colour fallback (similarity bucket)   ? unclassified, colour only")
        return 0

    if sub == "matchups":
        fmt = rest[0] if rest else DEFAULT_FMT
        m = S.matchup_power(conn, fmt)
        print(f"  {fmt}: {m['matches']:,} matches over {m['pairings']:,} pairings")
        print(f"  largest pairing  : {m['largest_pairing']} matches")
        print(f"  usable           : {'yes' if m['usable'] else 'NO'}")
        print(f"\n  {m['note']}")
        return 0

    if sub in ("profile", "lift"):
        name, fmt = _named(rest)
        if not name:
            print(f"usage: decksmith sideboard {sub} <archetype> [format]")
            return 1
        exact, near = S.resolve(conn, name, fmt)
        if not exact:
            print(f"  no {fmt} archetype {name!r}")
            if near:
                print("  did you mean: " + ", ".join(near))
            else:
                print("  `decksmith sideboard field` lists the top of the field")
            return 1
        kind = next(a["kind"] for a in S.archetypes(conn, fmt) if a["archetype"] == exact)
        tag = {"fallback": "  ~ colour fallback, not a matched definition",
               "unmatched": "  ? unclassified", "archetype": ""}[kind]
        if kind != "archetype":
            # `lift` controls for archetype by comparing within one. A bucket
            # holding every Dune deck that matched no definition holds nothing
            # but a colour identity, so the control is not doing its job.
            print(f"  NOTE: {exact!r} is a colour bucket, not a matched archetype —"
                  "\n  decks in it share only a colour identity, so comparing"
                  "\n  within it does not hold strategy constant.\n")

        if sub == "profile":
            p = S.profile(conn, exact, fmt)
            print(f"  {exact} — {p['decks']} decks{tag}")
            if not p["reliable"]:
                print(f"  under the {S.MIN_DECKS}-deck floor: this is anecdote, not a profile")
            if not p["cards"]:
                print("  no sideboard cards recorded"); return 0
            print(f"\n  {'share':>6} {'copies':>7}  card")
            for c in p["cards"]:
                print(f"  {c['share']:6.1%} {c['avg_copies']:>6.2f}x  {c['name'][:40]}")
            print("\n  share = decks of this archetype running the card at all;"
                  "\n  copies = average number run BY THOSE DECKS, not by the field")
            return 0

        l = S.lift(conn, exact, fmt)
        if not l["reliable"]:
            print(f"  {exact} — {l['note']}, under the {S.MIN_DECKS}-deck floor")
            return 1
        print(f"  {exact} — {l['decks']} decks with recorded results{tag}")
        print(f"  baseline match win rate {l['baseline_wr']:.1%}")
        if not l["cards"]:
            print(f"\n  no card is run by between {S.MIN_CARD_DECKS} and all "
                  f"{l['decks']} of them — nothing to compare")
            return 0
        print(f"\n  {'lift':>7} {'with':>6} {'without':>8} {'decks':>6}  card")
        for c in l["cards"]:
            print(f"  {c['lift']*100:>+5.1f}pp {c['wr_with']:6.1%} {c['wr_without']:>8.1%} "
                  f"{c['decks_with']:>6}  {c['name'][:34]}")
        print(f"\n  Lift is in points of match win rate, and it is correlational: the"
              f"\n  floor is {S.MIN_CARD_DECKS} decks, so a top row can rest on a dozen, and a deck"
              "\n  that runs a card is not the same deck without it.")
        return 0

    if sub == "demand":
        fmt = rest[0] if rest else DEFAULT_FMT
        d = S.role_demand(conn, fmt)
        if not d["slots"]:
            print(f"  no {fmt} sideboard data"); return 1
        print(f"  {fmt}: {d['slots']:,} sideboard slots, {d['coverage']:.0%} of them "
              f"on annotated cards\n")
        print(f"  {'share':>6} {'slots':>6}  role")
        for r in d["roles"]:
            print(f"  {r['share']:6.1%} {r['slots']:>6}  {r['role']}")
        print("\n  Share of SLOTS, so four Leylines count four times. A card with"
              "\n  three roles is counted under each — the column does not sum to 100%.")
        if d["coverage"] < 0.9:
            print(f"\n  WARNING: {1-d['coverage']:.0%} of slots are on unannotated cards,"
                  "\n  which contribute to no role. Every number above is a floor.")
        return 0

    if sub == "plan":
        if not rest:
            print("usage: decksmith sideboard plan <colors> [format]   e.g. plan UB")
            return 1
        colors, fmt = rest[0], (rest[1] if len(rest) > 1 else DEFAULT_FMT)
        p = S.plan(conn, colors, fmt)
        if not p["groups"]:
            print(f"  nothing castable in {p['colors']}"); return 1
        print(f"  {p['format']} sideboard for {p['colors']} — what the field's "
              f"sideboards are FOR,\n  and what you can cast against it\n")
        for g in p["groups"]:
            print(f"  {g['share']:5.1%} of field sideboard slots — {g['role']}")
            for c in g["cards"]:
                print(f"        {c['name'][:38]:<38} {c['slots']:>6} slots")
        print("\n  A reading of the metagame, not a solved sideboard: nothing here has"
              "\n  seen your deck, so it cannot know which of these you already answer.")
        return 0

    print(f"unknown sideboard subcommand {sub!r}\n"
          "  field | profile <archetype> | lift <archetype> | matchups\n"
          "  demand | plan <colors>")
    return 1


def _tailnet_ip(wait: float = 0.0):
    """This host's Tailscale address, or None if Tailscale is not up.

    Binding the tailnet interface rather than 0.0.0.0 is the point. Pages sit
    behind a sign-in since 2026-09-15, but sign-up is open, so the interface
    still decides who can make an account -- and passwords travel as plain HTTP,
    which the tailnet encrypts and a LAN does not.

    `wait` matters at boot. Started by systemd, this races tailscaled -- and
    losing the race means silently binding loopback and looking like a dead
    deploy, which is the exact failure this function exists to prevent.
    """
    import subprocess
    import time
    deadline = time.monotonic() + wait
    while True:
        try:
            out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True,
                                 text=True, timeout=5)
            ip = out.stdout.strip().splitlines()
            if out.returncode == 0 and ip:
                return ip[0].strip()
        except (OSError, subprocess.SubprocessError):
            pass
        if time.monotonic() >= deadline:
            return None
        time.sleep(2)


# Where `annotations export` writes when not told. ABSOLUTE, under the data
# directory, for two reasons that both bit: the old default was the relative
# `data/annotations.json.gz`, which inside a container resolves against the
# working directory -- the image's filesystem, discarded on the next build --
# and on the host it is the GIT-TRACKED copy (ends at v15), so a routine backup
# would have rewritten a committed file. Measured 2026-09-15: the active
# annotations were v18 and existed in no backup at all until a by-hand export
# (149,035 rows, 21 versions). The weekly crontab line writes exactly here.
ANNOTATIONS_BACKUP = db.DB_DIR / "backup" / "annotations-latest.json.gz"


def _annotations(args):
    """Back up or restore the one thing in the corpus that ingest cannot rebuild."""
    from . import annotate
    what = args[0] if args else ""
    if what == "export":
        path = Path(args[1]) if len(args) > 1 else ANNOTATIONS_BACKUP
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written to a sibling and renamed: the scheduled export OVERWRITES the
        # one "latest" copy, and a run killed halfway (a deploy recreating
        # `cron`) must not leave a truncated file where the good one was.
        # The `.gz` stays last so `export_annotations` still compresses.
        tmp = path.with_name(f".{path.name}.part"
                             + (".gz" if path.name.endswith(".gz") else ""))
        r = annotate.export_annotations(db.connect_corpus(), tmp)
        if not r["rows"]:
            # An empty table is the moment a backup matters most. Exporting it
            # would replace the last good copy with nothing.
            tmp.unlink(missing_ok=True)
            print(f"REFUSED: card_predicate is empty -- {path} left as it was",
                  file=sys.stderr)
            return 1
        os.replace(tmp, path)
        print(f"wrote {r['rows']:,} rows (versions {r['versions']}) -> {path}")
        return 0
    if what == "ship":
        from . import annotation_snapshot as AS
        try:
            r = AS.ship(db.connect_corpus(), Path(args[1]) if len(args) > 1 else None)
        except ValueError as e:
            print(f"REFUSED: {e}", file=sys.stderr)
            return 1
        print(f"wrote {r['rows']:,} rows -> {r['path']}\n"
              f"  hand baseline v{r['baseline']}: {r['cards'][r['baseline']]:,} cards; "
              f"active pass v{r['active']}: {r['cards'][r['active']]:,} cards"
              + (f"\n  left out {r['retired_rows']:,} rows on retired cards"
                 if r["retired_rows"] else ""))
        return 0
    if what == "import":
        if len(args) < 2:
            print("usage: decksmith annotations import <file>")
            return 1
        # `annotation_snapshot.restore`, not `annotate.import_annotations`: one
        # row on a card this corpus lacks made the old import load NOTHING
        # (the shipped snapshot's 5 retired `A-` rows, 2026-12-10).
        from . import annotation_snapshot as AS
        try:
            r = AS.restore(db.connect_corpus(), args[1])
        except ValueError as e:
            print(f"REFUSED: {e}", file=sys.stderr)
            return 1
        print(f"restored {r['rows']:,} rows (versions {r['versions']})"
              + (f"; skipped {r['skipped']:,} rows on {r['skipped_cards']:,} cards this "
                 "corpus does not have (retired, or newer than its card data)"
                 if r["skipped"] else ""))
        return 0
    print("usage: decksmith annotations [export [file] | ship [file] | import <file>]")
    return 1


def _serve(args):
    """Run the web app, on the tailnet interface by default."""
    try:
        import uvicorn
    except ImportError:
        print("the web adapter needs its own deps:\n"
              "  .venv/bin/pip install -r requirements-web.txt")
        return 1
    port = int(args[1]) if len(args) > 1 else 8811
    if args:
        host = args[0]
    else:
        # Defaulting to 127.0.0.1 makes the page unreachable from the tailnet,
        # which looks exactly like a broken deploy. Prefer the Tailscale
        # address, and say which one was chosen rather than leaving it implied.
        host = _tailnet_ip(wait=float(os.environ.get("DECKSMITH_TAILNET_WAIT", "0"))) or "127.0.0.1"
        if host == "127.0.0.1":
            print("tailscale not detected — binding loopback only, so this will "
                  "NOT be reachable from other devices")
    print(f"decksmith on http://{host}:{port}  (users: {', '.join(db.users())})")
    uvicorn.run("web.app:app", host=host, port=port, log_level="info")
    return 0


def _read_password(prompt: str = "password: ") -> str:
    """Asked twice at a terminal; one line from stdin otherwise, so a script can
    pipe it (`printf '%s\\n' "$PW" | decksmith user passwd pod`)."""
    import getpass
    if not sys.stdin.isatty():
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass(prompt)
    if getpass.getpass("again: ") != first:
        raise SystemExit("the two passwords did not match -- nothing changed")
    return first


def _user(args):
    """Users are files. Adding one is a file; deleting one is `rm`.

    Passwords and the admin flag live in that file's `user_meta` (see auth.py),
    so the file is still the whole account."""
    from . import auth
    what = args[0] if args else "list"
    if what == "list":
        current = db.users()
        if not current:
            print(f"no users under {db.USERS_DIR}\n  create one: decksmith user add <name>")
            return 0
        for name in current:
            p = db.user_path(name)
            conn = db.connect(name)
            n = conn.execute("SELECT COUNT(*) FROM deck").fetchone()[0]
            flags = ", ".join(f for f, on in (("admin", auth.is_admin(conn)),
                                              ("NO PASSWORD", not auth.has_password(conn)))
                              if on)
            print(f"  {name:<16} {n:>3} decks   {p.stat().st_size/1024:>8.0f} KB   "
                  f"{p}{f'   [{flags}]' if flags else ''}")
        return 0
    if what == "add":
        if len(args) < 2:
            print("usage: decksmith user add <name>"); return 1
        name = auth.normalise(args[1])
        path = db.create_user(name)
        print(f"created {name} -> {path}")
        try:
            auth.set_password(db.connect(name), _read_password())
            print("  password set")
        except (auth.AuthError, SystemExit) as e:
            print(f"  no password set ({e}) -- this account cannot sign in until:\n"
                  f"  decksmith user passwd {name}")
        print(f"  import a collection: decksmith --user {name} import <manabox.csv>")
        return 0
    if what == "passwd":
        if len(args) < 2:
            print("usage: decksmith user passwd <name>"); return 1
        conn = db.connect(args[1])            # refuses an unknown name
        try:
            auth.set_password(conn, _read_password(f"new password for {args[1]}: "))
        except auth.AuthError as e:
            print(f"not changed: {e}"); return 1
        print(f"password set for {args[1]} -- every other device is signed out")
        return 0
    if what == "admin":
        if len(args) < 2:
            print("usage: decksmith user admin <name> [off]"); return 1
        on = not (len(args) > 2 and args[2] == "off")
        auth.set_admin(db.connect(args[1]), on)
        print(f"{args[1]} is {'now' if on else 'no longer'} an admin")
        return 0
    print("usage: decksmith user [list | add <name> | passwd <name> | admin <name> [off]]")
    return 1


def _arena(args):
    """`arena add <folder or files>...`: MTGA logs from the command line,
    through exactly the path the web upload takes (`arenalog.upload`). Built
    for plans/game-memory.md B1's backfill: the 10/16 and 11/15 logs in
    `data/raw/arena/` predate game records.

    One upload per FOLDER. A folder is one copy of MTGA's log folder, and two
    of them each hold a `Player.log`, which `arenalog.parse` tells apart by
    file NAME only: read together, a match completed in one could not be told
    from a repeat in the other. Loose files count as one folder."""
    from . import gamenotes
    if args[:1] == ["recount"]:
        # Nightly from cron (game-memory D35), for every member: a note's count
        # moves when games arrive, and an upload already re-counts; this is the
        # belt for one that failed, and for a query the record outgrew.
        for user in db.users():
            r = gamenotes.recount_member(user)
            if r["notes"]:
                print(f"{user}: {r['notes']} notes re-counted, {r['failed']} failed", flush=True)
        return 0
    if len(args) < 2 or args[0] != "add":
        print("usage: decksmith arena add <folder or Player.log>... | arena recount"); return 1
    from . import arenalog
    groups: dict[str, list[Path]] = {}
    for a in args[1:]:
        p = Path(a)
        if p.is_dir():
            groups[str(p)] = sorted(p.glob("*.log"))
        elif p.is_file():
            groups.setdefault("(files)", []).append(p)
        else:
            print(f"no such file or folder: {a}"); return 1
    conn = db.connect()
    for where, paths in groups.items():
        if not paths:
            print(f"{where}: no .log files"); continue
        files = [(f.name, f.read_text(encoding="utf-8", errors="replace")) for f in paths]
        r = arenalog.upload(conn, files)
        print(f"{where}: {r['added']} new, {r['already']} already here, "
              f"{r['recorded']} games recorded turn by turn")
        for w in r["warnings"]:
            print(f"  ! {w}")
        if r["recorded"]:
            c = gamenotes.recount_member(db.resolve_user())
            if c["notes"]:
                print(f"  {c['notes']} notes re-counted, {c['failed']} failed")
    return 0


COMMANDS = {"ingest": _ingest, "import": _import, "arena": _arena, "commander": _commander,
            "decks": _decks, "audit": _audit, "annotate": _annotate,
            "upgrade": _upgrade, "meta": _meta, "sideboard": _sideboard,
            "user": _user, "serve": _serve, "annotations": _annotations,
            "magnitude": _magnitude, "mechanics": _mechanics, "corpus": _corpus}


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    # `--user <name>` anywhere, stripped before dispatch. With one user it is
    # never needed; with two, db.resolve_user() refuses to guess without it.
    if "--user" in argv:
        i = argv.index("--user")
        os.environ["DECKSMITH_USER"] = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__); return 0
    fn = COMMANDS.get(argv[0])
    if not fn:
        print(f"unknown command {argv[0]!r}\n{__doc__}"); return 1
    source = _job_source(argv)
    if source is None:
        return fn(argv[1:])
    from .scryfall import _now
    started = _now()
    try:
        rc = fn(argv[1:])
    except SystemExit as e:
        if e.code not in (None, 0):
            _record_failure(source, argv, started, f"{type(e).__name__}: {e}")
        raise
    except BaseException as e:
        _record_failure(source, argv, started, f"{type(e).__name__}: {e}")
        raise
    if rc:
        _record_failure(source, argv, started, f"exit status {rc}")
    return rc


# What `ingest <what>` logs under: its own name, one `run()` label each.
# `all` is several sources and names none; each of its steps logs its own.
_INGEST_SOURCES = ("oracle", "predicates", "printings", "arena-ids", "arena-db",
                   "precons", "combos", "magnitude", "mechanics")


def _job_source(argv) -> str | None:
    """The `ingest_log` source a corpus-writing command logs under, or None.

    Every crontab job but the per-member two (`arena recount`, `audit
    --stale`) and `annotations export` maps to the source the Corpus page
    shows, so `_record_failure` can put a failed run where it will be seen.
    `meta classify historic` is refused by design and maps to nothing: a
    `failed` row would add an `archetypes:historic` source that never runs.
    """
    cmd, rest = argv[0], argv[1:]
    if cmd == "ingest":
        what = [a for a in rest if a != "--force"]
        what = what[0] if what else "all"
        return what if what in _INGEST_SOURCES else None
    if cmd == "meta" and rest[:1] == ["ingest"]:
        if "historic" in rest[1:]:
            return "metagame:historic"
        return f"metagame:{_meta_ingest_target(rest)[2]}"
    if cmd == "meta" and rest[:1] == ["classify"]:
        fmt = rest[1] if len(rest) > 1 else DEFAULT_FMT
        return None if fmt == "historic" else f"archetypes:{fmt}"
    return None


def _record_failure(source: str, argv, started: str, why: str) -> None:
    """A `failed` `ingest_log` row for a corpus job that did not finish,
    unless the job already wrote one for its source this run.

    **Why.** `meta ingest modern` and three sibling jobs died on
    `resolve_user()` before connecting, from 2026-11-18 to 11-20, and wrote
    nothing. The Corpus page reads `ingest_log` alone, so it showed the
    metagame as current: `freshness()` kept the 11-17 `ok` row as the
    latest attempt and would not have called it stale until day three, and
    `cron_health()` stayed green because oracle and printings still ran.
    A `failed` row as the latest attempt is what the page already prints as
    "The last update didn't finish", from the next page load. Status only:
    nothing here moves `last` or `audit.last_ingest`, which read `ok` rows,
    so a failure can never mark findings stale.

    A source whose step logged its own failure (`_ingest.run`, `magicgg`)
    is left alone: that row carries the better reason. Best-effort: if the
    corpus cannot be opened either, the exit code and the traceback are
    still the job's, and this says why no row was written.
    """
    from . import scryfall
    try:
        conn = db.connect_corpus()
        try:
            got = [r[0] for r in conn.execute(
                "SELECT DISTINCT source FROM ingest_log WHERE status='failed'"
                " AND finished_at >= ?", (started,))]
            if source in got:
                return
            also = f" (failed: {', '.join(got)})" if got else ""
            scryfall.log(conn, source, f"{' '.join(argv)} -- {why}{also}"[:500],
                         None, None, started, "failed")
        finally:
            conn.close()
    except Exception as e:
        print(f"[ingest_log] could not record that {source} failed: {e}",
              file=sys.stderr)
