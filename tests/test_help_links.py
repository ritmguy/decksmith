"""Every in-app help target still exists in the guide (first-look H4, 2026-09-16).

A "how to read this" link (`HelpLink at="..."`) and the deck page's per-tab
help (`DECK_TAB_SECTIONS`) name guide sections and headings by id. Those ids are
DERIVED from the words: `/guide` builds a heading's id as
`<section slug>-<kebab(heading text)>` (`webapp/src/lib/guide.ts`). Rewording
"## Bracket ceiling" in `docs/guide/05-upgrades.md` would silently turn every
link to `upgrades-bracket-ceiling` into a drawer that opens onto the wrong
section -- no error, no console line, just help that no longer helps. The app
has no JS test runner, so the check lives here and reads the TypeScript and
Svelte source as text.

The slug rules below are a PORT of `guide.ts` (`kebab`, `inline` -> `plain`,
`parseBlocks`' heading ids, `section`'s slug). **The two must stay in step:**
change one, change the other. `test_slugs_match_the_rendered_guide` pins the
port to ids read out of the built `/guide` page's DOM on 2026-09-16, including
the awkward ones (an apostrophe, a trailing arrow, a numbered heading).
"""
import re
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "guide"
SRC = ROOT / "webapp" / "src"


# ------------------------------------------------------------ the port

def kebab(s: str) -> str:
    """guide.ts `kebab`: lower, NFKD, strip combining marks, runs of anything
    else to one hyphen, trim hyphens."""
    s = unicodedata.normalize("NFKD", s.lower())
    s = re.sub("[̀-ͯ]", "", s)
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return re.sub(r"^-+|-+$", "", s)


_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")


def plain(src: str) -> str:
    """guide.ts `plain(inline(src))`: the words of a line with its link,
    bold and italic markup gone -- the same scanner, collapsed to text."""
    out, i = [], 0
    while i < len(src):
        if src[i] == "[":
            m = _LINK.match(src, i)
            if m:
                out.append(plain(m.group(1)))
                i = m.end()
                continue
        elif src.startswith("**", i):
            end = src.find("**", i + 2)
            if end > i + 2:
                out.append(plain(src[i + 2:end]))
                i = end + 2
                continue
        elif src[i] == "*" and i + 1 < len(src) and not src[i + 1].isspace():
            end = src.find("*", i + 1)
            if end > i + 1:
                out.append(plain(src[i + 1:end]))
                i = end + 1
                continue
        out.append(src[i])
        i += 1
    return "".join(out)


def _body(src: str) -> str:
    s = src.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    m = re.match(r"---\n([\s\S]*?)\n---[ \t]*(?:\n|$)", s)
    return s[m.end():] if m else s


def section_slug(path: Path) -> str:
    m = re.match(r"^(\d+)-(.+)\.md$", path.name)
    return kebab(m.group(2) if m else path.stem)


def heading_ids(slug: str, body: str) -> list[str]:
    """guide.ts `parseBlocks`, headings only -- including the `part` fallback
    and the `-2` suffix for a repeated heading."""
    ids: list[str] = []
    for raw in body.split("\n"):
        line = raw.strip()
        if not line or re.match(r"^:::\s*example\s+[\w-]+\s*$", line):
            continue
        head = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", line)
        if not head:
            continue
        words = kebab(plain(head.group(2)))
        hid = f"{slug}-{words or 'part'}"
        n = 2
        while hid in ids:
            hid = f"{slug}-{words}-{n}"
            n += 1
        ids.append(hid)
    return ids


def drawer_targets() -> set[str]:
    """What the help drawer can open at: every section but the glossary (the
    drawer never shows it), and every heading inside one."""
    out: set[str] = set()
    for path in sorted(GUIDE.glob("*.md")):
        slug = section_slug(path)
        if slug == "glossary":
            continue
        out.add(slug)
        out.update(heading_ids(slug, _body(path.read_text(encoding="utf-8"))))
    return out


# ------------------------------------------------------- the source scan

# A Svelte start tag, tolerant of quoted values and `{...}` expressions that
# contain a `>` (an arrow function in an attribute would otherwise end it).
_TAG = r"<{name}\b((?:[^>\"'{{]|\"[^\"]*\"|'[^']*'|\{{[^}}]*\}})*)>"


def _tags(name: str) -> list[tuple[Path, str]]:
    pat = re.compile(_TAG.format(name=name))
    found = []
    for path in sorted(SRC.rglob("*.svelte")):
        for m in pat.finditer(path.read_text(encoding="utf-8")):
            found.append((path, m.group(1)))
    return found


def _attr(attrs: str, name: str) -> tuple[str, str] | None:
    """('literal', value) | ('expr', source) | None for one attribute."""
    m = re.search(rf"(?<![\w-]){name}=\"([^\"]*)\"|(?<![\w-]){name}='([^']*)'", attrs)
    if m:
        return "literal", m.group(1) if m.group(1) is not None else m.group(2)
    m = re.search(rf"(?<![\w-]){name}=\{{([^}}]*)\}}|\{{\s*{name}\s*\}}", attrs)
    if m:
        return "expr", m.group(0)
    return None


def _tab_map() -> dict[str, list[str]]:
    src = (SRC / "lib" / "guide.ts").read_text(encoding="utf-8")
    m = re.search(r"export const DECK_TAB_SECTIONS[^=]*=\s*\{(.*?)\n\}", src, re.S)
    assert m, "DECK_TAB_SECTIONS is gone from lib/guide.ts -- update this test"
    return {k: re.findall(r"'([^']+)'", v)
            for k, v in re.findall(r"(\w+)\s*:\s*\[([^\]]*)\]", m.group(1))}


# ------------------------------------------------------------------ tests

def test_slugs_match_the_rendered_guide():
    # Read from the DOM of the built /guide page, 2026-09-16.
    targets = drawer_targets()
    for rendered in ("reading-a-deck-the-stat-strip",
                     "reading-a-deck-who-you-re-compared-with",   # you're
                     "upgrades-bracket-ceiling",
                     "findings-explain-this",                     # "Explain this →"
                     "editing-a-deck-what-you-can-t-change",
                     "command-zone-your-decks-against-it",
                     "sideboard-how-it-is-moving",
                     "the-corpus-roles",
                     "reading-a-deck", "the-corpus"):
        assert rendered in targets, rendered
    assert not any(t.startswith("glossary") for t in targets)


def test_port_edge_cases():
    assert kebab("Who you're compared with") == "who-you-re-compared-with"
    assert kebab("Café  crème →") == "cafe-creme"
    assert plain("**Bold** and [a link](/deck/1) and *it*") == "Bold and a link and it"
    assert heading_ids("s", "## A\n## A\n## →") == ["s-a", "s-a-2", "s-part"]
    # A numbered heading. Read from the DOM on 2026-09-16 as
    # "build-1-say-what-you-want"; the Build chapter that carried it retired
    # with the Brew merge (plans/brew-merge.md M3) and no numbered heading is
    # left in the guide, so the rule is pinned here instead.
    assert heading_ids("build", "## 1. Say what you want") == ["build-1-say-what-you-want"]


def test_every_help_link_points_at_the_guide():
    targets = drawer_targets()
    bad = []
    for path, attrs in _tags("HelpLink"):
        at = _attr(attrs, "at")
        rel = path.relative_to(ROOT)
        if at is None:
            bad.append(f"{rel}: <HelpLink> without `at`")
        elif at[0] == "expr":
            bad.append(f"{rel}: <HelpLink {at[1]}> -- `at` must be a string "
                       "literal so this test can check it")
        elif at[1] not in targets:
            bad.append(f"{rel}: <HelpLink at=\"{at[1]}\"> -- no such guide "
                       "heading or section (was a heading reworded?)")
    assert not bad, "\n".join(bad)


def test_every_drawer_opened_with_a_target_points_at_the_guide():
    targets = drawer_targets()
    bad = []
    for path, attrs in _tags("HelpDrawer"):
        rel = path.relative_to(ROOT)
        for name in ("section", "at"):
            got = _attr(attrs, name)
            if got is None:
                continue
            kind, val = got
            if kind == "literal":
                if val not in targets:
                    bad.append(f"{rel}: <HelpDrawer {name}=\"{val}\"> -- not in the guide")
            elif path.name == "HelpLink.svelte" and name == "at":
                continue  # passes its own literal-checked prop through
            elif name == "section" and "DECK_TAB_SECTIONS" in val:
                continue  # checked entry by entry below
            else:
                bad.append(f"{rel}: <HelpDrawer {val}> -- use a literal, "
                           "`DECK_TAB_SECTIONS`, or a HelpLink")
    assert not bad, "\n".join(bad)


def test_deck_tab_sections_exist_and_cover_the_tabs():
    targets = drawer_targets()
    tabs = _tab_map()
    missing = [f"{tab}: {slug}" for tab, slugs in tabs.items()
               for slug in slugs if slug not in targets]
    assert not missing, missing
    assert all(tabs.values()), "a tab maps to no section"
    deck = (SRC / "pages" / "Deck.svelte").read_text(encoding="utf-8")
    shown = set(re.findall(r"tab === '(\w+)'", deck))
    assert shown == set(tabs), (
        f"Deck.svelte's tabs {sorted(shown)} and DECK_TAB_SECTIONS "
        f"{sorted(tabs)} disagree: a tab without an entry opens help in "
        "route order again")
