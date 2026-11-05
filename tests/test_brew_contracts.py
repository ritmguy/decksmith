"""The contracts Brew's parallel build rests on (plans/brew.md, Phase 0).

P1-P7 were written by different hands at the same time against these, so a
contract that drifts is a seam that silently stops meeting. These tests pin the
parts that are data rather than behaviour: the Historic format row, the tool
registry's shape, and the provider renderings of it.
"""
import sqlite3

import pytest

from decksmith import db, formats, tools


def test_historic_is_a_sixty_card_field_format():
    """D2/D7: Historic is built like Modern; only its card pool and its field
    source differ, and neither is this table's business."""
    h = formats.get("historic")
    m = formats.get("modern")
    assert (h.deck_size, h.exact_size, h.max_copies, h.sideboard,
            h.has_commander, h.singleton, h.population) == \
           (m.deck_size, m.exact_size, m.max_copies, m.sideboard,
            m.has_commander, m.singleton, m.population)
    assert h.name == "Historic"


def test_every_tool_schema_is_well_formed():
    """Every `required` names a real property, and every READ tool has a body
    to dispatch to while every WRITE tool has none (brew.py applies those)."""
    assert tools.TOOLS, "registry is empty"
    for name, t in tools.TOOLS.items():
        assert t.name == name
        assert t.params["type"] == "object"
        assert set(t.params["required"]) <= set(t.params["properties"]), name
        assert (t.fn is None) == t.writes, name
    writes = {n for n, t in tools.TOOLS.items() if t.writes}
    # add_to_field: plans/brew-import.md D47 -- a pasted list filed in the
    # member's own field, applied at the end of the turn like every write.
    # propose_field_edit: UI revamp U6 (2026-11-05) -- a rename, merge or
    # forget of that field, PROPOSED as a typed turn result and applied only
    # when the member presses its button.
    assert writes == {"propose", "thesis", "risk", "checkpoint", "start_from",
                      "add_to_field", "propose_field_edit"}


def test_read_tool_signatures_match_their_schemas():
    """`call()` checks arguments against the schema and then calls the body
    with them, so a schema property the function does not accept would reach
    the model as a crash rather than an answer."""
    import inspect
    for t in tools.TOOLS.values():
        if t.writes:
            continue
        params = list(inspect.signature(t.fn).parameters)
        assert params[0] == "ctx", t.name
        assert set(t.params["properties"]) == set(params[1:]), t.name


def test_both_provider_renderings_carry_every_tool():
    a = tools.anthropic_tools()
    o = tools.openai_tools()
    assert [x["name"] for x in a] == list(tools.TOOLS)
    assert [x["function"]["name"] for x in o] == list(tools.TOOLS)
    assert all(x["input_schema"]["type"] == "object" for x in a)
    assert all(x["type"] == "function" for x in o)


@pytest.mark.parametrize("name,args,expect", [
    ("no_such_tool", {}, "no tool called"),
    ("propose", {"add": []}, "applied by the build"),
    ("card", {}, "missing ['name']"),
    ("card", {"name": "x", "colour": "U"}, "unknown ['colour']"),
])
def test_call_answers_the_model_rather_than_raising(name, args, expect):
    ctx = tools.Ctx(conn=sqlite3.connect(":memory:"), deck_id=1, fmt="historic")
    out = tools.call(ctx, name, args)
    assert expect in out["error"]


def test_a_tool_error_is_handed_back_to_the_model(monkeypatch):
    def boom(ctx, name):
        raise tools.ToolError(f"no card called {name!r}")
    monkeypatch.setitem(tools.TOOLS, "card", tools.Tool(
        "card", "", tools.TOOLS["card"].params, fn=boom))
    ctx = tools.Ctx(conn=sqlite3.connect(":memory:"), deck_id=1, fmt="historic")
    assert tools.call(ctx, "card", {"name": "Jace"}) == {
        "error": "no card called 'Jace'"}


def test_brew_tables_exist_on_a_new_member_database(tmp_path):
    conn = sqlite3.connect(tmp_path / "u.sqlite")
    conn.executescript((db.ROOT / "sql" / "user_schema.sql").read_text())
    db._migrate_user(conn)
    names = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"brew", "brew_turn", "brew_batch", "deck_card_note",
            "brew_risk", "deck_version"} <= names


def test_the_page_and_the_engine_agree_on_the_wishboard_cap():
    """plans/brew-import.md D53: the page asks before a Bo3 -> Bo1 switch only
    past the wishboard, and colours the bar past it; the engine refuses past
    it. One number, written in two languages."""
    import re
    from pathlib import Path
    from decksmith import brew
    ts = (Path(__file__).resolve().parent.parent / "webapp" / "src" / "lib" / "brew.ts").read_text()
    m = re.search(r"export const WISHBOARD = (\d+)", ts)
    assert m and int(m.group(1)) == brew.WISHBOARD
