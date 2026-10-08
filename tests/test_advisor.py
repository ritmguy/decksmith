"""The advisor: grounded context, the provider seam, and the ask contract.

No test here touches the network. The provider is the seam, so a fake
provider IS the test double -- which is the point of having the seam.
"""
import json

import pytest

from decksmith import advisor, db  # noqa: E402

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


def _deck():
    return db.connect().execute("SELECT id FROM deck ORDER BY id").fetchone()[0]


class FakeProvider:
    def __init__(self):
        self.system = None
        self.messages = None

    def stream(self, system, messages, max_tokens):
        self.system, self.messages = system, messages
        yield "grounded "
        yield "answer"


def test_context_carries_what_the_engine_measured():
    conn, did = db.connect(), _deck()
    ctx = advisor.deck_context(conn, did)
    name = conn.execute("SELECT name FROM deck WHERE id=?", (did,)).fetchone()[0]
    a_card = conn.execute(
        """SELECT c.name FROM deck_card dc JOIN card c USING(oracle_id)
           WHERE dc.deck_id=? LIMIT 1""", (did,)).fetchone()[0]
    assert name in ctx and a_card in ctx
    # Was `"STATS (deck vs precon baseline)"` -- a literal, and it pinned the
    # bug rather than the behaviour: it passed while a Modern deck's context
    # claimed a precon baseline for numbers taken from 13,275 tournament
    # decks. Assert that the line NAMES its population instead.
    assert "STATS (deck vs " in ctx and "precon baseline" not in ctx
    assert "MANA CURVE" in ctx and "AUDIT FINDINGS" in ctx


def test_ask_grounds_caches_and_orders_the_conversation():
    conn, did = db.connect(), _deck()
    fake = FakeProvider()
    out = "".join(advisor.ask(conn, did, "what should I cut?",
                              history=[{"role": "user", "content": "hi"},
                                       {"role": "assistant", "content": "hello"},
                                       {"role": "bogus", "content": "dropped"}],
                              provider=fake))
    assert out == "grounded answer"
    # preamble + this deck + the corpus around it, all behind cache
    # breakpoints. The third block is the one the ask path went without: the
    # build path has had its corpus anchors since it shipped, and an advisor
    # holding one deck and no card outside it can only point at the search box.
    assert len(fake.system) == 3
    assert all(b["cache_control"] == {"type": "ephemeral"} for b in fake.system)
    assert "AUDIT FINDINGS" in fake.system[1]["text"]
    assert "CANDIDATES THE CORPUS KNOWS" in fake.system[2]["text"]
    # history validated, question last
    assert [m["role"] for m in fake.messages] == ["user", "assistant", "user"]
    assert fake.messages[-1]["content"] == "what should I cut?"


def test_findings_reach_the_model_with_their_cards_not_just_their_claim():
    """The engine names cards; the context used to delete them.

    A `card_list` finding carries names, prices and an owned mark, and
    `deck_context` passed `claim` and `note` alone -- so the advisor was
    handed "swap in with 5 lands for $0.00" with the five lands removed and
    could not answer the question the finding had already answered.
    """
    from decksmith import findings as F
    conn = db.connect()
    did = next((d for (d,) in conn.execute("SELECT id FROM deck ORDER BY id")
                if any((f.get("payload") or {}).get("cards")
                       for f in F.for_run(conn, d))), None)
    if did is None:
        pytest.skip("no deck in this corpus has a card_list finding")
    named = {c["name"]
             for f in F.for_run(conn, did)
             for c in ((f.get("payload") or {}).get("cards") or [])}
    ctx = advisor.deck_context(conn, did)
    assert named and all(n in ctx for n in named), (
        "a finding named cards the grounding document does not contain")


def test_payload_text_renders_every_kind_findings_can_emit():
    """Four kinds, and the serializer must not silently drop one -- a new
    finding kind that renders as nothing is the same bug in a new coat."""
    assert advisor._payload_text("card_list", {"cards": [
        {"name": "Sacred Foundry", "price": 10.07, "owned": True,
         "tag": "W", "detail": "cut Slagstorm"}]}) == [
        "    Sacred Foundry $10.07 *owned* (W) — cut Slagstorm"]
    assert advisor._payload_text("table", {
        "columns": ["castable", "card"], "rows": [["59%", "Sheltered by Ghosts"]]}) == [
        "    castable · card", "    59% · Sheltered by Ghosts"]
    assert advisor._payload_text("bands", {"rows": [
        {"label": "ramp", "value": 0, "low": 3, "high": 5, "status": "low"}]}) == [
        "    ramp 0 — band 3-5 (low)"]
    assert advisor._payload_text("prose", {"bullets": ["one", "two"]}) == [
        "    one", "    two"]


def test_corpus_context_offers_cards_that_are_not_in_the_deck():
    """The ask path's missing half: the build path has had corpus anchors
    since it shipped, and without them the advisor holds one deck and no card
    outside it in a 38,000-card corpus."""
    from decksmith import edit as E
    conn, did = db.connect(), _deck()
    ctx = advisor.corpus_context(conn, did)
    assert "CANDIDATES THE CORPUS KNOWS" in ctx
    have = {c["name"] for c in E.cards(conn, did)}
    named = {ln.split(" *owned*")[0].split(" $")[0].strip()
             for block in ctx.split("\n") if ": " in block
             for ln in block.split(": ", 1)[1].split("; ")}
    assert named - have, "every candidate is already in the deck"


def test_a_card_named_in_the_question_is_looked_up_not_recalled():
    """Asked "strike it rich?", the advisor answered "it's not Standard-legal
    (Kaldheim is long rotated)" -- correct, and taken from the model's weights
    while the engine's `legality` table sat one query away. That is the house
    rule inverted, and a rotating format is where a recalled legality is worth
    least."""
    conn, did = db.connect(), _deck()
    name, fmt = conn.execute(
        """SELECT c.name, d.format FROM deck_card dc JOIN card c USING(oracle_id)
           JOIN deck d ON d.id = dc.deck_id
           WHERE dc.deck_id=? AND length(c.name) > 12 LIMIT 1""", (did,)).fetchone()
    got = advisor.mentioned_cards(conn, f"is {name} worth keeping?", deck_id=did)
    assert name in got and "already in this deck" in got
    assert fmt in got            # legality is answered FOR THIS DECK's format
    # and it rides last, uncached, so it cannot evict the three blocks above
    fake = FakeProvider()
    list(advisor.ask(conn, did, f"is {name} worth keeping?", provider=fake))
    assert name in fake.system[-1]["text"]
    assert "cache_control" not in fake.system[-1]


def test_an_ordinary_question_names_no_cards():
    """The corpus holds cards called Fire, Sear, Negate and Plains. Matching a
    one-word name on sight would put rules text under half the questions ever
    asked, so a solo word has to be long enough not to be English."""
    conn, did = db.connect(), _deck()
    for q in ("what should I cut?", "is my curve too high?",
              "how do I fix the mana?"):
        assert advisor.mentioned_cards(conn, q, deck_id=did) == "", q


def test_a_jumpstart_divider_can_never_claim_a_card_name():
    """`front_card` joined `_NOT_PLAYABLE` the way `token` did, and for the
    same reason: 291 Jumpstart theme dividers are type_line `Card`, 21 of
    their names collide with a real card, and 22 tournament decks had 65
    maindeck slots resolved to one -- every last of them the Marvel sorcery
    `Pym Particles` shadowed by its own divider."""
    from decksmith import metagame as M, scanner as SC
    conn = db.connect()
    assert "front_card" in M._NOT_PLAYABLE
    assert conn.execute(
        """SELECT COUNT(*) FROM meta_deck_card m JOIN card c USING(oracle_id)
           WHERE c.layout='front_card'""").fetchone()[0] == 0
    # and the scan vocabulary cannot return one either
    assert not [k for k in SC.vocabulary(conn).keys
                if conn.execute("SELECT layout FROM card WHERE oracle_id=?",
                                (k[2],)).fetchone()[0] == "front_card"]


def test_a_chain_reports_every_failure_not_just_the_last():
    """A real Anthropic failure came back as "groq produced no content" --
    the chain named the FALLBACK and threw away the primary's reason, which is
    the one worth reading. It cost a debugging session."""
    class Boom:
        name = "anthropic"

        def stream(self, system, messages, max_tokens):
            raise RuntimeError("overloaded_error")
            yield  # pragma: no cover -- generator

    class Empty:
        name = "groq"

        def stream(self, system, messages, max_tokens):
            return iter(())

    fb = advisor.FallbackProvider([Boom(), Empty()])
    with pytest.raises(RuntimeError) as e:
        list(fb.stream([], [], 100))
    assert "anthropic: overloaded_error" in str(e.value)
    assert "groq: produced no content" in str(e.value)


def test_a_draft_cut_off_by_the_token_budget_says_so():
    """`max_tokens` is a thinking PLUS output budget, and on a build the
    thinking is most of it -- measured, 4,338 of 5,174 tokens. A brief that
    thinks past the cap yields a message with a `thinking` block and NO text,
    which the chain reads as an empty provider. The cause has to be named
    where it happens or it never reaches anyone."""
    conn = db.connect()
    good, _, cmdr = _fixture_deck(conn)

    class Cut:
        def stream_events(self, system, messages, max_tokens):
            yield {"type": "thinking", "text": "..."}
            yield {"type": "truncated", "text": ""}

        def stream(self, system, messages, max_tokens):   # pragma: no cover
            yield ""

    with pytest.raises(RuntimeError, match="ran out of room"):
        list(advisor.build_deck(conn, {"commander": cmdr, "format": "commander"},
                                provider=Cut()))
    # ...and nothing was written on the way out.
    assert not conn.execute("SELECT 1 FROM deck WHERE name='New deck'").fetchone()


def test_ask_refuses_an_empty_question():
    with pytest.raises(ValueError):
        advisor.ask(db.connect(), _deck(), "   ", provider=FakeProvider())


# ------------------------------------------------------------------- build

def _decklist_of(conn, deck_id: int) -> str:
    """A real deck, rendered back into the paste dialect.

    The scripted "draft" is an EXISTING deck rather than a hand-written list:
    it is guaranteed to resolve, to sit inside its commander's identity and to
    be exactly 100 cards, so when the verifier complains the complaint is
    about the code and not about a typo in the fixture.
    """
    rows = conn.execute(
        """SELECT c.name, dc.quantity, dc.zone FROM deck_card dc
           JOIN card c USING(oracle_id) WHERE dc.deck_id=? ORDER BY dc.zone, c.name""",
        (deck_id,)).fetchall()
    cmd = [r for r in rows if r["zone"] == "commander"]
    main = [r for r in rows if r["zone"] == "main"]
    out = []
    if cmd:
        out += ["Commander"] + [f"{r['quantity']} {r['name']}" for r in cmd]
    out += ["Deck"] + [f"{r['quantity']} {r['name']}" for r in main]
    return "\n".join(out)


class ScriptedProvider:
    """Returns each scripted draft in turn; records what it was asked."""

    def __init__(self, *drafts):
        self.drafts = list(drafts)
        self.calls: list[tuple] = []

    def stream(self, system, messages, max_tokens):
        self.calls.append((system, messages))
        yield self.drafts[min(len(self.calls) - 1, len(self.drafts) - 1)]


def _cleanup(conn, deck_id):
    conn.execute("DELETE FROM finding WHERE deck_id=?", (deck_id,))
    conn.execute("DELETE FROM deck_card WHERE deck_id=?", (deck_id,))
    conn.execute("DELETE FROM deck WHERE id=?", (deck_id,))
    conn.commit()


def _fixture_deck(conn) -> tuple[str, int, str]:
    """(decklist text, card count, commander name) for a real, LEGAL deck.

    It has to be a 100-card one: the whole point of the clean-draft test is
    that a valid list is not revised, and the verifier is right to complain
    about the 95-card deck that also lives in this database.
    """
    row = conn.execute(
        """SELECT dc.deck_id FROM deck_card dc
           WHERE EXISTS(SELECT 1 FROM deck_card x WHERE x.deck_id=dc.deck_id
                        AND x.zone='commander')
           GROUP BY dc.deck_id HAVING SUM(dc.quantity) = 100
           ORDER BY dc.deck_id LIMIT 1""").fetchone()
    if not row:
        import pytest as _p
        _p.skip("no 100-card commander deck in the fixture database")
    did = row[0]
    n = conn.execute("SELECT SUM(quantity) FROM deck_card WHERE deck_id=?",
                     (did,)).fetchone()[0]
    cmdr = conn.execute(
        """SELECT c.name FROM deck_card dc JOIN card c USING(oracle_id)
           WHERE dc.deck_id=? AND dc.zone='commander'""", (did,)).fetchone()[0]
    return _decklist_of(conn, did), n, cmdr


def _stages(events):
    """Just the stage transitions.

    The stream interleaves `{"delta": ...}` events now — the model's list
    arriving token by token, so the page can show the wait instead of naming a
    stage and going quiet for minutes. These tests are about the SEQUENCE of
    stages, which is unchanged.
    """
    return [e["stage"] for e in events if "stage" in e]


def test_build_lands_a_verified_deck_audited_and_marked_llm():
    conn = db.connect()
    good, count, cmdr = _fixture_deck(conn)
    fake = ScriptedProvider(good)
    events = list(advisor.build_deck(
        conn, {"commander": cmdr, "format": "commander"}, provider=fake))

    stages = _stages(events)
    assert stages == ["drafting", "verifying", "landing", "done"], stages
    assert "".join(e["delta"] for e in events if "delta" in e) == good, (
        "the draft must reach the page as it arrives, not only as a finished list")
    done = events[-1]
    deck_id = done["deck_id"]
    try:
        assert done["cards"] == count and not done["unresolved"]
        row = conn.execute("SELECT source, name FROM deck WHERE id=?",
                           (deck_id,)).fetchone()
        assert row["source"] == "llm"
        # This draft carries no `About` block, so the fallback names it after
        # the commander, the way the paste import does -- possibly numbered,
        # because the fixture deck it was copied from may hold that name.
        assert row["name"].startswith(done["commander"].split(",")[0])
        # the audit ran on landing -- the findings ARE the quality report
        assert conn.execute("SELECT COUNT(*) FROM finding WHERE deck_id=?",
                            (deck_id,)).fetchone()[0] > 0
        # one call: a clean draft is not revised
        assert len(fake.calls) == 1
    finally:
        _cleanup(conn, deck_id)


def test_the_model_names_the_deck_and_the_brief_does_not():
    """A brief is a request; a name is what the deck turned out to be.

    Typing "jeskai control - spicy" produced a deck called "Jeskai control -
    spicy", because `theme[:60]` was the whole naming rule for a constructed
    build. The model is now asked for a name, and it travels in the `About`
    block the importer already skips.
    """
    conn = db.connect()
    good, _, cmdr = _fixture_deck(conn)
    named = "About\nName Grave Business\n" + good
    events = list(advisor.build_deck(
        conn, {"theme": "graveyard value - spicy", "commander": cmdr,
               "format": "commander"},
        provider=ScriptedProvider(named)))
    deck_id = events[-1]["deck_id"]
    try:
        assert events[-1]["name"] == "Grave Business"
        assert conn.execute("SELECT name FROM deck WHERE id=?",
                            (deck_id,)).fetchone()[0] == "Grave Business"
    finally:
        _cleanup(conn, deck_id)


def test_two_builds_of_one_commander_do_not_land_on_the_same_name():
    """The paste import guarded against this; the build path did not, and a
    real user's file holds decks 193 and 195 BOTH called Aurelia -- same
    commander, same art, same count, indistinguishable in the grid."""
    conn = db.connect()
    good, _, cmdr = _fixture_deck(conn)
    named = "About\nName Twice Over\n" + good
    first = list(advisor.build_deck(conn, {"commander": cmdr, "format": "commander"},
                                    provider=ScriptedProvider(named)))[-1]
    second = list(advisor.build_deck(conn, {"commander": cmdr, "format": "commander"},
                                     provider=ScriptedProvider(named)))[-1]
    try:
        assert first["name"] == "Twice Over"
        assert second["name"] == "Twice Over (2)"
    finally:
        _cleanup(conn, first["deck_id"])
        _cleanup(conn, second["deck_id"])


def test_the_build_prompt_asks_for_a_name():
    """The instruction and the reader are one change: if the preamble stops
    asking, `parse_deck_name` finds nothing and the brief silently becomes the
    title again."""
    conn = db.connect()
    good, _, cmdr = _fixture_deck(conn)
    fake = ScriptedProvider(good)
    events = list(advisor.build_deck(
        conn, {"commander": cmdr, "format": "commander"}, provider=fake))
    try:
        system = "".join(b["text"] for b in fake.calls[0][0])
        assert "About" in system and "Name <the deck's name>" in system
    finally:
        _cleanup(conn, events[-1]["deck_id"])


def test_build_revises_once_when_the_engine_finds_problems():
    conn = db.connect()
    good, count, cmdr = _fixture_deck(conn)
    # A card that does not exist, in place of three that do.
    lines = good.splitlines()
    bad = "\n".join(lines[:-3] + ["1 Sword of Feast and Nonsense"])
    fake = ScriptedProvider(bad, good)
    events = list(advisor.build_deck(
        conn, {"commander": cmdr, "format": "commander"}, provider=fake))

    stages = _stages(events)
    assert stages == ["drafting", "verifying", "revising", "landing", "done"]
    # BOTH calls stream. Going quiet again on "revising" would be the same dead
    # air the first call had, and it is a second full-length generation.
    assert "".join(e["delta"] for e in events if "delta" in e) == bad + good
    problems = next(e for e in events if e.get("stage") == "revising")["problems"]
    assert any("Sword of Feast and Nonsense" in p for p in problems)
    deck_id = events[-1]["deck_id"]
    try:
        # exactly one revision, and the problems were handed back to the model
        assert len(fake.calls) == 2
        followup = fake.calls[1][1]
        assert [m["role"] for m in followup] == ["user", "assistant", "user"]
        assert "Sword of Feast and Nonsense" in followup[-1]["content"]
        # the second draft landed clean
        assert events[-1]["cards"] == count and not events[-1]["unresolved"]
    finally:
        _cleanup(conn, deck_id)


def test_build_writes_nothing_until_landing():
    """A build that never reaches the landing stage leaves no deck behind."""
    conn = db.connect()
    before = conn.execute("SELECT COUNT(*) FROM deck").fetchone()[0]
    gen = advisor.build_deck(conn, {"commander": "Killian, Decisive Mentor"},
                             provider=ScriptedProvider("1 Nothing Real"))
    # The stage, not the whole dict: each yield also carries `ms` now, and
    # pinning the exact shape made a timing field look like a regression.
    assert next(gen)["stage"] == "drafting"
    # then the draft streams, and only after it does verification begin
    ev = next(gen)
    while "delta" in ev:
        ev = next(gen)
    assert ev["stage"] == "verifying"
    assert conn.execute("SELECT COUNT(*) FROM deck").fetchone()[0] == before
    gen.close()
    assert conn.execute("SELECT COUNT(*) FROM deck").fetchone()[0] == before


def test_build_refuses_an_empty_brief_and_an_unknown_format():
    conn = db.connect()
    for spec in ({}, {"commander": "  "},
                 {"commander": "Killian, Decisive Mentor", "format": "pinochle"}):
        with pytest.raises(ValueError):
            next(advisor.build_deck(conn, spec, provider=ScriptedProvider("x")))


def test_shortlists_reserve_slots_for_cards_you_do_not_own():
    """A deep collection must not crowd out everything new.

    This is a regression test for a MEASURED defect: sorting owned to the top
    under a 15-card cap returned `protection` as 15 owned and zero new, so a
    build was shown nothing it did not already have.
    """
    conn = db.connect()
    text = advisor._shortlists(conn, "RW", "commander", 200, prefer_owned=True)
    lines = [l for l in text.splitlines() if ":" in l and not l.startswith("\n")]
    roles = {l.split(":", 1)[0]: l.split(": ", 1)[1].split("; ")
             for l in lines if l.split(":", 1)[0] in
             __import__("decksmith.role_budget", fromlist=["TARGETS"]).TARGETS}
    assert roles, text
    for role, items in roles.items():
        owned = [i for i in items if "*owned*" in i]
        assert len(owned) <= advisor.OWNED_SLOTS, f"{role} crowded: {len(owned)} owned"
        # and the slate is still full -- a shallow pool backfills from the other
        assert len(items) == advisor.SHORTLIST_PER_ROLE, f"{role} short: {items}"


def test_verify_reads_the_format_table_not_a_hardcoded_shape():
    """Commander and the 60-card formats are checked by different rules, and
    both come from formats.py rather than from a branch in the verifier."""
    conn = db.connect()
    names = [r[0] for r in conn.execute(
        """SELECT c.name FROM card c JOIN legality l USING(oracle_id)
           WHERE l.format='modern' AND l.status='legal'
             AND c.type_line NOT LIKE '%Land%' AND c.name NOT LIKE '%//%'
           ORDER BY c.name LIMIT 15""")]
    four_ofs = "\n".join(["Deck"] + [f"4 {n}" for n in names])   # 60 cards

    modern = advisor.verify_draft(conn, {"format": "modern"}, four_ofs)
    assert modern["size"] == 60
    # legal playsets at the right size: the sideboard is the only complaint
    assert not any("copy limit" in p for p in modern["problems"])
    assert not any("requires" in p for p in modern["problems"]), modern["problems"]
    assert any("sideboard" in p.lower() for p in modern["problems"])

    # The same 60 cards are three different problems under Commander's rules.
    cmdr = advisor.verify_draft(conn, {"format": "commander"}, four_ofs)
    assert any("singleton" in p.lower() for p in cmdr["problems"]), cmdr["problems"]
    assert any("requires exactly 100" in p for p in cmdr["problems"])
    assert any("No commander" in p for p in cmdr["problems"])


def test_baselines_are_measured_per_format():
    """Commander and constructed are different games and get different
    yardsticks. Applying the 190-precon medians to a 60-card deck reported 22
    lands as '24 short of baseline 46' at error severity."""
    from decksmith import audit as A
    conn = db.connect()
    cmdr = A.baselines(conn, "commander")
    assert cmdr["n"] >= 100 and "precon" in cmdr["label"]
    assert cmdr["sources"] > 40                      # ~46 for 100-card singleton

    modern = A.baselines(conn, "modern")
    if modern["n"]:                                  # only when a field is ingested
        assert "tournament" in modern["label"]
        assert modern["sources"] < 30, modern        # ~23 for a 60-card deck
        assert modern["lands"] < cmdr["lands"]

    # A format with no ingested field must say so rather than compare to zero.
    empty = A.baselines(conn, "vintage")
    assert empty["n"] == 0 and empty["sources"] == 0


def test_verify_catches_a_card_outside_the_commanders_identity():
    conn = db.connect()
    text = ("Commander\n1 Killian, Decisive Mentor\n"    # WB
            "Deck\n1 Llanowar Elves\n1 Sol Ring\n")      # G, and colourless
    out = advisor.verify_draft(conn, {"format": "commander"}, text)
    off = [p for p in out["problems"] if "colour identity" in p]
    assert off and "Llanowar Elves" in off[0] and "Sol Ring" not in off[0]


def test_availability_follows_the_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("DECKSMITH_PROVIDERS", raising=False)
    monkeypatch.delenv("DECKSMITH_PROVIDER", raising=False)
    assert advisor.available() is False
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert advisor.available() is True


# --------------------------------------------------------------- providers

def _clear_providers(monkeypatch):
    for name, (key, _) in advisor.OPENAI_COMPAT.items():
        monkeypatch.delenv(key, raising=False)
        monkeypatch.delenv(f"DECKSMITH_MODEL_{name.upper()}", raising=False)
    for var in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_BASE_URL",
                "DECKSMITH_PROVIDERS", "DECKSMITH_PROVIDER", "DECKSMITH_CHAT_MODEL"):
        monkeypatch.delenv(var, raising=False)


def test_the_chain_defaults_to_anthropic_and_reads_the_environment(monkeypatch):
    _clear_providers(monkeypatch)
    assert advisor.chain() == ["anthropic"]
    monkeypatch.setenv("DECKSMITH_PROVIDER", "groq")
    assert advisor.chain() == ["groq"]
    # a chain wins over the singular, is lower-cased, and de-duplicates
    monkeypatch.setenv("DECKSMITH_PROVIDERS", "Anthropic, openrouter ,anthropic")
    assert advisor.chain() == ["anthropic", "openrouter"]


def test_availability_and_the_factory_follow_the_whole_chain(monkeypatch):
    _clear_providers(monkeypatch)
    monkeypatch.setenv("DECKSMITH_PROVIDERS", "anthropic,groq")
    assert advisor.available() is False          # neither key present

    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    assert advisor.available() is True           # the second one is enough
    with pytest.raises(ValueError):              # ... but it needs a model named
        advisor.default_provider()

    monkeypatch.setenv("DECKSMITH_MODEL_GROQ", "llama-3.3-70b")
    only = advisor.default_provider()            # anthropic unconfigured: skipped
    assert isinstance(only, advisor.OpenAICompatProvider) and only.name == "groq"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    both = advisor.default_provider()
    assert isinstance(both, advisor.FallbackProvider)
    assert [type(p).__name__ for p in both.providers] == \
        ["AnthropicProvider", "OpenAICompatProvider"]


def test_openai_translation_flattens_system_and_drops_cache_control(monkeypatch):
    """The two things the dialect cannot carry, asserted rather than assumed."""
    _clear_providers(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    monkeypatch.setenv("DECKSMITH_MODEL_OPENAI", "gpt-4o")
    p = advisor.OpenAICompatProvider("openai")
    body = p.payload(
        [{"type": "text", "text": "PREAMBLE", "cache_control": {"type": "ephemeral"}},
         {"type": "text", "text": "DECK CONTEXT", "cache_control": {"type": "ephemeral"}}],
        [{"role": "user", "content": "hi"}], 512)

    assert body["model"] == "gpt-4o" and body["stream"] is True
    assert body["messages"][0] == {"role": "system",
                                   "content": "PREAMBLE\n\nDECK CONTEXT"}
    assert body["messages"][1] == {"role": "user", "content": "hi"}
    assert "cache_control" not in json.dumps(body)


def test_a_local_endpoint_needs_no_key(monkeypatch):
    _clear_providers(monkeypatch)
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("DECKSMITH_MODEL_OPENAI", "qwen3")
    assert advisor.configured("openai") is True
    assert advisor.OpenAICompatProvider("openai").base == "http://localhost:11434/v1"


class Boom:
    """Fails before the first token, or after it, on demand."""

    def __init__(self, after: int = 0):
        self.after = after

    def stream(self, system, messages, max_tokens):
        for i in range(self.after):
            yield f"chunk{i} "
        raise RuntimeError("provider died")


def test_fallback_advances_before_the_first_token():
    fb = advisor.FallbackProvider([Boom(), Boom(), FakeProvider()])
    assert "".join(fb.stream([], [], 10)) == "grounded answer"


def test_fallback_refuses_to_splice_two_answers_together():
    """Once text has reached the reader, a silent restart would join two
    different answers mid-sentence. The error propagates instead."""
    fb = advisor.FallbackProvider([Boom(after=2), FakeProvider()])
    out, err = [], None
    try:
        for chunk in fb.stream([], [], 10):
            out.append(chunk)
    except RuntimeError as e:
        err = e
    assert err is not None and out == ["chunk0 ", "chunk1 "]


def test_fallback_raises_the_last_error_when_every_provider_fails():
    fb = advisor.FallbackProvider([Boom(), Boom()])
    with pytest.raises(RuntimeError):
        list(fb.stream([], [], 10))


# ---------------------------------------------- the chain, proven against groq

class SilentProvider:
    """Completes cleanly having yielded nothing.

    Not a contrived double: verified live on groq's `openai/gpt-oss-120b`,
    a reasoning model whose SSE deltas carry `reasoning` before any `content`.
    Cap max_tokens tightly enough and the reasoning consumes the budget, so the
    stream is well-formed, terminates normally, and contains no answer.
    """
    name = "silent"

    def stream(self, system, messages, max_tokens=0):
        return iter(())


class BoomProvider:
    name = "boom"

    def __init__(self, after: int = 0):
        self.after = after          # tokens to emit before failing

    def stream(self, system, messages, max_tokens=0):
        for i in range(self.after):
            yield f"tok{i} "
        raise RuntimeError("boom")


class OKProvider:
    name = "ok"

    def stream(self, system, messages, max_tokens=0):
        yield "the answer"


def test_a_silent_provider_does_not_count_as_an_answer():
    """The bug: `return` fired after a provider yielded nothing, so the chain
    handed back silence -- no error, no fallback. A fallback chain that does
    not fall through is the one thing it must never be."""
    p = advisor.FallbackProvider([SilentProvider(), OKProvider()])
    assert "".join(p.stream([], [])) == "the answer"


def test_a_failure_before_the_first_token_falls_through():
    p = advisor.FallbackProvider([BoomProvider(after=0), OKProvider()])
    assert "".join(p.stream([], [])) == "the answer"


def test_a_failure_after_the_first_token_is_raised():
    """Silently restarting mid-answer would splice two different answers
    together in front of the reader."""
    p = advisor.FallbackProvider([BoomProvider(after=2), OKProvider()])
    with pytest.raises(RuntimeError, match="boom"):
        "".join(p.stream([], []))


def test_every_provider_silent_raises_rather_than_returning_nothing():
    p = advisor.FallbackProvider([SilentProvider(), SilentProvider()])
    with pytest.raises(RuntimeError, match="no content"):
        "".join(p.stream([], []))


# ------------------------------------------- the grounding document is honest

def test_the_context_names_the_population_it_compares_against():
    """It said "precon baseline" for every format, so a Modern deck's
    grounding document asserted its numbers came from 190 Commander precons
    while they came from 13,275 tournament decks -- and the model repeated it
    to the reader. The deck page fixed this literal months earlier; the copy
    inside the LLM context survived."""
    conn = db.connect()
    from decksmith import audit as A
    for did, fmt in conn.execute("SELECT id, format FROM deck").fetchall():
        ctx = advisor.deck_context(conn, did)
        label = A.baselines(conn, fmt)["label"]
        if label:
            assert f"vs {label}" in ctx, f"deck {did} ({fmt}) mis-names its population"
        if fmt == "commander":
            assert "tournament decks" not in ctx.split("CARDS:")[0]


def test_the_context_tells_a_clean_deck_from_an_unchecked_one():
    from decksmith import audit as A, findings as F
    conn = db.connect()
    conn.execute("INSERT INTO deck (name, format) VALUES ('ctx probe', 'modern')")
    did = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    try:
        assert "has not been checked yet" in advisor.deck_context(conn, did)
        A.persist(conn, did, [])
        ctx = advisor.deck_context(conn, did)
        assert "WAS checked" in ctx and "has not been checked yet" not in ctx
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()


def test_every_build_stage_reports_how_long_it_took():
    """A build makes up to two sequential model calls, each producing an
    8k-token decklist, so "why did that take four minutes" is a fair question.
    It was unanswerable: nothing recorded a duration, so the logs had nothing
    to show even before a container restart threw them away."""
    conn = db.connect()
    gen = advisor.build_deck(conn, {"commander": "Killian, Decisive Mentor"},
                             provider=ScriptedProvider("1 Nothing Real"))
    stages = [ev for ev in (next(gen) for _ in range(6)) if "stage" in ev]
    assert stages, "no stage events at all"
    for ev in stages:
        assert isinstance(ev.get("ms"), int), ev
    gen.close()


# ---------------------------------------- reasoning, the widened seam (g2, g9)

class ThinkingProvider:
    """A provider that reasons before it writes -- the real shape.

    MEASURED on a live build: 64.6s total, first output token at 61.2s. The
    model thinks for a minute and then writes 100 cards in under two seconds,
    which is why streaming the OUTPUT alone left the page blank for 95% of the
    wait.
    """
    name = "thinker"

    def __init__(self, thoughts, text):
        self.thoughts, self.text = thoughts, text

    def stream_events(self, system, messages, max_tokens=0):
        for t in self.thoughts:
            yield {"type": "thinking", "text": t}
        for c in self.text:
            yield {"type": "text", "text": c}

    def stream(self, system, messages, max_tokens=0):
        yield from self.text


def test_events_wraps_a_provider_that_only_streams_text():
    """`stream_events` is optional. Every test double here, and any provider
    whose API has no notion of thinking, must keep working untouched."""
    got = list(advisor.events(ScriptedProvider("a b"), [], [], 16))
    assert got and all(e["type"] == "text" for e in got)
    assert "".join(e["text"] for e in got) == "a b"


def test_reasoning_never_reaches_the_decklist():
    """The build concatenates `delta` events into a decklist and parses them.
    Reasoning riding on `delta` would put prose in the deck -- which is why it
    could not simply reuse the existing event type."""
    conn = db.connect()
    good, count, cmdr = _fixture_deck(conn)
    fake = ThinkingProvider(["Let me consider ramp. ", "Aurelia wants haste."],
                            [good])
    events = list(advisor.build_deck(
        conn, {"commander": cmdr, "format": "commander"}, provider=fake))
    try:
        assert "".join(e["delta"] for e in events if "delta" in e) == good
        thought = "".join(e["thinking"] for e in events if "thinking" in e)
        assert "Let me consider ramp" in thought
        assert "Let me consider ramp" not in "".join(
            e.get("delta", "") for e in events)
        done = next(e for e in events if e.get("stage") == "done")
        assert done["cards"] == count and not done["unresolved"]
    finally:
        did = next((e["deck_id"] for e in events if e.get("stage") == "done"), None)
        if did:
            conn.execute("DELETE FROM deck WHERE id=?", (did,))
            conn.commit()


def test_a_chain_falls_through_a_provider_that_only_thought():
    """`started` tracks TEXT, not thinking. The no-splice rule exists so a
    failure after text has reached the reader cannot join two answers
    mid-sentence; a provider that reasoned for a minute and then died has shown
    the reader nothing to splice, so falling through is still correct."""
    class ThoughtThenBoom:
        name = "boom"
        def stream_events(self, system, messages, max_tokens=0):
            yield {"type": "thinking", "text": "hmm"}
            raise RuntimeError("boom")
        def stream(self, system, messages, max_tokens=0):
            raise RuntimeError("boom")

    chain = advisor.FallbackProvider([ThoughtThenBoom(), OKProvider()])
    out = list(chain.stream_events([], [], 16))
    assert "".join(e["text"] for e in out if e["type"] == "text") == "the answer"


def test_one_place_decides_a_specs_format():
    """Four call sites defaulted a build spec's format independently -- three
    writing `or "commander"` and `verify_draft` writing nothing at all, leaning
    on the tolerant `formats.get` to supply it invisibly. That last one only
    surfaced when the lookup was made strict and a test with no `format` key
    started raising. One helper now, so they cannot drift apart again."""
    assert advisor.spec_format({}) == "commander"
    assert advisor.spec_format({"format": None}) == "commander"
    assert advisor.spec_format({"format": ""}) == "commander"
    assert advisor.spec_format({"format": "MODERN"}) == "modern"
    assert advisor.spec_format({"format": "Standard"}) == "standard"


# ------------------------------------------------- sweep fixes (2026-09-15)

def _legal_modern_filler(conn, n_names: int, exclude: tuple[str, ...] = ()) -> list[str]:
    """Nonland spells legal in Modern, singly named, alphabetical."""
    marks = ",".join("?" * len(exclude)) or "''"
    return [r[0] for r in conn.execute(
        f"""SELECT c.name FROM card c JOIN legality l USING(oracle_id)
            WHERE l.format='modern' AND l.status='legal'
              AND c.type_line NOT LIKE '%Land%' AND c.name NOT LIKE '%//%'
              AND c.oracle_text NOT LIKE '%A deck can have%'
              AND c.name NOT IN ({marks})
            ORDER BY c.name LIMIT ?""", (*exclude, n_names))]


def test_verify_refuses_a_banned_card():
    """C1. The build preamble promised "format legality ... enforced" and the
    verifier never read the `legality` table: four Phlage in a Modern draft
    (banned) raised no problem at all and would have landed."""
    conn = db.connect()
    filler = _legal_modern_filler(conn, 14, exclude=("Lightning Bolt",))
    side = _legal_modern_filler(conn, 30)[-4:]
    text = "\n".join(["Deck", "4 Phlage, Titan of Fire's Fury"]
                     + [f"4 {n}" for n in filler]
                     + ["Sideboard"] + [f"4 {n}" for n in side[:3]] + [f"3 {side[3]}"])
    out = advisor.verify_draft(conn, {"format": "modern"}, text)
    assert out["size"] == 60 and out["side"] == 15, out
    bad = [p for p in out["problems"] if "not legal in Modern" in p]
    assert bad and "Phlage, Titan of Fire's Fury (banned in Modern)" in bad[0], out["problems"]
    assert [p["code"] for p in out["legality"]] == ["ILLEGAL_CARD"]


def test_verify_counts_a_playset_across_main_and_sideboard():
    """C1. Copies were summed over main + commander only, so four Lightning
    Bolt in the main and one more in the sideboard -- five in the 75 -- passed."""
    conn = db.connect()
    filler = _legal_modern_filler(conn, 14, exclude=("Lightning Bolt",))
    side = _legal_modern_filler(conn, 30)[-4:]
    text = "\n".join(["Deck", "4 Lightning Bolt"] + [f"4 {n}" for n in filler]
                     + ["Sideboard", "1 Lightning Bolt"]
                     + [f"4 {n}" for n in side[:3]] + [f"2 {side[3]}"])
    out = advisor.verify_draft(conn, {"format": "modern"}, text)
    over = [p for p in out["problems"] if "copy limit" in p]
    assert over and "Lightning Bolt (5 copies — Modern allows 4)" in over[0], out["problems"]


def test_verify_lets_a_card_that_says_any_number_through():
    """C1. `30 Relentless Rats` was flagged as over the singleton limit; the
    card's own text says a deck may hold any number. A real duplicate is
    still refused, and the sentence still says the format is singleton."""
    conn = db.connect()
    text = ("Commander\n1 Killian, Decisive Mentor\n"
            "Deck\n30 Relentless Rats\n2 Sol Ring\n")
    out = advisor.verify_draft(conn, {"format": "commander"}, text)
    over = [p for p in out["problems"] if "copy limit" in p]
    assert over, out["problems"]
    assert "Relentless Rats" not in over[0]
    assert "Sol Ring (2 copies — Commander allows 1)" in over[0]
    assert "Commander is singleton" in over[0]


def test_the_build_done_event_carries_the_audit_counts():
    """C5. `/api/import` returns `findings: {errors, warns, total}` so a new
    deck says what its landing audit found; the build ran the same audit and
    ended on a card count and a link."""
    from decksmith import findings as F
    conn = db.connect()
    good, _, cmdr = _fixture_deck(conn)
    events = list(advisor.build_deck(
        conn, {"commander": cmdr, "format": "commander"},
        provider=ScriptedProvider(good)))
    done = events[-1]
    try:
        assert done["findings"] == F.counts(conn, done["deck_id"])
        assert set(done["findings"]) == {"errors", "warns", "total"}
        json.dumps(done)                      # it rides an SSE line as-is
    finally:
        _cleanup(conn, done["deck_id"])


class _Captured(Exception):
    pass


class _CaptureBrief:
    """Records the brief and stops the build before anything is drafted."""

    def __init__(self):
        self.messages = None

    def stream(self, system, messages, max_tokens):
        self.messages = messages
        raise _Captured()
        yield  # pragma: no cover -- generator


def _brief_for(conn, spec) -> str:
    cap = _CaptureBrief()
    with pytest.raises(Exception):
        list(advisor.build_deck(conn, spec, provider=cap))
    assert cap.messages, "the provider was never called"
    return cap.messages[0]["content"]


def test_a_format_with_no_field_still_gets_a_card_list():
    """C3. Pioneer has no ingested field, but a theme made `_field_shortlists`
    return one parenthetical about a field that does not exist -- truthy, so
    `or _shortlists(...)` never fell through and the model got NO cards."""
    conn = db.connect()
    brief = _brief_for(conn, {"format": "pioneer", "theme": "mono red burn"})
    assert "CANDIDATES THE CORPUS KNOWS" in brief, brief
    assert "the field holds no archetype" not in brief


def test_a_constructed_brief_has_no_commander_or_bracket_line():
    """C3 / S11. A theme-only Modern brief said "COMMANDER: your choice --
    pick one ... and put it in the Commander section"."""
    conn = db.connect()
    brief = _brief_for(conn, {"format": "modern", "theme": "energy aggro",
                              "bracket": 3})
    assert "COMMANDER:" not in brief and "BRACKET:" not in brief, brief
    cmdr = _brief_for(conn, {"format": "commander", "theme": "tokens",
                             "bracket": 1})
    assert "COMMANDER: your choice" in cmdr
    assert "BRACKET: 1-2 on the 1-5 Commander scale" in cmdr


def test_a_brief_names_no_false_legality():
    """C2. The brief conversation has no format, and the lookup ran with
    `fmt=""`: no legality row matches the empty string, so Sol Ring came back
    "NOT LEGAL in " under a header saying these override the model's memory."""
    conn = db.connect()
    got = advisor.mentioned_cards(conn, "a deck around sol ring and lightning bolt")
    assert "Sol Ring" in got and "Lightning Bolt" in got, got
    assert "NOT LEGAL in  " not in got and "NOT LEGAL in —" not in got
    sol = next(l for l in got.splitlines() if l.startswith("- Sol Ring"))
    assert "LEGAL in commander" in sol and "NOT LEGAL in" in sol and "modern" in sol
    assert "No format is settled yet" in got
    # and the brief path is the one that passes no format
    fake = FakeProvider()
    list(advisor.brief_events(conn, [{"role": "user",
                                      "content": "build me something with sol ring"}],
                              provider=fake))
    assert "LEGAL in commander" in fake.system[-1]["text"]


def test_band_rows_carry_their_magnitude_to_the_model():
    """C7. The band meter prints "N {unit} from M · E another way, U unknown";
    the advisor's copy of the row dropped it. The remainder is never omitted,
    because units without it are a floor printed as a total."""
    rows = {"rows": [
        {"label": "ramp", "value": 13, "low": 10, "high": 14, "status": "ok",
         "magnitude": {"units": 19, "unit": "mana", "cards": 11,
                       "elsewhere": 2, "unknown": 0}},
        {"label": "anthem", "value": 2, "low": 1, "high": 3, "status": "ok",
         "magnitude": {"units": None, "unit": "stat points", "cards": 0,
                       "elsewhere": 0, "unknown": 2}},
        {"label": "mana sources", "role": None, "value": 40, "low": 46,
         "high": None, "status": "low"}]}
    assert advisor._payload_text("bands", rows) == [
        "    ramp 13 — band 10-14 (ok) · 19 mana from 11 cards (2 another way, 0 unknown)",
        "    anthem 2 — band 1-3 (ok) · nothing measurable (0 another way, 2 unknown)",
        "    mana sources 40 — at least 46 (low)"]


def test_the_context_spells_the_bracket_the_way_the_page_does():
    """S9. A clean list is detected as 1, which the page prints "1-2"; the
    grounding document printed the raw column, and the model said "1"."""
    conn = db.connect()
    row = conn.execute("""SELECT id FROM deck WHERE format='commander'
                          AND detected_bracket=1 LIMIT 1""").fetchone()
    if not row:
        pytest.skip("no bracket-1 Commander deck in the fixture database")
    ctx = advisor.deck_context(conn, row[0])
    head = ctx.splitlines()[0]
    assert "detected bracket 1-2" in head and "bracket 1," not in head


def test_a_constructed_context_has_no_salt_or_bracket():
    """S11. Salt and brackets are Commander judgements; a Modern deck's
    grounding document compared its salt to the field's anyway."""
    conn = db.connect()
    row = conn.execute("""SELECT d.id FROM deck d WHERE d.format IN
                          ('modern','standard') LIMIT 1""").fetchone()
    if not row:
        pytest.skip("no constructed deck in the fixture database")
    ctx = advisor.deck_context(conn, row[0])
    stats = next(l for l in ctx.splitlines() if l.startswith("STATS"))
    assert "salt" not in stats and "bracket" not in ctx.splitlines()[0]


def _unreleased_cards(conn, limit=25):
    """Previewed cards, by query rather than by name -- see test_legality."""
    return conn.execute(
        """SELECT c.oracle_id, c.name, MIN(p.released_at)
             FROM card c JOIN printing p ON p.oracle_id = c.oracle_id
            WHERE c.layout NOT IN ('token','double_faced_token','emblem','front_card')
              AND NOT EXISTS (SELECT 1 FROM printing q
                               WHERE q.oracle_id = c.oracle_id
                                 AND q.released_at <= date('now'))
            GROUP BY c.oracle_id ORDER BY c.name LIMIT ?""", (limit,)).fetchall()


def test_mentioned_cards_says_not_released_rather_than_not_legal():
    """The header tells the model these lines override what it remembers.

    That is what made the old rendering expensive rather than merely untidy:
    a previewed card reads `not_legal` in every format until its set is out,
    so the block asserted -- as a MEASUREMENT -- that a real card printed in
    eleven days was not legal. Measured 2026-09-21: 468 cards read that way.
    """
    conn = db.connect()
    rows = _unreleased_cards(conn)
    if not rows:
        pytest.skip("no previewed cards in the corpus right now")
    for _oid, name, when in rows:
        out = advisor.mentioned_cards(conn, f"is {name} worth playing?",
                                      fmt="standard")
        if name in out:
            break
    else:
        pytest.skip("no previewed card's name resolves through the vocabulary")

    assert f"not released until {when}" in out
    assert "NOT LEGAL" not in out          # "NOT YET LEGAL in standard" is fine
    # With no format settled, the date is said ONCE rather than as eight
    # "not legal in ..." clauses across every format the app builds.
    brief = advisor.mentioned_cards(conn, f"is {name} worth playing?")
    assert f"not released until {when}" in brief
    assert "NOT LEGAL" not in brief
