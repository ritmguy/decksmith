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


def test_ask_refuses_an_empty_question():
    with pytest.raises(ValueError):
        advisor.ask(db.connect(), _deck(), "   ", provider=FakeProvider())


# --------------------------------------------------------------- shortlists
# Build's tests (build_deck, verify_draft, the brief) went with Build in
# brew-merge Stage B, 2026-11-05; the list is in plans/brew-merge/lanes/B-code.md.

class ScriptedProvider:
    """Returns each scripted text in turn; records what it was asked."""

    def __init__(self, *drafts):
        self.drafts = list(drafts)
        self.calls: list[tuple] = []

    def stream(self, system, messages, max_tokens):
        self.calls.append((system, messages))
        yield self.drafts[min(len(self.calls) - 1, len(self.drafts) - 1)]


def test_shortlists_reserve_slots_for_cards_you_do_not_own():
    """A deep collection must not crowd out everything new.

    This is a regression test for a MEASURED defect: sorting owned to the top
    under a 15-card cap returned `protection` as 15 owned and zero new, so a
    build was shown nothing it did not already have. The rule moved with the
    function to `shortlist` (brew-merge E2), and Ask and Build the rest read it.
    """
    from decksmith import shortlist as SL
    conn = db.connect()
    text = SL.shortlists(conn, "RW", "commander", 200, prefer_owned=True)
    lines = [l for l in text.splitlines() if ":" in l and not l.startswith("\n")]
    roles = {l.split(":", 1)[0]: l.split(": ", 1)[1].split("; ")
             for l in lines if l.split(":", 1)[0] in
             __import__("decksmith.role_budget", fromlist=["TARGETS"]).TARGETS}
    assert roles, text
    for role, items in roles.items():
        owned = [i for i in items if "*owned*" in i]
        assert len(owned) <= SL.OWNED_SLOTS, f"{role} crowded: {len(owned)} owned"
        # and the slate is still full -- a shallow pool backfills from the other
        assert len(items) == SL.SHORTLIST_PER_ROLE, f"{role} short: {items}"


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
                "DECKSMITH_PROVIDERS", "DECKSMITH_PROVIDER", "DECKSMITH_CHAT_MODEL",
                "DECKSMITH_MODEL_ANTHROPIC", "DECKSMITH_MODEL"):
        monkeypatch.delenv(var, raising=False)


def test_each_provider_reads_its_own_model_and_no_one_elses(monkeypatch):
    """`DECKSMITH_CHAT_MODEL` holds Claude's name, and every other provider used
    to borrow it: a forgotten Fireworks model was sent as `claude-opus-5` and
    failed at Fireworks instead of here (found 2026-12-16)."""
    _clear_providers(monkeypatch)
    monkeypatch.setenv("DECKSMITH_CHAT_MODEL", "claude-old-name")
    with pytest.raises(ValueError, match="set DECKSMITH_MODEL_FIREWORKS"):
        advisor.OpenAICompatProvider("fireworks")
    monkeypatch.setenv("DECKSMITH_MODEL_FIREWORKS", "kimi")
    assert advisor.OpenAICompatProvider("fireworks").model == "kimi"
    assert advisor.AnthropicProvider().model == "claude-old-name"
    monkeypatch.setenv("DECKSMITH_MODEL_ANTHROPIC", "claude-new-name")
    assert advisor.AnthropicProvider().model == "claude-new-name"
    assert advisor.AnthropicProvider(model="asked-for").model == "asked-for"


def test_the_annotation_model_does_not_move_chat(monkeypatch):
    _clear_providers(monkeypatch)
    monkeypatch.setenv("DECKSMITH_MODEL", "a-cheap-model-for-one-card-run")
    assert advisor.AnthropicProvider().model == "claude-opus-5"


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


# ---------------------------------------- reasoning, the widened seam (g2, g9)

def test_events_wraps_a_provider_that_only_streams_text():
    """`stream_events` is optional. Every test double here, and any provider
    whose API has no notion of thinking, must keep working untouched."""
    got = list(advisor.events(ScriptedProvider("a b"), [], [], 16))
    assert got and all(e["type"] == "text" for e in got)
    assert "".join(e["text"] for e in got) == "a b"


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


# ------------------------------------------------- sweep fixes (2026-09-15)

def test_a_lookup_with_no_format_names_no_false_legality():
    """C2. Build's brief conversation had no format, and the lookup ran with
    `fmt=""`: no legality row matches the empty string, so Sol Ring came back
    "NOT LEGAL in " under a header saying these override the model's memory.
    The brief retired with Build (Stage B); `mentioned_cards` keeps its
    no-format reading, so this keeps the lookup half."""
    conn = db.connect()
    got = advisor.mentioned_cards(conn, "a deck around sol ring and lightning bolt")
    assert "Sol Ring" in got and "Lightning Bolt" in got, got
    assert "NOT LEGAL in  " not in got and "NOT LEGAL in —" not in got
    sol = next(l for l in got.splitlines() if l.startswith("- Sol Ring"))
    assert "LEGAL in commander" in sol and "NOT LEGAL in" in sol and "modern" in sol
    assert "No format is settled yet" in got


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


def test_the_cached_prompts_carry_no_population_count():
    """The preamble said "190 WotC precons" and the Commander shape rule "190
    real preconstructed decks" while the corpus held 198 (2026-11-20); every
    precon refresh moves the number, and these are the CACHED halves, so a
    live count would break the cache too. Counts belong on the measured
    lines (STATS, MEASURED NOW), which read the population they name."""
    import re
    from decksmith import brew
    count = re.compile(r"\b\d[\d,.]*k?\s+(?:\w+\s+){0,2}"
                       r"(?:precons?|preconstructed|decks|tournament|lists)\b", re.I)
    texts = {"PREAMBLE": advisor.PREAMBLE,
             "brew 60-card": brew.BREW_PREAMBLE,
             "brew commander": brew.BREW_PREAMBLE_COMMANDER,
             "shape commander": advisor._shape_rules("commander", decklist=False),
             "shape modern": advisor._shape_rules("modern", decklist=False)}
    for name, text in texts.items():
        hit = count.search(" ".join(text.split()))
        assert not hit, f"{name}: {hit.group(0)!r}"
