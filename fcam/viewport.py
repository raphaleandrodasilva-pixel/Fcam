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
import math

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
            linked = getattr(operation, "PreviewGroup", None)
            if linked is not None and (linked is group or
                                       str(getattr(linked, "Name", "")) == str(getattr(group, "Name", ""))):
                operation.PreviewGroup = None
        except Exception:
            pass
    remove_objs = list(entry.get("objects", []) or [])
    if group is not None:
        try:
            remove_objs.extend(list(getattr(group, "Group", []) or []))
        except Exception:
            pass
    seen: set[str] = set()
    for obj in remove_objs:
        try:
            name = str(getattr(obj, "Name", "") or "")
            if name and name not in seen:
                seen.add(name)
                if doc.getObject(name) is not None:
                    doc.removeObject(name)
        except Exception:
            pass
    if group is not None:
        try:
            gname = str(getattr(group, "Name", "") or "")
            if gname and doc.getObject(gname) is not None:
                doc.removeObject(gname)
        except Exception:
            pass
    try:
        if operation is not None:
            linked = getattr(operation, "PreviewGroup", None)
            if linked is not None and str(getattr(linked, "Name", "")) == str(getattr(group, "Name", "")):
                operation.PreviewGroup = None
    except Exception:
        pass


_CLEANING_PREVIEWS = False


def _cleanup_orphan_previews(doc: Any) -> None:
    """Remove pastas Trajetória que não estão ligadas a nenhuma operação.

    Limpa duplicatas criadas por versões anteriores (quando a remoção da
    prévia antiga falhava) sem tocar nas prévias válidas de outras operações.
    """
    global _CLEANING_PREVIEWS
    if _CLEANING_PREVIEWS or doc is None:
        return
    _CLEANING_PREVIEWS = True
    try:
        referenced = set()
        for obj in list(doc.Objects):
            try:
                preview = getattr(obj, "PreviewGroup", None)
                if preview is not None:
                    referenced.add(preview.Name)
            except Exception:
                pass
        for obj in list(doc.Objects):
            try:
                if str(getattr(obj, "TypeId", "")) != "App::DocumentObjectGroup":
                    continue
                label = str(getattr(obj, "Label", ""))
                if not (label.startswith("Trajetória") or label.startswith("Trajetoria")):
                    continue
                if obj.Name in referenced:
                    continue
                for child in list(getattr(obj, "Group", []) or []):
                    cname = str(getattr(child, "Name", "") or "")
                    if cname and doc.getObject(cname) is not None:
                        doc.removeObject(cname)
                oname = str(getattr(obj, "Name", "") or "")
                if oname and doc.getObject(oname) is not None:
                    doc.removeObject(oname)
            except Exception:
                continue
    except Exception:
        pass
    finally:
        _CLEANING_PREVIEWS = False


def schedule_orphan_preview_cleanup(doc: Any) -> None:
    """Agenda a limpeza de pastas Trajetória órfãs após operações nativas da árvore."""
    if doc is None:
        return
    try:
        from PySide6 import QtCore  # type: ignore
    except Exception:
        try:
            from PySide2 import QtCore  # type: ignore
        except Exception:
            try:
                _cleanup_orphan_previews(doc)
            except Exception:
                pass
            return
    try:
        QtCore.QTimer.singleShot(0, lambda d=doc: _cleanup_orphan_previews(d))
    except Exception:
        try:
            _cleanup_orphan_previews(doc)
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


def _add_contour_indicator(doc: Any, group: Any, operation: Any, moves: list[dict[str, Any]],
                           ox: float, oy: float, oz: float, Part: Any, camdoc: Any,
                           created: list[Any]) -> None:
    """Desenha setas de sentido, lado da ferramenta e início/fim de contorno no viewport."""
    kind = str(getattr(operation, "Kind", "") or "")
    if kind not in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot", "mill_pocket_2d",
                    "mill_adaptive", "mill_trace", "mill_engrave", "wire_contour",
                    "wire_nocore", "wire_taper", "wire_4axis"):
        return
    cut_types = {"cut", "ramp", "lead_in", "lead_out"}
    # Agrupa sequências contínuas de corte em cadeias XYZ globais.
    chains: list[list[tuple[float, float, float]]] = []
    cur: list[tuple[float, float, float]] = []
    prev_pt: tuple[float, float, float] | None = None
    for mv in moves or []:
        try:
            pt = (float(mv.get("x", 0.0)) + ox, float(mv.get("y", 0.0)) + oy,
                  float(mv.get("z", 0.0)) + oz)
        except Exception:
            continue
        mtype = str(mv.get("type", "cut"))
        if mtype in cut_types:
            if not cur:
                if prev_pt is not None:
                    cur.append(prev_pt)
            if cur and (abs(cur[-1][0] - pt[0]) + abs(cur[-1][1] - pt[1]) + abs(cur[-1][2] - pt[2])) > 1e-7:
                cur.append(pt)
            elif not cur:
                cur.append(pt)
        else:
            if len(cur) >= 2:
                chains.append(cur)
            cur = []
        prev_pt = pt
    if len(cur) >= 2:
        chains.append(cur)
    if not chains:
        return
    # Parâmetros de lado/sentido e raio da ferramenta.
    try:
        from . import operation_params as _opp
        params = _opp.merge_parameters(operation.Proxy.get_parameters(operation))
    except Exception:
        params = {}
    geom = params.get("geometry", {}) if isinstance(params, dict) else {}
    side = str(geom.get("side", "outside") or "outside")
    if kind in ("mill_pocket_2d", "mill_adaptive"):
        side = str(geom.get("boundary_side", "inside") or "inside")
    try:
        tool_obj = getattr(operation, "Tool", None)
        tool_data = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
        tool_radius = max(0.1, float(tool_data.get("diameter", 6.0) or 6.0) / 2.0)
    except Exception:
        tool_radius = 3.0

    # 1) Setas indicando o sentido de corte ao longo das cadeias.
    arrow_edges: list[Any] = []
    spacing = max(8.0, min(25.0, tool_radius * 4.0))
    for chain in chains:
        seg_lengths: list[float] = []
        total = 0.0
        for a, b in zip(chain[:-1], chain[1:]):
            L = math.sqrt((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2)
            seg_lengths.append(L)
            total += L
        if total <= 1e-6:
            continue
        n_arrows = max(1, int(total // spacing))
        step = total / (n_arrows + 1)
        targets = [step * (i + 1) for i in range(n_arrows)]
        acc = 0.0
        ti = 0
        for idx, ((a, b), L) in enumerate(zip(zip(chain[:-1], chain[1:]), seg_lengths)):
            if L <= 1e-9:
                continue
            while ti < len(targets) and targets[ti] <= acc + L + 1e-9:
                t = max(0.0, min(1.0, (targets[ti] - acc) / L))
                px = a[0] + (b[0] - a[0]) * t
                py = a[1] + (b[1] - a[1]) * t
                pz = a[2] + (b[2] - a[2]) * t
                dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
                hl = math.hypot(dx, dy)
                if hl > 1e-9:
                    ux, uy = dx / hl, dy / hl
                    size = max(1.4, min(3.2, tool_radius * 0.45))
                    # duas barbas do chevron em XY
                    for ang_deg in (150.0, -150.0):
                        arad = math.radians(ang_deg)
                        ca2, sa2 = math.cos(arad), math.sin(arad)
                        bx = px + (ux * ca2 - uy * sa2) * size
                        by = py + (uy * ca2 + ux * sa2) * size
                        arrow_edges.append(Part.makeLine(App.Vector(px, py, pz), App.Vector(bx, by, pz)))
                ti += 1
            acc += L
    if arrow_edges:
        try:
            ashape = Part.makeCompound(arrow_edges)
        except Exception:
            ashape = Part.Compound(arrow_edges)
        aobj = doc.addObject("Part::Feature", "FcamPreviewArrows")
        aobj.Label = camdoc._unique_plain_label(doc, "Sentido de corte")
        aobj.Shape = ashape
        try:
            if not hasattr(aobj, "FcamInvertDirection"):
                aobj.addProperty("App::PropertyBool", "FcamInvertDirection", "Fcam",
                                 "Clique na seta no viewport para inverter o sentido do contorno")
            aobj.FcamInvertDirection = True
        except Exception:
            pass
        _set_view_style(aobj, (1.0, 0.42, 0.0), 3.4)
        group.addObject(aobj)
        created.append(aobj)

    # 2) Linha do lado da ferramenta (fora = lado direito do percurso; dentro = esquerdo).
    side_edges: list[Any] = []
    if side in ("outside", "inside", "center", "on"):
        offset = tool_radius if side != "center" and side != "on" else 0.0
        sign = 1.0 if side == "outside" else (-1.0 if side == "inside" else 1.0)
        for chain in chains:
            prev_off: tuple[float, float, float] | None = None
            for a, b in zip(chain[:-1], chain[1:]):
                dx, dy = b[0] - a[0], b[1] - a[1]
                L = math.hypot(dx, dy)
                if L <= 1e-9:
                    continue
                # normal à direita do sentido de corte
                nx, ny = dy / L, -dx / L
                da = (a[0] + nx * offset * sign, a[1] + ny * offset * sign, a[2])
                db = (b[0] + nx * offset * sign, b[1] + ny * offset * sign, b[2])
                if prev_off is not None and (abs(prev_off[0] - da[0]) + abs(prev_off[1] - da[1])) > 1e-6:
                    side_edges.append(Part.makeLine(App.Vector(*prev_off), App.Vector(*da)))
                if offset >= 0.0:
                    side_edges.append(Part.makeLine(App.Vector(*da), App.Vector(*db)))
                prev_off = db
    if side_edges:
        try:
            sshape = Part.makeCompound(side_edges)
        except Exception:
            sshape = Part.Compound(side_edges)
        sobj = doc.addObject("Part::Feature", "FcamPreviewSide")
        sobj.Label = camdoc._unique_plain_label(
            doc, "Lado da ferramenta (" + ("fora" if side in ("outside", "center", "on") else "dentro") + ")"
        )
        sobj.Shape = sshape
        _set_view_style(sobj, (0.90, 0.55, 0.05) if side == "outside" else (0.05, 0.62, 0.35), 2.2)
        group.addObject(sobj)
        created.append(sobj)

    # 3) Início/fim explícitos em contornos abertos.
    main_chain = max(chains, key=lambda c: sum(
        math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(c[:-1], c[1:])
    ))
    if main_chain and math.hypot(main_chain[0][0] - main_chain[-1][0],
                                 main_chain[0][1] - main_chain[-1][1]) > 1e-3:
        mark_edges: list[Any] = []
        for pt, color, label_name in (
            (main_chain[0], (0.05, 0.70, 0.35), "Início do contorno"),
            (main_chain[-1], (0.92, 0.10, 0.10), "Fim do contorno"),
        ):
            rr = max(0.8, min(2.5, tool_radius * 0.35))
            for ang0, ang1 in ((0.0, math.pi / 2), (math.pi, 3 * math.pi / 2)):
                p0 = App.Vector(pt[0] + rr * math.cos(ang0), pt[1] + rr * math.sin(ang0), pt[2])
                p1 = App.Vector(pt[0] + rr * math.cos(ang1), pt[1] + rr * math.sin(ang1), pt[2])
                mark_edges.append(Part.makeLine(p0, p1))
            mark_edges.append(Part.makeLine(App.Vector(pt[0] - rr * 1.6, pt[1], pt[2]),
                                            App.Vector(pt[0] + rr * 1.6, pt[1], pt[2])))
            mark_edges.append(Part.makeLine(App.Vector(pt[0], pt[1] - rr * 1.6, pt[2]),
                                            App.Vector(pt[0], pt[1] + rr * 1.6, pt[2])))
            try:
                mshape = Part.makeCompound(mark_edges)
            except Exception:
                mshape = Part.Compound(mark_edges)
            mobj = doc.addObject("Part::Feature", "FcamPreviewContourMarker")
            mobj.Label = camdoc._unique_plain_label(doc, label_name)
            mobj.Shape = mshape
            _set_view_style(mobj, color, 2.8)
            group.addObject(mobj)
            created.append(mobj)
            mark_edges = []


def show_toolpath(operation: Any, moves: list[dict[str, Any]] | None = None,
                  origin: Any | None = None, boundaries: Any | None = None,
                  boundary_z: float | None = None,
                  corner_marks: Any | None = None,
                  refresh_boundaries: bool = True) -> bool:
    """Cria/substitui a prévia nativa da trajetória, aninhada na operação.

    ``refresh_boundaries``: refaz também a pasta "Fronteiras" (após calcular).
    """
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
            from . import preferences as _prefs

            show_boundary = _prefs.get_bool("ShowToolpathBoundary")
        except Exception:
            show_boundary = False
        try:
            bz = float(boundary_z) if boundary_z is not None else 0.0
            if show_boundary and isinstance(boundaries, (list, tuple)):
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
        # Indicador visual de lado e sentido de corte em contornos/operações 2D.
        try:
            _add_contour_indicator(doc, group, operation, moves, ox, oy, oz, Part, camdoc, created)
        except Exception:
            pass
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
        if refresh_boundaries:
            try:
                from .boundary_items import refresh_boundary_folder
                refresh_boundary_folder(operation)
            except Exception:
                pass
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
        refresh_boundaries=False,
    )


_HIGHLIGHT_NAME = "FcamBoundaryHighlight"


def clear_boundary_highlight(doc: Any) -> None:
    """Remove o contorno rosa temporário da fronteira clicada na lista."""
    if doc is None:
        return
    try:
        for obj in list(doc.Objects):
            if str(getattr(obj, "Name", "")).startswith(_HIGHLIGHT_NAME):
                doc.removeObject(obj.Name)
    except Exception:
        pass


def _side_arrow_edges(edges: list[Any], tool_side: str) -> list[Any]:
    """Setas no contorno apontando para o lado da ferramenta.

    ``tool_side`` = "inside" (ferramenta dentro da área fechada pelos laços) ou
    "outside". A área é par/ímpar entre os laços (face com furo, sketch com
    laços aninhados).
    """
    try:
        import FreeCAD as App  # type: ignore
        import Part  # type: ignore
    except Exception:
        return []
    wires: list[Any] = []
    try:
        # sortEdges agrupa as arestas em cadeias conectadas (uma por laço).
        for grp in Part.sortEdges([e.copy() for e in edges]):
            try:
                wires.append(Part.Wire(grp))
            except Exception:
                continue
    except Exception:
        wires = []
    if not wires:
        try:
            wires = list(Part.Compound([e.copy() for e in edges]).Wires) or []
        except Exception:
            wires = []
    loops: list[list[tuple[float, float]]] = []
    closed_wires: list[Any] = []
    for w in wires:
        try:
            if not w.isClosed():
                continue
            pts = [(float(v.x), float(v.y)) for v in w.discretize(Deflection=0.2)]
        except Exception:
            continue
        if len(pts) >= 3:
            loops.append(pts)
            closed_wires.append(w)
    if not loops:
        return []

    def inside_count(x: float, y: float) -> int:
        n = 0
        for lp in loops:
            c = False
            m = len(lp)
            for i in range(m):
                (ax, ay), (bx, by) = lp[i], lp[(i + 1) % m]
                if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                    c = not c
            n += int(c)
        return n

    xs = [p[0] for lp in loops for p in lp]
    ys = [p[1] for lp in loops for p in lp]
    diag = math.hypot(max(xs) - min(xs), max(ys) - min(ys))
    size = max(2.0, min(8.0, diag * 0.06))
    out: list[Any] = []
    for w in closed_wires:
        try:
            length = float(w.Length)
        except Exception:
            continue
        n_arrows = max(2, min(8, int(length // (size * 6.0)) or 2))
        for k in range(n_arrows):
            try:
                pt = w.discretize(Number=n_arrows * 4 + 1)[k * 4 + 2]
                pts = w.discretize(Number=n_arrows * 40 + 1)
                j = min(range(len(pts)), key=lambda i: (pts[i] - pt).Length)
                a = pts[max(0, j - 1)]
                b = pts[min(len(pts) - 1, j + 1)]
            except Exception:
                continue
            tx, ty = b.x - a.x, b.y - a.y
            tl = math.hypot(tx, ty)
            if tl < 1e-9:
                continue
            nx, ny = -ty / tl, tx / tl
            eps = max(0.05, size * 0.1)
            in_area = inside_count(pt.x + nx * eps, pt.y + ny * eps) % 2 == 1
            want_in = tool_side != "outside"
            if in_area != want_in:
                nx, ny = -nx, -ny
            z = pt.z
            tip = App.Vector(pt.x + nx * size, pt.y + ny * size, z)
            base = App.Vector(pt.x, pt.y, z)
            out.append(Part.makeLine(base, tip))
            for ang in (150.0, -150.0):
                r = math.radians(ang)
                bx = tip.x + (nx * math.cos(r) - ny * math.sin(r)) * size * 0.4
                by = tip.y + (ny * math.cos(r) + nx * math.sin(r)) * size * 0.4
                out.append(Part.makeLine(tip, App.Vector(bx, by, z)))
    return out


_POINT_MARK_NAME = "FcamPointMarker"


def clear_point_markers(doc: Any) -> None:
    """Remove as marcas temporárias de ponto de entrada/saída/pré-furo."""
    if doc is None:
        return
    try:
        for obj in list(doc.Objects):
            if str(getattr(obj, "Name", "")).startswith(_POINT_MARK_NAME):
                doc.removeObject(obj.Name)
    except Exception:
        pass


def show_point_markers(doc: Any, points: list[tuple[tuple[float, float, float], float, str]]) -> None:
    """Marca no 3D pontos (coordenadas globais): círculo do diâmetro da
    ferramenta, cruz e linha vertical acima. ``points`` = [(xyz, raio, papel)],
    papel "entry" (verde) ou "exit" (vermelho)."""
    clear_point_markers(doc)
    if doc is None or not points:
        return
    try:
        import FreeCAD as App  # type: ignore
        import Part  # type: ignore
    except Exception:
        return
    for (x, y, z), radius, role in points:
        try:
            r = max(1.0, float(radius))
            c = App.Vector(float(x), float(y), float(z))
            edges = [Part.makeCircle(r, c, App.Vector(0, 0, 1))]
            edges.append(Part.makeLine(App.Vector(x - r * 1.5, y, z), App.Vector(x + r * 1.5, y, z)))
            edges.append(Part.makeLine(App.Vector(x, y - r * 1.5, z), App.Vector(x, y + r * 1.5, z)))
            edges.append(Part.makeLine(c, App.Vector(x, y, z + max(15.0, r * 4.0))))
            obj = doc.addObject("Part::Feature", _POINT_MARK_NAME)
            obj.Label = "Ponto de entrada (marca)" if role == "entry" else "Ponto de saída (marca)"
            obj.Shape = Part.makeCompound(edges)
            _set_view_style(obj, (0.05, 0.70, 0.35) if role == "entry" else (0.92, 0.10, 0.10), 3.0)
            for prop, val in (("ShowInTree", False), ("Selectable", False)):
                try:
                    setattr(obj.ViewObject, prop, val)
                except Exception:
                    pass
        except Exception:
            continue


def boundary_shape(doc: Any, refs: list[list[str]], tool_side: str | None = None) -> Any:
    """Compound com as arestas das refs (contorno da face, arestas, sketch) e,
    se ``tool_side`` ("inside"/"outside"), as setas do lado da ferramenta."""
    try:
        import Part  # type: ignore
    except Exception:
        return None
    if doc is None:
        return None
    edges: list[Any] = []
    for ref in refs or []:
        try:
            obj = doc.getObject(str(ref[0]))
            if obj is None:
                continue
            sub = str(ref[1] or "")
            # Sketch/objeto inteiro: sub vazio ou o marcador "Sketch".
            whole = (not sub) or not (sub.startswith("Face") or sub.startswith("Edge")
                                       or sub.startswith("Vertex"))
            shape = getattr(obj, "Shape", None) if whole else obj.getSubObject(sub)
            if shape is None:
                continue
            if sub.startswith("Face"):
                for w in shape.Wires:
                    edges.extend(w.Edges)
            else:
                edges.extend(shape.Edges)
        except Exception:
            continue
    if not edges:
        return None
    try:
        arrows = _side_arrow_edges(edges, tool_side) if tool_side in ("inside", "outside") else []
        return Part.makeCompound([e.copy() for e in edges] + arrows)
    except Exception:
        return None


def show_boundary_highlight(doc: Any, refs: list[list[str]], tool_side: str | None = None) -> bool:
    """Desenha em rosa (cor da fronteira) as arestas das refs, com setas para o
    lado da ferramenta. Troca o destaque anterior."""
    clear_boundary_highlight(doc)
    comp = boundary_shape(doc, refs, tool_side)
    if comp is None:
        return False
    try:
        hobj = doc.addObject("Part::Feature", _HIGHLIGHT_NAME)
        hobj.Label = "Fronteira (destaque)"
        hobj.Shape = comp
        _set_view_style(hobj, (0.85, 0.12, 0.62), 4.0)
        for prop, val in (("DisplayMode", "Wireframe"), ("ShowInTree", False), ("Selectable", False)):
            try:
                setattr(hobj.ViewObject, prop, val)
            except Exception:
                pass
    except Exception:
        return False
    return True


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
