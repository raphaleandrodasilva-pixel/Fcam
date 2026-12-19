"""Exceções da geração de trajetórias."""

from __future__ import annotations

class ToolpathError(RuntimeError):
    """Falha de geração com mensagem para o usuário."""


class GenerationCancelled(ToolpathError):
    """Geração cancelada pelo usuário pelo botão Cancelar."""


# ---------------------------------------------------------------------------
# Contexto de alturas e coordenadas
# ---------------------------------------------------------------------------
