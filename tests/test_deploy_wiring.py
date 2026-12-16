"""The deployment files are load-bearing and nothing else tests them.

Every failure this guards against is SILENT: a service that quietly runs
without its secrets, a Doppler token that never reaches the process, an
entrypoint that swallows its arguments. None of them raise; the app just
behaves as though the key were absent, which is a supported state.

These read the files as data. They do not build or run a container.
"""
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = yaml.safe_load((ROOT / "compose.yaml").read_text())
ENTRYPOINT = (ROOT / "entrypoint.sh").read_text()
# Comment-free, line continuations folded: the entrypoint documents the flags
# it deliberately does NOT pass, so a naive substring test on the whole file
# would find --preserve-env in the prose explaining why it is absent.
ENTRYPOINT_CODE = " ".join(
    ln.split("#", 1)[0].strip().rstrip("\\")
    for ln in ENTRYPOINT.splitlines()
    if ln.strip() and not ln.strip().startswith("#")
)
DOCKERFILE = (ROOT / "Dockerfile").read_text()

# Every service built from this repo's image runs entrypoint.sh, so every one
# of them can take the Doppler path -- and must be handed the token to do it.
SERVICES = ("decksmith", "web", "ingest", "cron")


def _env(service: str) -> dict[str, str | None]:
    """Compose accepts two shapes for `environment:` and this repo uses both.

    A list entry is either `NAME` (pass through only if set on the host) or
    `NAME=value`; a mapping is always `NAME: value`. Normalise to a dict so a
    test can ask about a name without caring which form its service chose.
    """
    raw = COMPOSE["services"][service].get("environment", {})
    if isinstance(raw, dict):
        return {k: v for k, v in raw.items()}
    out: dict[str, str | None] = {}
    for item in raw:
        name, sep, value = str(item).partition("=")
        out[name] = value if sep else None
    return out


@pytest.mark.parametrize("service", SERVICES)
def test_doppler_token_reaches_every_service(service):
    """Without this the wrapper is dead code: entrypoint.sh tests a variable
    the container was never given, so it always takes the .env path."""
    assert "DOPPLER_TOKEN" in _env(service)


@pytest.mark.parametrize("service", SERVICES)
def test_services_build_the_image_that_has_the_entrypoint(service):
    assert COMPOSE["services"][service].get("image") == "decksmith:latest"


def test_signup_setting_reaches_the_web_service():
    """`auth.signup_open()` reads DECKSMITH_SIGNUP in the web process. Until
    2026-12-10 compose did not name it, so `DECKSMITH_SIGNUP=open` in `.env`
    changed nothing and only a Doppler deploy could open sign-up -- and the
    page simply kept saying "Sign in", which is also the correct closed state.
    """
    assert "DECKSMITH_SIGNUP" in _env("web")


@pytest.mark.parametrize("service", ["web", "cron", "decksmith"])
def test_the_default_price_market_reaches_every_service_that_prices(service):
    """`prices.default()` reads DECKSMITH_PRICE_MARKET wherever a finding is
    priced: the web (pages, the Account change), cron (the hourly `audit
    --stale`) and the CLI. Named here from the start, so it cannot repeat
    DECKSMITH_SIGNUP, whose `.env` line reached nothing until 2026-12-10. An
    empty value reads as dollars, so the mapping form is safe."""
    assert _env(service).get("DECKSMITH_PRICE_MARKET") == "${DECKSMITH_PRICE_MARKET:-}"


@pytest.mark.parametrize("service", SERVICES)
def test_the_only_bind_mount_is_the_data_directory(service):
    """One copy of the truth: every service shares `./data` with the host CLI.
    A mount of a host FILE outside it is personal to one machine -- the
    `decksmith` service mounted `./ManaBox_Collection 2.csv` until 2026-12-10,
    a file absent even from the repo it lived in, and Docker answers a missing
    bind source by creating a root-owned DIRECTORY of that name on the first
    `docker compose run`. A collection to import goes under ./data instead.
    """
    for vol in COMPOSE["services"][service].get("volumes", []):
        src = str(vol).split(":", 1)[0]
        assert src == "./data", f"{service} mounts {vol!r}; put it under ./data"


@pytest.mark.parametrize("service", SERVICES)
def test_every_service_takes_its_clock_from_decksmith_tz(service):
    """One setting for the zone the logs are in (regional-settings D8). A
    service left on the image's baked TZ would log an hour or a day apart from
    the rest, and nothing would say which clock a line was written in."""
    assert _env(service).get("TZ") == "${DECKSMITH_TZ:-America/New_York}"


def test_the_schedule_is_pinned_before_the_first_job():
    """The crontab's times follow the sources, not the operator: Scryfall's
    dump lands overnight US time, so `ingest oracle` at 04:15 New York must
    stay 04:15 New York when DECKSMITH_TZ moves the containers' clock.
    supercronic reads `CRON_TZ=` for every job below it."""
    lines = [ln.strip() for ln in (ROOT / "crontab").read_text().splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    assert lines[0] == "CRON_TZ=America/New_York"


def test_annotation_version_is_never_passed_as_an_empty_string():
    """A bare name passes a variable ONLY IF SET. `${VAR:-}` sets the empty
    string instead, and annotate.py parses this one with int() AT IMPORT --
    so any command that imports that module dies with
    `ValueError: invalid literal for int() with base 10: ''`, which looks
    nothing like its cause.

    Asserted across EVERY service, not just the one that runs annotations:
    whether a given service's commands happen to import annotate today is luck,
    and the next scheduled job changes it.
    """
    for service in SERVICES:
        env = _env(service)
        if "DECKSMITH_ANNOTATION_VERSION" in env:
            assert env["DECKSMITH_ANNOTATION_VERSION"] is None, (
                f"{service} would inject an empty DECKSMITH_ANNOTATION_VERSION")


def test_entrypoint_execs_whatever_it_resolved_on_both_paths():
    """The shim must stay a shim, and the Doppler branch must exist ONCE.

    The command is resolved into "$@" first and wrapped after, so adding a
    service cannot fork the Doppler logic -- a second copy is how one of them
    ends up without --fallback, or with --preserve-env, silently.
    """
    assert ENTRYPOINT_CODE.count("exec ") == 2, "expected exactly two exec paths"
    assert ENTRYPOINT_CODE.count("doppler run") == 1, "the Doppler branch forked"
    assert ENTRYPOINT_CODE.count('python -m decksmith "$@"') == 1
    assert 'exec "$@"' in ENTRYPOINT_CODE


def test_the_cron_service_is_routed_through_the_same_wrapper():
    """supercronic must inherit the Doppler-injected environment. If cron were
    given its own entrypoint it would run every job without the secrets."""
    assert 'if [ "$1" = "cron" ]' in ENTRYPOINT_CODE
    assert "supercronic /app/crontab" in ENTRYPOINT_CODE


def test_entrypoint_is_conditional_on_the_token():
    """Doppler is opt-in. An unconditional `doppler run` would break every
    deployment that has no token -- which is all of them today."""
    assert '[ -n "$DOPPLER_TOKEN" ]' in ENTRYPOINT_CODE


def test_doppler_secrets_win_over_compose():
    """`--preserve-env` defaults to "false", meaning Doppler overrides the
    process environment. That is what makes the web service's
    `ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY:-}` harmless on the Doppler path:
    compose sets the empty string and Doppler writes over it. Passing
    --preserve-env would invert the precedence and the empty string would win,
    so the app would report `llm: false` with a perfectly good key in Doppler."""
    assert "--preserve-env" not in ENTRYPOINT_CODE


def test_fallback_cache_lives_on_the_data_mount():
    """Anywhere else and it is inside the container layer, discarded on every
    `up --build` -- an outage-resilience feature that never survives to be
    used. data/.doppler.cache is gitignored by name."""
    assert "--fallback=/data/.doppler.cache" in ENTRYPOINT_CODE
    assert "data/.doppler.cache" in (ROOT / ".gitignore").read_text()


def test_image_can_actually_run_the_wrapper():
    assert "install -y --no-install-recommends doppler" in DOCKERFILE
    assert "COPY entrypoint.sh /usr/local/bin/decksmith-entrypoint" in DOCKERFILE
    assert '"/usr/local/bin/decksmith-entrypoint"' in DOCKERFILE


def test_any_uid_has_a_home_for_the_doppler_config():
    """Compose runs as `1000:1000` unless DECKSMITH_UID/GID say otherwise.
    Docker takes HOME from the passwd entry, which only uid 1000 has, and the
    Doppler CLI won't start without a home it can write to. So HOME is set in
    the image and any uid can write there."""
    assert "useradd --uid 1000" in DOCKERFILE
    assert "chmod 1777 /home/decksmith" in DOCKERFILE
    assert "ENV HOME=/home/decksmith" in DOCKERFILE
    for service in SERVICES:
        assert (COMPOSE["services"][service].get("user")
                == "${DECKSMITH_UID:-1000}:${DECKSMITH_GID:-1000}")


def test_the_scheduler_is_fetched_for_the_machine_it_runs_on():
    """Only the amd64 binary was fetched until 2026-12-16. On ARM the image
    still built and `web` still ran; `cron`, the one thing that refreshes the
    data, was the part that couldn't start."""
    assert "dpkg --print-architecture" in DOCKERFILE
    for arch in ("AMD64", "ARM64"):
        assert f"ARG SUPERCRONIC_SHA1_{arch}=" in DOCKERFILE
        assert f'{arch.lower()}) sha1="$SUPERCRONIC_SHA1_{arch}"' in DOCKERFILE


def test_every_provider_can_be_set_up_from_env():
    """Compose hands `web` only the names it lists, so a provider added to
    `advisor` and not here would work from Doppler and never from .env."""
    from decksmith import advisor
    env = COMPOSE["services"]["web"]["environment"]
    for name, (key, _) in advisor.OPENAI_COMPAT.items():
        assert {key, f"DECKSMITH_MODEL_{name.upper()}"} <= set(env), name
    assert {"DECKSMITH_PROVIDERS", "DECKSMITH_MODEL_ANTHROPIC"} <= set(env)
    # The older names are still passed on; the annotation model is not chat's.
    assert {"DECKSMITH_PROVIDER", "DECKSMITH_CHAT_MODEL"} <= set(env)
    assert "DECKSMITH_MODEL" not in env


# ------------------------------------------------------------ port and HTTPS

def test_the_port_setting_moves_only_the_host_side():
    """The healthcheck and the HTTPS proxy both name 8811 inside the network,
    so a port that moved the container side would break them."""
    web = COMPOSE["services"]["web"]
    assert web["ports"] == ["${DECKSMITH_BIND:-127.0.0.1}:${DECKSMITH_PORT:-8811}:8811"]
    assert web["command"][-1] == "8811"
    assert ":8811/healthz" in web["healthcheck"]["test"][-1]
    assert COMPOSE["services"]["https"]["command"][-1] == "web:8811"


def test_https_is_off_until_asked_for():
    """Compose interpolates every service, active or not, so DECKSMITH_DOMAIN
    needs a default or nobody without a domain could start the app."""
    https = COMPOSE["services"]["https"]
    assert https["profiles"] == ["https"]
    assert "${DECKSMITH_DOMAIN:-localhost}" in https["command"]


# --------------------------------------------------------------- scanner assets

def test_seed_script_names_every_asset_the_engine_requires():
    """`scripts/seed-scan-assets.sh` is the ONLY way a clean deploy gets the
    scanner's browser assets -- they are not in the image and `ingest` does not
    fetch them. If the script and `scanner.ASSETS` drift, a deployment follows
    the README, gets `scan: false`, and the feature looks like it was never
    built."""
    from decksmith import scanner
    src = (ROOT / "scripts" / "seed-scan-assets.sh").read_text()
    for name in scanner.ASSETS:
        # The cores are fetched from a `for` loop over their variant names, so
        # match the distinguishing part rather than the whole filename.
        stem = name.replace("tesseract-core-", "").replace(".wasm.js", "") \
                   .replace(".wasm", "")
        assert stem in src, f"{name} is required but seed-scan-assets.sh never fetches it"


def test_a_clean_deploy_is_told_to_seed_them():
    """The README's quick start is `./setup.sh` since 2026-12-16, which runs the
    seed script; the by-hand route in install.md still has to name it."""
    assert "./setup.sh" in (ROOT / "README.md").read_text()
    for path in ("setup.sh", "docs/install.md"):
        assert "./scripts/seed-scan-assets.sh" in (ROOT / path).read_text(), path
