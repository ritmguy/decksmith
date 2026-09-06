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


def test_uid_1000_has_a_home_for_the_doppler_config():
    """Compose runs as `1000:1000`. With no passwd entry for that uid Docker
    leaves HOME unset and the Doppler CLI has nowhere to keep its config."""
    assert "useradd --uid 1000" in DOCKERFILE
    for service in SERVICES:
        assert COMPOSE["services"][service].get("user") == "1000:1000"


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


def test_readme_tells_a_clean_deploy_to_seed_them():
    txt = (ROOT / "README.md").read_text()
    assert "seed-scan-assets.sh" in txt
