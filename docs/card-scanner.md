# Card scanner

A player with a pile of paper cards should not have to type 100 names to get a
deck into Whetstone. The scanner points the phone's rear camera at one card at
a time, reads the **name** off the title bar in the browser, matches that string
on the server against the closed set of real card names, and lands the collected
names as a new deck or into the open one. It records names, not printings: a
decklist line is `1 Lightning Bolt`, and speed of import is the point. When it
is unsure it says nothing. **Zero wrong answers is the contract; how many cards
it accepts comes second.**

Last verified against the code: 2026-11-20

## How it works

The browser does all the image work (`webapp/src/lib/scan.ts`, driven by
`webapp/src/components/Scanner.svelte`). Only the OCR text is sent to the
server, so the server needs no image library and no LLM is involved.

1. **Camera.** `getUserMedia`, rear camera, ideal 1920x1080. The video area
   takes the stream's aspect ratio; a fixed 3/4 box with `object-fit: cover`
   once drew the card guide as a square. The dashed guide fills 62% of frame height.
2. **Find the card**, 6 passes a second on a 640px copy. `refineEdges` uses the
   guide as a starting point: it searches +/-6% of frame height around each edge
   for the first strong brightness step, fits lines through the points and
   intersects them for corners. With a sloppy +/-5% overlay in simulation,
   corner error fell from **23.5px to 2.3px**. `validateQuad` rejects shapes
   that are not convex, have the wrong aspect (outside 0.52-0.95), are too angled
   (opposite sides <0.75 ratio), or are too far or close (<0.35x or >2.2x guide
   area). It prints the reason; without it, the detector drew rectangles on an empty desk.
3. **Warp only the title band, from a 1600px copy.** At 640px an Alpha
   Counterspell's title had ~340 real pixels. Warping only the band
   (`x 0.055-0.86, y 0.034-0.104`, 1100px wide) from the larger copy raised
   sharpness on three test cards from 208/304/95 to 804/1087/324.
4. **Find the title line inside the band.** Left-right gradient energy per row
   (borders add little, letters a lot); take the peak and grow while energy
   stays >30% of it, capped at 55% of the band, retrying in the top 62% if the
   cap is hit. Found, not assumed: a sleeved card's detected edge is the sleeve
   (~3mm bigger), and showcase or expedition frames put the name lower. Four
   unsleeved test cards had four different line heights.
5. **Local contrast sized to the line** (subtract the local mean, window ~0.75x
   line height). One global stretch cannot undo a foil's brightness ramp. On a
   simulated ramp, "no text read" became `"Psychic frog C"` at 0.00.
6. **OCR.** tesseract.js, LSTM engine (OEM 1), one text line (PSM 7), letter
   whitelist. Both polarities (1993 is light on dark, 2015 the reverse), the
   second only if the first is not accepted; the wider band `y 0.020-0.145` only
   if the tight band fails. At most four passes per frame, one read every 700ms.
7. **Resolve** (`POST /api/scan/resolve {text}`, `scanner.resolve_name`).
   Normalise to ASCII lowercase letters, apostrophe and space. Also score copies
   without 1-2-letter junk tokens at either end, the most common real error
   (`'h i Scalding Tarn'` 0.235 -> 0.0). A bigram index picks 400 candidates;
   Levenshtein runs on the best 120. Each name also slides along the query, so
   junk after a correct name is not scored as misspelling; leftover characters
   cost `PARTIAL_PENALTY 0.50 x (1 - len(name)/len(query))` against the full query.
   Returns up to three `{score, oracle_id, name}` (0.0 exact) and `accepted`, true
   only when the best score is <= `SCAN_MAX_SCORE = 0.30`.
8. **Vocabulary.** Every corpus name plus a front-face key per split card (the
   title bar never shows `A // B`), minus every `_NOT_PLAYABLE` layout (token,
   emblem, front_card, art_series and others), which reuse real names with the
   wrong `oracle_id`. Measured 2026-09-15: **34,659 names, 35,556 keys**, 4,030 rows
   excluded; 2026-11-20 (`scanner.vocabulary`): 35,294 names, 36,202 keys.
9. **Accept, pick, or stay quiet.** The same accepted name on 2 reads in a row
   (`AGREE`) adds the card with a 40ms vibration; a repeat within 2.5s is
   ignored, so a card seen at 6Hz counts once but a second copy still works.
   Rejected but <= 0.60 (`PICK_MAX`) with the same guess 3 reads running pauses
   scanning to offer the top three as buttons plus "None of these"; picks are
   marked `picked`. Above 0.60 nothing happens.
10. **Land** (`POST /api/scan/land`, into the signed-in member's own database).
    `{names, commander, name, format}` makes a **new deck** from `1 Name` lines
    (`*CMDR*` on the commander) through `_import_deck`, the paste box's own path,
    with its naming, audit and unresolved-line report. `{names, deck_id}` **adds
    to that deck**: `_writable` 404s a deck outside the member's file, each name
    goes through `edit.resolve_entries` and `edit.add_card` (an `EditError` such as
    a full command zone goes under `unresolved`), and the re-audited bundle comes back.

## Running it

**Operator.** Once: `./scripts/seed-scan-assets.sh` (or `DEST=/data/scan`).
Nine files from jsDelivr, pinned to `tesseract.js@7.0.0`, `tesseract.js-core@7.0.0`
and `@tesseract.js-data/eng@1.0.0`: 23MB on disk, 9.5MB over the network,
because a phone downloads only one of the three LSTM cores. They go to
`scanner.ASSET_DIR` (`DECKSMITH_SCAN_ASSETS`, default the folder next to the DB
directory: `./data/scan` on the host, `/data/scan` in the container). Not in the
image, not in git, not fetched by `ingest`.

- **`scan: false`** in `/api/meta` and deck bundles means `assets_ready()` is
  missing a file. The UI then hides every scan control ("Paste a decklist", not
  "Paste or scan it"). `.venv/bin/python -c "from decksmith import scanner;
  print(scanner.missing_assets())"` should print `[]`.
- **Seed before `web` starts.** `/scan` is mounted only if the folder exists at
  startup, but `scan` is checked per request. Seeding a new folder into a running
  app gives `scan: true` with 404s on `/scan/*` and "The card reader didn't
  load — check your connection and try again", so run `docker compose restart
  web` — which is what the script's closing hint now says, with a cookie'd
  `curl` (a bare `curl .../api/meta` gets `401 signed out`).
- `/scan/*` is outside `/api/`, so it needs no login (public tesseract.js files).

**Secure context.** Browsers expose the camera only on a secure origin, and
Whetstone is plain HTTP (`http://<host>:8811`), where a phone has no
camera API (`localhost` is secure, but that is the host's own browser). Hence
two checks: server `scan` (assets present) and browser `isSecureContext` plus
`getUserMedia`. With `scan` true on an insecure page, the scanner says "The
camera needs a secure connection" and names **https**, not a host, because the
page cannot know this machine's https name. The pod needs an HTTPS front.
Since 2026-12-16 `setup.sh` offers two, Tailscale Serve and Caddy on your own
domain; [configuration.md](configuration.md#https) has both by hand. The
host-only session cookie means a separate sign-in on each name the app answers
to.

**Player.** New deck: Brew -> "Import a decklist" (or Decks -> "Import a deck";
`/import` and `/build` both redirect to Brew with the dialog open since Build
retired, 2026-11-05), set name and format, "Scan instead". Existing deck: Cards tab -> "Scan a card". Hold one card
flat in the dashed box: amber outline = found, green = accepted, buzz = added.
The strip over the video is exactly what OCR reads; the line below shows raw
text, score, line position and sharpness. Then "Add N cards"; failures are listed by name.

## Decisions and why

1. **Match the name, not the art.** Art hashing was measured and dropped. With
   a 256-bit dHash the closest *different* cards are 62 bits apart, but a
   handheld photo lands **84** bits (p90 108) from its own card, so the matcher
   returns wrong cards with no warning. 64 bits has a 1-bit worst case, colour
   added nothing, a 2% crop alone cost 66 bits, and the best fixed art window was
   still 36 bits (median) from `art_crop`. A 40%-wrong OCR string can still find
   the right name in a closed list; a 40%-wrong hash cannot be corrected.
2. **Refuse rather than guess: `SCAN_MAX_SCORE = 0.30`.** With no threshold, 12
   era-mixed reads gave 8 accepts, 3 confidently wrong (`"Dicicoiiinger"` ->
   *Vicious Hunger*); 0.20-0.40 gave none. On 17 real reads plus 22 garbage
   strings, 0.30 accepted 16/17 and 0/22; 0.34 let 2 garbage through. Worst good
   score 0.336, best garbage 0.333: they overlap, so old frames need better OCR,
   not a looser threshold.
3. **`PARTIAL_PENALTY = 0.50`, against the full query.** Over stored bench reads:
   0.20 and 0.40 gave 113 accepted, 2 wrong; 0.50 gave 111, 0 wrong; 0.65 gave
   110, 0 wrong. Charged against a trimmed query it once let
   `"AN Ripool Warrior, BR Ye"` become *Warrior* at 0.294, under the threshold.
4. **Leave out non-playable layouts.** A token shares its creature's name, so
   there are two "Tarmogoyf" rows, and the token's has the wrong type, mana value,
   legality and price. Excluding tokens also killed the *Warrior* case (a token).
5. **Two title bands, tight then wide.** Across 150 bench cards, `0.034-0.104`
   alone gave 111 correct and `0.010-0.190` gave 101, because a tall band lets
   art compete with the title. Tight then `0.020-0.145` gave **115/150, 0 wrong**.
   The wide band stays because the unsleeved bench cannot show sleeves or showcase frames.
6. **No quality check in the browser.** A focus gate refused a legible Scalding
   Tarn (sharpness 113 vs a limit of 300 measured on the raw frame, then reused on
   the rectified card). Removed, not re-tuned: a blurry frame costs one wasted
   OCR pass, not a wrong card. The server decides.
7. **Three picks, never auto-accepted.** For 1993/1997 rejects with text, the right
   card was the top hit 3/26 times and in the top three 6/26; top five added nothing.
8. **PSM 7, OEM 1.** PSM 13 gave 4 more accepts and 4 more wrong, no extra correct
   (`"PEE"` -> *Peek*). OEM 1 and 3 matched card for card: the model is LSTM-only.
9. **D1: assets on `/data`.** The browser makes no outside requests, so no CDN.
   Baking in 9.5MB of never-changing files would add that to every
   `docker compose build web`; a script tag avoids an npm dependency too.
10. **D2: two entry points, one scanner.** The component only emits names; the
    page decides where they go, through existing import code, so a misread fails
    like a typo. New-deck-only forces pasting to top up; add-only needs an empty deck first.
11. **Decision B: two checks** (see Running it). A dead button looks broken, not unavailable.

Also dropped: a vision-model call (never built or measured; it would push images
through the text-only `advisor.Provider`); a global contrast stretch (fails on
foils); line search by mean energy (picked the art); trimming the strip to the
text (cut *Fracture* to 31%); and an unmeasured top-slice fallback.

## Limits and known gaps

- **Old frames.** End-to-end bench acceptance: 1993 14/30, 1997 17/30, 2003
  27/30, 2015 27/30, future 30/30. The limit is contrast and lettering, not
  pixels: 745x1040 images instead of 488x680 moved 1993 by one card and made
  1997 worse. Try binarisation next. The picker turns about a quarter of these
  into one tap. The Promo Pack *Fracture* reads `"Fractitro"` (0.333) at every size.
- **Not tested on real devices:** holographic foils (only a smooth simulated
  ramp), iPhone OCR speed (236ms per band on desktop), landscape streams (~670px
  of card height vs ~1190px portrait), and dark borders on dark playmats, which
  degrade with no warning. iOS Safari lacks `navigator.vibrate`, so no buzz there.
- **Resolver speed.** ~~The code comments say 20-38ms~~ corrected 2026-09-15:
  median ~109ms over the 150 fixture strings, worst real read ~2.0s. Two fixes
  that day: the vocabulary cache keys on `db.corpus_epoch` instead of a
  `COUNT(*)` (18ms → 0.03ms per call), and the query is capped at 40 characters
  before matching, which took a 280-character garbage read from **13.0s to
  0.8s** and a 60-character one from 2.7s to 0.8s. The bench still reports 111
  accepted, 111 correct, 0 wrong. Scanning waits for each read, so a long
  garbage read used to stall it outright.
- **Not built:** ranking candidates by how often they recur across frames (needs
  a phone to test), and exact printings from set code plus collector number
  (114,895 English printings carry one; no pair is ambiguous).
- ~~Harness scripts predate sign-in~~ **fixed 2026-09-15.** `scan-bench.js` and
  `scan-shot.js` take `SESSION` the way `scripts/shots.js` does (mint it with
  `scripts/session_cookie.py`); the bench exits early without one, before its
  150 image downloads. `scan-shot.js` also opens `/import?debug`: the diagnostic
  line it reads (`.scanhud .why`, the raw scores, the per-candidate score on
  each picker button) renders only under that flag now — a player gets the plain
  dialog. Its Y4M recipe pads to 1280x1920, but Chrome's fake camera then
  delivers a 1280x1080 center crop without the card's top edge; pad to
  `1280:1080`.

## Code and tests

- `decksmith/scanner.py`: vocabulary, `resolve_name`, constants, `ASSETS`, `assets_ready()`
- `web/app.py`: `scan` in `_base()`, the `/scan` mount, `/api/scan/resolve`, `/api/scan/land`
- `webapp/src/lib/scan.ts`: edges, quad checks, band warp, line finding, contrast, OCR worker
- `webapp/src/components/Scanner.svelte`: camera loop, accept and pick rules, secure-context check
- Entry points: `webapp/src/components/brew/BrewHome.svelte` (`Build.svelte` until 2026-11-05), `ImportModal.svelte`, `DeckCards.svelte`
- `scripts/seed-scan-assets.sh`, `scan-bench.js` (browser bench), `scan-shot.js` (fake camera)

`tests/test_scanner.py` (13) runs the resolver over `tests/fixtures/scanner_bench.json`
(150 prototype-era OCR strings with known answers): 0 wrong, exactly 111
accepted. The **115** above is the full browser pipeline, a different
measurement; accepting more is as suspicious as fewer. `tests/test_web.py -k scan`
(8) covers the flag, resolve, both landings, the empty-scan 400 and the
other-member 404. `tests/test_deploy_wiring.py` catches seed-script/`ASSETS` drift.

Full build record: `plans/card-scanner.md` (local, untracked).
