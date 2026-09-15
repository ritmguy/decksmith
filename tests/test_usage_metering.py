"""Token counts leave a provider as an attribute, never as an event (D15).

The real providers are driven here against fake SDK/HTTP layers, because the
parsing is the part that can be wrong: Anthropic reports usage on the final
message, the OpenAI dialect on a trailing chunk whose `choices` is EMPTY --
exactly the shape the delta parser used to skip as a keepalive.
"""
import json
import sys
import types
from contextlib import contextmanager

from decksmith import advisor


# ---------------------------------------------------------------- anthropic

def _fake_anthropic(monkeypatch, stop_reason="end_turn"):
    usage = types.SimpleNamespace(input_tokens=1200, output_tokens=340,
                                  cache_read_input_tokens=9000,
                                  cache_creation_input_tokens=450)
    final = types.SimpleNamespace(usage=usage, stop_reason=stop_reason)

    def ev(kind, **kw):
        return types.SimpleNamespace(type="content_block_delta",
                                     delta=types.SimpleNamespace(type=kind, **kw))

    class Stream:
        text_stream = iter(["hello ", "world"])

        def __iter__(self):
            return iter([ev("thinking_delta", thinking=""),
                         ev("text_delta", text="hello "), ev("text_delta", text="world")])

        def get_final_message(self):
            return final

    class Messages:
        @contextmanager
        def stream(self, **kw):
            yield Stream()

    fake = types.ModuleType("anthropic")
    fake.Anthropic = lambda: types.SimpleNamespace(messages=Messages())
    monkeypatch.setitem(sys.modules, "anthropic", fake)


def test_anthropic_reports_usage_after_the_stream_and_never_inside_it(monkeypatch):
    _fake_anthropic(monkeypatch, stop_reason="max_tokens")
    p = advisor.AnthropicProvider(model="claude-opus-5", effort="low")
    evs = list(p.stream_events([], [], 100))
    assert {e["type"] for e in evs} == {"text", "thinking", "truncated"}
    assert "".join(e["text"] for e in evs if e["type"] == "text") == "hello world"
    assert p.usage == [{"provider": "anthropic", "model": "claude-opus-5",
                        "input_tokens": 1200, "output_tokens": 340,
                        "cache_read": 9000, "cache_write": 450}]
    assert "".join(p.stream([], [], 100)) == "hello world"
    assert len(p.usage) == 2, "one row per call, on the same instance"


# ------------------------------------------------------------ openai dialect

def _fake_httpx(monkeypatch, frames):
    class Resp:
        status_code = 200

        def iter_lines(self):
            for f in frames:
                yield f if isinstance(f, str) else "data: " + json.dumps(f)

    fake = types.ModuleType("httpx2")
    fake.Timeout = lambda *a, **k: None

    @contextmanager
    def stream(*a, **kw):
        fake.sent = kw["json"]
        yield Resp()

    fake.stream = stream
    monkeypatch.setitem(sys.modules, "httpx2", fake)
    return fake


def _compat(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "k")
    return advisor.OpenAICompatProvider("groq", model="openai/gpt-oss-120b")


def test_openai_usage_comes_from_the_empty_choices_chunk(monkeypatch):
    fake = _fake_httpx(monkeypatch, [
        {"choices": [{"delta": {"reasoning": "hmm"}}]},
        {"choices": [{"delta": {"content": "the answer"}}],
         "usage": {"prompt_tokens": 50, "completion_tokens": 1}},     # cumulative
        {"choices": [], "usage": {"prompt_tokens": 500, "completion_tokens": 80,
                                  "prompt_tokens_details": {"cached_tokens": 200}}},
        "data: [DONE]",
    ])
    p = _compat(monkeypatch)
    evs = list(p.stream_events([], [], 100))
    assert evs == [{"type": "thinking", "text": "hmm"}, {"type": "text", "text": "the answer"}]
    assert fake.sent["stream_options"] == {"include_usage": True}
    # The LAST usage wins, and cached tokens are moved out of input so the
    # column means the same thing it means for Anthropic.
    assert p.usage == [{"provider": "groq", "model": "openai/gpt-oss-120b",
                        "input_tokens": 300, "output_tokens": 80,
                        "cache_read": 200, "cache_write": 0}]


def test_a_server_that_sends_no_usage_records_nothing(monkeypatch):
    _fake_httpx(monkeypatch, [{"choices": [{"delta": {"content": "x"}}]}, "data: [DONE]"])
    p = _compat(monkeypatch)
    assert "".join(p.stream([], [], 10)) == "x"
    assert p.usage == []


# ------------------------------------------------------------------ fallback

class _Spent:
    """Finishes a call (so it spent tokens), then yields nothing or fails."""
    name = "spent"

    def __init__(self, text=""):
        self.text = text
        self.usage = []

    def stream(self, system, messages, max_tokens=0):
        self.usage.append(advisor.usage_row(self.name, "m", 10, 5))
        if self.text:
            yield self.text


def test_the_chain_reports_every_call_it_paid_for():
    silent, ok = _Spent(), _Spent("the answer")
    ok.name = "ok"
    fb = advisor.FallbackProvider([silent, ok])
    assert "".join(fb.stream([], [], 10)) == "the answer"
    assert [r["provider"] for r in fb.usage] == ["spent", "ok"]
    fb2 = advisor.FallbackProvider([_Spent(), _Spent("again")])
    assert [e["type"] for e in fb2.stream_events([], [], 10)] == ["text"]
    assert len(fb2.usage) == 2


def test_a_provider_with_no_usage_attribute_still_works_in_a_chain():
    class Bare:
        def stream(self, system, messages, max_tokens=0):
            yield "fine"

    fb = advisor.FallbackProvider([Bare()])
    assert "".join(fb.stream([], [], 10)) == "fine" and fb.usage == []
