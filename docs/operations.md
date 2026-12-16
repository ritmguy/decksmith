# Running Whetstone

Day-to-day operation for whoever hosts it: the services, the refresh schedule,
backups, disk space, troubleshooting, and the command line. To install it, see
[install.md](install.md); for every setting, [configuration.md](configuration.md).

**Contents**

- [The services](#the-services)
- [Deploying a change](#deploying-a-change)
- [What refreshes, and when](#what-refreshes-and-when)
- [Is it healthy?](#is-it-healthy)
- [Members](#members)
- [Backups, and what cannot be rebuilt](#backups-and-what-cannot-be-rebuilt)
- [Shipping card roles to clones](#shipping-card-roles-to-clones)
- [Disk space](#disk-space)
- [Troubleshooting](#troubleshooting)
- [Command-line reference](#command-line-reference)

---

## The services

`compose.yaml` runs four services from one image, over one bind mount of
`./data`, and an optional fifth for HTTPS:

| Service | Runs | What it is for |
|---|---|---|
| `web` | always | The app, published on `DECKSMITH_PORT` (8811), and the JSON API behind it. |
| `cron` | always | The scheduled refreshes, run by supercronic from `crontab`. The **only** thing that refreshes anything on its own. |
| `decksmith` | by hand | The CLI: `docker compose run --rm decksmith <command>`. |
| `ingest` | by hand | `ingest all`, the whole corpus refresh in one go. |
| `https` | if you turn it on | Caddy on ports 80 and 443, for [your own domain](configuration.md#https). |

`./data` is a bind mount rather than a named volume on purpose: the host CLI,
the tests and every container read the same databases, so there is exactly one
copy of the truth.

## Deploying a change

```sh
docker compose up -d --build web cron
docker compose logs web --tail 20
```

**Name both services, every time.** They run the same image, so rebuilding for
`web` alone leaves `cron` running the old code until it is recreated. The image
bakes in the built UI, so a frontend change is invisible until the image is
rebuilt.

## What refreshes, and when

`crontab` is the schedule, on `America/New_York`. In short:

| When | What |
|---|---|
| daily, early morning | Scryfall cards, legality and prices; Arena card ids; this month's Modern and Standard results, then their archetypes; the count behind each game note |
| hourly | re-audits every deck whose findings the new data made stale (the web app also does this once at startup) |
| weekly, Sunday | magic.gg's Historic events; combos, re-read from the file on disk; an export of the role annotations |
| monthly, the 1st | WotC's Commander precons |

[SOURCES.md](SOURCES.md#refresh-crontab-is-the-truth) has the exact times and
the reason for each. Everything else is loaded by hand: earlier months of a
tournament field (`meta ingest <YYYY> <MM> <format>`), a new Commander
Spellbook export ([install.md](install.md#4-load-the-card-corpus)), and Arena's
own card database (`ingest arena-db`).

## Is it healthy?

- **The Corpus page** (*Card data* in the app) says when each source last
  refreshed, and says so in a sentence if no scheduled refresh has succeeded in
  36 hours.
- **`docker compose run --rm decksmith corpus status`** prints live counts:
  cards, combos, precons, annotated cards, and each tournament field's size and
  date range.
- **`docker compose logs cron`** shows each job's output. A job that dies before
  it opens the corpus leaves no other record.
- **`/healthz`** answers the container's health check. It deliberately says
  nothing about `cron`, so a stopped refresh cannot restart-loop the app.

## Members

```sh
docker compose run --rm decksmith user list              # members, deck counts, flags
docker compose run --rm decksmith user add <name>        # asks for a password
docker compose run --rm decksmith user passwd <name>     # reset; signs out their other devices
docker compose run --rm decksmith user admin <name> [off]
```

Each member is one file, `data/db/users/<name>.sqlite`: deleting it removes the
member and every session they had. [accounts.md](accounts.md) covers sign-in,
sessions and the admin usage page.

## Backups, and what cannot be rebuilt

Back up `data/db/`. A member's file holds everything that is theirs: decks and
their history, brews, collection, Arena matches and notes. A plain copy of a
database in use can catch it mid-write; `sqlite3 <file> ".backup <copy>"` makes
a consistent one.

The shared corpus, `data/db/corpus.sqlite`, is only *mostly* rebuildable.

`decksmith ingest` rebuilds cards, printings, prices, Arena card ids, precons
and combos (any Arena ids that came from an uploaded card database need that
file again, `ingest arena-db`; the corpus held none on 2026-11-20). It cannot
rebuild the following, and
deleting `corpus.sqlite` on the strength of "it is rebuildable" loses them:

- **`card_predicate`, the role annotations.** The hand pass (version 2) was done
  conversationally and is reproducible by nothing; the corpus runs were paid for.
  Back it up before deleting anything:

      decksmith annotations export [file]     # every version -> data/db/backup/
      decksmith annotations import <file>     # restore; idempotent, and rows on
                                              # cards this corpus lacks are skipped

  The default is now the ABSOLUTE `data/db/backup/annotations-latest.json.gz`
  (`cli.ANNOTATIONS_BACKUP`), which is inside the bind mount: the old default
  was relative to the working directory, so an export run inside a container
  was written into the container's filesystem and vanished with it, and running
  it from the repo root overwrote the git-tracked snapshot. `cron` runs this
  export every **Sunday 06:30 ET**; the export writes a `.part` file and
  renames it, and refuses outright when `card_predicate` is empty, so a broken
  run cannot replace the last good copy. Copying it OFF this box is a host job
  and is not in this repo — keep dated copies, because the weekly run
  overwrites this one. The committed `data/annotations.json.gz` is what a
  fresh clone imports (below), not a backup: it holds two versions, not all.
- **`card.salt` and commander eligibility**, from MTGJSON AtomicCards, loaded
  once. No ingester for them is in the repo.
- **`card_magnitude` and `card_mechanic`**, which `ingest` rebuilds only from
  `data/db/magic.db` — a file with no upstream. Lose it and both go with it.
  Not all of `card_mechanic` comes from it: the rows of our own paid reading
  pass (`source LIKE 'whetstone:%'`, 531 cards on 2026-11-20) live only in its
  results files under `data/raw/` (`scripts/mechanics_read.py import` writes
  them back), and `annotations export` does not carry them.
- **The Archidekt player decks** Commander's curve, salt, tutor and role bands are
  drawn from, read by `scripts/ingest_archidekt.py` from a frozen cache, never the
  network: a re-fetch samples a different week and moves every band.
- **Metagame months before this one.** `cron` ingests the current month; history
  is `decksmith meta ingest YYYY MM <format>`, a month at a time, by hand.
  Historic is magic.gg's last 12 months; `meta ingest historic <YYYY-MM-DD>`
  walks the older event pages.

[`SOURCES.md`](SOURCES.md) records every source and how it last arrived.

## Shipping card roles to clones

A fresh clone gets its card roles from the git-tracked `data/annotations.json.gz`
(install step 4), so it never pays for an annotation pass. The file is made
here, from the corpus your own deployment reads, and committed:

```sh
docker compose run --rm decksmith annotations ship   # or .venv/bin/python -m decksmith annotations ship
git add data/annotations.json.gz                     # then commit and push
```

`annotations ship` writes only what a clone reads: the hand-labelled baseline
(v2) and the active paid pass (the version covering the most cards; v18 on
2026-12-10). It leaves out:

- **the rule pass (v1)**, which `ingest oracle` recomputes from card text on
  the clone just before the import;
- **eval runs**, which nothing but `evaluate` reads;
- **rows on retired cards**, which a fresh card database does not have.

The file is byte-for-byte the same when nothing changed, so git shows a change
only when there is one.

**When to ship:** after a full or top-up pass has passed its eval against the
hand-labelled set, typically once a new set's cards are annotated. Not after
every small run: each commit adds about 1.7 MB to the repository's history.

The weekly `annotations export` is a different file for a different job: every
version, for restoring this deployment. Don't commit it.

## Disk space

Every daily refresh downloads a new Scryfall dump of about 100 MB into
`data/raw/`, dated by day, and nothing deletes the old ones: on the original
deployment they reached 8.9 GB in three months. Only the newest of each kind is
ever read again, so the older ones are safe to delete:

```sh
cd data/raw
ls -1t oracle_cards-*.jsonl.gz  | tail -n +2 | xargs -r rm --
ls -1t default_cards-*.jsonl.gz | tail -n +2 | xargs -r rm --
```

`cs_variants.json` is the Commander Spellbook export, about 800 MB. The
Sunday combo job replaces it when Spellbook has published a newer one and
skips the download when it hasn't, so deleting it costs one download, nothing
more.

## Troubleshooting

**No AI buttons anywhere.** No provider key reached the `web` container. Check
the key is in `.env` (or Doppler), then `docker compose up -d web` (or
`restart web` for Doppler). A non-Anthropic provider also needs its
`DECKSMITH_MODEL_<NAME>`; see
[configuration.md](configuration.md#other-ai-providers-including-local-models).

**No camera button.** The scanner's assets are missing: run
`./scripts/seed-scan-assets.sh`, then `docker compose restart web`. A camera
button that will not open the camera means the page is not on HTTPS.

**The data looks old.** `cron` is probably not running: `docker compose ps`,
then `docker compose up -d cron`. The Corpus page shows the last refresh of
each source.

**"more than one user -- name one".** Once a second member exists, commands
that read one member's decks need `--user <name>` (or `DECKSMITH_USER`).

**Commander decks have no comparison.** The precons are missing: run
`docker compose run --rm decksmith ingest precons` and check
`corpus status`.

**Someone cannot sign in.** A member file made before accounts existed has no
password until `user passwd <name>` gives it one. If everyone is signed out at
once, `data/db/session.key` was replaced or deleted.

**Permission denied under `./data`.** The containers run as uid 1000 unless
`DECKSMITH_UID` says otherwise; see
[configuration.md](configuration.md#paths-user-and-time-zone).

**`setup.sh` stops at the same step twice.** The lines above `Stopped at` are
that command's own output and say why. Run the same step by hand from
[install.md](install.md) to see it alone.

**"port is already allocated" when starting.** Something else has it. Set
`DECKSMITH_PORT` in `.env` to a free one and run `docker compose up -d`.

**"cross-site request refused" when signing in.** A reverse proxy is replacing
the `Host` header; see [configuration.md](configuration.md#https).

**`arena-ids` reports `PARTLY DONE: 17lands unreachable`.** Scryfall's ids
were refreshed and 17lands' were kept from the last good run, so the Match log
still reads every card it read yesterday; only cards newer than that are
missing. If it repeats for days, 17lands may have moved its files again: their
dataset index, `https://www.17lands.com/api/public_datasets`, names the current
host, and `SEVENTEEN_LANDS_URL` in `decksmith/arenacards.py` is the one line to
change. The 2026-11-24 move from S3 to `data.17landscapes.com` kept the file's
path and columns.

**A card in a pasted list did not resolve.** The line is reported by name, never
dropped. Most often it is a typo, a card newer than last night's refresh, or a
printing name the index does not know yet; names are stored as written, so a
fix to the index heals old rows (`metagame.reresolve()` runs after every
ingest).

## Command-line reference

`decksmith` below means `.venv/bin/python -m decksmith` on the host, or
`docker compose run --rm decksmith` in a container. Bare, it prints every command.

```sh
decksmith corpus status                     # live counts -- the numbers no doc carries
decksmith ingest all                        # Scryfall + Arena card ids + precons + combos + magnitudes + mechanics
decksmith ingest arena-db <Raw_CardDatabase_*.mtga>  # by hand: Arena's own ids, for the few the daily sources lack
decksmith meta ingest 2026 8 standard       # one month of a field; no date = this month
decksmith meta ingest historic              # magic.gg's Historic events, the last 12 months
decksmith meta classify standard            # archetype definitions + labels (never Historic:
                                            # its decks keep WotC's own names)
decksmith sideboard field                   # what the metagame is
decksmith sideboard profile Eldrazi         # what one archetype sideboards

decksmith user list                         # members, deck counts, admin / no-password flags
decksmith user add <name>                   # a member from the shell; asks for a password
decksmith user passwd <name>                # reset a password; signs them out everywhere else
decksmith user admin <name> [off]           # the usage page

decksmith --user <name> import collection.csv       # ManaBox export: collection + its decks
decksmith --user <name> decks                       # ids
decksmith --user <name> audit [deck_id]             # all layers, in the terminal
decksmith --user <name> upgrade <deck_id> 25 --bracket 3
decksmith --user <name> commander <deck_id> "<card name>"
decksmith --user <name> mechanics <deck_id>               # what the deck wants and supplies; its themes
decksmith --user <name> mechanics fit <deck_id> "<card>"  # how well a card suits THIS deck
decksmith --user <name> arena add <folder or Player.log>  # MTGA logs, exactly as the web upload
decksmith arena recount                     # every member's notes re-counted; queries only

decksmith annotate estimate                 # LLM cost before you spend
decksmith --user <name> annotate decks      # needs ANTHROPIC_API_KEY
decksmith annotations export [file]         # back up what ingest cannot rebuild
                                            # default: data/db/backup/annotations-latest.json.gz
decksmith annotations ship [file]           # the snapshot a clone imports (default data/annotations.json.gz)
decksmith annotations import <file>         # load either; skips rows on cards this corpus lacks
decksmith magnitude                         # where magic.db and the annotations disagree
```

`--user` can be left off while one member exists; after that the CLI refuses to
guess whose decks you mean.

A ManaBox CSV export is the only way to load a collection so far, and only
from the CLI; upgrades then treat the cards you own as free. In a container,
put the file under `./data` first, since that is the only host directory the
containers can see:
`docker compose run --rm decksmith --user <name> import /data/<file>.csv`.
