"""Ferramenta 3D (revolução/perfil), colisão e dimensões de suporte."""

from __future__ import annotations

import math
from typing import Any

import FreeCAD as App
import Part


def _num(d: dict[str, Any], key: str, default: float = 0.0) -> float:
    try:
        return float(d.get(key, default) or 0.0)
    except (TypeError, ValueError):
        return default


def tool_solids_for_pose(tool: dict[str, Any], pose_global: tuple[float, float, float],
                         family: str = "milling", holder: dict[str, Any] | None = None,
                         tool_type: str | None = None) -> dict[str, Any]:
    """Constrói os sólidos temporários (corte, pescoço, haste e suporte) na pose global.

    O eixo da ferramenta é +Z, com a ponta em pose_global (fresamento). No torno
    a ponta fica em pose_global e o inserto/suporte se estendem para +X (fora da peça).
    """
    x, y, z = pose_global
    tip = App.Vector(float(x), float(y), float(z))
    kind = str(tool_type or tool.get("type", "flat_end_mill") or "flat_end_mill")
    dia = max(0.0, _num(tool, "diameter", 0.0))
    r = dia / 2.0
    flute = max(0.0, _num(tool, "flute_length", 0.0) or _num(tool, "length", 0.0) or 10.0)
    overall = max(flute, _num(tool, "overall_length", 0.0) or flute + 20.0)
    shank_d = max(0.0, _num(tool, "shank_diameter", 0.0))
    neck_d = max(0.0, _num(tool, "neck_diameter", 0.0))
    neck_l = max(0.0, _num(tool, "neck_length", 0.0))
    corner = max(0.0, min(r, _num(tool, "corner_radius", 0.0)))
    solids: dict[str, Any] = {}

    def add(name: str, shape: Any) -> None:
        try:
            if shape is not None and not shape.isNull():
                solids[name] = shape
        except Exception:
            pass

    if family == "turning" or str(kind).startswith("lathe_"):
        # Inserto e suporte do torno (voltados para a peça em XZ; eixo Z da peça).
        w = max(2.0, _num(tool, "width", 0.0) or 6.0)
        ins = Part.makeBox(w, max(2.0, r * 2.0), max(4.0, w * 1.5), tip)
        add("cut", ins)
        hd = holder or tool.get("holder") or {}
        hdia = max(0.0, _num(hd, "diameter", 0.0))
        hlen = max(0.0, _num(hd, "length", 0.0))
        gauge = max(0.0, _num(hd, "gauge_length", 0.0) or 0.0) or 30.0
        if hlen > 0.0:
            hr = max(1.0, hdia / 2.0 if hdia > 0 else 10.0)
            # Suporte ao longo de X a partir da ponta (lado externo do diâmetro).
            shp = Part.makeCylinder(hr, max(1.0, hlen), App.Vector(float(x) + gauge, float(y), float(z)),
                                    App.Vector(1, 0, 0))
            add("holder", shp)
        return solids

    # ---- fresamento: perfil de revolução em Z ----
    if kind == "ball_end_mill":
        if r > 0:
            add("cut", Part.makeSphere(r, App.Vector(tip.x, tip.y, tip.z + r)))
            if flute > r + 1e-6:
                add("cut_cyl", Part.makeCylinder(r, flute - r, App.Vector(tip.x, tip.y, tip.z + r)))
    elif kind == "bull_nose_end_mill" and corner > 1e-6:
        if r > 0:
            flat = max(0.0, r - corner)
            add("cut_bottom", Part.makeCylinder(max(0.05, flat), max(0.01, corner),
                                                App.Vector(tip.x, tip.y, tip.z)))
            add("cut", Part.makeCylinder(r, max(0.01, flute - corner),
                                         App.Vector(tip.x, tip.y, tip.z + corner)))
    elif kind in ("drill", "lathe_center_drill"):
        if r > 0:
            ang = max(10.0, min(170.0, _num(tool, "tip_angle", 118.0) or 118.0))
            cone_h = r / max(1e-6, math.tan(math.radians(ang / 2.0)))
            add("cut", Part.makeCone(0.0, r, max(0.01, cone_h), tip))
            if flute > cone_h + 1e-6:
                add("cut_cyl", Part.makeCylinder(r, flute - cone_h,
                                                 App.Vector(tip.x, tip.y, tip.z + cone_h)))
    elif kind in ("chamfer_mill", "lathe_thread_tool"):
        if r > 0:
            add("cut", Part.makeCone(0.0, r, max(0.01, min(flute, r * 1.5)), tip))
            rest_h = max(0.0, flute - min(flute, r * 1.5))
            if rest_h > 1e-6:
                add("cut_cyl", Part.makeCylinder(r, rest_h,
                                                 App.Vector(tip.x, tip.y, tip.z + min(flute, r * 1.5))))
    else:
        if r > 0:
            add("cut", Part.makeCylinder(r, max(0.01, flute), tip))

    # Pescoço, haste e suporte acima do comprimento de corte.
    top = flute
    if neck_d > 0.0 and neck_l > 0.0:
        add("neck", Part.makeCylinder(neck_d / 2.0, neck_l, App.Vector(tip.x, tip.y, tip.z + top)))
        top += neck_l
    if shank_d > 0.0 and overall > top + 1e-6:
        add("shank", Part.makeCylinder(shank_d / 2.0, overall - top, App.Vector(tip.x, tip.y, tip.z + top)))
    hd = holder or tool.get("holder") or {}
    hdia = max(0.0, _num(hd, "diameter", 0.0))
    hlen = max(0.0, _num(hd, "length", 0.0))
    gauge = max(0.0, _num(hd, "gauge_length", 0.0))
    if hdia > 0.0 and hlen > 0.0:
        add("holder", Part.makeCylinder(hdia / 2.0, hlen, App.Vector(tip.x, tip.y, tip.z + gauge)))
    return solids


def _volume(shape: Any) -> float:
    try:
        return max(0.0, float(shape.Volume))
    except Exception:
        return 0.0


def _common_volume(a: Any, b: Any) -> float:
    if a is None or b is None:
        return 0.0
    try:
        return _volume(a.common(b))
    except Exception:
        try:
            return _volume(b.common(a))
        except Exception:
            return 0.0


def _distance(a: Any, b: Any) -> float:
    if a is None or b is None:
        return float("inf")
    try:
        return float(a.distToShape(b)[0])
    except Exception:
        return float("inf")


def _bbox_overlap(a: Any, b: Any, tol: float = 0.0) -> bool:
    try:
        return not (
            a.XMax < b.XMin - tol or a.XMin > b.XMax + tol or
            a.YMax < b.YMin - tol or a.YMin > b.YMax + tol or
            a.ZMax < b.ZMin - tol or a.ZMin > b.ZMax + tol
        )
    except Exception:
        return True


def _bbox_gap(a: Any, b: Any) -> float:
    try:
        dx = max(0.0, float(b.XMin) - float(a.XMax), float(a.XMin) - float(b.XMax))
        dy = max(0.0, float(b.YMin) - float(a.YMax), float(a.YMin) - float(b.YMax))
        dz = max(0.0, float(b.ZMin) - float(a.ZMax), float(a.ZMin) - float(b.ZMax))
        return math.sqrt(dx * dx + dy * dy + dz * dz)
    except Exception:
        return 0.0


def _union(shapes: list[Any]) -> Any | None:
    shapes = [s for s in shapes if s is not None]
    if not shapes:
        return None
    out = shapes[0]
    for s in shapes[1:]:
        try:
            out = out.fuse(s)
        except Exception:
            return None
    return out


def group_solids(solids: dict[str, Any]) -> dict[str, Any]:
    """Agrupa os sólidos da ferramenta em corte / haste / suporte."""
    cut_list = [s for n, s in solids.items() if n.startswith("cut")]
    shank_list = [s for n, s in solids.items() if n in ("shank", "neck")]
    holder_list = [s for n, s in solids.items() if n == "holder"]
    return {
        "cut": _union(cut_list),
        "shank": _union(shank_list),
        "holder": _union(holder_list),
    }


def check_tool_collision(part_shape: Any, tool: dict[str, Any], pose_global: tuple[float, float, float],
                         *, family: str = "milling", holder: dict[str, Any] | None = None,
                         stock_shape: Any | None = None, cut_volume_tol: float = 1e-3,
                         shank_tol: float = 1e-4, check_cut: bool = True,
                         measure_distances: bool = True) -> dict[str, Any]:
    """Colisão na posição: corte vs peça por volume acima da tolerância; haste/suporte por toque.

    Caixas delimitadoras (AABB) descartam rapidamente posições longe da peça antes
    das operações booleanas do OpenCASCADE, que são a parte cara.
    """
    tool_type = str(tool.get("type", "") or "")
    solids = group_solids(tool_solids_for_pose(tool, pose_global, family=family, holder=holder, tool_type=tool_type))
    colliding: list[str] = []
    volumes: dict[str, float] = {}
    distances: dict[str, float] = {}
    stock_distances: dict[str, float] = {}
    try:
        part_box = part_shape.BoundBox if part_shape is not None else None
    except Exception:
        part_box = None
    for name, shape in solids.items():
        if shape is None:
            continue
        if name == "cut" and not check_cut:
            continue
        try:
            shape_box = shape.BoundBox
        except Exception:
            shape_box = None
        tol_box = max(1e-5, shank_tol) if name in ("shank", "holder") else 0.0
        overlap = True if (part_box is None or shape_box is None) else _bbox_overlap(shape_box, part_box, tol_box)
        if name == "cut":
            vol = _common_volume(shape, part_shape) if overlap else 0.0
            volumes[name] = vol
            if vol > max(0.0, float(cut_volume_tol)):
                colliding.append(name)
            if measure_distances:
                gap = _bbox_gap(shape_box, part_box) if shape_box is not None and part_box is not None else 0.0
                distances[name] = _distance(shape, part_shape) if gap <= 50.0 else float("inf")
        elif name in ("shank", "holder"):
            if not overlap:
                if measure_distances:
                    gap = _bbox_gap(shape_box, part_box) if shape_box is not None and part_box is not None else 0.0
                    distances[name] = _distance(shape, part_shape) if gap <= 50.0 else float("inf")
                else:
                    distances[name] = float("inf")
                continue
            vol = _common_volume(shape, part_shape)
            volumes[name] = vol
            if vol > 1e-7:
                colliding.append(name)
                if measure_distances:
                    distances[name] = _distance(shape, part_shape)
                else:
                    distances[name] = 0.0
            else:
                dist = _distance(shape, part_shape)
                distances[name] = dist
                if dist <= max(1e-5, shank_tol):
                    colliding.append(name)
        if stock_shape is not None and measure_distances:
            try:
                stock_distances[name] = _distance(shape, stock_shape)
            except Exception:
                pass
    if not isinstance(tool, dict):
        tool = {}
    return {
        "collision": bool(colliding),
        "colliding": colliding,
        "volumes": volumes,
        "distances": distances,
        "stock_distances": stock_distances,
        "solids": solids,
    }


def ensure_holder(tool: dict[str, Any], parent: Any | None = None, *, ask: bool = True) -> dict[str, Any] | None:
    """Devolve o suporte; se faltar dimensão e `ask`, pergunta ao usuário (sem alterar o documento)."""
    holder = dict(tool.get("holder") or {})
    if _num(holder, "diameter", 0.0) > 0.0 and _num(holder, "length", 0.0) > 0.0:
        return holder
    if not ask:
        return {"name": holder.get("name", ""), "diameter": 0.0, "length": 0.0,
                "gauge_length": _num(holder, "gauge_length", 0.0)}
    try:
        from PySide6 import QtWidgets
    except Exception:
        try:
            from PySide2 import QtWidgets  # type: ignore
        except Exception:
            return {"name": holder.get("name", ""), "diameter": 0.0, "length": 0.0,
                    "gauge_length": _num(holder, "gauge_length", 0.0)}
    if QtWidgets.QApplication.instance() is None:
        return {"name": holder.get("name", ""), "diameter": 0.0, "length": 0.0,
                "gauge_length": _num(holder, "gauge_length", 0.0)}
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle("FCam — Dimensões do suporte")
    form = QtWidgets.QFormLayout(dialog)
    info = QtWidgets.QLabel(
        "A biblioteca não tem as dimensões do suporte desta ferramenta. "
        "Informe-as apenas para a simulação (o documento não é alterado)."
    )
    info.setWordWrap(True)
    form.addRow(info)
    dia = QtWidgets.QDoubleSpinBox(); dia.setRange(0.0, 5000.0); dia.setDecimals(2); dia.setValue(50.0)
    length = QtWidgets.QDoubleSpinBox(); length.setRange(0.0, 5000.0); length.setDecimals(2); length.setValue(60.0)
    gauge = QtWidgets.QDoubleSpinBox(); gauge.setRange(0.0, 5000.0); gauge.setDecimals(2)
    gauge.setValue(_num(holder, "gauge_length", 0.0) or 40.0)
    form.addRow("Diâmetro (mm)", dia)
    form.addRow("Comprimento (mm)", length)
    form.addRow("Projeção / gauge (mm)", gauge)
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form.addRow(buttons)
    if dialog.exec_() != QtWidgets.QDialog.Accepted:
        return None
    return {"name": holder.get("name", "") or "Suporte informado", "diameter": float(dia.value()),
            "length": float(length.value()), "gauge_length": float(gauge.value())}
