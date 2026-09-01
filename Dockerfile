# decksmith -- engine image: CLI, scheduled ingest, and the read-only web view.
FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DECKSMITH_DB_DIR=/data/db

WORKDIR /app

# Dependencies first so the layer caches across source edits.
COPY requirements.txt requirements-web.txt ./
RUN pip install --no-cache-dir -r requirements-web.txt

COPY decksmith/ ./decksmith/
COPY web/ ./web/
COPY scripts/ ./scripts/
COPY sql/ ./sql/

# The database and the bulk dumps live on a volume, not in the image:
# the corpus is ~460MB and changes daily, the code does not.
VOLUME ["/data"]

ENTRYPOINT ["python", "-m", "decksmith"]
CMD ["--help"]
