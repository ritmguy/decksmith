# Configuration

Whetstone reads its settings from environment variables. Under Docker the only
one you have to set is the address to publish the web app on. Everything else
has a working default, and the AI features stay hidden until a provider key is
set: no buttons, no errors, nothing half-working.

**Contents**

- [Where settings go](#where-settings-go)
- [The essentials](#the-essentials)
- [Letting your playgroup in](#letting-your-playgroup-in)
- [Accounts and sign-up](#accounts-and-sign-up)
- [Prices and region](#prices-and-region)
- [AI models and effort](#ai-models-and-effort)
- [Other AI providers, including local models](#other-ai-providers-including-local-models)
- [The paid annotation pipeline](#the-paid-annotation-pipeline)
- [Paths, user and time zone](#paths-user-and-time-zone)
- [The card scanner](#the-card-scanner)

---

## Where settings go

There are three places a setting can live, and one rule that catches people
out.

1. **`.env`**, beside `compose.yaml`. Copy it from `.env.example`, which
   documents every variable in three parts: what Compose itself reads, what is
   passed into the containers, and what only the host CLI reads.
2. **Your shell**, for the host CLI and the tests (`.venv/bin/python -m
   decksmith ...`). They read the same names.
3. **Doppler** (optional). Set `DOPPLER_TOKEN` and every container pulls its
   secrets from a Doppler config at start, overriding `.env`. See
   [doppler.md](doppler.md).

> [!IMPORTANT]
> **A variable in `.env` reaches a container only if `compose.yaml` names it.**
> Compose does not forward the whole file. The tables below mark each variable
> the web container receives from `.env`; for the ones marked *no*, add a line
> to the `web` service's `environment:` block in `compose.yaml`
> (`NAME: ${NAME:-}`), or supply them through Doppler, which has no such
> filter.

After changing `.env`, run `docker compose up -d web cron` to recreate the
containers with the new values. After changing a secret in Doppler, run
`docker compose restart web cron`: Compose cannot see the change, so `up -d`
leaves the old process running.

## The essentials

| Variable | Default | Reaches `web` from `.env` | What it does |
|---|---|---|---|
| `DECKSMITH_BIND` | `127.0.0.1` | read by Compose | The host address the web app is published on. See [Letting your playgroup in](#letting-your-playgroup-in). |
| `DECKSMITH_PORT` | `8811` | read by Compose | The host port it is published on. `80` works, if it is free. |
| `DECKSMITH_DOMAIN` | none | read by Compose | Your own domain, for [HTTPS](#https). Needs `COMPOSE_PROFILES=https` as well. |
| `DECKSMITH_UID`, `DECKSMITH_GID` | `1000` | read by Compose | Who owns the files written under `./data`. See [Paths, user and time zone](#paths-user-and-time-zone). |
| `DECKSMITH_TZ` | `America/New_York` | read by Compose | The time zone the services log in. See [Paths, user and time zone](#paths-user-and-time-zone). |
| `DECKSMITH_PRICE_MARKET` | `usd` | yes | The card prices a member sees until they pick their own: `usd` or `eur`. See [Prices and region](#prices-and-region). |
| `ANTHROPIC_API_KEY` | none | yes | Turns on Ask, Explain this, Brew and the Match log's game review. Also the key the annotation pipeline uses. |
| `ANTHROPIC_AUTH_TOKEN` | none | yes | An OAuth token from `ant auth login`, instead of the key. |
| `DOPPLER_TOKEN` | none | yes | A read-only Doppler service token. The one secret that cannot itself live in Doppler. |

With no provider configured, the API reports `llm: false` and the page shows
no AI affordance anywhere. The audit, upgrades, the field and the match log all
work without one.

## Letting your playgroup in

The app itself speaks **plain HTTP**, on `DECKSMITH_PORT` (8811 unless you change
it). Who can reach it is decided by `DECKSMITH_BIND`:

| `DECKSMITH_BIND` | Who can reach it |
|---|---|
| `127.0.0.1` (default) | This machine only. Put a reverse proxy in front for anyone else. |
| your Tailscale address (`tailscale ip -4`) | Your tailnet. Traffic between devices is encrypted by WireGuard. |
| `0.0.0.0` | Every network the host is on, including the LAN. Passwords cross it in the clear. |

If the machine boots Docker before Tailscale owns its address, the port publish
can fail at boot. `net.ipv4.ip_nonlocal_bind=1` (for example in
`/etc/sysctl.d/99-tailnet-bind.conf`) lets Docker bind the address early, and
`docker compose up -d web` is the manual fix.

### HTTPS

The phone scanner needs HTTPS, because browsers only open the camera on a secure
page. Everything else works without it. There are three ways to get it, and all
of them want `DECKSMITH_BIND=127.0.0.1`, so the plain-HTTP port isn't published
beside them.

**On a tailnet**, Tailscale Serve puts the app at
`https://<machine>.<tailnet>.ts.net`, on the normal port, with a real
certificate:

```sh
tailscale serve --bg 8811        # your DECKSMITH_PORT
```

HTTPS certificates have to be [turned on for the
tailnet](https://tailscale.com/kb/1153/enabling-https) first. They are recorded
in public certificate logs, so the machine's name becomes public; its address
and the app do not.

**On your own domain**, Whetstone can run [Caddy](https://caddyserver.com) for
you, which gets and renews the certificate by itself. Point the domain's DNS at
this machine, open ports 80 and 443, and put both lines in `.env`:

```sh
DECKSMITH_DOMAIN=whetstone.example.com
COMPOSE_PROFILES=https
```

Then `docker compose up -d`. This puts the sign-in page on the internet, so keep
sign-up closed and use real passwords.

**Behind a proxy you already run**, point it at the app's port. For Caddy:

```caddy
whetstone.example.com {
    reverse_proxy 127.0.0.1:8811
}
```

The proxy has to pass the original `Host` header on, or sign-in is refused as a
cross-site request, and should set `X-Forwarded-Proto`, which is how the app
knows to mark its cookie HTTPS-only. Caddy does both; nginx needs
`proxy_set_header Host $host;` and
`proxy_set_header X-Forwarded-Proto $scheme;`.

Pick one address and stay with it. A browser that has signed in at
`https://name` will not let `http://name` replace that cookie, so signing in
over plain HTTP on the same name appears to do nothing.

Ask, Explain and Brew stream their answers as server-sent events. If you use
nginx, turn response buffering off for the app (`proxy_buffering off;`), or
answers arrive all at once at the end instead of as they are written.

## Accounts and sign-up

Every page is behind a sign-in, and each member's decks live in their own
database file. The operator makes accounts from the shell (see
[install.md](install.md#5-create-your-account)); [accounts.md](accounts.md)
covers resetting passwords, admins and the usage page.

| Variable | Default | Reaches `web` from `.env` | What it does |
|---|---|---|---|
| `DECKSMITH_SIGNUP` | closed | yes | `open` (or `on`, `true`, `yes`, `1`) lets anyone who can reach `/login` make an account. Anything else, including a typo, reads as closed. |
| `DECKSMITH_SESSION_KEY` | generated | **no** | Signs web sessions. Leave it unset: the app writes `data/db/session.key` on first start and reuses it. Changing or deleting it signs everyone out. |

Closed, the sign-in page offers only "Sign in", and the API refuses a sign-up
request from anywhere else too: hiding the form is not the lock.
`decksmith user add` works either way. Open, the page becomes "Sign in or
join", and anyone who can reach it can make an account and spend your model
key, so `DECKSMITH_BIND` is what decides who that is.

## Prices and region

**Prices.** Every price Whetstone shows comes from one card market, and each
member picks theirs on their Account page:

| Market | Value | Sign | Whose prices |
|---|---|---|---|
| US dollars | `usd` | `$` | TCGplayer |
| Euros | `eur` | `€` | Cardmarket |

A choice switches everything that member sees: deck bills, Brew budgets,
upgrade picks, land plans, combo completions and the prices the AI is given.
Each market's own prices are used, never a conversion, so a card can be cheap
in one and dear in the other. Scryfall carries both on every printing: of the
15,151 cards in real decks, 99.4% have a price in each (measured 2026-12-10).

`DECKSMITH_PRICE_MARKET` sets the market for members who have not picked one,
so a European playgroup can set `eur` once. Unset, empty or an unknown value
reads as `usd`. A member's own pick always wins. Compose passes it to `web`,
`cron` and the CLI, the three places a price is read; restart with
`docker compose up -d web cron` after changing it.

When a member changes market, the decks whose saved findings carry money are
checked again before the page answers, for up to 20 seconds. Anything left is
picked up by the hourly `audit --stale` job.

MTGO tickets are not offered. Scryfall carries them, but for only 87% of
playable cards. Historic and Brawl brews count Arena wildcards instead of
money in every market.

**Dates and times.** Pages show dates in each reader's own browser time zone
and language, so there is nothing to set for them. The server's own clock is
`DECKSMITH_TZ`, below.

## AI models and effort

Anthropic is the default provider and the only one that needs no extra
configuration.

| Variable | Default | Reaches `web` from `.env` | What it does |
|---|---|---|---|
| `DECKSMITH_MODEL_ANTHROPIC` | `claude-opus-5` | yes | The Claude model for the interactive features (Ask, Explain, Brew, game review). |
| `DECKSMITH_CHAT_EFFORT` | `medium` | yes | How hard Ask thinks, on Claude only: `low`, `medium`, `high`, `xhigh`, `max`. Raise it if answers read thin; lower it for speed and cost. |
| `DECKSMITH_BREW_EFFORT` | `high` | yes | Where a new **60-card** brew starts: `low`, `medium`, `high`. A Commander brew always starts at `medium`. Every brew can change its own effort on the page. |
| `DECKSMITH_REVIEW_EFFORT` | `high` | **no** | Effort for the Match log's game review. |
| `DECKSMITH_NOTE_WRITER_MODEL` | `claude-sonnet-5` | **no** | Writes the game notes a review proposes. |
| `DECKSMITH_NOTE_CHECKER_MODEL` | `claude-opus-5` | **no** | Checks those notes before you see them. |
| `DECKSMITH_CHAT_CUTOFF` | `2026-06-30` | **no** | The chat model's knowledge cutoff. Cards printed after it are looked up in the corpus rather than recalled, so set this when you change models. |

`DECKSMITH_MODEL` is a different thing: the model for [annotation
runs](#the-paid-annotation-pipeline), and nothing else.

Model usage is logged per member, in tokens, and admins can read it at
`/admin`. There is no spending cap.

## Other AI providers, including local models

The interactive features run on any provider that speaks the OpenAI
chat-completions dialect, behind the same interface as Anthropic. Brew's tool
use works on both.

| Variable | What it does |
|---|---|
| `DECKSMITH_PROVIDERS` | Who answers. One name, such as `fireworks`, uses that provider alone. Several, such as `anthropic,openrouter,groq`, are an ordered fallback chain: a provider that fails before its first token falls through to the next; one that fails mid-answer stops, rather than splicing two answers together. |
| `<NAME>_API_KEY` | A provider joins the chain only when its key is set: `OPENAI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `DEEPINFRA_API_KEY`, `TOGETHER_API_KEY`, `FIREWORKS_API_KEY`, `BASETEN_API_KEY`, `HUGGINGFACE_API_KEY`, `CEREBRAS_API_KEY`. |
| `DECKSMITH_MODEL_<NAME>` | **Required** for every non-Anthropic provider, such as `DECKSMITH_MODEL_GROQ=openai/gpt-oss-120b`. There is no sensible default, so a provider without one refuses rather than guesses. |
| `OPENAI_BASE_URL` | Point the `openai` provider at any compatible server: Ollama, vLLM, LM Studio, llama.cpp. A local server needs no key, so this alone makes `openai` count as configured. |

All of these reach the web container from `.env`. Two older names still work:
`DECKSMITH_PROVIDER` for `DECKSMITH_PROVIDERS`, and `DECKSMITH_CHAT_MODEL` for
`DECKSMITH_MODEL_ANTHROPIC`. The newer name wins if both are set. Two things
changed on 2026-12-16: chat no longer follows `DECKSMITH_MODEL`, and no other
provider borrows `DECKSMITH_CHAT_MODEL` when its own model is missing.

A local model through Ollama, for example:

```sh
DECKSMITH_PROVIDERS=openai
OPENAI_BASE_URL=http://host.docker.internal:11434/v1
DECKSMITH_MODEL_OPENAI=qwen3:32b
```

`host.docker.internal` resolves inside the container only if you map it:
add `extra_hosts: ["host.docker.internal:host-gateway"]` to the `web` service
on Linux.

Two things are lost off Anthropic, by design of the dialect: the system prompt
flattens to one string, and there is no prompt caching, so the deck's context
is paid for in full on every question. Expect a smaller local model to follow
Brew's rules less reliably. The engine still checks every card it proposes, so
a weaker model produces more rejected proposals, not illegal decks.

## The paid annotation pipeline

Role annotations (which cards are ramp, removal, card advantage...) come with
the repository as a snapshot (see [install.md](install.md#4-load-the-card-corpus)).
Running your own annotation pass is optional and costs money. It is
Anthropic-only on purpose: it uses the Batches API at half price, and its
evaluations are calibrated per model.

| Variable | Default | What it does |
|---|---|---|
| `DECKSMITH_EFFORT` | `low` | Effort for annotation runs. |
| `DECKSMITH_ANNOTATION_VERSION` | unset | Pins the annotation version the engine reads. **Leave it unset**: the engine picks the version covering the most cards, which is almost always right. |
| `DECKSMITH_MECHANICS_EFFORT` | `medium` | Effort for `scripts/mechanics_read.py`, the paid reading pass for card mechanics. |

`decksmith annotate estimate` prints what a run would cost before you spend
anything. [design-notes.md](design-notes.md#test-the-prompt-before-paying-for-the-corpus)
explains how a prompt is scored before a corpus run.

## Paths, user and time zone

These matter for the host CLI. Inside the image the paths are fixed
(`DECKSMITH_DB_DIR=/data/db`, `DECKSMITH_RAW=/data/raw`) against the `./data`
bind mount, so setting them in `.env` changes nothing in a container.

| Variable | Default | What it does |
|---|---|---|
| `DECKSMITH_DB_DIR` | `./data/db` | Holds `corpus.sqlite` and `users/`. |
| `DECKSMITH_CORPUS` | `$DECKSMITH_DB_DIR/corpus.sqlite` | The shared card corpus, on its own. |
| `DECKSMITH_USERS` | `$DECKSMITH_DB_DIR/users` | The directory of member files, on its own. |
| `DECKSMITH_RAW` | `./data/raw` | Where bulk downloads land. |
| `DECKSMITH_SCAN_ASSETS` | `./data/scan` | The scanner's browser assets. |
| `DECKSMITH_USER` | the only member | Which member a CLI command means. Needed once a second member exists; `--user <name>` does the same per command. |
| `DECKSMITH_TAILNET_WAIT` | `0` | Seconds `decksmith serve` waits for a Tailscale address when given no host. |

**User id.** Every service runs as `1000:1000` so the files it writes under
`./data` belong to the usual first login user. If `id -u` prints something
else, set `DECKSMITH_UID` and `DECKSMITH_GID` in `.env` to your own ids, or the
host CLI and the containers will fight over file ownership. `setup.sh` does it
for you.

**Time zone.** `DECKSMITH_TZ` (read by Compose, default `America/New_York`)
sets the clock every service runs and logs in, as a tz database name such as
`Europe/London` or `Australia/Sydney`. It does not move the nightly refresh:
the schedule in `crontab` is pinned to New York time with `CRON_TZ`, because
its hours are chosen around when Scryfall and MTGO publish. Pages show every
date in the reader's own browser time and locale, so this setting changes
nothing a member sees.

## The card scanner

The phone scanner reads a card's name with OCR that runs in the browser. Its
assets (tesseract.js, three WebAssembly cores and the English model, 23 MB on
disk) are deliberately kept out of the image and fetched once onto the data
mount:

```sh
./scripts/seed-scan-assets.sh
docker compose restart web
```

Without them the API reports `scan: false` and the UI shows no camera at all.
The camera also needs [HTTPS](#letting-your-playgroup-in).
[card-scanner.md](card-scanner.md) explains the pipeline and its thresholds.
