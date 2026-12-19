"""Refino anti-invasão dos percursos 3D.

Os geradores 3D amostram a superfície e ligam as amostras com retas; entre
duas amostras a reta pode cortar uma quina (ex.: base de uma pirâmide). Aqui
cada trecho de corte é conferido em pontos intermediários com o drop-cutter;
onde a reta fica abaixo do contato, o ponto é inserido na altura correta e o
trecho é subdividido de novo.
"""

from __future__ import annotations

from .. import tolerances as _tol

import math
from typing import Any

from . import base

REFINE_TYPES = ("cut",)


def refine_moves(moves: list[dict[str, Any]], mesh: Any, cutter: Any, stock_s: float,
                 tol: float, *, max_depth: int = 8, min_len: float = 0.02,
                 max_inserts: int = 20000) -> tuple[list[dict[str, Any]], int]:
    """Devolve (movimentos refinados, nº de pontos inseridos)."""
    out: list[dict[str, Any]] = []
    inserted = 0

    def z_at(x: float, y: float) -> float:
        return base.effective_to_real(base.drop_cutter(mesh, cutter, x, y), stock_s)

    def split(a: tuple[float, float, float], b: tuple[float, float, float], depth: int,
              proto: dict[str, Any]) -> list[dict[str, Any]]:
        nonlocal inserted
        ln = math.hypot(b[0] - a[0], b[1] - a[1])
        if depth >= max_depth or ln < min_len or inserted >= max_inserts:
            return []
        worst_t, worst_dz, worst_z = None, tol, 0.0
        n = max(3, min(8, int(math.ceil(ln / max(min_len, cutter.radius)))))
        for t in [k / (n + 1) for k in range(1, n + 1)]:
            x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
            zi = a[2] + (b[2] - a[2]) * t
            zt = z_at(x, y)
            if zt - zi > worst_dz:
                worst_t, worst_dz, worst_z = t, zt - zi, zt
        if worst_t is None:
            return []
        m = (a[0] + (b[0] - a[0]) * worst_t, a[1] + (b[1] - a[1]) * worst_t, worst_z)
        inserted += 1
        mv = dict(proto)
        mv.update({"x": round(m[0], 4), "y": round(m[1], 4), "z": round(m[2], 4), "refined": True})
        return split(a, m, depth + 1, proto) + [mv] + split(m, b, depth + 1, proto)

    # Candidatos: trechos de corte junto a uma crista (a inclinação diminui de
    # um trecho para o seguinte) ou longos. Em vales/planos a reta fica acima
    # da superfície e não precisa de conferência — economiza o drop-cutter.
    pts = [(float(m.get("x", 0.0)), float(m.get("y", 0.0)), float(m.get("z", 0.0))) for m in moves]
    is_seg = [i > 0 and str(moves[i].get("type", "")) in REFINE_TYPES and not moves[i].get("arc")
              for i in range(len(moves))]
    slope = [0.0] * len(moves)
    for i in range(1, len(moves)):
        if is_seg[i]:
            ln = math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
            slope[i] = (pts[i][2] - pts[i - 1][2]) / ln if ln > _tol.EPS else 0.0
    long_len = max(4.0 * min_len, cutter.radius)
    cand = [False] * len(moves)
    for i in range(1, len(moves)):
        if not is_seg[i]:
            continue
        ln = math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
        if ln >= long_len:
            cand[i] = True
        if i + 1 < len(moves) and is_seg[i + 1] and slope[i] > slope[i + 1] + 0.02:
            cand[i] = cand[i + 1] = True  # crista entre i e i+1
        if (i + 1 >= len(moves) or not is_seg[i + 1]) or (i >= 1 and not is_seg[i - 1]):
            cand[i] = True  # borda do trecho: pode sair de uma quina
        if i + 1 < len(moves) and is_seg[i + 1]:
            # Curva no plano (laços de contorno 3D): a corda corta o canto convexo.
            ax, ay = pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]
            bx, by = pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]
            la, lb = math.hypot(ax, ay), math.hypot(bx, by)
            if la > _tol.EPS and lb > _tol.EPS and (ax * bx + ay * by) / (la * lb) < 0.985:  # > ~10°
                cand[i] = cand[i + 1] = True
    for i, mv in enumerate(moves):
        if cand[i]:
            proto = {k: v for k, v in mv.items() if k not in ("x", "y", "z", "i", "j", "arc")}
            out.extend(split(pts[i - 1], pts[i], 0, proto))
        out.append(mv)
    return out, inserted
