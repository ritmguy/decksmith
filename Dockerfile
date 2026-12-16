# decksmith -- engine image: CLI, scheduled ingest, and the Whetstone web UI.
# Stage 1 builds the Svelte SPA; the final image carries only its dist output.
FROM node:22-slim AS ui
WORKDIR /ui
COPY webapp/package.json webapp/package-lock.json* ./
RUN npm install --no-audit --no-fund
COPY webapp/ ./
COPY docs/guide/ /docs/guide/
# The player's role names, shared with the engine (decksmith/role_names.py).
COPY decksmith/role_names.json /decksmith/role_names.json
RUN npm run build -- --outDir /ui/dist

FROM python:3.12-slim AS base

# DECKSMITH_RAW rides along with DB_DIR: without it the 765MB of bulk dumps
# default to /app/data/raw -- inside the container layer, gone on recreate.
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DECKSMITH_DB_DIR=/data/db \
    DECKSMITH_RAW=/data/raw

# The Doppler CLI -- an OPTIONAL secret-manager wrapper, activated only when
# DOPPLER_TOKEN is set at container start (see entrypoint.sh). Installed from
# Doppler's apt repo rather than the curl|sh installer, whose own gpg
# detection misfires on a slim image. Placed above the requirements copy on
# purpose: it changes about never, so it must not sit in the layer that
# invalidates on a dependency bump.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
    && install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL 'https://packages.doppler.com/public/cli/gpg.DE2A7741A397C129.key' \
        | gpg --dearmor -o /etc/apt/keyrings/doppler-cli-keyring.gpg \
    && echo "deb [signed-by=/etc/apt/keyrings/doppler-cli-keyring.gpg] https://packages.doppler.com/public/cli/deb/debian any-version main" \
        > /etc/apt/sources.list.d/doppler-cli.list \
    && apt-get update && apt-get install -y --no-install-recommends doppler \
    && apt-get purge -y --auto-remove gnupg \
    && rm -rf /var/lib/apt/lists/*

# supercronic -- cron for containers, and the reason it is not Debian's cron:
# classic cron runs jobs with a STRIPPED environment, so everything Doppler
# injected (and DECKSMITH_DB_DIR) would be missing and a job would quietly run
# against the wrong database with no API key. It also wants to be root, while
# every service here runs as 1000:1000. supercronic inherits the environment it
# is started with, runs as any uid, and logs to stdout.
#
# tzdata comes with it because the schedule is America/New_York, and without
# the zone files a container runs every job on UTC while claiming otherwise.
ARG SUPERCRONIC_VERSION=v0.2.33
# One checksum per machine type, from that release's notes. Until 2026-12-16
# only the amd64 binary was fetched, so on a Raspberry Pi the image built, the
# web app ran, and `cron` -- the only thing that refreshes the data -- could
# not start.
ARG SUPERCRONIC_SHA1_AMD64=71b0d58cc53f6bd72cf2f293e09e294b79c666d8
ARG SUPERCRONIC_SHA1_ARM64=e0f0c06ebc5627e43b25475711e694450489ab00
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/* \
    && arch="$(dpkg --print-architecture)" \
    && case "$arch" in \
         amd64) sha1="$SUPERCRONIC_SHA1_AMD64" ;; \
         arm64) sha1="$SUPERCRONIC_SHA1_ARM64" ;; \
         *) echo "no supercronic checksum for $arch; add one above" >&2; exit 1 ;; \
       esac \
    && curl -fsSLO "https://github.com/aptible/supercronic/releases/download/${SUPERCRONIC_VERSION}/supercronic-linux-$arch" \
    && echo "$sha1  supercronic-linux-$arch" | sha1sum -c - \
    && chmod +x "supercronic-linux-$arch" \
    && mv "supercronic-linux-$arch" /usr/local/bin/supercronic
ENV TZ=America/New_York

# Compose runs every service as `1000:1000`, or as DECKSMITH_UID:GID, so the
# ./data bind mount stays owned by the login user. The Doppler CLI wants a home
# to keep its config in and fails to start without one, and Docker takes HOME
# from the passwd entry, which only uid 1000 has here. So HOME is set outright
# and the directory is writable by any uid (sticky, like /tmp).
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin decksmith \
    && chmod 1777 /home/decksmith
ENV HOME=/home/decksmith

WORKDIR /app

# Dependencies first so the layer caches across source edits.
COPY requirements.txt requirements-web.txt ./
RUN pip install --no-cache-dir -r requirements-web.txt

COPY decksmith/ ./decksmith/
COPY web/ ./web/
COPY scripts/ ./scripts/
COPY sql/ ./sql/
COPY --from=ui /ui/dist ./web/dist

# The database and the bulk dumps live on a volume, not in the image:
# the corpus is ~460MB and changes daily, the code does not.
VOLUME ["/data"]

# The entrypoint is a shim, not a new interface: it execs `python -m
# decksmith "$@"` exactly as the plain ENTRYPOINT did, wrapping it in
# `doppler run` only when DOPPLER_TOKEN is set. Every `docker compose run
# decksmith ...` command keeps working unchanged. Note that compose's
# healthcheck `test: ["CMD", ...]` bypasses ENTRYPOINT entirely, so the
# health probe is unaffected either way.
COPY crontab /app/crontab
COPY entrypoint.sh /usr/local/bin/decksmith-entrypoint
ENTRYPOINT ["/usr/local/bin/decksmith-entrypoint"]
CMD ["--help"]
