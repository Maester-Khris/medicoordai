"""Synchronous runner for coroutines. For scripts and the evaluation harness, never the API.

One event loop is kept for the life of the process, on its own thread: the providers' async HTTP clients
are bound to the loop they first ran on, so a new loop per call (asyncio.run) would break their
connections on the second call. Each call hands its coroutine to that loop and waits, so several worker
threads can call run_sync at once and their network waits overlap. (Driving one loop with
run_until_complete from two threads fails with "This event loop is already running".)
"""
import asyncio
import threading
from collections.abc import Coroutine
from typing import Any, TypeVar

T = TypeVar("T")

_loop: asyncio.AbstractEventLoop | None = None
_lock = threading.Lock()


def _get_loop() -> asyncio.AbstractEventLoop:
    global _loop
    with _lock:
        if _loop is None or _loop.is_closed():
            loop = asyncio.new_event_loop()
            threading.Thread(target=loop.run_forever, name="run-sync-loop", daemon=True).start()
            _loop = loop
        return _loop


def run_sync(coroutine: Coroutine[Any, Any, T]) -> T:
    """Run a coroutine synchronously on the process event loop and return its result."""
    return asyncio.run_coroutine_threadsafe(coroutine, _get_loop()).result()
