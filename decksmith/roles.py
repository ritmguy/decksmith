"""Function-level role taxonomy.

These are the classifications regex cannot do, because the cards express a
shared FUNCTION through unrelated phrasings:

    Swords to Plowshares  "Exile target creature"
    Justice Strike        "Target creature deals damage to itself equal to its power"
    Condemn               "Put target attacking creature on the bottom of its library"

All three are spot removal. No pattern family catches them, so this taxonomy is
the contract for the LLM annotation pass. Keep it small and behavioural --
every role must be answerable from oracle text alone.
"""

ROLES: dict[str, str] = {
    "removal_spot":      "Removes ONE opposing permanent FROM THE BATTLEFIELD -- destroy, exile, bounce to hand, tuck into library, forced sacrifice, or -X/-X or damage that kills it. THE TEST IS THAT THE PERMANENT LEAVES THE BATTLEFIELD. Tapping it down, stealing it, phasing it out, or switching off its abilities does NOT count: it is still there.",
    "removal_mass":      "Removes MANY permanents FROM THE BATTLEFIELD at once (board wipe, mass bounce, mass sacrifice). Same battlefield test as removal_spot. An effect that hits ONE permanent PER PLAYER counts here, not as removal_spot -- at a multiplayer table it removes several.",
    "removal_flexible":  "Its removal reaches more than one PERMANENT TYPE -- by naming them ('destroy target artifact or enchantment', 'target creature or planeswalker'), by breadth ('target nonland permanent', 'return all nonland permanents'), or across separate modes. Damage 'to any target' does NOT count on its own: burn is creature removal, and reaching a planeswalker or a player is incidental.",
    "graveyard_hate":    "Exiles or disrupts graveyards.",
    "counterspell":      "Interacts on the stack (counter, tax-to-counter, redirect).",
    "protection":        "Keeps SOMETHING OTHER THAN ITSELF, or your life total, safe from an opponent's action -- hexproof/indestructible/ward/protection-from GRANTED to another permanent, damage prevention, fog, or stopping attacks on you ('no more than one creature can attack', 'creatures can't attack you'). A card whose hexproof, indestructible or ward applies only to ITSELF is NOT protection, however durable it is; nor is bouncing or blinking itself. Removing an opposing threat is removal, not protection.",
    "ramp":              "Produces or accelerates mana beyond a normal land drop (rocks, dorks, rituals, land ramp, cost reduction).",
    "fixing":            "Makes mana of colours you could not otherwise produce, or fetches what does. Counts: 'add one mana of any color', any-colour lands, a Treasure token YOU create, and searching your library for a land (basic or otherwise) -- that land search is fixing and/or ramp, and is NOT a tutor. A Treasure handed to an OPPONENT ('its controller creates two Treasure tokens') is not fixing for you. Usually accompanies ramp; tag both.",
    "card_advantage":    "Puts extra cards in your HAND, or lets you play cards from outside your hand: draw, impulse/exile-and-play, tutoring to hand. Scry, surveil, and filtering alone are not enough. Count the EFFECT, not the card you spent: 'discard two, draw three' nets +1 and IS card advantage; 'draw two, discard two' nets zero and is not. A card returned from a graveyard TO HAND is both recursion and card_advantage; returned to the BATTLEFIELD it is recursion only. Fetching a LAND to hand is ramp or fixing, not card_advantage.",
    "tutor":             "Searches your library for a NONLAND card, or for any card and puts it into your hand. The DESTINATION does not matter -- a nonland search is a tutor whether the card goes to hand, battlefield or graveyard. Searching for a LAND is ramp/fixing, NEVER tutor: a literal reading of 'searches the library' would make every Rampant Growth a tutor and pollute a load-bearing role. NOT a tutor: looking at the top N cards and taking one, or revealing from the top until you hit something -- a bounded dig is not a search of your library. This holds however the dig is worded: as a trigger (Acclaimed Contender, Boromir, Siona), as a one-shot spell (Kindred Summons), AND as a repeatable activated ability you can use every turn -- `{3}, {T}: Look at the top three cards ...` (Icon of Ancestry, Heroes' Podium) and a planeswalker's `+1:` (Calix) are still digs, not tutors. But moving a SPECIFIC NAMED card from your library to your hand IS a tutor even without the word 'search' -- `Partner with X (put X into their hand from their library)`.",
    "recursion":         "Moves a card out of YOUR OWN graveyard -- to hand, battlefield, or library -- or returns itself from a graveyard (persist, undying, unearth, escape, flashback). The card must LEAVE a graveyard. Taking a card from an OPPONENT's graveyard is card_advantage, NOT recursion: this role answers 'can this deck get its own resources back', which is what the budgets need. Milling, exiling from a graveyard, or casting from exile is not recursion.",
    "evasion_grant":     "GRANTS evasion to a creature other than itself -- a keyword (flying, trample, menace, fear, shadow), a counter, or an effect that stops blockers ('creatures can't block', 'protection from creatures'). A creature that merely HAS an evasion keyword does not qualify, however big it is, and neither does CREATING a token that has one -- nothing was granted to an existing creature.",
    "sac_outlet":        "Sacrifices permanents OTHER than itself -- something you can feed a board to. `{1}{B}, Sacrifice another creature:` and `{T}, Sacrifice an artifact:` qualify; a mana cost does not disqualify it, and neither does being a TRIGGER rather than an activated ability -- Korvold sacrifices another permanent on every attack, God-Eternal Bontu eats any number of them. NOT a sac outlet: a self-sacrifice that can only ever eat ITSELF (`Sacrifice this creature: draw a card` -- Goblin Cratermaker, Bitter Reunion), or sacrifice as an additional cost of casting a spell (Altar's Reap). An ability GRANTED to other permanents does count -- Necrotic Sliver gives every Sliver `Sacrifice this permanent:`, so the deck can sacrifice Slivers at will.",
    "theft":             "Takes CONTROL of a permanent an opponent controls, for a turn or permanently (Control Magic, Act of Treason, exchange-of-control). The permanent stays on the battlefield, so this is NOT removal -- but you gain its use and they lose it.",
    "neutralise":        "Switches OFF an opposing permanent without removing it from the battlefield: it loses all abilities, can't attack or block, becomes a land or a 0/1, is turned face down, or is locked down tapped (stun counters, 'doesn't untap'). A single one-shot tap is not enough -- the lock has to persist. Song of the Dryads, Darksteel Mutation, Imprisoned in the Moon, Faith's Fetters.",
    "stax":              "Taxes, denies, or restricts what OPPONENTS can do, PERSISTENTLY: cost increases on what they cast, a standing untap lock ('players can't untap more than one land'), 'players can't ...', shutting off activated abilities, and GOAD -- including an Aura that goads the creature it enchants -- or otherwise forcing an opponent's creature to attack. NOT stax: a drawback on your OWN permanent ('equipped creature doesn't untap', 'this creature attacks each combat if able') is a cost you pay; a one-shot tap-down ('that creature doesn't untap during its controller's NEXT untap step') is `neutralise`, not an untap lock; and a tax on only the spells that TARGET YOUR OWN permanents (Kopala, Jubilant Skybonder) is protection -- it restricts nothing an opponent wanted to do elsewhere.",
    "anthem":            "STATICALLY pumps MULTIPLE creatures you control -- a continuous effect like 'creatures you control get +1/+1'. A pump that lasts only UNTIL END OF TURN is not an anthem, +1/+1 counters are not an anthem (the buff is on the creatures, not from this card), and an Aura or Equipment on a SINGLE creature is not an anthem.",
    "token_maker":       "Creates creature tokens.",
    "lifegain":          "Gains YOU life as a meaningful effect. If the life goes to an opponent, this role does not apply.",
}

# Roles introduced AFTER the 5,889-card hand BASELINE was annotated. Distinct
# from `ROLES_ADDED_AFTER_THE_PIN` in test_evaluate.py, which is about the
# 301-card eval draw: `theft` has 2 cards in the pin but the baseline still
# never ruled on it across the overlap. Merging the two broke that test. The baseline never
# considered them on the other ~5,800 cards it judged, so every card a run tags
# scores as a false positive by construction -- `theft` reads P 0.17 and that
# number means "unmeasured", not "wrong". Precision for these is not a fact
# until someone audits the role directly.
ADDED_AFTER_BASELINE = {"theft", "neutralise"}

SCHEMA = {
    "type": "object",
    "properties": {
        "cards": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "index": {"type": "integer"},
                    "roles": {
                        "type": "array",
                        "items": {"type": "string", "enum": sorted(ROLES)},
                    },
                    "note": {"type": "string"},
                },
                "required": ["index", "roles", "note"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["cards"],
    "additionalProperties": False,
}

SYSTEM = (
    "You classify Magic: The Gathering cards by FUNCTION, from oracle text alone.\n\n"
    "Roles:\n" + "\n".join(f"- {k}: {v}" for k, v in ROLES.items()) + "\n\n"
    "Rules:\n"
    "- Assign every role the card genuinely fills; most cards have 1-3, some have none.\n"
    "- Roles describe what the card does FOR YOU. Read whose life, whose cards, and "
    "whose permanents an effect touches. Condemn says 'ITS CONTROLLER gains life' -- "
    "that is the opponent, so it is not lifegain.\n"
    "- Prefer omitting a marginal role over adding it. A card that is merely good is "
    "not thereby a threat; a card that merely replaces itself is not card advantage.\n"
    "- Judge by effect, not wording. 'Target creature deals damage to itself equal to "
    "its power' is removal_spot. 'Put target attacking creature on the bottom of its "
    "owner's library' is removal_spot.\n"
    "- One-per-player removal is removal_mass, NOT removal_spot. 'Each opponent "
    "sacrifices a creature' and 'For each opponent, destroy up to one target artifact "
    "that player controls' each remove several permanents at a four-player table.\n"
    "- A creature that merely has flying is not evasion_grant unless connecting matters "
    "to what it does; be conservative.\n"
    "- Lands that only tap for mana get no roles. A land with a real ability gets roles.\n"
    "- 'threat' is for cards that actually win or dominate, not any large creature.\n"
    "- `note` is at most 12 words saying why. Return one entry per input index."
)
