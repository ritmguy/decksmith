"""The advisor: grounded context, the provider seam, and the ask contract.

No test here touches the network. The provider is the seam, so a fake
provider IS the test double -- which is the point of having the seam.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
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
    assert "STATS (deck vs precon baseline)" in ctx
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
    # preamble + deck context, both behind cache breakpoints
    assert len(fake.system) == 2
    assert all(b["cache_control"] == {"type": "ephemeral"} for b in fake.system)
    assert "AUDIT FINDINGS" in fake.system[1]["text"]
    # history validated, question last
    assert [m["role"] for m in fake.messages] == ["user", "assistant", "user"]
    assert fake.messages[-1]["content"] == "what should I cut?"


def test_ask_refuses_an_empty_question():
    with pytest.raises(ValueError):
        advisor.ask(db.connect(), _deck(), "   ", provider=FakeProvider())


def test_availability_follows_the_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert advisor.available() is False
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert advisor.available() is True
