"""Price markets (plans/regional-settings.md R1): each member reads every
price in one market, TCGplayer dollars or Cardmarket euros, and nothing but
`decksmith/prices.py` decides which column or which sign that is.

Members here live in their own empty directory, so no copied real member
takes part and nobody's stored choice is changed.
"""
import re
from pathlib import Path

import pytest

from decksmith import audit as A, auth, brew, db, prices

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

ROOT = Path(__file__).resolve().parent.parent
EUR, USD = prices.MARKETS["eur"], prices.MARKETS["usd"]


@pytest.fixture
def pod(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "USERS_DIR", tmp_path)
    monkeypatch.delenv(prices.ENV, raising=False)
    auth._FAILS.clear()
    yield tmp_path
    auth._FAILS.clear()


def _member(name: str):
    db.create_user(name)
    return db.connect(name, corpus_readonly=True)


def _priced_card(conn) -> tuple[str, float, float]:
    """A card whose cheapest dollar and cheapest euro differ, so a read in
    the wrong column cannot pass by coincidence."""
    row = conn.execute(
        """SELECT oracle_id, MIN(NULLIF(price_usd, 0)) u, MIN(NULLIF(price_eur, 0)) e
             FROM corpus.printing WHERE oracle_id IN
                  (SELECT oracle_id FROM corpus.card WHERE name = 'Sol Ring')
            GROUP BY oracle_id""").fetchone()
    assert row and row[1] and row[2] and row[1] != row[2], "the corpus lost Sol Ring's prices"
    return row[0], row[1], row[2]


# -------------------------------------------------------------- the module

@pytest.mark.parametrize("value,want", [
    (None, "usd"), ("", "usd"), ("usd", "usd"), ("eur", "eur"), (" EUR ", "eur"),
    ("gbp", "usd"), ("euro", "usd"),
])
def test_the_server_default_fails_safe_to_dollars(monkeypatch, value, want):
    """Like DECKSMITH_SIGNUP: a typo must not take every price away."""
    if value is None:
        monkeypatch.delenv(prices.ENV, raising=False)
    else:
        monkeypatch.setenv(prices.ENV, value)
    assert prices.default().key == want


def test_a_member_reads_the_market_they_chose_and_nobody_else_does(pod):
    sam, ana = _member("sam"), _member("ana")
    assert prices.market(sam) is USD and prices.of_member("sam") is USD
    assert prices.choose(sam, "eur") is EUR
    assert prices.market(sam) is EUR and prices.of_member("sam") is EUR
    assert prices.market(ana) is USD, "a choice lives in the member's own file"


def test_a_member_who_never_chose_follows_the_server_default(pod, monkeypatch):
    sam = _member("sam")
    monkeypatch.setenv(prices.ENV, "eur")
    assert prices.market(sam) is EUR
    prices.choose(sam, "usd")
    assert prices.market(sam) is USD, "a choice outranks the default"


def test_an_unknown_market_is_refused_and_nothing_is_stored(pod):
    sam = _member("sam")
    with pytest.raises(ValueError):
        prices.choose(sam, "gbp")
    assert sam.execute("SELECT 1 FROM user_meta WHERE key=?", (prices.KEY,)).fetchone() is None


def test_a_connection_with_no_member_reads_the_default(monkeypatch):
    conn = db.connect_corpus()
    monkeypatch.delenv(prices.ENV, raising=False)
    assert prices.market(conn) is USD
    monkeypatch.setenv(prices.ENV, "eur")
    assert prices.market(conn) is EUR
    assert prices.of_member("nobody-by-this-name") is EUR


def test_money_and_a_stored_market():
    assert USD.money(1.35) == "$1.35" and EUR.money(1250, 0) == "€1,250"
    assert prices.carried({"spend": 3.0}) is USD, "evidence from before 2026-12-10 is dollars"
    assert prices.carried({"market": "eur"}) is EUR and prices.carried(None) is USD


# ----------------------------------------------------------- the reads

def test_every_price_read_follows_the_member(pod):
    sam = _member("sam")
    oid, usd, eur = _priced_card(sam)
    rows = [{"oracle_id": oid, "zone": "main", "quantity": 2}]
    assert brew.bill(sam, rows) == round(2 * usd, 2)
    assert sam.execute(f"SELECT {prices.cheapest_sql(USD, '?')}", (oid,)).fetchone()[0] == usd
    prices.choose(sam, "eur")
    assert brew.bill(sam, rows) == round(2 * eur, 2)
    assert brew._unit_prices(sam, [oid]) == {oid: eur}


@pytest.mark.parametrize("text", ["Meren for the pod about €100", "Meren for the pod, 100€",
                                  "Meren for the pod, 100 euros", "Meren for the pod about $100"])
def test_brew_reads_a_budget_typed_in_either_sign(pod, text):
    """A figure is in the member's market whichever sign it was typed with:
    the page only ever shows them one money."""
    assert brew.read_intent(_member("sam"), text)["budget"] == 100


def test_brew_tells_the_model_whose_prices_it_is_reading(pod):
    sam = _member("sam")
    prices.choose(sam, "eur")
    assert brew.openers(sam, 1)[0].endswith("€50")
    assert EUR.describe() == "Cardmarket's, in euros (EUR)"


# ------------------------------------------- one owner, on the source

def _code_lines(path: Path):
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if not line.lstrip().startswith("#"):
            yield n, line


def test_only_prices_py_and_the_ingest_name_a_price_column():
    """D3. `mechanics._OBTAINABLE` is the one reader left on `price_usd`, on
    purpose: it asks whether a card exists in paper at all (D4)."""
    named = {p.name for p in [*(ROOT / "decksmith").glob("*.py"), ROOT / "web" / "app.py"]
             for _, line in _code_lines(p) if "price_usd" in line or "price_eur" in line}
    assert named == {"prices.py", "scryfall.py", "mechanics.py"}
    obtainable = [line for _, line in _code_lines(ROOT / "decksmith" / "mechanics.py")
                  if "price_usd" in line]
    assert len(obtainable) == 1 and "IS NOT NULL" in obtainable[0]


def test_neither_the_engine_nor_the_page_writes_its_own_dollar_sign():
    """D7. An f-string's `${x}` and a template's `$${x}` or `>${x}` were how
    every price got its `$`, in 21 engine lines and 6 page sites. A literal
    "$100" in page code is caught too: Brew's start box said "about $100" to
    a euro member, and the first version of this test let it through.
    Comments may still say `$`: they are about the code, not shown."""
    # auth.py's `$` is scrypt's field separator ("scrypt$16384$8$1$..."), not money.
    engine = [f"{p.name}:{n}" for p in [*(ROOT / "decksmith").glob("*.py"), ROOT / "web" / "app.py"]
              if p.name != "auth.py"
              for n, line in _code_lines(p) if re.search(r'f"[^"]*\$\{|f\'[^\']*\$\{', line)]
    assert engine == []
    page = [f"{p.name}:{n}" for p in (ROOT / "webapp" / "src").rglob("*")
            if p.suffix in (".svelte", ".ts")
            for n, line in _page_code(p)
            if re.search(r"\$\$\{|>\$\{|>\$<|startsWith\('\$'\)|\$\d", line)
            and ".replace(" not in line]          # "$1" there is a regex group
    assert page == []


def _page_code(path: Path):
    """Lines of a .svelte or .ts file outside its comments: `//` lines and
    whole `/* */` and `<!-- -->` blocks, which say `$` about the code."""
    inside = None
    for n, line in enumerate(path.read_text().splitlines(), 1):
        s = line.strip()
        if inside:
            if inside in s:
                inside = None
            continue
        for start, end in (("/*", "*/"), ("<!--", "-->")):
            if s.startswith(start):
                if end not in s[len(start):]:
                    inside = end
                break
        else:
            if not s.startswith("//"):
                yield n, line


# ---------------------------------------------------------------- the API

def _client(name):
    from fastapi.testclient import TestClient
    from web.app import app
    c = TestClient(app)
    c.cookies.set("ws_session", auth.issue(name, auth.epoch(db.connect(name))))
    return c


def _priced_decklist() -> str:
    """A real Commander deck whose stored findings carry money, as a list,
    from the member conftest copied in. Read at import, before `pod` points
    `USERS_DIR` at an empty directory. A made-up 7-card list was offered
    neither a land plan nor a combo, and so tested nothing."""
    conn = db.connect(db.resolve_user(), corpus_readonly=True)
    row = conn.execute(
        """SELECT f.deck_id FROM finding f JOIN deck d ON d.id = f.deck_id
            WHERE f.code = 'COMBO_ONE_AWAY' AND d.format = 'commander'
            ORDER BY f.deck_id LIMIT 1""").fetchone()
    assert row, "the copied member has no Commander deck one card from a combo"
    zones = {"commander": [], "main": []}
    for zone, qty, name in conn.execute(
            """SELECT dc.zone, dc.quantity, c.name FROM deck_card dc JOIN card c USING(oracle_id)
                WHERE dc.deck_id = ? AND dc.zone IN ('commander', 'main')""", row):
        zones[zone].append(f"{qty} {name}")
    conn.close()
    return "Commander\n" + "\n".join(zones["commander"]) + "\nDeck\n" + "\n".join(zones["main"])


DECK = _priced_decklist()


def test_choosing_euros_rechecks_the_decks_and_every_answer_says_so(pod):
    db.create_user("eu")
    b = _client("eu")
    assert b.get("/api/meta").json()["money"]["symbol"] == "$"
    deck = b.post("/api/import", json={"name": "Meren", "format": "commander",
                                       "decklist": DECK}).json()["deck_id"]
    conn = db.connect("eu", corpus_readonly=True)
    priced = conn.execute(
        f"SELECT COUNT(*) FROM finding WHERE deck_id=? AND code IN "
        f"({','.join('?' * len(A.PRICED))})", (deck, *A.PRICED)).fetchone()[0]
    assert priced, "the copied deck lost its priced findings on import"
    assert A.stale_decks(conn) == []

    r = b.post("/api/account/market", json={"market": "eur"})
    assert r.status_code == 200
    got = r.json()
    assert got["money"] == EUR.payload() and got["rechecked"] == 1 and got["left"] == 0
    assert b.get("/api/meta").json()["money"]["symbol"] == "€"

    conn = db.connect("eu", corpus_readonly=True)
    for (claim, ev) in conn.execute(
            f"SELECT claim, evidence FROM finding WHERE deck_id=? AND code IN "
            f"({','.join('?' * len(A.PRICED))}) AND run_id=(SELECT run_id FROM deck_run "
            f"WHERE deck_id=? ORDER BY created_at DESC LIMIT 1)", (deck, *A.PRICED, deck)):
        assert "€" in claim and "$" not in claim and '"market": "eur"' in ev
    assert A.stale_decks(conn) == []

    assert b.post("/api/account/market", json={"market": "gbp"}).status_code == 400
    assert b.get("/api/meta").json()["money"]["market"] == "eur", "a refusal changes nothing"


def test_a_dollar_member_s_stored_findings_do_not_go_stale(pod):
    """`audit` leaves `market` off dollar evidence, so the rule that catches
    a switch never fires for the members who never switch."""
    db.create_user("us")
    b = _client("us")
    b.post("/api/import", json={"name": "Meren", "format": "commander", "decklist": DECK})
    conn = db.connect("us", corpus_readonly=True)
    assert A.stale_decks(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM finding WHERE evidence LIKE '%\"market\"%'"
                        ).fetchone()[0] == 0
