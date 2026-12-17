"""Prévia da trajetória no viewport 3D do FreeCAD.

Usa objetos nativos Part::Feature (arestas) dentro de um grupo “Trajetória”
pertencente à operação: na árvore ele aparece aninhado como
Operação → Trajetória → Corte / Rápido / Rampa e ligações.

O grupo é ligado à operação por FcamOperation.PreviewGroup e excluído da
raiz do trabalho pelo claimChildren do FcamJob; a prévia é substituída a
cada nova geração e removida por clear_toolpath().
"""

from __future__ import annotations

from typing import Any

_OVERLAYS: dict[tuple[str, str], dict[str, Any]] = {}

# tipo: (rgb, espessura aproximada)
_COLORS: dict[str, tuple[tuple[float, float, float], float]] = {
    "rapid": ((0.95, 0.62, 0.10), 1.2),
    "retract": ((0.95, 0.62, 0.10), 1.2),
    "plunge": ((0.55, 0.36, 0.85), 2.2),
    "ramp": ((1.00, 0.48, 0.10), 2.6),
    "lead_in": ((0.12, 0.68, 0.38), 2.6),
    "lead_out": ((0.08, 0.58, 0.32), 2.6),
    "cut": ((0.08, 0.48, 1.00), 3.0),
}
_GROUP_LABELS = {
    "cut": "Corte",
    "rapid": "Rápido",
    "retract": "Rápido",
    "ramp": "Rampa e ligações",
    "plunge": "Rampa e ligações",
    "lead_in": "Rampa e ligações",
    "lead_out": "Rampa e ligações",
}


def _set_view_style(obj: Any, color: tuple[float, float, float], width: float) -> None:
    vo = getattr(obj, "ViewObject", None)
    if vo is None:
        return
    for prop in ("LineColor", "ShapeColor"):
        try:
            if hasattr(vo, prop):
                setattr(vo, prop, color)
        except Exception:
            pass
    for prop, value in (("LineWidth", float(width)), ("PointSize", 3.0)):
        try:
            if hasattr(vo, prop):
                setattr(vo, prop, value)
        except Exception:
            pass
    try:
        vo.Visibility = True
    except Exception:
        pass


def _remove_entry(entry: dict[str, Any]) -> None:
    doc = entry.get("doc")
    if doc is None:
        return
    group = entry.get("group")
    operation = entry.get("operation")
    if operation is not None and group is not None:
        try:
            if getattr(operation, "PreviewGroup", None) == group:
                operation.PreviewGroup = None
        except Exception:
            pass
    for obj in entry.get("objects", []):
        try:
            if doc.getObject(obj.Name) is not None:
                doc.removeObject(obj.Name)
        except Exception:
            pass
    if group is not None:
        try:
            if doc.getObject(group.Name) is not None:
                doc.removeObject(group.Name)
        except Exception:
            pass


def _cleanup_orphan_previews(doc: Any) -> None:
    """Remove pastas Trajetória que não estão ligadas a nenhuma operação.

    Limpa duplicatas criadas por versões anteriores (quando a remoção da
    prévia antiga falhava) sem tocar nas prévias válidas de outras operações.
    """
    try:
        referenced = set()
        for obj in doc.Objects:
            preview = getattr(obj, "PreviewGroup", None)
            if preview is not None:
                referenced.add(preview.Name)
        for obj in list(doc.Objects):
            if str(getattr(obj, "TypeId", "")) != "App::DocumentObjectGroup":
                continue
            label = str(getattr(obj, "Label", ""))
            if not (label.startswith("Trajetória") or label.startswith("Trajetoria")):
                continue
            if obj.Name in referenced:
                continue
            for child in list(getattr(obj, "Group", []) or []):
                if doc.getObject(child.Name) is not None:
                    doc.removeObject(child.Name)
            if doc.getObject(obj.Name) is not None:
                doc.removeObject(obj.Name)
    except Exception:
        pass


def _drop_old_preview(doc: Any, operation: Any) -> None:
    """Remove prévia anterior (inclusive grupo antigo que ficava na raiz)."""
    key = (doc.Name, operation.Name)
    old = _OVERLAYS.pop(key, None)
    if old is not None:
        _remove_entry(old)
    linked = getattr(operation, "PreviewGroup", None)
    if linked is not None:
        entry = {"doc": doc, "group": linked, "objects": list(getattr(linked, "Group", []) or []),
                 "operation": operation}
        _OVERLAYS[key] = entry
        _remove_entry(entry)
        _OVERLAYS.pop(key, None)
    # Compatibilidade: grupos "Trajetória — <op>" criados na raiz por versões antigas.
    try:
        legacy_label = f"Trajetória — {operation.Label}"
        for obj in list(doc.Objects):
            if str(getattr(obj, "TypeId", "")) == "App::DocumentObjectGroup" and obj.Label == legacy_label:
                for child in list(getattr(obj, "Group", []) or []):
                    if doc.getObject(child.Name) is not None:
                        doc.removeObject(child.Name)
                if doc.getObject(obj.Name) is not None:
                    doc.removeObject(obj.Name)
    except Exception:
        pass
    # Remove duplicatas órfãs (prévias antigas que não são a ligada a nenhuma operação).
    _cleanup_orphan_previews(doc)


def _job_of(operation: Any) -> Any | None:
    for parent in getattr(operation, "InList", []) or []:
        if hasattr(parent, "ActiveSetup") and hasattr(parent, "Group"):
            return parent
    return None


def set_preview_visibility(operation: Any, visible: bool) -> None:
    """Mostra/oculta o grupo Trajetória e seus objetos conforme a visibilidade da operação."""
    try:
        group = getattr(operation, "PreviewGroup", None)
    except Exception:
        group = None
    if group is None:
        return
    visible = bool(visible)
    children = list(getattr(group, "Group", []) or [])
    # Aplica no grupo e nos filhos (a árvore/os views do FreeCAD propagam,
    # mas garantir aqui evita depender do tipo de ViewProvider do grupo).
    try:
        gvo = getattr(group, "ViewObject", None)
        if gvo is not None:
            gvo.Visibility = visible
    except Exception:
        pass
    for child in children:
        try:
            cvo = getattr(child, "ViewObject", None)
            if cvo is not None:
                cvo.Visibility = visible
        except Exception:
            pass


def show_toolpath(operation: Any, moves: list[dict[str, Any]] | None = None,
                  origin: Any | None = None, boundaries: Any | None = None,
                  boundary_z: float | None = None,
                  corner_marks: Any | None = None) -> bool:
    """Cria/substitui a prévia nativa da trajetória, aninhada na operação."""
    try:
        import FreeCAD as App  # type: ignore
        import Part  # type: ignore
    except Exception:
        return False
    if not getattr(App, "GuiUp", False):
        return False
    doc = operation.Document
    if moves is None:
        try:
            from .toolpath import operation_toolpath

            data = operation_toolpath(operation)
            moves = data.get("moves", [])
            if origin is None:
                origin = data.get("origin")
            if boundaries is None:
                boundaries = data.get("boundaries")
            if boundary_z is None:
                boundary_z = data.get("boundary_z")
        except Exception:
            moves = []
    if origin is None:
        try:
            from .toolpath import operation_toolpath

            origin = operation_toolpath(operation).get("origin")
        except Exception:
            origin = None
    try:
        ox, oy, oz = (float(origin[0]), float(origin[1]), float(origin[2])) if origin else (0.0, 0.0, 0.0)
    except Exception:
        ox = oy = oz = 0.0

    _drop_old_preview(doc, operation)
    if not moves:
        return False
    if corner_marks is None:
        try:
            from .toolpath import operation_toolpath

            corner_marks = operation_toolpath(operation).get("corner_marks")
        except Exception:
            corner_marks = None

    # divide os segmentos por finalidade visual, já em coordenadas globais
    grouped: dict[str, list[Any]] = {}
    import math as _math

    previous = moves[0]
    for move in moves[1:]:
        group_name = _GROUP_LABELS.get(str(move.get("type", "cut")), "Corte")
        try:
            start = App.Vector(float(previous["x"]) + ox, float(previous["y"]) + oy, float(previous["z"]) + oz)
            end = App.Vector(float(move["x"]) + ox, float(move["y"]) + oy, float(move["z"]) + oz)
            arc = str(move.get("arc", "")) or str(move.get("type", "")) if str(move.get("type", "")) in ("arc_cw", "arc_ccw") else str(move.get("arc", ""))
            if arc and ("i" in move or "j" in move or "k" in move):
                # Prévia de arco: lathe usa I (X/raio) e K (Z); fresamento usa I,J (X,Y).
                i_off = float(move.get("i", 0.0) or 0.0)
                j_off = float(move.get("j", 0.0) or 0.0)
                k_off = float(move.get("k", 0.0) or 0.0)
                if abs(k_off) > 1e-12:
                    cvec = App.Vector(start.x + i_off, start.y, start.z + k_off)
                    v0 = (start - cvec)
                    v1 = (end - cvec)
                    p0 = (v0.x, v0.z)
                    p1 = (v1.x, v1.z)
                    def mkpt(a, b):
                        return App.Vector(cvec.x + a, start.y, cvec.z + b)
                else:
                    cvec = App.Vector(start.x + i_off, start.y + j_off, start.z)
                    v0 = (start - cvec)
                    v1 = (end - cvec)
                    p0 = (v0.x, v0.y)
                    p1 = (v1.x, v1.y)
                    def mkpt(a, b):
                        return App.Vector(cvec.x + a, cvec.y + b, start.z)
                a0 = _math.atan2(p0[1], p0[0])
                a1 = _math.atan2(p1[1], p1[0])
                radius = _math.hypot(p0[0], p0[1])
                ccw = arc in ("arc_ccw", "ccw", "G03")
                if radius > 1e-9:
                    if ccw:
                        while a1 <= a0 + 1e-9:
                            a1 += 2.0 * _math.pi
                    else:
                        while a1 >= a0 - 1e-9:
                            a1 -= 2.0 * _math.pi
                    n = max(6, int(_math.ceil(abs(a1 - a0) / (2.0 * _math.pi) * 48)))
                    prev_pt = start
                    for k in range(1, n + 1):
                        ang = a0 + (a1 - a0) * k / n
                        pt = mkpt(radius * _math.cos(ang), radius * _math.sin(ang))
                        if k == n:
                            pt = end
                        if (pt - prev_pt).Length > 1e-7:
                            grouped.setdefault(group_name, []).append(Part.makeLine(prev_pt, pt))
                        prev_pt = pt
                    previous = move
                    continue
            if (end - start).Length > 1e-7:
                grouped.setdefault(group_name, []).append(Part.makeLine(start, end))
        except Exception:
            pass
        previous = move
    if not grouped and not boundaries:
        return False

    from . import document as camdoc  # import tardio para evitar ciclo

    group = None
    created: list[Any] = []
    try:
        group = doc.addObject("App::DocumentObjectGroup", "FcamPreview")
        group.Label = camdoc._unique_plain_label(doc, "Trajetória")
        # O grupo NÃO entra no Group do trabalho: fica no documento e é
        # reivindicado pela operação em claimChildren, aparecendo aninhado
        # como Operação → Trajetória. Colocá-lo também em job.Group faz o
        # FreeCAD tentar exibi-lo em dois lugares e travar a árvore.
        operation.PreviewGroup = group
        styles = {
            "Corte": (_COLORS["cut"][0], _COLORS["cut"][1]),
            "Rápido": (_COLORS["rapid"][0], _COLORS["rapid"][1]),
            "Rampa e ligações": (_COLORS["ramp"][0], _COLORS["ramp"][1]),
        }
        for group_name, edges in grouped.items():
            try:
                shape = Part.makeCompound(edges)
            except Exception:
                shape = Part.Compound(edges)
            obj = doc.addObject("Part::Feature", "FcamPreviewPart")
            obj.Label = camdoc._unique_plain_label(doc, group_name)
            obj.Shape = shape
            color, width = styles.get(group_name, (_COLORS["cut"][0], _COLORS["cut"][1]))
            _set_view_style(obj, color, width)
            group.addObject(obj)
            created.append(obj)
        # Fronteira de usinagem selecionada/bruta: contorno próprio no viewport,
        # em cor distinta dos movimentos, na altura da fronteira.
        boundary_edges: list[Any] = []
        try:
            bz = float(boundary_z) if boundary_z is not None else 0.0
            if isinstance(boundaries, (list, tuple)):
                for loop in boundaries:
                    pts = []
                    for pt in loop or []:
                        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                            pts.append(App.Vector(float(pt[0]) + ox, float(pt[1]) + oy, bz + oz))
                    if len(pts) < 2:
                        continue
                    if len(pts) >= 3 and (pts[0] - pts[-1]).Length > 1e-6:
                        pts.append(pts[0])
                    for i in range(len(pts) - 1):
                        if (pts[i + 1] - pts[i]).Length > 1e-7:
                            boundary_edges.append(Part.makeLine(pts[i], pts[i + 1]))
        except Exception:
            boundary_edges = []
        if boundary_edges:
            try:
                bshape = Part.makeCompound(boundary_edges)
            except Exception:
                bshape = Part.Compound(boundary_edges)
            bobj = doc.addObject("Part::Feature", "FcamPreviewBoundary")
            bobj.Label = camdoc._unique_plain_label(doc, "Fronteira")
            bobj.Shape = bshape
            _set_view_style(bobj, (0.85, 0.12, 0.62), 2.2)
            group.addObject(bobj)
            created.append(bobj)
        # E6: marca no viewport os cantos com raio menor que o offset do fio.
        mark_edges: list[Any] = []
        try:
            for mk in (corner_marks or []):
                if not isinstance(mk, dict):
                    continue
                mx = float(mk.get("x", 0.0)) + ox
                my = float(mk.get("y", 0.0)) + oy
                mz = float(mk.get("z", boundary_z if boundary_z is not None else 0.0)) + oz
                rr = 1.0
                for a in range(8):
                    ang0 = 2.0 * _math.pi * a / 8.0
                    ang1 = 2.0 * _math.pi * (a + 1) / 8.0
                    p0 = App.Vector(mx + rr * _math.cos(ang0), my + rr * _math.sin(ang0), mz)
                    p1 = App.Vector(mx + rr * _math.cos(ang1), my + rr * _math.sin(ang1), mz)
                    mark_edges.append(Part.makeLine(p0, p1))
                mark_edges.append(Part.makeLine(App.Vector(mx - rr * 1.6, my, mz), App.Vector(mx + rr * 1.6, my, mz)))
                mark_edges.append(Part.makeLine(App.Vector(mx, my - rr * 1.6, mz), App.Vector(mx, my + rr * 1.6, mz)))
        except Exception:
            mark_edges = []
        if mark_edges:
            try:
                mshape = Part.makeCompound(mark_edges)
            except Exception:
                mshape = Part.Compound(mark_edges)
            mobj = doc.addObject("Part::Feature", "FcamPreviewCornerMark")
            mobj.Label = camdoc._unique_plain_label(doc, "Cantos críticos")
            mobj.Shape = mshape
            _set_view_style(mobj, (0.92, 0.10, 0.10), 2.6)
            group.addObject(mobj)
            created.append(mobj)
        try:
            if App.GuiUp and getattr(group, "ViewObject", None) is not None:
                group.ViewObject.Visibility = True
        except Exception:
            pass
        doc.recompute()
        _OVERLAYS[(doc.Name, operation.Name)] = {
            "doc": doc, "group": group, "objects": created, "operation": operation,
        }
        # O olho da operação na árvore controla esta pasta Trajetória.
        try:
            if App.GuiUp and getattr(operation, "ViewObject", None) is not None:
                operation.ViewObject.Visibility = True
        except Exception:
            pass
        set_preview_visibility(operation, True)
        return True
    except Exception:
        try:
            _remove_entry({"doc": doc, "group": group, "objects": created, "operation": operation})
        except Exception:
            pass
        return False


def show_operation_toolpath(operation: Any) -> bool:
    try:
        from .toolpath import operation_toolpath

        data = operation_toolpath(operation)
    except Exception:
        return False
    origin = data.get("origin") if isinstance(data, dict) else None
    return show_toolpath(
        operation, data.get("moves", []) if isinstance(data, dict) else [], origin=origin,
        boundaries=data.get("boundaries") if isinstance(data, dict) else None,
        boundary_z=data.get("boundary_z") if isinstance(data, dict) else None,
    )


def clear_toolpath(operation: Any | None = None, doc_name: str | None = None) -> None:
    """Remove as prévias de trajetória (de uma operação, de um documento ou todas)."""
    keys = []
    for key in list(_OVERLAYS):
        if operation is not None:
            if key != (operation.Document.Name, operation.Name):
                continue
        elif doc_name is not None and key[0] != doc_name:
            continue
        keys.append(key)
    for key in keys:
        entry = _OVERLAYS.pop(key, None)
        if entry is not None:
            _remove_entry(entry)
    if operation is not None:
        # Remove também prévia restaurada de um documento salvo, fora do cache.
        doc = operation.Document
        linked = getattr(operation, "PreviewGroup", None)
        if linked is not None:
            _remove_entry({"doc": doc, "group": linked, "objects": list(getattr(linked, "Group", []) or []),
                           "operation": operation})
        _cleanup_orphan_previews(doc)


def has_overlay(operation: Any) -> bool:
    return (operation.Document.Name, operation.Name) in _OVERLAYS
