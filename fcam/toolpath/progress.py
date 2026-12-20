"""Callback de progresso/cancelamento da geração."""

from __future__ import annotations

import time
from typing import Any

from .errors import GenerationCancelled  # noqa: F401


_PROGRESS_CB: Any = None
_LAST: list[Any] = [0, "", 0.0]   # percentual, mensagem, instante do último aviso


def set_progress_callback(callback: Any) -> None:
    """Registra callback opcional ``fn(percentual: int, mensagem: str)`` da geração."""
    global _PROGRESS_CB
    _PROGRESS_CB = callback


def report_progress(percent: int, message: str = "") -> None:
    cb = _PROGRESS_CB
    if cb is None:
        return
    _LAST[0], _LAST[2] = int(percent), time.monotonic()
    if message:
        _LAST[1] = str(message)
    try:
        cb(max(0, min(100, int(percent))), str(message))
    except GenerationCancelled:
        raise
    except Exception:
        pass


def tick() -> None:
    """Pulso barato para laços pesados: repete o último progresso (no máx. a cada
    0,1 s) para a janela continuar respondendo e o Cancelar funcionar."""
    if _PROGRESS_CB is None:
        return
    now = time.monotonic()
    if now - _LAST[2] < 0.1:
        return
    report_progress(_LAST[0], "")
