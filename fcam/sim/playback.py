"""V2–V4: simulação 3D com painel, remoção de material e colisões no percurso."""

from __future__ import annotations

from typing import Any

from .verify import VerifyPositionSession


class Simulation3DSession(VerifyPositionSession):
    """Base da simulação 3D; V2/V3/V4 evoluem esta classe nas próximas etapas."""

    def __init__(self, operation: Any, *args: Any, **kwargs: Any):
        kwargs.setdefault("ask_holder", False)
        super().__init__(operation, *args, **kwargs)


def simulate_3d(operation: Any, **kwargs: Any) -> Simulation3DSession:
    return Simulation3DSession(operation, **kwargs)
