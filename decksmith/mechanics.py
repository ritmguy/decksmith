"""What a card cares about, what it supplies, and so what a deck is doing.

A role says what a card is FOR -- ramp, removal, card advantage -- and stops
there. It cannot say that Emry, Lurker of the Loch belongs in an artifact deck:
she is a Merfolk Wizard, and the word "artifact" on her sits in a keyword and
in the target of a graveyard ability. It cannot say Consider beats Ponder in a
dredge deck either, where EDHREC ranks them 383 and 142 and popularity picks
the wrong one. Both are questions about MECHANICS, and this module answers
them from `data/db/magic.db`'s structured reading of every card.

A fact is `(card, side, subject, how)`:

    wants    the card is better the more of `subject` YOU have
    gives    the card supplies `subject` to you
    hostile  the card acts against `subject` across the table

Measured on the real file, 2026-09-18, for `artifact`: **796 non-artifact
cards want artifacts, 327 more name them only in a list ("artifact or
creature"), and 562 are only hostile to them** (Vandalblast, Abrade, Boseiju).
That split is the whole reason to read structure rather than search oracle
text for the word -- a text search offers Vandalblast to the affinity deck.
Of 39 hand-listed non-artifact staples of artifact decks the reading finds 37;
the two it misses are symmetric (Scrap Mastery reads as a sweep) and a list
(Open the Vaults, "artifact and enchantment").

WHY THE JSON AND NOT `ability_index`. The flat index is the convenient table
and it drops exactly what this needs: it holds 81 keyword rows against 15,177
keyword abilities in the JSON, and it never carries a CHOOSE_TARGETS effect,
which is where a type filter usually lives ("choose target artifact card in
your graveyard"). Emry's index rows are a self-mill and a play-from-elsewhere
with no artifact anywhere. The index is also truncated -- runs b031-b033,
~2,400 cards with real effects, were read and never flattened.

WHY SO NARROW. magic.db is a frozen snapshot of a pipeline its author has
moved on from (a regex parser plus Sonnet; he is trying another approach).
Nothing downstream may depend on its schema. `read` is the ONLY function that
knows the JSON; everything else reads `card_mechanic`, which decksmith owns
and whose `source` column lets our own annotation pass write the same facts
for sets the file never saw. A new file shape means rewriting `read`.

WHAT IS NOT CLAIMED. Twelve mechanics are mapped -- graveyard, death,
sacrifice, lifegain, landfall, spellcast, since 2026-09-18 the five Chris
chose: tokens, counters, etb (blink), discard, attack -- and since 2026-10-08
draw (plans/brew.md D17), because each was checked against the 1,004 corpus
Commander decks and put the expected commanders on top with no labels
(Tatyova and Omnath for landfall, Oloro for lifegain, Teval and Mirko for
graveyard, Dina and The Mycotyrant for death; Morska, Gavi, The Watcher in
the Water and Niv-Mizzet, Parun for draw). Energy and the rest are NOT
mapped: `magnitude.py`'s rule holds here too, and every mapping needs a
hand-checked anchor card before it ships (`tests/test_mechanics.py::
test_anchor`).

Cards the file never saw are read by our own pass, `mechanics_read`, which
writes these same facts under `source = 'whetstone:<model>'`.
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Iterable, NamedTuple

from . import db, prices
from .magnitude import name_index

# Marks a card the source read at all. Mirrors `card_predicate._annotated` and
# `card_magnitude._indexed`: without it "no facts" and "never read" look alike.
READ = "_read"

WANTS, GIVES, HOSTILE = "wants", "gives", "hostile"


class Fact(NamedTuple):
    side: str
    subject: str
    how: str
    broad: bool = False
    # The reference offered this subject as one of several ("Aura, Equipment,
    # or Vehicle"). See sql/012: counted only in a deck that runs the subject.
    shared: bool = False


# --- vocabulary --------------------------------------------------------------
#
# Type words, each with the GROUP it belongs to. The group is what the
# multi-type rule counts: "artifact or creature" names two groups and is broad,
# "instant or sorcery" names one and is a single idea, and "artifact creature"
# is a compound, not a list (see `_type_refs`).
_GROUPS: dict[str, tuple[str, ...]] = {
    "artifact": ("artifact", "equipment", "vehicle", "fortification", "treasure",
                 "food", "clue", "blood", "powerstone", "gold", "map", "junk",
                 "incubator", "contraption", "attraction", "spacecraft"),
    "enchantment": ("enchantment", "aura", "saga", "shrine", "curse", "class",
                    "case", "room", "role", "background", "cartouche", "rune",
                    "shard"),
    "spell": ("instant", "sorcery", "arcane", "lesson", "trap"),
    "creature": ("creature",),
    "land": ("land", "plains", "island", "swamp", "mountain", "forest", "desert",
             "gate", "cave", "locus", "lair", "sphere", "town"),
    "planeswalker": ("planeswalker",),
    "battle": ("battle",),
}
_GROUP_OF = {w: g for g, ws in _GROUPS.items() for w in ws}
# Breadth is about GENERIC types. "Aura, Equipment, or Vehicle" on Sram, Senior
# Edificer is a list, and it is the narrowest sentence in the game -- it names
# the three things a Voltron deck attaches. "Artifact or creature" on Deadly
# Dispute is the list that fits any deck. So only these words open a group.
_TOP_LEVEL = {"artifact": "artifact", "enchantment": "enchantment",
              "creature": "creature", "land": "land", "planeswalker": "planeswalker",
              "battle": "battle", "instant": "spell", "sorcery": "spell"}
# Supertypes modify a type rather than list beside it -- "legendary creature"
# is one idea -- so they are subjects but never count toward breadth.
_SUPERTYPES = ("legendary", "snow")

# Nearly every card names one of these, so as subjects they discriminate
# nothing: `creature` alone is referenced by 22,179 of the 57,697 index rows.
# They still count toward breadth, which is how "artifact or creature" on
# Deadly Dispute is recognised as a list.
NOT_SUBJECTS = frozenset(_GROUPS["land"]) | {"creature"}

_PLURAL = {"elves": "elf", "dwarves": "dwarf", "wolves": "wolf",
           "werewolves": "werewolf", "fungi": "fungus", "mice": "mouse",
           "oxen": "ox", "thieves": "thief"}

# Words that mean a subject without naming it. `historic` is a deliberate
# union, so its expansion is NOT broad: Jhoira, Weatherlight Captain is a real
# artifact-deck card and "historic" is the only word on her.
_WORD_ALIAS = {"historic": ("artifact", "legendary", "saga")}
# Keyword abilities. Improvise taps artifacts and never says the word, which
# is why Metallic Rebuke was one of the three staples the first probe missed.
_KEYWORD_WANTS = {
    "improvise": "artifact",
    **{k: "graveyard" for k in (
        "dredge", "flashback", "escape", "unearth", "delve", "embalm",
        "eternalize", "jump-start", "disturb", "retrace", "aftermath", "encore",
        "scavenge", "recover")},
}
_KEYWORD_GIVES = {
    "lifelink": "lifegain",
    # Keywords that PUT +1/+1 counters somewhere. Each prints the counter in
    # reminder text the parse never sees, so the keyword is the only handle.
    **{k: "counters" for k in (
        "modular", "graft", "evolve", "adapt", "outlast", "bolster", "support",
        "mentor", "training", "renown", "undying", "reinforce", "monstrosity",
        "unleash", "riot", "backup", "fabricate")},
}
_KEYWORD_WANTS.update({"madness": "discard", "convoke": "tokens"})

# Two mechanics have a WORD, and it is read like a type word: where it sits
# names the relationship, and across the table it is hostile ("destroy all
# tokens"). Intangible Virtue's filter is the single word "token"; Hardened
# Scales' whole text is a replacement whose `would` names "+1/+1 counters".
_MECH_WORDS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"(?<!non)\btokens?\b", re.I), "tokens"),
    (re.compile(r"\+1/\+1 counters?", re.I), "counters"),
)

# A token's name is all the JSON keeps of it (`{"name": "Treasure", ...}`), so
# what it IS comes from here. 356 cards make Treasure, 160 Food, 55 Thopters:
# that is artifact supply no type line shows. A creature token's name is its
# subtypes ("Human Soldier"), which `read` resolves against the tribe list.
_TOKEN_TYPES: dict[str, tuple[str, ...]] = {
    **{t: ("artifact", t) for t in ("treasure", "food", "clue", "blood",
                                    "powerstone", "gold", "map", "junk", "incubator")},
    **{t: ("artifact",) for t in ("thopter", "servo", "construct", "golem", "myr",
                                  "scrap", "etherium cell", "lander")},
    "role": ("enchantment", "aura", "role"), "shard": ("enchantment", "shard"),
}

# Acting on something ACROSS THE TABLE. With `owner='opp'` any action is
# hostile; with `owner='both'` only these are (Open the Vaults returns
# everyone's artifacts and is `both`, and it is the artifact deck's best card).
_HOSTILE_ACTIONS = frozenset({
    "DESTROY", "EXILE", "COUNTER_SPELL", "GAIN_CONTROL", "RETURN_TO_HAND", "TAP",
    "TUCK", "DEAL_DAMAGE", "SACRIFICE", "RESTRICTION", "COST_INCREASE",
    "LOSE_ABILITIES", "DEBUFF"})

_TRIGGER_THEIRS = frozenset({"opponent", "each_opponent"})
# Thought Scour and Altar of Dementia say "target player" and a graveyard deck
# aims them at itself, so a targeted mill fills. A targeted DISCARD does not --
# that is Mind Rot.
_SELF_MILL = frozenset({"you", "target_player", "each_player"})

# DRAW, mapped 2026-10-08 (plans/brew.md D17), for The Theorist, Jace Beleren:
# he draws at the beginning of each OPPONENT's draw step, which is a second
# card on their turn for every "whenever you draw your second card each turn"
# payoff in the deck.
#
# It has `tokens`' breadth problem, worse. In the file 1,309 triggered
# abilities, 743 spells and 702 activated abilities draw you cards; read as
# supply, Ponder and every enter-the-battlefield cantrip would make every deck
# a draw deck. So `gives` is only what draws MORE than the game already does:
# two or more cards at once (Divination, Mulldrifter, a wheel), or a draw on
# an ability that fires again and again (Rhystic Study, Beast Whisperer,
# Phyrexian Arena, Sensei's Divining Top, Theorist's draw-step trigger). A
# single draw that happens once is a cantrip and supplies nothing -- the same
# cut as "a token with a body, not a Treasure".
#
# `wants` is YOUR draws (97 "whenever you draw" triggers). An opponent's draw
# is Sheoldred's second ability and Orcish Bowmasters, and is skipped as
# Megrim is for discard: punishing their draws is a different deck.
_ONE_OFF = frozenset({"enters", "dies", "leaves"})
# "cards you've drawn this turn", "if you drew two or more cards this turn".
# Not "an opponent who drew" (Smuggler's Share) and not "if you would draw"
# (a replacement, read separately).
_DRAWN = re.compile(r"\byou(?:'ve| have)? (?:drawn|drew)\b", re.I)
# Krang's "If a player drawing a card causes a triggered ability ... that
# ability triggers an additional time" -- Panharmonicon for draw triggers.
_DRAW_DOUBLER = re.compile(r"\bdraw\w*\b.{0,100}triggers? an additional time", re.I | re.S)


def _repeats(a: dict) -> bool:
    """Whether an ability can fire turn after turn, which is what turns a
    one-card draw into a draw ENGINE. Activated, unless it pays with the card
    itself (Mind Stone's sacrifice, a channel discard); triggered, unless the
    trigger is the card's own arrival or departure (Elvish Visionary,
    Solemn Simulacrum), a Saga chapter, or "when you cast this spell"."""
    text = a.get("text") or ""
    kind = a.get("kind")
    if kind == "activated":
        cost = a.get("cost") or {}
        sacs = cost.get("sacrifice") if isinstance(cost, dict) else None
        if any(isinstance(x, dict) and x.get("what") == "self" for x in sacs or []):
            return False
        return not re.search(r"\b(?:sacrifice|discard|exile) (?:this \w+|~)",
                             text.split(":")[0], re.I)
    if kind == "triggered":
        trig = a.get("trigger") or {}
        events = set((trig.get("event") or "").split("|")) - {""}
        if not events or "chapter" in events \
                or re.match(r"\s*when you cast (?:this|~)", text, re.I):
            return False
        return not (trig.get("object_controller") == "self" and events <= _ONE_OFF)
    return False


def _draw_count(e: dict) -> int | None:
    """Cards one DRAW effect draws: a number, or None when it varies ("draw
    X cards", "draw cards equal to its power"), which in practice is several."""
    amt = e.get("amount") or {}
    if amt.get("kind") in ("x", "ref"):
        return None
    v = amt.get("value")
    return v if isinstance(v, int) else 1


class Vocab(NamedTuple):
    """Type words are matched lower-case; creature subtypes CAPITALISED, as
    oracle text prints them. Matching tribes lower-case reads "bear",
    "wall", "scout" and "will" out of ordinary sentences."""
    tribes: frozenset[str] = frozenset()


def vocabulary(conn: sqlite3.Connection) -> Vocab:
    """Creature subtypes, from the corpus rather than a list that rots: every
    subtype printed on a card whose types include Creature."""
    known = set(_GROUP_OF) | set(_SUPERTYPES)
    seen: dict[str, int] = {}
    for (subs,) in conn.execute(
            "SELECT subtypes FROM card WHERE types LIKE '%Creature%'"
            " AND subtypes IS NOT NULL AND subtypes <> '[]'"):
        for s in json.loads(subs):
            seen[s] = seen.get(s, 0) + 1
    # Un-set type lines split into "The", "of", "Q" and "Art", each on a card
    # or two. A real tribe is a capitalised word of three letters or more
    # (Elf, Orc, Cat) that at least three cards carry.
    return Vocab(frozenset(
        s for s, n in seen.items()
        if n >= 3 and len(s) >= 3 and s[0].isupper() and s.isalpha()
        and s.lower() not in known and s not in ("The", "And")))


_TYPE_RE = re.compile(
    r"(?<!non)(?<!non-)\b(" + "|".join(sorted(
        [*_GROUP_OF, *_SUPERTYPES, *_WORD_ALIAS], key=len, reverse=True)) + r")s?\b")
_LIST_SPLIT_CS = re.compile(r",|/|\bor\b|\band\b", re.I)
# Oracle text since 2024 says "this enchantment" where it used to print the
# card's name. Unstripped, Rest in Peace ("When this enchantment enters") reads
# as an enchantress payoff and Animate Dead as caring about Auras.
_SELF_REF = re.compile(r"\b(?:this|that)\s+[a-z]+\b", re.I)
_CAP_WORD = re.compile(r"(?<![Nn]on-)\b[A-Z][a-z]+\b")
# The condition a timing restriction carries, if any: "Activate only during
# your upkeep and only if you control three or more artifacts" -> the clause
# after "only if", up to the next "and only": Heron-Blessed Geist's "only if
# you control an enchantment and only as a sorcery" is an enchantment, not
# an enchantment-or-sorcery. See `read`'s `when.all` walk.
_ONLY_IF = re.compile(r"\bonly if\b(.*?)(?:\band only\b|$)", re.I)


def _type_refs(s: str, vocab: Vocab) -> tuple[set[str], bool, bool]:
    """(subjects, broad, shared) for one string.

    BROAD means a LIST of two or more generic type groups. Breadth is counted
    per list segment, not per word, because "artifact creatures you control get
    +1/+1" (Steel Overseer's clause) is a compound naming one kind of thing and
    is the most artifact-deck sentence there is, while "sacrifice an artifact
    or creature" (Deadly Dispute) fits any deck with bodies in it.

    SHARED means two or more list segments each named a subject, so the
    reference is satisfied by any one of them: "Aura, Equipment, or Vehicle",
    "instant or sorcery", and `historic`. "Elf Warriors" is one segment and is
    a compound, not a choice.
    """
    s = _SELF_REF.sub(" ", s)
    subjects: set[str] = set()
    segments: set[frozenset[str]] = set()
    naming = 0
    aliased = False
    for seg in _LIST_SPLIT_CS.split(s):
        groups, found = set(), set()
        for m in _TYPE_RE.finditer(seg.lower()):
            w = m.group(1)
            if w in _WORD_ALIAS:
                found.update(_WORD_ALIAS[w]); aliased = True
                continue
            found.add(w)
            if w in _TOP_LEVEL:
                groups.add(_TOP_LEVEL[w])
        for m in _CAP_WORD.finditer(seg):
            w = m.group(0)
            base = _PLURAL.get(w.lower(), "").capitalize() or next(
                (b for b in (w, w[:-1], w[:-2]) if b in vocab.tribes), None)
            if base and base in vocab.tribes:
                found.add(base.lower())
        if groups:
            segments.add(frozenset(groups))
        found -= NOT_SUBJECTS
        if found:
            naming += 1
            subjects |= found
    broad = not aliased and len(set().union(*segments) if segments else ()) >= 2 \
        and len(segments) >= 2
    shared = len(subjects) >= 2 and (naming >= 2 or aliased)
    return subjects, broad, shared


def _strings(node, path: str = "") -> Iterable[tuple[str, str]]:
    """Every string under `node` with the path to it. The path is what names
    the relationship, so this is deliberately ignorant of the schema: it needs
    to know that a word sits under `.cost`, not what a cost looks like."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield from _strings(v, f"{path}.{k}")
    elif isinstance(node, list):
        # `"subtype": ["Aura", "Equipment"]` is ONE reference offering two
        # alternatives. Walked item by item it is two exclusive references,
        # and the `shared` rule never sees the list.
        if node and all(isinstance(v, str) for v in node):
            yield path, ", ".join(node)
            return
        for v in node:
            yield from _strings(v, path)
    elif isinstance(node, str):
        yield path, node


def _effect_how(e: dict) -> tuple[str, str]:
    """(side, how) for a type word sitting on the effect itself."""
    action, owner = e.get("action") or "", e.get("owner")
    if owner == "opp":
        return HOSTILE, "answers"
    if owner == "both" and action in _HOSTILE_ACTIONS:
        # Austere Command destroys EVERY artifact, yours included. That is not
        # an answer an artifact deck wants, and stage 2 reads `sweeps` to say so.
        mass = (e.get("object") or {}).get("how") in ("each", "choice")
        return HOSTILE, "sweeps" if mass else "answers"
    if action == "SACRIFICE":
        return WANTS, "cost"
    if e.get("zone_from") == "graveyard":
        return WANTS, "recursion"
    if e.get("zone_from") == "library" or action == "SEARCH":
        return WANTS, "tutor"
    return WANTS, "supports"


def _path_how(path: str) -> str | None:
    if ".cost" in path or ".alt_cost" in path or ".mode_cost" in path:
        return "cost"
    if any(p in path for p in (".amount", ".count", ".scale", ".measure")):
        return "scales"
    if ".condition" in path:
        return "condition"
    return None


def _trigger_clause(a: dict) -> str:
    """The ability's text up to where its first effect begins.

    NOT the first comma, which is what the source's own parse keeps: Sram's
    `when` text reads "Whenever you cast an Aura" and the Equipment and the
    Vehicle are gone. The ability sentence is the only place the list survives.
    """
    text = a.get("text") or ""
    low = text.lower()
    cuts = [low.find((e.get("text") or "").lower()) for e in a.get("effects") or []
            if e.get("text")]
    cuts = [i for i in cuts if i > 0]
    if not cuts:
        return text.split(",")[0]
    cut = min(cuts)
    # The source splits at the first comma too, so a list lands in the EFFECT:
    # Sram's reads "Equipment, or Vehicle spell, draw a card". Walk the list
    # back into the clause while each piece still opens with a type or an "or".
    for piece in text[cut:].split(","):
        head = piece.strip().lower()
        if not (head.startswith(("or ", "and ")) or _TYPE_RE.match(head)):
            break
        cut += len(piece) + 1
    return text[:cut]


def read(payload: str | dict, vocab: Vocab = Vocab()) -> set[Fact]:
    """One card's reading -> its facts. **The only function that knows
    magic.db's JSON.** Pure, so the tests run on a machine that has never seen
    the 544MB file.
    """
    d = json.loads(payload) if isinstance(payload, str) else payload
    facts: set[Fact] = set()

    def types(s: str, side: str, how: str, words: bool = True) -> None:
        subjects, broad, shared = _type_refs(s, vocab)
        facts.update(Fact(side, sub, how, broad, shared) for sub in subjects)
        if words:
            low = _SELF_REF.sub(" ", s)
            facts.update(Fact(side, sub, how) for rx, sub in _MECH_WORDS if rx.search(low))

    # A permanent with an enter trigger is what a blink effect wants. `_types`
    # is the source's own note of the card's types.
    permanent = not any(t in (d.get("_types") or "") for t in ("Instant", "Sorcery", "Land"))

    for a in d.get("abilities") or []:
        kind, text = a.get("kind"), a.get("text") or ""
        if kind == "keyword":
            kw = (a.get("keyword") or "").lower()
            if kw in _KEYWORD_WANTS:
                facts.add(Fact(WANTS, _KEYWORD_WANTS[kw], "keyword"))
            if kw in _KEYWORD_GIVES:
                facts.add(Fact(GIVES, _KEYWORD_GIVES[kw], "keyword"))
            # "Affinity for artifacts". Protection FROM a thing is not wanting it.
            if not kw.startswith(("protection", "hexproof from")):
                types(kw, WANTS, "keyword")

        trig = a.get("trigger") or {}
        events = set((trig.get("event") or "").split("|")) - {""}
        theirs = (trig.get("object_controller") in _TRIGGER_THEIRS
                  or trig.get("actor") in _TRIGGER_THEIRS)
        # The trigger clause, because the JSON's `trigger.object` is often
        # empty exactly where it matters: Beast Whisperer ("a creature spell")
        # and Guttersnipe ("an instant or sorcery spell") both read
        # `event=cast_spell, object=None`, and only the text tells a creature
        # deck's payoff from a spellslinger's.
        clause = _trigger_clause(a) if events else ""
        theirs = theirs or "opponent" in clause.lower()
        # YOUR draws, on anyone's turn -- read before the `theirs` gate,
        # because The Watcher in the Water's "whenever you draw a card during
        # an opponent's turn" names an opponent and is the most draw-matters
        # sentence there is. "Whenever a player draws" counts when it pays
        # you (Krang, The Council of Four), not when it punishes the drawer
        # (Spiteful Visions, Phyrexian Tyranny).
        actor = trig.get("actor")
        if "draw" in events and (actor == "you" or (
                actor in ("each_player", "target_player")
                and any(e.get("owner") == "you" for e in a.get("effects") or []))):
            facts.add(Fact(WANTS, "draw", "trigger"))
        if events and not theirs:
            types(f"{trig.get('object') or ''} | {clause}", WANTS, "trigger")
            who = trig.get("object_controller")
            dying = f"{trig.get('object') or ''} {clause}".lower()
            if "dies" in events and who in ("you", "any") and "creature" in dying:
                facts.add(Fact(WANTS, "death", "trigger"))
            if "sacrifice" in events:
                facts.add(Fact(WANTS, "sacrifice", "trigger"))
            if "life_gain" in events:
                facts.add(Fact(WANTS, "lifegain", "trigger"))
            if "landfall" in events:
                facts.add(Fact(WANTS, "landfall", "trigger"))
            # "Whenever you cycle or discard another card" (Archfiend of Ifnir)
            # is event `other` in the source; the clause is what says discard.
            if "discard" in events or re.search(r"\byou (?:cycle or )?discard", clause.lower()):
                facts.add(Fact(WANTS, "discard", "trigger"))
            # Its own attack trigger counts: Aurelia's is `object_controller=
            # self`, and a deck of those is what an attack deck is made of.
            if events & {"attacks", "combat_damage_to_player", "combat_damage"}:
                facts.add(Fact(WANTS, "attack", "trigger"))
            if "enters" in events and who == "self" and permanent:
                facts.add(Fact(GIVES, "etb", "produces"))
            if "cast_spell" in events and trig.get("actor") in ("you", "any"):
                named = _type_refs(clause, vocab)[0]
                crea = re.search(r"(?<!non)creature", clause.lower())
                if not crea and not (named - {"instant", "sorcery"}):
                    facts.add(Fact(WANTS, "spellcast", "trigger"))

        for key in ("cost", "alt_cost"):
            cost = a.get(key) or {}
            for _, s in _strings(cost):
                types(s, WANTS, "cost")
            sacs = [x for x in cost.get("sacrifice") or [] if isinstance(x, dict)]
            if sacs:
                facts.add(Fact(GIVES, "sacrifice", "produces"))
            for x in sacs:
                what = str(x.get("what") or "")
                subs = _type_refs(what, vocab)[0]
                # `self` is Sakura-Tribe Elder: one death, once. A sac OUTLET
                # is a repeatable way to kill your other creatures.
                if what != "self" and ("creature" in what.lower()
                                       or subs & {t.lower() for t in vocab.tribes}):
                    facts.add(Fact(GIVES, "death", "produces"))
            # Channel and cycling discard THE CARD ITSELF. True, and it made
            # Boseiju, Who Endures the most-played "graveyard enabler" for a
            # Meren deck. A discard outlet is one that discards something else.
            itself = re.search(r"discard (?:this card|~)", text, re.I)
            if cost.get("discard") and not itself:
                facts.add(Fact(GIVES, "graveyard", "fills"))
                facts.add(Fact(GIVES, "discard", "produces"))

        # Living Death exiles every graveyard -- and then puts it all onto the
        # battlefield. Exile is a way-station there, not hate, and reading it
        # as hate told deck 196 that its own finisher "sweeps your graveyard".
        round_trip = any(e.get("zone_from") == "exile"
                         and e.get("zone_to") in ("battlefield", "hand")
                         for e in a.get("effects") or [])
        # Ephemerate: a permanent of yours leaves for exile and comes straight
        # back. The same two-effect shape as Living Death, from the battlefield.
        effs = a.get("effects") or []
        comes_back = any(e.get("zone_from") == "exile" and e.get("zone_to") == "battlefield"
                         for e in effs)
        if comes_back and any(
                e.get("zone_from") == "battlefield" and e.get("zone_to") == "exile"
                and e.get("owner") in ("you", "both")
                and (e.get("object") or {}).get("how") != "self" for e in effs):
            facts.add(Fact(WANTS, "etb", "supports"))
        # Panharmonicon's effect is `OTHER` in the source; its sentence is not.
        if re.search(r"enter\w*\b.{0,80}triggers? an additional time", text, re.I | re.S):
            facts.add(Fact(WANTS, "etb", "supports"))
        if _DRAW_DOUBLER.search(text):
            facts.add(Fact(WANTS, "draw", "supports"))
        repeats = _repeats(a)
        for e in effs:
            action, subject = e.get("action") or "", e.get("subject")
            owner, zf, zt = e.get("owner"), e.get("zone_from"), e.get("zone_to")
            obj = e.get("object") or {}

            tok = (e.get("token") or {}).get("name")
            # Forbidden Orchard makes a Spirit -- for an opponent.
            if tok and owner == "you":
                # A body, not a Treasure: going wide counts creatures.
                if (e.get("token") or {}).get("power") is not None:
                    facts.add(Fact(GIVES, "tokens", "makes"))
                # Urza's token is named "Construct artifact"; most are one word.
                for key in (tok.lower(), *tok.lower().split()):
                    for t in _TOKEN_TYPES.get(key, ()):
                        facts.add(Fact(GIVES, t, "makes"))
                subs = _type_refs(tok, vocab)[0]
                facts.update(Fact(GIVES, s, "makes") for s in subs)

            side, how = _effect_how(e)
            # Scrap Mastery: everyone sacrifices their artifacts -- and gets
            # every artifact in their graveyard back. The same way-station as
            # Living Death; it is the artifact deck's card, not its sweeper.
            if round_trip and side == HOSTILE and owner == "both":
                side, how = WANTS, "recursion"
            # `duration` is skipped because its commonest VALUE is the string
            # "instant": left in, 9 cards in 10 read as wanting instants.
            itself = obj.get("how") == "self"
            for w in (e.get("when") or {}).get("all") or []:
                if not isinstance(w, dict):
                    continue
                asks = w.get("asks")
                # `event` repeats the trigger; `they_have` is about opponents.
                if asks in ("event", "they_have"):
                    continue
                # `timing` is WHEN an ability may be used, never what the
                # deck holds: read as a condition, "Activate only as a
                # sorcery" (770 of the file's 787 timing entries) became
                # `wants sorcery`, and `_CANON` made it `spellcast` -- 477
                # false wants, Drix Interlacer's among them, so brew 218's
                # pairing read "spellcast: 7 wanted" (2026-10-13). A real
                # condition can ride along after "only if" (Kuldotha
                # Phoenix's three artifacts, Tomb Tyrant's Zombies,
                # Heron-Blessed Geist's enchantment), so that part is read.
                if asks == "timing":
                    cond = _ONLY_IF.search(str(w.get("text") or ""))
                    if not cond:
                        continue
                    w = {**w, "text": cond.group(1)}
                for _, s in _strings({k: v for k, v in w.items() if k != "toll"}):
                    types(s, WANTS, "condition")
            for path, s in _strings({k: v for k, v in e.items() if k not in
                                     ("text", "token", "keyword", "action", "when")}):
                if path.endswith(".duration"):
                    continue
                # The object is the card itself ("this becomes an enchantment").
                # What it SCALES with still counts, so only these two paths go.
                if itself and path.startswith((".object", ".target")):
                    continue
                ph = _path_how(path)
                if ph and side == HOSTILE:
                    continue             # "for each artifact THEY control"
                # A token maker naming "token" is describing what it makes.
                types(s, side if not ph else WANTS, ph or how,
                      words=action != "CREATE_TOKEN")

            # --- mechanics, each from the structure and never from the word
            mine = owner in ("you", "both")
            if action == "MILL" and subject in _SELF_MILL \
                    or action == "SURVEIL" and subject == "you" \
                    or action == "DISCARD" and subject == "you" \
                    or (zt == "graveyard" and zf == "library" and owner == "you"):
                facts.add(Fact(GIVES, "graveyard", "fills"))
            if zf == "graveyard":
                if action == "EXILE" and round_trip and mine:
                    facts.add(Fact(WANTS, "graveyard", "recursion"))
                elif owner == "opp" or (owner == "both" and action == "EXILE"):
                    # Graveyard hate. Rest in Peace in a Meren deck `sweeps`.
                    mass = obj.get("how") in ("each", "choice")
                    facts.add(Fact(HOSTILE, "graveyard",
                                   "sweeps" if mass and owner == "both" else "answers"))
                elif mine:
                    facts.add(Fact(WANTS, "graveyard",
                                   "cost" if action == "EXILE" else "recursion"))
            m = (e.get("amount") or {}).get("measure") or {}
            if isinstance(m, dict) and m.get("zone") == "graveyard" \
                    and (m.get("whose") or {}).get("side") != "them":
                facts.add(Fact(WANTS, "graveyard", "scales"))
            if action == "SACRIFICE" and subject in ("you", "each_player"):
                facts.add(Fact(GIVES, "sacrifice", "produces"))
                if obj.get("class") == "creature":
                    facts.add(Fact(GIVES, "death", "produces"))
            if action == "GAIN_LIFE" and subject == "you":
                facts.add(Fact(GIVES, "lifegain", "produces"))
            if action == "DISCARD" and subject == "you":
                facts.add(Fact(GIVES, "discard", "produces"))
            if owner == "you" and (action == "PROLIFERATE" or (
                    action == "PUT_COUNTER" and e.get("keyword") == "+1/+1")):
                facts.add(Fact(GIVES, "counters", "produces"))
            if action == "PROLIFERATE":
                facts.add(Fact(WANTS, "counters", "supports"))
            if action == "EXTRA_COMBAT" and owner == "you":
                facts.add(Fact(GIVES, "attack", "produces"))
            # Draw: more than one card, or again and again (see `_repeats`).
            # `both` is Howling Mine and a wheel: you draw too.
            if action == "DRAW" and owner in ("you", "both"):
                n = _draw_count(e)
                if n is None or n >= 2 or repeats:
                    facts.add(Fact(GIVES, "draw", "produces"))
            # Alhammarret's Archive and Teferi's Ageless Insight: "if you
            # would draw a card ..., draw two cards instead". More draws, and
            # better the more draws there are -- Proliferate's shape.
            rep = e.get("replace") if isinstance(e.get("replace"), dict) else {}
            instead = rep.get("instead") if isinstance(rep.get("instead"), dict) else {}
            if instead.get("action") == "DRAW" \
                    and re.search(r"\byou would draw\b", str(rep.get("would") or ""), re.I):
                facts.add(Fact(GIVES, "draw", "produces"))
                facts.add(Fact(WANTS, "draw", "supports"))
            # "for each card you've drawn this turn" (Kydele, Knowledge Is
            # Power) and "as long as you've drawn two or more cards this
            # turn" (Gwaihir, Archmage Ascension).
            for k in ("amount", "count"):
                dm = (e.get(k) or {}).get("measure") if isinstance(e.get(k), dict) else None
                if isinstance(dm, dict) and _DRAWN.search(f"{dm.get('what') or ''} {dm.get('text') or ''}"):
                    facts.add(Fact(WANTS, "draw", "scales"))
            conds = [str(e.get("condition") or "")]
            for w in (e.get("when") or {}).get("all") or []:
                if isinstance(w, dict) and w.get("asks") != "event":
                    wm = w.get("measure") if isinstance(w.get("measure"), dict) else {}
                    conds.append(f"{w.get('text') or ''} {wm.get('what') or ''}")
            if any(_DRAWN.search(c) for c in conds):
                facts.add(Fact(WANTS, "draw", "condition"))
            # "+X/+X where X is the number of creatures you control".
            if isinstance(m, dict) and m.get("what") == "creature" \
                    and m.get("counts") == "objects" \
                    and (m.get("whose") or {}).get("side") == "you":
                facts.add(Fact(WANTS, "tokens", "scales"))
            landish = obj.get("class") == "land" or any(
                "land" in (f.get("text") or "").lower() and
                "nonland" not in (f.get("text") or "").lower()
                for f in obj.get("filters") or [] if isinstance(f, dict))
            if action == "PLAY_EXTRA_LAND" and subject == "you" or (
                    zt == "battlefield" and zf in ("library", "hand", "graveyard")
                    and landish and owner == "you"):
                facts.add(Fact(GIVES, "landfall", "produces"))
    return facts


# --- the second annotator: Forge ---------------------------------------------
#
# `forge_card` holds Forge's card scripts, which a rules engine EXECUTES, so who
# an effect touches is stated formally and cannot be loosely worded:
#
#     DestroyAll | ValidCards$ Artifact               everyone's   (Austere Command)
#     Destroy    | ValidTgts$ Artifact.YouDontCtrl    theirs only  (Vandalblast)
#     ChangeZoneAll | Origin$ Graveyard | Destination$ Exile       (Rest in Peace)
#
# That is precisely the question magic.db's parse is weakest on. Read here for
# ONE purpose -- to confirm a `sweeps` fact before a page repeats it -- and in
# the disagreement-queue posture `magnitude.disagreements` takes: agreement is
# confidence, disagreement is a queue to read, neither is a verdict.
# Forge is GPL-3. Its scripts are read from a file decksmith never
# redistributes, and nothing of them is stored but a 0/1.
_FORGE_MASS = re.compile(r"\b(?:DB|SP|AB)\$ (DestroyAll|SacrificeAll|ChangeZoneAll)\b")
_FORGE_THEIRS = ("OppCtrl", "YouDontCtrl", "OppOwn", "YouDontOwn", "ControlledBy Opponent")
_FORGE_MINE = ("YouCtrl", "YouOwn")


def forge_sweeps(script: str, vocab: Vocab = Vocab()) -> set[str]:
    """Subjects this card sweeps SYMMETRICALLY -- yours too -- per Forge."""
    script = script or ""
    # Living Death and Scrap Mastery: what leaves comes straight back.
    if re.search(r"Origin\$ Exile \| Destination\$ Battlefield", script):
        return set()
    out: set[str] = set()
    for line in script.splitlines():
        m = _FORGE_MASS.search(line)
        if not m:
            continue
        params = dict(re.findall(r"(\w+)\$ ([^|]+)", line))
        origin, dest = params.get("Origin", "").strip(), params.get("Destination", "").strip()
        if m.group(1) == "ChangeZoneAll":
            if origin == "Graveyard" and dest == "Exile":
                # `ValidTgts$ Player` is Bojuka Bog: TARGET player's graveyard,
                # and you choose whose. Rest in Peace has no target at all.
                if "ValidTgts" not in params and not params.get("Defined", "").strip(
                        ).startswith(("Opponent", "Targeted", "Player.Opp")):
                    out.add("graveyard")
                continue
            if origin != "Battlefield" or dest not in ("Exile", "Graveyard", "Hand", "Library"):
                continue
        for term in (params.get("ValidCards") or params.get("ChangeType") or "").split(","):
            base, _, quals = term.strip().partition(".")
            if any(q in quals for q in _FORGE_THEIRS + _FORGE_MINE):
                continue
            subs, _, _ = _type_refs(base, vocab)
            out |= subs
            if base == "Card" and "token" in quals.lower():
                out.add("tokens")
    return out


def crosscheck(conn: sqlite3.Connection, path: str | Path) -> dict[str, dict]:
    """{subject: {both, ours_only, forge_only: [names]}} for `sweeps`, over
    cards BOTH sources cover -- comparing against a card Forge has no script
    for would count its silence as a disagreement.

    A review queue, not a verdict. Read it as `magnitude.disagreements` is read.
    """
    idx, vocab = name_index(conn), vocabulary(conn)
    ours: dict[str, set[str]] = {}
    for oid, sub in conn.execute(
            "SELECT oracle_id, subject FROM card_mechanic WHERE side = ? AND how = 'sweeps'",
            (HOSTILE,)):
        ours.setdefault(oid, set()).add(sub)
    read = {o for (o,) in conn.execute("SELECT oracle_id FROM card_mechanic WHERE side = ?", (READ,))}
    names = {o: n for n, o in idx.items()}
    conn.commit()
    conn.execute("ATTACH DATABASE ? AS mag", (f"file:{Path(path)}?mode=ro",))
    try:
        scripts = conn.execute("SELECT name, script FROM mag.forge_card").fetchall()
    finally:
        conn.commit()
        conn.execute("DETACH DATABASE mag")
    out: dict[str, dict] = {}
    for name, script in scripts:
        oid = idx.get(name)
        if oid is None or oid not in read:
            continue
        theirs, mine = forge_sweeps(script, vocab), ours.get(oid, set())
        for sub in theirs | mine:
            row = out.setdefault(sub, {"both": [], "ours_only": [], "forge_only": []})
            row["both" if sub in theirs and sub in mine
                else "ours_only" if sub in mine else "forge_only"].append(names[oid])
    return out


# --- import ------------------------------------------------------------------

def import_from(conn: sqlite3.Connection, path: str | Path) -> dict[str, int]:
    """Read `magic.db`'s JSON readings into `card_mechanic`. Idempotent.

    Replaces only ITS OWN rows (`source LIKE 'magic.db:%'`): the table is
    shaped so decksmith's annotation pass can add facts for cards the file
    never saw, and a re-import must not delete those.

    ONE CARD, ONE READER. A card our own reading pass already read
    (`mechanics_read`, `source LIKE 'whetstone:%'`) is skipped whole and
    counted in `kept_ours`. The primary key has no `source` in it, so the
    file's rows would otherwise REPLACE ours where they collide and sit
    beside them where they do not: half of each reading, on one card. Our
    pass skips the file's cards the same way. To hand a card back to the file,
    delete its `whetstone:` rows and import again.
    """
    path = Path(path)
    if not path.exists():
        return {"cards": 0, "rows": 0, "missing": 1}
    idx, vocab = name_index(conn), vocabulary(conn)
    src = f"magic.db:{path.name}"
    ours = {o for (o,) in conn.execute(
        "SELECT oracle_id FROM card_mechanic WHERE side = ? AND source LIKE 'whetstone:%'",
        (READ,))}
    kept_ours: set[str] = set()
    # ATTACH refuses to run inside a transaction -- see `magnitude.import_from`.
    conn.commit()
    conn.execute("ATTACH DATABASE ? AS mag", (f"file:{path}?mode=ro",))
    rows: list[tuple] = []
    cards = 0
    try:
        # Iterated, not fetched: the readings are ~100MB of JSON, and ingest
        # is single-threaded, so the eager-read rule has nothing to protect.
        for name, payload in conn.execute(
                "SELECT card_name, payload FROM mag.card_reading_current"):
            oid = idx.get(name)
            if oid is None:
                continue
            if oid in ours:
                kept_ours.add(oid)
                continue
            cards += 1
            rows.append((oid, READ, "", "", 0, 0, src))
            rows.extend((oid, f.side, f.subject, f.how, int(f.broad), int(f.shared), src)
                        for f in _narrowest(read(payload, vocab)))
        # Forge's scripts, where the file carries them (a synthetic or older
        # file may not): what each card sweeps, by the second annotator.
        forge: dict[str, set[str]] = {}
        try:
            for name, script in conn.execute("SELECT name, script FROM mag.forge_card"):
                if name in idx:
                    forge[idx[name]] = forge_sweeps(script, vocab)
        except sqlite3.OperationalError:
            pass
    finally:
        conn.commit()
        conn.execute("DETACH DATABASE mag")
    conn.execute("DELETE FROM card_mechanic WHERE source LIKE 'magic.db:%'")
    conn.executemany(
        "INSERT OR REPLACE INTO card_mechanic"
        " (oracle_id, side, subject, how, broad, shared, source)"
        " VALUES (?,?,?,?,?,?,?)", rows)
    # The second opinion, for `sweeps` only: 1 where Forge also says the card
    # hits everyone's, 0 where Forge has a script and says otherwise, NULL
    # where Forge has no script (nobody checked). A page warns only on 1.
    agreed = 0
    for oid, subs in forge.items():
        for (sub,) in conn.execute(
                "SELECT subject FROM card_mechanic WHERE oracle_id = ? AND side = ?"
                " AND how = 'sweeps'", (oid, HOSTILE)).fetchall():
            ok = int(sub in subs)
            agreed += ok
            conn.execute("UPDATE card_mechanic SET agreed = ? WHERE oracle_id = ? AND side = ?"
                         " AND subject = ? AND how = 'sweeps'", (ok, oid, HOSTILE, sub))
    conn.commit()
    db.touch_corpus()
    return {"cards": cards, "rows": len(rows), "missing": 0, "sweeps_agreed": agreed,
            "kept_ours": len(kept_ours)}


def _narrowest(facts: set[Fact]) -> list[Fact]:
    """One row per (side, subject, how); narrow wins over broad, exclusive over
    shared. A card that says "artifact" alone in one place and "artifact or
    creature" in another cares about artifacts."""
    best: dict[tuple, Fact] = {}
    for f in facts:
        k = (f.side, f.subject, f.how)
        if k not in best or (f.broad, f.shared) < (best[k].broad, best[k].shared):
            best[k] = f
    return sorted(best.values())


# --- reading a deck ----------------------------------------------------------

# What a card IS is not stored (the corpus knows it). For a type subject the
# deck's supply is the cards that ARE it plus the cards that MAKE it; for
# `spellcast` it is the instants and sorceries there are to cast.
#
# ONE THEME, SAID ONCE. A spellslinger deck wants "instant or sorcery" cards
# back from the graveyard (Snapcaster), triggers on casting them (Guttersnipe)
# and is full of them. Kept apart that read as three themes -- `spellcast`,
# `instant` and `sorcery` were the three commonest in the corpus, 131, 129 and
# 119 decks, and largely the same decks. The facts stay literal in the table;
# they are folded together here, where a deck is read.
_CANON = {"instant": "spellcast", "sorcery": "spellcast"}
# A sacrifice outlet fills the graveyard as surely as a mill spell does, with
# creature cards, which is what Meren wants there. Without this deck 196 read
# "12 cards want the graveyard, 2 fill it" while running 14 ways to put a
# creature into it.
_ALSO_SUPPLIES = {"graveyard": ("death",)}

# A theme is a claim, and a claim needs a population behind it. Measured over
# the 1,004 corpus Commander decks -- cards that WANT the subject, at the
# median / 90th percentile / maximum (2026-10-13; the tribe row is 2026-09-18's):
#
#     graveyard  4 / 12 / 49      artifact     0 /  7 / 34
#     death      0 /  3 / 14      enchantment  0 /  1 / 29
#     landfall   0 /  3 / 20      spellcast    1 /  8 / 29
#     lifegain   0 /  0 / 12      any tribe    0 /  0 / ~25
#
# Spellcast was 1 / 4 / 20 on 2026-09-18, before `_CANON` folded `instant`
# and `sorcery` into it, and 2 / 9 / 29 until 2026-10-13, when "Activate only
# as a sorcery" stopped reading as a want (`read`'s `timing` rule). Modern's
# field went 1 / 12 / 21 -> 0 / 12 / 20 and Historic's 1 / 9 / 15 -> 0 / 9 / 15.
#
# So the bar is the population's own 90th percentile, per subject: four
# graveyard cards is every deck and four lifegain payoffs is a lifegain deck.
# MIN_WANTS is the floor under it, because where the 90th percentile is 0 a
# single Zombie lord would otherwise make a tribal deck.
MIN_WANTS = 3
THEME_Q = 0.90
# "Unusually full of" is a lower bar than "built around": the top quarter.
# The floor matters more here -- the 75th percentile deck has 2 Zombies, and a
# deck is not Zombie tribal at 3. Eight is a third of a typical creature base.
MIN_SUPPLY = 8
HEAVY_Q = 0.75
# `underfed` compares a theme's enablers with decks that share the theme, and
# needs enough of those to mean anything -- `metagame.MIN_DECKS`' posture.
# Flagged under their 25th percentile: fewer enablers than three in four decks
# doing the same thing.
MIN_THEME_DECKS = 20
UNDERFED_Q = 0.25
# Below this a field is not a population. `audit.MIN_POPULATION` is 30 for the
# same reason; a test fixture of ten decks stays readable under it.
MIN_POPULATION = 10
_POP_CACHE: dict[tuple, dict] = {}


def _is_subjects(types: str | None, subtypes: str | None,
                 supertypes: str | None) -> set[str]:
    out: set[str] = set()
    for col in (types, subtypes, supertypes):
        if col:
            out.update(w.lower() for w in json.loads(col))
    return out


def _n(ids: set[str], qty: dict[str, int]) -> int:
    """How many CARDS a set of oracle_ids is. Distinct under singleton, copies
    in constructed: four Considers are four graveyard fillers."""
    return sum(qty.get(o, 1) for o in ids)


def _tally(cards: Iterable[tuple]) -> tuple[dict[str, dict[str, set[str]]], dict[str, int]]:
    """({subject: {wants, gives, is, sweeps: {oracle_id}}}, {oracle_id: copies})
    from rows of (oracle_id, is_subjects, [(side, subject, how, broad, shared)],
    copies). Count a slot with `_n`, never `len`.

    Supply first, THEN wants, because a shared want ("Aura or Equipment")
    counts toward a subject only when the deck runs MIN_WANTS of it. Deck 193
    has 14 Equipment and one Aura: Sram is an Equipment payoff there.
    """
    out: dict[str, dict[str, set[str]]] = {}
    cards = list(cards)
    qty = {c[0]: (c[3] if len(c) > 3 else 1) for c in cards}

    def slot(sub: str) -> dict[str, set[str]]:
        return out.setdefault(sub, {"wants": set(), "gives": set(),
                                    "is": set(), "sweeps": set()})
    for oid, is_subs, facts, *_ in cards:
        for sub in is_subs - NOT_SUBJECTS:
            slot(_CANON.get(sub, sub))["is"].add(oid)
        for side, sub, how, broad, shared in facts:
            sub = _CANON.get(sub, sub)
            if side == GIVES:
                slot(sub)["gives"].add(oid)
                for also, froms in _ALSO_SUPPLIES.items():
                    if sub in froms:
                        slot(also)["gives"].add(oid)
            elif side == HOSTILE and how == "sweeps":
                slot(sub)["sweeps"].add(oid)
    for oid, _, facts, *_ in cards:
        for side, sub, how, broad, shared in facts:
            if side != WANTS or broad:
                continue
            sub = _CANON.get(sub, sub)
            have = out.get(sub)
            if shared and (not have or _n(have["is"] | have["gives"], qty) < MIN_WANTS):
                continue
            slot(sub)["wants"].add(oid)
    return out, qty


def _facts(conn: sqlite3.Connection, ids: list[str]) -> dict[str, list]:
    """{oracle_id: [(side, subject, how, broad, shared)]} for `ids`, or for
    every card when there are too many to name in one query."""
    scoped = len(ids) <= 500
    marks = ",".join("?" * len(ids))
    facts: dict[str, list] = {}
    # An UNCONFIRMED sweep is not read as one. `agreed` is Forge's second
    # opinion (sql/013): 160 of 309 sweeps are ours alone, and they are
    # Plaguecrafter's edict and Stony Silence, not Austere Command.
    for oid, side, sub, how, broad, shared in conn.execute(
            "SELECT oracle_id, side, subject, how, broad, shared FROM card_mechanic"
            " WHERE side <> ? AND NOT (how = 'sweeps' AND COALESCE(agreed, 0) = 0)"
            + (f" AND oracle_id IN ({marks})" if scoped else ""),
            (READ, *ids) if scoped else (READ,)):
        facts.setdefault(oid, []).append((side, sub, how, broad, shared))
    return facts


def _deck_rows(conn: sqlite3.Connection, where: str, args: tuple, src: str,
               copies: bool = False, field: bool = False):
    """{deck_id: [(oracle_id, is_subjects, facts, copies)]}, read eagerly.

    `field` reads the tournament decks (`meta_deck_card`, maindeck, resolved
    names only) instead of a deck table. `copies` counts four Considers as
    four; Commander counts distinct cards, as `role_counts` does.
    """
    from .formats import SIZE_ZONES
    if field:
        cards = conn.execute(f"""
            SELECT dc.deck_id, dc.oracle_id, c.types, c.subtypes, c.supertypes, dc.count
              FROM {src}meta_deck_card dc JOIN card c ON c.oracle_id = dc.oracle_id
             WHERE dc.zone = 'main' AND {where}""", args).fetchall()
    else:
        zones = ",".join(f"'{z}'" for z in SIZE_ZONES)
        cards = conn.execute(f"""
            SELECT dc.deck_id, dc.oracle_id, c.types, c.subtypes, c.supertypes, dc.quantity
              FROM {src}deck_card dc JOIN card c ON c.oracle_id = dc.oracle_id
             WHERE dc.zone IN ({zones}) AND {where}""", args).fetchall()
    # One deck asks for its own hundred cards; the population wants the table.
    # The deck page calls this on every load, and 28,701 rows to read a hundred
    # cards' worth was most of its cost.
    facts = _facts(conn, sorted({r[1] for r in cards}))
    # `_is_subjects` parses three JSON columns; the field repeats the same few
    # thousand cards 344,026 times, so parse each card once.
    is_cache: dict[str, set[str]] = {}
    decks: dict[int, list] = {}
    for did, oid, t, st, sup, q in cards:
        if oid not in is_cache:
            is_cache[oid] = _is_subjects(t, st, sup)
        decks.setdefault(did, []).append(
            (oid, is_cache[oid], facts.get(oid, ()), (q or 1) if copies else 1))
    return decks


def _source(fmt: str) -> tuple[bool, bool, str] | None:
    """(field, copies, words) for the population a deck of `fmt` is read
    against, or None when the format is unknown.

    Commander and Brawl read the 1,004 Commander decks, distinct cards. A
    constructed format reads ITS OWN tournament field, by copies -- and the
    WHOLE field, never the deck's archetype, which is the opposite of what the
    stat strip does and is deliberate: a theme is what makes a deck unusual,
    and against 418 other Boros Energy decks a Boros Energy deck is unusual in
    nothing. `underfed` is where like is compared with like (`theme_supply`).
    """
    from . import formats
    try:
        f = formats.get(fmt)
    except Exception:
        return None
    if f.population == formats.FIELD:
        return True, True, f"{f.name} tournament decks"
    return False, False, "Commander decks"


def population(conn: sqlite3.Connection, fmt: str = "commander") -> dict:
    """{subject: {"wants", "supply", "theme_supply": sorted counts}, "_n": decks,
    "_label": words} across the population for `fmt`. Cached on `corpus_epoch`.

    Cold: ~1s for Commander's 1,004 decks; the Modern field is 14,854 decks
    and 344,026 maindeck rows, so every format the page serves is warmed at
    startup (`web/app.py`).
    """
    src = _source(fmt)
    if src is None:
        return {"_n": 0, "_label": ""}
    field, copies, words = src
    pop_fmt = fmt if field else "commander"       # Brawl reads Commander's
    key = (pop_fmt, db.corpus_epoch(conn))
    if key in _POP_CACHE:
        return _POP_CACHE[key]
    try:
        if field:
            decks = _deck_rows(
                conn, "dc.oracle_id IS NOT NULL AND dc.deck_id IN (SELECT d.id"
                " FROM corpus.meta_deck d JOIN corpus.meta_event e ON e.id = d.event_id"
                " WHERE e.format = ?)", (pop_fmt,), "corpus.", copies=True, field=True)
        else:
            decks = _deck_rows(conn, "dc.deck_id IN (SELECT id FROM corpus.deck"
                                     " WHERE format = ?)", (pop_fmt,), "corpus.")
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        return {"_n": 0, "_label": words}
    n = len(decks)
    pop: dict = {}
    running: dict[str, int] = {}
    for rows in decks.values():
        for r in rows:
            running[r[0]] = running.get(r[0], 0) + 1
        tally, qty = _tally(rows)
        for sub, t in tally.items():
            p = pop.setdefault(sub, {"wants": [], "supply": [], "_pairs": []})
            w, sup = _n(t["wants"], qty), _n(t["is"] | t["gives"], qty)
            p["wants"].append(w); p["supply"].append(sup); p["_pairs"].append((w, sup))
    floor = _floors(copies)[0]
    for p in pop.values():       # (the `_` keys are added after this loop)
        p["wants"].sort(); p["supply"].sort()
        # What decks BUILT AROUND this subject supply, which is the only fair
        # yardstick for "underfed". Against the whole population it is no
        # yardstick at all: the median Commander deck has ONE way to kill its
        # own creatures, so deck 192's 8 death payoffs on 2 sac outlets read
        # as comfortably fed.
        bar = max(floor, _quantile(p["wants"], n, THEME_Q))
        p["theme_supply"] = sorted(sup for w, sup in p.pop("_pairs") if w >= bar)
    pop["_n"], pop["_label"] = n, words
    # How many decks run each card: `suggest`'s order in a constructed format.
    # Counted in this pass because it is the same 344,026 rows; asked for on
    # its own it was 3s on the first Upgrades tab of the day.
    pop["_running"] = running
    # One entry PER FORMAT: a Modern deck viewed after a Commander one must
    # not evict it, or every other page load pays a cold population.
    for k in [k for k in _POP_CACHE if k[0] == pop_fmt]:
        del _POP_CACHE[k]
    _POP_CACHE[key] = pop
    return pop


def _floors(copies: bool) -> tuple[int, int]:
    """(theme floor, heavy floor), in cards. Under singleton a card is a card.
    By copies, three is one playset short of a single card, so the floors are
    two playsets of payoffs and three of supply -- a fifth of a 60-card deck."""
    return (8, 12) if copies else (MIN_WANTS, MIN_SUPPLY)


def _quantile(sorted_counts: list[int], n_decks: int, q: float) -> int:
    """The count at quantile `q`. Only decks that mention a subject are
    stored; the rest of the population are zeros and are counted as such."""
    zeros = n_decks - len(sorted_counts)
    i = min(n_decks - 1, int(q * n_decks)) - zeros
    return sorted_counts[i] if i >= 0 and sorted_counts else 0


def _rank(sorted_counts: list[int], n_decks: int, value: int) -> float:
    """Share of the population with strictly fewer. For display; the theme
    gate compares COUNTS, because on a tie a rank says 89% for a deck sitting
    exactly on the 90th percentile -- which is what deck 196 did."""
    from bisect import bisect_left
    zeros = n_decks - len(sorted_counts)
    below = (zeros if value > 0 else 0) + bisect_left(sorted_counts, value)
    return below / n_decks if n_decks else 0.0


def deck_profile(conn: sqlite3.Connection, deck_id: int, src: str = "") -> dict:
    """What the deck wants and what it supplies, per subject.

    Three judgements ride on each row, made HERE so the CLI, `fit` and any
    page share one (the sweep-fixes lesson: a strip and a finding that judge
    separately will disagree on screen):

      `theme`    the deck is built around it -- its cards that WANT the subject
                 reach MIN_WANTS and the population's 90th percentile.
      `heavy`    the deck is unusually full of it -- supply reaches MIN_SUPPLY
                 and the 75th percentile. Thirty artifacts with no payoff yet
                 is the deck `fit` should offer Emry to.
      `underfed` a theme with fewer enablers than three in four of the decks
                 that share it. A prompt to look, not a verdict: supply counts
                 what THIS layer can see.

    `reliable` is False when there is no population to be unusual against -- a
    format with no ingested field, or a corpus with no `card_mechanic`. Then
    every row is a count and none of the three is claimed.

    Counts are CARDS: distinct under singleton, copies in constructed, the same
    split `role_budget.role_counts` makes.
    """
    fmt = (conn.execute(f"SELECT format FROM {src}deck WHERE id = ?",
                        (deck_id,)).fetchone() or ("",))[0]
    source = _source(fmt)
    copies = bool(source and source[1])
    empty = {"deck_id": deck_id, "format": fmt, "reliable": False, "population": 0,
             "population_label": "", "copies": copies, "cards": 0, "read": 0,
             "themes": [], "subjects": []}
    try:
        rows = _deck_rows(conn, "dc.deck_id = ?", (deck_id,), src,
                          copies=copies).get(deck_id, [])
    except sqlite3.OperationalError as e:
        # Graceful absence, as in `magnitude.role_magnitude`: no magic.db, or a
        # corpus older than migration 011, is a missing OPTIONAL source.
        if "no such table: card_mechanic" not in str(e):
            raise
        return empty
    pop = population(conn, fmt) if source else {"_n": 0, "_label": ""}
    n = pop.get("_n", 0)
    # Too thin a field is no population: `audit.MIN_POPULATION`'s posture.
    if n < MIN_POPULATION:
        n = 0
    names = dict(conn.execute(
        f"SELECT c.oracle_id, c.name FROM {src}deck_card dc JOIN card c"
        " ON c.oracle_id = dc.oracle_id WHERE dc.deck_id = ?", (deck_id,)).fetchall())
    tally, qty = _tally(rows)

    def named(ids: set[str]) -> list[str]:
        """By copies the count beside a list is not its length: "8 payoffs"
        over three names (deck 194) needs "Ocelot Pride ×4" to add up."""
        return sorted(names.get(o, o) + (f" ×{qty[o]}" if copies and qty.get(o, 1) > 1 else "")
                      for o in ids)
    # Counted over the SAME cards as `rows`, or a sideboard makes it read
    # "30 of 21 cards" (deck 194 did).
    in_deck = {r[0] for r in rows}
    read_ids = {o for (o,) in conn.execute(
        "SELECT oracle_id FROM card_mechanic WHERE side = ?", (READ,)) if o in in_deck} \
        if in_deck else set()
    want_floor, supply_floor = _floors(copies)
    subjects = []
    for sub, t in tally.items():
        supply = t["is"] | t["gives"]
        n_wants, n_supply = _n(t["wants"], qty), _n(supply, qty)
        p = pop.get(sub, {"wants": [], "supply": []})
        peers = p.get("theme_supply") or []
        theme = bool(n) and n_wants >= max(
            want_floor, _quantile(p["wants"], n, THEME_Q))
        heavy = bool(n) and n_supply >= max(
            supply_floor, _quantile(p["supply"], n, HEAVY_Q))
        # Merely containing four Humans is not a finding.
        if not (t["wants"] or t["gives"] or t["sweeps"] or heavy):
            continue
        subjects.append({
            "subject": sub, "wants": n_wants, "supply": n_supply,
            "wants_pct": _rank(p["wants"], n, n_wants) if n else None,
            "supply_pct": _rank(p["supply"], n, n_supply) if n else None,
            "theme": theme, "heavy": heavy,
            "underfed": bool(theme and len(peers) >= MIN_THEME_DECKS and n_supply
                             < peers[int(UNDERFED_Q * len(peers))]),
            # The middle deck built around the same thing, for the page to
            # print beside the count. None when too few decks share the theme.
            "typical_supply": (peers[len(peers) // 2]
                               if len(peers) >= MIN_THEME_DECKS else None),
            "theme_decks": len(peers),
            "want_cards": named(t["wants"]), "give_cards": named(t["gives"]),
            "is_cards": named(t["is"]), "sweep_cards": named(t["sweeps"]),
        })
    subjects.sort(key=lambda r: (-r["theme"], -r["heavy"], -r["wants"],
                                 -r["supply"], r["subject"]))
    return {"deck_id": deck_id, "format": fmt, "reliable": bool(n),
            "population": n, "population_label": pop.get("_label", ""),
            "copies": copies, "cards": _n(in_deck, qty), "read": _n(read_ids, qty),
            "themes": [r["subject"] for r in subjects if r["theme"]],
            "subjects": subjects}


# --- pairings: one card feeding another ----------------------------------------
#
# A theme is a deck-level claim; a PAIRING is two cards. Brew 218 kept a theme
# reading of "artifacts" through every batch while it cut the four Ornithopters
# that were the only Thopters its three Retrofitter Foundries could sacrifice,
# and Mox Amber's legends one at a time: nothing the model read named either
# pairing, so nothing told it what a cut cost. These read every want, BROAD
# and shared ones too -- `_tally` skips a broad want because as an APPETITE it
# fits any deck, but Mox Amber's whole want is "legendary" (broad, shared),
# and losing what feeds it is exactly the thing to say.

def _rows_for(conn: sqlite3.Connection, qty: dict[str, int]) -> list[tuple]:
    """`_deck_rows`' row shape for ONE list given as {oracle_id: copies}, so a
    list that is not a saved deck -- a draft as one `propose` would leave it
    -- is read without building a database around it."""
    ids = sorted(o for o, q in qty.items() if q > 0)
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    facts = _facts(conn, ids)
    return [(oid, _is_subjects(t, st, sup), facts.get(oid, ()), qty[oid])
            for oid, t, st, sup in conn.execute(
                f"SELECT oracle_id, types, subtypes, supertypes FROM card"
                f" WHERE oracle_id IN ({marks})", ids)]


def _feeding(rows: list[tuple]) -> dict[str, dict[str, set[str]]]:
    """{subject: {wants, fed}}: the cards that want a subject, broad and shared
    wants included, and the OTHER cards that are it or make it. A card never
    feeds its own want: Retrofitter Foundry makes Thopters and wants them, and
    what it was fed by in deck 217 is Ornithopter. Land types and `creature`
    are left out, as `_tally` leaves them out of `is` -- every deck has them,
    so "nothing feeds it" would be a parse gap, not a lost pairing."""
    out: dict[str, dict[str, set[str]]] = {}

    def slot(sub: str) -> dict[str, set[str]]:
        return out.setdefault(sub, {"wants": set(), "fed": set()})
    for oid, is_subs, facts, *_ in rows:
        for sub in is_subs - NOT_SUBJECTS:
            slot(_CANON.get(sub, sub))["fed"].add(oid)
        for side, sub, how, broad, shared in facts:
            sub = _CANON.get(sub, sub)
            if sub in NOT_SUBJECTS:
                continue
            if side == GIVES:
                slot(sub)["fed"].add(oid)
                for also, froms in _ALSO_SUPPLIES.items():
                    if sub in froms:
                        slot(also)["fed"].add(oid)
            elif side == WANTS:
                slot(sub)["wants"].add(oid)
    for t in out.values():
        t["fed"] -= t["wants"]
    return {k: v for k, v in out.items() if v["wants"]}


def _named_list(ids: set[str], qty: dict[str, int], names: dict[str, str]) -> list[str]:
    """"Ornithopter ×4", most copies first: the count beside a pairing is the
    point of it, and 4 Ornithopter against 1 is the difference between a
    pairing and a hope."""
    return [names.get(o, o) + (f" ×{qty[o]}" if qty.get(o, 1) > 1 else "")
            for o in sorted(ids, key=lambda o: (-qty.get(o, 1), names.get(o, o)))]


def _names_of(conn: sqlite3.Connection, ids) -> dict[str, str]:
    ids = sorted(set(ids))
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return dict(conn.execute(f"SELECT oracle_id, name FROM card WHERE oracle_id IN ({marks})",
                             ids).fetchall())


# A pairing list goes to a model every turn; past this many names a line is
# a card list, and the deck page already has those.
PAIRING_NAMES = 8
MAX_PAIRINGS = 12


def pairings(conn: sqlite3.Connection, deck_id: int, src: str = "",
             skip: Iterable[str] = ()) -> list[dict]:
    """The deck's pairings: [{subject, wanted_by, fed_by, wants, fed}] for
    every subject at least one main-deck card wants and at least one OTHER
    card feeds, broad wants included, at most MAX_PAIRINGS, the most-wanted
    first. `skip` is the subjects already reported as themes (`measure`
    passes them), so a pairing line never restates a theme line. `wants` and
    `fed` are copies; the name lists stop at PAIRING_NAMES.

    Deck 217: `thopter: Retrofitter Foundry ×3 <- Ornithopter ×4`."""
    from .formats import SIZE_ZONES
    zones = ",".join(f"'{z}'" for z in SIZE_ZONES)
    qty: dict[str, int] = {}
    for oid, q in conn.execute(f"SELECT oracle_id, quantity FROM {src}deck_card"
                               f" WHERE deck_id = ? AND zone IN ({zones})", (deck_id,)):
        qty[oid] = qty.get(oid, 0) + q
    try:
        feed = _feeding(_rows_for(conn, qty))
    except sqlite3.OperationalError as e:
        if "no such table: card_mechanic" not in str(e):
            raise
        return []
    skip = set(skip)
    names = _names_of(conn, qty)
    rows = [{"subject": sub, "wanted_by": _named_list(t["wants"], qty, names)[:PAIRING_NAMES],
             "fed_by": _named_list(t["fed"], qty, names)[:PAIRING_NAMES],
             "wants": _n(t["wants"], qty), "fed": _n(t["fed"], qty)}
            for sub, t in feed.items() if t["fed"] and sub not in skip]
    rows.sort(key=lambda r: (-r["wants"], -r["fed"], r["subject"]))
    return rows[:MAX_PAIRINGS]


def pairings_lost(conn: sqlite3.Connection, before: dict[str, int],
                  after: dict[str, int]) -> list[dict]:
    """What a change of the main deck from `before` to `after` ({oracle_id:
    copies}) leaves unfed: [{subject, wanted_by, fed_by_before, fed_by_after}].

    A pairing is LOST when a card still wants the subject afterwards, and what
    feeds it from other cards went from at least one copy to none, or halved to
    two or fewer. "Halved" because 4 Ornithopter to 1 is the Foundry plan gone
    in practice while still technically fed. Brew 218's batch 3 cut all four
    Ornithopters; this says `thopter`, wanted by Retrofitter Foundry."""
    try:
        was = _feeding(_rows_for(conn, before))
        now = _feeding(_rows_for(conn, after))
    except sqlite3.OperationalError as e:
        if "no such table: card_mechanic" not in str(e):
            raise
        return []
    names = _names_of(conn, set(before) | set(after))
    out = []
    for sub, t in now.items():
        b = was.get(sub, {"fed": set()})["fed"]
        nb, na = _n(b, before), _n(t["fed"], after)
        if nb >= 1 and na < nb and (na == 0 or (na <= 2 and na * 2 <= nb)):
            out.append({"subject": sub,
                        "wanted_by": _named_list(t["wants"], after, names)[:PAIRING_NAMES],
                        "fed_by_before": _named_list(b, before, names)[:PAIRING_NAMES],
                        "fed_by_after": _named_list(t["fed"], after, names)[:PAIRING_NAMES]})
    out.sort(key=lambda r: r["subject"])
    return out


# --- what a page prints ------------------------------------------------------
#
# Subjects are the engine's words. A player says "aristocrats" or "my creatures
# dying", never `death`, so the label is made HERE, once, and the page, the CLI
# and the advisor all print the same one.
MECHANIC_LABELS = {"graveyard": "the graveyard", "death": "creatures dying",
                   "sacrifice": "sacrificing", "lifegain": "gaining life",
                   "landfall": "lands entering",
                   "spellcast": "instants and sorceries",
                   "tokens": "creature tokens", "counters": "+1/+1 counters",
                   "etb": "blinking your permanents", "discard": "discarding",
                   "attack": "attacking", "draw": "drawing cards"}
# What the two numbers count, where "payoffs" and "enablers" would be the wrong
# way round or simply untrue. A blink spell WANTS enter triggers, so the engine
# files it under `wants` -- and a player calls it the enabler.
_PAGE_WORDS = {
    "etb": (("blink effect", "blink effects"),
            ("card with an enter effect", "cards with enter effects")),
    # No second number. What feeds an attack trigger is creatures, which every
    # deck has; the engine's `gives` here is extra combats, and "8 attack
    # payoffs · 0 extra combats" on Boros Energy reads as a fault it is not.
    "attack": (("attack payoff", "attack payoffs"), None),
    "spellcast": (("payoff", "payoffs"), ("instant or sorcery", "instants and sorceries")),
    # The supply is extra draws, not "draw enablers": the page reads "light on
    # ways to draw extra cards", which a player can act on.
    "draw": (("payoff", "payoffs"), ("way to draw extra cards", "ways to draw extra cards")),
}


def _singular(subject: str) -> str:
    """"1 Aura", not "1 Auras". Only types and tribes reach here."""
    if subject in _SUPERTYPES:
        return f"{subject} card"
    top = subject in _TOP_LEVEL or subject in ("instant", "sorcery")
    return subject if top else subject.capitalize()
_INVARIANT = {"equipment", "merfolk", "kor", "myr", "eldrazi", "vedalken",
              "moonfolk", "sheep", "fish", "treefolk", "kithkin", "phyrexian"}
_TO_PLURAL = {v: k for k, v in _PLURAL.items()}


def kind(subject: str) -> str:
    """`mechanic`, `type` (a card type, supertype or non-creature subtype) or
    `tribe`. Decides the wording: a mechanic has enablers, a type has cards."""
    if subject in MECHANIC_LABELS:
        return "mechanic"
    return "type" if subject in _GROUP_OF or subject in _SUPERTYPES else "tribe"


def label(subject: str) -> str:
    """The subject as a player would say it, plural: `the graveyard`,
    `artifacts`, `Auras`, `Angels`, `Elves`, `legendary cards`."""
    if subject in MECHANIC_LABELS:
        return MECHANIC_LABELS[subject]
    if subject in _SUPERTYPES:
        return f"{subject} cards"
    if subject in _TO_PLURAL:
        word = _TO_PLURAL[subject]
    elif subject in _INVARIANT:
        word = subject
    elif subject.endswith(("s", "x", "ch", "sh")):
        word = subject + "es"
    elif subject.endswith("y") and subject[-2:-1] not in "aeiou":
        word = subject[:-1] + "ies"
    else:
        word = subject + "s"
    # Card types are lower-case in rules text; subtypes are capitalised.
    top = subject in _TOP_LEVEL or subject in ("instant", "sorcery")
    return word if top else word.capitalize()


def themes(conn: sqlite3.Connection, deck_id: int, src: str = "") -> dict:
    """The deck page's "what this deck is built around", at the level Chris
    chose 2026-09-18: themes, and the BALANCE of each -- payoffs against
    enablers, where that sits in the population, and whether it is underfed.
    Warnings (`sweepers`) only where Forge's scripts agree the card hits
    everyone's: a warning rests on a single card's parse, and symmetric effects
    are where that parse is weakest (Living Death read as graveyard hate).

    Only themes are listed. `heavy` subjects stay in `deck_profile` for `fit`;
    "unusually full of Shamans" is true of deck 196 and is not something a
    player opening their deck needs to be told.

    `unread` is the honest remainder: cards printed after the source stops
    (2026-09-11) have no reading until our own pass (`mechanics_read`) reads
    them, which is different from having nothing to say, and the page says
    how many.
    """
    prof = deck_profile(conn, deck_id, src)
    out = {"reliable": prof["reliable"], "population": prof["population"],
           "population_label": prof["population_label"],
           "cards": prof["cards"], "unread": max(0, prof["cards"] - prof["read"]),
           # What was LOOKED FOR, so an empty list cannot read as a verdict on
           # the deck. Boros Energy (deck 194) shows no theme because energy is
           # not mapped, not because it has no plan.
           "reads": ["card types", "creature types", *MECHANIC_LABELS.values()],
           "themes": []}
    for r in prof["subjects"]:
        if not r["theme"]:
            continue
        k = kind(r["subject"])
        enablers = sorted(set(r["give_cards"]) | set(r["is_cards"]))
        # What the second number counts. A mechanic has enablers; a type has
        # the cards that are it (or make it); spells ARE their own enablers.
        lab = label(r["subject"])
        words, counted = _PAGE_WORDS.get(r["subject"], (
            ("payoff", "payoffs"),
            ("enabler", "enablers") if k == "mechanic" else (_singular(r["subject"]), lab)))
        out["themes"].append({
            "subject": r["subject"], "label": lab, "kind": k,
            "counted": counted[1] if counted else None,
            "counted_one": counted[0] if counted else None,
            "payoff_words": list(words),
            "payoffs": r["wants"], "enablers": r["supply"],
            "more_than": r["wants_pct"], "underfed": bool(r["underfed"] and counted),
            "typical_enablers": r["typical_supply"], "theme_decks": r["theme_decks"],
            # Cards IN THE DECK that sweep this theme, yours included, and that
            # Forge agrees do. Level C of the 2026-09-18 decision, held until
            # this second opinion existed.
            "sweepers": r["sweep_cards"],
            "payoff_cards": r["want_cards"], "enabler_cards": enablers})
    return out


# Fit is a small integer with a stated reason, in `upgrade.py`'s posture: every
# point decomposes into a sentence the player can disagree with.
#   2  the card feeds a theme, or is fed by what the deck is full of
#   1  a broad want ("artifact or creature"), or one more card with the same
#      appetite as the deck -- true, and the thirteenth payoff is not the
#      eighth enabler
#  -2  the card sweeps what the deck is built on
FIT_STRONG, FIT_WEAK, FIT_AGAINST = 2, 1, -2


def fit(conn: sqlite3.Connection, deck_id: int, oracle_ids: Iterable[str],
        src: str = "", profile: dict | None = None) -> dict[str, dict]:
    """How well each candidate suits what THIS deck is doing.

    `feeds`   the card gives (or is) something the deck's themes want.
              Consider in a graveyard deck; it outranks Ponder there and
              nowhere else, which is the point.
    `fed_by`  the card wants something the deck is unusually full of.
              Emry in a deck of thirty artifacts. A broad want ("artifact or
              creature") is a weak fit and says so.
    `shares`  the card wants what the deck's themes already want. One more
              death payoff in an aristocrats deck.
    `against` the card sweeps something the deck is built on. Austere Command's
              artifact mode; Rest in Peace under Meren.

    A card with nothing in any list is not a bad card -- it is one this layer
    has nothing to say about, and `read` False means the source never saw it.
    """
    prof = profile or deck_profile(conn, deck_id, src)
    by = {r["subject"]: r for r in prof["subjects"]}
    themes = set(prof["themes"])
    heavy = {r["subject"] for r in prof["subjects"] if r["heavy"]}
    ids = list(oracle_ids)
    marks = ",".join("?" * len(ids))
    facts: dict[str, list] = {o: [] for o in ids}
    seen: set[str] = set()
    is_of: dict[str, set[str]] = {}
    if ids:
        for oid, side, sub, how, broad, shared in conn.execute(
                f"SELECT oracle_id, side, subject, how, broad, shared FROM card_mechanic"
                f" WHERE oracle_id IN ({marks})"
                f" AND NOT (how = 'sweeps' AND COALESCE(agreed, 0) = 0)", ids):
            if side == READ:
                seen.add(oid)
            else:
                facts[oid].append((side, sub, how, broad, shared))
        for oid, t, st, sup in conn.execute(
                f"SELECT oracle_id, types, subtypes, supertypes FROM card"
                f" WHERE oracle_id IN ({marks})", ids):
            is_of[oid] = {_CANON.get(x, x) for x in _is_subjects(t, st, sup) - NOT_SUBJECTS}
    out: dict[str, dict] = {}
    for oid in ids:
        feeds, fed_by, shares, against = [], [], [], []
        mine = is_of.get(oid, set())
        for sub in sorted(mine & themes):
            feeds.append({"subject": sub, "how": "is"})
        for side, sub, how, broad, shared in sorted(facts[oid]):
            sub = _CANON.get(sub, sub)
            gives = {sub} | {a for a, fr in _ALSO_SUPPLIES.items() if sub in fr}
            if side == GIVES:
                feeds.extend({"subject": g, "how": how} for g in sorted(gives & themes))
            elif side == WANTS and sub in heavy:
                fed_by.append({"subject": sub, "how": how, "weak": bool(broad),
                               "supply": by[sub]["supply"]})
            elif side == WANTS and sub in themes and not broad:
                shares.append({"subject": sub, "how": how})
            elif side == HOSTILE and how == "sweeps" and sub in heavy | themes:
                against.append({"subject": sub, "how": how,
                                "supply": by[sub]["supply"]})
        for r in feeds:
            r["underfed"] = by[r["subject"]]["underfed"]
        # One point-award per SUBJECT, not per fact: Tezzeret the Seeker untaps,
        # tutors and animates artifacts, and that is one reason, said once.
        strong = {r["subject"] for r in feeds} | {r["subject"] for r in fed_by
                                                  if not r["weak"]}
        weak = ({r["subject"] for r in fed_by if r["weak"]}
                | {r["subject"] for r in shares}) - strong
        bad = {r["subject"] for r in against}
        out[oid] = {"read": oid in seen, "feeds": feeds, "fed_by": fed_by,
                    "shares": shares, "against": against,
                    "score": FIT_STRONG * len(strong) + FIT_WEAK * len(weak)
                             + FIT_AGAINST * len(bad)}
    return out


# --- suggesting cards --------------------------------------------------------
#
# Chris, 2026-09-18, choosing "from every card" over "from your collection":
# *"from every card, with the corpus knowing the cards that are more likely to
# be in play and/or available to obtain. Budget is less a factor."* So: fit
# decides WHETHER a card is offered, how much it is played decides the ORDER,
# and a card nobody can buy is not offered at all. Price is shown, never sorted
# on.
SUGGEST_PER_LIST = 8
MIN_SUGGEST = 5
# A card with no USD price on any printing cannot be bought in paper: Alchemy
# rebalances ("A-The One Ring"), Arena-only cards, playtest cards. This is an
# EXISTENCE test, not a price, so it stays on USD whatever market a member
# reads (`prices`, plans/regional-settings.md D4): it is the one `price_usd`
# outside `prices.py` and the ingest, on purpose.
_OBTAINABLE = ("EXISTS(SELECT 1 FROM printing p WHERE p.oracle_id = c.oracle_id"
               " AND p.price_usd IS NOT NULL)")
# ...which is a PAPER rule. On Arena those same cards are the ones you craft:
# 922 Historic-legal cards have no USD price, 216 of them `A-` rebalances,
# and in Historic every one of them is obtainable (plans/brew.md D2, measured
# 2026-10-08). Scryfall's legality list for an Arena format IS the list of
# what Arena offers, so there obtainable means legal and nothing more. Brawl
# is Scryfall's Arena Brawl and has the same 922.
ARENA_FORMATS = frozenset({"historic", "brawl"})


def obtainable(fmt: str) -> str:
    """SQL over card alias `c`: can a player of `fmt` get this card? Legality
    is checked separately by every caller; this is the part legality misses.
    Paper formats keep the paper-price rule byte-for-byte."""
    return "1=1" if (fmt or "").lower() in ARENA_FORMATS else _OBTAINABLE


def _played(conn: sqlite3.Connection, fmt: str) -> tuple[dict[str, int], str]:
    """(oracle_id -> rank, 1 = most played; what the rank is). EDHREC's rank
    for Commander; for a constructed format, how many of ITS tournament decks
    run the card -- the same population the themes were read against."""
    source = _source(fmt)
    if source and source[0]:
        running = population(conn, fmt).get("_running") or {}
        order = sorted(running, key=lambda o: -running[o])
        return {o: i + 1 for i, o in enumerate(order)}, f"most played in {source[2]}"
    key = ("edhrec", db.corpus_epoch(conn))
    if key not in _POP_CACHE:
        for k in [k for k in _POP_CACHE if k[0] == "edhrec"]:
            del _POP_CACHE[k]
        _POP_CACHE[key] = {o: r for o, r in conn.execute(
            "SELECT oracle_id, edhrec_rank FROM card WHERE edhrec_rank IS NOT NULL")}
    return _POP_CACHE[key], "EDHREC rank"


def suggest(conn: sqlite3.Connection, deck_id: int, src: str = "",
            per_list: int = SUGGEST_PER_LIST, max_price: float | None = None) -> list[dict]:
    """Cards that fit what THIS deck is doing, one or two lists per theme.

    For each theme: `enablers` (cards that GIVE what the deck's payoffs want --
    Consider for a graveyard deck) and `payoffs` (cards that WANT what the deck
    is already full of). A theme that is `underfed` lists its enablers first,
    because that is the list the deck needs.

    Offered only when legal in the deck's format, inside its colour identity,
    not already in it, and obtainable there (`obtainable`: buyable in paper,
    or simply legal in an Arena format). Ordered by how much the card is
    PLAYED -- EDHREC rank in Commander, tournament decks running it in a
    constructed format -- so the list is the fitting cards people actually
    run, not the 1,837 cards that technically fill a graveyard.

    NOT offered: cards that merely ARE the theme's type. Every artifact "feeds"
    an artifact deck, and a list of the 8 most played artifacts is Sol Ring
    and seven mana rocks -- true, and no use to anyone.

    `fit` is what scores a named card; this is what names them. Broad wants
    ("artifact or creature") never qualify a card here.
    """
    prof = deck_profile(conn, deck_id, src)
    if not prof["reliable"] or not prof["themes"]:
        return []
    from .combos import deck_identity
    fmt = prof["format"]
    ident = deck_identity(conn, deck_id)
    in_deck = {r[0] for r in conn.execute(
        f"SELECT oracle_id FROM {src}deck_card WHERE deck_id = ?", (deck_id,))}
    played, ranked_by = _played(conn, fmt)
    # In a constructed format "likely to be in play" means in play in THIS
    # deck's archetype. Ordered by the format alone, Boros Energy (deck 194)
    # was offered Urza's Saga and Ulamog -- Modern's most played cards with a
    # token clause on them. What other Boros Energy decks run comes first; the
    # format breaks ties and orders everything they do not run.
    peers: dict[str, int] = {}
    archetype = None
    source = _source(fmt)
    if source and source[0] and not src:
        from .archetypes import classify_deck
        cls = classify_deck(conn, deck_id, fmt)
        if cls["kind"] in ("archetype", "declared"):
            peers = dict(conn.execute(
                "SELECT dc.oracle_id, COUNT(DISTINCT dc.deck_id) FROM corpus.meta_deck_card dc"
                " JOIN corpus.meta_deck d ON d.id = dc.deck_id"
                " JOIN corpus.meta_event e ON e.id = d.event_id"
                " WHERE e.format = ? AND d.archetype = ? AND dc.zone = 'main'"
                " AND dc.oracle_id IS NOT NULL GROUP BY dc.oracle_id",
                (fmt, cls["archetype"])).fetchall())
            if peers:
                archetype = cls["archetype"]
                ranked_by = f"most played in {archetype}, then in {source[2]}"
    by = {r["subject"]: r for r in prof["subjects"]}
    out = []
    for sub in prof["themes"]:
        row = by[sub]
        # A theme's subject, and what folds into it when a deck is read.
        names = [sub, *[k for k, v in _CANON.items() if v == sub]]
        gives = names + [f for a, fr in _ALSO_SUPPLIES.items() if a == sub for f in fr]
        lists = []
        mkt = prices.market(conn)
        for side, subjects, role in ((GIVES, gives, "enablers"), (WANTS, names, "payoffs")):
            marks = ",".join("?" * len(subjects))
            rows = conn.execute(f"""
                SELECT c.oracle_id, c.name, c.color_identity, m.how, m.subject,
                       {prices.cheapest_sql(mkt, "c.oracle_id", "printing", "p")},
                       EXISTS(SELECT 1 FROM collection_item ci WHERE ci.oracle_id = c.oracle_id)
                  FROM card_mechanic m JOIN card c ON c.oracle_id = m.oracle_id
                 WHERE m.side = ? AND m.subject IN ({marks}) AND m.broad = 0 AND m.shared = 0
                   AND EXISTS(SELECT 1 FROM legality l WHERE l.oracle_id = c.oracle_id
                              AND l.format = ? AND l.status = 'legal')
                   AND {obtainable(fmt)}""", (side, *subjects, fmt)).fetchall()
            seen: dict[str, dict] = {}
            for oid, name, ci, how, fact_subject, price, owned in rows:
                if oid in in_deck or oid in seen or oid not in played:
                    continue
                if not set(json.loads(ci or "[]")) <= ident:
                    continue
                # A CEILING when the player set one, never a sort key.
                if max_price is not None and not owned and (price or 0) > max_price:
                    continue
                seen[oid] = {"oracle_id": oid, "name": name, "how": how, "via": fact_subject,
                             "price": price, "owned": bool(owned), "rank": played[oid],
                             "peers": peers.get(oid, 0)}
            # Where the archetype runs enough of them, offer only those: a card
            # no Boros Energy deck has ever played is not "likely to be in play".
            run = [r for r in seen.values() if r["peers"]]
            pool = run if len(run) >= 3 else list(seen.values())
            picks = sorted(pool, key=lambda r: (-r["peers"], r["rank"]))[:per_list]
            # A list of one is not a list: "legendary cards -- enablers: Living
            # Laser" and Modern's single extra-combat card were both true.
            if len(seen) >= MIN_SUGGEST:
                lists.append({"role": role, "cards": picks, "of": len(seen)})
        if row["underfed"]:
            lists.sort(key=lambda l: l["role"] != "enablers")
        if lists:
            words, counted = _PAGE_WORDS.get(sub, (("payoff", "payoffs"), None))
            out.append({"subject": sub, "label": label(sub), "kind": kind(sub),
                        "underfed": row["underfed"], "payoff_words": list(words),
                        "ranked_by": ranked_by, "archetype": archetype, "lists": lists})
    return out

