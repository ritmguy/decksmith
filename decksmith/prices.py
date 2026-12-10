"""Which market a price is read from, and for whom.

Scryfall carries three markets on every printing, and `printing` has stored
all three since the first ingest: `price_usd` (TCGplayer), `price_eur`
(Cardmarket) and `price_tix` (MTGO). Until 2026-12-10 every price the engine
showed was TCGplayer dollars, read at 13 sites in 9 modules that each named
`price_usd` themselves. The repo going public made that a pod-in-Europe
problem (plans/regional-settings.md), and Chris chose a market PER MEMBER.

Measured 2026-12-10 on the live corpus, of the 15,151 cards in real decks
(tournament, precon and member), 99.4% have a USD price and 99.4% a EUR one,
so euros are as measurable as dollars. MTGO tix reach 87.4% of all playable
cards and are left out until someone asks (D1): `MARKETS` is where they go.

No conversion. A euro figure here is what Cardmarket sells the card for, not
a dollar price times an exchange rate: a converted number would be a guess at
a market nobody measured, and the engine does not print guesses.

The one rule this module does NOT own is paper existence:
`mechanics._OBTAINABLE` asks "does any printing have a USD price", which means
"can this be bought in paper at all", not "what does it cost you". It stays on
USD whatever market a member reads (D4).
"""
from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass


@dataclass(frozen=True)
class Market:
    key: str        # what a member's `user_meta.price_market` holds
    col: str        # the `printing` column
    symbol: str
    code: str       # ISO 4217, for the model: "prices are in EUR"
    name: str       # what a player calls the currency
    source: str     # whose prices they are

    def money(self, v: float | None, places: int = 2) -> str:
        """`$1.35`, `€1,250`: the symbol first, as both markets print it."""
        if v is None:
            return "no price"
        return f"{self.symbol}{v:,.{places}f}"

    def describe(self) -> str:
        """For a prompt: "Cardmarket's, in euros (EUR)"."""
        return f"{self.source}'s, in {self.name} ({self.code})"

    def payload(self) -> dict:
        """What the API's base payload carries, so the page never writes `$`."""
        return {"market": self.key, "symbol": self.symbol, "code": self.code,
                "name": self.name, "source": self.source}


MARKETS: dict[str, Market] = {
    "usd": Market("usd", "price_usd", "$", "USD", "US dollars", "TCGplayer"),
    "eur": Market("eur", "price_eur", "€", "EUR", "euros", "Cardmarket"),
}
USD = MARKETS["usd"]
KEY = "price_market"
ENV = "DECKSMITH_PRICE_MARKET"


def get(key: str | None) -> Market | None:
    return MARKETS.get((key or "").strip().lower())


def default() -> Market:
    """The server's default, for members who never chose and for work that
    belongs to no member. An unknown value reads as dollars, failing safe the
    way `DECKSMITH_SIGNUP` does: a typo must not take every price away."""
    return get(os.environ.get(ENV)) or USD


def market(conn: sqlite3.Connection) -> Market:
    """The market of whoever `main` is. A connection with no member on it --
    `connect_corpus` for ingest, `connect_shared`'s empty user -- has no
    choice to read, so it gets the default."""
    try:
        row = conn.execute("SELECT value FROM main.user_meta WHERE key=?",
                           (KEY,)).fetchone()
    except sqlite3.OperationalError:            # no user_meta: not a member
        row = None
    return (get(row[0]) if row else None) or default()


def of_member(name: str) -> Market:
    """A member's market from their file alone -- no corpus, no migration --
    the way `auth` reads a session check: every API answer carries it
    (`web/app.py` `_base`), and `db.connect` would ATTACH the 600MB corpus to
    read one row. A name with no file gets the default."""
    from . import db
    try:
        path = db.user_path(name)
    except SystemExit:
        return default()
    if not path.exists():
        return default()
    conn = sqlite3.connect(path)
    try:
        return market(conn)
    finally:
        conn.close()


def choose(conn: sqlite3.Connection, key: str) -> Market:
    """Record a member's market. Raises ValueError on one this module does not
    know, rather than storing a value `market()` would silently ignore."""
    m = get(key)
    if m is None:
        raise ValueError(f"unknown price market {key!r}: "
                         f"one of {', '.join(MARKETS)}")
    conn.execute("INSERT OR REPLACE INTO main.user_meta (key, value) VALUES (?, ?)",
                 (KEY, m.key))
    conn.commit()
    return m


def cheapest_sql(m: Market, oid: str, table: str = "corpus.printing",
                 alias: str = "pr") -> str:
    """The cheapest printing's price in market `m`, as a scalar subquery on
    `oid` (an SQL expression). `> 0` is the one filter: the code said `> 0` at
    some sites and `IS NOT NULL` at others, and on 2026-12-10 no printing held
    a price of exactly 0 in either market, so they were the same rule spelled
    twice. `m.col` comes from `MARKETS`, never from a request."""
    return (f"(SELECT MIN({alias}.{m.col}) FROM {table} {alias}"
            f" WHERE {alias}.oracle_id = {oid} AND {alias}.{m.col} > 0)")


def carried(d: dict | None) -> Market:
    """The market a dict says it was priced in: a finding's evidence, Brew's
    fill state. No `market` key means dollars -- everything stored before
    2026-12-10 was, and `audit` still leaves the key off a dollar finding so
    a dollar member's stored evidence does not change."""
    return get((d or {}).get("market")) or USD
