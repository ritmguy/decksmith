# Doppler

**Last verified against the code: 2026-11-20.**

Whetstone can pull its secrets from [Doppler](https://www.doppler.com/) at
container start instead of reading them from `.env`. It trades the list of
provider keys in `.env` for one bootstrap token and moves rotation into the
Doppler dashboard.

**It is opt-in and inert by default.** With `DOPPLER_TOKEN` unset,
`entrypoint.sh` execs the command directly, exactly as the plain `ENTRYPOINT`
did before it existed. Nothing about the `.env` path changed.

**This host is not in the default state.** `DOPPLER_TOKEN` is set in `.env`,
`data/.doppler.cache` exists, and `docker compose top web cron` shows
`doppler run --fallback=/data/.doppler.cache` as the parent of both the server
and supercronic (checked 2026-09-15, and again 2026-11-20).

## How it works

`entrypoint.sh` resolves *what* to run, then tests one variable and wraps it
once:

```sh
if [ "$1" = "cron" ]; then
    set -- supercronic /app/crontab
else
    set -- python -m decksmith "$@"
fi

if [ -n "$DOPPLER_TOKEN" ]; then
    exec doppler run --fallback=/data/.doppler.cache -- "$@"
fi

exec "$@"
```

There is one `doppler run` line on purpose. A copy per command is how one of
them ends up without `--fallback`, and `tests/test_deploy_wiring.py` asserts
the count stays at one.

`doppler run` authenticates with the service token, pulls every secret in the
bound project+config, injects them into the child process, and writes an
encrypted cache so a Doppler outage during a restart does not stop boot. The
engine reads `os.environ` either way, so no application code knows the
difference.

All four services (`web`, `cron`, `decksmith`, `ingest`) build the same image
and therefore share the same entrypoint and the same behaviour. For `cron` the
child is supercronic, and every job it starts inherits the injected
environment. That is why it is supercronic and not Debian cron, which hands
jobs a stripped environment (see `crontab`).

The CLI comes from Doppler's apt repo (`Dockerfile`). Compose runs every
service as `1000:1000`, and the image gives that uid a passwd entry and a home
(`useradd --uid 1000`). Without one, Docker leaves `HOME` unset and the Doppler
CLI fails to start rather than fall back to `/tmp`.

## Setup

1. Create a Doppler project and a config (`prd`, say).
2. Add the secrets. For the web view that is `ANTHROPIC_API_KEY`, or
   `ANTHROPIC_AUTH_TOKEN`, or the keys for whatever `DECKSMITH_PROVIDER` /
   `DECKSMITH_PROVIDERS` names. See *What can live in Doppler* below, and Part 2
   of `.env.example`.
3. Generate a **read-only service token** scoped to that one config
   (`dp.st.<config>.<random>`).
4. Put it in `.env` on this host:

   ```sh
   DOPPLER_TOKEN=dp.st.prd.xxxxxxxxxxxx
   ```

5. Blank the keys in `.env`. Doppler supplies them at boot.
6. `docker compose up -d web cron`. The `.env` change makes Compose recreate
   both; no other change is needed.

Verify rather than assume. The app's own report is the honest check, because
it is the same predicate the UI uses to decide whether to render the Ask tab.
Every `/api/` route outside `/api/auth/*` needs a session since 2026-09-15
(`_SessionGate` in `web/app.py`), so mint one first:

```sh
SESSION=$(.venv/bin/python scripts/session_cookie.py chris)
curl -s -b "ws_session=$SESSION" http://100.91.187.87:8811/api/meta | grep -o '"llm":[^,]*'
```

Without the cookie this prints nothing: the body is `{"detail":"signed out"}`.
`session_cookie.py` signs with `data/db/session.key`, so while
`DECKSMITH_SESSION_KEY` lives in Doppler its cookie is rejected. In that case,
use the `/proc` check below.

### `docker compose exec` cannot see Doppler's secrets

This is the trap, and it will fool you into thinking injection is broken (or,
worse, into thinking it worked when it did not).

`doppler run` injects into ONE process tree: the one the entrypoint started.
`docker compose exec` starts a brand-new process straight from the image,
which never passes through `entrypoint.sh`. It therefore sees only what
Compose put in the container's environment: `.env` values and nothing else.

A variable set in BOTH places looks fine either way, which is what makes this
quiet. A Doppler-only secret is simply absent:

```sh
# LIES: reads the compose value, or nothing at all
docker compose exec web printenv GROQ_API_KEY

# TRUE: what the running server actually has
docker compose exec web sh -c \
  'tr "\0" "\n" < /proc/$(pidof -s python)/environ | grep ^GROQ_API_KEY= | cut -c1-20'

# The same for the scheduler, whose long-running process is supercronic
docker compose exec cron sh -c \
  'tr "\0" "\n" < /proc/$(pidof -s supercronic)/environ | grep ^ANTHROPIC_API_KEY= | cut -c1-20'

# ALSO TRUE, and answers a different question -- "does Doppler hold it",
# not "did the server get it". Useful when the two disagree.
docker compose exec web sh -c 'doppler run -- printenv GROQ_API_KEY | cut -c1-8'
```

Never print a whole value; `cut` every one of these. Do not run `docker compose
config` to inspect this either. It prints the `.env` values in clear text.

The same asymmetry applies to `docker compose run`, but that one DOES take
the Doppler path, because it starts a fresh container through the entrypoint.
`run` is wrapped, `exec` is not.

## Precedence: Doppler > .env / shell > code default

`entrypoint.sh` does not pass `--preserve-env`, whose default is `"false"`,
so a Doppler secret **overrides** whatever Compose already put in the
environment under the same name.

That is what makes the `web` service's `ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY:-}`
harmless rather than a conflict: with nothing in `.env` Compose injects the
empty string, and Doppler writes over it. It also means a value set in both
places is not ambiguous (Doppler wins), but it *is* confusing to read, so
pick one home per variable. There is a test asserting `--preserve-env` stays
out (`tests/test_deploy_wiring.py`); adding it would invert the precedence
and the empty string would win, leaving `llm: false` with a good key in
Doppler.

**`${VAR:-}` sets the empty string, and one variable cannot survive that.**
`web` and `ingest` use the mapping form (`VAR: ${VAR:-}`). `decksmith` and
`cron` use the list form with bare names (`- DOPPLER_TOKEN`,
`- DECKSMITH_ANNOTATION_VERSION`), because a bare name passes a variable only
when it is set. `annotate.py` parses `DECKSMITH_ANNOTATION_VERSION` with
`int()` at import, so an empty string is a `ValueError` in every command that
imports it. Doppler overrides every service, so the same rule holds there. Keep
`DECKSMITH_ANNOTATION_VERSION` out of the Doppler config unless it holds a
number.

### This is not the same filter as compose's `environment:` block

Two independent things decide whether a variable reaches the app, and they
apply to different paths:

- **On the `.env` path**, only names written into a service's `environment:`
  block in `compose.yaml` arrive. Anything else in `.env` is dropped
  silently, with no warning and no log line; the code falls back to its
  default. The blocks differ per service. `web` takes the provider block.
  `decksmith` takes the annotation variables. `cron` takes only `DOPPLER_TOKEN`,
  `ANTHROPIC_API_KEY`, `DECKSMITH_ANNOTATION_VERSION` and `TZ`. `ingest` takes
  only `DOPPLER_TOKEN` and `ANTHROPIC_API_KEY`.
- **On the Doppler path**, `doppler run` injects the whole config into the
  process, so the compose block is bypassed. A secret added in Doppler takes
  effect on the next container start with no `compose.yaml` edit, in all four
  services.

So a variable that works for a Doppler-backed deploy can be quietly missing
for an `.env`-backed one. When adding a new setting, add it to `compose.yaml`
too, except for `DECKSMITH_SESSION_KEY`, which is left out on purpose (below).
Four later settings were not added (checked 2026-11-20):
`DECKSMITH_REVIEW_EFFORT`, `DECKSMITH_NOTE_WRITER_MODEL`,
`DECKSMITH_NOTE_CHECKER_MODEL` and `DECKSMITH_CHAT_CUTOFF` reach `web` only
through Doppler, and none is in `.env.example`. `DECKSMITH_SIGNUP`, the fifth,
was added to both on 2026-12-10.

## What can live in Doppler

Everything in Part 2 of `.env.example`. By reader:

| Variable | Read by | Notes |
|---|---|---|
| `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` | `web` (chat); `decksmith` (annotation) | Either one makes `anthropic` configured for chat. On the `.env` path only the API key is passed to `decksmith`, `cron` and `ingest`. |
| `OPENAI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `DEEPINFRA_API_KEY`, `TOGETHER_API_KEY`, `FIREWORKS_API_KEY`, `BASETEN_API_KEY`, `HUGGINGFACE_API_KEY`, `CEREBRAS_API_KEY` | `web` | `advisor.OPENAI_COMPAT`. A provider joins the chain only when its key is set. |
| `OPENAI_BASE_URL` | `web` | Alone makes `openai` configured; a local server needs no key. |
| `DECKSMITH_PROVIDER`, `DECKSMITH_PROVIDERS` | `web` | One provider, or an ordered fallback chain. Neither set means `anthropic`. |
| `DECKSMITH_MODEL_<PROVIDER>` | `web` | Needed by every non-Anthropic provider, which otherwise falls back to `DECKSMITH_CHAT_MODEL` and raises if that is unset too. |
| `DECKSMITH_MODEL`, `DECKSMITH_CHAT_MODEL`, `DECKSMITH_CHAT_EFFORT` | `web`; `DECKSMITH_MODEL` also annotation | Settings, not secrets. The chat model falls back to `DECKSMITH_MODEL`, then `claude-opus-5`; effort defaults to `medium` and is Ask's alone (a brew never reads it, brew-merge M10). |
| `DECKSMITH_BREW_EFFORT` | `web` | A new 60-card brew's effort, default `high`. Commander brews start at `medium` regardless. |
| `DECKSMITH_REVIEW_EFFORT`, `DECKSMITH_NOTE_WRITER_MODEL`, `DECKSMITH_NOTE_CHECKER_MODEL` | `web` | The Match log's game review (default `high`) and its notes' writer and checker (`claude-sonnet-5`, `claude-opus-5`). Doppler is the only route in. |
| `DECKSMITH_CHAT_CUTOFF` | `web` | The model's knowledge cutoff, default `2026-06-30`, for "newer than you". Doppler only. |
| `DECKSMITH_SIGNUP` | `web` (`auth.signup_open`) | `open`/`on`/`true`/`yes`/`1` opens sign-up; anything else, unset included, keeps it closed. Read per request; a Doppler change needs `restart web`. Also settable in `.env` since 2026-12-10. |
| `DECKSMITH_PRICE_MARKET` | `web`, `cron`, `decksmith` (`prices.default`) | The card prices of a member who has not picked their own: `usd` (TCGplayer) or `eur` (Cardmarket). Empty or unknown reads as `usd`. In `compose.yaml` and `.env.example` from the start (2026-12-10). |
| `DECKSMITH_EFFORT`, `DECKSMITH_ANNOTATION_VERSION` | `decksmith` (annotation) | The version must be a number or absent (above). |
| `DECKSMITH_SESSION_KEY` | `web` (`auth._key`) | Optional. Doppler is the only route into a container. |

The annotation pipeline is Anthropic-only by design, so a provider key in
Doppler reaches the `decksmith` service's environment and changes nothing
about what it calls.

### `DECKSMITH_SESSION_KEY`

Best left unset. Then the web service generates a key once into
`data/db/session.key` (mode 600) and reuses it, so a rebuild does not sign the
pod out (`decksmith/auth.py`, `_key`). `compose.yaml` deliberately does not
name it, so a value in `.env` never reaches a container. A Doppler secret of
that name does, because `doppler run` injects every secret in the config.

- Adding, changing or removing it signs everyone out. Turning Doppler off
  while the key lives there counts as removing it.
- An empty value counts as unset, and the file key is used.
- `scripts/session_cookie.py` runs on the host and signs with the file, so its
  cookies are rejected while the key lives in Doppler.

## What stays in `.env`

- **`DOPPLER_TOKEN` itself.** Doppler cannot fetch its own token. You have
  reduced N secrets to one, not to zero.
- **Part 1 of `.env.example`, read by Compose itself.** Compose interpolates
  `DECKSMITH_BIND` into the port publish on the host, before any container
  exists. Doppler runs inside the container and is far too late to supply it.
  Move it and the web view silently publishes on 127.0.0.1 and drops off the
  tailnet.
- **Part 3, host CLI only.** Never enters a container at all.

`.env.example` is safe to bulk-import (`doppler secrets upload`): every
comment is on its own line, never trailing a value, so no value can pick up
comment text. Strip Parts 1 and 3 first. Part 2's one uncommented line is
`ANTHROPIC_API_KEY=`: fill it or drop it before uploading, because an empty
key does not belong in a config whose values win.

## Caveats

- **Fetched at container start only, and `up -d` will not do it.** Adding or
  rotating a secret in Doppler changes nothing Compose can see, so
  `docker compose up -d web` compares its config, finds it identical, prints
  "Running" and leaves the old process alone. The new secret never arrives
  and nothing says so. Use `docker compose restart web cron`, which re-runs the
  entrypoint and re-fetches, or `up -d --force-recreate web cron`. `cron`
  counts too, because its jobs inherit the environment supercronic started
  with.
- **The fallback cache is last-known-good, not current.** A restart while
  Doppler is unreachable boots from `data/.doppler.cache`, which is encrypted
  and gitignored by name. Drop `--fallback=` from `entrypoint.sh` to fail closed
  instead.
- **First boot with a bad token fails loudly**, exit 1, `Doppler Error:
  Invalid Auth token`. On a first boot there is no cache to fall back to, and a
  container in `restarting` with that in its log is the symptom. This host has
  had a cache since its first successful start. What a bad token does with a
  cache present has not been tested here.
- **~200–500ms of cold-start latency** for the API call.
- **The annotation pipeline is Anthropic-only by design** (Batches API, evals
  calibrated per model). Putting `OPENROUTER_API_KEY` in Doppler reaches the
  `decksmith` service's environment but changes nothing about what it calls.

## Turning it off

Unset `DOPPLER_TOKEN`, restore the keys in `.env`, then run
`docker compose up -d web cron`. Do not use `restart` here: it keeps the
container's old environment, token included, because Compose re-reads `.env`
only when it creates a container. The next boot takes the old path.

Anything that lived only in Doppler reverts to its compose default. HANDOFF
records `DECKSMITH_CHAT_EFFORT` as `high` there, and without Doppler it is
compose's `medium`. A Doppler-held `DECKSMITH_SESSION_KEY` reverts to the file
key and signs everyone out. `data/.doppler.cache` can then be deleted.
