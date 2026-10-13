"""Startup must not wait for the warm-up (plans/brew-polish.md 4e).

The warm-up blocked `lifespan` for 28.8s after every deploy (20.4s on the
2026-10-08 afternoon deploy), during which the site refused connections. It
runs on its own thread now, steps aside while API requests are in flight, and
stops when the app shuts down.
"""
import asyncio
import threading
import time

from fastapi.testclient import TestClient

import web.app as W


def test_lifespan_does_not_wait_for_the_warm_up(monkeypatch):
    started = threading.Event()

    def slow_warm(stop):
        started.set()
        stop.wait(10)                       # a warm-up that takes "forever"

    monkeypatch.setattr(W, "_warm_baselines", slow_warm)
    t0 = time.perf_counter()
    with TestClient(W.app) as client:
        assert client.get("/healthz").status_code == 200
        elapsed = time.perf_counter() - t0
    assert started.wait(2), "the warm-up never started"
    assert elapsed < 5, f"startup waited {elapsed:.1f}s for the warm-up"


def test_shutdown_stops_the_warm_up(monkeypatch):
    """A `with TestClient(app)` closing must not leave the warmer filling
    caches behind the next test."""
    done = threading.Event()

    def warm(stop):
        while not stop.is_set():
            time.sleep(0.01)
        done.set()

    monkeypatch.setattr(W, "_warm_baselines", warm)
    with TestClient(W.app):
        pass
    assert done.wait(2), "the warmer was not told to stop at shutdown"


def test_the_warmer_waits_while_a_request_is_in_flight():
    stop = threading.Event()
    with W._Busy._idle:
        W._Busy._n += 1
    try:
        waiter = threading.Thread(target=W._Busy.wait_idle, args=(stop,))
        waiter.start()
        waiter.join(0.3)
        assert waiter.is_alive(), "the warmer went ahead mid-request"
    finally:
        with W._Busy._idle:
            W._Busy._n -= 1
            W._Busy._idle.notify_all()
    waiter.join(2)
    assert not waiter.is_alive(), "the warmer did not resume once the request ended"


def test_stop_releases_a_waiting_warmer():
    stop = threading.Event()
    with W._Busy._idle:
        W._Busy._n += 1
    try:
        waiter = threading.Thread(target=W._Busy.wait_idle, args=(stop,))
        waiter.start()
        stop.set()
        waiter.join(2)
        assert not waiter.is_alive(), "shutdown left the warmer waiting on a request"
    finally:
        with W._Busy._idle:
            W._Busy._n -= 1
            W._Busy._idle.notify_all()


def test_only_api_requests_count_as_in_flight():
    seen = []

    async def inner(scope, receive, send):
        seen.append(W._Busy._n)

    mw = W._Busy(inner)
    before = W._Busy._n
    asyncio.run(mw({"type": "http", "path": "/api/decks"}, None, None))
    asyncio.run(mw({"type": "http", "path": "/assets/app.js"}, None, None))
    assert seen == [before + 1, before]
    assert W._Busy._n == before, "a finished request must stop counting"
