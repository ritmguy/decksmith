"""mechanics reads a co-worker's parse; these pin what it must and must not read.

Synthetic readings, shaped like the real JSON, so the adapter is tested on a
machine that has never seen the 544MB file -- the same choice as
`test_magnitude`. Each reading below was copied down from the real card's and
cut to the fields `mechanics.read` looks at. The handful of tests at the bottom
that DO open the real file skip when it is absent.
"""
import json
import sqlite3
from pathlib import Path

import pytest

from decksmith import mechanics
from decksmith.mechanics import Fact, GIVES, HOSTILE, WANTS

ROOT = Path(__file__).resolve().parent.parent
VOCAB = mechanics.Vocab(frozenset({"Zombie", "Goblin", "Human", "Soldier", "Elf"}))


def eff(action, text="", **kw):
    """One effect with the source's defaults. `duration` is 'instant' on
    purpose: it is the commonest value in the file and it is a type word."""
    e = {"action": action, "text": text, "owner": "you", "subject": "you",
         "zone_from": "none", "zone_to": "none", "duration": "instant",
         "object": None, "target": {"class": None, "controller": "none", "filter": None},
         "amount": {"kind": "none", "measure": None}, "when": None, "token": None}
    e.update(kw)
    return e


def ab(kind, text, effects=(), **kw):
    return {"kind": kind, "text": text, "effects": list(effects), "trigger": None,
            "cost": None, "alt_cost": None, "keyword": None, **kw}


def card(*abilities):
    return {"abilities": list(abilities)}


def trig(event, controller="you", actor="any", obj=None):
    return {"event": event, "object_controller": controller, "actor": actor, "object": obj}


def obj(cls, *filters, how="target"):
    return {"class": cls, "how": how, "filters": [{"kind": "type", "text": f} for f in filters]}


def facts(c):
    return mechanics.read(c, VOCAB)


def sides(c, subject):
    return {(f.side, f.how, f.broad) for f in facts(c) if f.subject == subject}


# --- the two cards the work was started for ----------------------------------

EMRY = card(
    ab("keyword", "affinity for artifacts", keyword="Affinity For Artifacts"),
    ab("triggered", "When ~ enters, mill four cards.", trigger=trig("enters", "self"),
       effects=[eff("MILL", "mill four cards", zone_from="library", zone_to="graveyard")]),
    ab("activated", "{T}: Choose target artifact card in your graveyard. You may cast that card this turn.",
       effects=[eff("CHOOSE_TARGETS", "Choose target artifact card in your graveyard",
                    zone_from="graveyard", object=obj("card", "artifact card")),
                eff("PLAY_CARD", "You may cast that card this turn", object=obj("card"))]))


def test_emry_wants_artifacts_without_being_one():
    """A Merfolk Wizard whose two artifact references are a keyword and a
    CHOOSE_TARGETS filter -- the two things the flat `ability_index` drops."""
    assert sides(EMRY, "artifact") == {(WANTS, "keyword", False), (WANTS, "recursion", False)}
    assert Fact(GIVES, "graveyard", "fills") in facts(EMRY)


CONSIDER = card(ab("spell", "Surveil 1. Draw a card.", effects=[
    eff("SURVEIL", "Surveil 1", zone_from="library"), eff("DRAW", "Draw a card")]))
PONDER = card(ab("spell", "Look at the top three cards of your library. Draw a card.", effects=[
    eff("LOOK", "Look at the top three cards", zone_from="library"), eff("DRAW", "Draw a card")]))


def test_consider_fills_the_graveyard_and_ponder_does_not():
    assert facts(CONSIDER) == {Fact(GIVES, "graveyard", "fills")}
    assert facts(PONDER) == set()


# --- hostile is not wanting --------------------------------------------------

def test_removal_is_hostile_never_a_want():
    """542 cards name artifacts only to destroy them. A text search for the
    word offers every one of them to the affinity deck."""
    vandalblast = card(ab("spell", "Destroy target artifact you don't control.", effects=[
        eff("DESTROY", owner="opp", subject="opponent", object=obj("artifact"),
            zone_from="battlefield", zone_to="graveyard")]))
    assert sides(vandalblast, "artifact") == {(HOSTILE, "answers", False)}


def test_symmetric_sweep_is_distinguished_from_an_answer():
    austere = card(ab("spell", "Destroy all artifacts.", effects=[
        eff("DESTROY", owner="both", subject="each_player", object=obj("artifact", how="each"))]))
    assert sides(austere, "artifact") == {(HOSTILE, "sweeps", False)}


def test_both_owners_is_friendly_when_the_action_is():
    """Open the Vaults returns EVERYONE's artifacts and is `owner='both'`. It
    is the artifact deck's best card, not a sweep."""
    vaults = card(ab("spell", "Return all artifact cards from all graveyards to the battlefield.", effects=[
        eff("RETURN_TO_BATTLEFIELD", owner="both", subject="owner_of", zone_from="graveyard",
            zone_to="battlefield", object=obj("card", "artifact", how="each"))]))
    assert (WANTS, "recursion", False) in sides(vaults, "artifact")
    assert not any(f.side == HOSTILE for f in facts(vaults))


def test_graveyard_hate_sweeps_and_reanimation_wants():
    rip = card(ab("triggered", "When this enchantment enters, exile all graveyards.",
                  trigger=trig("enters", "self"), effects=[
        eff("EXILE", owner="both", subject="each_player", zone_from="graveyard", zone_to="exile",
            object=obj("zone", "graveyards", how="each"))]))
    # (It has an enter trigger of its own, which is what a blink effect reuses.)
    assert facts(rip) == {Fact(HOSTILE, "graveyard", "sweeps"), Fact(GIVES, "etb", "produces")}
    animate = card(ab("triggered", "When this Aura enters, return enchanted creature card to the battlefield.",
                      trigger=trig("enters", "self"), effects=[
        eff("RETURN_TO_BATTLEFIELD", zone_from="graveyard", zone_to="battlefield", object=obj("card"))]))
    assert facts(animate) == {Fact(WANTS, "graveyard", "recursion"), Fact(GIVES, "etb", "produces")}


def test_exile_as_a_way_station_is_reanimation_not_hate():
    """Living Death. The first live run told deck 196 -- a Meren deck -- that
    its own finisher "sweeps your graveyard"."""
    each = dict(owner="both", subject="each_player")
    living = card(ab("spell", "Each player exiles all creature cards from their graveyard, "
                              "sacrifices all creatures, then puts the exiled cards onto the battlefield.", effects=[
        eff("EXILE", zone_from="graveyard", zone_to="exile", object=obj("card", "creature card", how="each"), **each),
        eff("SACRIFICE", zone_from="battlefield", zone_to="graveyard", object=obj("creature", how="each"), **each),
        eff("PUT_ONTO_BATTLEFIELD", zone_from="exile", zone_to="battlefield", object=obj("card", how="each"), **each)]))
    got = facts(living)
    assert Fact(WANTS, "graveyard", "recursion") in got
    assert not any(f.side == HOSTILE and f.subject == "graveyard" for f in got)


# --- the multi-type rule -----------------------------------------------------

def test_a_list_of_generic_types_is_broad():
    dispute = card(ab("spell", "As an additional cost, sacrifice an artifact or creature.",
                      cost={"sacrifice": [{"count": 1, "what": "artifact or creature"}]}))
    assert sides(dispute, "artifact") == {(WANTS, "cost", True)}


def test_a_compound_is_not_a_list():
    """"Artifact creatures you control" is the most artifact-deck sentence
    there is. It names one kind of thing."""
    overseer = card(ab("activated", "{T}: Put a +1/+1 counter on each artifact creature you control.",
                       effects=[eff("PUT_COUNTER", object=obj("creature", "artifact creature", how="each"))]))
    assert sides(overseer, "artifact") == {(WANTS, "supports", False)}


def test_instant_or_sorcery_is_one_idea():
    snap = card(ab("triggered", "When ~ enters, target instant or sorcery card in your graveyard gains flashback.",
                   trigger=trig("enters", "self"), effects=[
        eff("GRANT_KEYWORD", zone_from="graveyard", object=obj("card", "instant or sorcery card"))]))
    assert sides(snap, "instant") == {(WANTS, "recursion", False)}
    assert sides(snap, "sorcery") == {(WANTS, "recursion", False)}


def test_a_list_of_subtypes_is_narrow_and_survives_the_sources_comma_split():
    """Sram. The source cuts the trigger at the first comma, so the JSON's own
    clause reads "Whenever you cast an Aura" and the rest lands in the EFFECT
    text. Read from the JSON alone he is an Aura card and nothing else."""
    sram = card(ab("triggered", "Whenever you cast an Aura, Equipment, or Vehicle spell, draw a card.",
                   trigger=trig("cast_spell", "any", "you"),
                   effects=[eff("DRAW", "Equipment, or Vehicle spell, draw a card")]))
    got = {f.subject: f for f in facts(sram)}
    # (And a draw on every such cast is a draw engine: `draw` is the 12th.)
    assert got.pop("draw") == Fact(GIVES, "draw", "produces")
    assert set(got) == {"aura", "equipment", "vehicle"}
    # Narrow -- and SHARED: any one of the three satisfies it.
    assert all(f == Fact(WANTS, s, "trigger", False, True) for s, f in got.items())


def test_a_compound_of_two_tribes_is_not_a_choice():
    lord = card(ab("static", "Elf Soldiers you control get +1/+1.", effects=[
        eff("BUFF", object=obj("creature", "Elf Soldiers you control", how="each"))]))
    assert {f for f in facts(lord)} == {Fact(WANTS, "elf", "supports"), Fact(WANTS, "soldier", "supports")}


def test_a_shared_want_counts_only_where_the_deck_runs_the_subject(tmp_path):
    """Deck 193: an Equipment deck with 14 Equipment and ONE Aura read as
    "built around Auras", on five payoffs of which four say "Aura or Equipment"
    (Sram, Sigarda's Aid, Ardenn, Open the Armory)."""
    either = [("wants", "aura", "trigger", 0, 1), ("wants", "equipment", "trigger", 0, 1)]
    fx = {f"sram{i}": either for i in range(4)}
    types = {**{f"eq{i}": ["Artifact"] for i in range(5)}, "aura0": ["Enchantment"]}
    conn = _population(tmp_path, {1: list(fx) + list(types), 2: ["x"]}, fx, types_by_card=types)
    # Subtypes live in their own column; give the fixture's cards theirs.
    conn.execute("UPDATE corpus.card SET subtypes='[\"Equipment\"]' WHERE oracle_id LIKE 'eq%'")
    conn.execute("UPDATE corpus.card SET subtypes='[\"Aura\"]' WHERE oracle_id='aura0'")
    conn.commit(); mechanics._POP_CACHE.clear()
    row = {r["subject"]: r for r in mechanics.deck_profile(conn, 1, "corpus.")["subjects"]}
    assert row["equipment"]["wants"] == 4 and row["equipment"]["theme"]
    assert "aura" not in row or row["aura"]["wants"] == 0


def test_negations_are_not_references():
    doom = card(ab("spell", "Destroy target nonartifact creature. Sacrifice a non-Zombie creature.", effects=[
        eff("DESTROY", owner="opp", object=obj("creature", "nonartifact")),
        eff("SACRIFICE", object=obj("creature", "non-Zombie creature"))]))
    assert not {f for f in facts(doom) if f.subject in ("artifact", "zombie")}


# --- aliases -----------------------------------------------------------------

def test_words_that_mean_a_type_without_naming_it():
    jhoira = card(ab("triggered", "Whenever you cast a historic spell, draw a card.",
                     trigger=trig("cast_spell", "any", "you"), effects=[eff("DRAW", "draw a card")]))
    assert sides(jhoira, "artifact") == {(WANTS, "trigger", False)}     # and not broad
    assert "spellcast" not in {f.subject for f in facts(jhoira)}
    rebuke = card(ab("keyword", "improvise", keyword="Improvise"))
    assert facts(rebuke) == {Fact(WANTS, "artifact", "keyword")}
    troll = card(ab("keyword", "dredge 6", keyword="Dredge"))
    assert facts(troll) == {Fact(WANTS, "graveyard", "keyword")}


def test_protection_from_a_thing_is_not_wanting_it():
    assert facts(card(ab("keyword", "protection from artifacts", keyword="Protection From Artifacts"))) == set()


# --- two bugs the real file produced on the first run ------------------------

def test_the_duration_value_instant_is_not_a_card_type():
    """`"duration": "instant"` is on most effects in the file. Read as a type
    word, nine cards in ten wanted instants."""
    ring = card(ab("activated", "{T}: Add {C}{C}.", effects=[eff("ADD_MANA", "Add {C}{C}")]))
    nested = card(ab("static", "x", effects=[eff("REPLACE", replace={"instead": {"duration": "instant"}})]))
    assert facts(ring) == set() and facts(nested) == set()


def test_a_timing_restriction_is_not_a_card_type():
    """magic.db files "Activate only as a sorcery" as a `when.all` entry with
    `asks: "timing"`. Read as a condition it was `wants sorcery`, which
    `_CANON` reads as `spellcast`: 477 false wants (2026-10-13). A real
    condition after "only if" is still read."""
    def timed(text):
        when = {"all": [{"asks": "timing", "measure": None, "not": False, "subject": None,
                         "text": text, "toll": {"amount": 0, "kind": "free",
                                                "text": "yours to choose", "unit": None}}],
                "else": None}
        return card(ab("activated", f"{{T}}: Untap target permanent. {text}.",
                       effects=[eff("UNTAP", "Untap target permanent", when=when)]))
    assert facts(timed("Activate only as a sorcery")) == set()
    assert facts(timed("Activate only during your turn")) == set()
    assert facts(timed("Activate only during your upkeep and only if you control "
                       "three or more artifacts")) == {Fact(WANTS, "artifact", "condition")}
    assert facts(timed("Activate only if you control an enchantment and only as a "
                       "sorcery")) == {Fact(WANTS, "enchantment", "condition")}
    # The same words as a real condition (`asks` not timing) are still read.
    real_cond = card(ab("activated", "x", effects=[eff("DRAW", "x", when={"all": [
        {"asks": "you_have", "text": "if you've cast an instant or sorcery spell this turn",
         "measure": None, "not": False, "subject": None}], "else": None})]))
    assert {f.subject for f in facts(real_cond)} >= {"instant", "sorcery"}


def test_this_enchantment_is_the_card_itself():
    rip = card(ab("triggered", "When this enchantment enters, you gain 1 life.",
                  trigger=trig("enters", "self"), effects=[eff("GAIN_LIFE", "you gain 1 life")]))
    assert facts(rip) == {Fact(GIVES, "lifegain", "produces"), Fact(GIVES, "etb", "produces")}
    becomes = card(ab("static", "~ is an enchantment.", effects=[
        eff("TYPE_CHANGE", object={"class": "enchantment", "how": "self", "filters": []})]))
    assert facts(becomes) == set()


# --- mechanics ---------------------------------------------------------------

def test_spellcast_is_told_from_a_creature_cast_trigger_by_the_text():
    """Beast Whisperer and Guttersnipe read identically in the JSON trigger:
    `event=cast_spell, object=None`."""
    t = trig("cast_spell", "any", "you")
    whisperer = card(ab("triggered", "Whenever you cast a creature spell, draw a card.",
                        trigger=t, effects=[eff("DRAW", "draw a card")]))
    snipe = card(ab("triggered", "Whenever you cast an instant or sorcery spell, ~ deals 2 damage to each opponent.",
                    trigger=t, effects=[eff("DEAL_DAMAGE", "~ deals 2 damage to each opponent",
                                            owner="opp", subject="each_opponent")]))
    monk = card(ab("triggered", "Whenever you cast a noncreature spell, create a 1/1 Monk.",
                   trigger=t, effects=[eff("CREATE_TOKEN", "create a 1/1 Monk")]))
    assert "spellcast" not in {f.subject for f in facts(whisperer)}
    assert Fact(WANTS, "spellcast", "trigger") in facts(snipe)
    assert Fact(WANTS, "spellcast", "trigger") in facts(monk)


@pytest.mark.parametrize("controller,text,wants", [
    ("any", "Whenever ~ or another creature dies, target player loses 1 life.", True),
    ("you", "Whenever another creature you control dies, draw a card.", True),
    ("self", "When this creature dies, draw a card.", False),
    ("opponent", "Whenever a creature an opponent controls dies, you gain 1 life.", False),
])
def test_death_payoffs_are_about_your_other_creatures(controller, text, wants):
    c = card(ab("triggered", text, trigger=trig("dies", controller),
                effects=[eff("DRAW", text.split(", ")[1])]))
    assert (Fact(WANTS, "death", "trigger") in facts(c)) is wants


def test_a_sac_outlet_kills_your_other_creatures():
    seer = card(ab("activated", "Sacrifice a creature: Scry 1.",
                   cost={"sacrifice": [{"count": 1, "what": "creature"}]}, effects=[eff("SCRY")]))
    elder = card(ab("activated", "Sacrifice ~: Search for a basic land.",
                    cost={"sacrifice": [{"count": 1, "what": "self"}]}, effects=[eff("SEARCH")]))
    assert {Fact(GIVES, "death", "produces"), Fact(GIVES, "sacrifice", "produces")} <= facts(seer)
    assert Fact(GIVES, "sacrifice", "produces") in facts(elder)
    assert Fact(GIVES, "death", "produces") not in facts(elder)


def test_targeted_mill_fills_and_targeted_discard_does_not():
    scour = card(ab("spell", "Target player mills two cards.", effects=[
        eff("MILL", subject="target_player", owner="opp", zone_from="library", zone_to="graveyard")]))
    rot = card(ab("spell", "Target player discards two cards.", effects=[
        eff("DISCARD", subject="target_player", owner="opp", zone_from="hand", zone_to="graveyard")]))
    assert Fact(GIVES, "graveyard", "fills") in facts(scour)
    assert Fact(GIVES, "graveyard", "fills") not in facts(rot)


def test_land_to_the_battlefield_feeds_landfall():
    cultivate = card(ab("spell", "Search your library for two basic land cards.", effects=[
        eff("PUT_ONTO_BATTLEFIELD", zone_from="library", zone_to="battlefield",
            object=obj("card", "basic land"))]))
    assert facts(cultivate) == {Fact(GIVES, "landfall", "produces")}
    assert facts(card(ab("static", "x", effects=[eff("PLAY_EXTRA_LAND")]))) == {
        Fact(GIVES, "landfall", "produces")}


def test_tokens_supply_what_they_are_and_only_to_you():
    tithe = card(ab("triggered", "x", effects=[eff("CREATE_TOKEN", token={"name": "Treasure"})]))
    assert {Fact(GIVES, "artifact", "makes"), Fact(GIVES, "treasure", "makes")} == facts(tithe)
    urza = card(ab("triggered", "x", effects=[eff("CREATE_TOKEN", token={"name": "Construct artifact"})]))
    assert Fact(GIVES, "artifact", "makes") in facts(urza)
    titan = card(ab("triggered", "x", effects=[eff("CREATE_TOKEN", token={"name": "Zombie"})]))
    assert facts(titan) == {Fact(GIVES, "zombie", "makes")}
    orchard = card(ab("triggered", "x", effects=[
        eff("CREATE_TOKEN", owner="opp", subject="opponent", token={"name": "Spirit"})]))
    assert facts(orchard) == set()


# --- the five Chris chose, 2026-09-18 ----------------------------------------

def test_going_wide_is_about_bodies_and_the_word_token():
    virtue = card(ab("static", "Creature tokens you control get +1/+1.", effects=[
        eff("BUFF", object=obj("creature", "token", how="each"))]))
    assert facts(virtue) == {Fact(WANTS, "tokens", "supports")}
    hoof = card(ab("triggered", "x", trigger=trig("enters", "self"), effects=[
        eff("BUFF", amount={"kind": "ref", "measure": {"what": "creature", "counts": "objects",
                                                       "whose": {"side": "you"}}})]))
    assert Fact(WANTS, "tokens", "scales") in facts(hoof)
    titan = card(ab("triggered", "x", effects=[eff("CREATE_TOKEN", token={"name": "Zombie", "power": 2})]))
    assert Fact(GIVES, "tokens", "makes") in facts(titan)
    # A Treasure is not a body, and a token maker naming "token" is describing itself.
    tithe = card(ab("triggered", "x", effects=[
        eff("CREATE_TOKEN", token={"name": "Treasure", "power": None}, object=obj("token", "token"))]))
    assert "tokens" not in {f.subject for f in facts(tithe)}
    assert facts(card(ab("keyword", "convoke", keyword="Convoke"))) == {Fact(WANTS, "tokens", "keyword")}
    wipe = card(ab("spell", "x", effects=[eff("DESTROY", owner="both", object=obj("creature", "token", how="each"))]))
    assert facts(wipe) == {Fact(HOSTILE, "tokens", "sweeps")}


def test_counters_means_plus_one_plus_one():
    """Meren's EXPERIENCE counter is what the old text check read as a +1/+1
    counter theme. The counter's kind is on the effect."""
    crusade = card(ab("triggered", "x", effects=[eff("PUT_COUNTER", keyword="+1/+1")]))
    meren = card(ab("triggered", "x", effects=[eff("PUT_COUNTER", keyword="experience")]))
    assert facts(crusade) == {Fact(GIVES, "counters", "produces")}
    assert facts(meren) == set()
    scales = card(ab("static", "x", effects=[eff("REPLACE", replace={
        "would": "one or more +1/+1 counters would be put on a creature you control"})]))
    assert facts(scales) == {Fact(WANTS, "counters", "supports")}
    sage = card(ab("triggered", "x", effects=[eff("PROLIFERATE")]))
    assert facts(sage) == {Fact(GIVES, "counters", "produces"), Fact(WANTS, "counters", "supports")}
    assert facts(card(ab("keyword", "evolve", keyword="Evolve"))) == {Fact(GIVES, "counters", "keyword")}


def test_blink_wants_enter_effects_and_a_permanent_with_one_gives_them():
    flick = [eff("EXILE", zone_from="battlefield", zone_to="exile", object=obj("creature")),
             eff("RETURN_TO_BATTLEFIELD", zone_from="exile", zone_to="battlefield", object=obj("card", how="ref"))]
    assert facts(card(ab("spell", "x", effects=flick))) == {Fact(WANTS, "etb", "supports")}
    # Exiling THEIR creature for good is removal, and exiling itself is not a blink effect.
    swords = card(ab("spell", "x", effects=[eff("EXILE", owner="opp", zone_from="battlefield", zone_to="exile",
                                                object=obj("creature"))]))
    assert facts(swords) == set()
    drifter = {"_types": "Creature", "abilities": [ab("triggered", "When ~ enters, draw two cards.",
               trigger=trig("enters", "self"), effects=[eff("DRAW", "draw two cards")])]}
    land = dict(drifter, _types="Land")
    assert facts(drifter) == {Fact(GIVES, "etb", "produces")} and facts(land) == set()
    pan = card(ab("static", "If an artifact or creature entering causes a triggered ability of a permanent "
                            "you control to trigger, that ability triggers an additional time.",
                  effects=[eff("OTHER")]))
    assert Fact(WANTS, "etb", "supports") in facts(pan)


def test_discard_payoffs_are_yours_not_megrims():
    ifnir = card(ab("triggered", "Whenever you cycle or discard another card, put a -1/-1 counter on each creature your opponents control.",
                    trigger=trig("other", "any", "you"), effects=[eff("PUT_COUNTER", "put a -1/-1 counter", owner="opp", keyword="-1/-1")]))
    assert facts(ifnir) == {Fact(WANTS, "discard", "trigger")}
    megrim = card(ab("triggered", "Whenever an opponent discards a card, ~ deals 2 damage to that player.",
                     trigger=trig("discard", "any", "opponent"), effects=[eff("DEAL_DAMAGE", "~ deals 2 damage", owner="opp")]))
    assert facts(megrim) == set()
    assert facts(card(ab("keyword", "madness", keyword="Madness"))) == {Fact(WANTS, "discard", "keyword")}
    mongrel = card(ab("activated", "Discard a card: ~ gets +1/+1.", cost={"discard": 1}, effects=[eff("BUFF")]))
    assert Fact(GIVES, "discard", "produces") in facts(mongrel)


def test_an_attack_deck_is_made_of_attack_triggers_its_own_included():
    aurelia = card(ab("triggered", "Whenever ~ attacks for the first time each turn, untap all creatures you control.",
                      trigger=trig("attacks", "self"), effects=[eff("UNTAP", "untap all creatures"), eff("EXTRA_COMBAT")]))
    assert facts(aurelia) == {Fact(WANTS, "attack", "trigger"), Fact(GIVES, "attack", "produces")}
    toski = card(ab("triggered", "Whenever a creature you control deals combat damage to a player, draw a card.",
                    trigger=trig("combat_damage_to_player", "you"), effects=[eff("DRAW", "draw a card")]))
    # A draw on every hit is also a draw engine (mapped 2026-10-08).
    assert facts(toski) == {Fact(WANTS, "attack", "trigger"), Fact(GIVES, "draw", "produces")}


# --- draw, mapped 2026-10-08 (plans/brew.md D17) -----------------------------

def _draws(n=1, **kw):
    return eff("DRAW", "draw", amount={"kind": "fixed", "measure": None, "value": n}, **kw)


def test_a_cantrip_is_not_a_draw_deck():
    """1,309 triggered abilities and 743 spells in the file draw you a card.
    Read as supply, every deck would be a draw deck."""
    ponder = card(ab("spell", "Draw a card.", effects=[_draws(1)]))
    visionary = {"_types": "Creature", "abilities": [ab(
        "triggered", "When this creature enters, draw a card.",
        trigger=trig("enters", "self"), effects=[_draws(1)])]}
    mind_stone = card(ab("activated", "{1}, {T}, Sacrifice this artifact: Draw a card.",
                         cost={"sacrifice": [{"count": 1, "what": "self"}]}, effects=[_draws(1)]))
    saga = card(ab("triggered", "At chapter II, draw a card.",
                   trigger=trig("chapter"), effects=[_draws(1)]))
    for c in (ponder, visionary, mind_stone, saga):
        assert "draw" not in {f.subject for f in facts(c)}
    assert facts(ponder) == facts(saga) == set()


def test_more_than_one_card_or_again_and_again_is_supply():
    divination = card(ab("spell", "Draw two cards.", effects=[_draws(2)]))
    stroke = card(ab("spell", "Target player draws X cards.", effects=[
        eff("DRAW", "draws X cards", subject="target_player", amount={"kind": "x", "measure": None})]))
    arena = card(ab("triggered", "At the beginning of your upkeep, you draw a card and you lose 1 life.",
                    trigger=trig("upkeep", "any"), effects=[_draws(1)]))
    arcanis = card(ab("activated", "{T}: Draw a card.", effects=[_draws(1)]))
    mine = card(ab("triggered", "At the beginning of each player's draw step, that player draws an additional card.",
                   trigger=trig("draw_step", "any", "each_player"),
                   effects=[_draws(1, owner="both", subject="ref")]))
    for c in (divination, stroke, arena, arcanis, mine):
        assert facts(c) == {Fact(GIVES, "draw", "produces")}
    # Mulldrifter: one-off, but two cards.
    drifter = {"_types": "Creature", "abilities": [ab(
        "triggered", "When this creature enters, draw two cards.",
        trigger=trig("enters", "self"), effects=[_draws(2)])]}
    assert Fact(GIVES, "draw", "produces") in facts(drifter)
    # A card only an opponent draws is not your supply.
    gift = card(ab("spell", "Target opponent draws two cards.", effects=[
        _draws(2, owner="opp", subject="opponent")]))
    assert facts(gift) == set()


def test_theorist_draws_on_their_turn_and_the_watcher_rewards_it():
    """The motivating case. The Theorist, Jace Beleren draws at the beginning
    of each OPPONENT's draw step; The Watcher in the Water pays off a draw
    "during an opponent's turn". Both triggers name an opponent, and neither
    is about the opponent's draws."""
    theorist = card(ab("triggered", "At the beginning of each opponent's draw step, you draw a card.",
                       trigger=trig("draw_step", "opponent", "opponent"), effects=[_draws(1)]))
    assert facts(theorist) == {Fact(GIVES, "draw", "produces")}
    watcher = card(ab("triggered", "Whenever you draw a card during an opponent's turn, "
                                   "create a 1/1 blue Tentacle creature token.",
                      trigger=trig("draw", "opponent", "you"),
                      effects=[eff("CREATE_TOKEN", token={"name": "Tentacle", "power": 1})]))
    assert Fact(WANTS, "draw", "trigger") in facts(watcher)
    vandal = card(ab("triggered", "Whenever you draw your second card each turn, put a +1/+1 counter on this creature.",
                     trigger=trig("draw", "any", "you"), effects=[eff("PUT_COUNTER", keyword="+1/+1")]))
    assert Fact(WANTS, "draw", "trigger") in facts(vandal)


def test_their_draws_are_not_yours():
    """Sheoldred's second ability and Orcish Bowmasters punish an opponent's
    draws: a different deck, skipped as Megrim is for discard. "Whenever a
    player draws" counts when it pays YOU (Krang), not when it punishes the
    drawer (Spiteful Visions)."""
    sheoldred = card(ab("triggered", "Whenever an opponent draws a card, they lose 2 life.",
                        trigger=trig("draw", "any", "opponent"),
                        effects=[eff("LOSE_LIFE", owner="opp", subject="ref")]))
    visions = card(ab("triggered", "Whenever a player draws a card, this enchantment deals 1 damage to that player.",
                      trigger=trig("draw", "any", "target_player"),
                      effects=[eff("DEAL_DAMAGE", owner="both", subject="ref")]))
    krang = card(ab("triggered", "Whenever a player draws their second card each turn, put a +1/+1 counter on ~.",
                    trigger=trig("draw", "any", "each_player"),
                    effects=[eff("PUT_COUNTER", keyword="+1/+1")]))
    assert "draw" not in {f.subject for f in facts(sheoldred) | facts(visions)}
    assert Fact(WANTS, "draw", "trigger") in facts(krang)


def test_cards_drawn_this_turn_scale_and_turn_things_on():
    kydele = card(ab("activated", "{T}: Add {C} for each card you've drawn this turn.", effects=[
        eff("ADD_MANA", amount={"kind": "ref", "measure": {
            "what": "card you've drawn this turn", "counts": "history", "whose": {"side": "you"}}})]))
    gwaihir = card(ab("static", "This spell costs {2} less to cast as long as you've drawn two or more cards this turn.",
                      effects=[eff("COST_REDUCTION", when={"all": [{"asks": "happened", "text": "as long as you've drawn two or more cards this turn",
                                                                     "measure": {"what": "you've drawn two or more cards this turn"}}]})]))
    share = card(ab("static", "x", effects=[eff("BUFF", amount={"kind": "ref", "measure": {
        "what": "opponent who drew two or more cards this", "counts": "history", "whose": {"side": "them"}}})]))
    assert facts(kydele) == {Fact(WANTS, "draw", "scales")}
    assert facts(gwaihir) == {Fact(WANTS, "draw", "condition")}
    assert facts(share) == set()


def test_a_draw_doubler_gives_draws_and_wants_them():
    archive = card(ab("static", "If you would draw a card except the first one you draw in each of your "
                                "draw steps, draw two cards instead.", effects=[eff("REPLACE", replace={
        "would": "you would draw a card except the first one",
        "instead": {"action": "DRAW", "amount": {"kind": "fixed", "value": 2}}})]))
    assert facts(archive) == {Fact(GIVES, "draw", "produces"), Fact(WANTS, "draw", "supports")}
    lab_man = card(ab("static", "If you would draw a card while your library has no cards in it, you win the game instead.",
                      effects=[eff("REPLACE", replace={"would": "you would draw a card while your library has no cards in it",
                                                       "instead": {"action": "WIN_GAME"}})]))
    assert facts(lab_man) == set()


def test_attacking_prints_one_number(tmp_path):
    """"8 attack payoffs · 0 extra combats" on Boros Energy reads as a fault."""
    fx = {f"atk{i}": [("wants", "attack", "trigger", 0, 0)] for i in range(4)}
    conn = _population(tmp_path, {1: list(fx)}, fx)
    (th,) = mechanics.themes(conn, 1, "corpus.")["themes"]
    assert th["counted"] is None and th["underfed"] is False


def test_blink_is_worded_the_way_players_say_it(tmp_path):
    """The engine files a blink spell under `wants`. A player calls it the
    enabler, so the page words the two numbers the other way round."""
    fx = {**{f"blink{i}": [("wants", "etb", "supports", 0, 0)] for i in range(4)},
          "drifter": [("gives", "etb", "produces", 0, 0)]}
    conn = _population(tmp_path, {1: list(fx)}, fx)
    (th,) = mechanics.themes(conn, 1, "corpus.")["themes"]
    assert th["payoff_words"] == ["blink effect", "blink effects"]
    assert (th["enablers"], th["counted_one"]) == (1, "card with an enter effect")


def test_tribes_are_matched_capitalised():
    """Lower-case, "human" and "soldier" read out of ordinary sentences."""
    lord = card(ab("static", "Other Zombies you control get +1/+1.", effects=[
        eff("BUFF", object=obj("creature", "Other Zombies you control", how="each"))]))
    assert sides(lord, "zombie") == {(WANTS, "supports", False)}
    prose = card(ab("static", "x", effects=[eff("BUFF", object=obj("creature", "a human touch", how="each"))]))
    assert facts(prose) == set()


# --- import ------------------------------------------------------------------

READINGS = {"Emry": EMRY, "Consider": CONSIDER, "Ponder": PONDER, "Sol Ring": PONDER,
            "Everythingamajig": EMRY, "Not In Corpus": EMRY}


@pytest.fixture
def magic_db(tmp_path):
    p = tmp_path / "magic.db"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE card_reading_current (card_name TEXT, payload TEXT)")
    c.executemany("INSERT INTO card_reading_current VALUES (?,?)",
                  [(n, json.dumps(r)) for n, r in READINGS.items()])
    c.commit(); c.close()
    return p


def _corpus(path):
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE card (oracle_id TEXT PRIMARY KEY, name TEXT, layout TEXT,
                           types TEXT, subtypes TEXT, supertypes TEXT);
        CREATE TABLE deck (id INTEGER PRIMARY KEY, format TEXT);
        CREATE TABLE deck_card (deck_id INT, oracle_id TEXT, zone TEXT, quantity INT);
    """)
    # EVERY mechanic migration, in order -- `test_magnitude` learned why: naming
    # one file froze its fixture a schema behind.
    for f in sorted((ROOT / "sql").glob("0*_mechanic*.sql")):
        c.executescript(f.read_text())
    return c


@pytest.fixture
def corpus(tmp_path):
    c = _corpus(tmp_path / "corpus.sqlite")
    c.executemany("INSERT INTO card VALUES (?,?,'normal',?,'[]','[]')", [
        ("oid-Emry", "Emry", '["Creature"]'), ("oid-Consider", "Consider", '["Instant"]'),
        ("oid-Ponder", "Ponder", '["Sorcery"]'), ("oid-Sol Ring", "Sol Ring", '["Artifact"]'),
        # The collision family: a token sharing a real card's name, and a name
        # two playable cards share. The first must not shadow, the second drops.
        ("oid-amb1", "Everythingamajig", '["Artifact"]'), ("oid-amb2", "Everythingamajig", '["Artifact"]')])
    c.execute("INSERT INTO card VALUES ('oid-tok','Emry','token','[\"Creature\"]','[]','[]')")
    c.commit()
    return c


def test_import_resolves_names_once_and_marks_every_card_read(corpus, magic_db):
    got = mechanics.import_from(corpus, magic_db)
    assert (got["cards"], got["missing"]) == (4, 0)
    ids = {r[0] for r in corpus.execute("SELECT DISTINCT oracle_id FROM card_mechanic")}
    assert ids == {"oid-Emry", "oid-Consider", "oid-Ponder", "oid-Sol Ring"}
    # Ponder has no facts and IS read: absence of facts is not absence of reading.
    assert corpus.execute("SELECT side FROM card_mechanic WHERE oracle_id='oid-Ponder'"
                          ).fetchall() == [(mechanics.READ,)]


def test_reimport_replaces_its_own_rows_and_nobody_elses(corpus, magic_db):
    """The table is shaped for decksmith's own annotation pass to write to."""
    corpus.execute("INSERT INTO card_mechanic (oracle_id, side, subject, how, broad, source)"
                   " VALUES ('oid-Ponder','gives','graveyard','fills',0,'llm:test')")
    mechanics.import_from(corpus, magic_db)
    first = corpus.execute("SELECT COUNT(*) FROM card_mechanic").fetchone()[0]
    mechanics.import_from(corpus, magic_db)
    assert corpus.execute("SELECT COUNT(*) FROM card_mechanic").fetchone()[0] == first
    assert corpus.execute("SELECT COUNT(*) FROM card_mechanic WHERE source='llm:test'").fetchone()[0] == 1


def test_missing_file_is_graceful(corpus, tmp_path):
    assert mechanics.import_from(corpus, tmp_path / "nope.db")["missing"] == 1


# --- profile and fit ---------------------------------------------------------

def _population(tmp_path, decks, facts_by_card, types_by_card=None, fmt="commander"):
    """A corpus file of `decks` ({id: [oracle_id]}), attached as `corpus` under
    an empty user -- the shape `db.connect_shared` gives every real request."""
    path = tmp_path / "pop.sqlite"
    c = _corpus(path)
    # Under `MIN_POPULATION` a field is not a population and nothing is
    # claimed, so a fixture about ONE deck gets an indifferent crowd around it.
    decks = dict(decks)
    for i in range(mechanics.MIN_POPULATION - len(decks)):
        decks[9000 + i] = ["vanilla"]
    cards = ({o for ids in decks.values() for o in ids} | set(facts_by_card)
             | set(types_by_card or {}))
    c.executemany("INSERT INTO card VALUES (?,?,'normal',?,'[]','[]')",
                  [(o, o, json.dumps((types_by_card or {}).get(o, ["Creature"]))) for o in cards])
    c.executemany("INSERT INTO deck VALUES (?,?)", [(d, fmt) for d in decks])
    c.executemany("INSERT INTO deck_card VALUES (?,?,'main',1)",
                  [(d, o) for d, ids in decks.items() for o in ids])
    c.executemany("INSERT INTO card_mechanic (oracle_id, side, subject, how, broad, shared, source)"
                  " VALUES (?,?,?,?,?,?,'t')",
                  [(o, *f, *([0] * (5 - len(f)))) for o, fs in facts_by_card.items() for f in fs])
    c.commit(); c.close()
    conn = sqlite3.connect(":memory:")
    conn.execute("ATTACH DATABASE ? AS corpus", (str(path),))
    mechanics._POP_CACHE.clear()
    return conn


WANT_GY = [("wants", "graveyard", "recursion", 0)]
FILL_GY = [("gives", "graveyard", "fills", 0)]


def _gy_world(tmp_path, n_wants_in_deck_1=4):
    """Ten decks. Nine want the graveyard with 0-2 cards; deck 1 with more."""
    wants = [f"w{i}" for i in range(6)]
    fills = [f"f{i}" for i in range(9)]
    decks = {1: wants[:n_wants_in_deck_1] + fills}
    decks.update({d: wants[: d % 3] + ["vanilla"] for d in range(2, 11)})
    fx = {**{w: WANT_GY for w in wants}, **{f: FILL_GY for f in fills},
          "consider": FILL_GY, "ponder": [], "rip": [("hostile", "graveyard", "sweeps", 0)],   # agreed below
          "broadwant": [("wants", "graveyard", "recursion", 1)],
          "tezz": [("wants", "graveyard", "recursion", 0), ("wants", "graveyard", "scales", 0)]}
    conn = _population(tmp_path, decks, fx)
    conn.execute("UPDATE corpus.card_mechanic SET agreed = 1 WHERE how = 'sweeps'")
    conn.commit()
    return conn


def test_a_theme_needs_both_the_floor_and_the_population(tmp_path):
    conn = _gy_world(tmp_path)
    p = mechanics.deck_profile(conn, 1, "corpus.")
    assert p["reliable"] and p["themes"] == ["graveyard"]
    # Two graveyard cards is above this population's 90th percentile (2) only
    # by tying it, and is under MIN_WANTS: every deck has two.
    assert mechanics.deck_profile(conn, 3, "corpus.")["themes"] == []


def test_sitting_exactly_on_the_percentile_counts(tmp_path):
    """Deck 196 runs 12 graveyard cards against a 90th percentile of 12. Judged
    by rank -- the share of decks strictly below -- that is 89% and no theme."""
    conn = _gy_world(tmp_path, n_wants_in_deck_1=3)
    pop = mechanics.population(conn)
    assert mechanics._quantile(pop["graveyard"]["wants"], pop["_n"], 0.9) == 3
    assert mechanics.deck_profile(conn, 1, "corpus.")["themes"] == ["graveyard"]


def test_broad_wants_never_make_a_theme(tmp_path):
    fx = {f"b{i}": [("wants", "artifact", "cost", 1)] for i in range(6)}
    conn = _population(tmp_path, {1: list(fx), 2: ["x"]}, fx)
    assert mechanics.deck_profile(conn, 1, "corpus.")["themes"] == []


def test_a_sac_outlet_counts_toward_graveyard_supply(tmp_path):
    fx = {"seer": [("gives", "death", "produces", 0)], "w": WANT_GY}
    conn = _population(tmp_path, {1: ["seer", "w"]}, fx)
    row = {r["subject"]: r for r in mechanics.deck_profile(conn, 1, "corpus.")["subjects"]}
    assert row["graveyard"]["supply"] == 1 and row["graveyard"]["give_cards"] == ["seer"]


def test_no_population_means_counts_and_no_claims(tmp_path):
    """A 60-card deck against Commander's population is the category error
    `audit.py` warns about."""
    conn = _population(tmp_path, {1: [f"w{i}" for i in range(6)]},
                       {f"w{i}": WANT_GY for i in range(6)}, fmt="modern")
    p = mechanics.deck_profile(conn, 1, "corpus.")
    assert not p["reliable"] and p["themes"] == []
    assert p["subjects"][0]["wants"] == 6 and p["subjects"][0]["wants_pct"] is None


def test_a_constructed_deck_is_read_by_copies_against_its_own_field(tmp_path):
    """Four Considers are four graveyard fillers, and the yardstick is the
    WHOLE format's tournament field: against its own archetype a deck is
    unusual in nothing."""
    path = tmp_path / "field.sqlite"
    c = _corpus(path)
    c.executescript("""
        CREATE TABLE meta_event (id TEXT PRIMARY KEY, format TEXT);
        CREATE TABLE meta_deck (id INTEGER PRIMARY KEY, event_id TEXT);
        CREATE TABLE meta_deck_card (deck_id INT, card_name TEXT, oracle_id TEXT,
                                     zone TEXT, count INT);
        INSERT INTO meta_event VALUES ('e1','modern');""")
    c.executemany("INSERT INTO card VALUES (?,?,'normal','[\"Creature\"]','[]','[]')",
                  [(o, o) for o in ("pay1", "pay2", "fill", "bear")])
    c.executemany("INSERT INTO card_mechanic (oracle_id, side, subject, how, source) VALUES (?,?,?,?,'t')",
                  [("pay1", "wants", "graveyard", "recursion"), ("pay2", "wants", "graveyard", "scales"),
                   ("fill", "gives", "graveyard", "fills")])
    # Twelve field decks of bears, and one that runs a playset of one payoff.
    c.executemany("INSERT INTO meta_deck VALUES (?, 'e1')", [(i,) for i in range(1, 14)])
    c.executemany("INSERT INTO meta_deck_card VALUES (?,?,?,'main',4)",
                  [(i, "bear", "bear") for i in range(1, 13)] + [(13, "pay1", "pay1")])
    # An unresolved name and a sideboard card must not reach the count.
    c.execute("INSERT INTO meta_deck_card VALUES (13,'???',NULL,'main',4)")
    c.execute("INSERT INTO meta_deck_card VALUES (13,'pay2','pay2','side',4)")
    c.execute("INSERT INTO deck VALUES (1,'modern')")
    c.executemany("INSERT INTO deck_card VALUES (1,?,'main',4)", [("pay1",), ("pay2",), ("fill",)])
    c.commit(); c.close()
    conn = sqlite3.connect(":memory:")
    conn.execute("ATTACH DATABASE ? AS corpus", (str(path),))
    mechanics._POP_CACHE.clear()
    pop = mechanics.population(conn, "modern")
    assert pop["_n"] == 13 and pop["graveyard"]["wants"] == [4]
    got = mechanics.themes(conn, 1, "corpus.")
    assert got["reliable"] and got["population_label"] == "Modern tournament decks"
    assert got["cards"] == 12
    (th,) = got["themes"]
    assert (th["payoffs"], th["enablers"]) == (8, 4)        # copies, not cards
    assert th["payoff_cards"] == ["pay1 ×4", "pay2 ×4"]     # so the list adds up to the count


def test_one_playset_is_not_a_theme_in_constructed(tmp_path):
    """Three cards make a Commander theme. By copies that is one short of a
    single playset, so the constructed floor is two playsets."""
    assert mechanics._floors(copies=True) == (8, 12)
    assert mechanics._floors(copies=False) == (mechanics.MIN_WANTS, mechanics.MIN_SUPPLY)


def test_a_corpus_without_the_table_still_answers(tmp_path):
    path = tmp_path / "old.sqlite"
    c = sqlite3.connect(path)
    c.executescript("""CREATE TABLE card (oracle_id TEXT, name TEXT, types TEXT, subtypes TEXT, supertypes TEXT);
        CREATE TABLE deck (id INT, format TEXT); INSERT INTO deck VALUES (1,'commander');
        CREATE TABLE deck_card (deck_id INT, oracle_id TEXT, zone TEXT, quantity INT);""")
    c.commit(); c.close()
    conn = sqlite3.connect(":memory:")
    conn.execute("ATTACH DATABASE ? AS corpus", (str(path),))
    p = mechanics.deck_profile(conn, 1, "corpus.")
    assert p["subjects"] == [] and not p["reliable"]


def test_consider_outranks_ponder_in_a_graveyard_deck_and_nowhere_else(tmp_path):
    conn = _gy_world(tmp_path)
    got = mechanics.fit(conn, 1, ["consider", "ponder", "rip", "broadwant", "tezz"], "corpus.")
    assert got["consider"]["score"] == mechanics.FIT_STRONG
    assert got["ponder"]["score"] == 0 and got["ponder"]["feeds"] == []
    assert got["rip"]["score"] == mechanics.FIT_AGAINST
    assert got["broadwant"]["score"] == mechanics.FIT_WEAK
    # Two graveyard facts on one card are one reason, said once.
    assert got["tezz"]["score"] == mechanics.FIT_STRONG and len(got["tezz"]["fed_by"]) == 2
    # The same two cards, in a deck with no graveyard theme.
    flat = mechanics.fit(conn, 3, ["consider", "ponder"], "corpus.")
    assert flat["consider"]["score"] == flat["ponder"]["score"] == 0


def test_being_the_type_feeds_a_type_theme(tmp_path):
    fx = {f"p{i}": [("wants", "artifact", "scales", 0)] for i in range(4)}
    conn = _population(tmp_path, {1: list(fx), 2: ["x"]}, fx,
                       types_by_card={"rock": ["Artifact"], "bear": ["Creature"]})
    got = mechanics.fit(conn, 1, ["rock", "bear"], "corpus.")
    assert got["rock"]["feeds"] == [{"subject": "artifact", "how": "is", "underfed": False}]
    assert got["bear"]["score"] == 0


# --- what a page prints ------------------------------------------------------

@pytest.mark.parametrize("subject,said", [
    ("graveyard", "the graveyard"), ("death", "creatures dying"),
    ("artifact", "artifacts"), ("sorcery", "sorceries"), ("aura", "Auras"),
    ("equipment", "Equipment"), ("angel", "Angels"), ("elf", "Elves"),
    ("fox", "Foxes"), ("faerie", "Faeries"), ("merfolk", "Merfolk"),
    ("legendary", "legendary cards"), ("draw", "drawing cards")])
def test_a_subject_is_said_the_way_a_player_says_it(subject, said):
    assert mechanics.label(subject) == said


def test_the_page_lists_themes_only_and_says_what_each_number_counts(tmp_path):
    conn = _gy_world(tmp_path)
    got = mechanics.themes(conn, 1, "corpus.")
    assert got["reliable"] and got["population"] == 10 and got["unread"] == got["cards"]
    (th,) = got["themes"]
    assert (th["label"], th["kind"], th["counted"]) == ("the graveyard", "mechanic", "enablers")
    assert th["payoffs"] == 4 and th["enablers"] == 9 and len(th["enabler_cards"]) == 9
    # Ten decks share no theme with it, so there is nobody to be underfed against.
    assert th["underfed"] is False and th["typical_enablers"] is None


def test_underfed_is_judged_against_decks_doing_the_same_thing(tmp_path):
    """Not the whole population: the median Commander deck has ONE way to kill
    its own creatures, so against it deck 192's 8 death payoffs on 2 outlets
    read as comfortably fed."""
    wants, fills = [f"w{i}" for i in range(4)], [f"f{i}" for i in range(10)]
    decks = {d: wants + fills for d in range(2, 2 + mechanics.MIN_THEME_DECKS)}
    decks[1] = wants + fills[:1]                       # same payoffs, one enabler
    decks.update({d: ["vanilla"] for d in range(100, 400)})   # and a big indifferent crowd
    fx = {**{w: WANT_GY for w in wants}, **{f: FILL_GY for f in fills}}
    conn = _population(tmp_path, decks, fx)
    (th,) = mechanics.themes(conn, 1, "corpus.")["themes"]
    assert th["underfed"] and th["typical_enablers"] == 10
    (ok,) = mechanics.themes(conn, 2, "corpus.")["themes"]
    assert not ok["underfed"]


def test_instants_and_sorceries_are_one_theme(tmp_path):
    """`spellcast`, `instant` and `sorcery` were the three commonest themes in
    the corpus -- 131, 129 and 119 decks, largely the same decks."""
    fx = {"snap": [("wants", "instant", "recursion", 0, 1), ("wants", "sorcery", "recursion", 0, 1)],
          "snipe": [("wants", "spellcast", "trigger", 0, 0)],
          "mage": [("wants", "sorcery", "tutor", 0, 0)]}
    types = {"bolt": ["Instant"], "rift": ["Sorcery"], "opt": ["Instant"]}
    conn = _population(tmp_path, {1: list(fx) + list(types), 2: ["x"]}, fx, types_by_card=types)
    (th,) = mechanics.themes(conn, 1, "corpus.")["themes"]
    assert th["subject"] == "spellcast" and th["payoffs"] == 3 and th["enablers"] == 3
    assert th["counted"] == "instants and sorceries"


# --- the second annotator: Forge ---------------------------------------------

@pytest.mark.parametrize("script,swept", [
    # Austere Command: no controller on the type, so everyone's.
    ("SVar:X:DB$ DestroyAll | ValidCards$ Artifact | SpellDescription$ Destroy all artifacts.", {"artifact"}),
    ("SVar:X:DB$ DestroyAll | ValidCards$ Artifact,Enchantment", {"artifact", "enchantment"}),   # Bane of Progress
    # Vandalblast, and an overloaded one-sided wipe: theirs only.
    ("A:SP$ Destroy | ValidTgts$ Artifact.YouDontCtrl", set()),
    ("A:SP$ DestroyAll | ValidCards$ Artifact.OppCtrl", set()),
    # Rest in Peace has no target. Bojuka Bog does -- you choose whose graveyard.
    ("SVar:X:DB$ ChangeZoneAll | ChangeType$ Card | Origin$ Graveyard | Destination$ Exile", {"graveyard"}),
    ("SVar:X:DB$ ChangeZoneAll | ValidTgts$ Player | Origin$ Graveyard | Destination$ Exile | ChangeType$ Card", set()),
    # Living Death and Scrap Mastery: what leaves comes straight back.
    ("A:SP$ ChangeZoneAll | ChangeType$ Artifact | Origin$ Graveyard | Destination$ Exile\n"
     "SVar:S:DB$ SacrificeAll | ValidCards$ Artifact\n"
     "SVar:R:DB$ ChangeZone | Defined$ Remembered | Origin$ Exile | Destination$ Battlefield", set()),
    ("", set()),
])
def test_forge_says_who_an_effect_touches(script, swept):
    assert mechanics.forge_sweeps(script) == swept


def test_a_round_trip_is_not_a_sweep_in_our_reading_either():
    """Scrap Mastery read as "sweeps artifacts" and is an artifact deck's card."""
    each = dict(owner="both", subject="each_player")
    scrap = card(ab("spell", "x", effects=[
        eff("EXILE", zone_from="graveyard", zone_to="exile", object=obj("card", "artifact card", how="each"), **each),
        eff("SACRIFICE", zone_from="battlefield", zone_to="graveyard", object=obj("artifact", how="each"), **each),
        eff("PUT_ONTO_BATTLEFIELD", zone_from="exile", zone_to="battlefield", object=obj("card", how="each"), **each)]))
    assert not [f for f in facts(scrap) if f.side == HOSTILE]
    assert Fact(WANTS, "artifact", "recursion") in facts(scrap)


def _with_forge(magic_db, scripts):
    c = sqlite3.connect(magic_db)
    c.execute("CREATE TABLE forge_card (name TEXT, script TEXT)")
    c.executemany("INSERT INTO forge_card VALUES (?,?)", scripts.items())
    wipe = card(ab("spell", "Destroy all artifacts.", effects=[
        eff("DESTROY", owner="both", subject="each_player", object=obj("artifact", how="each"))]))
    c.executemany("INSERT INTO card_reading_current VALUES (?,?)",
                  [(n, json.dumps(wipe)) for n in ("Consider", "Ponder")])
    c.execute("DELETE FROM card_reading_current WHERE rowid IN (SELECT MIN(rowid) FROM"
              " card_reading_current WHERE card_name IN ('Consider','Ponder') GROUP BY card_name)")
    c.commit(); c.close()


def test_a_sweep_is_believed_only_where_forge_agrees(corpus, magic_db):
    """Both cards READ as an artifact sweep. Forge says one of them is
    one-sided, so only the other may ever reach a page. 160 of 309 sweeps on
    the real file are ours alone: Plaguecrafter's edict, Stony Silence."""
    _with_forge(magic_db, {"Consider": "A:SP$ DestroyAll | ValidCards$ Artifact",
                           "Ponder": "A:SP$ DestroyAll | ValidCards$ Artifact.OppCtrl"})
    got = mechanics.import_from(corpus, magic_db)
    assert got["sweeps_agreed"] == 1
    agreed = dict(corpus.execute("SELECT oracle_id, agreed FROM card_mechanic WHERE how='sweeps'"))
    assert agreed == {"oid-Consider": 1, "oid-Ponder": 0}
    queue = mechanics.crosscheck(corpus, magic_db)["artifact"]
    assert (queue["both"], queue["ours_only"], queue["forge_only"]) == (["Consider"], ["Ponder"], [])


def test_the_page_warns_only_on_an_agreed_sweep(tmp_path):
    fx = {**{f"p{i}": [("wants", "artifact", "scales", 0, 0)] for i in range(4)},
          "austere": [("hostile", "artifact", "sweeps", 0, 0)],
          "edict": [("hostile", "artifact", "sweeps", 0, 0)]}
    conn = _population(tmp_path, {1: list(fx)}, fx)
    conn.execute("UPDATE corpus.card_mechanic SET agreed = 1 WHERE oracle_id = 'austere'")
    conn.commit(); mechanics._POP_CACHE.clear()
    (th,) = mechanics.themes(conn, 1, "corpus.")["themes"]
    assert th["sweepers"] == ["austere"]          # `edict` was never confirmed
    assert mechanics.fit(conn, 1, ["austere", "edict"], "corpus.")["edict"]["against"] == []


# --- suggesting cards --------------------------------------------------------

def _suggest_world(tmp_path):
    """A graveyard deck (deck 1) in a population of indifferent ones, with a
    pool of candidates around it."""
    wants, fills = [f"w{i}" for i in range(4)], [f"f{i}" for i in range(3)]
    pool = {f"cand{i}": FILL_GY for i in range(6)}
    fx = {**{w: WANT_GY for w in wants}, **{f: FILL_GY for f in fills}, **pool,
          "banned": FILL_GY, "offcolour": FILL_GY, "digital": FILL_GY,
          "broad": [("gives", "graveyard", "fills", 1, 0)], "ponder": []}
    conn = _population(tmp_path, {1: wants + fills}, fx)
    c = conn
    c.executescript("""
        CREATE TABLE corpus.legality (oracle_id TEXT, format TEXT, status TEXT);
        CREATE TABLE corpus.printing (oracle_id TEXT, price_usd REAL);
        CREATE TABLE collection_item (oracle_id TEXT);
        ALTER TABLE corpus.card ADD COLUMN color_identity TEXT;
        ALTER TABLE corpus.card ADD COLUMN edhrec_rank INTEGER;""")
    names = [r[0] for r in c.execute("SELECT oracle_id FROM corpus.card")]
    c.executemany("INSERT INTO corpus.legality VALUES (?, 'commander', ?)",
                  [(n, "banned" if n == "banned" else "legal") for n in names])
    c.executemany("INSERT INTO corpus.printing VALUES (?, ?)",
                  [(n, 2.0 if n != "cand0" else 50.0) for n in names if n != "digital"])
    c.execute("UPDATE corpus.card SET color_identity = CASE WHEN oracle_id='offcolour'"
              " THEN '[\"U\"]' ELSE '[\"B\"]' END")
    # cand5 is the most played, cand0 the least; ponder is more played than all.
    for i, n in enumerate(["ponder", "cand5", "cand4", "cand3", "cand2", "cand1", "cand0",
                           "banned", "offcolour", "digital", "broad"], start=1):
        c.execute("UPDATE corpus.card SET edhrec_rank=? WHERE oracle_id=?", (i, n))
    c.execute("CREATE TABLE deck_card (deck_id INT, oracle_id TEXT, zone TEXT, quantity INT)")
    c.executemany("INSERT INTO deck_card VALUES (1,?,'main',1)", [(n,) for n in wants + fills])
    c.commit()
    return c


def test_suggestions_fit_first_and_are_ordered_by_play_not_price(tmp_path, monkeypatch):
    """Chris: "from every card, with the corpus knowing the cards that are more
    likely to be in play and/or available to obtain. Budget is less a factor." """
    conn = _suggest_world(tmp_path)
    from decksmith import combos
    monkeypatch.setattr(combos, "deck_identity", lambda c, d: {"B"})
    (th,) = mechanics.suggest(conn, 1, "corpus.")
    (enablers,) = [l for l in th["lists"] if l["role"] == "enablers"]
    got = [c["name"] for c in enablers["cards"]]
    # Most played first -- and the $50 card is LAST because it is least played,
    # not because it costs $50.
    assert got == ["cand5", "cand4", "cand3", "cand2", "cand1", "cand0"]
    # Ponder is the most played card in the world and fits nothing. Banned,
    # off-colour, paper-unobtainable and broad cards are never offered; nor is
    # anything already in the deck.
    assert not {"ponder", "banned", "offcolour", "digital", "broad", "f0"} & set(got)
    # A budget is a ceiling, never the order.
    (th,) = mechanics.suggest(conn, 1, "corpus.", max_price=10)
    assert "cand0" not in [c["name"] for l in th["lists"] for c in l["cards"]]


def test_a_deck_with_no_theme_is_offered_nothing(tmp_path, monkeypatch):
    conn = _suggest_world(tmp_path)
    assert mechanics.suggest(conn, 9000, "corpus.") == []


def test_obtainable_follows_the_format():
    """922 Historic-legal cards have no USD price -- the Arena-only and
    Alchemy cards, 216 of them `A-` rebalances. In paper that means
    unobtainable; on Arena it means craftable. Paper keeps its rule exactly."""
    for paper in ("commander", "modern", "standard", "pioneer", "legacy", "pauper"):
        assert mechanics.obtainable(paper) == mechanics._OBTAINABLE
    c = sqlite3.connect(":memory:")
    c.executescript("""CREATE TABLE card (oracle_id TEXT); CREATE TABLE printing (oracle_id TEXT, price_usd REAL);
        INSERT INTO card VALUES ('paper'), ('arena'); INSERT INTO printing VALUES ('paper', 1.0), ('arena', NULL);""")

    def got(fmt):
        return {o for (o,) in c.execute(f"SELECT oracle_id FROM card c WHERE {mechanics.obtainable(fmt)}")}
    assert got("modern") == {"paper"}
    assert got("historic") == got("Historic") == got("brawl") == {"paper", "arena"}


def _field_suggest_world(tmp_path, fmt):
    """A 60-card graveyard deck in `fmt`'s field, with six fillers the field
    plays, one of which (`arena`) has no paper price at all."""
    path = tmp_path / f"{fmt}.sqlite"
    c = _corpus(path)
    c.executescript(f"""
        ALTER TABLE card ADD COLUMN color_identity TEXT;
        ALTER TABLE card ADD COLUMN edhrec_rank INTEGER;
        CREATE TABLE meta_event (id TEXT PRIMARY KEY, format TEXT);
        CREATE TABLE meta_deck (id INTEGER PRIMARY KEY, event_id TEXT);
        CREATE TABLE meta_deck_card (deck_id INT, card_name TEXT, oracle_id TEXT, zone TEXT, count INT);
        CREATE TABLE legality (oracle_id TEXT, format TEXT, status TEXT);
        CREATE TABLE printing (oracle_id TEXT, price_usd REAL);
        INSERT INTO meta_event VALUES ('e1', '{fmt}');""")
    cands = ["arena", "c1", "c2", "c3", "c4", "c5"]
    ids = ["pay1", "pay2", "bear", *cands]
    c.executemany("INSERT INTO card VALUES (?,?,'normal','[\"Creature\"]','[]','[]','[\"B\"]',NULL)",
                  [(o, o) for o in ids])
    c.executemany("INSERT INTO card_mechanic (oracle_id, side, subject, how, source) VALUES (?,?,?,?,'t')",
                  [("pay1", "wants", "graveyard", "recursion"), ("pay2", "wants", "graveyard", "scales")]
                  + [(o, "gives", "graveyard", "fills") for o in cands])
    c.executemany("INSERT INTO meta_deck VALUES (?, 'e1')", [(i,) for i in range(1, 13)])
    c.executemany("INSERT INTO meta_deck_card VALUES (?,?,?,'main',4)",
                  [(i, "bear", "bear") for i in range(1, 12)]
                  + [(12, o, o) for o in ("pay1", "pay2", *cands)])
    c.executemany("INSERT INTO legality VALUES (?,?,'legal')", [(o, fmt) for o in ids])
    c.executemany("INSERT INTO printing VALUES (?,?)", [(o, None if o == "arena" else 1.0) for o in ids])
    c.execute("INSERT INTO deck VALUES (1, ?)", (fmt,))
    c.executemany("INSERT INTO deck_card VALUES (1,?,'main',4)", [("pay1",), ("pay2",)])
    c.commit(); c.close()
    conn = sqlite3.connect(":memory:")
    conn.execute("ATTACH DATABASE ? AS corpus", (str(path),))
    conn.execute("CREATE TABLE collection_item (oracle_id TEXT)")
    mechanics._POP_CACHE.clear()
    return conn


@pytest.mark.parametrize("fmt,offered", [("historic", True), ("modern", False)])
def test_an_arena_only_card_is_offered_in_historic_and_not_in_paper(tmp_path, monkeypatch, fmt, offered):
    from decksmith import combos
    monkeypatch.setattr(combos, "deck_identity", lambda c, d: {"B"})
    conn = _field_suggest_world(tmp_path, fmt)
    (th,) = mechanics.suggest(conn, 1, "corpus.")
    names = {c["name"] for l in th["lists"] for c in l["cards"]}
    assert {"c1", "c2", "c3", "c4", "c5"} <= names
    assert ("arena" in names) is offered


def test_a_channel_land_is_not_a_graveyard_enabler():
    """Boseiju, Who Endures was the most-played "graveyard enabler" offered to a
    Meren deck. It discards ITSELF."""
    boseiju = card(ab("activated", "Channel — {1}{G}, Discard this card: Destroy target artifact.",
                      cost={"discard": 1}, effects=[eff("DESTROY", owner="opp", object=obj("artifact"))]))
    assert not {f for f in facts(boseiju) if f.side == GIVES}


# --- the real file: hand-checked anchors -------------------------------------

REAL = ROOT / "data" / "db" / "magic.db"
real = pytest.mark.skipif(not REAL.exists(), reason="magic.db is a local, unshared input")


@pytest.fixture(scope="module")
def reading():
    from decksmith import db
    vocab = mechanics.vocabulary(db.connect_corpus())
    mag = sqlite3.connect(f"file:{REAL}?mode=ro", uri=True)

    def get(name):
        row = mag.execute("SELECT payload FROM card_reading_current WHERE card_name=?",
                          (name,)).fetchone()
        return mechanics.read(row[0], vocab)
    return get


@real
@pytest.mark.parametrize("name,expected", [
    ("Emry, Lurker of the Loch", Fact(WANTS, "artifact", "keyword")),
    ("Emry, Lurker of the Loch", Fact(WANTS, "artifact", "recursion")),
    ("Tolarian Academy", Fact(WANTS, "artifact", "scales")),
    ("Disciple of the Vault", Fact(WANTS, "artifact", "trigger")),
    ("Jhoira, Weatherlight Captain", Fact(WANTS, "artifact", "trigger", False, True)),   # historic: shared
    ("Metallic Rebuke", Fact(WANTS, "artifact", "keyword")),
    ("Sram, Senior Edificer", Fact(WANTS, "equipment", "trigger", False, True)),          # "Aura, Equipment, or Vehicle"
    ("Sram, Senior Edificer", Fact(WANTS, "aura", "trigger", False, True)),
    ("Vandalblast", Fact(HOSTILE, "artifact", "answers")),
    ("Consider", Fact(GIVES, "graveyard", "fills")),
    ("Blood Artist", Fact(WANTS, "death", "trigger")),
    ("Viscera Seer", Fact(GIVES, "death", "produces")),
    ("Tatyova, Benthic Druid", Fact(WANTS, "landfall", "trigger")),
    ("Cultivate", Fact(GIVES, "landfall", "produces")),
    ("Guttersnipe", Fact(WANTS, "spellcast", "trigger")),
    ("Ajani's Pridemate", Fact(WANTS, "lifegain", "trigger")),
    ("Smothering Tithe", Fact(GIVES, "artifact", "makes")),
    ("Rest in Peace", Fact(HOSTILE, "graveyard", "sweeps")),
    ("Living Death", Fact(WANTS, "graveyard", "recursion")),
    # the five added 2026-09-18, one wants and one gives each
    ("Intangible Virtue", Fact(WANTS, "tokens", "supports")),
    ("Grave Titan", Fact(GIVES, "tokens", "makes")),
    ("Hardened Scales", Fact(WANTS, "counters", "supports")),
    ("Cathars' Crusade", Fact(GIVES, "counters", "produces")),
    ("Ephemerate", Fact(WANTS, "etb", "supports")),
    ("Panharmonicon", Fact(WANTS, "etb", "supports")),
    ("Mulldrifter", Fact(GIVES, "etb", "produces")),
    ("Archfiend of Ifnir", Fact(WANTS, "discard", "trigger")),
    ("Wild Mongrel", Fact(GIVES, "discard", "produces")),
    ("Aurelia, the Warleader", Fact(WANTS, "attack", "trigger")),
    ("Relentless Assault", Fact(GIVES, "attack", "produces")),
    # draw, added 2026-10-08: your draws, and only EXTRA or repeated supply
    ("Psychosis Crawler", Fact(WANTS, "draw", "trigger")),
    ("Faerie Vandal", Fact(WANTS, "draw", "trigger")),                  # "second card each turn"
    ("The Watcher in the Water", Fact(WANTS, "draw", "trigger")),       # "during an opponent's turn"
    ("Kydele, Chosen of Kruphix", Fact(WANTS, "draw", "scales")),
    ("Phyrexian Arena", Fact(GIVES, "draw", "produces")),
    ("Rhystic Study", Fact(GIVES, "draw", "produces")),
    ("Divination", Fact(GIVES, "draw", "produces")),
])
def test_anchor(reading, name, expected):
    """Every mapping has a hand-checked anchor card -- `magnitude.py`'s rule."""
    assert expected in reading(name)


@real
@pytest.mark.parametrize("name", ["Ponder", "Opt", "Sol Ring", "Mind Rot", "Megrim", "Swords to Plowshares"])
def test_anchor_has_nothing_to_say(reading, name):
    assert reading(name) == set()


@real
def test_activate_only_as_a_sorcery_wants_nothing(reading):
    """Brew 218's pairing read "spellcast: 7 wanted" with Drix Interlacer x4
    among them, from its sacrifice ability's "Activate only as a sorcery"
    (2026-10-13). Drix wants artifacts entering and nothing else."""
    drix = reading("Drix Interlacer")
    assert not {"sorcery", "instant", "spellcast"} & {f.subject for f in drix}
    assert Fact(WANTS, "artifact", "trigger") in drix


@real
@pytest.mark.parametrize("name,expected", [
    ("Kuldotha Phoenix", Fact(WANTS, "artifact", "condition")),     # "...and only if you control three or more artifacts"
    ("Tomb Tyrant", Fact(WANTS, "zombie", "condition")),           # "...and only if there are at least three Zombie creature cards"
    ("Heron-Blessed Geist", Fact(WANTS, "enchantment", "condition")),  # "only if you control an enchantment and only as a sorcery"
])
def test_a_condition_after_only_if_is_still_read(reading, name, expected):
    assert expected in reading(name)


@real
def test_stopping_their_artifacts_is_not_wanting_artifacts(reading):
    """Grand Abolisher's timing entry ("During your turn, your opponents can't
    ... activate abilities of artifacts, creatures, enchantments") once read
    as wanting artifacts and enchantments."""
    subs = {f.subject for f in reading("Grand Abolisher") if f.side == WANTS}
    assert not {"artifact", "enchantment"} & subs


@real
def test_beast_whisperer_is_not_a_spellslinger(reading):
    assert "spellcast" not in {f.subject for f in reading("Beast Whisperer")}
