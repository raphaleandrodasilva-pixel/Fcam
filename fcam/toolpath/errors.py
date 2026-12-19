"""Exceções da geração de trajetórias."""

from __future__ import annotations

import re
from typing import Any


class ToolpathError(RuntimeError):
    """Falha de geração com mensagem para o usuário.

    ``code``/``field``/``hint`` são opcionais: sem eles, ``error_info`` classifica
    a mensagem pelas categorias abaixo para dar código e sugestão padronizados.
    """

    def __init__(self, message: str = "", *, code: str | None = None,
                 field: str | None = None, hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.field = field
        self.hint = hint


class GenerationCancelled(ToolpathError):
    """Geração cancelada pelo usuário pelo botão Cancelar."""


# ---------------------------------------------------------------------------
# Contexto de alturas e coordenadas
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Mensagens de erro padronizadas: código + o que houve + como resolver
# ---------------------------------------------------------------------------
HINTS: dict[str, str] = {
    "E_PARAM": "corrija o campo indicado no editor da operação.",
    "E_GEOMETRY": "reselecione a geometria na aba Geometria (o modelo pode ter mudado).",
    "E_TOOL": "confira a ferramenta da operação (diâmetro, largura, dados) na biblioteca.",
    "E_TOOL_FIT": "use uma ferramenta menor, reduza o sobremetal ou revise a região selecionada.",
    "E_HEIGHT": "confira as alturas (topo, fundo, retração) na aba Alturas.",
    "E_SETUP": "confira o Setup (modelo, bruto e sistema de coordenadas).",
    "E_STRATEGY": "ajuste passo, sobremetal ou a região; a estratégia não encontrou percurso válido.",
    "E_UNSUPPORTED": "escolha outra estratégia ou atualize o FCam.",
    "E_CONTRACT": "isso é um defeito do FCam: informe a operação e os parâmetros usados.",
    "E_INTERNAL": "isso é um defeito do FCam: informe a operação e os parâmetros usados.",
    # Códigos do validador central
    "E_EMPTY": "a região pode estar fora da peça ou coberta por máscaras; revise a geometria.",
    "E_NAN": "isso é um defeito do FCam: informe a operação e os parâmetros usados.",
    "E_ARC": "aumente a tolerância ou desligue a conversão em arcos nesta operação.",
    "E_RAPID_LOW": "aumente a altura de retração ou use a política de retração completa.",
    "E_FEED": "informe rotação e avanço (aba Ferramenta/Velocidades).",
    "E_LOOP_OPEN": "isso é um defeito do FCam: informe a operação e os parâmetros usados.",
    "E_GOUGE": "aumente o sobremetal, diminua a tolerância ou use outra estratégia nesta região.",
    "E_FIXTURE": "isso é um defeito do FCam (o desvio das fixações falhou): informe a operação.",
}

# (padrão na mensagem, código) — a primeira correspondência vence.
_CATEGORIES: tuple[tuple[str, str], ...] = (
    (r"não cabe|não deixa área|espaço insuficiente|mais larga que|menor que a largura da ferramenta", "E_TOOL_FIT"),
    (r"ferramenta|diâmetro zero", "E_TOOL"),
    (r"referência|sketch|aresta|face|contorno|geometria|selecione|não é fechad|discretizar|não tem área", "E_GEOMETRY"),
    (r"altura|topo|fundo", "E_HEIGHT"),
    (r"setup|bruto|wcs", "E_SETUP"),
    (r"não suportad|indisponível", "E_UNSUPPORTED"),
    (r"não gerou|nenhum laço|nenhum percurso|sem percurso", "E_STRATEGY"),
)

_CODE_RE = re.compile(r"^\[([A-Z][A-Z_0-9]+)\]\s*")


def error_info(exc: BaseException | str, *, internal: bool = False) -> dict[str, Any]:
    """Dicionário padronizado do erro: code, message, hint, field e text (para exibir)."""
    message = str(exc or "").strip()
    code = getattr(exc, "code", None) if not isinstance(exc, str) else None
    field = getattr(exc, "field", None) if not isinstance(exc, str) else None
    hint = getattr(exc, "hint", None) if not isinstance(exc, str) else None
    m = _CODE_RE.match(message)
    if m:
        code = code or m.group(1)
        message = message[m.end():]
    if not code:
        if internal:
            code = "E_INTERNAL"
        else:
            low = message.lower()
            code = next((c for pat, c in _CATEGORIES if re.search(pat, low)), "E_STRATEGY")
    hint = hint or HINTS.get(code, "")
    text = f"[{code}] {message}"
    if hint:
        text += f" — Como resolver: {hint}"
    return {"code": code, "message": message, "hint": hint, "field": field or "", "text": text}
