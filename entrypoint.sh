#!/bin/sh
# decksmith container entrypoint -- optional Doppler secret injection.
#
# With DOPPLER_TOKEN unset (every deployment before this existed) the
# container behaves exactly as it did when ENTRYPOINT was `python -m
# decksmith` directly: one exec, no extra process, secrets from compose.
#
# With it set, `doppler run` fetches the bound project+config and injects
# every secret into the child. It is NOT given --preserve-env, whose default
# is "false", so a Doppler secret WINS over the same name from compose --
# which is what makes `ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY:-}` in the web
# service harmless: compose sets the empty string, Doppler overwrites it.
#
# --fallback writes an encrypted cache on every success and reads it when
# Doppler's API is unreachable, so a restart during an outage still boots.
# It lives on /data (the bind mount) because the container filesystem is
# recreated on every `up --build` and the cache would be worthless there.
set -e

# Resolve WHAT to run first, then wrap it once. The Doppler branch must not be
# duplicated per command: a second copy is how one of them ends up without
# --fallback, or with --preserve-env, and nothing would tell you.
#
# `cron` is the scheduler service. supercronic inherits this environment, which
# is the whole reason it is not Debian cron -- the jobs need the secrets Doppler
# just injected, and classic cron would hand them a stripped environment and a
# corpus path pointing somewhere else.
if [ "$1" = "cron" ]; then
    set -- supercronic /app/crontab
else
    set -- python -m decksmith "$@"
fi

if [ -n "$DOPPLER_TOKEN" ]; then
    exec doppler run --fallback=/data/.doppler.cache -- "$@"
fi

exec "$@"
