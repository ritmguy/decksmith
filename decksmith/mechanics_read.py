"""Our own mechanics reading pass: `card_mechanic` facts for cards magic.db never read.

**Why it exists** (plans/brew.md D17, D18). `magic.db` is a frozen snapshot
that ends 2026-09-11, so nothing printed after it has a single mechanic fact:
on 2026-10-08 that was all 266 cards of Reality Fracture and its 18 Commander
cards, The Theorist, Jace Beleren among them. Measured the same day, 549
playable cards had no reading at all -- 284 printed after the snapshot, and
265 older ones the file never covered (201 from The Hobbit and its Commander
decks, ~45 Alchemy and `A-` rebalances, a few meld halves and name
collisions). Unread is not "no facts": `themes()` counts them as unread, and
Brew's `card()` says `read: false`. This pass reads them.

**What it writes.** The model reads oracle text (faces filled in by
`annotate.fetch_cards`, so a double-faced card is not sent blind) and answers
in `card_mechanic`'s OWN vocabulary -- side, subject, how, broad, shared --
not an imitation of magic.db's JSON (D18). Rows carry `source =
'whetstone:<model>'` and a `_read` marker per card, so "read, nothing to say"
and "never read" stay different, exactly as magic.db's rows do.

**Validated, never trusted.** The answer is strict JSON (`output_config`
json_schema, as annotate does), and every fact is then checked against the
vocabulary: an unknown subject, a `how` that is not one of its side's, or an
index outside the request is DROPPED and COUNTED, never stored. The counts
are the first thing a calibration report shows, because a subject the model
keeps reaching for ("energy") is a gap in the vocabulary, not noise.

**Checked against magic.db before it is trusted**, the way annotate is
checked against its eval set: `calibrate` reads a sample of cards magic.db
DID read and reports agreement per side and per subject. There is no pass
mark in code. Chris decides whether to trust it. Calibration facts are never
imported; they live in a report file.

**One card, one reader.** `card_mechanic`'s primary key has no `source`, so
two readings of one card would replace each other where they collide and sit
side by side where they do not. This pass never writes a card another source
has read, and `mechanics.import_from` skips cards this pass has read. Neither
import deletes the other's rows.

**D29's lesson.** annotate wrote its request-to-card mapping under
`ROOT/data/raw`, which is `/app/data/raw` in the container and not writable,
so a paid batch (`msgbatch_019fMM7kK7xW2RmF8hpZpbXv`) was stranded until its
mapping was rebuilt by hand. Here the mapping goes under `scryfall.RAW_DIR`
(`DECKSMITH_RAW`, `/data/raw` in the container), and it is written BEFORE the
batch is created: an unwritable directory fails with nothing spent.

Model `claude-opus-5` (`annotate.MODEL`) through the Batches API at 50%.
`scripts/mechanics_read.py` is the command line.
"""
from __future__ import annotations

import json
import os
import random
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import annotate, db, mechanics, scryfall
from .mechanics import GIVES, HOSTILE, READ, WANTS, Fact
from .names import _NOT_PLAYABLE

MODEL = annotate.MODEL
PREFIX = "whetstone:"
MAGIC_DB = db.DB_DIR / "magic.db"

# Same chunk as annotate: 20 cards is a request the model answers by index
# without losing its place, and small enough that one malformed answer costs
# twenty cards, not two hundred.
CARDS_PER_REQUEST = 20
# Adaptive thinking is on by default on opus-5 and counts against this. 16k is
# the non-streaming ceiling the API guidance gives; a truncated answer is
# invalid JSON and loses the whole request, so there is no saving in going low.
MAX_TOKENS = 16000
# annotate runs roles at "low". Reading WHOSE permanents an effect touches is
# the hard part of this vocabulary (the first live magic.db run told a Meren
# deck its own Living Death sweeps its graveyard), so this starts at medium.
# The calibration batch is where to settle it, by measurement.
EFFORT = os.environ.get("DECKSMITH_MECHANICS_EFFORT", "medium")
# Output tokens per card for `estimate`, thinking included. AN ASSUMPTION:
# the FRA role batch (253 cards, ~$0.29 at batch prices) implies ~55 per card
# for roles at effort low; facts are wordier and medium thinks more, so this
# is ~4x that. `collect` prints the real usage -- the calibration batch
# measures it before the real run is submitted.
OUT_PER_CARD = 250

# The calibration sample: a seeded random draw from cards magic.db read, then
# topped up so every mechanic has at least PER_SUBJECT cards where magic.db
# says something about it. Draw-matters, at 132 payoffs in 34,000 cards,
# would otherwise appear two or three times.
CALIBRATION_N = 200
PER_SUBJECT = 12
SEED = 20261008

HOWS: dict[str, tuple[str, ...]] = {
    WANTS: ("trigger", "scales", "condition", "cost", "recursion", "tutor", "supports",
            "keyword"),
    GIVES: ("makes", "fills", "produces", "keyword"),
    HOSTILE: ("answers", "sweeps"),
}
MECHANICS = tuple(mechanics.MECHANIC_LABELS)

# Cards worth reading: a real card (not a token, emblem or art card) that is
# legal or restricted somewhere. A card banned everywhere is a curiosity.
_NP = ",".join(f"'{x}'" for x in _NOT_PLAYABLE)
PLAYABLE = (f"layout NOT IN ({_NP}) AND oracle_id IN (SELECT oracle_id FROM legality"
            " WHERE status IN ('legal','restricted'))")
UNREAD = f"oracle_id NOT IN (SELECT oracle_id FROM card_mechanic WHERE side = '{READ}')"
_MAGIC_READ = (f"oracle_id IN (SELECT oracle_id FROM card_mechanic WHERE side = '{READ}'"
               " AND source LIKE 'magic.db:%')")


def source(model: str = MODEL) -> str:
    return PREFIX + model


# --------------------------------------------------------------- vocabulary

def subjects(conn: sqlite3.Connection) -> frozenset[str]:
    """Every subject the engine can read: the twelve mechanics, the type words
    `mechanics` knows, and the creature subtypes of THIS corpus. Anything else
    the model says is dropped, because nothing downstream could match it."""
    vocab = mechanics.vocabulary(conn)
    types = (set(mechanics._GROUP_OF) | set(mechanics._SUPERTYPES)) - mechanics.NOT_SUBJECTS
    return frozenset(set(MECHANICS) | types | {t.lower() for t in vocab.tribes})


def _subject(raw, allowed: frozenset[str]) -> str | None:
    """Lower case and singular, as the table stores it; "Zombies" and "Elves"
    are the same subject as "zombie" and "elf". Nothing looser than that: a
    near miss ("+1/+1 counters", "blink") is a vocabulary gap to count."""
    s = str(raw or "").strip().lower()
    for cand in (s, mechanics._PLURAL.get(s), s[:-1], s[:-2]):
        if cand and cand in allowed:
            return cand
    # The two mechanics whose names are plural: "token", "counter".
    return s + "s" if s + "s" in MECHANICS else None


# ------------------------------------------------------------------ prompt

_MECH_DEFS = """\
- graveyard: wants recursion (returns or casts cards from YOUR graveyard), scales \
(counts cards in it), cost (exiles cards from your graveyard as a cost), keyword \
(flashback, dredge, escape, delve, unearth, embalm, eternalize, jump-start, \
disturb, retrace, aftermath, encore, scavenge, recover). gives fills (you mill or \
surveil, "target player mills", you discard ANOTHER card as a cost; cycling and \
channel discard the card itself and fill nothing). hostile answers (exiles a \
target player's or opponents' graveyard), sweeps (exiles all graveyards).
- death: your other creatures dying. wants trigger ("whenever another creature \
you control dies", "whenever a creature dies"; never "when this creature dies"). \
gives produces (a repeatable way to sacrifice OTHER creatures, e.g. "Sacrifice a \
creature:", or an effect that makes you sacrifice creatures).
- sacrifice: wants trigger ("whenever you sacrifice"). gives produces (you \
sacrifice something, as a cost or an effect, the card itself included).
- lifegain: wants trigger ("whenever you gain life"). gives produces (you gain \
life), keyword (lifelink).
- landfall: wants trigger (a land entering under your control). gives produces \
(extra land plays; lands put onto the battlefield from library, hand or \
graveyard, as Cultivate and fetch lands do).
- spellcast: wants trigger ("whenever you cast a noncreature / instant or \
sorcery spell"; not creature spells, not a named type such as Aura or historic).
- tokens: creature tokens, going wide. wants supports ("creature tokens you \
control get +1/+1"), scales ("for each creature you control"), keyword \
(convoke). gives makes (creates creature tokens with power and toughness; NOT \
Treasure, Food, Clue, Blood or Map). hostile sweeps ("destroy all tokens").
- counters: +1/+1 counters only (not -1/-1, loyalty, experience, oil). gives \
produces (puts +1/+1 counters on your creatures; proliferate), keyword (modular, \
graft, evolve, adapt, outlast, bolster, support, mentor, training, renown, \
undying, reinforce, monstrosity, unleash, riot, backup, fabricate). wants \
supports ("if one or more +1/+1 counters would be put"; proliferate), trigger.
- etb: blink. wants supports (exiles YOUR permanent and returns it, as \
Ephemerate does; enter triggers "trigger an additional time"). gives produces \
(a nonland PERMANENT with its own "when this enters" trigger; instants, \
sorceries and lands never give etb).
- discard: your own discards. wants trigger ("whenever you discard", "cycle or \
discard"), keyword (madness). gives produces (you discard another card, as a \
cost or an effect). An opponent discarding (Megrim) is no fact.
- attack: wants trigger (attack triggers and combat-damage-to-a-player \
triggers, the card's own included). gives produces (additional combat phases).
- draw: YOUR card draws. wants trigger ("whenever you draw a card", "whenever \
you draw your second card each turn", on anyone's turn; "whenever a player \
draws" only when it rewards you), scales ("for each card you've drawn this \
turn"), condition ("as long as you've drawn two or more cards this turn"), \
supports ("if you would draw a card, draw two instead"). gives produces ONLY \
for extra or repeated draws: two or more cards at once (Divination, a wheel, \
"draw X"), or a draw on an ability that fires again and again (an activated \
ability that does not sacrifice or discard the card itself; a trigger other \
than the card's own enters/dies/leaves, such as Rhystic Study, Phyrexian Arena \
or "at the beginning of each opponent's draw step, you draw a card"). A single \
draw that happens once (Opt, Ponder, "when this enters, draw a card", Mind \
Stone) gives nothing. An OPPONENT's draws (Sheoldred's "whenever an opponent \
draws") are not yours: no fact."""

SYSTEM = f"""You read Magic: The Gathering cards for a deck-analysis engine. From \
oracle text alone, record what each card WANTS, GIVES and is HOSTILE to, in the \
engine's closed vocabulary. Anything outside the vocabulary is thrown away.

A fact is {{side, subject, how, broad, shared}}.

SIDES
- wants: the card is better the more of `subject` its controller has or does.
- gives: the card supplies `subject` to its controller.
- hostile: the card acts against `subject` across the table.

HOW, by side (exactly these words)
- wants: trigger (a when/whenever clause names it), scales (an amount counts \
it: "for each", "equal to the number of"), condition ("as long as", "if you \
control"), cost (paid with it: "Sacrifice an artifact:"), recursion (returns or \
casts it from your graveyard), tutor (searches your library for it), supports \
(affects or improves it: "artifact creatures you control get +1/+1"), keyword \
(a keyword ability: affinity for artifacts, improvise).
- gives: makes (creates a token that is it), fills (puts cards into your \
graveyard), produces (makes the event happen), keyword (a keyword that supplies \
it: lifelink, evolve).
- hostile: answers (opponents' or a target's only: "destroy target artifact"), \
sweeps (everyone's, yours included: "destroy all artifacts").

SUBJECTS
Mechanics, exactly these twelve words:
{_MECH_DEFS}

Types: the card types artifact, enchantment, instant, sorcery, planeswalker, \
battle; the supertypes legendary and snow; noncreature subtypes (equipment, \
aura, vehicle, saga, treasure, food, clue, shrine, class, ...); creature \
subtypes (zombie, elf, wizard, ...). Lower case, singular. NEVER creature, \
land, or a land type (forest, gate, desert): nearly every card names one.
A type word's `how` is where it sits: "whenever you cast an artifact spell" is \
wants artifact trigger; "Sacrifice an artifact:" wants artifact cost; "for each \
artifact you control" wants artifact scales; "return target artifact card from \
your graveyard" wants artifact recursion; "search your library for an \
Equipment card" wants equipment tutor; "other Zombies you control get +1/+1" \
wants zombie supports; "create a Treasure token" gives artifact makes AND gives \
treasure makes; "create a 2/2 black Zombie creature token" gives zombie makes \
AND gives tokens makes; "destroy target artifact" hostile artifact answers; \
"destroy all artifacts" hostile artifact sweeps.
"historic" means artifact, legendary and saga: three facts, each shared.

broad = true when one reference lists two or more of the GENERIC types \
artifact, enchantment, creature, land, planeswalker, battle ("sacrifice an \
artifact or creature", "artifact or enchantment"). "Artifact creature" is one \
thing; "instant or sorcery" is one idea; a list of subtypes ("Aura, Equipment, \
or Vehicle") is narrow. All three: broad = false.
shared = true on each subject when one reference offers alternatives ("Aura, \
Equipment, or Vehicle", "instant or sorcery", historic). "Elf Warriors" is one \
compound, not alternatives. Mechanic facts are never broad or shared.

RULES
- The card itself is not a subject: "this artifact", "this creature" and "~" \
are the card. Its own types are not facts.
- "non-" words are not references: "nonartifact", "non-Zombie".
- Protection or hexproof from something is not wanting it.
- Read WHOSE. What an opponent gets or does is never your want or give: \
Forbidden Orchard's Spirit is theirs, Megrim's trigger is theirs.
- An exile that comes straight back is not hostile: Living Death ("each player \
exiles ... then puts the exiled cards onto the battlefield") wants graveyard \
recursion.
- Each (side, subject, how) at most once per card. Most cards have zero to \
three facts. A card with nothing to say gets an empty list.
- A double-faced or split card shows its faces separated by "//": read every \
face as one card.
- Return one entry per input index."""

SCHEMA = {
    "type": "object",
    "properties": {"cards": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "index": {"type": "integer"},
            "facts": {"type": "array", "items": {
                "type": "object",
                # `side` is an enum because a model must never write `_read`.
                # `subject` and `how` are free strings ON PURPOSE: an enum would
                # force a near miss onto the nearest legal word, and the drop
                # count is how a gap in the vocabulary shows itself.
                "properties": {"side": {"type": "string", "enum": list(HOWS)},
                               "subject": {"type": "string"},
                               "how": {"type": "string"},
                               "broad": {"type": "boolean"},
                               "shared": {"type": "boolean"}},
                "required": ["side", "subject", "how", "broad", "shared"],
                "additionalProperties": False}}},
        "required": ["index", "facts"],
        "additionalProperties": False}}},
    "required": ["cards"],
    "additionalProperties": False,
}


def _body(batch: list[dict]) -> str:
    return "\n".join(annotate.card_block(i, r) for i, r in enumerate(batch))


def _params(batch: list[dict], model: str = MODEL) -> dict:
    return {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM,
        "output_config": {"effort": EFFORT,
                          "format": {"type": "json_schema", "schema": SCHEMA}},
        "messages": [{"role": "user",
                      "content": f"Read these cards:\n\n{_body(batch)}"}],
    }


# ------------------------------------------------------------------ scopes

def _fetch(conn: sqlite3.Connection, where: str, params: tuple = ()) -> list[dict]:
    """`annotate.fetch_cards`, which fills in the faces of double-faced and
    split cards, on any connection: it indexes rows by name, so it needs
    `sqlite3.Row`, which `db` connections have and a read-only one may not."""
    before = conn.row_factory
    conn.row_factory = sqlite3.Row
    try:
        return annotate.fetch_cards(conn, where, params)
    finally:
        conn.row_factory = before


def scope(conn: sqlite3.Connection) -> list[dict]:
    """Every playable card NOTHING has read yet -- not magic.db and not an
    earlier run of this pass, so a second run never pays for a card twice."""
    return _fetch(conn, f"{PLAYABLE} AND {UNREAD}")


def reference(conn: sqlite3.Connection, oids: set[str] | None = None,
              path: str | Path = MAGIC_DB) -> dict[str, set[Fact]]:
    """magic.db's reading of each card, the yardstick for calibration.

    Read FROM THE FILE through `mechanics.read`, the same function the import
    uses, so a mapping added since the last `ingest mechanics` (draw, on
    2026-10-08) is in the yardstick. Without the file it falls back to the
    table's magic.db rows.
    """
    path = Path(path)
    out: dict[str, set[Fact]] = {}
    if path.exists():
        idx, vocab = mechanics.name_index(conn), mechanics.vocabulary(conn)
        mag = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            for name, payload in mag.execute(
                    "SELECT card_name, payload FROM card_reading_current"):
                oid = idx.get(name)
                if oid is None or (oids is not None and oid not in oids):
                    continue
                out[oid] = set(mechanics._narrowest(mechanics.read(payload, vocab)))
        finally:
            mag.close()
        return out
    for oid, side, sub, how, broad, shared in conn.execute(
            "SELECT oracle_id, side, subject, how, broad, shared FROM card_mechanic"
            " WHERE source LIKE 'magic.db:%'"):
        if oids is not None and oid not in oids:
            continue
        facts = out.setdefault(oid, set())
        if side != READ:
            facts.add(Fact(side, sub, how, bool(broad), bool(shared)))
    return out


def calibration_sample(conn: sqlite3.Connection, n: int = CALIBRATION_N,
                       per_subject: int = PER_SUBJECT, seed: int = SEED,
                       path: str | Path = MAGIC_DB) -> list[dict]:
    """A seeded sample of playable cards magic.db DID read, topped up so each
    of the twelve mechanics has `per_subject` cards magic.db has a fact on.
    Seeded, so the sample is the same every time it is costed or sent."""
    pool = sorted(o for (o,) in conn.execute(
        f"SELECT oracle_id FROM card WHERE {PLAYABLE} AND {_MAGIC_READ}"))
    ref = reference(conn, set(pool), path)
    rng = random.Random(seed)
    picked = set(rng.sample(pool, min(n, len(pool))))
    for sub in MECHANICS:
        have = [o for o in sorted(picked) if any(f.subject == sub for f in ref.get(o, ()))]
        more = [o for o in pool if o not in picked
                and any(f.subject == sub for f in ref.get(o, ()))]
        rng.shuffle(more)
        picked.update(more[:max(0, per_subject - len(have))])
    ids = sorted(picked)
    if not ids:
        return []
    return _fetch(conn, "oracle_id IN (%s)" % ",".join("?" * len(ids)), tuple(ids))


# ----------------------------------------------------------------- costing

def estimate(rows: list[dict], model: str = MODEL, batch: bool = True) -> dict:
    """annotate.estimate's arithmetic, with the input measured from the real
    rendered requests (4 characters a token) instead of a flat 120 per card,
    and the output at `OUT_PER_CARD`, which is an assumption -- see there."""
    reqs = -(-len(rows) // CARDS_PER_REQUEST)
    sys_tok = len(SYSTEM) // 4
    tin = sum(sys_tok + len(_body(c)) // 4 + 20
              for c in annotate.chunks(rows, CARDS_PER_REQUEST))
    tout = len(rows) * OUT_PER_CARD
    return {"cards": len(rows), "requests": reqs, "in_tokens": tin, "out_tokens": tout,
            "out_per_card": OUT_PER_CARD, "effort": EFFORT, "model": model,
            "usd": _usd(tin, tout, model, batch)}


def _usd(tin: int, tout: int, model: str, batch: bool = True) -> float:
    pin, pout = annotate.PRICES.get(model, annotate.PRICES["claude-opus-5"])
    return round((tin / 1e6 * pin + tout / 1e6 * pout) * (0.5 if batch else 1.0), 2)


# ------------------------------------------------------------------- files

def _raw() -> Path:
    # Read at call time, not import time: the container sets DECKSMITH_RAW and
    # the tests point it at a temporary directory.
    return Path(scryfall.RAW_DIR)


def mapping_path(batch_id: str) -> Path:
    return _raw() / f"mechanics-read-{batch_id}.json"


def results_path(batch_id: str) -> Path:
    return _raw() / f"mechanics-read-{batch_id}.results.json"


def report_path(batch_id: str) -> Path:
    return _raw() / f"mechanics-calibration-{batch_id}.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_text(json.dumps(payload, indent=1))
    tmp.replace(path)


# ----------------------------------------------------------------- submit

def pending_runs() -> list[Path]:
    """Real-pass batches submitted and not yet imported. A second `run
    --submit` while one is pending would pay for the same cards twice, since
    nothing marks them read until the import."""
    out = []
    for p in sorted(_raw().glob("mechanics-read-*.json")):
        if p.name.endswith(".results.json") or "-pending-" in p.name:
            continue
        try:
            m = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if m.get("kind") != "run":
            continue
        res = results_path(m.get("batch_id") or "")
        done = res.exists() and json.loads(res.read_text()).get("imported_at")
        if not done:
            out.append(p)
    return out


def collected_runs() -> list[str]:
    """Batch ids of runs collected and not yet imported, oldest first, so a
    card read twice ends with its newer reading."""
    out = []
    for p in sorted(_raw().glob("mechanics-read-*.results.json"),
                    key=lambda p: p.stat().st_mtime):
        try:
            r = json.loads(p.read_text())
        except (OSError, ValueError):
            continue
        if r.get("kind") == "run" and not r.get("imported_at"):
            out.append(r["batch_id"])
    return out


def submit(rows: list[dict], kind: str, client=None, model: str = MODEL) -> str:
    """Send `rows` as one batch; return its id. `kind` is "run" (facts to
    import) or "calibrate" (facts for a report, never imported).

    The mapping is written BEFORE the batch exists (D29): if the raw directory
    is not writable this raises with nothing spent. After creation it is
    renamed to the batch id; if even that fails, the pending file still holds
    the whole mapping and the error says where.
    """
    if kind not in ("run", "calibrate"):
        raise ValueError(f"kind must be run or calibrate, not {kind!r}")
    reqs, index = [], {}
    for n, batch in enumerate(annotate.chunks(rows, CARDS_PER_REQUEST)):
        cid = f"cards-{n:05d}"
        # NEVER filtered or reordered later: the model answers by index.
        index[cid] = [r["oracle_id"] for r in batch]
        reqs.append({"custom_id": cid, "params": _params(batch, model)})
    mapping = {"model": model, "kind": kind, "effort": EFFORT, "cards": len(rows),
               "submitted_at": _now(), "batch_id": None, "index": index}
    pending = _raw() / f"mechanics-read-pending-{int(time.time() * 1000)}.json"
    _write(pending, mapping)
    b = (client or annotate.client()).messages.batches.create(requests=reqs)
    mapping["batch_id"] = b.id
    try:
        _write(mapping_path(b.id), mapping)
    except OSError as e:
        raise RuntimeError(f"batch {b.id} IS SUBMITTED, but its mapping could not be "
                           f"renamed: it is in {pending}. Rename it to "
                           f"{mapping_path(b.id).name} before collecting.") from e
    pending.unlink(missing_ok=True)
    return b.id


# ----------------------------------------------------------------- collect

def parse(text: str, n: int, allowed: frozenset[str],
          drops: dict[str, Counter]) -> dict[int, list[Fact]]:
    """One response -> {index: [Fact]}, validated against the vocabulary.
    Anything that fails is counted in `drops` ("subject", "how", "index") and
    never returned. Raises ValueError on JSON that is not JSON."""
    data = json.loads(text)
    out: dict[int, list[Fact]] = {}
    for entry in (data.get("cards") or []) if isinstance(data, dict) else []:
        i = entry.get("index") if isinstance(entry, dict) else None
        if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < n:
            drops["index"][repr(i)] += 1
            continue
        facts = out.setdefault(i, [])
        for f in entry.get("facts") or []:
            if not isinstance(f, dict):
                continue
            side = f.get("side")
            how = str(f.get("how") or "").strip().lower()
            if how not in HOWS.get(side, ()):
                drops["how"][f"{side}/{how}"] += 1
                continue
            sub = _subject(f.get("subject"), allowed)
            if sub is None:
                drops["subject"][str(f.get("subject"))] += 1
                continue
            mech = sub in MECHANICS
            facts.append(Fact(side, sub, how, bool(f.get("broad")) and not mech,
                              bool(f.get("shared")) and not mech))
    return out


def _text(msg) -> str | None:
    return next((b.text for b in msg.content if getattr(b, "type", None) == "text"), None)


def collect(conn: sqlite3.Connection, batch_id: str, client=None, wait: bool = True,
            poll: float = 30) -> dict:
    """Fetch a finished batch, validate every fact, and write the results file.
    Writes NOTHING to the database: a run is imported by `import_results`
    once someone has looked at the counts, and a calibration never is."""
    mapping = json.loads(mapping_path(batch_id).read_text())
    c = client or annotate.client()
    while wait:
        b = c.messages.batches.retrieve(batch_id)
        if b.processing_status == "ended":
            break
        print(f"\r  {b.processing_status}: {b.request_counts.processing} processing",
              end="", flush=True)
        time.sleep(poll)
    allowed = subjects(conn)
    drops: dict[str, Counter] = {"subject": Counter(), "how": Counter(), "index": Counter()}
    facts: dict[str, list] = {}
    stats = Counter()
    tin = tout = 0
    for result in c.messages.batches.results(batch_id):
        oids = mapping["index"].get(result.custom_id)
        if oids is None or result.result.type != "succeeded":
            stats["errored"] += 1
            continue
        msg = result.result.message
        usage = getattr(msg, "usage", None)
        tin += getattr(usage, "input_tokens", 0) or 0
        tout += getattr(usage, "output_tokens", 0) or 0
        text = _text(msg)
        if not text or getattr(msg, "stop_reason", None) in ("max_tokens", "refusal"):
            stats["errored"] += 1
            continue
        try:
            got = parse(text, len(oids), allowed, drops)
        except ValueError:
            stats["errored"] += 1
            continue
        for i, fs in got.items():
            facts[oids[i]] = [list(f) for f in mechanics._narrowest(set(fs))]
    sent = sum(len(v) for v in mapping["index"].values())
    payload = {
        "batch_id": batch_id, "model": mapping["model"], "kind": mapping["kind"],
        "effort": mapping.get("effort"), "collected_at": _now(),
        "cards_sent": sent, "cards_read": len(facts), "missing": sent - len(facts),
        "errored_requests": stats["errored"],
        "facts_kept": sum(len(v) for v in facts.values()),
        "dropped": {k: sum(v.values()) for k, v in drops.items()},
        "dropped_detail": {k: dict(v.most_common(25)) for k, v in drops.items()},
        "usage": {"in_tokens": tin, "out_tokens": tout,
                  "usd": _usd(tin, tout, mapping["model"]),
                  "out_per_card": round(tout / sent, 1) if sent else None},
        "facts": facts,
    }
    _write(results_path(batch_id), payload)
    if mapping["kind"] == "calibrate":
        rep = calibration_report(conn, payload)
        _write(report_path(batch_id), rep)
        payload["report"] = rep
    return payload


# ------------------------------------------------------------------ import

def import_results(conn: sqlite3.Connection, batch_id: str) -> dict:
    """Write a collected RUN into `card_mechanic`. Idempotent per card: its
    earlier `whetstone:` rows go, the new ones come in. Refuses a calibration.

    A card another source has read since the batch went out is skipped, never
    overwritten (one card, one reader), and so is a card no longer in the
    corpus. Rows go in with INSERT OR IGNORE, so a row nobody here owns can
    never be replaced either.
    """
    path = results_path(batch_id)
    payload = json.loads(path.read_text())
    if payload.get("kind") != "run":
        raise ValueError(f"{path.name} is a {payload.get('kind')} batch: calibration "
                         "facts are never imported into card_mechanic")
    src = source(payload["model"])
    known = {o for (o,) in conn.execute("SELECT oracle_id FROM card")}
    others = {o for (o,) in conn.execute(
        "SELECT oracle_id FROM card_mechanic WHERE side = ? AND source NOT LIKE ?",
        (READ, PREFIX + "%"))}
    rows: list[tuple] = []
    stats = Counter()
    for oid, fs in payload["facts"].items():
        if oid not in known:
            stats["not_in_corpus"] += 1
            continue
        if oid in others:
            stats["read_by_another_source"] += 1
            continue
        conn.execute("DELETE FROM card_mechanic WHERE oracle_id = ? AND source LIKE ?",
                     (oid, PREFIX + "%"))
        stats["cards"] += 1
        rows.append((oid, READ, "", "", 0, 0, src))
        rows.extend((oid, s, sub, how, int(b), int(sh), src) for s, sub, how, b, sh in fs)
    conn.executemany(
        "INSERT OR IGNORE INTO card_mechanic"
        " (oracle_id, side, subject, how, broad, shared, source) VALUES (?,?,?,?,?,?,?)",
        rows)
    conn.commit()
    db.touch_corpus()
    payload["imported_at"] = _now()
    _write(path, payload)
    return {"cards": stats["cards"], "rows": len(rows) - stats["cards"],
            "read_by_another_source": stats["read_by_another_source"],
            "not_in_corpus": stats["not_in_corpus"], "source": src}


# ------------------------------------------------------------- calibration

def agreement(ours: dict[str, list], ref: dict[str, set[Fact]],
              names: dict[str, str] | None = None) -> dict:
    """How far our reading agrees with magic.db's, on cards both read.

    Compared per (side, subject) on each card, because that is what a theme
    counts; `how` is reported separately, among the pairs that match.
    `recall` = of magic.db's facts, the share we also found. `precision` = of
    ours, the share magic.db also has. magic.db is the reading every mapping
    was checked against, NOT ground truth -- a disagreement is a queue to
    read (`examples`), in `magnitude.disagreements`' posture. Types are also
    rolled up as "card types" and "creature types", where single subjects are
    too thin to say anything.
    """
    names = names or {}
    cards = [o for o in ours if o in ref]

    def keyed(fs) -> dict[tuple, set[str]]:
        out: dict[tuple, set[str]] = defaultdict(set)
        for f in fs:
            out[(f[0], f[1])].add(f[2])
        return out

    tally: dict[tuple, Counter] = defaultdict(Counter)
    examples: dict[tuple, dict[str, list]] = defaultdict(lambda: {"ours_only": [], "ref_only": []})
    exact = 0
    for o in cards:
        a, b = keyed(ours[o]), keyed(ref[o])
        exact += set(a) == set(b)
        for k in set(a) | set(b):
            side, sub = k
            buckets = [("side", side), ("subject", sub)]
            kd = mechanics.kind(sub)
            if kd != "mechanic":
                buckets.append(("subject", "card types" if kd == "type" else "creature types"))
            what = "both" if k in a and k in b else "ours_only" if k in a else "ref_only"
            for bk in buckets:
                tally[bk][what] += 1
                if what == "both":
                    tally[bk]["how_same"] += a[k] == b[k]
            if what != "both" and len(examples[sub][what]) < 6:
                examples[sub][what].append(f"{names.get(o, o)} ({side})")

    def row(t: Counter) -> dict:
        both, mine, theirs = t["both"], t["ours_only"], t["ref_only"]
        return {"both": both, "ours_only": mine, "ref_only": theirs,
                "recall": round(both / (both + theirs), 3) if both + theirs else None,
                "precision": round(both / (both + mine), 3) if both + mine else None,
                "how_same": round(t["how_same"] / both, 3) if both else None}
    by_side = {s: row(tally[("side", s)]) for s in HOWS}
    subs = {s: row(t) for (kind_, s), t in tally.items() if kind_ == "subject"}
    order = [*MECHANICS, "card types", "creature types"]
    by_subject = {s: subs[s] for s in order if s in subs}
    by_subject.update({s: r for s, r in sorted(subs.items(), key=lambda x: -(
        x[1]["both"] + x[1]["ours_only"] + x[1]["ref_only"])) if s not in by_subject})
    return {"cards": len(cards), "exact": exact,
            "exact_share": round(exact / len(cards), 3) if cards else None,
            "by_side": by_side, "by_subject": by_subject,
            "examples": {s: v for s, v in examples.items() if s in MECHANICS}}


def calibration_report(conn: sqlite3.Connection, payload: dict,
                       path: str | Path = MAGIC_DB) -> dict:
    """The calibration file: agreement plus everything needed to judge it --
    the drops, the usage, and how many cards came back at all."""
    ours = payload["facts"]
    ref = reference(conn, set(ours), path)
    names = dict(conn.execute(
        "SELECT oracle_id, name FROM card WHERE oracle_id IN (%s)" % ",".join("?" * len(ours)),
        tuple(ours))) if ours else {}
    rep = agreement(ours, ref, names)
    rep.update({k: payload[k] for k in ("batch_id", "model", "effort", "cards_sent",
                                        "cards_read", "missing", "errored_requests",
                                        "dropped", "dropped_detail", "usage")})
    rep["note"] = ("Agreement with magic.db, which is the reading every mapping was "
                   "checked against, not ground truth. There is no pass mark: whether "
                   "to trust the pass is Chris's call (plans/brew.md, Defaults).")
    return rep
