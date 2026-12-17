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


def show_toolpath(operation: Any, moves: list[dict[str, Any]] | None = None,
                  origin: Any | None = None) -> bool:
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

    # divide os segmentos por finalidade visual, já em coordenadas globais
    grouped: dict[str, list[Any]] = {}
    previous = moves[0]
    for move in moves[1:]:
        group_name = _GROUP_LABELS.get(str(move.get("type", "cut")), "Corte")
        try:
            start = App.Vector(float(previous["x"]) + ox, float(previous["y"]) + oy, float(previous["z"]) + oz)
            end = App.Vector(float(move["x"]) + ox, float(move["y"]) + oy, float(move["z"]) + oz)
            if (end - start).Length > 1e-7:
                grouped.setdefault(group_name, []).append(Part.makeLine(start, end))
        except Exception:
            pass
        previous = move
    if not grouped:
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
        try:
            if App.GuiUp and getattr(group, "ViewObject", None) is not None:
                group.ViewObject.Visibility = True
        except Exception:
            pass
        doc.recompute()
        _OVERLAYS[(doc.Name, operation.Name)] = {
            "doc": doc, "group": group, "objects": created, "operation": operation,
        }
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
        operation, data.get("moves", []) if isinstance(data, dict) else [], origin=origin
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
