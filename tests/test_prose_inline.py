"""`Prose.svelte`'s emphasis rules, read out of the component (2026-10-16).

Brew 218 wrote `**Bowmasters triggers on *your* extra draws — so stop cracking
Clues**`. The old pattern, `\\*\\*[^*]+\\*\\*`, could not span the inner stars,
so the page printed `*Bowmasters triggers on* your *extra draws…*` with a
stray star at each end (plans/deck-panel.md, bugs found on the way).

The app has no JS test runner (the `test_help_links.py` precedent), so this
reads the `INLINE` regex literal from the component and ports `inline()`'s
six lines. JS and Python agree on everything the pattern uses: groups,
classes, lazy `+?`, and `split` keeping the captured delimiter.
"""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "webapp" / "src" / "components" / "Prose.svelte"


def _inline_re() -> re.Pattern:
    m = re.search(r"^\s*const INLINE = /(.+)/g\s*$", SRC.read_text(), re.M)
    assert m, "INLINE not found in Prose.svelte"
    return re.compile(m.group(1))


INLINE = _inline_re()


def tokens(s: str):
    """`inline()`, recursing the way the `run` snippet re-reads bold and italic."""
    out = []
    for part in filter(None, INLINE.split(s)):
        if part.startswith("**") and part.endswith("**"):
            out.append(("b", tokens(part[2:-2])))
        elif part.startswith("`") and part.endswith("`"):
            out.append(("code", part[1:-1]))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append(("i", tokens(part[1:-1])))
        else:
            out.append(("text", part))
    return out


def plain(toks) -> str:
    """The words a reader sees, markup gone."""
    return "".join(plain(v) if isinstance(v, list) else v for _, v in toks)


def test_italic_inside_bold_renders_as_nesting():
    s = "**Bowmasters triggers on *your* extra draws — so stop cracking Clues**"
    assert tokens(s) == [("b", [("text", "Bowmasters triggers on "),
                                ("i", [("text", "your")]),
                                ("text", " extra draws — so stop cracking Clues")])]
    assert "*" not in plain(tokens(s))


def test_bold_inside_italic_renders_as_nesting():
    assert tokens("*a **b** c*") == [("i", [("text", "a "), ("b", [("text", "b")]),
                                             ("text", " c")])]


def test_the_cases_that_already_worked_are_unchanged():
    assert tokens("**a** and **b**") == [("b", [("text", "a")]), ("text", " and "),
                                         ("b", [("text", "b")])]
    assert tokens("*Pym Particles*") == [("i", [("text", "Pym Particles")])]
    assert tokens("`**not bold**`") == [("code", "**not bold**")]
    # Underscore italics stay unsupported on purpose: finding codes.
    assert tokens("ANTI_SYNERGY_SHROUD") == [("text", "ANTI_SYNERGY_SHROUD")]
    assert tokens("cast {U}{U} on turn four") == [("text", "cast {U}{U} on turn four")]
