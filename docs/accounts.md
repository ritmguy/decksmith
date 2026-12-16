# Accounts

Whetstone has name + password accounts. Each member's decks are private to
them, and every model call is logged against the member who made it. An admin
can see everyone's usage in tokens, and nobody else's decks. **Since
2026-11-18 the operator makes accounts** (`decksmith user add`); open sign-up
is off unless `DECKSMITH_SIGNUP=open`.

Last verified against the code: 2026-11-20

Before this, the app assumed that reaching the host *was* the login: `?user=`
in the URL chose whose decks to show, and nothing said who was asking. That
held for one person on a tailnet. It stopped holding once the pod joined and
the app was also reachable from the LAN, and the moment a second user file
existed three things broke at once — see [What went wrong first](#what-went-wrong-first).

---

## For a member

- **Join** by asking the operator, who makes the account and tells you its
  name and password. Sign in at `/login`, then change the password on the
  account page. With sign-up open (below), `/login` also has *Create account*:
  a name (lowercase letters, digits, `-`, `_`, up to 32; capitals are saved as
  lowercase, so `Mike` and `mike` are the same person) and a password of at
  least 8 characters. No email.
- **Sign in** once per device; the session lasts 180 days.
- **Your decks are yours.** A deck link someone else sends you opens as
  "There's no deck N in your account" — deck ids are per member. To share a
  deck, export the list and paste it.
- **Change your password** on the account page (click your name in the nav).
  Every *other* device you were signed in on is signed out; this one stays in.
- **Forgot it?** There is no reset email. The operator sets a new one.

## For the operator

```sh
decksmith user list                    # members, deck counts, [admin], [NO PASSWORD]
decksmith user add <name>              # create one from the shell (asks for a password)
decksmith user passwd <name>           # set or reset a password; signs out their other devices
decksmith user admin <name> [off]      # the usage page is for admins only
rm data/db/users/<name>.sqlite*        # remove a member entirely -- their sessions die with the file
```

In the container: `docker compose run --rm decksmith user passwd <name>`. On
the host: `.venv/bin/python -m decksmith user ...`. `passwd` asks twice at a
terminal and reads one line from stdin otherwise, so it can be scripted.

**With two members, name one.** A second member file exists since
2026-11-17, and every command that reads one member's decks refuses to guess
(`db.resolve_user`): `decks`, `audit <id>`, `import`, `commander`, `upgrade`,
`mechanics <id>`, `sideboard`, `annotate` and `arena add` need `--user <name>` (or
`DECKSMITH_USER`). `user ...` names its member already; `audit --stale` and
`arena recount` loop every member. **`meta` needs it too**, though it reads
only the corpus: `meta ingest` and `meta classify` open a member's file, so
cron's daily Modern and Standard runs have exited "more than one user" since
2026-11-18 (checked 2026-11-20 in `docker compose logs cron` and
`ingest_log`). `meta ingest historic` does not.

**A passwordless account cannot sign in.** Accounts created before passwords
existed must be given one with `user passwd` — the first person to type the
name does not get to claim it. That rule is the whole reason an old account
is not a free account.

**The usage page** (`/admin`, linked in the nav for admins) lists every member:
calls, input/output/cache tokens, last use, and calls per route. The table's
route columns are `ask`, `brief`, `build` and `brew`; `brief` and `build`
stopped growing when Build retired (2026-11-05), and the game review's
`review`, `note-write` and `note-check` calls count in the totals only. Tokens rather than dollars: prices change and there is no price table
in the repo; the tokens are what was actually spent. There is **no cap** —
a cap, if one is ever wanted, is set from these numbers rather than guessed.

---

## How it works

**There is still no registry.** An account is its file,
`data/db/users/<name>.sqlite`, and everything the login needs lives in that
file's `user_meta`: `password_hash`, `admin`, `session_epoch`. `cp` backs a
person up whole; `rm` removes them whole.

**Passwords** are `hashlib.scrypt` (n=2^14, r=8, p=1, 16-byte salt), stored as
`scrypt$n$r$p$salt$hash` so the parameters can rise later without a migration.
Standard library only — no new dependency. An unknown name is checked against
a dummy hash so it costs the same ~50ms as a wrong password, and both get the
same message, `wrong name or password`.

**Sessions are stateless signed cookies.** `ws_session` carries
`name|epoch|issued` plus an HMAC-SHA256. A cookie is accepted only if the
signature is good, it is under 180 days old, the member's file still exists,
and its epoch matches `session_epoch`. Changing a password bumps the epoch,
which is how "sign out everywhere else" works with no session table. The cookie
is `HttpOnly` and `SameSite=Lax` — Lax so a deck link pasted into a group chat
opens signed in. It is `Secure` exactly when the browser came over HTTPS, which
the app learns from the proxy's `X-Forwarded-Proto`; over plain HTTP a `Secure`
cookie would never be sent back.

**The signing key** is `DECKSMITH_SESSION_KEY` if set, otherwise a key generated
once into `data/db/session.key` (mode 600) and reused, so a rebuild does not
sign the pod out. Deleting or changing it signs everyone out. `compose.yaml`
does not pass the variable, so setting it in `.env` does nothing to the
container; a Doppler secret of that name does reach it.

**The gate.** `web/app.py`'s `_SessionGate` is a pure-ASGI middleware that
answers `401 {"detail": "signed out"}` to any `/api/` request without a valid
session, except `/api/auth/*`. Every route *also* takes `Depends(_me)`, which
supplies the signed-in name as the owner of everything the route reads or
writes. The middleware exists so a route added later is behind the login
whether or not its author remembered the dependency — and a test proves the
gate on its own, by adding a route with no dependency and expecting a 401.
The SPA shell, `/assets`, `/static`, `/scan` and `/healthz` stay open (the
sign-in page has to load); `/healthz` no longer lists who has an account.

**Cross-site writes** are refused twice: Lax cookies are not sent on a
cross-site POST or DELETE, and the gate rejects a mutating request whose
`Origin` does not match `Host`.

**Login throttling** is in process memory, per name: five failures, then a 30s
lockout that doubles, capped at an hour (`429` with `retry_after`). It resets on
a success and on a deploy, which is acceptable for a pod.

**Usage** leaves a provider as an attribute — each provider appends a row per
finished model call to its `usage` list — and the web layer writes those rows to
`llm_usage` in the member's own file when the stream ends. It cannot be an
event: every consumer of the model's event stream treats an unknown type as
answer text, so a usage event would print into an Ask answer or a Brew turn
(and, while Build lived, into a drafted decklist). A request that ends in an error still writes its rows, with
`ok = 0`, because the tokens were still spent. `ok` describes the request, not
each call: a provider that failed before a fallback answered is logged `ok = 1`
with the rest. More in [ask-and-builder.md](ask-and-builder.md).

**Sign-in and sign-out are full page loads.** Browser module state outlives
components here (a deck's Ask conversation, cached formats), and deck ids are
per member, so the next person to sign in on a device must start from a fresh
page or they could meet the previous person's conversation under their own
deck 3.

### The API

| call | answers |
|---|---|
| `GET /api/auth/signup` | 200 `{open}`: whether the page offers *Create account* |
| `POST /api/auth/signup {name, password}` | 200 `{user, admin}` + cookie · 400 bad name / short password · 403 sign-up closed · 409 taken |
| `POST /api/auth/login {name, password}` | 200 `{user, admin}` + cookie · 401 · 429 `{detail, retry_after}` |
| `POST /api/auth/logout` | 200, cookie cleared |
| `GET /api/auth/me` | 200 `{user, admin}` · 401 |
| `POST /api/auth/password {current, new}` | 200 + fresh cookie · 400 · 401 (`signed out`, or a wrong current password) |
| `GET /api/admin/usage` | 200 `{members: [...]}` · 403 |
| any other `/api/*` with no session | 401 `{"detail": "signed out"}` |

Every `_base()` payload carries `{user, admin, llm, scan}`; the list of other
members is gone.

---

## What went wrong first

Reproduced against a scratch server with two users before any of this was
built (2026-09-15). All three fired the moment a second user file existed:

1. **The app stopped starting.** The startup warmer and `/healthz` called
   `db.connect()` with no user, which falls back to "the only user" and raises
   `SystemExit` once there are two — which `except Exception` does not catch.
   Under `restart: unless-stopped`, adding a person would have crash-looped the
   container. Both now use `db.connect_shared()`, an empty in-memory user with
   the corpus attached read-only.
2. **Nobody could pick who they were.** Every URL without `?user=` answered 400,
   including the call the nav used to list the names. Sessions replaced that.
3. **`?user=../corpus` opened the shared corpus as a writable database** and
   migrated it on a plain GET (against a corpus-shaped test file: 2 columns, a
   table and 3 triggers added). A user name becomes a file path, so it is now
   checked against `db.USER_NAME` in `db.user_path` — the one place a name
   becomes a path. Even a validly *signed* cookie naming `../victim` is refused
   there.

## Limits

- **Plain HTTP.** On the LAN a password crosses the network unencrypted; the
  tailnet path is WireGuard-encrypted.
- **Sign-up is closed by default** (2026-11-18). Opened, anyone who can reach
  the port (the LAN as well as the tailnet) can make an account and use the
  model on the operator's key. `DECKSMITH_SIGNUP` opens it with `open`, `on`,
  `true`, `yes` or `1`; anything else, unset included, is closed. It is read
  per request. Set it in `.env` and run `docker compose up -d web`, or in
  Doppler and run `docker compose restart web`; `compose.yaml` has named it
  since 2026-12-10, before which only Doppler could reach the container. A
  join code was considered and declined.
- **No sharing.** Decks are strictly private; if sharing is ever wanted, the
  shape is an explicit share link, not a return of the old user list.
- **Collections** still import only from the CLI:
  `decksmith --user <name> import <manabox.csv>`.
- **Throttle state** lives in one process and resets on deploy.

## Code and tests

| | |
|---|---|
| `decksmith/auth.py` | hashing, sessions, signup/login, throttle, admin flag |
| `decksmith/usage.py` | `record()` and the admin `summary()` |
| `decksmith/db.py` | `USER_NAME`, `user_path`, `connect_shared`, `llm_usage` in `_USER_TABLES` |
| `decksmith/cli.py` | `user list / add / passwd / admin` |
| `web/app.py` | `_SessionGate`, `_me`, `/api/auth/*`, `/api/admin/usage`, `_record_usage` |
| `webapp/src/pages/Login.svelte`, `Account.svelte`, `Admin.svelte` | the three pages |
| `webapp/src/lib/api.ts`, `lib/stream.ts` | 401 → `/login?next=…` as a full page load |
| `scripts/session_cookie.py` | mint a cookie for screenshot rigs without a password |
| `tests/test_auth.py`, `tests/test_usage_metering.py`, `tests/test_web.py` | the properties above, each checked against the pre-change code |

Full build record and decisions D1–D20: `plans/multi-user.md` (local, untracked).
