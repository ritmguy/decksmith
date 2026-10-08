"""The tool seam per provider (plans/brew.md D10), the whole-turn retry, and
D22's Commander-only brief.

No test here touches the network. The Anthropic tests drive the REAL SDK over
a mock transport serving hand-built SSE streams in the shape the Messages API
sends, so the parsing under test is the SDK's own and the request bodies are
the ones that would have gone out. The OpenAI-dialect tests replace
`httpx2.stream` with a canned response. Hand-built rather than recorded: a
recording costs a live call, and this project spends no money in tests.
"""
import json

import anthropic
import httpx2
import pytest

from decksmith import advisor, db, tools

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


# ------------------------------------------------------------ anthropic

SIG = "EqQBCkYIBxgCKkB+not+a+real+signature+but+shaped+like+one=="


def _sse(events: list[dict]) -> bytes:
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n"
                   for e in events).encode()


def _start(n_in=120):
    return {"type": "message_start", "message": {
        "id": "msg_01", "type": "message", "role": "assistant", "model": "claude-opus-5",
        "content": [], "stop_reason": None, "stop_sequence": None,
        "usage": {"input_tokens": n_in, "output_tokens": 1,
                  "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}}


def _end(reason, n_out=40):
    return [{"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None},
             "usage": {"output_tokens": n_out}},
            {"type": "message_stop"}]


def _thinking(i, signature=SIG):
    # opus-5's real shape (docs/ask-and-builder.md): an EMPTY thinking delta
    # beside a signature, because display is omitted by default.
    return [{"type": "content_block_start", "index": i,
             "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
            {"type": "content_block_delta", "index": i,
             "delta": {"type": "thinking_delta", "thinking": ""}},
            {"type": "content_block_delta", "index": i,
             "delta": {"type": "signature_delta", "signature": signature}},
            {"type": "content_block_stop", "index": i}]


def _text(i, *chunks):
    return ([{"type": "content_block_start", "index": i,
              "content_block": {"type": "text", "text": ""}}]
            + [{"type": "content_block_delta", "index": i,
                "delta": {"type": "text_delta", "text": c}} for c in chunks]
            + [{"type": "content_block_stop", "index": i}])


def _tool(i, tid, name, *fragments):
    return ([{"type": "content_block_start", "index": i,
              "content_block": {"type": "tool_use", "id": tid, "name": name, "input": {}}}]
            + [{"type": "content_block_delta", "index": i,
                "delta": {"type": "input_json_delta", "partial_json": f}} for f in fragments]
            + [{"type": "content_block_stop", "index": i}])


def anthropic_turn(*streams):
    """An AnthropicProvider whose client serves `streams` in order and
    records every request body it was sent."""
    sent: list[dict] = []

    def handler(request):
        sent.append(json.loads(request.content))
        body = streams[min(len(sent) - 1, len(streams) - 1)]
        return httpx2.Response(200, headers={"content-type": "text/event-stream"},
                               content=_sse(body))

    p = advisor.AnthropicProvider(model="claude-opus-5", effort="high")
    p._client = lambda: anthropic.Anthropic(
        api_key="test", max_retries=0,
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
    return p, sent


REACH_CALL = ([_start()] + _thinking(0) + _text(1, "Let me look ", "at where it lives.")
              + _tool(2, "toolu_01", "reach", '{"card": "The Th', 'eorist, Jace Beleren"}')
              + _end("tool_use"))
ANSWER = [_start(400)] + _text(0, "It wants **UU** on turn four.") + _end("end_turn", 30)


def test_an_anthropic_tool_call_is_assembled_from_its_json_fragments():
    p, sent = anthropic_turn(REACH_CALL)
    evs = list(p.tool_events([{"type": "text", "text": "SYS"}],
                             [{"role": "user", "text": "where does Theorist go?"}],
                             tools.anthropic_tools(), 2048))
    assert [e["type"] for e in evs] == ["text", "text", "tool_call", "stop"]
    call = next(e for e in evs if e["type"] == "tool_call")
    assert call == {"type": "tool_call", "id": "toolu_01", "name": "reach",
                    "input": {"card": "The Theorist, Jace Beleren"}}
    stop = evs[-1]
    assert stop["reason"] == "tool_use"
    # The empty opus-5 thinking delta is not passed on as an event.
    assert not any(e["type"] == "thinking" for e in evs)
    # Guardrail 7: thinking is omitted (adaptive on opus-5); effort is sent.
    body = sent[0]
    assert "thinking" not in body
    assert body["output_config"] == {"effort": "high"}
    assert body["tools"][0]["name"] == "card" and body["cache_control"]
    assert p.usage == [advisor.usage_row("anthropic", "claude-opus-5", 120, 40)]


def test_the_continuation_hands_back_the_thinking_block_with_its_signature():
    """On opus-5 a call that stops on `tool_use` must be continued with that
    assistant turn's content AS IT CAME, thinking block and signature
    included, or the API refuses it. The neutral transcript carries it as
    `raw`; this is the request that would have gone out."""
    p, sent = anthropic_turn(REACH_CALL, ANSWER)
    msgs = [{"role": "user", "text": "where does Theorist go?"}]
    first = list(p.tool_events([], msgs, tools.anthropic_tools(), 2048))
    stop = first[-1]
    call = next(e for e in first if e["type"] == "tool_call")
    msgs += [{"role": "assistant", "text": "Let me look at where it lives.",
              "tool_calls": [{k: call[k] for k in ("id", "name", "input")}],
              "raw": stop["raw"]},
             {"role": "tool", "id": "toolu_01", "name": "reach",
              "result": {"card": "The Theorist, Jace Beleren", "reliable": False}}]
    second = list(p.tool_events([], msgs, tools.anthropic_tools(), 2048))
    assert second[-1]["reason"] == "end_turn"

    went = sent[1]["messages"]
    assert [m["role"] for m in went] == ["user", "assistant", "user"]
    blocks = went[1]["content"]
    assert blocks[0] == {"type": "thinking", "thinking": "", "signature": SIG}
    assert [b["type"] for b in blocks] == ["thinking", "text", "tool_use"]
    assert blocks[2]["input"] == {"card": "The Theorist, Jace Beleren"}
    result = went[2]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "toolu_01"
    assert json.loads(result["content"])["reliable"] is False
    assert len(p.usage) == 2


def test_another_models_raw_content_is_never_handed_back():
    """A signature is only good for the model that wrote it. A raw from any
    other model or provider is rebuilt from the text and calls instead."""
    p = advisor.AnthropicProvider(model="claude-opus-5")
    msg = {"role": "assistant", "text": "checking", "tool_calls": [
        {"id": "toolu_9", "name": "field", "input": {}}],
        "raw": {"provider": "anthropic", "model": "claude-older",
                "content": [{"type": "thinking", "thinking": "", "signature": "old"}]}}
    out = p.tool_messages([{"role": "user", "text": "hi"}, msg])
    assert out[1]["content"] == [{"type": "text", "text": "checking"},
                                 {"type": "tool_use", "id": "toolu_9", "name": "field",
                                  "input": {}}]


def test_results_of_parallel_calls_answer_in_one_user_message():
    """Splitting them across messages teaches the model to stop calling tools
    in parallel; an error result is flagged as one."""
    p = advisor.AnthropicProvider(model="claude-opus-5")
    out = p.tool_messages([
        {"role": "user", "text": "go"},
        {"role": "assistant", "text": "", "tool_calls": [
            {"id": "a", "name": "field", "input": {}},
            {"id": "b", "name": "card", "input": {"name": "Nope"}}]},
        {"role": "tool", "id": "a", "name": "field", "result": {"decks": 109}},
        {"role": "tool", "id": "b", "name": "card", "result": {"error": "no card"}},
    ])
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    assert [b["tool_use_id"] for b in out[2]["content"]] == ["a", "b"]
    assert "is_error" not in out[2]["content"][0]
    assert out[2]["content"][1]["is_error"] is True
    # an assistant turn that only called tools has no empty text block
    assert [b["type"] for b in out[1]["content"]] == ["tool_use", "tool_use"]


def test_an_anthropic_call_cut_off_by_max_tokens_says_so():
    p, _ = anthropic_turn([_start()] + _text(0, "Half an ans") + _end("max_tokens"))
    evs = list(p.tool_events([], [{"role": "user", "text": "x"}],
                             tools.anthropic_tools(), 64))
    assert [e["type"] for e in evs][-2:] == ["truncated", "stop"]
    assert evs[-1]["reason"] == "max_tokens"


# --------------------------------------------------------------- openai

class _Resp:
    def __init__(self, lines, status=200):
        self.lines, self.status_code, self.text = lines, status, "boom"

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b""

    def iter_lines(self):
        yield from self.lines


def _data(obj) -> str:
    return "data: " + (obj if isinstance(obj, str) else json.dumps(obj))


def _delta(**d) -> str:
    return _data({"choices": [{"index": 0, "delta": d}]})


def openai_turn(monkeypatch, lines, status=200):
    monkeypatch.setenv("GROQ_API_KEY", "gsk-test")
    p = advisor.OpenAICompatProvider("groq", model="openai/gpt-oss-120b")
    sent: list[dict] = []

    def fake_stream(method, url, json=None, headers=None, timeout=None):
        sent.append(json)
        return _Resp(lines, status)

    monkeypatch.setattr(httpx2, "stream", fake_stream)
    return p, sent


# Two PARALLEL calls whose argument fragments interleave, keyed by index --
# the shape that makes "assemble per index, parse at the end" necessary.
PARALLEL = [
    _delta(role="assistant", reasoning="Need reach and the field. "),
    _delta(content="Looking both up."),
    _delta(tool_calls=[{"index": 0, "id": "call_a", "type": "function",
                        "function": {"name": "reach", "arguments": ""}}]),
    _delta(tool_calls=[{"index": 0, "function": {"arguments": "{\"card\": \"The Th"}}]),
    _delta(tool_calls=[{"index": 1, "id": "call_b", "type": "function",
                        "function": {"name": "archetype", "arguments": "{\"name\":"}}]),
    _delta(tool_calls=[{"index": 0, "function": {"arguments": "eorist, Jace Beleren\"}"}}]),
    _delta(tool_calls=[{"index": 1, "function": {"arguments": " \"Azorius Control\"}"}}]),
    _data({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}),
    _data({"choices": [], "usage": {"prompt_tokens": 900, "completion_tokens": 80,
                                    "prompt_tokens_details": {"cached_tokens": 600}}}),
    "data: [DONE]",
]


def test_openai_arguments_are_assembled_by_index_and_parsed_once(monkeypatch):
    p, sent = openai_turn(monkeypatch, PARALLEL)
    evs = list(p.tool_events([{"type": "text", "text": "SYS",
                               "cache_control": {"type": "ephemeral"}}],
                             [{"role": "user", "text": "go"}], tools.openai_tools(), 512))
    assert evs[0] == {"type": "thinking", "text": "Need reach and the field. "}
    assert evs[1] == {"type": "text", "text": "Looking both up."}
    calls = [e for e in evs if e["type"] == "tool_call"]
    assert calls == [
        {"type": "tool_call", "id": "call_a", "name": "reach",
         "input": {"card": "The Theorist, Jace Beleren"}},
        {"type": "tool_call", "id": "call_b", "name": "archetype",
         "input": {"name": "Azorius Control"}}]
    assert evs[-1] == {"type": "stop", "reason": "tool_use"}
    # reasoning never rides on text
    assert "Need reach" not in "".join(e["text"] for e in evs if e["type"] == "text")
    assert p.usage == [advisor.usage_row("groq", "openai/gpt-oss-120b", 300, 80, 600, 0)]
    body = sent[0]
    assert body["tools"][0]["type"] == "function"
    assert body["messages"][0] == {"role": "system", "content": "SYS"}
    assert "cache_control" not in json.dumps(body)


def test_the_neutral_transcript_in_the_openai_dialect():
    out = advisor.OpenAICompatProvider.tool_messages([
        {"role": "user", "text": "go"},
        {"role": "assistant", "text": "", "tool_calls": [
            {"id": "call_a", "name": "reach", "input": {"card": "Opt"}, "summary": "x"}],
         "raw": {"provider": "anthropic", "model": "m", "content": [{"type": "thinking"}]}},
        {"role": "tool", "id": "call_a", "name": "reach", "result": {"reliable": True}},
        {"role": "assistant", "text": "Done."},
    ])
    assert out[1] == {"role": "assistant", "content": None, "tool_calls": [
        {"id": "call_a", "type": "function",
         "function": {"name": "reach", "arguments": "{\"card\": \"Opt\"}"}}]}
    assert out[2] == {"role": "tool", "tool_call_id": "call_a",
                      "content": "{\"reliable\": true}"}
    assert out[3] == {"role": "assistant", "content": "Done."}
    assert "thinking" not in json.dumps(out)


def test_openai_arguments_that_never_parse_come_back_as_an_error(monkeypatch):
    p, _ = openai_turn(monkeypatch, [
        _delta(tool_calls=[{"index": 0, "id": "c1", "function": {
            "name": "card", "arguments": "{\"name\": \"Op"}}]),
        _data({"choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}),
        "data: [DONE]"])
    call = next(e for e in p.tool_events([], [{"role": "user", "text": "x"}], [], 64)
                if e["type"] == "tool_call")
    assert call["input"] == {} and "not valid JSON" in call["error"]


def test_calls_mean_tool_use_whatever_the_finish_reason_says(monkeypatch):
    """Several servers finish a message that made calls with `stop`."""
    p, _ = openai_turn(monkeypatch, [
        _delta(tool_calls=[{"index": 0, "id": "c1", "function": {
            "name": "field", "arguments": "{}"}}]),
        _data({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}),
        "data: [DONE]"])
    evs = list(p.tool_events([], [{"role": "user", "text": "x"}], [], 64))
    assert evs[-1] == {"type": "stop", "reason": "tool_use"}


def test_openai_length_is_reported_as_truncated(monkeypatch):
    p, _ = openai_turn(monkeypatch, [
        _delta(content="Half"),
        _data({"choices": [{"index": 0, "delta": {}, "finish_reason": "length"}]}),
        "data: [DONE]"])
    evs = list(p.tool_events([], [{"role": "user", "text": "x"}], [], 64))
    assert [e["type"] for e in evs] == ["text", "truncated", "stop"]
    assert evs[-1]["reason"] == "max_tokens"


def test_an_openai_http_error_names_the_provider(monkeypatch):
    p, _ = openai_turn(monkeypatch, [], status=429)
    with pytest.raises(RuntimeError, match="groq: 429"):
        list(p.tool_events([], [{"role": "user", "text": "x"}], [], 64))


# ------------------------------------------------- the whole-turn retry

class P:
    def __init__(self, name):
        self.name, self.usage = name, []


def _attempt(fail_after: dict):
    """An attempt that spends a usage row, shows `n` events, and then fails
    if its provider is named in `fail_after`."""
    def run(provider):
        provider.usage.append({"provider": provider.name})
        for i in range(fail_after.get(provider.name, 2)):
            yield {"delta": f"{provider.name}{i} "}
        if provider.name in fail_after:
            raise RuntimeError(f"{provider.name} died")
        return {"by": provider.name}
    return run


def _drive(gen):
    out = []
    while True:
        try:
            out.append(next(gen))
        except StopIteration as s:
            return out, s.value


def test_a_whole_turn_is_retried_on_the_next_provider_and_the_page_is_told():
    """D10. The failed attempt already showed text, so the page gets the
    retry event BEFORE the next provider's text, and can drop the partial."""
    chain = advisor.FallbackProvider([P("anthropic"), P("groq")])
    evs, res = _drive(advisor.whole_turn(chain, _attempt({"anthropic": 1})))
    assert evs == [{"delta": "anthropic0 "},
                   {"stage": "retry", "provider": "groq"},
                   {"delta": "groq0 "}, {"delta": "groq1 "}]
    assert res == {"by": "groq"}
    # both attempts spent tokens, so both are on the chain's usage
    assert [u["provider"] for u in chain.usage] == ["anthropic", "groq"]


def test_a_retry_before_anything_was_shown_is_silent():
    chain = advisor.FallbackProvider([P("anthropic"), P("groq")])
    evs, res = _drive(advisor.whole_turn(chain, _attempt({"anthropic": 0})))
    assert not any("stage" in e for e in evs) and res == {"by": "groq"}


def test_every_providers_failure_is_reported_in_order():
    chain = advisor.FallbackProvider([P("anthropic"), P("groq")])
    with pytest.raises(RuntimeError) as e:
        _drive(advisor.whole_turn(chain, _attempt({"anthropic": 1, "groq": 0})))
    assert "anthropic: anthropic died" in str(e.value)
    assert "groq: groq died" in str(e.value)


def test_a_single_provider_runs_the_turn_once():
    p = P("anthropic")
    with pytest.raises(RuntimeError, match="anthropic died"):
        _drive(advisor.whole_turn(p, _attempt({"anthropic": 1})))
    evs, res = _drive(advisor.whole_turn(P("ok"), _attempt({})))
    assert res == {"by": "ok"} and len(evs) == 2


def test_the_ask_path_keeps_its_own_rule():
    """`whole` is a separate method: Ask still refuses to splice two answers."""
    class Boom:
        name = "boom"

        def stream(self, system, messages, max_tokens):
            yield "half "
            raise RuntimeError("died")

    class OK:
        name = "ok"

        def stream(self, system, messages, max_tokens):
            yield "whole"

    with pytest.raises(RuntimeError, match="died"):
        list(advisor.FallbackProvider([Boom(), OK()]).stream([], [], 10))


# ------------------------------------------------- effort and dialects

def _only_anthropic(monkeypatch):
    for name, (key, _) in advisor.OPENAI_COMPAT.items():
        monkeypatch.delenv(key, raising=False)
    for var in ("DECKSMITH_PROVIDERS", "DECKSMITH_PROVIDER", "OPENAI_BASE_URL",
                "DECKSMITH_CHAT_EFFORT"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")


def test_a_chain_can_be_built_at_a_builds_effort(monkeypatch):
    """D12: effort is per build. Without one, Ask's default is unchanged."""
    _only_anthropic(monkeypatch)
    assert advisor.default_provider(effort="high").effort == "high"
    assert advisor.default_provider().effort == "medium"
    monkeypatch.setenv("GROQ_API_KEY", "gsk")
    monkeypatch.setenv("DECKSMITH_MODEL_GROQ", "llama")
    monkeypatch.setenv("DECKSMITH_PROVIDERS", "anthropic,groq")
    chain = advisor.default_provider(effort="low")
    assert chain.providers[0].effort == "low"


def test_the_brew_default_effort_reads_the_environment(monkeypatch):
    from decksmith import brew
    monkeypatch.delenv("DECKSMITH_BREW_EFFORT", raising=False)
    assert brew.default_effort() == brew.DEFAULT_EFFORT == "high"
    monkeypatch.setenv("DECKSMITH_BREW_EFFORT", "medium")
    assert brew.default_effort() == "medium"
    monkeypatch.setenv("DECKSMITH_BREW_EFFORT", "ludicrous")
    assert brew.default_effort() == "high"


def test_each_provider_gets_the_tool_schemas_in_its_own_dialect(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk")
    a = advisor.tool_schemas(advisor.AnthropicProvider(model="m"))
    o = advisor.tool_schemas(advisor.OpenAICompatProvider("groq", model="m"))
    assert a == tools.anthropic_tools() and o == tools.openai_tools()


# ---------------------------------------------------- D22, the brief

def test_the_brief_offers_only_commander_formats():
    """D22: every 60-card request goes to Brew. The brief still knows the
    60-card format KEYS, so its handoff spec names one Brew can open."""
    ctx = advisor.brief_context(db.connect())
    offered = ctx.split("60-CARD FORMATS")[0]
    assert "- commander:" in offered and "- brawl:" in offered
    for key in ("modern", "standard", "historic"):
        assert f"- {key}:" not in offered
        assert key in ctx.split("60-CARD FORMATS")[1]
    assert "FIELD:" not in ctx and "PLAYS in" not in ctx
    assert "Brew" in advisor.BRIEF_PREAMBLE
    assert '"format": "commander"' in advisor.BRIEF_PREAMBLE


def test_a_sixty_card_ask_still_emits_its_spec_for_the_handoff():
    """The page offers "Open in Brew" from the spec, so the brief must emit
    one with the 60-card format rather than refuse with prose alone."""
    class Handoff:
        def stream(self, system, messages, max_tokens):
            self.system = system
            yield "A Historic deck is built in Brew; here is your start.\n"
            yield ('```json\n{"name": "Theorist Control", "format": "historic", '
                   '"commander": "The Theorist, Jace Beleren", "theme": "blue control", '
                   '"budget": null, "bracket": null, "prefer_owned": false}\n```')

    fake = Handoff()
    evs = list(advisor.brief_events(
        db.connect(), [{"role": "user", "content": "build me a historic theorist deck"}],
        provider=fake))
    spec = next(e["spec"] for e in evs if e["type"] == "spec")
    assert spec["format"] == "historic" and spec["commander"].startswith("The Theorist")
    assert "Brew" in "".join(e.get("text", "") for e in evs)
    assert "Commander deck builder" in fake.system[0]["text"]
