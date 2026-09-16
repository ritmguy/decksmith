"""What a PLAYER calls each role (first-look D4, 2026-09-16).

The role keys are the annotation contract (`roles.ROLES`) and never change:
they are stored in 85k `card_predicate` rows and named in every prompt. What
changed is what a person reads. `nice()` used to print the key with its
underscores swapped for spaces, so the pod read `removal spot`, `removal mass`
and `neutralise` -- engine word order and an engine word -- on every deck page,
Command Zone band and Sideboard list.

The names live in `role_names.json`, not here, because the SPA needs them too
and must have them WITHOUT a request: the guide renders role names to someone
not signed in yet, and every `/api/` route sits behind the session gate. The
webapp reads the same file at build time (`webapp/src/lib/roles.ts`), the way
it reads `docs/guide/`. One file, two readers; `tests/test_role_names.py`
holds it to exactly the taxonomy's keys.
"""
import json
from pathlib import Path

NAMES: dict[str, str] = json.loads(
    (Path(__file__).with_name("role_names.json")).read_text(encoding="utf-8"))


def display(role: str) -> str:
    """The player's name for `role`; an unknown key reads as itself, spaced,
    so a role added to the taxonomy before the map shows up legibly rather
    than as a blank."""
    return NAMES.get(role) or str(role).replace("_", " ")
