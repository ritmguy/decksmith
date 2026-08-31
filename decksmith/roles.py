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
    "removal_spot":      "Removes or neutralises ONE opposing permanent (destroy, exile, bounce, tuck, -X/-X, tap-down lock, force-sacrifice, damage-based kill).",
    "removal_mass":      "Removes or neutralises MANY permanents at once (board wipe, mass bounce, mass sacrifice).",
    "removal_flexible":  "Its removal can hit more than one permanent type (e.g. 'destroy target nonland permanent').",
    "graveyard_hate":    "Exiles or disrupts graveyards.",
    "counterspell":      "Interacts on the stack (counter, tax-to-counter, redirect).",
    "protection":        "Keeps your permanents or your life total safe from an opponent's action: hexproof, indestructible, ward, phasing, protection-from, damage prevention, fog, or preventing attacks against you. Removing an opposing threat is removal, not protection.",
    "ramp":              "Produces or accelerates mana beyond a normal land drop (rocks, dorks, rituals, land ramp, cost reduction).",
    "fixing":            "Fixes colours without necessarily accelerating.",
    "card_advantage":    "Puts extra cards in your HAND, or lets you play cards from outside your hand: draw, impulse/exile-and-play, tutoring to hand. Scry, surveil, and filtering alone are not enough. A card returned from a graveyard TO HAND is both recursion and card_advantage; returned to the BATTLEFIELD it is recursion only. Fetching a LAND to hand is ramp or fixing, not card_advantage.",
    "tutor":             "Searches the library for a card.",
    "recursion":         "Moves a card OUT OF A GRAVEYARD, to hand, battlefield, or library, including returning itself. The card must leave a graveyard. Milling, exiling from a graveyard, or casting from exile is not recursion.",
    "evasion_grant":     "Grants or has evasion relevant to connecting (flying, trample, menace, unblockable, fear).",
    "sac_outlet":        "Lets you sacrifice permanents, ideally repeatably and at no mana cost.",
    "stax":              "Taxes, denies, or restricts what opponents can do (cost increases, untap denial, action restriction).",
    "anthem":            "Statically pumps multiple creatures you control.",
    "token_maker":       "Creates creature tokens.",
    "lifegain":          "Gains YOU life as a meaningful effect. If the life goes to an opponent, this role does not apply.",
}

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
    "- A creature that merely has flying is not evasion_grant unless connecting matters "
    "to what it does; be conservative.\n"
    "- Lands that only tap for mana get no roles. A land with a real ability gets roles.\n"
    "- 'threat' is for cards that actually win or dominate, not any large creature.\n"
    "- `note` is at most 12 words saying why. Return one entry per input index."
)
