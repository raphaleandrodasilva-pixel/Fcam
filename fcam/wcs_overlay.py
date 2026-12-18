"""Tríade 3D temporária do WCS do Setup no viewport (Coin3D, sem objetos no documento)."""

from __future__ import annotations

import math
import os
from typing import Any

import FreeCAD as App

try:
    from pivy import coin
except Exception:  # pragma: no cover
    coin = None  # type: ignore

_ACTIVE: dict[str, Any] = {"sep": None, "root": None, "setup": None}


def _rendering_disabled() -> bool:
    # Em offscreen sem contexto GL adicionar nós Coin ao grafo raiz trava o
    # processamento de eventos; nesses testes a tríade não é exibida.
    return str(os.environ.get("QT_QPA_PLATFORM", "")).lower() in ("offscreen", "minimal")


def _active_view_graph() -> tuple[Any, Any]:
    if _rendering_disabled():
        return None, None
    try:
        import FreeCADGui as Gui
        if Gui.ActiveDocument is None:
            return None, None
        view = Gui.ActiveDocument.ActiveView
        if view is None:
            return None, None
        root = view.getSceneGraph()
        return view, root
    except Exception:
        return None, None


def remove_named_children(root: Any, name: str) -> None:
    """Remove do grafo raiz todos os nós com este nome (inclui sobras de reload)."""
    if root is None:
        return
    try:
        for i in range(root.getNumChildren() - 1, -1, -1):
            child = root.getChild(i)
            if child is not None and child.getName().getString() == name:
                root.removeChild(i)
    except Exception:
        pass


def _remove_active() -> None:
    sep = _ACTIVE.get("sep")
    root = _ACTIVE.get("root")
    if sep is not None and root is not None:
        try:
            root.removeChild(sep)
        except Exception:
            pass
    if root is None:
        _view, root = _active_view_graph()
    remove_named_children(root, "FcamWCSOverlay")
    _ACTIVE.update({"sep": None, "root": None, "setup": None})


def hide_wcs(setup: Any | None = None) -> None:
    if setup is not None and _ACTIVE.get("setup") is not None and _ACTIVE.get("setup") is not setup:
        try:
            if getattr(_ACTIVE.get("setup"), "Name", None) != getattr(setup, "Name", None):
                return
        except Exception:
            return
    _remove_active()


def _add_axis(sep: Any, p0: tuple[float, float, float], p1: tuple[float, float, float],
              color: tuple[float, float, float], width: float = 3.0) -> None:
    ax, ay, az = p1
    dx, dy, dz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    L = math.sqrt(dx * dx + dy * dy + dz * dz)
    if L <= 1e-9:
        return
    ux, uy, uz = dx / L, dy / L, dz / L
    h = max(0.8, min(3.0, L * 0.18))
    r = h * 0.45
    # vetores perpendiculares simples
    px, py, pz = (-uy, ux, 0.0) if abs(uz) < 0.9 else (0.0, -uz, uy)
    pl = math.sqrt(px * px + py * py + pz * pz) or 1.0
    px, py, pz = px / pl, py / pl, pz / pl
    qx = uy * pz - uz * py
    qy = uz * px - ux * pz
    qz = ux * py - uy * px
    bx, by, bz = ax - ux * h, ay - uy * h, az - uz * h
    p1h0 = (bx + px * r, by + py * r, bz + pz * r)
    p1h1 = (bx - px * r, by - py * r, bz - pz * r)
    p1h2 = (bx + qx * r, by + qy * r, bz + qz * r)
    p1h3 = (bx - qx * r, by - qy * r, bz - qz * r)
    tip = (ax, ay, az)
    # 5 segmentos independentes (haste + 4 riscos da ponta) = 10 pontos.
    # Faltava o último ponto: o SoLineSet lia um vértice inexistente e
    # desenhava uma linha longa "a mais" saindo da ponta.
    pts = [p0, tip, p1h0, tip, p1h1, tip, p1h2, tip, p1h3, tip]
    sub = coin.SoSeparator()
    mat = coin.SoMaterial()
    mat.diffuseColor.setValue(float(color[0]), float(color[1]), float(color[2]))
    mat.emissiveColor.setValue(float(color[0]) * 0.35, float(color[1]) * 0.35, float(color[2]) * 0.35)
    sub.addChild(mat)
    ds = coin.SoDrawStyle()
    ds.lineWidth.setValue(float(width))
    ds.linePattern.setValue(0xFFFF)
    sub.addChild(ds)
    coords = coin.SoCoordinate3()
    coords.point.setValues(0, len(pts), pts)
    sub.addChild(coords)
    line = coin.SoLineSet()
    # segmentos independentes: pares de pontos
    line.numVertices.setValues(0, 5, [2, 2, 2, 2, 2])
    sub.addChild(line)
    sep.addChild(sub)


def show_wcs(setup: Any) -> bool:
    """Mostra a tríade do WCS do Setup na vista 3D ativa."""
    if setup is None or coin is None or not getattr(App, "GuiUp", False) or _rendering_disabled():
        return False
    try:
        from . import coords as coord
        ctx = coord.context_for_setup(setup)
    except Exception:
        return False
    view, root = _active_view_graph()
    if root is None:
        return False
    _remove_active()
    try:
        ox = float(ctx.get("origin_x", 0.0))
        oy = float(ctx.get("origin_y", 0.0))
        oz = float(ctx.get("origin_z", 0.0))
        rot = coord.setup_rotation_matrix(setup)
        # comprimento proporcional ao estoque, entre 8 e 30 mm
        dims = [
            float(getattr(setup, "StockLength", 100.0) or 100.0),
            float(getattr(setup, "StockWidth", 100.0) or 100.0),
            float(getattr(setup, "StockHeight", 20.0) or 20.0),
        ]
        length = max(8.0, min(30.0, max(dims) * 0.22))
        sep = coin.SoSeparator()
        sep.setName("FcamWCSOverlay")

        def endpoint(axis: tuple[float, float, float]) -> tuple[float, float, float]:
            ax, ay, az = axis
            rx = rot[0] * ax + rot[1] * ay + rot[2] * az
            ry = rot[3] * ax + rot[4] * ay + rot[5] * az
            rz = rot[6] * ax + rot[7] * ay + rot[8] * az
            return (ox + rx * length, oy + ry * length, oz + rz * length)

        origin = (ox, oy, oz)
        _add_axis(sep, origin, endpoint((1.0, 0.0, 0.0)), (0.91, 0.34, 0.23), 3.2)
        _add_axis(sep, origin, endpoint((0.0, 1.0, 0.0)), (0.11, 0.62, 0.39), 3.2)
        _add_axis(sep, origin, endpoint((0.0, 0.0, 1.0)), (0.04, 0.52, 1.0), 3.2)
        # pequena cruz no ponto de origem
        cross = max(0.6, length * 0.08)
        for dx, dy, dz in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            p0 = (ox - dx * cross, oy - dy * cross, oz - dz * cross)
            p1 = (ox + dx * cross, oy + dy * cross, oz + dz * cross)
            sub = coin.SoSeparator()
            mat = coin.SoMaterial()
            mat.diffuseColor.setValue(0.95, 0.62, 0.10)
            sub.addChild(mat)
            ds = coin.SoDrawStyle()
            ds.lineWidth.setValue(2.0)
            sub.addChild(ds)
            coords = coin.SoCoordinate3()
            coords.point.setValues(0, 2, [p0, p1])
            sub.addChild(coords)
            line = coin.SoLineSet()
            line.numVertices.setValues(0, 1, [2])
            sub.addChild(line)
            sep.addChild(sub)
        root.addChild(sep)
        _ACTIVE.update({"sep": sep, "root": root, "setup": setup, "view": view})
        return True
    except Exception:
        _remove_active()
        return False
