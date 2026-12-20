"""Pasta "Fronteiras" na árvore, junto da operação.

Cada item mostra no 3D o contorno rosa (com setas do lado da ferramenta) de
uma fronteira da operação: contornos com lado (Dentro/Fora), geometrias a
evitar, Trim e Cut Area. A pasta é refeita a cada cálculo da trajetória; os
itens são só a imagem do que está na operação (GeometryJson manda).

Duplo clique num item abre uma janelinha com Lado, Offset adicional e
"Trocar geometria…"; ao confirmar grava na operação e recalcula a trajetória.
"""

from __future__ import annotations

from typing import Any

BOUNDARY_GROUP_PROP = "BoundaryGroup"
_ITEM_PREFIX = "FcamBoundaryItem"
_FOLDER_PREFIX = "FcamBoundaries"

# Grupos sem lado/offset: um item por grupo (todas as refs juntas).
_PLAIN_GROUPS = {
    "trim_boundary": "Trim",
    "cut_area": "Cut Area",
}


def _norm_refs(refs: Any) -> list[list[str]]:
    return [[str(r[0]), str(r[1])] for r in refs or []
            if isinstance(r, (list, tuple)) and len(r) == 2]


def _uses_sides(kind: str) -> bool:
    try:
        from .opeditor.common import uses_side_contours
        return bool(uses_side_contours(kind))
    except Exception:
        return False


def boundary_entries(operation: Any) -> list[dict[str, Any]]:
    """Fronteiras da operação: [{group, index, refs, side, offset, label}]."""
    try:
        geo = operation.Proxy.get_geometry(operation)
    except Exception:
        geo = {}
    if not isinstance(geo, dict):
        return []
    kind = str(getattr(operation, "Kind", "") or "")
    out: list[dict[str, Any]] = []
    if _uses_sides(kind):
        groups = geo.get("adaptive_contours")
        if isinstance(groups, list) and groups:
            for gi, g in enumerate(groups):
                if not isinstance(g, dict) or not _norm_refs(g.get("refs")):
                    continue
                out.append({"group": "primary", "index": gi, "refs": _norm_refs(g.get("refs")),
                            "side": str(g.get("side") or "inside"),
                            "offset": float(g.get("offset", 0.0) or 0.0),
                            "label": f"Fronteira {gi + 1}"})
        else:
            contour = geo.get("contour")
            refs = _norm_refs(contour.get("refs") if isinstance(contour, dict) else None)
            if refs:
                out.append({"group": "primary", "index": 0, "refs": refs, "side": "inside",
                            "offset": 0.0, "label": "Fronteira 1"})
    elif kind == "mill_face":
        # Facear: a seleção principal é a fronteira (sem lado por contorno).
        contour = geo.get("contour")
        refs = _norm_refs(contour.get("refs") if isinstance(contour, dict) else None)
        if refs:
            out.append({"group": "face_boundary", "index": 0, "refs": refs, "side": None,
                        "offset": 0.0, "label": "Fronteira"})
    check = geo.get("check")
    if isinstance(check, dict):
        crefs = _norm_refs(check.get("refs"))
        cgroups = check.get("groups") if isinstance(check.get("groups"), list) else None
        if cgroups:
            for gi, g in enumerate(cgroups):
                if isinstance(g, dict) and _norm_refs(g.get("refs")):
                    out.append({"group": "check", "index": gi, "refs": _norm_refs(g.get("refs")),
                                "side": str(g.get("side") or "inside"),
                                "offset": float(g.get("offset", 0.0) or 0.0),
                                "label": f"Evitar {gi + 1}"})
        elif crefs:
            out.append({"group": "check", "index": 0, "refs": crefs, "side": "inside",
                        "offset": 0.0, "label": "Evitar 1"})
    for key, name in _PLAIN_GROUPS.items():
        block = geo.get(key)
        refs = _norm_refs(block.get("refs") if isinstance(block, dict) else None)
        if refs:
            out.append({"group": key, "index": 0, "refs": refs, "side": None, "offset": 0.0, "label": name})
    return out


def _tool_side(entry: dict[str, Any]) -> str | None:
    side = entry.get("side")
    if side not in ("inside", "outside"):
        return None
    if entry.get("group") == "check":
        # "Evitar dentro" = ferramenta fica fora.
        return "outside" if side == "inside" else "inside"
    return side


def _entry_text(doc: Any, entry: dict[str, Any]) -> str:
    try:
        obj = doc.getObject(entry["refs"][0][0])
        name = str(getattr(obj, "Label", entry["refs"][0][0]))
    except Exception:
        name = "?"
    sub = entry["refs"][0][1] if entry.get("refs") else ""
    what = name if (not sub or sub == "Sketch") else f"{name} · {sub}"
    if len(entry.get("refs") or []) > 1:
        what += f" (+{len(entry['refs']) - 1})"
    side = entry.get("side")
    if side in ("inside", "outside"):
        if entry["group"] == "check":
            what += " · " + ("Evitar dentro" if side == "inside" else "Evitar fora")
        else:
            what += " · " + ("Dentro" if side == "inside" else "Fora")
    off = float(entry.get("offset", 0.0) or 0.0)
    if abs(off) > 1e-9:
        what += f" · {off:+.2f} mm"
    return f"{entry['label']} — {what}"


# --------------------------------------------------------------- objetos
class BoundaryItem:
    """Proxy (App) de um item da pasta Fronteiras: só guarda a forma."""

    Type = "Fcam::BoundaryItem"

    def __init__(self, obj: Any) -> None:
        obj.Proxy = self
        for prop, typ, doc in (
            ("FcamOperation", "App::PropertyLink", "Operação dona da fronteira"),
            ("FcamGroup", "App::PropertyString", "Grupo da geometria (primary/check/trim_boundary/cut_area)"),
            ("FcamIndex", "App::PropertyInteger", "Índice do grupo"),
        ):
            if not hasattr(obj, prop):
                obj.addProperty(typ, prop, "Fcam", doc)
                try:
                    obj.setPropertyStatus(prop, ["Hidden"])
                except Exception:
                    pass

    def execute(self, obj: Any) -> None:  # forma fixa (gravada ao refazer a pasta)
        return None

    def dumps(self) -> None:
        return None

    def loads(self, _state: Any) -> None:
        return None

    # FreeCAD < 1.0
    def __getstate__(self) -> None:
        return None

    def __setstate__(self, _state: Any) -> None:
        return None


class BoundaryItemViewProvider:
    def __init__(self, vobj: Any) -> None:
        vobj.Proxy = self
        self.Object = getattr(vobj, "Object", None)

    def attach(self, vobj: Any) -> None:
        self.Object = vobj.Object

    def getIcon(self) -> str:
        try:
            from .icons import icon_path
            return icon_path("mill_contour")
        except Exception:
            return ""

    def doubleClicked(self, vobj: Any) -> bool:
        try:
            edit_boundary_item(vobj.Object)
        except Exception:
            import traceback
            traceback.print_exc()
        return True

    def setEdit(self, vobj: Any, _mode: int = 0) -> bool:
        return self.doubleClicked(vobj)

    def unsetEdit(self, _vobj: Any, _mode: int = 0) -> bool:
        return False

    def dumps(self) -> None:
        return None

    def loads(self, _state: Any) -> None:
        return None

    def __getstate__(self) -> None:
        return None

    def __setstate__(self, _state: Any) -> None:
        return None


def _remove_folder(doc: Any, operation: Any) -> dict[tuple[str, int], bool]:
    """Apaga a pasta atual; devolve a visibilidade de cada item (para manter)."""
    vis: dict[tuple[str, int], bool] = {}
    folder = getattr(operation, BOUNDARY_GROUP_PROP, None)
    if folder is None:
        return vis
    for child in list(getattr(folder, "Group", []) or []):
        try:
            vis[(str(child.FcamGroup), int(child.FcamIndex))] = bool(child.ViewObject.Visibility)
        except Exception:
            pass
        try:
            doc.removeObject(child.Name)
        except Exception:
            pass
    try:
        setattr(operation, BOUNDARY_GROUP_PROP, None)
    except Exception:
        pass
    try:
        doc.removeObject(folder.Name)
    except Exception:
        pass
    return vis


def remove_boundary_folder(operation: Any) -> None:
    """Apaga a pasta Fronteiras da operação (ao excluir a operação)."""
    doc = getattr(operation, "Document", None)
    if doc is None:
        return
    try:
        _remove_folder(doc, operation)
    except Exception:
        pass


def refresh_boundary_folder(operation: Any) -> None:
    """Refaz a pasta "Fronteiras (n)" da operação (só com GUI)."""
    try:
        import FreeCAD as App  # type: ignore
    except Exception:
        return
    if not getattr(App, "GuiUp", False) or operation is None:
        return
    doc = getattr(operation, "Document", None)
    if doc is None:
        return
    if not hasattr(operation, BOUNDARY_GROUP_PROP):
        try:
            operation.addProperty("App::PropertyLink", BOUNDARY_GROUP_PROP, "Fcam",
                                  "Pasta com as fronteiras de usinagem (árvore)")
            operation.setPropertyStatus(BOUNDARY_GROUP_PROP, ["Hidden"])
        except Exception:
            return
    vis = _remove_folder(doc, operation)
    entries = boundary_entries(operation)
    if not entries:
        return
    from . import viewport as vp
    try:
        from . import preferences as prefs
        default_visible = prefs.get_bool("ShowToolpathBoundary")
    except Exception:
        default_visible = False
    folder = doc.addObject("App::DocumentObjectGroup", _FOLDER_PREFIX)
    folder.Label = f"Fronteiras ({len(entries)})"
    for entry in entries:
        shape = vp.boundary_shape(doc, entry["refs"], _tool_side(entry))
        if shape is None:
            continue
        item = doc.addObject("Part::FeaturePython", _ITEM_PREFIX)
        BoundaryItem(item)
        if getattr(item, "ViewObject", None) is not None:
            BoundaryItemViewProvider(item.ViewObject)
        item.FcamOperation = operation
        item.FcamGroup = str(entry["group"])
        item.FcamIndex = int(entry["index"])
        item.Label = _entry_text(doc, entry)
        item.Shape = shape
        vp._set_view_style(item, (0.85, 0.12, 0.62), 3.0)
        try:
            item.ViewObject.Visibility = vis.get((str(entry["group"]), int(entry["index"])), default_visible)
        except Exception:
            pass
        folder.addObject(item)
    try:
        setattr(operation, BOUNDARY_GROUP_PROP, folder)
    except Exception:
        pass


# ------------------------------------------------------------ edição
def _write_entry(operation: Any, group: str, index: int, side: str | None, offset: float,
                 new_refs: list[list[str]] | None) -> None:
    geo = operation.Proxy.get_geometry(operation)
    if not isinstance(geo, dict):
        geo = {}
    if group == "primary":
        groups = geo.get("adaptive_contours")
        if not isinstance(groups, list) or not groups:
            contour = geo.get("contour") if isinstance(geo.get("contour"), dict) else {}
            groups = [{"refs": _norm_refs(contour.get("refs")), "side": "inside", "offset": 0.0}]
        g = groups[index]
        if side in ("inside", "outside"):
            g["side"] = side
        g["offset"] = float(offset)
        if new_refs:
            g["refs"] = new_refs
        geo["adaptive_contours"] = groups
        contour = geo.get("contour") if isinstance(geo.get("contour"), dict) else {}
        all_refs: list[list[str]] = []
        for gg in groups:
            for r in _norm_refs(gg.get("refs")):
                if r not in all_refs:
                    all_refs.append(r)
        contour["refs"] = all_refs
        geo["contour"] = contour
    elif group == "check":
        block = geo.get("check") if isinstance(geo.get("check"), dict) else {"refs": []}
        groups = block.get("groups") if isinstance(block.get("groups"), list) and block.get("groups") else \
            [{"refs": _norm_refs(block.get("refs")), "side": "inside", "offset": 0.0}]
        g = groups[index]
        if side in ("inside", "outside"):
            g["side"] = side
        g["offset"] = float(offset)
        if new_refs:
            g["refs"] = new_refs
        block["groups"] = groups
        all_refs = []
        for gg in groups:
            for r in _norm_refs(gg.get("refs")):
                if r not in all_refs:
                    all_refs.append(r)
        block["refs"] = all_refs
        geo["check"] = block
    elif group == "face_boundary" and new_refs:
        contour = geo.get("contour") if isinstance(geo.get("contour"), dict) else {}
        contour["refs"] = new_refs
        geo["contour"] = contour
    elif new_refs:
        block = geo.get(group) if isinstance(geo.get(group), dict) else {}
        block["refs"] = new_refs
        geo[group] = block
    operation.Proxy.set_geometry(operation, geo)


def _recalculate(operation: Any) -> None:
    from .toolpath.generate import generate_operation
    from . import viewport as vp
    res = generate_operation(operation)
    if res.get("ok"):
        vp.show_toolpath(operation, res.get("moves", []), origin=res.get("origin"),
                         boundaries=res.get("boundaries"), boundary_z=res.get("boundary_z"))
    else:
        vp.clear_toolpath(operation)
        refresh_boundary_folder(operation)
        try:
            from . import ui_messages as _uimsg
            _uimsg.warning(None, "A trajetória não foi gerada", str(res.get("error", "Falha ao gerar.")))
        except Exception:
            pass
    try:
        operation.Document.recompute()
    except Exception:
        pass


def edit_boundary_item(item: Any) -> None:
    """Janelinha do duplo clique: Lado, Offset adicional e Trocar geometria…"""
    try:
        from PySide6 import QtWidgets  # type: ignore
    except Exception:
        from PySide2 import QtWidgets  # type: ignore
    import FreeCADGui as Gui  # type: ignore
    from . import operation_params as op
    from .opeditor.common import CHECK_SIDE_LABELS
    from .face_picker import pick_multi_nonmodal

    operation = getattr(item, "FcamOperation", None)
    if operation is None:
        return
    group = str(getattr(item, "FcamGroup", "") or "")
    index = int(getattr(item, "FcamIndex", 0) or 0)
    entry = next((e for e in boundary_entries(operation)
                  if e["group"] == group and int(e["index"]) == index), None)
    if entry is None:
        return
    has_side = entry.get("side") in ("inside", "outside") and group in ("primary", "check")
    dlg = QtWidgets.QDialog(Gui.getMainWindow())
    dlg.setWindowTitle(f"{entry['label']} — {getattr(operation, 'Label', '')}")
    form = QtWidgets.QFormLayout(dlg)
    info = QtWidgets.QLabel(_entry_text(operation.Document, entry).split(" — ", 1)[-1])
    info.setWordWrap(True)
    form.addRow("Geometria:", info)
    side_combo = None
    off_spin = None
    if has_side:
        side_combo = QtWidgets.QComboBox()
        labels = CHECK_SIDE_LABELS if group == "check" else op.BOUNDARY_SIDES
        for key, label in labels.items():
            side_combo.addItem(label, key)
        side_combo.setCurrentIndex(max(0, side_combo.findData(entry["side"])))
        form.addRow("Lado:", side_combo)
        off_spin = QtWidgets.QDoubleSpinBox()
        off_spin.setRange(-100.0, 100.0)
        off_spin.setDecimals(2)
        off_spin.setSingleStep(0.1)
        off_spin.setSuffix(" mm")
        off_spin.setValue(float(entry.get("offset", 0.0) or 0.0))
        off_spin.setToolTip("Offset adicional desta fronteira (mm): positivo afasta a ferramenta "
                            "da linha para o lado escolhido; negativo aproxima/ultrapassa.")
        form.addRow("Offset adicional:", off_spin)
    btns = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
    swap_btn = btns.addButton("Trocar geometria…", QtWidgets.QDialogButtonBox.ActionRole)
    swap = {"on": False}
    swap_btn.clicked.connect(lambda: (swap.__setitem__("on", True), dlg.accept()))
    btns.accepted.connect(dlg.accept)
    btns.rejected.connect(dlg.reject)
    form.addRow(btns)
    if dlg.exec_() != QtWidgets.QDialog.Accepted:
        return
    side = str(side_combo.currentData()) if side_combo is not None else None
    offset = float(off_spin.value()) if off_spin is not None else float(entry.get("offset", 0.0) or 0.0)
    new_refs: list[list[str]] | None = None
    if swap["on"]:
        res = pick_multi_nonmodal(operation.Document, Gui, mode="contour",
                                  title=f"Trocar {entry['label']}",
                                  hint="Clique nas arestas do novo contorno (Ctrl+clique), numa face ou "
                                       "no sketch e depois em Concluir seleção.")
        if not res or not res.get("refs"):
            return
        new_refs = _norm_refs(res.get("refs"))
    _write_entry(operation, group, index, side, offset, new_refs)
    _recalculate(operation)
