"""How modules talk without importing each other: hooks that modules register."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from .db import Tx

_setup: list[Callable[[Tx], Awaitable[None]]] = []
_listeners: list[Callable[[Tx, str, dict[str, Any]], Awaitable[None]]] = []


def on_setup(fn: Any) -> Any:
    _setup.append(fn)
    return fn


def on_event(fn: Any) -> Any:
    _listeners.append(fn)
    return fn


async def setup_workspace(t: Tx) -> None:
    for fn in _setup:
        await fn(t)


async def emit(t: Tx, name: str, **data: Any) -> None:
    """Runs in the same transaction: listeners should only enqueue work or write rows."""
    for fn in _listeners:
        await fn(t, name, data)
