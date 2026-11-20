# Hand-annotation rulings (v2 baseline)

*Last verified against the code: 2026-11-20* — `roles.ROLES` (19 roles) and the
`roles.SYSTEM` prompt built from it. Version numbers below are fixed data: v2 is
the hand baseline, v15 and v18 are the two full corpus runs (30,658 cards each
when run; v18, still the active version on 2026-11-20, has since been topped up
by new-set batches to 31,462), and every other version is an eval or
verification subset. For the version consumers read
today, run `decksmith corpus status`.

Boundaries the definitions in `roles.py` left open, settled once so the pass is
reproducible. A ruling records how an open edge was applied to the baseline.
Many were later **promoted** into the definition text itself — the text the
model is actually sent — and are marked so below. Probing the existing baseline
showed it split on every one of these (e.g. self-ward: Treebeard tagged
`protection`, Octavia not), which is the inconsistency the clean pass is meant
to remove.

| case | ruling | why |
|---|---|---|
| Anything that can only protect ITSELF — own ward/hexproof/indestructible, self-blink, self-bounce | NOT `protection` | `protection` is load-bearing for budgets, and a deck does not count Octavia or Aethergeode Miner as a protection slot. The line: the card must be able to protect a permanent OTHER than itself, or protect your life total.  **Promoted into the definition 2026-09-01.** The definition had listed "hexproof, indestructible, ward" with no self-exclusion, contradicting this ruling — the THIRD role with that exact defect (after `evasion_grant`'s "or has" and `tutor`'s "searches the library for a card"). The baseline needed NO correction: all 6 apparent self-only cards were verified by reading and every one grants to others (Darksteel Plate's "equipped creature has indestructible", Bronze Guardian's "other artifacts you control have ward"). **Found 2026-09-15:** Treebeard, Gracious Host — the example this file opens with — still carries `protection` in v2 on `Trample, ward {2}` alone, so at least one self-only card escaped that 6-card check (v18 does not tag it). |
| Creature that merely has flying / trample / menace | NOT `evasion_grant` | Follows the SYSTEM rule "be conservative". Tag only when it GRANTS evasion to other creatures, or unblockability is the card's functional point — for your OTHER creatures; self-only unblockability is ruled out two rows down. **Promoted into the definition on 2026-08-31.** The definition had said "Grants **or has** evasion", contradicting this ruling and SYSTEM; the model followed the definition and over-called the role (precision 0.58 in v6). "or has" is deleted, and 43 baseline cards that only HAD evasion lost the role. The prompt still carries both wordings: SYSTEM's "not evasion_grant unless connecting matters to what it does" is looser than the definition's "does not qualify, however big it is"; these rulings follow the definition. |
| Mutate creature with an evasion keyword (Illuna, Dreamtail Heron) | `evasion_grant` | Mutate stacks its abilities onto the base creature, so flying really is granted to a creature other than itself. |
| A token CREATED with flying/trample (Hornet Queen, Forth Eorlingas!) | NOT `evasion_grant` | Nothing is granted to an existing creature; the body simply has the keyword. Same logic as the merely-has ruling. `token_maker` still applies. **Promoted into the definition 2026-09-01**; the baseline was 209/209 consistent, so nothing was corrected. |
| "Creatures can't block", "protection from creatures" (Spirit Mantle, War Cadence, Champion of Lambholt) | `evasion_grant` | Unblockability is the functional point, which the ruling above already names as the test. **Now named in the definition:** "an effect that stops blockers ('creatures can't block', 'protection from creatures')". |
| Self-only unblockability, however worded — `menace`, `fear`, `shadow`, `skulk`, landwalk, "THIS creature can't be blocked except by..." (Slither Blade, Shriekmaw, Troll of Khazad-dûm, Wrexial) | NOT `evasion_grant` | The same merely-has ruling; the reminder text for these keywords all contains "can't be blocked", which is not a grant. 14 baseline cards were caught by this on 2026-08-31 after v7 flagged Troll of Khazad-dûm. Grant to a class you also belong to (Vela's "OTHER creatures you control have intimidate", Shifting Sliver) still counts. |
| Cantrip that replaces itself (draw a card, look at top N take one) | NOT `card_advantage` | Net zero cards. Matches "a card that merely replaces itself is not card advantage". |
| Casting a card from your own graveyard/exile | `card_advantage` only if it enables OTHER cards | Self-recursion (flashback, mayhem, escape) is `recursion` only — the same card, not extra cards. Abandoned Sarcophagus and Abaddon DO enable others, so both. |
| Searching the library for a basic land | `ramp`/`fixing`, NOT `tutor` | A literal reading of "searches the library" would make every Rampant Growth a tutor and pollute a load-bearing role. `tutor` = searches for a NONLAND card, or for any card to hand. |
| The `tutor` DEFINITION contradicted this ruling | fixed 2026-09-01 | It read "Searches the library for a card", which makes Prismatic Vista a tutor by the letter. The baseline is emphatic the other way — **0 of 69** land-searchers carry `tutor` — so the definition was the outlier, exactly like `evasion_grant`'s "or has". Surfaced when the v9 `fixing` clarification made library search salient and the model followed the literal definition. No baseline audit needed: nothing was ever tagged. |
| A Treasure token YOU create | `fixing` (and usually `ramp`) | A Treasure taps for any colour, which is the whole point of the token. Settled 2026-09-01 after the v8 eval: the baseline was already 88% consistent on this and the definition never said it, so the model read Treasure-makers as `ramp` only (fixing recall 0.58). 19 cards corrected. **Promoted into the `fixing` definition** before v9, with the opponent exclusion below; v9 took fixing recall to 0.95. |
| A Treasure handed to an OPPONENT — "its controller creates two Treasure tokens" (An Offer You Can't Refuse, Excavation Technique, Minimus Containment) | NOT `fixing` | The huggy rule. The baseline had these right already, which is why they stayed out of the 19. |
| Searching for a land you then EXILE (Strata Scythe imprint) | NOT `fixing` | The land never produces mana. |
| Lifelink keyword on a creature | `lifegain` | Mechanically detectable and a real repeatable life source. `lifegain` is not load-bearing (no band in `role_budget.TARGETS`), so per the 2026-08 handoff (now `plans/history-2026-08-to-09-02.md`), do not agonise. |
| "Look at the top N, put one in hand" | not `tutor` | Digging is not searching the library. May still be `card_advantage` if it nets cards. |
| Token doubler (Adrix and Nev) | `token_maker` | The replacement effect does create the creature tokens. |
| Temporary theft (Act of Aggression) | `theft`, NOT `removal_spot` | **Reversed by the removal test below (2026-08-31); `theft` joined the taxonomy 2026-09-01.** This row once said `removal_spot`, because the definition then read "Removes or neutralises ONE opposing permanent". The stolen permanent never leaves the battlefield; `theft` covers control "for a turn or permanently". Act of Aggression carries `theft` and nothing else at both v2 and v18. |
| A standalone spell that puts exactly one card from library into hand | NOT `card_advantage` | It replaces itself. A PERMANENT whose ability does the same (Acclaimed Contender, Arcanist's Owl) IS `card_advantage` — you keep the body as well. |
| Casting a card out of an OPPONENT's graveyard | `card_advantage`, NOT `recursion` | `recursion` answers "can this deck get its own resources back", which is what budgets need. Restrict it to your own graveyard.  **Promoted into the definition 2026-09-01**, which had said "moves a card OUT OF A GRAVEYARD" — any graveyard. All 16 such cards were read: 4 corrected (Nurgle's Conscription, Tariel, Captain N'ghathrod, Geth). Jailbreak and Dawnbreak Reclaimer keep `recursion` because they ALSO return from your own graveyard; Puppeteer Clique keeps it because **Persist** returns it itself — a keyword that reminder-text stripping hides. |
| Removal spell with a draw rider (Annihilate) | both `removal_spot` and `card_advantage` | A genuine two-for-one, unlike a bare cantrip. |
| "For each opponent, destroy one creature" (Age of Ultron); "each opponent sacrifices a creature" | `removal_mass` | These decks are Commander; the effect kills up to three. **Promoted into the `removal_mass` definition itself on 2026-08-31** — the v5 eval showed the model calling all 8 such cards `removal_spot`, because this ruling lived only here. The baseline was already 46/46 consistent on the "each opponent sacrifices" form and 16/18 on "for each opponent"; Accursed Marauder and Decoy Gambit were the omissions, both corrected. Open edge NOT settled: a one-per-player *tap* (Kang Dynasty), since "one-shot tap of a blocker" is ruled NOT removal elsewhere in this table. **Mooted by the removal test below:** a tap never leaves the battlefield, so no `removal_*` role applies at any count. Kang Dynasty carries `stax` for its goad, not removal, at both v2 and v18. |
| One-shot tap of a blocker | NOT `removal_spot`, NOT `neutralise` | "Tap-down lock" has moved out of `removal_spot` (no tap counts as removal now) into `neutralise`, whose definition says "a single one-shot tap is not enough -- the lock has to persist". A tap that also skips the NEXT untap step is `neutralise`, per the `stax` definition. |
| Sacrifice as an additional cost of a one-shot spell | NOT `sac_outlet` | An outlet can keep sacrificing OTHER permanents; a cost paid once to cast a spell cannot (Altar's Reap is not one). **Now in the definition** (2026-09-01). This row once said "repeatable and ideally free", the pre-narrowing wording; the definition now says a mana cost does not disqualify an outlet. |
| Copying a creature card that STAYS in the graveyard (Body Double, Anikthea) | NOT `recursion` | The definition requires the card to leave a graveyard. Reanimation flavour is not the test. Contrast Beacon of Unrest, which does move the card. |
| Casting a card from your own graveyard (flashback granted to OTHER cards) | `recursion` + `card_advantage` | Backdraft Hellkite, Abandoned Sarcophagus. Self-only (mayhem, escape) stays `recursion`. |
| Scavenge / exile-from-graveyard payoffs | NOT `recursion` | The definition explicitly excludes exiling from a graveyard. |
| Cheating a permanent from HAND onto the battlefield | `ramp`, not `card_advantage` | No extra cards; it is mana that was saved. |
| Redirecting a spell already on the stack (Boltbender) | `counterspell` | The definition names redirect as stack interaction. |
| A Vehicle/Equipment granting an evasion keyword to the creature it is on | `evasion_grant` | It grants to a permanent other than itself, which is the test. |
| Loot / rummage | `card_advantage` iff the EFFECT nets cards — **do not count the card you spent** (Chris, 2026-09-01) | "Discard two, draw three" nets +1 and IS card advantage; "draw two, discard two" nets zero and is not. **This REVERSES the earlier ruling**, which counted the spell and therefore named Cathartic Reunion, Big Score and Bitter Reunion as NOT card advantage — all three are corrected. Faithless Looting (draw 2 / discard 2) stays out: it is zero under both readings. Lord Windgrace keeps it (conditional "draw an additional card"); Arcade Gannon keeps it for casting out of the graveyard, not for the loot. **Now in the `card_advantage` definition** ("Count the EFFECT, not the card you spent"). |
| Exactly two targets ("destroy two target creatures", "up to one other target") | `removal_spot` only | "MANY permanents at once" needs more than a pair. Three or more modes/targets, "any number", or "up to X" also gets `removal_mass` (consistent with the Age of Ultron ruling). |
| Investigate / a Clue token made by a card that also does something else, or by a repeatable trigger | that card is also `card_advantage` | The Clue is an extra card you did not pay a card for — the same two-for-one as a removal spell with a draw rider. A card that IS just a Clue (Ransom Note) still only replaces itself. |
| Monarch / the initiative | `card_advantage` | The whole point is the repeating extra draw. |
| "+X/+X until end of turn", +1/+1 counters on each creature, or an Aura or Equipment on ONE creature | NOT `anthem` | The definition already said "STATICALLY pumps MULTIPLE", but one adverb was carrying it and the model over-called (precision 0.68 at v10). **Promoted:** the definition now names all three exclusions. This row once said no baseline correction was needed because the baseline was static 87% / temporary 10% / counters 7%. **That was wrong** (found at v11): 87% consistent means 13% to correct. Seven stragglers were removed (Selesnya Guildmage, Mazirek, Motivated Pony, Great Oak Guardian, Loyal Guardian, Leonin Sun Standard, Agrus Kos), and v2 anthem went from 161 to 154 cards. **Load-bearing since 2026-09-12:** `role_budget.TARGETS` gives `anthem` a 0-3 band and `magnitude` sums its `BUFF` stat points, so an over-call here now moves a deck's band. |
| "Partner with X — put X into their hand from their library" | `tutor` AND `card_advantage` | It is a tutor to HAND, which the definition already names as card advantage. The baseline was split 12/21 until 2026-09-01; now 21/21. |
| ~~OPEN: does "replacing itself" count the card you spent?~~ **SETTLED 2026-09-01: NO, do not count it.** | settled | *As recorded while open:* Sultai Charm's "draw two, discard one" is +1 ignoring the spell, 0 counting it. Cathartic Reunion was then ruled NOT card advantage, which only holds if you DO count it (reversed by the loot/rummage row above). The loot/rummage class is split 36/64 on this. Settle the question first, then the ~35 cards. Faithless Looting (draw 2 / discard 2) was net zero under BOTH readings and has been corrected. |
| Goad, or forcing an attack | `stax` | Action restriction on an opponent's creature, per the definition's wording.  **Promoted into the definition 2026-09-01** after v11 showed `stax` under-called (R 0.64) with all three eval misses being goad. The baseline was already 95% consistent; the two outliers (Alela, Komainu Battle Armor) are corrected, so 37/37. That count missed the goad **Aura** form; see *stax* below, where it was found and corrected. |
| A drawback on your OWN permanent — "equipped creature doesn't untap", "this creature attacks each combat if able" | NOT `stax` | It is a cost you pay, not a restriction imposed on an opponent. The definition listed "untap denial" without distinguishing the directions; 0% of such cards were ever tagged, so the baseline had it right. **Now in the definition's NOT-stax list**, with "untap denial" narrowed to a standing untap lock. |
| **THE REMOVAL TEST: does the permanent LEAVE THE BATTLEFIELD?** (Chris, 2026-08-31) | — | "There is no 'gone for good' in MTG. They are all just zones. Removal from the battlefield is the cutoff." Destroy, exile, bounce to hand, tuck into library and forced sacrifice all qualify — hand and library are off the battlefield. |
| Tap-down, stun counters, `gain control` / theft, phasing out, "loses all abilities", "can't attack or block", becoming a land or a 0/1 (Song of the Dryads, Darksteel Mutation, Faith's Fetters, Control Magic, Imprisoned in the Moon) | NOT any `removal_*` role; `theft` for a control change, `neutralise` for a switch-off that persists | The permanent is still on the battlefield. 117 baseline cards were corrected on 2026-08-31; **85 of them were left with no role at all**, because theft and neutralise had no home in the 17-role taxonomy of the time. **Resolved 2026-09-01:** both roles were added (19 roles now; `roles.ADDED_AFTER_BASELINE`), and the 54 cards that had lost `removal_*` to this cutoff were annotated with them at v2, 19 `theft` and 35 `neutralise`. |
| Damage, -X/-X, -1/-1 counters, fight, damage-redirect | `removal_*` | They remove when the amount is **>= toughness** (Chris: "has to be >= toughness, not always exceed") -- so -1/-1 kills a 1/1, and PERSISTENT -1/-1 counters accumulate, which matters in Commander. **Settled by a 163-card read pass on 2026-09-01: 96% were already correct.** 1 damage counts (X/1s exist, and pingers repeat). Do not re-derive an "unreliable damage" bucket by sorting on damage amount -- that heuristic was wrong. |


## sac_outlet — NARROWED, 2026-09-01

**Signature: OVER-called (P 0.60 / R 0.95 on 156 baseline cards, v15).** The
definition read *"Lets you sacrifice permanents, ideally repeatably and at no
mana cost"* — "ideally" excluded nothing, so anything containing the word
"sacrifice" qualified.

Per-subclass consistency in the baseline:

| subclass | n | baseline tags sac_outlet |
|---|---|---|
| self-sacrifice only (`Sacrifice this X:`) | 125 | **4%** |
| sacrifice as an additional cost to cast | 15 | **7%** |
| one-shot ETB sacrifice | 45 | 20% |
| repeatable (`Sacrifice a/another X:`) | 91 | **93%** |

**Reading the outliers changed the ruling.** Two of the five self-sac cards the
baseline tagged were CORRECT: Necrotic Sliver and Firewake Sliver read
"All Slivers have '{3}, Sacrifice this permanent: ...'" — the ability is GRANTED
to every Sliver, so the deck can sacrifice other Slivers at will. A narrowing
that excluded "sacrifice this permanent" wholesale would have broken them, and
the regex that found them was wrong, not the baseline.

The definition was first rewritten to require a repeatable ability sacrificing
something OTHER than itself, name the three exclusions, state that a mana cost
does not disqualify, and carve out granted abilities.

**The one-shot ETB exclusion was withdrawn the same day.** v16 regressed on it.
The clause dropped Bitter Reunion and Goblin Cratermaker correctly, but it also
dropped **Korvold**, whose trigger repeats every attack, and **God-Eternal
Bontu**, which eats any number of OTHER permanents. It had been codified on the
20%-consistent subclass in the table above, and a split baseline is not
codifiable. The definition today names TWO exclusions: a self-sacrifice that can
only eat itself, and an additional cost of casting. It also says a TRIGGER
qualifies, naming Korvold and Bontu. v17 then beat v14.

**Baseline corrected 156 -> 158:** removed Merfolk Windrobber, Obsessive
Stitcher, Tyrant Guard (self-sac only); added Erebos Bleak-Hearted, Arcade
Cabinet, Elvish Skysweeper, Lobelia, Trading Post (repeatable outlets the hand
pass missed — the model had these right).

**v15 still reflects the OLD definition:** 416 of its 1,236 sac_outlet cards
(34%) match an excluded subclass. Blast radius is small — `sac_outlet` is not in
`budgets.TARGETS` (now `role_budget.TARGETS`, and still not there), so no deck
band or audit reads it, and it is 1.96% of `sideboard demand`. Not worth a paid
re-run on its own; it rides along with the next corpus run.

**It rode along on v18.** Tagged cards went from 1,236 to 996, and self-sac-only
contamination from 289 (23%) to 65 (7%). `sac_outlet` F1 against the baseline
went from 0.74 to 0.82.

## theft — AUDITED, and it holds up

The v15 corpus run took `theft` from 19 hand-annotated cards to 402, on a
precision number no eval could measure. The role postdates the hand baseline
(`roles.ADDED_AFTER_BASELINE`), so every card a run tags off those 19 scores as a
false positive, and it has only 2 cards in the 301-card eval pin, too few to
score. Audited by template:

**379 of 402 (94%) carry explicit control-change language** — `gain control`,
`you control enchanted`, `under your control`, `exchange control`, `goad`.

**The first measurement was wrong and reading the output caught it.** A regex
missing `you control enchanted ...` — the canonical Control Magic template —
reported 67% and flagged Domestication, Persuasion and In Bolas's Clutches as
over-calls. They are textbook theft. Always read the cards the pattern rejects.

The remaining 23 are a coherent adjacent subclass rather than noise: casting
cards you do not own from an opponent's LIBRARY (Stolen Goods, Gonti, Mind's
Dilation, Thieving Amalgam) and controlling a PLAYER (Mindslaver, Sorin Markov).
The definition says "a permanent an opponent controls" that "stays on the
battlefield", which excludes both by the letter.

**Open, low value:** does taking a card from a library or exile count as theft?
~20 cards, 5% of the role. Recorded rather than codified.


## tutor — TWO GAPS CANCELLING, 2026-09-01

**Signature: P 0.76 / R 0.81 at v15 — balanced.** The method says balanced means look
at both directions first, and if the errors are OPPOSITE kinds it is two
definition gaps cancelling rather than a baseline review. They were.

| subclass | n | baseline tags tutor |
|---|---|---|
| search library, NONLAND, to hand | 20 | **100%** |
| search library, NONLAND, to battlefield | 10 | **90%** |
| search library, NONLAND, elsewhere | 10 | **100%** |
| search library, LAND, any destination | 138 | **0%** |
| top-N dig ("look at the top five ...") | 105 | **0%** |
| reveal-from-top-until | 83 | **1%** |
| Partner with, fetch text VISIBLE | 22 | **95%** |
| Partner with, fetch text absent | 8 | 38% — split, not codified |

**A regex nearly invented a problem that was not there.** A first pass reported
the core case as a 48% split, which would have meant the definition's central
claim was unsound. Reading the cards showed the bucket was contaminated with
land searches — "a Plains or Swamp card" does not contain the string "land
card". Classified properly the baseline is completely consistent: **nonland
search is tutor regardless of destination, land search never is**, exactly as
the definition already said. Second time this session a rate misled and reading
the cards corrected it.

**Gap 1, over-call:** the model treats a bounded dig as a search. The baseline
is 0%/1% on top-N and reveal-until. Now excluded by name.

**Gap 2, under-call:** `Partner with` moves a specific named card from library
to hand without the word "search", so the model reads it out. The baseline tags
it **95% when the fetch text is visible** and is split when it is not -- which
is the taxonomy's own rule (`roles.py`: every role answerable from oracle text
alone) doing its job, not an inconsistency. The definition now names the
library->hand case; the 8 cards whose reminder text is elided are left alone and
recorded as open.

**Baseline corrected 68 -> 69**: Merry, Warden of Isengard, whose fetch text IS
spelled out and which the model had right all along.

**PREDICTION for the next run** — these should LOSE tutor: Acclaimed Contender,
Boromir Gondor's Hope, Siona Captain of the Pyleas, Calix Destiny's Hand,
Kindred Summons, Icon of Ancestry, Heroes' Podium, Director Nick Fury. Merry
should keep it.

**Result at v18: 5 of 8.** Calix, Icon of Ancestry and Heroes' Podium held; see
*the three holdouts* below.

## stax — NARROWED, and an adjacent role was doing its job already

**Signature: P 0.75 / R 0.90 at v15 — OVER-called.** Definition broader than baseline.

| subclass | n | baseline tags stax |
|---|---|---|
| goad | 60 | 83% -> **95% after correction** |
| "untap denial" by the old wording | 19 | **0%** |
| tax on spells targeting YOUR permanents | 6 | **0%** |
| forced to attack, not goad | 53 | 28% — split |
| "players can't ..." | 33 | 61% — split |

**The definition named "untap denial" as stax and the baseline tagged 0 of 19.**
Reading them settled it: they are one-shot tap-downs -- "that creature doesn't
untap during its controller's NEXT untap step" (Frost Titan, Sleep, Dungeon
Geists) -- plus a few self-drawbacks. That is not a lock, and `neutralise`
already claims exactly that language.

**The model was already right.** At v15 those 19 cards carry `neutralise` 15
times and `stax` zero times, so the roles were routing correctly and only the
WORDING invited the collision. The narrowing is preventative; do not expect it
to move a score.

**Goad was the real defect, in the baseline.** The v13 goad correction reached
37 cards but missed the Aura form -- the whole "Impetus" cycle enchants an
opponent's creature and goads it, which is goad by any reading. **Baseline
corrected 155 -> 162** (Parasitic / Acquired / Ghoulish / Coercive / Martial
Impetus, Redemption Arc, Eye of Nidhogg), taking goad consistency to 95% and
stax to **P 0.78, F1 0.84**.

Also excluded: a tax on only the spells that TARGET YOUR OWN permanents (Kopala,
Jubilant Skybonder) -- 0% of 6, thin but clean, and it is protection rather than
a restriction on anything an opponent wanted to do elsewhere.

**PREDICTION for the next run** — these should LOSE stax: Elderwood Scion,
Kopala Warden of Waves, Jubilant Skybonder. The goad Auras should GAIN it.

**Result at v18: 3 of 3**, and every goad Aura kept `stax`.

## What these two audits did NOT do

The definitions are staged, not measured. v15 was annotated under the old
wording, so **no score on any page moves because of a definition change** -- the
improvements above are entirely from correcting the BASELINE. Judging the new
wording needs a run at a new version, which costs money; the named predictions
above are what to judge it on.

**That run was v18 (2026-09-01), and the staged wording paid off.** On 5,843
hand-judged cards, F1 moved from v15 to v18 as follows: `tutor` 0.79 to 0.89,
`sac_outlet` 0.74 to 0.82, `stax` 0.84 to 0.89. Nothing else regressed beyond
noise.


## tutor — the three holdouts, fixed 2026-09-01

v18 flipped 5 of 8 predicted cards. **Calix, Icon of Ancestry and Heroes' Podium
did not**, and calling that "Condemn-class, do not re-word on three cards" was
premature: reading them showed a real distinction the definition never drew.

| | shape |
|---|---|
| all five that FLIPPED | a TRIGGER (`When ... enters`, `Whenever you attack`) or a one-shot spell |
| all three that HELD | a repeatable ACTIVATED ability -- `{3}, {T}:`, `{X}, {T}:`, a planeswalker `+1:` |

The model was treating an on-demand repeatable dig as tutor-like. **The baseline
draws no such distinction: 0% on both**, activated (n=19) and triggered (n=86).
But v18 tagged the activated form at **8%** against **1%** for triggered -- and
every card the definition NAMED as an example happened to be triggered, so the
exclusion generalised to the wrong half.

Fixed by naming the activated case and its cards. **Verified by re-annotating
the 64 activated-dig cards (v19) rather than assuming: 9% -> 0%**, and all three
holdouts lost `tutor`.

Adjacent roles checked (step 6): 46/64 role sets unchanged, `tutor` -6 in the
predicted direction, everything else 1-4 cards of ordinary run-to-run churn.

**The live corpus is unchanged.** v18 still carries those 6 stale tags -- 1% of
its 560 tutor cards -- and that does not justify a $34 re-run. The six are
Calix, Icon of Ancestry, Heroes' Podium, Narset Parter of Veils, Nick Fury Agent
of S.H.I.E.L.D. and Orb of Dragonkind: each carries `tutor` at v18 and not at v19.
(This paragraph once said 583, which is v15's count.) The corrected definition
ships with the next corpus run. v18 was still the active version on 2026-09-15
and on 2026-11-20; `decksmith corpus status` says whether that has changed.


## protection — AUDITED, and deliberately NOT changed

**Signature: P 0.93 / R 0.83 at v18 — UNDER-called**, 58 missed against 22 disputed. The
method says codify the convention the baseline uses. **There isn't one.**

Classifying all 58 misses: 6 bounce-your-own, 5 blink, 4 "can't be countered",
3 attack-deterrence, 1 grant, 1 death-return -- and **38 matched no pattern at
all.** A long tail, not a gap.

Per-subclass, the clean ones are already handled:

| subclass | n | baseline | v18 |
|---|---|---|---|
| grants indestructible/hexproof/ward to another | 60 | 97% | working |
| grants it in a SPELL | 16 | 100% | 92% |
| phases YOUR OWN permanent out | 10 | ~100% | **90%** |
| stops attacks on you | 35 | 89% | working |
| deterrence (punishes attackers) | 9 | **11%** | 28% |
| redirection (change targets) | 85 | **5%** | 6% |
| bounce your own to hand | 20 | 35% — split | — |

So the recall shortfall is **the baseline being generous on marginal cards** --
deterrence, redirection, bounce -- not the definition being narrow. Its own
majority contradicts those calls (11% and 5%).

### I codified phasing anyway, and it made things worse

Measuring "phases out" across the 17 hand-judged cards gave 82%, which looked
codifiable, so the definition gained a phasing clause. **Verified on 55 cards
rather than assumed, and the verification killed it:**

| group | n | v18 | v21 |
|---|---|---|---|
| phases YOUR OWN out | 10 | **90%** | 90% |
| mentions phasing otherwise | 45 | 24% | **40%** |

The defensive group needed no help; the clause pulled up the group that should
NOT be protection -- opponent-phasing, triggers, and the Phasing keyword, which
is a drawback on your own card. The 82% came from 17 judged cards that skewed
defensive; the corpus split shows the real shape.

**Reverted.** The exclusions drafted alongside it went too: redirection is
already at 6% against a 5% baseline, so it addressed nothing, and deterrence is
~3 cards. Neither earns prompt text.

**Verdict: protection needs no change.** 0.88 is what a fuzzy-edged role scores
against a baseline that judged its margins case by case. The lesson is the one
from `sac_outlet`'s ETB clause a few hours earlier: a rate measured on the
judged subset is not the rate on the population, and a clause validated on
neither is a coin flip.
