"""Per-connection CNC status values.

``CNC.vars`` is one mapping shared by the whole process. A second machine
connection would overwrite the first. Each connection keeps its own dict, and
the mapping on ``CNC.vars`` reads whichever dict the current thread has bound.
"""

from __future__ import annotations

import contextvars
import copy
from collections.abc import Iterator, MutableMapping
from contextlib import contextmanager

_current: contextvars.ContextVar[dict | None] = contextvars.ContextVar("cnc_vars", default=None)
_fallback: dict | None = None


class CNCVarsProxy(MutableMapping):
    """Dict-like view of the CNC vars bound on this thread, or the process default."""

    def _data(self) -> dict:
        data = _current.get()
        if data is None:
            if _fallback is None:
                raise RuntimeError("CNC vars are not installed")
            return _fallback
        return data

    def __getitem__(self, key):
        return self._data()[key]

    def __setitem__(self, key, value):
        self._data()[key] = value

    def __delitem__(self, key):
        del self._data()[key]

    def __iter__(self) -> Iterator:
        return iter(self._data())

    def __len__(self) -> int:
        return len(self._data())

    def get(self, key, default=None):
        return self._data().get(key, default)

    def copy(self):
        return self._data().copy()

    def __deepcopy__(self, memo):
        return copy.deepcopy(self._data(), memo)


def install_cnc_vars(default: dict) -> CNCVarsProxy:
    """Install ``default`` as the process-wide fallback and return the proxy."""
    global _fallback
    if isinstance(default, CNCVarsProxy):
        return default
    _fallback = default
    return CNCVarsProxy()


def new_session_vars() -> dict:
    """A private copy of the default CNC vars for one machine connection."""
    if _fallback is None:
        raise RuntimeError("CNC vars are not installed")
    return copy.deepcopy(_fallback)


def bind_cnc_vars(vars_dict: dict | None):
    """Point this thread's ``CNC.vars`` at ``vars_dict``. ``None`` uses the fallback."""
    return _current.set(vars_dict)


def reset_cnc_vars(token) -> None:
    """Restore the binding captured by :func:`bind_cnc_vars`."""
    if token is not None:
        _current.reset(token)


@contextmanager
def use_session_vars(vars_dict: dict | None):
    """Bind ``vars_dict`` for the block, then put the caller's binding back.

    Status callbacks from a hidden connection run on the UI thread. Leaving
    their binding in place makes the next click read that machine's coordinates.
    """
    token = bind_cnc_vars(vars_dict)
    try:
        yield
    finally:
        reset_cnc_vars(token)
