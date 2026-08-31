# Hand-annotation rulings (v2 baseline)

Boundaries the frozen definitions in `roles.py` leave open, settled once so the
pass is reproducible. These do NOT change any definition — they record how an
open edge was applied. Probing the existing baseline showed it split on every
one of these (e.g. self-ward: Treebeard tagged `protection`, Octavia not), which
is the inconsistency the clean pass is meant to remove.

| case | ruling | why |
|---|---|---|
| Anything that can only protect ITSELF — own ward/hexproof/indestructible, self-blink, self-bounce | NOT `protection` | `protection` is load-bearing for budgets, and a deck does not count Octavia or Aethergeode Miner as a protection slot. The line: the card must be able to protect a permanent OTHER than itself, or protect your life total. |
| Creature that merely has flying / trample / menace | NOT `evasion_grant` | Follows the SYSTEM rule "be conservative". Tag only when it GRANTS evasion to other creatures, or unblockability is the card's functional point. |
| Cantrip that replaces itself (draw a card, look at top N take one) | NOT `card_advantage` | Net zero cards. Matches "a card that merely replaces itself is not card advantage". |
| Casting a card from your own graveyard/exile | `card_advantage` only if it enables OTHER cards | Self-recursion (flashback, mayhem, escape) is `recursion` only — the same card, not extra cards. Abandoned Sarcophagus and Abaddon DO enable others, so both. |
| Searching the library for a basic land | `ramp`/`fixing`, NOT `tutor` | A literal reading of "searches the library" would make every Rampant Growth a tutor and pollute a load-bearing role. `tutor` = searches for a NONLAND card, or for any card to hand. |
| Lifelink keyword on a creature | `lifegain` | Mechanically detectable and a real repeatable life source. `lifegain` is not load-bearing, so per the handoff, do not agonise. |
| "Look at the top N, put one in hand" | not `tutor` | Digging is not searching the library. May still be `card_advantage` if it nets cards. |
| Token doubler (Adrix and Nev) | `token_maker` | The replacement effect does create the creature tokens. |
| Temporary theft (Act of Aggression) | `removal_spot` | Neutralises one opposing permanent, per the definition's wording. |
| A standalone spell that puts exactly one card from library into hand | NOT `card_advantage` | It replaces itself. A PERMANENT whose ability does the same (Acclaimed Contender, Arcanist's Owl) IS `card_advantage` — you keep the body as well. |
| Casting a card out of an OPPONENT's graveyard | `card_advantage`, NOT `recursion` | `recursion` answers "can this deck get its own resources back", which is what budgets need. Restrict it to your own graveyard. |
| Removal spell with a draw rider (Annihilate) | both `removal_spot` and `card_advantage` | A genuine two-for-one, unlike a bare cantrip. |
| "For each opponent, destroy one creature" (Age of Ultron) | `removal_mass` | These decks are Commander; the effect kills up to three. |
| One-shot tap of a blocker | NOT `removal_spot` | The definition's "tap-down lock" means keeping it tapped, not a single tap. |
| Sacrifice as an additional cost of a one-shot spell | NOT `sac_outlet` | An outlet is repeatable and ideally free (Altar's Reap is not one). |
| Copying a creature card that STAYS in the graveyard (Body Double, Anikthea) | NOT `recursion` | The definition requires the card to leave a graveyard. Reanimation flavour is not the test. Contrast Beacon of Unrest, which does move the card. |
| Casting a card from your own graveyard (flashback granted to OTHER cards) | `recursion` + `card_advantage` | Backdraft Hellkite, Abandoned Sarcophagus. Self-only (mayhem, escape) stays `recursion`. |
| Scavenge / exile-from-graveyard payoffs | NOT `recursion` | The definition explicitly excludes exiling from a graveyard. |
| Cheating a permanent from HAND onto the battlefield | `ramp`, not `card_advantage` | No extra cards; it is mana that was saved. |
| Redirecting a spell already on the stack (Boltbender) | `counterspell` | The definition names redirect as stack interaction. |
| A Vehicle/Equipment granting an evasion keyword to the creature it is on | `evasion_grant` | It grants to a permanent other than itself, which is the test. |
| Loot / rummage that nets zero (draw N, discard N; Cathartic Reunion, Big Score, Bitter Reunion) | NOT `card_advantage` | The test is whether the card draws or plays cards BEYOND replacing itself. A removal spell with a draw rider passes; a wheel that costs as many cards as it gives does not. Big Score and Bitter Reunion were corrected in-session after this line was settled. |
| Exactly two targets ("destroy two target creatures", "up to one other target") | `removal_spot` only | "MANY permanents at once" needs more than a pair. Three or more modes/targets, "any number", or "up to X" also gets `removal_mass` (consistent with the Age of Ultron ruling). |
| Investigate / a Clue token made by a card that also does something else, or by a repeatable trigger | that card is also `card_advantage` | The Clue is an extra card you did not pay a card for — the same two-for-one as a removal spell with a draw rider. A card that IS just a Clue (Ransom Note) still only replaces itself. |
| Monarch / the initiative | `card_advantage` | The whole point is the repeating extra draw. |
| Goad, or forcing an attack | `stax` | Action restriction on an opponent's creature, per the definition's wording. |
