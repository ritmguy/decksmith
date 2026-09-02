# Doppler

Whetstone can pull its secrets from [Doppler](https://www.doppler.com/) at
container start instead of reading them from `.env`. It trades the list of
provider keys in `.env` for one bootstrap token and moves rotation into the
Doppler dashboard.

**It is opt-in and inert by default.** With `DOPPLER_TOKEN` unset — which is
every deployment to date — `entrypoint.sh` execs `python -m decksmith "$@"`
exactly as the plain `ENTRYPOINT` did before it existed. Nothing about the
`.env` path changed.

## How it works

`entrypoint.sh` tests one variable. When it is set:

```sh
exec doppler run --fallback=/data/.doppler.cache -- python -m decksmith "$@"
```

`doppler run` authenticates with the service token, pulls every secret in the
bound project+config, injects them into the child process, and writes an
encrypted cache so a Doppler outage during a restart does not stop boot. The
engine reads `os.environ` either way, so no application code knows the
difference.

All three services (`web`, `decksmith`, `ingest`) build the same image and
therefore share the same entrypoint and the same behaviour.

## Setup

1. Create a Doppler project and a config (`prd`, say).
2. Add the secrets. For the web view that is `ANTHROPIC_API_KEY` — or
   `ANTHROPIC_AUTH_TOKEN`, or whichever `<PROVIDER>_API_KEY` matches
   `DECKSMITH_PROVIDER`. See Part 2 of `.env.example` for the full list.
3. Generate a **read-only service token** scoped to that one config
   (`dp.st.<config>.<random>`).
4. Put it in `.env` on this host:

   ```sh
   DOPPLER_TOKEN=dp.st.prd.xxxxxxxxxxxx
   ```

5. Blank the keys in `.env`. Doppler supplies them at boot.
6. `docker compose up -d web` — no other change.

Verify rather than assume. The app's own report is the honest check, because
it is the same predicate the UI uses to decide whether to render the Ask tab:

```sh
curl -s http://100.91.187.87:8811/api/meta | grep -o '"llm":[^,]*'
```

### `docker compose exec` cannot see Doppler's secrets

This is the trap, and it will fool you into thinking injection is broken (or,
worse, into thinking it worked when it did not).

`doppler run` injects into ONE process tree — the one the entrypoint started.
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

# ALSO TRUE, and answers a different question -- "does Doppler hold it",
# not "did the server get it". Useful when the two disagree.
docker compose exec web sh -c 'doppler run -- printenv GROQ_API_KEY | cut -c1-8'
```

Never print a whole value; `cut` every one of these.

The same asymmetry applies to `docker compose run` — but that one DOES take
the Doppler path, because it starts a fresh container through the entrypoint.
`run` is wrapped, `exec` is not.

## Precedence: Doppler > .env / shell > code default

`entrypoint.sh` does not pass `--preserve-env`, whose default is `"false"`,
so a Doppler secret **overrides** whatever Compose already put in the
environment under the same name.

That is what makes the `web` service's `ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY:-}`
harmless rather than a conflict: with nothing in `.env` Compose injects the
empty string, and Doppler writes over it. It also means a value set in both
places is not ambiguous — Doppler wins — but it *is* confusing to read, so
pick one home per variable. There is a test asserting `--preserve-env` stays
out (`tests/test_deploy_wiring.py`); adding it would invert the precedence
and the empty string would win, leaving `llm: false` with a good key in
Doppler.

### This is not the same filter as compose's `environment:` block

Two independent things decide whether a variable reaches the app, and they
apply to different paths:

- **On the `.env` path**, only names written into a service's `environment:`
  block in `compose.yaml` arrive. Anything else in `.env` is dropped
  silently — no warning, no log line; the code falls back to its default.
- **On the Doppler path**, `doppler run` injects the whole config into the
  process, so the compose block is bypassed. A secret added in Doppler takes
  effect on the next container start with no `compose.yaml` edit.

So a variable that works for a Doppler-backed deploy can be quietly missing
for an `.env`-backed one. When adding a new setting, add it to `compose.yaml`
too.

## What stays in `.env`

- **`DOPPLER_TOKEN` itself.** Doppler cannot fetch its own token. You have
  reduced N secrets to one, not to zero.
- **Part 1 of `.env.example` — read by Compose itself.** `DECKSMITH_BIND` is
  interpolated into the port publish by Compose, on the host, before any
  container exists. Doppler runs inside the container and is far too late to
  supply it; move it and the web view silently publishes on 127.0.0.1 and
  drops off the tailnet.
- **Part 3 — host CLI only.** Never enters a container at all.

`.env.example` is safe to bulk-import (`doppler secrets upload`): every
comment is on its own line, never trailing a value, so no value can pick up
comment text. Strip Parts 1 and 3 first.

## Caveats

- **Fetched at container start only, and `up -d` will not do it.** Adding or
  rotating a secret in Doppler changes nothing Compose can see, so
  `docker compose up -d web` compares its config, finds it identical, prints
  "Running" and leaves the old process alone — the new secret never arrives
  and nothing says so. Use `docker compose restart web`, which re-runs the
  entrypoint and re-fetches, or `up -d --force-recreate web`.
- **The fallback cache is last-known-good, not current.** A restart while
  Doppler is unreachable boots from `data/.doppler.cache` — encrypted, and
  gitignored by name. Drop `--fallback=` from `entrypoint.sh` to fail closed
  instead.
- **First boot with a bad token fails loudly**, exit 1, `Doppler Error:
  Invalid Auth token`. There is no cache to fall back to yet, and a container
  in `restarting` with that in its log is the symptom.
- **~200–500ms of cold-start latency** for the API call.
- **The annotation pipeline is Anthropic-only by design** (Batches API, evals
  calibrated per model). Putting `OPENROUTER_API_KEY` in Doppler reaches the
  `decksmith` service's environment but changes nothing about what it calls.

## Turning it off

Unset `DOPPLER_TOKEN`, restore the keys in `.env`, restart. The next boot
takes the old path. `data/.doppler.cache` can then be deleted.
