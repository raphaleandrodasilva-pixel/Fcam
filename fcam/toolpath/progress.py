"""Callback de progresso/cancelamento da geração."""

from __future__ import annotations

from typing import Any

from .errors import GenerationCancelled  # noqa: F401


_PROGRESS_CB: Any = None


def set_progress_callback(callback: Any) -> None:
    """Registra callback opcional ``fn(percentual: int, mensagem: str)`` da geração."""
    global _PROGRESS_CB
    _PROGRESS_CB = callback


def report_progress(percent: int, message: str = "") -> None:
    cb = _PROGRESS_CB
    if cb is None:
        return
    try:
        cb(max(0, min(100, int(percent))), str(message))
    except GenerationCancelled:
        raise
    except Exception:
        pass
