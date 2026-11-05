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


# ------------------------------------------------- B1: first mention only
#
# UI revamp B1 (Chris, 2026-11-04): in a Brew answer only the FIRST mention of
# each card is a link; later ones are plain words. Brew 218's three turns drew
# 52 links (measured on the page), so a dense turn read as a list of links --
# 33 once each card links once per answer. The rule is `cut()` in the
# component: one `seen` set per answer, filled in reading order, emphasis and
# bullets included. Ported here as the walk it is.

def links(text: str, names: list[str]) -> list[str]:
    """The card names `Prose` draws as buttons for `text`, in order."""
    pat = re.compile("(?<![\\w])(" + "|".join(re.escape(n) for n in
                     sorted(names, key=len, reverse=True)) + ")(?![\\w])")
    seen, out = set(), []

    def walk(toks):
        for kind, v in toks:
            if kind in ("b", "i"):
                walk(v)
            elif kind == "text":
                for m in pat.finditer(v):
                    if m.group(1) not in seen:
                        seen.add(m.group(1))
                        out.append(m.group(1))
    for line in text.split("\n"):
        walk(tokens(re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line)))
    return out


def test_only_the_first_mention_of_a_card_is_a_link():
    src = SRC.read_text()
    assert re.search(r"const seen = new Set<string>\(\)\s*\n\s*return blocks\.map", src), \
        "one `seen` set per answer, filled in reading order"
    assert "!seen.has(pc.ref.oracle_id)" in src
    text = ("**Kappa Cannoneer** is the finisher. Ward 4 makes *Kappa Cannoneer* hard "
            "to answer.\n- Emry recurs Ornithopter.\n- Kappa Cannoneer again, and "
            "Ornithopter again.")
    assert links(text, ["Kappa Cannoneer", "Ornithopter", "Emry"]) == \
        ["Kappa Cannoneer", "Emry", "Ornithopter"]
    # Code spans never link, so they never use up a card's one link either.
    assert links("`Ornithopter` then Ornithopter", ["Ornithopter"]) == ["Ornithopter"]
