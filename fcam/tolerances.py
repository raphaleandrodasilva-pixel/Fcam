"""Tolerâncias únicas do FCam (mm e graus).

Ponto central para os valores que antes ficavam espalhados (1e-6, 1e-4,
0,05…). Código novo usa estes nomes; o código antigo migra aos poucos.
"""

from __future__ import annotations

# Comparação de números/pontos (ruído de ponto flutuante).
EPS = 1e-9
# Dois pontos são o mesmo ponto (mm).
POINT = 1e-6
# Coordenada de trajetória "igual" (o G-code sai com 4 casas: 0,0001 mm).
LINEAR = 1e-4
# Raio de arco G2/G3: início e fim precisam estar à mesma distância do centro.
ARC_RADIUS = 5e-3
# Corda padrão para discretizar curvas (mm).
CHORD = 0.01
# Laço "fechado": distância máxima entre o primeiro e o último ponto (mm).
LOOP_CLOSE = 1e-3
# Corte abaixo do fundo do bruto a partir do qual avisa (mesa/fixação), mm.
BELOW_STOCK_WARN = 1.0
# Ângulo considerado igual (graus).
ANGLE = 1e-6


def same(a: float, b: float, tol: float = LINEAR) -> bool:
    return abs(float(a) - float(b)) <= tol
