"""Painel de operação de fresamento no padrão do Fusion.

Abas na ordem do Fusion: Ferramenta, Geometria, Alturas, Passes e Ligações.
Lead-in, lead-out e rampa ficam em Ligações, dentro da operação, com prévia
e resumo atualizados a cada alteração.
"""

from __future__ import annotations

import copy
import math
import time
from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from . import document as camdoc
from . import operation_params as op
from . import operations
from . import user_defaults
from . import viewport as viewport_preview
from .face_picker import pick_face_nonmodal, pick_point_nonmodal
from .icons import icon_path
from .library import shared_catalog
from .models import COOLANTS, MATERIALS, tool_category, tool_type_label
from .preview import ToolPreview
from .tool_manager import ToolManagerDialog, app_style, apply_dark_palette, style_all_combos
from .theme import style_combo
from . import ui_messages as _uimsg  # noqa: E402
from .toolpath import (
    auto_wall_refs, detect_holes, detect_same_diameter_holes, expand_chain_refs, generate_operation,
    operation_toolpath, resolve_chains, stock_context_for_setup,
)

MILLING_KINDS = [key for key, spec in operations.OP_TYPES.items() if spec.get("family") == "milling"]
LATHE_KINDS = [key for key, spec in operations.OP_TYPES.items() if spec.get("family") == "turning"]
WIRE_KINDS = [key for key, spec in operations.OP_TYPES.items() if spec.get("family") == "wire"]
SUPPORTED_KINDS = MILLING_KINDS + LATHE_KINDS + WIRE_KINDS
FAMILY_KINDS = {"milling": MILLING_KINDS, "turning": LATHE_KINDS, "wire": WIRE_KINDS}
FAMILY_DEFAULT_KIND = {"milling": operations.DEFAULT_OPERATION_KIND, "turning": "lathe_profile", "wire": "wire_contour"}
FAMILY_OPERATION_TYPE = {"milling": "Milling", "turning": "Turning", "wire": "Wire"}

EXTRA_GEOMETRY_GROUPS = {
    "cut_area": "Cut Area / Pocket Selection (área de corte)",
    "wall_geometry": "Wall Geometry (paredes)",
    "check": "Check / Avoid (evitar)",
    "trim_boundary": "Trim Boundary / Stock Contour (limite)",
}


# Operações com a lista de fronteiras em etapas (contorno + Dentro/Fora por
# contorno): Cavidade e Adaptive têm o mesmo diálogo, muda só o algoritmo.
BOUNDARY_LIST_KINDS = ("mill_adaptive", "mill_pocket_2d")


def uses_boundary_list(kind: str) -> bool:
    return str(kind) in BOUNDARY_LIST_KINDS


def extra_groups_for_kind(kind: str) -> list[str]:
    if str(kind).startswith("wire_"):
        return ["check", "trim_boundary"]
    if uses_boundary_list(kind):
        # Fusion 2D Adaptive/Pocket: uma única seleção de geometria (Pocket/Contour)
        # com lado definido no painel + regiões a evitar; sem combo de tipo.
        return ["check"]
    if kind in ("mill_face", "mill_pocket_2d", "mill_contour_2d",
                "mill_chamfer_2d", "mill_slot") or str(kind).startswith("mill_3d_"):
        return list(EXTRA_GEOMETRY_GROUPS)
    return []


MACHINING_EXTRA_KEYS = ("cut_area", "wall_geometry", "trim_boundary")

GEOMETRY_HELP_TEXTS = {
    "mill_face": (
        "Facear usa a fronteira do bruto (caixa ou cilindro): reconhece automaticamente o topo do bruto até o topo "
        "do modelo. Para limitar a uma região, use \"Selecionar área a facear…\"; para proteger regiões, use "
        "Geometrias a evitar. Ajuste direção do passe, passo lateral, sobremetal axial e profundidades na aba Passes."
    ),
    "mill_pocket_2d": (
        "Cavidade 2D: mesmo fluxo do Adaptive — adicione cada contorno (face, sketch ou linhas do Draft) e defina "
        "Dentro ou Fora para ele. Dentro da área, furos internos viram ilhas protegidas; fora da área, o contorno é "
        "a ilha protegida e o bruto ao redor é usinado. Diferente do Adaptive, o caminho é por offsets; o sentido "
        "é sempre concordante (desbaste). Use Geometrias a evitar para regiões proibidas."
    ),
    "mill_adaptive": (
        "Adaptive 2D: escolha o tipo em Geometrias para usinar e selecione face, arestas ou contorno. Dentro da área, "
        "furos internos viram ilhas protegidas; fora da área, a face/contorno é a ilha protegida e o bruto ao redor é "
        "desbastado. Sentido fixo concordante (climb) para manter a carga constante. Use Geometrias a evitar "
        "(Check/Avoid) para regiões proibidas."
    ),
    "mill_contour_2d": (
        "Contorno 2D: selecione uma face (usa o contorno externo), um sketch fechado ou arestas de um laço fechado. "
        "O corte é feito no plano XY; topo e fundo vêm da aba Alturas."
    ),
    "mill_chamfer_2d": "Chamfer: selecione a face, o sketch fechado ou as arestas do contorno a chanfrar e defina o lado fora/dentro/sobre (mesma base do Contorno 2D).",
    "mill_slot": "Slot: selecione as arestas do canal (abertas ou fechadas) ou um sketch do canal.",
    "mill_bore": "Bore: selecione a face cilíndrica interna do furo; diâmetro e profundidades vêm da geometria. O passo helicoidal fica na aba Passes.",
    "mill_circle": "Circular: selecione a face cilíndrica ou aresta circular do furo/pino; diâmetro, modo e offset radial ficam na aba Passes.",
    "mill_thread": "Thread: selecione a face cilíndrica/aresta circular; modo, diâmetro, passo, entradas e profundidade ficam na aba Passes.",
    "mill_trace": "Trace: selecione arestas, cadeias abertas ou sketch da curva a seguir; o offset fica na aba Passes.",
    "mill_engrave": "Engrave: selecione arestas, cadeias ou sketch do desenho a gravar; profundidade, passes e largura ficam na aba Passes.",
    "mill_drill": "Furação: selecione faces cilíndricas de furos, faces planas com furos internos ou arestas circulares. Ajuste o filtro de diâmetro se precisar.",
}
for _k in ("mill_3d_parallel", "mill_3d_waterline", "mill_3d_roughing", "mill_3d_horizontal",
           "mill_3d_scallop", "mill_3d_pencil", "mill_3d_rest", "mill_3d_steep_shallow",
           "mill_3d_spiral", "mill_3d_radial", "mill_3d_ramp", "mill_3d_project", "mill_3d_pocket"):
    GEOMETRY_HELP_TEXTS[_k] = (
        "3D: selecione faces/arestas/sketch para a fronteira e use Geometrias para usinar e Geometrias a evitar "
        "(Check/Avoid) para conter o percurso."
    )
for _k in ("wire_contour", "wire_nocore", "wire_taper", "wire_4axis"):
    GEOMETRY_HELP_TEXTS[_k] = "Fio: selecione arestas/faces/sketch do contorno guia; o lado e o sentido definem o percurso do fio."


def machining_groups_for_kind(kind: str) -> list[str]:
    groups = extra_groups_for_kind(kind)
    return [key for key in MACHINING_EXTRA_KEYS if key in groups]


def avoid_groups_for_kind(kind: str) -> list[str]:
    return ["check"] if "check" in extra_groups_for_kind(kind) else []


def supports_extra_geometry(kind: str) -> bool:
    return bool(extra_groups_for_kind(kind))


ENTRY_DESCENTS: dict[str, str] = {
    "plunge": "Mergulho reto (plunge)",
    "ramp": "Rampa (zigue-zague)",
}

POINT_MODES: dict[str, str] = {
    "auto": "Automático (pela estratégia)",
    "absolute": "Coordenada absoluta (X, Y, Z)",
    "point": "Ponto clicado no modelo",
}


class HeightsDiagram(QtWidgets.QWidget):
    """Diagrama vertical das alturas resolvidas (clearance → fundo)."""

    _ORDER = ("clearance", "retract", "feed", "top", "bottom")
    _COLORS = {
        "clearance": "#B77900",
        "retract": "#2F7FBF",
        "feed": "#0B84FF",
        "top": "#1B9E63",
        "bottom": "#D9690C",
    }

    def __init__(self, parent: QtWidgets.QWidget | None = None):
        super().__init__(parent)
        self._levels: dict[str, float] = {}
        self._ctx: dict[str, float] = {}
        self.setMinimumHeight(190)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

    def set_levels(self, levels: dict[str, float], ctx: dict[str, float]) -> None:
        self._levels = dict(levels or {})
        self._ctx = dict(ctx or {})
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        rect = QtCore.QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        bg = QtGui.QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QtGui.QColor("#FFFFFF"))
        bg.setColorAt(1.0, QtGui.QColor("#F1F5F9"))
        p.setPen(QtGui.QPen(QtGui.QColor("#D3DCE6"), 1.0))
        p.setBrush(QtGui.QBrush(bg))
        p.drawRoundedRect(rect, 8.0, 8.0)

        if not self._levels:
            p.setPen(QtGui.QColor("#64748B"))
            p.drawText(rect, QtCore.Qt.AlignCenter, "Sem alturas definidas")
            p.end()
            return

        left, right = rect.left() + 78.0, rect.right() - 60.0
        top, bottom = rect.top() + 12.0, rect.bottom() - 24.0
        stock_top = float(self._ctx.get("stock_top", 0.0))
        stock_bottom = float(self._ctx.get("stock_bottom", -10.0))
        model_top = float(self._ctx.get("model_top", stock_top))
        model_bottom = float(self._ctx.get("model_bottom", stock_bottom))
        values = list(self._levels.values()) + [stock_top, stock_bottom, model_top, model_bottom]
        z_max = max(values) + 1.0
        z_min = min(values) - 1.0
        span = max(z_max - z_min, 1e-6)

        def y(z: float) -> float:
            return bottom - (z - z_min) / span * (bottom - top)

        # Faixa do estoque (azul) e do modelo (verde)
        stock_rect = QtCore.QRectF(left, y(stock_top), right - left, max(1.0, y(stock_bottom) - y(stock_top)))
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(11, 132, 255, 20))
        p.drawRoundedRect(stock_rect, 4, 4)
        model_rect = QtCore.QRectF(left + 8, y(model_top), right - left - 16, max(1.0, y(model_bottom) - y(model_top)))
        p.setBrush(QtGui.QColor(27, 158, 99, 22))
        p.drawRoundedRect(model_rect, 4, 4)

        # Posições dos rótulos: garante espaçamento mínimo de 15 px para
        # alturas próximas (ex.: entrada 1 mm e topo 0 mm) não se sobreporem.
        keys = [k for k in self._ORDER if k in self._levels]
        ordered = sorted(keys, key=lambda k: self._levels[k], reverse=True)
        label_y: dict[str, float] = {}
        previous = -1e9
        for key in ordered:
            ly = max(y(self._levels[key]), previous + 15.0)
            label_y[key] = min(ly, bottom + 2.0)
            previous = label_y[key]

        short_names = {"clearance": "Clearance", "retract": "Retração", "feed": "Entrada", "top": "Topo", "bottom": "Fundo"}
        for key in keys:
            z = self._levels[key]
            color = QtGui.QColor(self._COLORS[key])
            pen = QtGui.QPen(color, 2.0)
            if key in ("clearance", "retract", "feed"):
                pen.setStyle(QtCore.Qt.DashLine)
            p.setPen(pen)
            p.drawLine(QtCore.QPointF(left, y(z)), QtCore.QPointF(right, y(z)))
            ly = label_y[key]
            if abs(ly - y(z)) > 1.0:
                leader = QtGui.QPen(QtGui.QColor(color.red(), color.green(), color.blue(), 120), 1.0)
                p.setPen(leader)
                p.drawLine(QtCore.QPointF(left - 5, ly), QtCore.QPointF(left, y(z)))
            p.setPen(color)
            font = p.font()
            font.setPointSizeF(7.4)
            font.setBold(key in ("top", "bottom"))
            p.setFont(font)
            p.drawText(QtCore.QRectF(rect.left() + 6, ly - 8, left - rect.left() - 16, 16),
                       QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, short_names[key])
            p.setPen(QtGui.QColor("#1F2D3D"))
            font.setBold(False)
            font.setPointSizeF(7.2)
            p.setFont(font)
            p.drawText(QtCore.QRectF(right + 6, ly - 8, 54, 16), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, f"{z:.2f} mm")

        # Legenda das faixas
        font = p.font()
        font.setPointSizeF(6.6)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QtGui.QColor("#77889B"))
        p.drawText(QtCore.QRectF(rect.left() + 10, rect.bottom() - 20, rect.width() - 20, 16),
                   QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, "Faixa azul: estoque   ·   faixa verde: modelo")
        p.end()


class ContourSelectionBar(QtWidgets.QDialog):
    """Painel não modal de seleção de geometria no estilo Fusion/NX.

    Permite escolher contorno fechado, cadeia aberta (chain), face, sketch ou
    furo, mostra a lista do que foi selecionado e define o lado/limite do corte
    (fora/dentro/sobre o contorno) ou a fronteira 3D (dentro/centro/fora).
    """

    selectionChanged = QtCore.Signal(list)

    MODES = [
        ("all", "Automático (contorno, face, sketch)"),
        ("closed", "Contorno fechado (closed chain)"),
        ("open", "Cadeia aberta (open chain)"),
        ("face", "Face"),
        ("sketch", "Sketch"),
    ]

    def __init__(self, doc: Any, existing_refs: list[Any], parent: QtWidgets.QWidget | None = None,
                 freecad_gui: Any | None = None, *, title: str = "Selecionar no modelo",
                 hint: str | None = None, kind: str = "mill_contour_2d",
                 options: dict[str, Any] | None = None):
        super().__init__(None, QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint |
                         QtCore.Qt.WindowCloseButtonHint | QtCore.Qt.WindowStaysOnTopHint)
        self._doc = doc
        self._gui = freecad_gui
        self._kind = str(kind or "mill_contour_2d")
        self._options = dict(options or {})
        self._last_raw_key: tuple | None = None
        self._last_rows: list[dict[str, Any]] = []
        self._kept_refs: list[list[str]] = []
        self._last_emitted: list[list[str]] = []

        self.setWindowTitle(f"FCam — {title}")
        self.setWindowIcon(QtGui.QIcon(icon_path("mill_contour")))
        self.setStyleSheet(app_style())
        apply_dark_palette(self)
        self.resize(560, 410)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        header = QtWidgets.QHBoxLayout()
        header.setSpacing(8)
        icon_lbl = QtWidgets.QLabel()
        try:
            icon_lbl.setPixmap(QtGui.QIcon(icon_path("mill_contour")).pixmap(22, 22))
        except Exception:
            pass
        header.addWidget(icon_lbl)
        title_label = QtWidgets.QLabel(title)
        title_label.setObjectName("Title")
        title_label.setStyleSheet("font-size: 15px; font-weight: 700;")
        header.addWidget(title_label)
        header.addStretch(1)
        layout.addLayout(header)

        group = QtWidgets.QGroupBox("Geometria")
        g_layout = QtWidgets.QVBoxLayout(group)
        g_layout.setContentsMargins(10, 10, 10, 10)
        g_layout.setSpacing(6)
        self.select_label = QtWidgets.QLabel("☑ Selecionar objeto (0)")
        self.select_label.setStyleSheet(
            "background:#E8F2FF; color:#0B55A8; border:1px solid #B9D5F5;"
            " border-radius:4px; padding:4px 8px; font-weight:700;"
        )
        g_layout.addWidget(self.select_label)

        grid = QtWidgets.QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(5)
        row = 0
        grid.addWidget(QtWidgets.QLabel("Tipo de seleção"), row, 0)
        self.mode_combo = QtWidgets.QComboBox()
        if self._kind == "mill_drill":
            self.mode_combo.addItem("Automático (faces, furos, arestas)", "all")
            self.mode_combo.addItem("Face / furo", "face")
            self.mode_combo.addItem("Aresta circular", "edge")
        else:
            for key, label in self.MODES:
                self.mode_combo.addItem(label, key)
            pre_mode = str(self._options.get("selection_mode", "all") or "all")
            if pre_mode:
                self._set_combo(self.mode_combo, pre_mode)
        self.mode_combo.currentIndexChanged.connect(lambda _i: self._poll(force=True))
        grid.addWidget(self.mode_combo, row, 1, 1, 3)
        row += 1
        # O grupo é escolhido no painel de operação (cartões “Geometrias para
        # usinar” / “Geometrias a evitar”); o seletor só escolhe a geometria.
        self._group_refs = dict(self._options.get("group_refs") or {})
        self.target_combo = None
        self.auto_walls_check = None
        # Os parâmetros da operação (lado, sentido, boundary, fronteira,
        # posição da ferramenta) ficam somente no painel; o seletor escolhe
        # apenas a geometria e o tipo/filtro de seleção.
        self.side_combo = None
        self.direction_combo = None
        self.boundary_side_combo = None
        self.boundary_mode_combo = None
        self.tool_position_combo = None
        grid.setColumnStretch(1, 1)
        g_layout.addLayout(grid)

        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Conjunto", "Tipo", "Seleção", "Itens"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setMinimumHeight(110)
        self.table.setMaximumHeight(170)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QtWidgets.QHeaderView.Stretch)
        hdr.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeToContents)
        g_layout.addWidget(self.table)

        hint_text = hint or (
            "Selecione no viewport: cadeia fechada, cadeia aberta, face ou sketch. "
            "Use Ctrl para adicionar arestas/faces; escolha tipo, lado da boundary e sentido de corte acima."
        )
        hint_label = QtWidgets.QLabel(hint_text)
        hint_label.setObjectName("Muted")
        hint_label.setWordWrap(True)
        g_layout.addWidget(hint_label)
        layout.addWidget(group)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(8)
        self.clear_sel_btn = QtWidgets.QPushButton("Limpar seleção")
        self.clear_sel_btn.setObjectName("Flat")
        self.clear_sel_btn.setToolTip("Desmarcar os elementos selecionados no momento")
        self.clear_sel_btn.clicked.connect(self._clear_selection)
        buttons.addWidget(self.clear_sel_btn)
        buttons.addStretch(1)
        self.done_btn = QtWidgets.QPushButton("Concluir seleção")
        self.done_btn.setObjectName("Primary")
        self.done_btn.setIcon(QtGui.QIcon(icon_path("status_ok")))
        self.done_btn.clicked.connect(self.accept)
        buttons.addWidget(self.done_btn)
        cancel_btn = QtWidgets.QPushButton("Cancelar")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        layout.addLayout(buttons)

        style_all_combos(self)
        self._preload(existing_refs or [])
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._poll)
        self._timer.start()
        self._poll(force=True)

    @staticmethod
    def _set_combo(combo: QtWidgets.QComboBox, value: str) -> None:
        try:
            idx = combo.findData(str(value))
            if idx >= 0:
                combo.setCurrentIndex(idx)
        except Exception:
            pass

    def _clear_selection(self) -> None:
        if self._gui is not None:
            try:
                self._gui.Selection.clearSelection()
            except Exception:
                pass
        self._poll(force=True)

    def _preload(self, refs: list[Any]) -> None:
        if self._gui is None:
            return
        try:
            self._gui.Selection.clearSelection()
        except Exception:
            pass
        for ref in refs:
            try:
                obj = self._doc.getObject(str(ref[0]))
                if obj is not None:
                    self._gui.Selection.addSelection(obj, str(ref[1]))
            except Exception:
                pass

    def _raw_selected_refs(self) -> list[list[str]]:
        refs: list[list[str]] = []
        if self._gui is None:
            return refs
        try:
            selection = self._gui.Selection.getSelectionEx()
        except Exception:
            return refs
        for sel in selection:
            obj = sel.Object
            if camdoc._is_tool(obj) or camdoc._is_setup(obj) or camdoc._is_operation(obj) or camdoc._is_job(obj):
                continue
            if getattr(obj, "Shape", None) is None:
                continue
            if (str(getattr(obj, "Name", "")).startswith("FcamPreview")
                    or bool(getattr(obj, "FcamInvertDirection", False))):
                continue
            type_id = str(getattr(obj, "TypeId", ""))
            subs = [str(s) for s in (getattr(sel, "SubElementNames", []) or [])]
            if type_id.startswith("Sketcher::"):
                ref = [obj.Name, "Sketch"]
                if ref not in refs:
                    refs.append(ref)
                continue
            for sub in subs:
                if sub.startswith("Edge") or sub.startswith("Face"):
                    ref = [obj.Name, sub]
                    if ref not in refs:
                        refs.append(ref)
        return refs

    def _ref_label(self, refs: list[Any]) -> str:
        parts: list[str] = []
        for ref in refs:
            if not (isinstance(ref, (list, tuple)) and len(ref) == 2):
                continue
            obj = self._doc.getObject(str(ref[0])) if hasattr(self._doc, "getObject") else None
            name = str(getattr(obj, "Label", ref[0])) if obj is not None else str(ref[0])
            sub = str(ref[1])
            if sub == "Sketch":
                parts.append(name)
            else:
                parts.append(f"{name} · {sub}")
        if len(parts) > 3:
            return ", ".join(parts[:3]) + f" … (+{len(parts) - 3})"
        return ", ".join(parts)

    def _classify(self, raw_refs: list[list[str]], mode: str = "all") -> list[dict[str, Any]]:
        if not raw_refs:
            return []
        if self._kind == "mill_drill":
            try:
                holes = detect_holes(self._doc, raw_refs)
            except Exception:
                holes = []
            if holes:
                desc = ", ".join(
                    f"Ø{float(h.get('diameter', 0.0)):.2f}" for h in holes[:4]
                )
                more = f" … (+{len(holes) - 4})" if len(holes) > 4 else ""
                return [{
                    "kind": "hole", "type": "Furo", "label": desc + more,
                    "count": len(holes), "refs": [list(r) for r in raw_refs],
                }]
        faces: list[list[str]] = []
        sketches: list[list[str]] = []
        edges: list[list[str]] = []
        for ref in raw_refs:
            sub = str(ref[1])
            obj = self._doc.getObject(str(ref[0])) if hasattr(self._doc, "getObject") else None
            if sub == "Sketch" or str(getattr(obj, "TypeId", "")).startswith("Sketcher::"):
                sketches.append(ref)
            elif sub.startswith("Face"):
                faces.append(ref)
            elif sub.startswith("Edge"):
                edges.append(ref)
        rows: list[dict[str, Any]] = []
        if edges:
            try:
                # No filtro "Cadeia aberta" não expande uma aresta única em laço fechado.
                chains = resolve_chains(self._doc, edges, origin_z=0.0, expand=(mode != "open"))
            except Exception:
                chains = []
            if chains:
                for ch in chains:
                    ch_refs = [list(r) for r in (ch.get("refs") or [])]
                    closed = bool(ch.get("closed", False))
                    if ch.get("source") == "face":
                        tipo, kind = "Contorno da face", "closed"
                    else:
                        tipo = "Contorno fechado (cadeia)" if closed else "Cadeia aberta"
                        kind = "closed" if closed else "open"
                    count = len(ch_refs) or max(1, len(ch.get("points", [])) - 1)
                    rows.append({
                        "kind": kind, "type": tipo, "label": self._ref_label(ch_refs) or "Arestas selecionadas",
                        "count": count, "refs": ch_refs,
                    })
            else:
                for ref in edges:
                    rows.append({
                        "kind": "edge", "type": "Aresta", "label": self._ref_label([ref]),
                        "count": 1, "refs": [ref],
                    })
        for ref in faces:
            tipo = "Face"
            if self._kind == "mill_pocket_2d":
                tipo = "Face do fundo"
            elif self._kind == "mill_face":
                tipo = "Face da fronteira"
            elif self._kind == "mill_drill":
                tipo = "Face / furo"
            elif self._kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot") or self._kind.startswith("wire_"):
                tipo = "Face (contorno externo)"
            rows.append({"kind": "face", "type": tipo, "label": self._ref_label([ref]),
                         "count": 1, "refs": [ref]})
        for ref in sketches:
            rows.append({"kind": "sketch", "type": "Sketch", "label": self._ref_label([ref]),
                         "count": 1, "refs": [ref]})
        return rows

    def _filter_rows(self, rows: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
        if mode in ("all", "", None):
            return rows
        if mode == "face":
            return [r for r in rows if r["kind"] in ("face", "hole")]
        if mode == "sketch":
            return [r for r in rows if r["kind"] == "sketch"]
        if mode == "closed":
            return [r for r in rows if r["kind"] in ("closed", "sketch")]
        if mode == "open":
            return [r for r in rows if r["kind"] == "open"]
        if mode == "edge":
            return [r for r in rows if r["kind"] in ("closed", "open", "edge")]
        return rows

    def _poll(self, force: bool = False) -> None:
        raw = self._raw_selected_refs()
        key = tuple(tuple(r) for r in raw)
        mode = str(self.mode_combo.currentData() or "all")
        last_mode = getattr(self, "_last_mode", None)
        if force or key != self._last_raw_key or mode != last_mode:
            self._last_raw_key = key
            self._last_mode = mode
            self._last_rows = self._classify(raw, mode)
        rows = self._filter_rows(self._last_rows, mode)
        kept: list[list[str]] = []
        for row in rows:
            for ref in row.get("refs", []):
                if ref not in kept:
                    kept.append([str(ref[0]), str(ref[1])])
        self._kept_refs = kept
        self.select_label.setText(f"☑ Selecionar objeto ({len(raw)})")
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            vals = [str(i + 1), str(row["type"]), str(row["label"]), str(row["count"])]
            for j, val in enumerate(vals):
                item = QtWidgets.QTableWidgetItem(val)
                if j in (0, 3):
                    item.setTextAlignment(QtCore.Qt.AlignCenter)
                self.table.setItem(i, j, item)
        self.done_btn.setEnabled(bool(kept))
        self.clear_sel_btn.setEnabled(bool(raw))
        if kept != self._last_emitted:
            self._last_emitted = [list(r) for r in kept]
            try:
                self.selectionChanged.emit([list(r) for r in kept])
            except Exception:
                pass
        if raw and not kept and mode != "all":
            self.select_label.setToolTip("Os elementos selecionados não são do tipo escolhido no filtro.")
        else:
            self.select_label.setToolTip("")

    def selected_refs(self) -> list[list[str]]:
        if self._last_raw_key is None:
            self._poll(force=True)
        return [list(r) for r in self._kept_refs]

    def selected_result(self) -> dict[str, Any]:
        res: dict[str, Any] = {
            "refs": self.selected_refs(),
            "selection_mode": str(self.mode_combo.currentData() or "all"),
            "group": str(self._options.get("group", "primary") or "primary"),
        }
        if "auto_walls" in self._options:
            res["auto_walls"] = bool(self._options.get("auto_walls"))
        return res

    def accept(self) -> None:
        self._timer.stop()
        super().accept()

    def reject(self) -> None:
        self._timer.stop()
        super().reject()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._timer.stop()
        super().closeEvent(event)


class _PreviewProxy:
    def __init__(self, params: dict[str, Any], geometry: dict[str, Any]):
        self._params = copy.deepcopy(params)
        self._geometry = copy.deepcopy(geometry)

    def get_parameters(self, _operation: Any = None) -> dict[str, Any]:
        return copy.deepcopy(self._params)

    def get_geometry(self, _operation: Any = None) -> dict[str, Any]:
        return copy.deepcopy(self._geometry)

    def set_geometry(self, _operation: Any, geometry: dict[str, Any]) -> None:
        self._geometry = copy.deepcopy(geometry)


class _PreviewOperation:
    """Operação temporária em memória (não entra no documento) para a prévia."""

    def __init__(self, doc: Any, kind: str, setup: Any, tool: Any, params: dict[str, Any],
                 geometry: dict[str, Any], label: str, family: str):
        self.Document = doc
        self.Kind = kind
        self.Setup = setup
        self.Tool = tool
        self.Label = label or "Prévia"
        self.Name = "__FcamLivePreview__"
        self.Family = family
        self.FcamPreview = True   # prévia: sem verificação de ligações/colisão
        self.Proxy = _PreviewProxy(params, geometry)
        self.PreviewGroup = None
        self.ToolpathJson = "[]"
        self.Status = "Rascunho"
        self.StatusMessage = ""


class _ContourDirectionWidget(QtWidgets.QWidget):
    """Linha da lista de contornos com indicador de sentido clicável para inverter."""

    def __init__(self, text: str, item: Any, list_widget: Any, on_invert: Any, *, foreground: Any = None):
        super().__init__()
        self._item = item
        self._list = list_widget
        self._on_invert = on_invert
        self.setStyleSheet("background: transparent;")
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(4, 1, 4, 1)
        row.setSpacing(8)
        self.label = QtWidgets.QLabel(text)
        self.label.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        self.label.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Preferred)
        if foreground is not None:
            self.label.setStyleSheet(f"color:{foreground.name()};")
        row.addWidget(self.label, 1)
        self.invert_btn = QtWidgets.QToolButton()
        self.invert_btn.setToolButtonStyle(QtCore.Qt.ToolButtonTextOnly)
        self.invert_btn.setCursor(QtCore.Qt.PointingHandCursor)
        self.invert_btn.setStyleSheet(
            "QToolButton { color:#0B5FB8; background:#F2F7FD; border:1px solid #B9D4F3;"
            " border-radius:5px; padding:2px 8px; font-weight:700; font-size:11px; }"
            "QToolButton:hover { background:#DFECFB; border-color:#7FB2EE; }"
        )
        self.invert_btn.clicked.connect(self._on_invert_clicked)
        row.addWidget(self.invert_btn)

    def set_direction(self, cw: bool, side_label: str, direction_label: str) -> None:
        self.invert_btn.setText("↻ horário" if cw else "↺ anti-horário")
        self.invert_btn.setToolTip(
            f"Lado: {side_label} · Sentido: {direction_label}. Clique para inverter o sentido do contorno."
        )

    def _on_invert_clicked(self) -> None:
        try:
            if self._list is not None and self._item is not None:
                self._list.setCurrentItem(self._item)
        except Exception:
            pass
        try:
            self._on_invert()
        except Exception:
            pass

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        try:
            if self._list is not None and self._item is not None:
                self._list.setCurrentItem(self._item)
        except Exception:
            pass
        super().mousePressEvent(event)


# Lado das geometrias a evitar (Check): a ferramenta não entra dentro, ou não sai.
CHECK_SIDE_LABELS: dict[str, str] = {
    "inside": "Evitar dentro (não usinar aqui)",
    "outside": "Evitar fora (usinar só aqui dentro)",
}


class SelectionMiniBar(QtWidgets.QDialog):
    """Mini-barra flutuante sobre o viewport durante a seleção (estilo Fusion)."""

    LIST_ROWS = 4      # linhas visíveis na lista de contornos
    ROW_HEIGHT = 52    # altura de cada linha (com o combo Dentro/Fora inteiro visível)

    def __init__(self, parent: Any, title: str, hint: str, *, on_accept: Any, on_cancel: Any,
                 on_add_item: Any | None = None,
                 on_remove_item: Any | None = None, on_item_selected: Any | None = None,
                 item_label: str = "contorno", auto_add: bool = False):
        super().__init__(parent, QtCore.Qt.Tool | QtCore.Qt.FramelessWindowHint |
                         QtCore.Qt.WindowStaysOnTopHint)
        self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
        self.setObjectName("FcamSelectionMiniBar")
        self.setStyleSheet(
            app_style() +
            "QDialog#FcamSelectionMiniBar { background:#FFFFFF; border:1px solid #B8C6D6; border-radius:8px; }"
        )
        apply_dark_palette(self)
        self.setMinimumWidth(640)
        self.setMinimumHeight(90)
        self.resize(760, 180)
        self._drag_offset: Any | None = None
        self._drag_widgets: list[Any] = []
        self.item_label = item_label
        self._on_item_selected = on_item_selected
        self._updating_items = False

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 9, 12, 9)
        root.setSpacing(5)

        # Cabeçalho arrastável: a mini-barra é uma janela flutuante que o
        # usuário pode mover livremente sobre o viewport.
        header = QtWidgets.QWidget()
        header.setObjectName("FcamMiniBarHeader")
        header.setToolTip("Arraste pelo cabeçalho para mover a janela.")
        header.setCursor(QtCore.Qt.OpenHandCursor)
        top = QtWidgets.QHBoxLayout(header)
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        drag_hint = QtWidgets.QLabel("⋮⋮")
        drag_hint.setStyleSheet("color:#8A9CB0; font-weight:700; font-size:12px;")
        drag_hint.setToolTip("Arraste para mover a janela.")
        top.addWidget(drag_hint)
        self.title_label = QtWidgets.QLabel(title)
        self.title_label.setStyleSheet("font-weight:700; color:#14212F; font-size:13px;")
        self.title_label.setToolTip("Arraste pelo cabeçalho para mover a janela.")
        top.addWidget(self.title_label)
        self.count_label = QtWidgets.QLabel("0 selecionado(s)")
        self.count_label.setStyleSheet("color:#0B5FB8; font-weight:600; font-size:12px;")
        top.addWidget(self.count_label)
        top.addStretch(1)
        self._drag_widgets = [header, drag_hint, self.title_label, self.count_label]
        for widget in self._drag_widgets:
            widget.installEventFilter(self)
        root.addWidget(header)

        self._has_list = on_add_item is not None
        self._auto_add = bool(auto_add)
        self.add_contour_btn = QtWidgets.QPushButton(f"+ Adicionar {item_label}")
        self.add_contour_btn.setToolTip(f"Guardar esta seleção e escolher outra sem usar Ctrl.")
        if on_add_item is None or self._auto_add:
            # No modo "clique adiciona" cada clique no 3D já entra na lista.
            self.add_contour_btn.hide()
        if on_add_item is not None:
            self.add_contour_btn.clicked.connect(on_add_item)
        self.remove_contour_btn = QtWidgets.QPushButton(f"− Remover {item_label}")
        self.remove_contour_btn.setToolTip(f"Remover a seleção marcada na lista.")
        if on_remove_item is None:
            self.remove_contour_btn.hide()
        else:
            self.remove_contour_btn.setEnabled(False)
            self.remove_contour_btn.clicked.connect(on_remove_item)
        self.accept_btn = QtWidgets.QPushButton("Concluir seleção")
        self.accept_btn.setObjectName("Primary")
        self.accept_btn.setIcon(QtGui.QIcon(icon_path("status_ok")))
        self.accept_btn.clicked.connect(on_accept)
        self.cancel_btn = QtWidgets.QPushButton("Cancelar")
        self.cancel_btn.clicked.connect(on_cancel)
        actions = QtWidgets.QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(self.add_contour_btn)
        actions.addWidget(self.remove_contour_btn)
        actions.addStretch(1)
        actions.addWidget(self.accept_btn)
        actions.addWidget(self.cancel_btn)
        self.hint_label = QtWidgets.QLabel(hint)
        self.hint_label.setObjectName("Muted")
        self.hint_label.setWordWrap(True)
        root.addWidget(self.hint_label)

        self.contours_list = QtWidgets.QListWidget()
        self.contours_list.setObjectName("FcamContoursList")
        self.contours_list.setMinimumHeight(42)
        self.contours_list.setMaximumHeight(280)
        self.contours_list.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.contours_list.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAsNeeded)
        self.contours_list.setVerticalScrollMode(QtWidgets.QAbstractItemView.ScrollPerPixel)
        self.contours_list.setFixedHeight(self.LIST_ROWS * self.ROW_HEIGHT + 8)
        self.contours_list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.contours_list.currentRowChanged.connect(self._on_current_item_changed)
        self.contours_list.setVisible(on_add_item is not None)
        if on_add_item is not None:
            root.addWidget(self.contours_list)

        bottom = QtWidgets.QHBoxLayout()
        bottom.setSpacing(8)
        bottom.addLayout(actions)
        bottom.addWidget(QtWidgets.QSizeGrip(self), 0, QtCore.Qt.AlignBottom | QtCore.Qt.AlignRight)
        root.addLayout(bottom)
        style_all_combos(self)

    @staticmethod
    def _event_global_pos(event: Any) -> Any:
        if hasattr(event, "globalPosition"):
            return event.globalPosition().toPoint()
        return event.globalPos()

    def eventFilter(self, watched: Any, event: Any) -> bool:  # noqa: N802
        if watched in self._drag_widgets:
            etype = event.type()
            if etype == QtCore.QEvent.MouseButtonPress and event.button() == QtCore.Qt.LeftButton:
                self._drag_offset = self._event_global_pos(event) - self.frameGeometry().topLeft()
                self.raise_()
                return True
            if etype == QtCore.QEvent.MouseMove and self._drag_offset is not None:
                self.move(self._event_global_pos(event) - self._drag_offset)
                return True
            if etype == QtCore.QEvent.MouseButtonRelease and event.button() == QtCore.Qt.LeftButton:
                self._drag_offset = None
                return True
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_list_rows()

    def _sync_list_rows(self) -> None:
        """Mantém as linhas com largura igual à lista (sem corte/rolagem horizontal)."""
        try:
            width = max(160, self.contours_list.viewport().width() - 4)
            for row in range(self.contours_list.count()):
                item = self.contours_list.item(row)
                if item is None:
                    continue
                height = max(32, item.sizeHint().height() or 0)
                if self.contours_list.itemWidget(item) is not None:
                    item.setSizeHint(QtCore.QSize(width, self.ROW_HEIGHT))
        except Exception:
            pass

    def _update_remove_enabled(self, _row: int = -1) -> None:
        item = self.contours_list.currentItem()
        removable = item is not None and isinstance(item.data(QtCore.Qt.UserRole), int)
        self.remove_contour_btn.setEnabled(bool(removable))

    def _on_current_item_changed(self, row: int) -> None:
        self._update_remove_enabled(row)
        if self._updating_items or self._on_item_selected is None:
            return
        item = self.contours_list.item(row) if row >= 0 else None
        index = item.data(QtCore.Qt.UserRole) if item is not None else None
        if isinstance(index, int):
            self._on_item_selected(index)

    def set_add_state(self, enabled: bool, text: str | None = None, tooltip: str | None = None) -> None:
        self.add_contour_btn.setEnabled(bool(enabled))
        if text:
            self.add_contour_btn.setText(text)
        if tooltip is not None:
            self.add_contour_btn.setToolTip(tooltip)

    def set_state(self, count: int, *, count_text: str | None = None,
                  can_accept: bool | None = None) -> None:
        self.count_label.setText(count_text or f"{int(count)} selecionado(s)")
        self.accept_btn.setEnabled(bool(count) if can_accept is None else bool(can_accept))

    def _fit_window_height(self) -> None:
        try:
            self.layout().activate()
            hint = self.sizeHint()
            self.resize(max(self.width(), self.minimumWidth()),
                         max(self.minimumHeight(), hint.height()))
        except Exception:
            pass

    def _side_row(self, text: str, index: int, side: str | None, on_side_changed: Any,
                  side_labels: dict[str, str] | None = None) -> QtWidgets.QWidget:
        """Linha "Contorno N" com o lado da ferramenta (dentro/fora) daquele contorno."""
        row = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(row)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(8)
        row.label = QtWidgets.QLabel(text)
        row.label.setToolTip(text)
        row.label.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(row.label, 1)
        combo = QtWidgets.QComboBox()
        for key, label in (side_labels or op.BOUNDARY_SIDES).items():
            combo.addItem(label, key)
        if side in ("inside", "outside"):
            combo.setCurrentIndex(max(0, combo.findData(side)))
        else:
            # Contorno recém-adicionado: o usuário precisa escolher o lado.
            combo.setPlaceholderText("Evitar dentro ou fora?" if side_labels else "Ferramenta dentro ou fora?")
            combo.setCurrentIndex(-1)
            combo.setStyleSheet("QComboBox { border: 1px solid #E08A00; }")
        combo.setToolTip("Lado da ferramenta neste contorno: dentro (cavidade) ou fora (ilha/contorno externo).")
        def changed(_i: int, c: Any = combo, n: int = index) -> None:
            if c.currentIndex() >= 0:
                c.setStyleSheet("")
                on_side_changed(n, str(c.currentData()))
        combo.currentIndexChanged.connect(changed)
        style_combo(combo)
        combo.setFixedHeight(30)
        lay.addWidget(combo, 0, QtCore.Qt.AlignVCenter)
        return row

    def set_items(self, labels: list[str], pending: str = "", *,
                  pending_label: str = "Seleção atual",
                  sides: list[str | None] | None = None,
                  on_side_changed: Any | None = None,
                  side_labels: dict[str, str] | None = None) -> None:
        if not self._has_list:
            return
        selected_item = self.contours_list.currentItem()
        selected_index = (
            selected_item.data(QtCore.Qt.UserRole)
            if selected_item is not None
            else None
        )
        self._updating_items = True
        try:
            self.contours_list.clear()
            for index, label in enumerate(labels, 1):
                text = f"{self.item_label.title()} {index}: {label}"
                item = QtWidgets.QListWidgetItem(text)
                item.setData(QtCore.Qt.UserRole, index - 1)
                item.setToolTip(text)
                item.setSizeHint(QtCore.QSize(0, 36))
                self.contours_list.addItem(item)
                if sides is not None and on_side_changed is not None and index - 1 < len(sides):
                    item.setText("")
                    item.setSizeHint(QtCore.QSize(0, self.ROW_HEIGHT))
                    self.contours_list.setItemWidget(
                        item, self._side_row(text, index - 1, sides[index - 1], on_side_changed, side_labels)
                    )
            if pending:
                pending_text = f"{pending_label} (clique + para guardar): {pending}"
                item = QtWidgets.QListWidgetItem(pending_text)
                item.setData(QtCore.Qt.UserRole, None)
                item.setToolTip(pending_text)
                item.setForeground(QtGui.QColor("#0B5FB8"))
                item.setSizeHint(QtCore.QSize(0, 34))
                self.contours_list.addItem(item)
            if not labels and not pending:
                hint_text = f"Clique em “+ Adicionar {self.item_label}” para começar."
                item = QtWidgets.QListWidgetItem(hint_text)
                item.setData(QtCore.Qt.UserRole, None)
                item.setFlags(QtCore.Qt.NoItemFlags)
                item.setForeground(QtGui.QColor("#77889B"))
                item.setSizeHint(QtCore.QSize(0, 34))
                self.contours_list.addItem(item)
            # Altura fixa para 4 linhas desde o início; acima disso, rolagem vertical.
            self.contours_list.setFixedHeight(self.LIST_ROWS * self.ROW_HEIGHT + 8)
            self.contours_list.show()
            if isinstance(selected_index, int) and selected_index < len(labels):
                self.contours_list.setCurrentRow(selected_index)
        finally:
            self._updating_items = False
        self._update_remove_enabled()
        self._sync_list_rows()
        self._fit_window_height()
        QtCore.QTimer.singleShot(0, self._sync_list_rows)

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        QtCore.QTimer.singleShot(0, self._sync_list_rows)


class OperationDialog(QtWidgets.QDialog):
    """Cria ou edita uma operação de fresamento com prévia e validação ao vivo."""

    def __init__(self, doc: Any, job: Any, operation: Any | None = None, *,
                 parent: QtWidgets.QWidget | None = None, freecad_gui: Any | None = None,
                 initial_kind: str | None = None, family: str | None = None):
        super().__init__(parent)
        self._doc = doc
        self._job = job
        self._op = operation
        self._gui = freecad_gui
        self._initial_kind = initial_kind
        if operation is not None:
            chosen_family = operations.op_family(str(getattr(operation, "Kind", "") or ""))
        elif family in FAMILY_KINDS:
            chosen_family = family
        elif initial_kind and initial_kind in operations.OP_TYPES:
            chosen_family = operations.op_family(initial_kind)
        else:
            chosen_family = "milling"
        self._family = chosen_family
        self._kind_options = list(FAMILY_KINDS.get(chosen_family, MILLING_KINDS))
        self._loading = True
        self._auto_tolerance: float | None = None
        self._extra_replace_index: int | None = None
        self._extra_replace_group: str | None = None
        self._progress_dialog: Any | None = None
        self._progress_t0 = 0.0
        self._generation_cancelled = False
        self._tool_objects: dict[str, Any] = {}
        self._setup_objects: dict[str, Any] = {}
        self._height_widgets: dict[str, dict[str, Any]] = {}
        self._auto_name = ""
        self._geometry: dict[str, Any] = {}
        self._selection_bar: Any | None = None
        self._select_target = "contour"
        self._live_selecting = False
        self._live_refs: list[list[str]] = []
        self._live_multi_contour = False
        self._live_contour_groups: list[dict[str, Any]] = []
        self._live_highlight_refs: list[list[str]] = []
        self._live_orig_modal = False
        self._live_orig_modality = QtCore.Qt.NonModal
        self._live_orig_geometry: Any | None = None
        self._live_backup_geometry: dict[str, Any] = {}
        self._live_target = "contour"
        self._live_group = "primary"
        self._live_chain_mode: str | None = None
        self._selection_mini: SelectionMiniBar | None = None
        self._live_timer = QtCore.QTimer(self)
        self._live_timer.setInterval(150)
        self._live_timer.timeout.connect(self._poll_live_selection)
        self._view_action_timer = QtCore.QTimer(self)
        self._view_action_timer.setInterval(130)
        self._view_action_timer.timeout.connect(self._poll_viewport_direction_action)
        self._view_action_timer.start()
        self._point_widgets: dict[str, dict[str, Any]] = {}
        self._point_refs: dict[str, dict[str, Any]] = {}
        self._height_face_data: dict[str, dict[str, Any]] = {}
        self._height_overrides: dict[str, bool] = {key: False for key in ("clearance", "retract", "feed", "top", "bottom")}
        self._syncing_heights = False
        self.created_operation: Any | None = None

        # E3: prévia ao vivo para operação nova (debounce; operação temporária
        # não entra no documento e é limpa ao cancelar/fechar).
        self._live_preview_timer = QtCore.QTimer(self)
        self._live_preview_timer.setSingleShot(True)
        self._live_preview_timer.setInterval(280)
        self._live_preview_timer.timeout.connect(self._update_live_preview)
        self._live_preview_token = 0
        self._live_preview_op: Any | None = None
        self._live_preview_result: dict[str, Any] | None = None
        self._live_preview_error = ""
        self.finished.connect(self._on_dialog_finished)

        self.setWindowTitle("Fcam — Operação")
        self.setWindowIcon(QtGui.QIcon(icon_path("mill_contour")))
        self.setStyleSheet(app_style())
        apply_dark_palette(self)
        self.resize(1040, 760)
        self.setMinimumSize(960, 690)

        self._build_ui()
        self._ensure_tooltips()
        style_all_combos(self)
        self._attach_user_defaults()
        self._load_initial()
        if self._op is None:
            # Operação nova: aplica os padrões do usuário (botão ⋮) do tipo atual.
            self._apply_user_defaults()
        self._refresh_header_title()
        self._loading = False
        self._on_changed()

    def _refresh_header_title(self) -> None:
        """Mostra o tipo real da operação no cabeçalho e na barra de título."""
        try:
            kind = str(self.kind_combo.currentData() or self._initial_kind or operations.DEFAULT_OPERATION_KIND)
        except Exception:
            kind = str(self._initial_kind or operations.DEFAULT_OPERATION_KIND)
        type_label = operations.op_type_label(kind)
        state = "Nova operação" if self._op is None else "Editando operação"
        try:
            self.title_label.setText(type_label)
            self.subtitle_label.setText(
                f"{state} · Ferramenta, geometria, alturas, passes e ligações no mesmo painel."
            )
        except Exception:
            pass
        try:
            self.setWindowTitle(f"Fcam — {type_label}")
        except Exception:
            pass
        try:
            spec = operations.OP_TYPES.get(kind, {}) or {}
            self.setWindowIcon(QtGui.QIcon(icon_path(str(spec.get("icon", "fcam_operation")))))
        except Exception:
            pass

    # ====================================================== seleção fluida
    def exec_(self) -> int:
        """Executa o painel como janela modeless (viewport sempre acessível, estilo Fusion).

        Diferente de QDialog.exec_() modal, o painel não bloqueia o viewport nem
        a árvore; a seleção e os pickers funcionam sem fechar/reabrir o painel.
        """
        if getattr(self, "_exec_running", False):
            return int(super().exec_())
        self._exec_running = True
        loop = QtCore.QEventLoop()
        try:
            self.finished.connect(loop.quit)
        except Exception:
            pass
        try:
            self.setModal(False)
            self.setWindowModality(QtCore.Qt.NonModal)
            self.show()
            self.raise_()
            self.activateWindow()
            loop.exec_()
            return int(self.result())
        finally:
            self._exec_running = False
            try:
                self.finished.disconnect(loop.quit)
            except Exception:
                pass

    def _run_dialog_unblocked(self, fn: Any) -> Any:
        """Executa um seletor não modal sem fechar o painel (temporariamente não modal)."""
        old_modality = self.windowModality()
        try:
            self.setWindowModality(QtCore.Qt.NonModal)
        except Exception:
            pass
        try:
            return fn()
        finally:
            try:
                self.setWindowModality(old_modality)
            except Exception:
                pass
            try:
                self.raise_()
                self.activateWindow()
            except Exception:
                pass

    def _selection_bar_texts(self) -> tuple[str, str]:
        kind = self._kind()
        target = str(getattr(self, "_select_target", "contour") or "contour")
        if target in EXTRA_GEOMETRY_GROUPS:
            hints = {
                "cut_area": "Selecione faces, contornos ou sketch que definem a área de corte (Cut Area) a facear/usinar.",
                "wall_geometry": "Selecione as paredes/limites; com Walls automáticas o sistema detecta as faces adjacentes à Cut Area.",
                "check": "Selecione faces, corpos ou contornos a EVITAR (fixação, garras, ilhas de segurança).",
                "trim_boundary": "Selecione o contorno fechado que RESTRINGE (limita) a região usinável.",
            }
            if target == "check":
                if kind.startswith("mill_") and kind != "mill_drill":
                    return (
                        "Selecionar geometrias a evitar",
                        "Passo a passo: clique em “+ Adicionar geometria” e depois no 3D numa face, contorno de "
                        "sketch ou linhas do Draft a proteger. A ferramenta não entra nessa região. Repita para a próxima.",
                    )
                return ("Selecionar geometrias a evitar (Check)", hints["check"])
            hint = hints.get(target, "Selecione a geometria.")
            if kind.startswith("mill_") and kind not in ("mill_contour_2d", "mill_drill") and not uses_boundary_list(kind):
                hint += " Use + Adicionar para incluir outras geometrias sem Ctrl."
            return (f"Selecionar {EXTRA_GEOMETRY_GROUPS[target].split(' (')[0]}", hint)
        if getattr(self, "_select_target", "contour") == "stock_boundary":
            return (
                "Selecionar contorno do bruto",
                "Clique nas arestas, sketch ou face fechada que delimitam o bruto usinável da cavidade e conclua.",
            )
        if kind == "mill_face":
            return (
                "Selecionar fronteira",
                "Clique em faces, arestas de contornos fechados ou em um sketch fechado que limitem a área a facear. "
                "Use + Adicionar para incluir outras seleções sem Ctrl.",
            )
        if kind == "mill_drill":
            return (
                "Selecionar furos",
                "Clique em faces cilíndricas de furos, faces planas com furos internos ou arestas circulares (Edge). "
                "Use Ctrl para vários; gire e dê zoom à vontade. Depois clique em “Concluir seleção”.",
            )
        if kind == "mill_pocket_2d":
            return (
                "Selecionar cavidade",
                "Pocket/Contour Selection (Fusion): clique na face do fundo da cavidade (os furos/contornos internos "
                "viram ilhas), em um sketch fechado ou nas arestas de um contorno fechado. "
                "Use + Adicionar para incluir outras cavidades sem Ctrl.",
            )
        if kind in ("mill_bore", "mill_circle", "mill_thread"):
            if kind == "mill_bore":
                return (
                    "Selecionar furo (Bore)",
                    "Bore (Fusion): selecione a face cilíndrica interna do furo; o diâmetro e as profundidades "
                    "são derivados automaticamente da geometria. Use + Adicionar para incluir outros furos sem Ctrl.",
                )
            if kind == "mill_circle":
                return (
                    "Selecionar circular",
                    "Circular (Fusion): selecione a face cilíndrica ou aresta circular do furo/pino; "
                    "diâmetro e profundidade vêm da geometria. Use + Adicionar para incluir outras geometrias sem Ctrl.",
                )
            return (
                "Selecionar rosca",
                "Thread (Fusion): selecione a face cilíndrica/aresta circular do furo ou eixo; "
                "diâmetro, passo e profundidade são derivados da geometria/ Passes. "
                "Use + Adicionar para incluir outras geometrias sem Ctrl.",
            )
        if kind in ("mill_trace", "mill_engrave"):
            if kind == "mill_trace":
                return (
                    "Selecionar curva (Trace)",
                    "Trace (Fusion): selecione arestas, cadeias abertas ou sketch da curva a seguir; "
                    "o Offset Z fica na aba Passes. Use + Adicionar para incluir outras curvas sem Ctrl.",
                )
            return (
                "Selecionar curva (Engrave)",
                "Engrave (Fusion): selecione arestas, cadeias ou sketch do desenho a gravar; "
                "profundidade, passes e largura ficam na aba Passes. "
                "Use + Adicionar para incluir outros desenhos sem Ctrl.",
            )
        if kind in ("mill_chamfer_2d", "mill_slot"):
            return (
                "Selecionar contorno",
                "Selecione a face, o sketch fechado ou as arestas do contorno; a seta abaixo indica/inverte "
                "o lado do corte (fora/dentro/sobre). Use + Adicionar para incluir outros contornos sem Ctrl.",
            )
        if str(kind).startswith("mill_3d_"):
            return (
                "Selecionar geometria 3D",
                "Selecione faces, arestas ou sketch para a Machining Boundary / Stock Contour; "
                "use os cartões “Geometrias para usinar” e “Geometrias a evitar (Check/Avoid)” para conter o percurso. "
                "Clique em “+ Adicionar” e depois no 3D; repita para cada item.",
            )
        if kind.startswith("mill_") and kind not in ("mill_contour_2d", "mill_drill") and not uses_boundary_list(kind):
            return (
                "Selecionar geometrias",
                "Clique em “+ Adicionar” e depois na geometria no 3D; repita para cada item.",
            )
        if kind.startswith("wire_"):
            return (
                "Selecionar contorno do fio",
                "Selecione arestas/faces/sketch do contorno guia do fio; o lado e o sentido definem o percurso.",
            )
        if uses_boundary_list(kind):
            return (
                "Selecionar contornos",
                "Passo a passo: clique em “+ Adicionar contorno”, clique no 3D numa face, contorno de sketch "
                "ou linhas do Draft e defina Dentro ou Fora individualmente para esse contorno. "
                "Depois adicione o próximo.",
            )
        return (
            "Selecionar contorno",
            "Escolha o tipo (contorno fechado, cadeia aberta/chain, face ou sketch), selecione no modelo e "
            "defina o lado do corte (fora/dentro/sobre o contorno). Use Ctrl para várias arestas.",
        )

    def _pick_face_keep_open(self, key: str) -> None:
        res = self._run_dialog_unblocked(lambda: pick_face_nonmodal(
            self._doc, self._gui, parent=None, title="Face para a altura",
            hint="Clique na face do modelo que define a altura (o Z da face é usado como referência) e conclua.",
        ))
        self._apply_height_face_pick(key, res)

    def _apply_height_face_pick(self, key: str, res: dict[str, Any] | None) -> None:
        """Aplica (ou cancela) a face escolhida para uma altura da operação."""
        if res is None:
            self._on_height_reset(key)
            return
        self._height_face_data[key] = {
            "ref": list(res["ref"]), "face_z": float(res["z"]), "label": res.get("label", ""),
        }
        self._height_overrides[key] = True
        widgets = self._height_widgets.get(key)
        if widgets is not None:
            self._syncing_heights = True
            self._set_combo(widgets["from"], "face")
            self._set_height_face_text(widgets["from"], res.get("label", ""))
            self._syncing_heights = False
        self._apply_height_reset_state(key)
        self._on_changed()

    def _selection_options_snapshot(self) -> dict[str, Any]:
        kind = self._kind()
        opts: dict[str, Any] = {"kind": kind}
        extra = supports_extra_geometry(kind)
        if extra:
            target = str(getattr(self, "_select_target", "contour") or "contour")
            if target not in EXTRA_GEOMETRY_GROUPS:
                target = "primary"
            opts["group"] = target
            opts["group_refs"] = self._geometry_group_refs_map()
            opts["auto_walls"] = bool(self.extra_auto_walls_check.isChecked())
        show_side = kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot") or kind.startswith("wire_")
        if show_side:
            opts["side"] = str(self.side_combo.currentData() or "outside")
            opts["direction"] = str(self.direction_combo.currentData() or "climb")
        elif kind in ("mill_pocket_2d", "mill_circle", "mill_adaptive"):
            opts["direction"] = str(self.direction_combo.currentData() or "climb")
        if kind in ("mill_pocket_2d", "mill_adaptive"):
            opts["boundary_side"] = str(self.boundary_side_combo.currentData() or "inside")
        if isinstance(self._geometry, dict):
            contour_cfg = self._geometry.get("contour")
            if isinstance(contour_cfg, dict) and str(contour_cfg.get("chain_mode", "") or "") == "open":
                opts["selection_mode"] = "open"
        if kind in ("mill_face", "mill_3d_parallel", "mill_3d_roughing", "mill_3d_scallop", "mill_3d_rest"):
            opts["boundary_mode"] = str(self.boundary_mode_combo.currentData() or "stock")
            opts["tool_position"] = str(self.tool_position_combo.currentData() or "inside")
        return opts

    def _apply_selection_options(self, result: dict[str, Any]) -> None:
        if not isinstance(result, dict):
            return
        for key, attr in (("side", "side_combo"), ("direction", "direction_combo"),
                          ("boundary_side", "boundary_side_combo"),
                          ("boundary_mode", "boundary_mode_combo"),
                          ("tool_position", "tool_position_combo")):
            combo = getattr(self, attr, None)
            val = result.get(key)
            if combo is not None and val not in (None, ""):
                self._set_combo(combo, str(val))
        if "auto_walls" in result and hasattr(self, "extra_auto_walls_check"):
            self.extra_auto_walls_check.setChecked(bool(result.get("auto_walls")))
        if "boundary_mode" in result:
            try:
                self._on_boundary_mode_changed()
            except Exception:
                pass
        self._update_arrow_button()
        self._on_changed()

    def _apply_selected_contour_refs(self, refs: list[Any], *, live: bool = False,
                                     group: str = "primary", chain_mode: str | None = None) -> None:
        """Recebe a seleção do viewport e distribui conforme a estratégia."""
        kind = self._kind()
        if getattr(self, "_select_target", "contour") in EXTRA_GEOMETRY_GROUPS and group == "primary":
            group = str(self._select_target)
        if group in EXTRA_GEOMETRY_GROUPS:
            clean = [[str(r[0]), str(r[1])] for r in (refs or [])
                     if isinstance(r, (list, tuple)) and len(r) == 2]
            replace_idx = getattr(self, "_extra_replace_index", None)
            replace_group = getattr(self, "_extra_replace_group", None)
            if replace_idx is not None and replace_group == group:
                existing = self._extra_group_refs(group)
                if clean:
                    if 0 <= int(replace_idx) < len(existing):
                        existing[int(replace_idx)] = clean[0]
                    else:
                        existing.append(clean[0])
                else:
                    if 0 <= int(replace_idx) < len(existing):
                        existing.pop(int(replace_idx))
                clean = existing
            self._extra_replace_index = None
            self._extra_replace_group = None
            auto = bool(getattr(self, "extra_auto_walls_check", None) is not None and
                        self.extra_auto_walls_check.isChecked())
            if group == "wall_geometry" and auto:
                seed: list[Any] = []
                if clean:
                    seed = clean
                elif isinstance(self._geometry, dict):
                    cut = self._extra_group_refs("cut_area")
                    seed = cut or self._selection_refs()
                if seed:
                    try:
                        detected = auto_wall_refs(self._doc, seed)
                    except Exception:
                        detected = []
                    if detected:
                        clean = detected
            if isinstance(self._geometry, dict):
                self._geometry[group] = {"refs": clean, "auto": bool(auto and group == "wall_geometry")}
            self._select_target = "contour"
            self._refresh_extra_geometry_list()
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            label = EXTRA_GEOMETRY_GROUPS.get(group, group)
            if clean:
                extra_txt = " (detectadas automaticamente)" if group == "wall_geometry" and auto else ""
                self._set_status(f"{label}: {len(clean)} elemento(s) definido(s){extra_txt}.", "info")
            else:
                self._set_status(f"{label}: nenhum elemento selecionado; grupo vazio/automático.", "warn")
            return
        if getattr(self, "_select_target", "contour") == "stock_boundary":
            self._select_target = "contour"
            clean = [[str(r[0]), str(r[1])] for r in refs if isinstance(r, (list, tuple)) and len(r) == 2]
            if isinstance(self._geometry, dict):
                self._geometry["stock_boundary"] = {"refs": clean}
            self.tabs.setCurrentIndex(1)
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            self._set_status(
                f"Fronteira do bruto definida com {len(clean)} elemento(s)." if clean
                else "Seleção vazia: fronteira do bruto continua automática.", "info",
            )
            return
        rep_idx = getattr(self, "_extra_replace_index", None)
        rep_group = getattr(self, "_extra_replace_group", None)
        if rep_idx is not None and rep_group == "primary":
            existing = self._selection_refs()
            clean = [[str(r[0]), str(r[1])] for r in (refs or [])
                     if isinstance(r, (list, tuple)) and len(r) == 2]
            if clean:
                if 0 <= int(rep_idx) < len(existing):
                    existing[int(rep_idx)] = clean[0]
                else:
                    existing.append(clean[0])
            else:
                if 0 <= int(rep_idx) < len(existing):
                    existing.pop(int(rep_idx))
            self._extra_replace_index = None
            self._extra_replace_group = None
            refs = existing
        if not refs:
            self._set_status("Nenhuma face, sketch ou aresta foi selecionada. Repita a seleção no modelo.", "warn")
            self._on_changed()
            return
        if kind == "mill_drill":
            holes: list[dict[str, Any]] = []
            try:
                holes = detect_holes(self._doc, refs)
            except Exception as exc:
                self._set_status(f"Não foi possível detectar furos: {exc}", "warn")
            same = bool(self.same_diameter_check.isChecked())
            if same and holes:
                try:
                    diameter = float(holes[0].get("diameter", 0.0))
                    all_same = detect_same_diameter_holes(self._doc, diameter)
                    if all_same:
                        holes = all_same
                except Exception:
                    pass
            self._geometry = {
                "holes_source": {"refs": [list(r) for r in refs]},
                "holes": holes,
                "diameter_min": float(self.diameter_min_spin.value()),
                "diameter_max": float(self.diameter_max_spin.value()),
                "same_diameter": same,
            }
            self.tabs.setCurrentIndex(1)
            self._refresh_geometry_list()
            self._on_changed()
            if holes:
                extra = " (mesmo diâmetro)" if same else ""
                self._set_status(
                    f"{len(holes)} furo(s) detectado(s) em {len(refs)} referência(s){extra}. "
                    "Ajuste o filtro de diâmetro se precisar e salve para gerar a furação.",
                    "info",
                )
            else:
                self._set_status(
                    "Nenhum furo detectado. Selecione uma face cilíndrica, uma face com furos internos ou arestas circulares.",
                    "warn",
                )
            return
        open_chain = str(chain_mode or "") == "open"
        if open_chain:
            expanded = [list(r) for r in refs if isinstance(r, (list, tuple)) and len(r) == 2]
        else:
            try:
                expanded = expand_chain_refs(self._doc, refs)
            except Exception:
                expanded = [list(r) for r in refs if isinstance(r, (list, tuple)) and len(r) == 2]
        self._set_contour_refs(expanded, chain_mode=("open" if open_chain else None))
        if kind == "mill_face" and str(self.boundary_mode_combo.currentData()) != "selection":
            # Ao escolher a geometria no seletor, Facear passa a usar a fronteira selecionada.
            self._set_combo(self.boundary_mode_combo, "selection")
            self._on_changed()
        self.tabs.setCurrentIndex(1)
        if live:
            self._set_status(
                f"Seleção ao vivo: {len(expanded)} elemento(s) para {operations.op_type_label(kind)}. "
                "Clique em “Concluir seleção” para terminar.",
                "info",
            )
        else:
            self._set_status(
                f"{len(expanded)} elemento(s) selecionado(s) para {operations.op_type_label(kind)}. "
                "Clique em Criar/Salvar para gerar a trajetória.",
                "info",
            )

    # ================================================================== UI
    def _form(self, margins: tuple[int, int, int, int] = (12, 12, 12, 12)) -> QtWidgets.QFormLayout:
        form = QtWidgets.QFormLayout()
        form.setContentsMargins(*margins)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        return form

    def _spin(self, minimum: float, maximum: float, decimals: int = 2, step: float = 1.0,
              suffix: str = "") -> QtWidgets.QDoubleSpinBox:
        spin = QtWidgets.QDoubleSpinBox()
        spin.setRange(float(minimum), float(maximum))
        spin.setDecimals(decimals)
        spin.setSingleStep(float(step))
        spin.setKeyboardTracking(False)
        if suffix:
            spin.setSuffix(suffix)
        spin.valueChanged.connect(self._on_changed)
        return spin

    def _int_spin(self, minimum: int, maximum: int, step: int = 1, suffix: str = "") -> QtWidgets.QSpinBox:
        spin = QtWidgets.QSpinBox()
        spin.setRange(int(minimum), int(maximum))
        spin.setSingleStep(int(step))
        spin.setKeyboardTracking(False)
        if suffix:
            spin.setSuffix(suffix)
        spin.valueChanged.connect(self._on_changed)
        return spin

    def _combo(self, labels: dict[str, str]) -> QtWidgets.QComboBox:
        combo = QtWidgets.QComboBox()
        for key, label in labels.items():
            combo.addItem(label, key)
        combo.currentIndexChanged.connect(self._on_changed)
        return combo

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        # Cabeçalho
        header = QtWidgets.QHBoxLayout()
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(1)
        self.title_label = QtWidgets.QLabel("Nova operação" if self._op is None else "Editar operação")
        self.title_label.setObjectName("Title")
        self.subtitle_label = QtWidgets.QLabel(
            "Ferramenta, geometria, alturas, passes e ligações (entrada, saída e rampa) no mesmo painel."
        )
        self.subtitle_label.setObjectName("Subtitle")
        titles.addWidget(self.title_label)
        titles.addWidget(self.subtitle_label)
        header.addLayout(titles)
        header.addStretch(1)
        root.addLayout(header)

        # Identificação: nome, tipo, setup e ferramenta
        ident = QtWidgets.QGridLayout()
        ident.setHorizontalSpacing(8)
        ident.setVerticalSpacing(6)
        ident.addWidget(QtWidgets.QLabel("Nome"), 0, 0)
        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.textChanged.connect(self._on_name_changed)
        ident.addWidget(self.name_edit, 0, 1, 1, 5)
        # Estratégia vem do botão/menu escolhido e o setup é o ativo do trabalho:
        # os seletores de Tipo/Setup ficam apenas como estado interno, sem aparecer.
        self.kind_label = QtWidgets.QLabel("Tipo")
        self.kind_combo = QtWidgets.QComboBox()
        for key in self._kind_options:
            self.kind_combo.addItem(operations.op_type_label(key), key)
        self.kind_combo.currentIndexChanged.connect(self._on_kind_changed)
        self.setup_label = QtWidgets.QLabel("Setup")
        self.setup_combo = QtWidgets.QComboBox()
        self.setup_combo.currentIndexChanged.connect(self._on_setup_changed)
        for _w in (self.kind_label, self.kind_combo, self.setup_label, self.setup_combo):
            _w.setParent(self)
            _w.hide()
        ident.setColumnStretch(1, 2)

        ident.addWidget(QtWidgets.QLabel("Ferramenta"), 1, 0)
        self.tool_combo = QtWidgets.QComboBox()
        self.tool_combo.currentIndexChanged.connect(self._on_tool_changed)
        ident.addWidget(self.tool_combo, 1, 1, 1, 4)
        self.tool_manager_btn = QtWidgets.QPushButton("Inserir ferramenta…")
        self.tool_manager_btn.setIcon(QtGui.QIcon(icon_path("fcam_tool_manager")))
        self.tool_manager_btn.setToolTip("Abrir o gerenciador de ferramentas e inserir a ferramenta escolhida no documento")
        self.tool_manager_btn.clicked.connect(self._open_tool_manager)
        ident.addWidget(self.tool_manager_btn, 1, 5)
        root.addLayout(ident)

        # Corpo: abas + prévia/resumo
        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        self._build_tool_tab()
        self._build_geometry_tab()
        self._build_heights_tab()
        self._build_passes_tab()
        self._build_linking_tab()
        self._wrap_tabs_in_scroll()
        body.addWidget(self.tabs, 1)

        right = QtWidgets.QWidget()
        right.setFixedWidth(330)
        right_layout = QtWidgets.QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        self.preview = ToolPreview()
        # Ilustração animada do parâmetro em foco (estilo NX); na aba Ferramenta
        # volta a mostrar o desenho da ferramenta.
        from .param_illustration import ParamIllustration
        self.illustration = ParamIllustration()
        self.side_stack = QtWidgets.QStackedWidget()
        self.side_stack.addWidget(self.preview)
        self.side_stack.addWidget(self.illustration)
        right_layout.addWidget(self.side_stack)
        self.summary_label = QtWidgets.QLabel("")
        self.summary_label.setWordWrap(True)
        self.summary_label.setTextFormat(QtCore.Qt.RichText)
        self.summary_label.setStyleSheet(
            "background-color:#FFFFFF; border:1px solid #D3DCE6; border-radius:8px; padding:10px; color:#26384B;"
        )
        self.summary_label.setAlignment(QtCore.Qt.AlignTop | QtCore.Qt.AlignLeft)
        right_layout.addWidget(self.summary_label, 1)
        self.warning_label = QtWidgets.QLabel("")
        self.warning_label.setObjectName("StatusWarn")
        self.warning_label.setWordWrap(True)
        right_layout.addWidget(self.warning_label)
        body.addWidget(right)
        self._focus_attr_cache: dict[int, str] = {}
        self.tabs.currentChanged.connect(self._on_tab_changed_illustration)
        try:
            QtWidgets.QApplication.instance().focusChanged.connect(self._on_focus_illustration)
            self._focus_hooked = True
        except Exception:
            self._focus_hooked = False

        # Rodapé
        footer = QtWidgets.QHBoxLayout()
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("StatusInfo")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)
        self.simulate_btn = QtWidgets.QPushButton("Simular")
        self.simulate_btn.setIcon(QtGui.QIcon(icon_path("simulate")))
        self.simulate_btn.setToolTip("Simular a trajetória com a ferramenta antes de gerar o G-code")
        self.simulate_btn.clicked.connect(self._on_simulate)
        footer.addWidget(self.simulate_btn)
        self.post_btn = QtWidgets.QPushButton("Gerar G-code")
        self.post_btn.setIcon(QtGui.QIcon(icon_path("tools_export")))
        self.post_btn.setToolTip("Gerar o G-code só desta operação, com o pós-processador do setup "
                                 "(somente operação Gerada). Para o programa inteiro use o Trabalho CAM.")
        self.post_btn.clicked.connect(self._on_post_gcode)
        footer.addWidget(self.post_btn)
        self.save_btn = QtWidgets.QPushButton("Criar operação" if self._op is None else "Salvar alterações")
        self.save_btn.setObjectName("Primary")
        self.save_btn.setIcon(QtGui.QIcon(icon_path("status_ok")))
        self.save_btn.clicked.connect(self._on_accept)
        footer.addWidget(self.save_btn)
        cancel_btn = QtWidgets.QPushButton("Cancelar")
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)
        root.addLayout(footer)

    def _wrap_tabs_in_scroll(self) -> None:
        """Coloca as abas sem rolagem dentro de um QScrollArea.

        Sem isso, quando o painel é mais baixo que o formulário, o Qt comprime
        as linhas e os campos/checkboxes ficam sobrepostos (aba Passes).
        """
        current = self.tabs.currentIndex()
        for i in range(self.tabs.count()):
            page = self.tabs.widget(i)
            if isinstance(page, QtWidgets.QScrollArea) or page.findChild(QtWidgets.QScrollArea) is not None:
                continue
            text = self.tabs.tabText(i)
            icon = self.tabs.tabIcon(i)
            self.tabs.removeTab(i)
            scroll = QtWidgets.QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
            scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
            scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
            scroll.setWidget(page)
            self.tabs.insertTab(i, scroll, icon, text)
        self.tabs.setCurrentIndex(max(0, current))

    # ---------------------------------------------------------------- abas
    def _build_tool_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        form = self._form()
        self.tool_card = QtWidgets.QLabel("")
        self.tool_card.setObjectName("Muted")
        self.tool_card.setWordWrap(True)
        form.addRow("Ferramenta", self.tool_card)

        self.material_combo = QtWidgets.QComboBox()
        self.material_combo.setToolTip("Presets de corte da ferramenta por material.")
        self.material_combo.currentIndexChanged.connect(self._on_material_preset_changed)
        form.addRow("Material / preset", self.material_combo)
        preset_row = QtWidgets.QHBoxLayout()
        preset_row.setSpacing(8)
        self.preset_edit = QtWidgets.QLineEdit()
        self.preset_edit.setPlaceholderText("Ex.: Alumínio — desbaste")
        self.preset_edit.textChanged.connect(self._on_changed)
        preset_row.addWidget(self.preset_edit, 1)
        self.apply_tool_btn = QtWidgets.QPushButton("Aplicar dados da ferramenta")
        self.apply_tool_btn.setIcon(QtGui.QIcon(icon_path("fcam_tool")))
        self.apply_tool_btn.setToolTip("Preencher rotação, avanço e refrigeração com os dados de corte da ferramenta")
        self.apply_tool_btn.clicked.connect(self._on_apply_tool_data)
        preset_row.addWidget(self.apply_tool_btn)
        form.addRow("Preset de corte", preset_row)

        def section(title: str) -> None:
            lbl = QtWidgets.QLabel(title)
            lbl.setStyleSheet("font-weight:700; color:#26384B; padding-top:6px;")
            form.addRow(lbl)

        # ---- Rotação (como no Fusion: RPM e Vc visíveis e ligados) ----
        section("Rotação")
        self.speed_mode_combo = QtWidgets.QComboBox()
        self.speed_mode_combo.addItem("RPM (G97)", "rpm")
        self.speed_mode_combo.addItem("Velocidade de corte (m/min)", "surface_speed")
        self.speed_mode_combo.setToolTip("Usar RPM fixo ou velocidade de corte em m/min (calcula o RPM pelo diâmetro).")
        self.speed_mode_combo.currentIndexChanged.connect(self._on_speed_mode_changed)
        form.addRow("Modo de velocidade", self.speed_mode_combo)
        self.rpm_spin = self._int_spin(0, 100000, 100, " rpm")
        self.rpm_spin.setToolTip("Rotação do eixo (n). Alterar recalcula a velocidade de corte.")
        self.rpm_spin.valueChanged.connect(self._on_rpm_changed)
        form.addRow("Rotação do eixo", self.rpm_spin)
        self.surface_speed_spin = self._spin(0.0, 10000.0, 1, 5.0, " m/min")
        self.surface_speed_spin.setToolTip("Velocidade de corte Vc em m/min; RPM = 1000·Vc/(π·Ø). Alterar recalcula a rotação.")
        self.surface_speed_spin.valueChanged.connect(self._on_surface_speed_changed)
        form.addRow("Velocidade de corte", self.surface_speed_spin)

        # ---- Avanço ----
        section("Avanço")
        # Avanço de corte em destaque e editável: digitar mm/min recalcula o fz
        # (o fz continua sendo o valor gravado; Vf = fz × canais × RPM).
        self.feed_rate_spin = QtWidgets.QDoubleSpinBox()
        self.feed_rate_spin.setRange(0.0, 100000.0)
        self.feed_rate_spin.setDecimals(0)
        self.feed_rate_spin.setSingleStep(50.0)
        self.feed_rate_spin.setKeyboardTracking(False)
        self.feed_rate_spin.setSuffix(" mm/min")
        self.feed_rate_spin.setStyleSheet("font-weight:700; color:#0B6FD6;")
        self.feed_rate_spin.setToolTip(
            "Avanço de corte Vf (mm/min) = avanço por dente × nº de canais × RPM.\n"
            "Pode digitar aqui: o avanço por dente é recalculado."
        )
        self.feed_rate_spin.valueChanged.connect(self._on_feed_rate_edited)
        form.addRow("Avanço de corte", self.feed_rate_spin)
        self.fz_spin = self._spin(0.0, 10.0, 4, 0.005, " mm/dente")
        self.fz_spin.setToolTip("Avanço por dente (fz). Alterar recalcula o avanço de corte.")
        form.addRow("Avanço por dente", self.fz_spin)
        self.feed_rate_label = QtWidgets.QLabel("—")
        self.feed_rate_label.setObjectName("Muted")
        form.addRow("", self.feed_rate_label)
        self.lead_in_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.lead_in_feed_spin.setToolTip("Avanço das aproximações (lead-in); 0 = avanço de corte.")
        form.addRow("Avanço de entrada", self.lead_in_feed_spin)
        self.lead_out_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.lead_out_feed_spin.setToolTip("Avanço dos afastamentos (lead-out); 0 = avanço de corte.")
        form.addRow("Avanço de saída", self.lead_out_feed_spin)
        self.transition_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.transition_feed_spin.setToolTip("Avanço das transições (link); 0 = avanço de corte.")
        form.addRow("Avanço de transição", self.transition_feed_spin)
        self.ramp_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.ramp_feed_spin.setToolTip("Avanço de rampa/hélice de entrada.")
        form.addRow("Avanço de rampa", self.ramp_feed_spin)
        self.plunge_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.plunge_feed_spin.setToolTip("Avanço de mergulho vertical.")
        form.addRow("Avanço de mergulho", self.plunge_feed_spin)
        self.retract_feed_spin = self._spin(0.0, 100000.0, 1, 10.0, " mm/min")
        self.retract_feed_spin.setToolTip("Avanço de retração (0 = retração em rápido G00).")
        form.addRow("Avanço de retração", self.retract_feed_spin)
        self._link_feed_widgets = (self.lead_in_feed_spin, self.lead_out_feed_spin,
                                   self.transition_feed_spin, self.retract_feed_spin)
        self.coolant_combo = self._combo(COOLANTS)
        form.addRow("Refrigeração", self.coolant_combo)
        hint = QtWidgets.QLabel(
            "O preset vem da biblioteca de ferramentas e pode ser ajustado nesta operação. "
            "A profundidade e o passo lateral ficam na aba Passes."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        form.addRow(hint)
        self._tool_form = form
        layout.addLayout(form)
        layout.addStretch(1)
        self.tabs.addTab(page, "Ferramenta")

    def _build_geometry_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        form = self._form()
        self.side_combo = self._combo(op.SIDES)
        self.side_combo.setToolTip("Define se a ferramenta corta por fora, por dentro ou sobre o contorno selecionado.")
        form.addRow("Lado do contorno", self.side_combo)
        self.boundary_side_combo = self._combo(op.BOUNDARY_SIDES)
        self.boundary_side_combo.setToolTip(
            "Pocket/Contour Selection (Fusion): Dentro da área usa o interior do contorno/face como cavidade; "
            "Fora da área protege a face/contorno como ilha e usina ao redor dentro do bruto."
        )
        form.addRow("Lado da área usinada", self.boundary_side_combo)
        self.direction_combo = self._combo(op.DIRECTIONS)
        form.addRow("Sentido de corte", self.direction_combo)
        self.compensation_combo = self._combo(op.COMPENSATION_TYPES)
        form.addRow("Compensação", self.compensation_combo)
        self.boundary_mode_combo = self._combo(op.BOUNDARY_MODES)
        self.boundary_mode_combo.setToolTip(
            "Machining Boundary: usa o retângulo/cilindro do bruto ou uma geometria selecionada (faces, arestas, sketch)."
        )
        form.addRow("Fronteira de usinagem", self.boundary_mode_combo)
        self.tool_position_combo = self._combo(op.TOOL_POSITIONS)
        self.tool_position_combo.setToolTip("Posição da ferramenta em relação à fronteira: dentro, centro ou fora.")
        form.addRow("Posição da ferramenta", self.tool_position_combo)
        self.boundary_offset_spin = self._spin(-1000.0, 1000.0, 2, 0.5, " mm")
        self.boundary_offset_spin.setToolTip("Offset adicional da fronteira (positivo expande a região permitida).")
        form.addRow("Offset adicional", self.boundary_offset_spin)
        self.boundary_mode_combo.currentIndexChanged.connect(self._on_boundary_mode_changed)
        self.side_combo.setToolTip("Define se a ferramenta corta por fora, por dentro ou sobre o contorno selecionado.")
        self.direction_combo.setToolTip("Concordante (M3): externo horário, interno anti-horário; discordante inverte.")
        self.compensation_combo.setToolTip("Compensação radial: no CAM, no controle (G41/G42) ou desgaste.")
        self._geometry_form = form
        layout.addLayout(form)

        self.same_diameter_check = QtWidgets.QCheckBox("Selecionar todos os furos do mesmo diâmetro")
        self.same_diameter_check.setToolTip(
            "Select Same Diameter (Fusion): na furação, ao clicar em uma face cilíndrica, inclui todos os furos "
            "do modelo com o mesmo diâmetro."
        )
        self.same_diameter_check.toggled.connect(self._on_same_diameter_toggled)
        layout.addWidget(self.same_diameter_check)

        # O sentido/lado do contorno fica dentro da lista de contornos; não há
        # mais uma linha separada de "Seta do contorno".
        self.arrow_row_widget = None
        self.direction_arrow_btn = None

        self.diameter_filter_widget = QtWidgets.QWidget()
        filter_layout = QtWidgets.QHBoxLayout(self.diameter_filter_widget)
        filter_layout.setContentsMargins(12, 2, 12, 2)
        filter_layout.setSpacing(6)
        filter_layout.addWidget(QtWidgets.QLabel("Filtrar furos na faixa:"))
        filter_layout.addWidget(QtWidgets.QLabel("Ø mín"))
        self.diameter_min_spin = self._spin(0.0, 1000.0, 2, 0.1)
        self.diameter_min_spin.setValue(0.0)
        self.diameter_min_spin.setToolTip("Diâmetro mínimo dos furos a furar nesta operação (mm)")
        self.diameter_min_spin.valueChanged.connect(self._on_diameter_filter_changed)
        filter_layout.addWidget(self.diameter_min_spin)
        filter_layout.addWidget(QtWidgets.QLabel("mm   Ø máx"))
        self.diameter_max_spin = self._spin(0.0, 1000.0, 2, 0.1)
        self.diameter_max_spin.setValue(1000.0)
        self.diameter_max_spin.setToolTip("Diâmetro máximo dos furos a furar nesta operação (mm)")
        self.diameter_max_spin.valueChanged.connect(self._on_diameter_filter_changed)
        filter_layout.addWidget(self.diameter_max_spin)
        filter_layout.addWidget(QtWidgets.QLabel("mm"))
        filter_layout.addStretch(1)
        self.diameter_filter_widget.setToolTip(
            "Ao selecionar uma face, todos os furos (laços internos circulares) daquela face são detectados; "
            "este filtro mantém apenas os furos cujo diâmetro está na faixa."
        )
        layout.addWidget(self.diameter_filter_widget)

        self.pocket_boundary_widget = QtWidgets.QWidget()
        pb_layout = QtWidgets.QHBoxLayout(self.pocket_boundary_widget)
        pb_layout.setContentsMargins(12, 2, 12, 2)
        pb_layout.setSpacing(8)
        self.pocket_boundary_label = QtWidgets.QLabel("Fronteira do bruto: automática")
        self.pocket_boundary_label.setObjectName("Muted")
        self.pocket_boundary_label.setWordWrap(True)
        pb_layout.addWidget(self.pocket_boundary_label, 1)
        self.select_pocket_boundary_btn = QtWidgets.QPushButton("Selecionar bruto…")
        self.select_pocket_boundary_btn.setToolTip("Seleciona um contorno fechado no modelo que limita a área usinável (Cavidade e Adaptive).")
        self.select_pocket_boundary_btn.clicked.connect(self._on_select_pocket_boundary)
        pb_layout.addWidget(self.select_pocket_boundary_btn)
        self.clear_pocket_boundary_btn = QtWidgets.QPushButton("Limpar")
        self.clear_pocket_boundary_btn.setToolTip("Voltar a usar a fronteira automática do bruto.")
        self.clear_pocket_boundary_btn.clicked.connect(self._on_clear_pocket_boundary)
        pb_layout.addWidget(self.clear_pocket_boundary_btn)
        layout.addWidget(self.pocket_boundary_widget)

        # Cartão 1 — Geometrias para usinar (principal + Cut Area / Paredes / Trim).
        self.extra_geometry_widget = QtWidgets.QFrame()
        self.extra_geometry_widget.setObjectName("MachiningGeometryCard")
        self.extra_geometry_widget.setStyleSheet(
            "QFrame#MachiningGeometryCard { background-color:#FFFFFF; border:1px solid #D3DCE6; border-radius:8px; }"
        )
        extra_layout = QtWidgets.QVBoxLayout(self.extra_geometry_widget)
        extra_layout.setContentsMargins(10, 8, 10, 8)
        extra_layout.setSpacing(5)
        title_row = QtWidgets.QHBoxLayout()
        title_row.setSpacing(6)
        extra_title = QtWidgets.QLabel("GEOMETRIAS PARA USINAR")
        extra_title.setObjectName("Section")
        title_row.addWidget(extra_title)
        title_row.addStretch(1)
        self.geometry_help_btn = QtWidgets.QToolButton()
        self.geometry_help_btn.setText("?")
        self.geometry_help_btn.setFixedSize(22, 22)
        self.geometry_help_btn.setToolTip("Abrir ajuda desta operação")
        self.geometry_help_btn.setStyleSheet(
            "QToolButton { border:1px solid #C5D0DD; border-radius:11px; background:#FFFFFF; color:#0B6FD6;"
            " font-weight:700; padding:0; } QToolButton:hover { background:#F2F7FD; }"
        )
        self.geometry_help_btn.clicked.connect(self._on_geometry_help)
        title_row.addWidget(self.geometry_help_btn)
        extra_layout.addLayout(title_row)
        extra_row = QtWidgets.QHBoxLayout()
        extra_row.setSpacing(6)
        self.extra_group_combo = QtWidgets.QComboBox()
        self.extra_group_combo.addItem("Geometria principal (contorno / face)", "primary")
        for key in MACHINING_EXTRA_KEYS:
            self.extra_group_combo.addItem(EXTRA_GEOMETRY_GROUPS[key], key)
        self.extra_group_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.extra_group_combo.setMinimumContentsLength(18)
        self.extra_group_combo.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.extra_group_combo.setToolTip(
            "Tipo de geometria para usinar: Geometria principal, Cut Area/Pocket Selection, "
            "Wall Geometry ou Trim Boundary/Stock Contour."
        )
        self.extra_group_combo.currentIndexChanged.connect(self._on_extra_group_changed)
        extra_row.addWidget(self.extra_group_combo, 1)
        self.extra_select_btn = QtWidgets.QPushButton("Selecionar…")
        self.extra_select_btn.setIcon(QtGui.QIcon(icon_path("mill_contour")))
        self.extra_select_btn.setToolTip("Seleciona no modelo a geometria do tipo escolhido acima (usinar).")
        self.extra_select_btn.clicked.connect(self._on_machining_select_clicked)
        extra_row.addWidget(self.extra_select_btn)
        self.extra_clear_btn = QtWidgets.QPushButton("Limpar")
        self.extra_clear_btn.setToolTip("Remover a geometria do tipo escolhido acima.")
        self.extra_clear_btn.clicked.connect(self._on_machining_clear_clicked)
        extra_row.addWidget(self.extra_clear_btn)
        extra_layout.addLayout(extra_row)
        self.extra_auto_walls_check = QtWidgets.QCheckBox("Walls automáticas (faces adjacentes à Cut Area)")
        self.extra_auto_walls_check.setChecked(True)
        self.extra_auto_walls_check.setToolTip("Detecta as faces de parede adjacentes à área de corte (Cut Area).")
        extra_layout.addWidget(self.extra_auto_walls_check)
        self.extra_geometry_list = QtWidgets.QListWidget()
        self.extra_geometry_list.setMinimumHeight(54)
        self.extra_geometry_list.setMaximumHeight(88)
        self.extra_geometry_list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.extra_geometry_list.itemSelectionChanged.connect(self._on_geometry_item_selection_changed)
        extra_layout.addWidget(self.extra_geometry_list)
        item_btns = QtWidgets.QHBoxLayout()
        item_btns.setSpacing(6)
        self.extra_remove_item_btn = QtWidgets.QPushButton("Remover item")
        self.extra_remove_item_btn.setToolTip("Remover o item marcado na lista de geometrias para usinar.")
        self.extra_remove_item_btn.clicked.connect(self._on_remove_machining_item)
        item_btns.addWidget(self.extra_remove_item_btn)
        self.extra_replace_item_btn = QtWidgets.QPushButton("Substituir item…")
        self.extra_replace_item_btn.setToolTip("Escolher outra geometria no modelo para substituir o item marcado.")
        self.extra_replace_item_btn.clicked.connect(self._on_replace_machining_item)
        item_btns.addWidget(self.extra_replace_item_btn)
        item_btns.addStretch(1)
        extra_layout.addLayout(item_btns)
        self.geometry_info = QtWidgets.QLabel("")
        self.geometry_info.setWordWrap(True)
        self.geometry_info.setStyleSheet("color:#33475E;")
        extra_layout.addWidget(self.geometry_info)
        layout.addWidget(self.extra_geometry_widget)
        # Compatibilidade de atributos usados por testes/outros trechos.
        self._geometry_info_frame = self.extra_geometry_widget
        self.select_contour_btn = self.extra_select_btn
        self.clear_contour_btn = self.extra_clear_btn
        self.contour_list = self.extra_geometry_list

        # Cartão 2 — Geometrias a evitar (Check / Avoid), separado da usinagem.
        self.avoid_geometry_widget = QtWidgets.QFrame()
        self.avoid_geometry_widget.setObjectName("AvoidGeometryCard")
        self.avoid_geometry_widget.setStyleSheet(
            "QFrame#AvoidGeometryCard { background-color:#FFFFFF; border:1px solid #D3DCE6; border-radius:8px; }"
        )
        avoid_layout = QtWidgets.QVBoxLayout(self.avoid_geometry_widget)
        avoid_layout.setContentsMargins(10, 8, 10, 8)
        avoid_layout.setSpacing(5)
        avoid_title = QtWidgets.QLabel("GEOMETRIAS A EVITAR (Check / Avoid)")
        avoid_title.setObjectName("Section")
        self.avoid_title_label = avoid_title
        avoid_layout.addWidget(avoid_title)
        avoid_row = QtWidgets.QHBoxLayout()
        avoid_row.setSpacing(6)
        self.avoid_select_btn = QtWidgets.QPushButton("Selecionar geometrias a evitar…")
        self.avoid_select_btn.setIcon(QtGui.QIcon(icon_path("mill_contour")))
        self.avoid_select_btn.setToolTip("Seleciona faces, corpos ou contornos que a ferramenta deve EVITAR.")
        self.avoid_select_btn.clicked.connect(self._on_avoid_select_clicked)
        avoid_row.addWidget(self.avoid_select_btn, 1)
        self.avoid_clear_btn = QtWidgets.QPushButton("Limpar")
        self.avoid_clear_btn.setToolTip("Remover todas as geometrias a evitar desta operação.")
        self.avoid_clear_btn.clicked.connect(self._on_avoid_clear_clicked)
        avoid_row.addWidget(self.avoid_clear_btn)
        avoid_layout.addLayout(avoid_row)
        self.avoid_geometry_list = QtWidgets.QListWidget()
        self.avoid_geometry_list.setMinimumHeight(54)
        self.avoid_geometry_list.setMaximumHeight(88)
        self.avoid_geometry_list.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.avoid_geometry_list.itemSelectionChanged.connect(self._on_avoid_item_selection_changed)
        avoid_layout.addWidget(self.avoid_geometry_list)
        avoid_item_btns = QtWidgets.QHBoxLayout()
        avoid_item_btns.setSpacing(6)
        self.avoid_remove_item_btn = QtWidgets.QPushButton("Remover item")
        self.avoid_remove_item_btn.setToolTip("Remover o item marcado da lista de geometrias a evitar.")
        self.avoid_remove_item_btn.clicked.connect(self._on_remove_avoid_item)
        avoid_item_btns.addWidget(self.avoid_remove_item_btn)
        self.avoid_replace_item_btn = QtWidgets.QPushButton("Substituir item…")
        self.avoid_replace_item_btn.setToolTip("Escolher outra geometria no modelo para substituir o item marcado.")
        self.avoid_replace_item_btn.clicked.connect(self._on_replace_avoid_item)
        avoid_item_btns.addWidget(self.avoid_replace_item_btn)
        avoid_item_btns.addStretch(1)
        avoid_layout.addLayout(avoid_item_btns)
        layout.addWidget(self.avoid_geometry_widget)
        # E6: ponto de sincronismo dos 4 eixos escolhido no modelo.
        self.wire_sync_widget = QtWidgets.QWidget()
        sync_layout = QtWidgets.QHBoxLayout(self.wire_sync_widget)
        sync_layout.setContentsMargins(12, 2, 12, 2)
        sync_layout.setSpacing(6)
        self.wire_sync_label = QtWidgets.QLabel("Sincronismo 4 eixos: automático")
        self.wire_sync_label.setObjectName("Muted")
        self.wire_sync_label.setWordWrap(True)
        sync_layout.addWidget(self.wire_sync_label, 1)
        self.wire_sync_pick_btn = QtWidgets.QPushButton("Escolher ponto de sincronismo…")
        self.wire_sync_pick_btn.setToolTip(
            "Clique no ponto do modelo que deve sincronizar os perfis superior e inferior (4 eixos)."
        )
        self.wire_sync_pick_btn.clicked.connect(lambda _c=False: self._pick_wire_sync())
        sync_layout.addWidget(self.wire_sync_pick_btn)
        self.wire_sync_clear_btn = QtWidgets.QPushButton("Limpar")
        self.wire_sync_clear_btn.setToolTip("Voltar ao sincronismo automático por vértices mais próximos.")
        self.wire_sync_clear_btn.clicked.connect(lambda _c=False: self._clear_wire_sync())
        sync_layout.addWidget(self.wire_sync_clear_btn)
        layout.addWidget(self.wire_sync_widget)
        # P2: trecho do perfil do torno escolhido no modelo (início/fim + extensões).
        self.lathe_trim_widget = QtWidgets.QWidget()
        trim_layout = QtWidgets.QHBoxLayout(self.lathe_trim_widget)
        trim_layout.setContentsMargins(12, 2, 12, 2)
        trim_layout.setSpacing(6)
        self.lathe_trim_label = QtWidgets.QLabel("Trecho do perfil: perfil inteiro")
        self.lathe_trim_label.setObjectName("Muted")
        self.lathe_trim_label.setWordWrap(True)
        trim_layout.addWidget(self.lathe_trim_label, 1)
        self.lathe_trim_start_btn = QtWidgets.QPushButton("Início no modelo…")
        self.lathe_trim_start_btn.setToolTip("Clique um ponto do perfil para definir o início do trecho usinado.")
        self.lathe_trim_start_btn.clicked.connect(lambda _c=False: self._pick_profile_trim("start"))
        trim_layout.addWidget(self.lathe_trim_start_btn)
        self.lathe_trim_end_btn = QtWidgets.QPushButton("Fim no modelo…")
        self.lathe_trim_end_btn.setToolTip("Clique um ponto do perfil para definir o fim do trecho usinado.")
        self.lathe_trim_end_btn.clicked.connect(lambda _c=False: self._pick_profile_trim("end"))
        trim_layout.addWidget(self.lathe_trim_end_btn)
        self.lathe_trim_clear_btn = QtWidgets.QPushButton("Limpar trecho")
        self.lathe_trim_clear_btn.clicked.connect(self._clear_profile_trim)
        trim_layout.addWidget(self.lathe_trim_clear_btn)
        layout.addWidget(self.lathe_trim_widget)
        layout.addStretch(1)
        geom_scroll = QtWidgets.QScrollArea()
        geom_scroll.setObjectName("GeometryScroll")
        geom_scroll.setWidgetResizable(True)
        geom_scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        geom_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        geom_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        page.setStyleSheet("background: transparent;")
        geom_scroll.setWidget(page)
        geom_outer = QtWidgets.QWidget()
        geom_outer_layout = QtWidgets.QVBoxLayout(geom_outer)
        geom_outer_layout.setContentsMargins(0, 0, 0, 0)
        geom_outer_layout.setSpacing(0)
        geom_outer_layout.addWidget(geom_scroll)
        self.tabs.addTab(geom_outer, "Geometria")

    def _build_heights_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        intro = QtWidgets.QLabel(
            "As alturas seguem o padrão definido no Setup. Alterar um campo nesta aba cria uma exceção "
            "somente para esta operação; “Do setup” volta a herdar o padrão do setup."
        )
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        intro.setContentsMargins(12, 10, 12, 0)
        layout.addWidget(intro)
        form = self._form((12, 8, 12, 4))
        for key in ("clearance", "retract", "feed", "top", "bottom"):
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(6)
            ref_combo = QtWidgets.QComboBox()
            for ref in op.HEIGHT_REFERENCES[key]:
                ref_combo.addItem(op.REFERENCE_LABELS[ref], ref)
            ref_combo.currentIndexChanged.connect(lambda _i, k=key: self._on_height_combo_changed(k))
            offset_spin = self._spin(-100000.0, 100000.0, 2, 0.5)
            try:
                offset_spin.valueChanged.disconnect(self._on_changed)
            except Exception:
                pass
            offset_spin.valueChanged.connect(lambda _v, k=key: self._on_height_field_changed(k))
            offset_spin.setMinimumWidth(112)
            z_label = QtWidgets.QLabel("Z = — mm")
            z_label.setMinimumWidth(90)
            z_label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            z_label.setStyleSheet("color:#0B6FD6; font-weight:600;")
            reset_btn = QtWidgets.QToolButton()
            reset_btn.setText("Do setup")
            reset_btn.setToolTip("Voltar a seguir o padrão de alturas definido no setup")
            reset_btn.setFixedWidth(68)
            reset_btn.clicked.connect(lambda _checked=False, k=key: self._on_height_reset(k))
            row.addWidget(ref_combo, 1)
            row.addWidget(offset_spin)
            row.addWidget(z_label)
            row.addWidget(reset_btn)
            form.addRow(op.HEIGHT_LABELS[key], row)
            self._height_widgets[key] = {
                "from": ref_combo, "offset": offset_spin, "z": z_label, "reset": reset_btn,
            }
        layout.addLayout(form)
        self.heights_diagram = HeightsDiagram()
        # Gráfico retirado da aba Alturas (pouco útil); mantido oculto para o código
        # que ainda atualiza os níveis.
        self.heights_diagram.setVisible(False)
        hint = QtWidgets.QLabel(
            "Cada altura é uma referência mais um deslocamento. O plano de clearance é absoluto em Z; "
            "as demais partem do estoque ou do modelo. O padrão de cada altura é definido no Setup."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        hint.setContentsMargins(12, 0, 12, 8)
        layout.addWidget(hint)
        layout.addStretch(1)
        self.tabs.addTab(page, "Alturas")

    def _build_passes_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        form = self._form()
        self.multiple_depths_check = QtWidgets.QCheckBox("Profundidades múltiplas")
        self.multiple_depths_check.setChecked(True)
        self.multiple_depths_check.toggled.connect(self._on_changed)
        form.addRow("", self.multiple_depths_check)
        self.max_stepdown_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        form.addRow("Profundidade máxima por passe", self.max_stepdown_spin)
        self.stepover_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        form.addRow("Passo lateral", self.stepover_spin)
        self.stepover_min_spin = self._spin(0.0, 1000.0, 2, 0.25, " mm")
        self.stepover_min_spin.setToolTip("Passo lateral mínimo da cavidade: limita o passo efetivo por baixo.")
        form.addRow("Passo lateral mínimo", self.stepover_min_spin)
        self.stepover_max_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.stepover_max_spin.setToolTip("Passo lateral máximo da cavidade (0 = usar o passo lateral informado).")
        form.addRow("Passo lateral máximo", self.stepover_max_spin)
        self.pocket_pattern_combo = self._combo(op.POCKET_PATTERNS)
        self.pocket_pattern_combo.setToolTip(
            "Padrão do desbaste: offsets concêntricos, espiral contínua, morph, "
            "zigue-zague (vai-e-volta) ou paralelo (um sentido)."
        )
        form.addRow("Padrão da cavidade", self.pocket_pattern_combo)
        self.pocket_pattern_combo.currentIndexChanged.connect(
            lambda *_a: (None if self._loading else self._update_kind_visibility())
        )
        self.pocket_start_combo = self._combo(op.POCKET_STARTS)
        self.pocket_start_combo.setToolTip(
            "Ordem dos laços concêntricos: começar junto às paredes e ir para o centro, "
            "ou começar no centro e ir para as paredes."
        )
        form.addRow("Sentido dos laços", self.pocket_start_combo)
        self.pocket_angle_spin = self._spin(-180.0, 180.0, 1, 15.0, "°")
        self.pocket_angle_spin.setToolTip(
            "Ângulo das linhas do zigue-zague/paralelo em relação ao eixo X do WCS. "
            "Ao final é feito um passe de contorno nas paredes e ilhas."
        )
        form.addRow("Ângulo das linhas", self.pocket_angle_spin)
        self.stock_radial_spin = self._spin(0.0, 100.0, 2, 0.1, " mm")
        form.addRow("Sobremetal radial", self.stock_radial_spin)
        self.stock_axial_spin = self._spin(0.0, 100.0, 2, 0.1, " mm")
        form.addRow("Sobremetal axial", self.stock_axial_spin)
        self.finish_passes_spin = self._int_spin(0, 20, 1)
        form.addRow("Passes de acabamento", self.finish_passes_spin)
        self.finish_stepover_spin = self._spin(0.0, 100.0, 2, 0.05, " mm")
        form.addRow("Passo de acabamento", self.finish_stepover_spin)
        self.radial_rough_passes_spin = self._int_spin(1, 50, 1)
        self.radial_rough_passes_spin.setToolTip("Quantidade de passes radiais de desbaste no contorno (além do passe base).")
        form.addRow("Passes radiais de desbaste", self.radial_rough_passes_spin)
        self.radial_rough_stepover_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.radial_rough_stepover_spin.setToolTip("Distância radial entre passes de desbaste (0 = usa o passo de acabamento).")
        form.addRow("Passo radial de desbaste", self.radial_rough_stepover_spin)
        self.bottom_finish_passes_spin = self._int_spin(0, 20, 1)
        self.bottom_finish_passes_spin.setToolTip("Passes de acabamento extras no fundo, separados dos passes radiais.")
        form.addRow("Acabamento no fundo", self.bottom_finish_passes_spin)
        self.spring_pass_check = QtWidgets.QCheckBox("Passe de mola (repetir acabamento no fundo)")
        self.spring_pass_check.setToolTip("Repete o acabamento no fundo para aliviar a flexão da ferramenta.")
        self.spring_pass_check.toggled.connect(self._on_changed)
        form.addRow("", self.spring_pass_check)
        self.depth_order_combo = self._combo(op.DEPTH_ORDERS)
        self.depth_order_combo.setToolTip("Na cavidade: usinar todos os níveis de uma cavidade ou cada profundidade em todas as cavidades.")
        form.addRow("Ordem das profundidades", self.depth_order_combo)
        self.tolerance_spin = self._spin(0.0, 10.0, 3, 0.01, " mm")
        self.tolerance_spin.setToolTip(
            "Tolerância cordal da operação em mm (0 = preservar pontos). "
            "Use 0,01 para acabamento e 0,03 para desbaste; o padrão vem do Setup."
        )
        form.addRow("Tolerância", self.tolerance_spin)
        self.smoothing_spin = self._int_spin(0, 10, 1)
        self.smoothing_spin.setToolTip("Iterações de suavização Chaikin dos contornos (0 = desligada).")
        form.addRow("Suavização", self.smoothing_spin)
        self.taper_angle_spin = self._spin(0.0, 89.0, 2, 0.5, "°")
        self.taper_angle_spin.setToolTip("Inclinação (taper) das paredes do contorno em graus.")
        form.addRow("Inclinação da parede", self.taper_angle_spin)
        self.chamfer_width_spin = self._spin(0.0, 50.0, 3, 0.1, " mm")
        self.chamfer_width_spin.setToolTip("Largura do chanfro medida a partir da aresta do contorno.")
        form.addRow("Largura do chanfro", self.chamfer_width_spin)
        self.chamfer_tip_offset_spin = self._spin(0.0, 50.0, 3, 0.1, " mm")
        self.chamfer_tip_offset_spin.setToolTip(
            "Quanto a ponta da fresa desce além do fim do chanfro (evita usinar com a ponta)."
        )
        form.addRow("Tip offset", self.chamfer_tip_offset_spin)
        self.tabs_check = QtWidgets.QCheckBox("Abas de fixação (tabs)")
        self.tabs_check.setToolTip("Deixa abas de material no contorno para segurar a peça.")
        self.tabs_check.toggled.connect(self._on_changed)
        form.addRow("", self.tabs_check)
        self.tab_mode_combo = self._combo(op.TAB_MODES)
        form.addRow("Posição das abas", self.tab_mode_combo)
        self.tab_count_spin = self._int_spin(0, 50, 1)
        self.tab_count_spin.setToolTip("Quantidade de abas distribuídas no perímetro (modo Quantidade).")
        form.addRow("Quantidade de abas", self.tab_count_spin)
        self.tab_positions_edit = QtWidgets.QLineEdit()
        self.tab_positions_edit.setPlaceholderText("Ex.: 0, 90, 180, 270")
        self.tab_positions_edit.setToolTip("Posições das abas em graus ao longo do perímetro (modo Posições).")
        self.tab_positions_edit.textChanged.connect(self._on_changed)
        form.addRow("Posições (graus)", self.tab_positions_edit)
        self.tab_width_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.tab_width_spin.setToolTip("Largura de cada aba ao longo do contorno.")
        form.addRow("Largura da aba", self.tab_width_spin)
        self.tab_height_spin = self._spin(0.0, 1000.0, 2, 0.25, " mm")
        self.tab_height_spin.setToolTip("Altura da aba a partir do fundo da operação.")
        form.addRow("Altura da aba", self.tab_height_spin)
        self.tab_angle_spin = self._spin(-360.0, 360.0, 1, 5.0, "°")
        self.tab_angle_spin.setToolTip("Ângulo inicial das abas no modo Quantidade.")
        form.addRow("Ângulo inicial das abas", self.tab_angle_spin)
        self.tab_shape_combo = self._combo(op.TAB_SHAPES)
        form.addRow("Forma da aba", self.tab_shape_combo)
        self.open_ext_widget = QtWidgets.QWidget()
        ext_row = QtWidgets.QHBoxLayout(self.open_ext_widget)
        ext_row.setContentsMargins(0, 0, 0, 0)
        ext_row.setSpacing(8)
        self.open_ext_start_spin = self._spin(0.0, 10000.0, 2, 0.5, " mm")
        self.open_ext_end_spin = self._spin(0.0, 10000.0, 2, 0.5, " mm")
        self.open_ext_start_spin.setToolTip("Extensão tangencial no início de contornos abertos.")
        self.open_ext_end_spin.setToolTip("Extensão tangencial no fim de contornos abertos.")
        ext_row.addWidget(QtWidgets.QLabel("Início"))
        ext_row.addWidget(self.open_ext_start_spin, 1)
        ext_row.addWidget(QtWidgets.QLabel("Fim"))
        ext_row.addWidget(self.open_ext_end_spin, 1)
        form.addRow("Extensão contorno aberto", self.open_ext_widget)
        self.rest_machining_check = QtWidgets.QCheckBox("Usinagem de sobra (rest machining)")
        self.rest_machining_check.setToolTip("Gera passe extra de sobra com base no diâmetro da ferramenta anterior.")
        self.rest_machining_check.toggled.connect(self._on_changed)
        form.addRow("", self.rest_machining_check)
        self.rest_tool_diameter_spin = self._spin(0.0, 1000.0, 2, 1.0, " mm")
        self.rest_tool_diameter_spin.setToolTip("Diâmetro da ferramenta anterior (maior) para calcular a sobra.")
        form.addRow("Ø ferramenta anterior", self.rest_tool_diameter_spin)
        self.finish_depth_spin = self._spin(0.0, 1000.0, 2, 0.25, " mm")
        self.finish_depth_spin.setToolTip("Profundidade de cada passe fino de acabamento em Z (0 = desligado).")
        form.addRow("Profundidade de acabamento (Z)", self.finish_depth_spin)
        self.finish_depth_passes_spin = self._int_spin(0, 100, 1)
        self.finish_depth_passes_spin.setToolTip("Número de passes finos de acabamento em Z no fundo.")
        form.addRow("Passes de acabamento (Z)", self.finish_depth_passes_spin)
        self.pocket_corner_radius_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.pocket_corner_radius_spin.setToolTip("Raio para arredondar cantos vivos dos laços da cavidade (0 = desligado).")
        form.addRow("Cantos arredondados (cavidade)", self.pocket_corner_radius_spin)
        self.adaptive_min_radius_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.adaptive_min_radius_spin.setToolTip("Raio mínimo dos laços do Adaptive (0 = desligado).")
        form.addRow("Raio mínimo de corte (Adaptive)", self.adaptive_min_radius_spin)
        self.adaptive_min_radius_spin.valueChanged.connect(lambda *_a: self._refresh_adaptive_notes())
        self.adaptive_note_label = QtWidgets.QLabel("")
        self.adaptive_note_label.setObjectName("StatusWarn")
        self.adaptive_note_label.setWordWrap(True)
        self.adaptive_note_label.setVisible(False)
        form.addRow("", self.adaptive_note_label)
        self.flat_area_detection_check = QtWidgets.QCheckBox("Detectar áreas planas do modelo")
        self.flat_area_detection_check.setToolTip(
            "Acrescenta níveis Z de faces horizontais planas do modelo dentro da faixa de usinagem."
        )
        self.flat_area_detection_check.toggled.connect(self._on_changed)
        form.addRow("", self.flat_area_detection_check)
        self.pre_drill_entry_check = QtWidgets.QCheckBox("Pré-furar ponto de entrada")
        self.pre_drill_entry_check.setToolTip(
            "Antes do percurso, executa pré-furação (picadas) no ponto de entrada escolhido ou no primeiro corte."
        )
        self.pre_drill_entry_check.toggled.connect(self._on_changed)
        form.addRow("", self.pre_drill_entry_check)
        self.pre_drill_depth_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.pre_drill_depth_spin.setToolTip("Profundidade da pré-furação abaixo do topo (0 = até o fundo da operação).")
        form.addRow("Profundidade da pré-furação", self.pre_drill_depth_spin)
        self.bore_diameter_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.bore_diameter_spin.setToolTip("Diâmetro final do furo fresado (0 = diâmetro do furo selecionado).")
        form.addRow("Ø final do furo", self.bore_diameter_spin)
        self.bore_pitch_mode_combo = self._combo(op.BORE_PITCH_MODES)
        self.bore_pitch_mode_combo.setToolTip(
            "Como definir a descida da hélice: passo por volta (mm) ou ângulo da rampa (°)."
        )
        self.bore_pitch_mode_combo.currentIndexChanged.connect(lambda _i: self._refresh_bore_widgets())
        form.addRow("Descida da hélice", self.bore_pitch_mode_combo)
        self.bore_pitch_spin = self._spin(0.05, 100.0, 2, 0.1, " mm/volta")
        self.bore_pitch_spin.setToolTip("Helical Pitch (Fusion): passo helicoidal do Bore (descida por volta).")
        form.addRow("Passo helicoidal", self.bore_pitch_spin)
        self.bore_ramp_angle_spin = self._spin(0.1, 45.0, 2, 0.5, " °")
        self.bore_ramp_angle_spin.setToolTip(
            "Ângulo da rampa helicoidal. Passo resultante = π × Ø do caminho × tan(ângulo)."
        )
        form.addRow("Ângulo da rampa", self.bore_ramp_angle_spin)
        self.bore_direction_combo = self._combo(op.BORE_DIRECTIONS)
        self.bore_direction_combo.setToolTip("Sentido da hélice no furo (fuso M03).")
        form.addRow("Sentido", self.bore_direction_combo)
        self.bore_bottom_pass_check = QtWidgets.QCheckBox("Volta completa no fundo")
        self.bore_bottom_pass_check.setToolTip(
            "Depois da hélice, dá uma volta inteira na profundidade final para deixar o fundo plano."
        )
        self.bore_bottom_pass_check.toggled.connect(self._on_changed)
        form.addRow("", self.bore_bottom_pass_check)
        self.bore_depth_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.bore_depth_spin.setToolTip("Profundidade do Bore a partir do topo (0 = profundidade do furo).")
        form.addRow("Profundidade da hélice", self.bore_depth_spin)
        self.circle_mode_combo = self._combo(op.CIRCLE_MODES)
        form.addRow("Modo do Circular", self.circle_mode_combo)
        self.circle_diameter_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.circle_diameter_spin.setToolTip("Diâmetro acabado do furo/pino circular (0 = detectado).")
        form.addRow("Ø do Circular", self.circle_diameter_spin)
        self.circle_offset_spin = self._spin(-1000.0, 1000.0, 2, 0.25, " mm")
        self.circle_offset_spin.setToolTip("Offset radial adicional do caminho circular.")
        form.addRow("Offset radial", self.circle_offset_spin)
        self.thread_mode_combo = self._combo(op.THREAD_MODES)
        form.addRow("Modo da rosca", self.thread_mode_combo)
        self.thread_diameter_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.thread_diameter_spin.setToolTip("Diâmetro nominal da rosca (0 = detectado).")
        form.addRow("Ø da rosca", self.thread_diameter_spin)
        self.thread_pitch_spin = self._spin(0.05, 100.0, 3, 0.1, " mm")
        self.thread_pitch_spin.setToolTip("Passo da rosca em mm por revolução.")
        form.addRow("Passo da rosca", self.thread_pitch_spin)
        self.thread_starts_spin = self._int_spin(1, 12, 1)
        self.thread_starts_spin.setToolTip("Número de entradas/princípios da rosca.")
        form.addRow("Entradas da rosca", self.thread_starts_spin)
        self.trace_offset_spin = self._spin(-1000.0, 1000.0, 2, 0.25, " mm")
        self.trace_offset_spin.setToolTip("Offset vertical aplicado à curva 3D seguida pelo Trace.")
        form.addRow("Offset Z do Trace", self.trace_offset_spin)
        self.engrave_depth_spin = self._spin(0.01, 1000.0, 2, 0.05, " mm")
        self.engrave_depth_spin.setToolTip("Profundidade total de gravação abaixo do topo.")
        form.addRow("Profundidade do Engrave", self.engrave_depth_spin)
        self.engrave_passes_spin = self._int_spin(1, 20, 1)
        self.engrave_passes_spin.setToolTip("Número de passes de profundidade da gravação.")
        form.addRow("Passes do Engrave", self.engrave_passes_spin)
        self.engrave_width_spin = self._spin(0.0, 100.0, 2, 0.1, " mm")
        self.engrave_width_spin.setToolTip("Largura da gravação em V (0 = não limita pela ponta da ferramenta).")
        form.addRow("Largura do Engrave", self.engrave_width_spin)
        self.adaptive_load_spin = self._spin(1.0, 90.0, 1, 5.0, " %")
        self.adaptive_load_spin.setToolTip(
            "Optimal Load: engajamento radial máximo constante do Adaptive em % do diâmetro da ferramenta. "
            "Para desbaste, o típico é 10–30% do Ø (0,1–0,3 × D), conforme material e rigidez."
        )
        form.addRow("Carga radial (Optimal Load)", self.adaptive_load_spin)
        # --- Parâmetros 3D e de torneamento (campos próprios por estratégia)
        self.stock_3d_spin = self._spin(0.0, 100.0, 2, 0.1, " mm")
        self.stock_3d_spin.setToolTip("Sobremetal 3D (mesmo valor em XY e Z).")
        form.addRow("Sobremetal 3D", self.stock_3d_spin)
        self.waterline_min_slope_spin = self._spin(0.0, 90.0, 1, 5.0, "°")
        self.waterline_max_slope_spin = self._spin(0.0, 90.0, 1, 5.0, "°")
        form.addRow("Inclinação mín. (waterline)", self.waterline_min_slope_spin)
        form.addRow("Inclinação máx. (waterline)", self.waterline_max_slope_spin)
        self.rough_stepover_spin = self._spin(1.0, 90.0, 1, 5.0, " %")
        self.rough_stepover_spin.setToolTip("Passo lateral do desbaste 3D em % do diâmetro da ferramenta.")
        form.addRow("Passo desbaste 3D", self.rough_stepover_spin)
        self.scallop_height_spin = self._spin(0.001, 100.0, 3, 0.01, " mm")
        self.scallop_height_spin.setToolTip("Altura de crista (scallop) para calcular o passo lateral.")
        form.addRow("Altura de crista", self.scallop_height_spin)
        self.steep_angle_spin = self._spin(0.0, 89.0, 1, 5.0, "°")
        self.steep_angle_spin.setToolTip("Ângulo que separa paredes íngremes (contorno 3D) das rasas (paralelo).")
        form.addRow("Ângulo Aço e raso", self.steep_angle_spin)
        self.pencil_min_angle_spin = self._spin(0.0, 180.0, 1, 5.0, "°")
        self.pencil_min_angle_spin.setToolTip("Ângulo mínimo entre faces para o Pencil seguir a aresta.")
        form.addRow("Ângulo mín. (Pencil)", self.pencil_min_angle_spin)
        self.pencil_depth_spin = self._spin(0.0, 100.0, 2, 0.1, " mm")
        form.addRow("Profundidade (Pencil)", self.pencil_depth_spin)
        self.rest_previous_diameter_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.rest_threshold_spin = self._spin(0.0, 100.0, 2, 0.01, " mm")
        form.addRow("Ø ferramenta anterior (sobra)", self.rest_previous_diameter_spin)
        form.addRow("Limiar da sobra 3D", self.rest_threshold_spin)
        self.lathe_profile_start_ext_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.lathe_profile_end_ext_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        form.addRow("Extensão inicial (torno)", self.lathe_profile_start_ext_spin)
        form.addRow("Extensão final (torno)", self.lathe_profile_end_ext_spin)
        self.lathe_hole_depth_spin = self._spin(0.0, 10000.0, 2, 0.5, " mm")
        self.lathe_hole_depth_spin.setToolTip("Profundidade do furo axial no torno (0 = até o fundo do modelo).")
        form.addRow("Profundidade do furo (torno)", self.lathe_hole_depth_spin)
        self.lathe_groove_z_spin = self._spin(-10000.0, 10000.0, 2, 0.5, " mm")
        self.lathe_groove_width_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.lathe_groove_depth_spin = self._spin(0.01, 1000.0, 2, 0.25, " mm")
        self.lathe_groove_overlap_spin = self._spin(0.0, 99.0, 1, 5.0, " %")
        self.lathe_groove_peck_spin = self._spin(0.0, 100.0, 2, 0.25, " mm")
        self.lathe_groove_finish_check = QtWidgets.QCheckBox("Acabamento do canal (paredes e fundo)")
        self.lathe_groove_finish_check.toggled.connect(self._on_changed)
        form.addRow("Z do canal", self.lathe_groove_z_spin)
        form.addRow("Largura do canal", self.lathe_groove_width_spin)
        form.addRow("Profundidade do canal", self.lathe_groove_depth_spin)
        form.addRow("Sobreposição do canal", self.lathe_groove_overlap_spin)
        form.addRow("Quebra-cavaco do canal", self.lathe_groove_peck_spin)
        form.addRow("", self.lathe_groove_finish_check)
        self.lathe_partoff_z_spin = self._spin(-10000.0, 10000.0, 2, 0.5, " mm")
        self.lathe_partoff_feed_red_spin = self._spin(5.0, 100.0, 1, 5.0, " %")
        form.addRow("Z do corte (torno)", self.lathe_partoff_z_spin)
        form.addRow("Redução de avanço no centro", self.lathe_partoff_feed_red_spin)
        self.lathe_thread_length_spin = self._spin(0.01, 10000.0, 2, 0.5, " mm")
        self.lathe_thread_clearance_spin = self._spin(0.0, 100.0, 2, 0.5, " mm")
        self.lathe_thread_finish_spin = self._int_spin(0, 99, 1)
        self.lathe_thread_chamfer_spin = self._int_spin(0, 99, 1)
        self.lathe_thread_spring_spin = self._int_spin(0, 99, 1)
        form.addRow("Comprimento da rosca (torno)", self.lathe_thread_length_spin)
        form.addRow("Folga de aceleração da rosca", self.lathe_thread_clearance_spin)
        form.addRow("Passes de acabamento (rosca)", self.lathe_thread_finish_spin)
        form.addRow("Chanfro da rosca", self.lathe_thread_chamfer_spin)
        form.addRow("Passadas vazias (rosca)", self.lathe_thread_spring_spin)
        self.face_pattern_combo = self._combo(op.FACE_PATTERNS)
        self.face_pattern_combo.setToolTip(
            "Padrão do faceamento: linhas paralelas (zigue-zague ou mão única) ou espiral concêntrica."
        )
        form.addRow("Padrão do faceamento", self.face_pattern_combo)
        self.face_pattern_combo.currentIndexChanged.connect(
            lambda *_a: (None if self._loading else self._update_kind_visibility())
        )
        self.face_start_combo = self._combo(op.FACE_STARTS)
        self.face_start_combo.setToolTip(
            "Espiral da periferia para o centro (entra por fora do bruto) ou do centro "
            "para a periferia (entra no material com a rampa da aba Ligações)."
        )
        form.addRow("Sentido da espiral", self.face_start_combo)
        self.pass_direction_combo = self._combo(op.PASS_DIRECTIONS)
        form.addRow("Direção do passe", self.pass_direction_combo)
        self.pass_mode_combo = self._combo(op.PASS_MODES)
        form.addRow("Modo do passe", self.pass_mode_combo)
        self.pass_angle_spin = self._spin(-360.0, 360.0, 2, 5.0, "°")
        self.pass_angle_spin.setToolTip("Ângulo dos passes de Facear em relação ao eixo X (0 = ao longo de X).")
        form.addRow("Ângulo do passe", self.pass_angle_spin)
        self.stock_extension_spin = self._spin(0.0, 10000.0, 2, 0.5, " mm")
        self.stock_extension_spin.setToolTip("Extensão dos passes além das bordas do bruto no Facear.")
        form.addRow("Extensão além do bruto", self.stock_extension_spin)
        self.blank_distance_spin = self._spin(0.0, 10000.0, 2, 0.5, " mm")
        self.blank_distance_spin.setToolTip(
            "Sobremetal/folga em Z acima da face (0 = usar as alturas normais)."
        )
        form.addRow("Sobremetal no topo (Z)", self.blank_distance_spin)
        self.floor_stock_spin = self._spin(-1000.0, 1000.0, 2, 0.25, " mm")
        self.floor_stock_spin.setToolTip(
            "Stock to Leave no fundo: sobremetal final; negativo passa um pouco abaixo do fundo."
        )
        form.addRow("Stock to Leave (fundo)", self.floor_stock_spin)
        self.wall_stock_spin = self._spin(0.0, 1000.0, 2, 0.25, " mm")
        self.wall_stock_spin.setToolTip(
            "Stock to Leave nas paredes/limites: sobremetal extra deixado nas paredes."
        )
        form.addRow("Stock to Leave (paredes)", self.wall_stock_spin)
        self.drill_template_combo = self._combo(op.DRILL_TEMPLATES)
        self.drill_template_combo.setToolTip("Modelo reutilizável de furação: aplica ciclo e temporização; os campos continuam editáveis.")
        self.drill_template_combo.currentIndexChanged.connect(self._on_drill_template_changed)
        form.addRow("Modelo de furação", self.drill_template_combo)
        drill_tpl_row = QtWidgets.QHBoxLayout()
        drill_tpl_row.setSpacing(6)
        self.drill_template_save_btn = QtWidgets.QPushButton("Salvar…")
        self.drill_template_save_btn.setToolTip("Salvar a ferramenta/parâmetros atuais como modelo de furação reutilizável.")
        self.drill_template_save_btn.clicked.connect(self._on_save_drill_template)
        drill_tpl_row.addWidget(self.drill_template_save_btn)
        self.drill_template_apply_btn = QtWidgets.QPushButton("Criar sequência")
        self.drill_template_apply_btn.setToolTip("Criar operações reais (centro + furo + rosca ou modelo salvo) na árvore.")
        self.drill_template_apply_btn.clicked.connect(self._on_apply_drill_template)
        drill_tpl_row.addWidget(self.drill_template_apply_btn)
        self.drill_template_edit_btn = QtWidgets.QPushButton("Editar modelos…")
        self.drill_template_edit_btn.setToolTip("Abrir o editor de modelos de furação com vários passos.")
        self.drill_template_edit_btn.clicked.connect(self._on_edit_drill_templates)
        drill_tpl_row.addWidget(self.drill_template_edit_btn)
        form.addRow("", drill_tpl_row)
        self.drill_cycle_combo = self._combo(op.DRILL_CYCLES)
        self.drill_cycle_combo.currentIndexChanged.connect(lambda _i: self._refresh_drill_cycle_widgets())
        form.addRow("Ciclo de furação", self.drill_cycle_combo)
        self.drill_order_combo = self._combo(op.DRILL_ORDERS)
        self.drill_order_combo.setToolTip("Ordem dos furos: seleção original ou menor caminho (vizinho mais próximo).")
        form.addRow("Ordem dos furos", self.drill_order_combo)
        self.drill_return_plane_combo = self._combo(op.DRILL_RETURN_PLANES)
        self.drill_return_plane_combo.setToolTip(
            "G98 retorna ao plano inicial entre furos; G99 retorna ao plano R (padrão Fanuc)."
        )
        form.addRow("Plano de retorno", self.drill_return_plane_combo)
        self.dwell_spin = self._spin(0.0, 60.0, 3, 0.1, " s")
        self.dwell_spin.setToolTip("Temporização no fundo do furo (G04/G82/G89) em segundos.")
        form.addRow("Temporização no fundo", self.dwell_spin)
        self.peck_depth_spin = self._spin(0.1, 1000.0, 2, 0.5, " mm")
        form.addRow("Profundidade do pica-pau", self.peck_depth_spin)
        self.ream_allowance_spin = self._spin(0.0, 100.0, 2, 0.1, " mm")
        self.ream_allowance_spin.setToolTip("Sobremetal de diâmetro deixado pela broca anterior (informativo).")
        form.addRow("Sobremetal de alargamento", self.ream_allowance_spin)
        self.bore_shift_spin = self._spin(0.0, 5.0, 3, 0.05, " mm")
        self.bore_shift_spin.setToolTip(
            "G76: afastamento da ponta da barra após orientar o fuso, antes de sair do furo "
            "(Q no G76; Heidenhain ciclo 202)."
        )
        form.addRow("Afastamento (G76)", self.bore_shift_spin)
        self.bore_shift_dir_combo = self._combo(op.BORE_SHIFT_DIRS)
        self.bore_shift_dir_combo.setToolTip(
            "Direção do afastamento. Na Fanuc ela vem de parâmetro da máquina (5101); "
            "no Heidenhain vira Q214."
        )
        form.addRow("Direção do afastamento", self.bore_shift_dir_combo)
        self.spot_depth_spin = self._spin(0.0, 100.0, 2, 0.1, " mm")
        self.spot_depth_spin.setToolTip(
            "Profundidade do ponto de centro a partir do topo do furo. "
            "0 = automático: cone da ponta com o Ø do furo na boca."
        )
        form.addRow("Profundidade do centro", self.spot_depth_spin)
        self.counterbore_diameter_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.counterbore_diameter_spin.setToolTip(
            "Ø do rebaixo. O G82 não aumenta o diâmetro: a ferramenta precisa ter esse Ø (é conferido)."
        )
        form.addRow("Ø do rebaixo", self.counterbore_diameter_spin)
        self.counterbore_depth_spin = self._spin(0.0, 1000.0, 2, 0.25, " mm")
        self.counterbore_depth_spin.setToolTip("Profundidade do rebaixo a partir do topo do furo.")
        form.addRow("Profundidade do rebaixo", self.counterbore_depth_spin)
        self.chip_break_retract_spin = self._spin(0.0, 100.0, 2, 0.1, " mm")
        self.chip_break_retract_spin.setToolTip(
            "Recuo entre bicadas do G73. No Fanuc é parâmetro da máquina (5114); "
            "aqui vale só para a simulação."
        )
        form.addRow("Retração do quebra-cavaco", self.chip_break_retract_spin)
        self.drill_tip_through_check = QtWidgets.QCheckBox("Ponta da broca atravessa o fundo do furo")
        self.drill_tip_through_check.setToolTip(
            "Drill Tip Through Bottom (Fusion): acrescenta a ponta cônica da broca "
            "(comprimento dependente do ângulo da ponta) além da profundidade da geometria."
        )
        form.addRow("", self.drill_tip_through_check)
        self.drill_breakthrough_spin = self._spin(0.0, 1000.0, 2, 0.25, " mm")
        self.drill_breakthrough_spin.setToolTip("Profundidade extra além do fundo do furo (rompimento).")
        form.addRow("Rompimento além do fundo", self.drill_breakthrough_spin)
        self._passes_form = form
        self.stepover_spin.setToolTip("Distância máxima entre passes laterais ao facear/cavidade (mm).")
        self.max_stepdown_spin.setToolTip("Profundidade máxima removida em cada passe axial (mm).")
        self.stock_radial_spin.setToolTip(
            "Stock to Leave radial (Fusion): material deixado nas paredes/contorno além do raio da ferramenta."
        )
        self.stock_axial_spin.setToolTip(
            "Stock to Leave axial (Fusion): material deixado no fundo; a profundidade final fica acima do fundo."
        )
        self.passes_count_label = QtWidgets.QLabel("—")
        self.passes_count_label.setStyleSheet("color:#0B6FD6; font-weight:600;")
        form.addRow("Número de passes", self.passes_count_label)
        hint = QtWidgets.QLabel(
            "Com profundidades múltiplas desligadas, o corte é feito em um único passe até a altura do fundo."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        form.addRow(hint)
        layout.addLayout(form)
        # ---- Grupo do fio (erosão) — Parte 4 ----
        self.wire_group = QtWidgets.QGroupBox("Fio (erosão) — tecnologia e passadas")
        wire_form = QtWidgets.QFormLayout(self.wire_group)
        wire_form.setContentsMargins(8, 12, 8, 8)
        self.wire_diameter_spin = self._spin(0.01, 10.0, 3, 0.01, " mm")
        self.wire_gap_spin = self._spin(0.0, 10.0, 3, 0.005, " mm")
        self.wire_stock_spin = self._spin(0.0, 100.0, 3, 0.01, " mm")
        self.wire_compensation_combo = self._combo(op.WIRE_COMPENSATIONS)
        self.wire_offset_number_spin = self._int_spin(0, 999, 1)
        self.wire_condition_edit = QtWidgets.QLineEdit("C1")
        self.wire_condition_edit.setPlaceholderText("Ex.: C1 (condição de corte da máquina)")
        self.wire_feed_spin = self._spin(0.01, 10000.0, 3, 0.5, " mm/min")
        self.wire_skim_passes_spin = self._int_spin(0, 20, 1)
        self.wire_skim_offset_spin = self._spin(0.0, 100.0, 3, 0.005, " mm")
        self.wire_alternate_check = QtWidgets.QCheckBox("Alternar sentido nas passadas de acabamento")
        self.wire_alternate_check.setChecked(True)
        self.wire_taper_angle_spin = self._spin(0.0, 89.0, 2, 0.5, "°")
        self.wire_taper_mode_combo = self._combo(op.WIRE_TAPER_MODES)
        self.wire_taper_ref_combo = self._combo(op.WIRE_TAPER_REFS)
        self.wire_corner_treatment_combo = self._combo(op.WIRE_CORNER_TREATMENTS)
        self.wire_max_angle_spin = self._spin(0.01, 90.0, 2, 1.0, "°")
        self.wire_entry_type_combo = self._combo(op.WIRE_ENTRY_TYPES)
        self.wire_entry_radius_spin = self._spin(0.01, 1000.0, 2, 0.5, " mm")
        self.wire_bridge_check = QtWidgets.QCheckBox("Ponte de retenção (corte final separado)")
        self.wire_bridge_length_spin = self._spin(0.0, 10000.0, 2, 0.5, " mm")
        self.wire_bridge_stop_combo = self._combo(op.WIRE_BRIDGE_STOPS)
        self.wire_nocore_stepover_spin = self._spin(0.01, 1000.0, 2, 0.5, " mm")
        self.wire_nocore_max_passes_spin = self._int_spin(1, 500, 1)
        wire_form.addRow("Diâmetro do fio", self.wire_diameter_spin)
        wire_form.addRow("Folga de faísca (gap)", self.wire_gap_spin)
        wire_form.addRow("Sobremetal (stock)", self.wire_stock_spin)
        wire_form.addRow("Compensação do fio", self.wire_compensation_combo)
        wire_form.addRow("Número D inicial", self.wire_offset_number_spin)
        wire_form.addRow("Condição de corte", self.wire_condition_edit)
        wire_form.addRow("Avanço do fio", self.wire_feed_spin)
        wire_form.addRow("Passadas de acabamento (skim)", self.wire_skim_passes_spin)
        wire_form.addRow("Offset entre skims", self.wire_skim_offset_spin)
        wire_form.addRow("", self.wire_alternate_check)
        wire_form.addRow("Ângulo do cônico", self.wire_taper_angle_spin)
        wire_form.addRow("Modo do cônico", self.wire_taper_mode_combo)
        wire_form.addRow("Referência do cônico", self.wire_taper_ref_combo)
        wire_form.addRow("Canto", self.wire_corner_treatment_combo)
        wire_form.addRow("Ângulo máximo da máquina", self.wire_max_angle_spin)
        wire_form.addRow("Entrada/saída", self.wire_entry_type_combo)
        wire_form.addRow("Raio da entrada em arco", self.wire_entry_radius_spin)
        wire_form.addRow("", self.wire_bridge_check)
        wire_form.addRow("Comprimento da ponte", self.wire_bridge_length_spin)
        wire_form.addRow("Parada programada da ponte", self.wire_bridge_stop_combo)
        wire_form.addRow("Passo sem retalho (no-core)", self.wire_nocore_stepover_spin)
        wire_form.addRow("Máx. passadas sem retalho", self.wire_nocore_max_passes_spin)
        wire_tbl_row = QtWidgets.QWidget()
        wire_tbl_layout = QtWidgets.QVBoxLayout(wire_tbl_row)
        wire_tbl_layout.setContentsMargins(0, 0, 0, 0)
        wire_tbl_layout.setSpacing(3)
        self.wire_pass_table = QtWidgets.QTableWidget(0, 5)
        self.wire_pass_table.setHorizontalHeaderLabels(["Offset (mm)", "D", "Condição", "Avanço", "Skim"])
        self.wire_pass_table.setMinimumHeight(82)
        self.wire_pass_table.setMaximumHeight(130)
        self.wire_pass_table.horizontalHeader().setStretchLastSection(True)
        wire_tbl_layout.addWidget(self.wire_pass_table)
        self.wire_add_pass_btn = QtWidgets.QPushButton("Adicionar passada na tabela")
        self.wire_add_pass_btn.clicked.connect(self._on_wire_add_pass)
        wire_tbl_layout.addWidget(self.wire_add_pass_btn)
        wire_hint = QtWidgets.QLabel("Tabela vazia = automática (desbaste + skims). Offset da tabela é o sobremetal da passada; o offset total = raio + gap + sobremetal.")
        wire_hint.setObjectName("Muted")
        wire_hint.setWordWrap(True)
        wire_tbl_layout.addWidget(wire_hint)
        wire_form.addRow("Tabela por passada", wire_tbl_row)
        layout.addWidget(self.wire_group)
        layout.addStretch(1)
        self.tabs.addTab(page, "Passes")

    def _build_point_block(self, which: str, title: str) -> QtWidgets.QWidget:
        is_entry = which == "entry"
        qualifier = "entrada" if is_entry else "saída"
        box = QtWidgets.QGroupBox(title)
        outer = QtWidgets.QVBoxLayout(box)
        outer.setContentsMargins(6, 8, 6, 6)
        outer.setSpacing(6)

        # Cabeçalho interno (além do título da caixa): permanece visível mesmo
        # ao rolar a aba e diferencia claramente entrada de saída.
        header = QtWidgets.QLabel(
            "PONTO DE ENTRADA DO CONTORNO" if is_entry else "PONTO DE SAÍDA DO CONTORNO"
        )
        header.setStyleSheet("font-weight: 700; color: #0B6FD6; font-size: 12px;")
        outer.addWidget(header)
        desc = QtWidgets.QLabel(
            "Onde a ferramenta começa o contorno (modo automático, X/Y/Z no WCS ou ponto clicado no modelo)."
            if is_entry else
            "Onde a ferramenta termina o contorno (modo automático, X/Y/Z no WCS ou ponto clicado no modelo)."
        )
        desc.setObjectName("Muted")
        desc.setWordWrap(True)
        outer.addWidget(desc)
        box._fcam_header = header
        box._fcam_desc = desc
        if is_entry:
            self.entry_predrill_note = QtWidgets.QLabel(
                "Pré-furação ligada: a entrada é feita no furo da pré-furação; este ponto é ignorado."
            )
            self.entry_predrill_note.setObjectName("StatusWarn")
            self.entry_predrill_note.setWordWrap(True)
            self.entry_predrill_note.setVisible(False)
            outer.addWidget(self.entry_predrill_note)

        form = self._form((4, 4, 4, 4))
        form.setVerticalSpacing(5)
        mode_combo = self._combo(POINT_MODES)
        mode_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToMinimumContentsLengthWithIcon)
        mode_combo.setMinimumContentsLength(10)
        mode_combo.currentIndexChanged.connect(lambda _i, w=which: self._on_point_mode_changed(w))
        form.addRow(f"Modo do ponto de {qualifier}", mode_combo)

        # Uma coordenada por linha: cabe sempre na largura do painel sem
        # espremer os campos (a aba rola verticalmente quando necessário).
        spins: dict[str, QtWidgets.QDoubleSpinBox] = {}
        for axis in ("x", "y", "z"):
            spin = self._spin(-100000.0, 100000.0, 3, 1.0)
            spin.setToolTip(
                f"Coordenada {axis.upper()} do ponto de {qualifier} no WCS (mm)"
            )
            spins[axis] = spin
            form.addRow(f"{axis.upper()} do ponto de {qualifier} (WCS)", spin)

        pick_row = QtWidgets.QHBoxLayout()
        pick_row.setSpacing(8)
        pick_btn = QtWidgets.QPushButton("Escolher no 3D…")
        pick_btn.setIcon(QtGui.QIcon(icon_path("select")))
        pick_btn.setToolTip(
            f"Clique no modelo ou em qualquer lugar do 3D (fora do bloco vale o plano do topo do bruto) "
            f"para preencher X, Y e Z do ponto de {qualifier} (WCS)."
        )
        pick_btn.clicked.connect(lambda _checked=False, w=which: self._on_pick_point(w))
        pick_row.addWidget(pick_btn)
        point_label = QtWidgets.QLabel("Automático (gerado pela estratégia)")
        point_label.setObjectName("Muted")
        point_label.setWordWrap(True)
        point_label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        pick_row.addWidget(point_label, 1)
        form.addRow(f"Ponto de {qualifier} no modelo", pick_row)
        descent_combo = None
        if is_entry:
            descent_combo = self._combo(ENTRY_DESCENTS)
            descent_combo.setToolTip(
                "Como a ferramenta desce no ponto de entrada (Cavidade, Adaptive, Contorno, Chanfro e Canal): "
                "mergulho reto ou rampa em zigue-zague (ângulo e comprimento da Rampa de entrada). Depois avança "
                "em linha reta até o início do corte. Ponto fora do bloco = entrada sem material. "
                "Com pré-furação ligada, a entrada é pelo pré-furo."
            )
            form.addRow("Descida no ponto de entrada", descent_combo)
        outer.addLayout(form)

        # Aliases diretos para testes e código existente.
        setattr(self, f"{which}_mode_combo", mode_combo)
        setattr(self, f"{which}_x_spin", spins["x"])
        setattr(self, f"{which}_y_spin", spins["y"])
        setattr(self, f"{which}_z_spin", spins["z"])
        setattr(self, f"{which}_pick_btn", pick_btn)
        setattr(self, f"{which}_point_label", point_label)
        setattr(self, f"{which}_header_label", header)
        if descent_combo is not None:
            setattr(self, f"{which}_descent_combo", descent_combo)
        self._point_widgets[which] = {
            "mode": mode_combo, "x": spins["x"], "y": spins["y"], "z": spins["z"],
            "pick": pick_btn, "label": point_label, "title": title, "descent": descent_combo,
        }
        self._refresh_point_widget(which)
        return box

    def _refresh_point_widget(self, which: str) -> None:
        widgets = self._point_widgets.get(which)
        if widgets is None:
            return
        mode = str(widgets["mode"].currentData() or "auto")
        enabled = mode in ("absolute", "point")
        for axis in ("x", "y", "z"):
            widgets[axis].setEnabled(enabled)
        if widgets.get("descent") is not None:
            widgets["descent"].setEnabled(enabled)
        info = self._point_refs.get(which)
        if mode == "auto":
            widgets["label"].setText("Automático (gerado pela estratégia)")
        elif mode == "absolute":
            widgets["label"].setText("Digite X, Y e Z no WCS.")
        elif isinstance(info, dict) and info.get("ref"):
            label = info.get("label") or f"{info['ref'][0]} · {info['ref'][1]}"
            widgets["label"].setText(f"Ponto escolhido: {label}")
        else:
            widgets["label"].setText("Clique em “Escolher no 3D…”.")
        widgets["pick"].setEnabled(mode != "auto" or not info)

    def _on_point_mode_changed(self, which: str) -> None:
        if self._loading:
            return
        widgets = self._point_widgets.get(which)
        if widgets is None:
            return
        if str(widgets["mode"].currentData()) == "auto":
            self._point_refs.pop(which, None)
        self._refresh_point_widget(which)
        self._on_changed()

    def _set_point_widgets(self, which: str, point: dict[str, Any] | None) -> None:
        widgets = self._point_widgets.get(which)
        if widgets is None:
            return
        point = point if isinstance(point, dict) else {}
        mode = str(point.get("mode") or "auto")
        if mode not in POINT_MODES:
            mode = "auto"
        self._loading = True
        try:
            self._set_combo(widgets["mode"], mode)
            if widgets.get("descent") is not None:
                self._set_combo(widgets["descent"], str(point.get("descent") or "plunge"))
            for axis in ("x", "y", "z"):
                widgets[axis].blockSignals(True)
                try:
                    widgets[axis].setValue(float(point.get(axis, 0.0) or 0.0))
                except (TypeError, ValueError):
                    widgets[axis].setValue(0.0)
                widgets[axis].blockSignals(False)
        finally:
            self._loading = False
        ref = point.get("ref")
        if mode == "point" and isinstance(ref, (list, tuple)) and len(ref) == 2:
            self._point_refs[which] = {
                "ref": [str(ref[0]), str(ref[1])],
                "label": str(point.get("label") or f"{ref[0]} · {ref[1]}"),
            }
        else:
            self._point_refs.pop(which, None)
        self._refresh_point_widget(which)

    def _apply_linking_points(self, linking: dict[str, Any]) -> None:
        for which in ("entry", "exit"):
            self._set_point_widgets(which, linking.get(which))

    def _on_pick_point(self, which: str) -> None:
        if self._gui is None or not hasattr(self._gui, "getMainWindow"):
            self._set_status("A escolha de ponto no viewport só está disponível na interface gráfica do FreeCAD.", "warn")
            return
        res = self._run_dialog_unblocked(lambda: pick_point_nonmodal(
            self._doc, self._gui, parent=None,
            title="Ponto de entrada" if which == "entry" else "Ponto de saída",
            hint="Clique no modelo ou em qualquer lugar do 3D (fora do modelo o ponto fica no plano do topo do "
                 "bruto); o ponto é convertido para o WCS. Depois conclua.",
            plane_z=self._entry_plane_z(),
        ))
        self._apply_point_pick(which, res)

    def _entry_plane_z(self) -> float:
        """Z do mundo do plano usado no clique fora do modelo (topo do bruto)."""
        try:
            ctx = self._stock_context()
            return float(ctx.get("stock_top", 0.0)) + float(ctx.get("origin_z", 0.0))
        except Exception:
            return 0.0

    def _apply_point_pick(self, which: str, res: dict[str, Any] | None) -> None:
        if res is None:
            self._refresh_point_widget(which)
            self._on_changed()
            return
        ctx = self._stock_context()
        try:
            wx = float(res.get("x", 0.0)) - float(ctx.get("origin_x", 0.0))
            wy = float(res.get("y", 0.0)) - float(ctx.get("origin_y", 0.0))
            wz = float(res.get("z", 0.0)) - float(ctx.get("origin_z", 0.0))
        except (TypeError, ValueError):
            wx = wy = wz = 0.0
        widgets = self._point_widgets.get(which)
        if widgets is None:
            return
        free_space = not (isinstance(res.get("ref"), (list, tuple)) and len(res.get("ref") or []) == 2)
        if free_space:
            # Clique fora do modelo: vira coordenada absoluta (não há referência).
            self._point_refs.pop(which, None)
        else:
            self._point_refs[which] = {
                "ref": list(res.get("ref") or [""]),
                "label": str(res.get("label") or ""),
            }
        self._loading = True
        try:
            self._set_combo(widgets["mode"], "absolute" if free_space else "point")
            for axis, value in (("x", wx), ("y", wy), ("z", wz)):
                widgets[axis].blockSignals(True)
                widgets[axis].setValue(round(float(value), 4))
                widgets[axis].blockSignals(False)
        finally:
            self._loading = False
        self._refresh_point_widget(which)
        self._set_status(
            f"{'Entrada' if which == 'entry' else 'Saída'} definida em X {wx:.3f} · Y {wy:.3f} · Z {wz:.3f} mm (WCS).",
            "info",
        )
        self._on_changed()

    def _collect_point_params(self, which: str) -> dict[str, Any]:
        widgets = self._point_widgets.get(which)
        if widgets is None:
            return {"mode": "auto", "x": 0.0, "y": 0.0, "z": 0.0}
        mode = str(widgets["mode"].currentData() or "auto")
        point: dict[str, Any] = {
            "mode": mode,
            "x": round(float(widgets["x"].value()), 4),
            "y": round(float(widgets["y"].value()), 4),
            "z": round(float(widgets["z"].value()), 4),
        }
        if widgets.get("descent") is not None and str(widgets["descent"].currentData()) == "ramp":
            point["descent"] = "ramp"  # ausente = mergulho reto (padrão)
        if mode == "point":
            info = self._point_refs.get(which)
            if isinstance(info, dict) and isinstance(info.get("ref"), (list, tuple)) and len(info["ref"]) == 2:
                point["ref"] = [str(info["ref"][0]), str(info["ref"][1])]
                if info.get("label"):
                    point["label"] = str(info["label"])
        return point

    def _build_linking_tab(self) -> None:
        # A aba fica em uma área de rolagem vertical (sem rolagem horizontal):
        # em coluna única os campos cabem na largura do painel e nunca ficam
        # espremidos/sobrepostos; se faltar altura, rola-se a aba.
        outer = QtWidgets.QWidget()
        outer_layout = QtWidgets.QVBoxLayout(outer)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")

        page = QtWidgets.QWidget()
        page.setStyleSheet("background: transparent;")
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        lead_group = QtWidgets.QGroupBox("Aproximação (lead-in)")
        lead_form = self._form((8, 8, 8, 6))
        lead_form.setVerticalSpacing(5)
        self.lead_in_combo = self._combo(op.LEAD_TYPES)
        lead_form.addRow("Tipo de aproximação", self.lead_in_combo)
        self.lead_in_size_spin = self._spin(0.0, 1000.0, 2, 0.25, " mm")
        lead_form.addRow("Raio / comprimento da aproximação", self.lead_in_size_spin)
        self.lead_in_sweep_spin = self._spin(1.0, 270.0, 1, 5.0, "°")
        self.lead_in_sweep_spin.setToolTip("Ângulo de varredura do arco de aproximação (lead-in).")
        lead_form.addRow("Ângulo de varredura (entrada)", self.lead_in_sweep_spin)
        self.lead_vertical_check = QtWidgets.QCheckBox("Lead vertical no ponto de entrada")
        self.lead_vertical_check.setToolTip("Mergulha verticalmente no início da aproximação; desligado faz o lead na altura segura.")
        self.lead_vertical_check.toggled.connect(self._on_changed)
        lead_form.addRow("", self.lead_vertical_check)
        lead_group.setLayout(lead_form)
        self._lead_in_group = lead_group
        layout.addWidget(lead_group)

        lead_out_group = QtWidgets.QGroupBox("Afastamento (lead-out)")
        lead_out_form = self._form((8, 8, 8, 6))
        lead_out_form.setVerticalSpacing(5)
        self.lead_out_combo = self._combo(op.LEAD_TYPES)
        lead_out_form.addRow("Tipo de afastamento", self.lead_out_combo)
        self.lead_out_size_spin = self._spin(0.0, 1000.0, 2, 0.25, " mm")
        lead_out_form.addRow("Raio / comprimento do afastamento", self.lead_out_size_spin)
        self.lead_out_sweep_spin = self._spin(1.0, 270.0, 1, 5.0, "°")
        self.lead_out_sweep_spin.setToolTip("Ângulo de varredura do arco de afastamento (lead-out, G02/G03).")
        lead_out_form.addRow("Ângulo de varredura (saída)", self.lead_out_sweep_spin)
        self.overlap_spin = self._spin(0.0, 1000.0, 2, 0.1, " mm")
        lead_out_form.addRow("Sobreposição", self.overlap_spin)
        self.lead_out_same_check = QtWidgets.QCheckBox("Saída igual à entrada (mesmo tipo de aproximação)")
        self.lead_out_same_check.setToolTip(
            "Quando marcada, usa na saída o mesmo tipo de aproximação escolhido na entrada. "
            "Desmarque para escolher um tipo de afastamento diferente."
        )
        self.lead_out_same_check.toggled.connect(self._on_lead_out_same_toggled)
        lead_out_form.addRow("", self.lead_out_same_check)
        self.lead_in_combo.currentIndexChanged.connect(self._on_lead_in_type_for_same)
        lead_out_group.setLayout(lead_out_form)
        self._lead_out_group = lead_out_group
        layout.addWidget(lead_out_group)

        points_group = QtWidgets.QGroupBox("Pontos de entrada e saída do contorno")
        self._points_group = points_group
        points_layout = QtWidgets.QVBoxLayout(points_group)
        points_layout.setContentsMargins(8, 8, 8, 8)
        points_layout.setSpacing(8)
        self._entry_point_block = self._build_point_block("entry", "Ponto de entrada do contorno")
        self._exit_point_block = self._build_point_block("exit", "Ponto de saída do contorno")
        points_layout.addWidget(self._entry_point_block)
        points_layout.addWidget(self._exit_point_block)
        layout.addWidget(points_group)

        ramp_group = QtWidgets.QGroupBox("Rampa de entrada")
        self._ramp_group = ramp_group
        ramp_outer = QtWidgets.QVBoxLayout(ramp_group)
        ramp_outer.setContentsMargins(8, 8, 8, 6)
        ramp_outer.setSpacing(6)
        self.ramp_header_label = QtWidgets.QLabel("RAMPA DE ENTRADA")
        self.ramp_header_label.setStyleSheet("font-weight: 700; color: #0B6FD6; font-size: 12px;")
        ramp_outer.addWidget(self.ramp_header_label)
        ramp_desc = QtWidgets.QLabel(
            "Como a ferramenta entra no material antes do corte (mergulho, rampa linear, zigue-zague ou helicoidal)."
        )
        ramp_desc.setObjectName("Muted")
        ramp_desc.setWordWrap(True)
        ramp_outer.addWidget(ramp_desc)
        ramp_form = self._form((4, 4, 4, 4))
        ramp_form.setVerticalSpacing(5)
        self._ramp_form = ramp_form
        self.ramp_combo = self._combo(op.RAMP_TYPES)
        ramp_form.addRow("Tipo de rampa", self.ramp_combo)
        self.adaptive_ramp_note = QtWidgets.QLabel(
            "Adaptive: a entrada é sempre helicoidal (diâmetro da hélice e ângulo da rampa). "
            "“Nenhuma” = mergulho reto."
        )
        self.adaptive_ramp_note.setObjectName("Muted")
        self.adaptive_ramp_note.setWordWrap(True)
        self.adaptive_ramp_note.setVisible(False)
        ramp_outer.addWidget(self.adaptive_ramp_note)
        self.ramp_angle_spin = self._spin(0.0, 45.0, 2, 0.5, "°")
        ramp_form.addRow("Ângulo da rampa", self.ramp_angle_spin)
        self.ramp_length_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        ramp_form.addRow("Comprimento da rampa", self.ramp_length_spin)
        self.helix_diameter_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        ramp_form.addRow("Diâmetro da hélice", self.helix_diameter_spin)
        self.every_pass_check = QtWidgets.QCheckBox("Aplicar a rampa em todos os passes")
        self.every_pass_check.toggled.connect(self._on_changed)
        ramp_form.addRow("", self.every_pass_check)
        ramp_outer.addLayout(ramp_form)
        layout.addWidget(ramp_group)

        retract_group = QtWidgets.QGroupBox("Retração e distância de segurança")
        retract_form = self._form((8, 8, 8, 6))
        retract_form.setVerticalSpacing(5)
        self.retract_policy_combo = self._combo(op.RETRACT_POLICIES)
        self.retract_policy_combo.setToolTip(
            "Política de retração entre passes/laços: completa sobe até a altura de retração; "
            "mínima sobe até a distância de segurança acima do corte; mais curta usa ligação direta."
        )
        retract_form.addRow("Política de retração", self.retract_policy_combo)
        self.safe_distance_spin = self._spin(0.0, 1000.0, 2, 0.5, " mm")
        self.safe_distance_spin.setToolTip("Distância de segurança acima do corte para retração mínima/mais curta.")
        retract_form.addRow("Distância de segurança", self.safe_distance_spin)
        retract_group.setLayout(retract_form)
        self._retract_group = retract_group
        layout.addWidget(retract_group)


        keep_group = QtWidgets.QGroupBox("Permanecer abaixo (keep tool down)")
        keep_form = self._form((8, 8, 8, 6))
        keep_form.setVerticalSpacing(5)
        self.keep_down_check = QtWidgets.QCheckBox("Permanecer abaixo entre laços")
        self.keep_down_check.setToolTip("Liga laços próximos sem subir até a retração, respeitando a distância máxima.")
        self.keep_down_check.toggled.connect(self._on_changed)
        keep_form.addRow("", self.keep_down_check)
        self.keep_down_distance_spin = self._spin(0.0, 10000.0, 2, 1.0, " mm")
        keep_form.addRow("Distância máxima", self.keep_down_distance_spin)
        self.keep_down_lift_spin = self._spin(0.0, 100.0, 2, 0.1, " mm")
        keep_form.addRow("Altura de levantamento", self.keep_down_lift_spin)
        keep_group.setLayout(keep_form)
        self._keep_down_group = keep_group
        layout.addWidget(keep_group)
        coll_group = QtWidgets.QGroupBox("Verificação de colisão")
        coll_form = QtWidgets.QFormLayout()
        self.collision_tool_model_check = QtWidgets.QCheckBox("Usar a ferramenta modelada (pescoço, haste e suporte)")
        self.collision_tool_model_check.setToolTip(
            "Marcado: ligações e movimentos de corte são verificados contra a peça com a ferramenta "
            "completa (corte, pescoço, haste e suporte).\n"
            "Desmarcado: a verificação usa só um cilindro com o diâmetro da ferramenta."
        )
        self.collision_tool_model_check.toggled.connect(self._on_changed)
        coll_form.addRow("", self.collision_tool_model_check)
        coll_group.setLayout(coll_form)
        layout.addWidget(coll_group)
        layout.addStretch(1)

        scroll.setWidget(page)
        outer_layout.addWidget(scroll)
        self.tabs.addTab(outer, "Ligações")

    # ============================================================ carga
    def _tool_compatible(self, tool: Any) -> bool:
        try:
            data = tool.Proxy.get_tool_data(tool)
        except Exception:
            return False
        category = tool_category(data)
        if self._family == "turning":
            return category == "turning"
        if self._family == "wire":
            return category == "wire"
        return category in ("milling", "drilling", "threading")

    def _populate_setups(self, selected: Any | None) -> None:
        self.setup_combo.blockSignals(True)
        self.setup_combo.clear()
        self._setup_objects = {}
        setups = camdoc.compatible_setups(self._job, self._family)
        label = {"milling": "fresamento", "turning": "torneamento", "wire": "fio"}.get(self._family, self._family)
        if not setups:
            self.setup_combo.addItem(f"— Criar Setup de {label} ao salvar —", "")
        for setup in setups:
            self._setup_objects[setup.Name] = setup
            self.setup_combo.addItem(setup.Label, setup.Name)
        chosen = None
        if selected is not None and selected.Name in self._setup_objects:
            chosen = selected.Name
        elif self._job.ActiveSetup is not None and self._job.ActiveSetup.Name in self._setup_objects:
            chosen = self._job.ActiveSetup.Name
        elif setups:
            chosen = setups[0].Name
        if chosen is not None:
            idx = self.setup_combo.findData(chosen)
            if idx >= 0:
                self.setup_combo.setCurrentIndex(idx)
        self.setup_combo.blockSignals(False)

    def _populate_tools(self, selected_name: str | None = None) -> None:
        self.tool_combo.blockSignals(True)
        self.tool_combo.clear()
        self._tool_objects = {}
        tools = sorted(camdoc.job_tools(self._job), key=lambda o: int(getattr(o, "Number", 0)))
        tools = [t for t in tools if self._tool_compatible(t)]
        if not tools:
            self.tool_combo.addItem("— Nenhuma ferramenta compatível —", "")
        for tool in tools:
            self._tool_objects[tool.Name] = tool
            self.tool_combo.addItem(f"T{int(tool.Number):02d}  ·  {tool.ToolName}", tool.Name)
        if selected_name:
            idx = self.tool_combo.findData(selected_name)
            if idx >= 0:
                self.tool_combo.setCurrentIndex(idx)
        elif tools and self.tool_combo.currentIndex() < 0:
            self.tool_combo.setCurrentIndex(len(tools) - 1)
        self.tool_combo.blockSignals(False)

    def _load_initial(self) -> None:
        job = self._job
        op_obj = self._op
        try:
            from . import drill_templates as dtpl
            existing = {self.drill_template_combo.itemData(i) for i in range(self.drill_template_combo.count())}
            if "builtin_sequence" not in existing:
                self.drill_template_combo.addItem("Centro + furo + rosca (sequência)", "builtin_sequence")
            for tname in sorted(dtpl.list_drill_templates().keys()):
                data = f"saved:{tname}"
                if data not in existing:
                    self.drill_template_combo.addItem(f"Salvo: {tname}", data)
        except Exception:
            pass
        if op_obj is None:
            self._geometry = {"contour": {"refs": []}}
            kind = FAMILY_DEFAULT_KIND.get(self._family, operations.DEFAULT_OPERATION_KIND)
            if self._initial_kind in self._kind_options:
                kind = str(self._initial_kind)
            setups = camdoc.compatible_setups(job, self._family)
            tools = sorted(camdoc.job_tools(job), key=lambda o: int(getattr(o, "Number", 0)))
            tools = [t for t in tools if self._tool_compatible(t)]
            selected_setup = job.ActiveSetup if job.ActiveSetup in setups else (setups[0] if setups else None)
            selected_tool = tools[-1] if tools else None
            last_tool = str(getattr(job, "LastTool", "") or "")
            if last_tool:
                for candidate in tools:
                    if candidate.Name == last_tool:
                        selected_tool = candidate
                        break
            self._populate_setups(selected_setup)
            self._populate_tools(selected_tool.Name if selected_tool is not None else None)
            self.kind_combo.blockSignals(True)
            self.kind_combo.setCurrentIndex(max(0, self.kind_combo.findData(kind)))
            self.kind_combo.blockSignals(False)
            self._auto_name = camdoc._unique_numbered_label(self._doc, operations.op_type_label(kind))
            self.name_edit.blockSignals(True)
            self.name_edit.setText(self._auto_name)
            self.name_edit.blockSignals(False)
            tool_data = self._get_tool_data()
            params = op.default_parameters(tool_data, self._stock_context())
            try:
                params["passes"]["tolerance"] = op.tolerance_for_kind(kind, self._get_setup())
            except Exception:
                pass
        else:
            loaded_geometry = op_obj.Proxy.get_geometry(op_obj)
            self._geometry = loaded_geometry if isinstance(loaded_geometry, dict) else {}
            legacy_adaptive = self._geometry.get("adaptive_contours")
            if isinstance(legacy_adaptive, list):
                merged_refs: list[list[str]] = []
                for legacy_item in legacy_adaptive:
                    if not isinstance(legacy_item, dict):
                        continue
                    for legacy_ref in legacy_item.get("refs") or []:
                        if (isinstance(legacy_ref, (list, tuple)) and len(legacy_ref) == 2):
                            pair = [str(legacy_ref[0]), str(legacy_ref[1])]
                            if pair not in merged_refs:
                                merged_refs.append(pair)
                if merged_refs:
                    self._geometry["contour"] = {"refs": merged_refs}
            contour = self._geometry.get("contour")
            if not isinstance(contour, dict) or not isinstance(contour.get("refs"), list):
                self._geometry["contour"] = {"refs": []}
            kind = op_obj.Kind if op_obj.Kind in self._kind_options else self._kind_options[0]
            self._populate_setups(getattr(op_obj, "Setup", None))
            tool = getattr(op_obj, "Tool", None)
            self._populate_tools(tool.Name if tool is not None else None)
            self.kind_combo.blockSignals(True)
            self.kind_combo.setCurrentIndex(max(0, self.kind_combo.findData(kind)))
            self.kind_combo.blockSignals(False)
            self.kind_combo.setEnabled(False)
            self.name_edit.blockSignals(True)
            self.name_edit.setText(op_obj.Label)
            self.name_edit.blockSignals(False)
            params = op.merge_parameters(op_obj.Proxy.get_parameters(op_obj))

        # Preencher campos
        self.preset_edit.setText(params["cutting"]["preset"])
        self._populate_material_presets(
            self._get_tool_data() or {},
            preset=str(params["cutting"].get("preset", "") or ""),
            material=str(params["cutting"].get("material", "") or ""),
        )
        self._set_combo(self.speed_mode_combo, params["cutting"].get("speed_mode", "rpm"))
        self.surface_speed_spin.setValue(float(params["cutting"].get("surface_speed", 0.0) or 0.0))
        self.rpm_spin.setValue(int(params["cutting"]["rpm"]))
        self._apply_speed_mode_state()
        self.fz_spin.setValue(float(params["cutting"]["feed_per_tooth"]))
        self.plunge_feed_spin.setValue(float(params["cutting"]["plunge_feed"]))
        self.ramp_feed_spin.setValue(float(params["cutting"]["ramp_feed"]))
        self._set_combo(self.coolant_combo, params["cutting"]["coolant"])
        self._set_combo(self.side_combo, params["geometry"]["side"])
        self._set_combo(self.boundary_side_combo, params["geometry"].get("boundary_side", "inside"))
        self._set_combo(self.direction_combo, params["geometry"]["direction"])
        self._set_combo(self.compensation_combo, params["geometry"]["compensation"])
        self._set_combo(self.boundary_mode_combo, params["geometry"].get("boundary_mode", "stock"))
        self._set_combo(self.tool_position_combo, params["geometry"].get("tool_position", "inside"))
        self.boundary_offset_spin.setValue(float(params["geometry"].get("boundary_offset", 0.0) or 0.0))
        for key in self._height_widgets:
            spec = params["heights"].get(key, {})
            self._height_overrides[key] = bool(spec.get("override", True)) if isinstance(spec, dict) else True
        self._apply_height_widgets(params)
        self.multiple_depths_check.setChecked(bool(params["passes"]["multiple_depths"]))
        self.max_stepdown_spin.setValue(float(params["passes"]["max_stepdown"]))
        self.stepover_spin.setValue(float(params["passes"]["stepover"]))
        self.stepover_min_spin.setValue(float(params["passes"].get("stepover_min", 0.0)))
        self.stepover_max_spin.setValue(float(params["passes"].get("stepover_max", 0.0)))
        self._set_combo(self.pocket_pattern_combo, params["passes"].get("pocket_pattern", "offset"))
        self._set_combo(self.pocket_start_combo, params["passes"].get("pocket_start", "outside_in"))
        self.pocket_angle_spin.setValue(float(params["passes"].get("pocket_angle", 0.0) or 0.0))
        self.stock_radial_spin.setValue(float(params["passes"]["stock_to_leave_radial"]))
        self.stock_axial_spin.setValue(float(params["passes"]["stock_to_leave_axial"]))
        self.finish_passes_spin.setValue(int(params["passes"]["finish_passes"]))
        self.finish_stepover_spin.setValue(float(params["passes"]["finish_stepover"]))
        self.radial_rough_passes_spin.setValue(int(params["passes"].get("radial_rough_passes", 1)))
        self.radial_rough_stepover_spin.setValue(float(params["passes"].get("radial_rough_stepover", 0.0)))
        self.bottom_finish_passes_spin.setValue(int(params["passes"].get("bottom_finish_passes", 0)))
        self.spring_pass_check.setChecked(bool(params["passes"].get("spring_pass", False)))
        self._set_combo(self.depth_order_combo, params["passes"].get("depth_order", "by_region"))
        self.tolerance_spin.setValue(float(params["passes"].get("tolerance", 0.01)))
        if op_obj is None:
            self._auto_tolerance = float(params["passes"].get("tolerance", 0.01))
        else:
            self._auto_tolerance = None
        self.smoothing_spin.setValue(int(params["passes"].get("smoothing", 0)))
        self.tabs_check.setChecked(bool(params["passes"].get("tabs", False)))
        self._set_combo(self.tab_mode_combo, params["passes"].get("tab_mode", "count"))
        self.tab_count_spin.setValue(int(params["passes"].get("tab_count", 4)))
        self.tab_positions_edit.setText(str(params["passes"].get("tab_positions", "")))
        self.tab_width_spin.setValue(float(params["passes"].get("tab_width", 4.0)))
        self.tab_height_spin.setValue(float(params["passes"].get("tab_height", 2.0)))
        self.tab_angle_spin.setValue(float(params["passes"].get("tab_angle", 0.0)))
        self._set_combo(self.tab_shape_combo, params["passes"].get("tab_shape", "rect"))
        self.taper_angle_spin.setValue(float(params["passes"].get("taper_angle", 0.0)))
        self.chamfer_width_spin.setValue(float(params["passes"].get("chamfer_width", 0.5)))
        self.chamfer_tip_offset_spin.setValue(float(params["passes"].get("chamfer_tip_offset", 0.5)))
        self.open_ext_start_spin.setValue(float(params["passes"].get("open_extension_start", 0.0)))
        self.open_ext_end_spin.setValue(float(params["passes"].get("open_extension_end", 0.0)))
        self.rest_machining_check.setChecked(bool(params["passes"].get("rest_machining", False)))
        self.finish_depth_spin.setValue(float(params["passes"].get("finish_depth", 0.0)))
        self.finish_depth_passes_spin.setValue(int(params["passes"].get("finish_depth_passes", 0)))
        self.pocket_corner_radius_spin.setValue(float(params["passes"].get("pocket_corner_radius", 0.0)))
        self.adaptive_min_radius_spin.setValue(float(params["passes"].get("adaptive_min_radius", 0.0)))
        self.flat_area_detection_check.setChecked(bool(params["passes"].get("flat_area_detection", False)))
        self.rest_tool_diameter_spin.setValue(float(params["passes"].get("rest_tool_diameter", 0.0)))
        self.pre_drill_entry_check.setChecked(bool(params["passes"].get("pre_drill_entry", False)))
        self.pre_drill_depth_spin.setValue(float(params["passes"].get("pre_drill_depth", 0.0)))
        wp = params["passes"]
        self.wire_diameter_spin.setValue(float(wp.get("wire_diameter", 0.25)))
        self.wire_gap_spin.setValue(float(wp.get("wire_gap", 0.03)))
        self.wire_stock_spin.setValue(float(wp.get("wire_stock", 0.1)))
        self._set_combo(self.wire_compensation_combo, wp.get("wire_compensation", "control"))
        self.wire_offset_number_spin.setValue(int(wp.get("wire_offset_number", 1)))
        self.wire_condition_edit.setText(str(wp.get("wire_condition", "C1")))
        self.wire_feed_spin.setValue(float(wp.get("wire_feed", 6.0)))
        self.wire_skim_passes_spin.setValue(int(wp.get("wire_skim_passes", 2)))
        self.wire_skim_offset_spin.setValue(float(wp.get("wire_skim_offset", 0.02)))
        self.wire_alternate_check.setChecked(bool(wp.get("wire_alternate_skim", True)))
        self.wire_taper_angle_spin.setValue(float(wp.get("wire_taper_angle", 0.0)))
        self._set_combo(self.wire_taper_mode_combo, wp.get("wire_taper_mode", "inward"))
        self._set_combo(self.wire_taper_ref_combo, wp.get("wire_taper_reference", "upper"))
        self._set_combo(self.wire_corner_treatment_combo, wp.get("wire_corner_treatment", "sharp"))
        self.wire_max_angle_spin.setValue(float(wp.get("wire_max_angle", 30.0)))
        self._set_combo(self.wire_entry_type_combo, wp.get("wire_entry_type", "line"))
        self.wire_entry_radius_spin.setValue(float(wp.get("wire_entry_radius", 2.0)))
        self.wire_bridge_check.setChecked(bool(wp.get("wire_bridge", False)))
        self.wire_bridge_length_spin.setValue(float(wp.get("wire_bridge_length", 3.0)))
        self._set_combo(self.wire_bridge_stop_combo, wp.get("wire_bridge_stop", "M00"))
        self.wire_nocore_stepover_spin.setValue(float(wp.get("wire_nocore_stepover", 2.0)))
        self.wire_nocore_max_passes_spin.setValue(int(wp.get("wire_nocore_max_passes", 60)))
        self.wire_pass_table.setRowCount(0)
        for row in (wp.get("wire_passes") or []):
            if isinstance(row, dict):
                r = self.wire_pass_table.rowCount()
                self.wire_pass_table.insertRow(r)
                self.wire_pass_table.setItem(r, 0, QtWidgets.QTableWidgetItem(str(row.get("offset", 0.0))))
                self.wire_pass_table.setItem(r, 1, QtWidgets.QTableWidgetItem(str(row.get("d_number", 1))))
                self.wire_pass_table.setItem(r, 2, QtWidgets.QTableWidgetItem(str(row.get("condition", "C1"))))
                self.wire_pass_table.setItem(r, 3, QtWidgets.QTableWidgetItem(str(row.get("feed", 6.0))))
                self.wire_pass_table.setItem(r, 4, QtWidgets.QTableWidgetItem("1" if row.get("skim") else "0"))
        self.bore_diameter_spin.setValue(float(params["passes"].get("bore_diameter", 0.0)))
        self.bore_pitch_spin.setValue(float(params["passes"].get("bore_pitch", 1.0)))
        self._set_combo(self.bore_pitch_mode_combo, str(params["passes"].get("bore_pitch_mode", "pitch")))
        self.bore_ramp_angle_spin.setValue(float(params["passes"].get("bore_ramp_angle", 3.0) or 3.0))
        self._set_combo(self.bore_direction_combo, str(params["passes"].get("bore_direction", "climb")))
        self.bore_bottom_pass_check.setChecked(bool(params["passes"].get("bore_bottom_pass", True)))
        self.bore_depth_spin.setValue(float(params["passes"].get("bore_depth", 0.0)))
        self._set_combo(self.circle_mode_combo, params["passes"].get("circle_mode", "hole"))
        self.circle_diameter_spin.setValue(float(params["passes"].get("circle_diameter", 0.0)))
        self.circle_offset_spin.setValue(float(params["passes"].get("circle_offset", 0.0)))
        self._set_combo(self.thread_mode_combo, params["passes"].get("thread_mode", "internal"))
        self.thread_diameter_spin.setValue(float(params["passes"].get("thread_diameter", 0.0)))
        self.thread_pitch_spin.setValue(float(params["passes"].get("thread_pitch", 1.5)))
        self.thread_starts_spin.setValue(int(params["passes"].get("thread_starts", 1)))
        self.trace_offset_spin.setValue(float(params["passes"].get("trace_offset", 0.0)))
        self.engrave_depth_spin.setValue(float(params["passes"].get("engrave_depth", 0.2)))
        self.engrave_passes_spin.setValue(int(params["passes"].get("engrave_passes", 1)))
        self.engrave_width_spin.setValue(float(params["passes"].get("engrave_width", 0.0)))
        self.adaptive_load_spin.setValue(float(params["passes"].get("adaptive_load", 40.0)))
        self.stock_3d_spin.setValue(float(params["passes"].get("stock_3d", 0.0)))
        self.waterline_min_slope_spin.setValue(float(params["passes"].get("waterline_min_slope", 0.0)))
        self.waterline_max_slope_spin.setValue(float(params["passes"].get("waterline_max_slope", 90.0)))
        self.rough_stepover_spin.setValue(float(params["passes"].get("rough_stepover", 50.0)))
        self.scallop_height_spin.setValue(float(params["passes"].get("scallop_height", 0.05)))
        self.steep_angle_spin.setValue(float(params["passes"].get("steep_angle", 45.0)))
        self.pencil_min_angle_spin.setValue(float(params["passes"].get("pencil_min_angle", 30.0)))
        self.pencil_depth_spin.setValue(float(params["passes"].get("pencil_depth", 0.0)))
        self.rest_previous_diameter_spin.setValue(float(params["passes"].get("rest_previous_diameter", 0.0)))
        self.rest_threshold_spin.setValue(float(params["passes"].get("rest_threshold", 0.05)))
        self.lathe_profile_start_ext_spin.setValue(float(params["passes"].get("lathe_profile_start_ext", 0.0)))
        self.lathe_profile_end_ext_spin.setValue(float(params["passes"].get("lathe_profile_end_ext", 0.0)))
        self.lathe_hole_depth_spin.setValue(float(params["passes"].get("lathe_hole_depth", 0.0)))
        self.lathe_groove_z_spin.setValue(float(params["passes"].get("lathe_groove_z", -10.0)))
        self.lathe_groove_width_spin.setValue(float(params["passes"].get("lathe_groove_width", 0.0)))
        self.lathe_groove_depth_spin.setValue(float(params["passes"].get("lathe_groove_depth", 1.0)))
        self.lathe_groove_overlap_spin.setValue(float(params["passes"].get("lathe_groove_overlap", 0.25)) * 100.0)
        self.lathe_groove_peck_spin.setValue(float(params["passes"].get("lathe_groove_peck_depth", 0.0)))
        self.lathe_groove_finish_check.setChecked(bool(params["passes"].get("lathe_groove_finish", True)))
        self.lathe_partoff_z_spin.setValue(float(params["passes"].get("lathe_partoff_z", -10.0)))
        self.lathe_partoff_feed_red_spin.setValue(float(params["passes"].get("lathe_partoff_feed_reduction", 0.5)) * 100.0)
        self.lathe_thread_length_spin.setValue(float(params["passes"].get("lathe_thread_length", 20.0)))
        self.lathe_thread_clearance_spin.setValue(float(params["passes"].get("lathe_thread_clearance", 2.0)))
        self.lathe_thread_finish_spin.setValue(int(params["passes"].get("lathe_thread_finish_passes", 1)))
        self.lathe_thread_chamfer_spin.setValue(int(params["passes"].get("lathe_thread_chamfer", 0)))
        self.lathe_thread_spring_spin.setValue(int(params["passes"].get("lathe_thread_spring_passes", 0)))
        if hasattr(self, "drill_return_plane_combo"):
            self._set_combo(self.drill_return_plane_combo, params["passes"].get("drill_return_plane", "G99"))
        self._set_combo(self.pass_direction_combo, params["passes"].get("pass_direction", "x"))
        self._set_combo(self.face_pattern_combo, params["passes"].get("face_pattern", "lines"))
        self._set_combo(self.face_start_combo, params["passes"].get("face_start", "outside_in"))
        self._set_combo(self.pass_mode_combo, params["passes"].get("pass_mode", "zigzag"))
        self.pass_angle_spin.setValue(float(params["passes"].get("pass_angle", 0.0)))
        self.stock_extension_spin.setValue(float(params["passes"].get("stock_extension", 2.0)))
        self.blank_distance_spin.setValue(float(params["passes"].get("blank_distance", 0.0)))
        self.floor_stock_spin.setValue(float(params["passes"].get("floor_stock", 0.0)))
        self.wall_stock_spin.setValue(float(params["passes"].get("wall_stock", 0.0)))
        self.drill_template_combo.blockSignals(True)
        self._set_combo(self.drill_template_combo, params["passes"].get("drill_template", "custom"))
        self.drill_template_combo.blockSignals(False)
        self._set_combo(self.drill_cycle_combo, params["passes"].get("drill_cycle", "drill"))
        self._set_combo(self.drill_order_combo, params["passes"].get("drill_order", "selection"))
        self.dwell_spin.setValue(float(params["passes"].get("dwell_time", 0.0)))
        self.ream_allowance_spin.setValue(float(params["passes"].get("ream_allowance", 0.0)))
        self.counterbore_diameter_spin.setValue(float(params["passes"].get("counterbore_diameter", 0.0)))
        self.counterbore_depth_spin.setValue(float(params["passes"].get("counterbore_depth", 0.0)))
        self.spot_depth_spin.setValue(float(params["passes"].get("spot_depth", 0.0) or 0.0))
        self.bore_shift_spin.setValue(float(params["passes"].get("bore_shift", 0.2) or 0.0))
        self._set_combo(self.bore_shift_dir_combo, str(params["passes"].get("bore_shift_dir", "-X")))
        self.peck_depth_spin.setValue(float(params["passes"].get("peck_depth", 2.0)))
        self.chip_break_retract_spin.setValue(float(params["passes"].get("chip_break_retract", 1.0)))
        self.drill_tip_through_check.setChecked(bool(params["passes"].get("drill_tip_through", False)))
        self.drill_breakthrough_spin.setValue(float(params["passes"].get("drill_breakthrough", 0.0)))
        self.same_diameter_check.blockSignals(True)
        self.same_diameter_check.setChecked(bool(self._geometry.get("same_diameter", False)))
        self.same_diameter_check.blockSignals(False)
        linking = params["linking"]
        self._set_combo(self.lead_in_combo, linking["lead_in_type"])
        self.lead_in_size_spin.setValue(float(linking["lead_in_size"]))
        self.lead_in_sweep_spin.setValue(float(linking.get("lead_in_sweep_angle", 90.0)))
        self.lead_vertical_check.setChecked(bool(linking.get("lead_vertical", True)))
        self._set_combo(self.lead_out_combo, linking["lead_out_type"])
        self.lead_out_same_check.blockSignals(True)
        self.lead_out_same_check.setChecked(bool(linking.get("lead_out_same_as_in", False)))
        self.lead_out_same_check.blockSignals(False)
        self.lead_out_size_spin.setValue(float(linking["lead_out_size"]))
        self.lead_out_sweep_spin.setValue(float(linking.get("lead_out_sweep_angle", 90.0)))
        self.overlap_spin.setValue(float(linking["overlap"]))
        self._set_combo(self.ramp_combo, linking["ramp_type"])
        self.ramp_angle_spin.setValue(float(linking["ramp_angle"]))
        self.ramp_length_spin.setValue(float(linking["ramp_length"]))
        self.helix_diameter_spin.setValue(float(linking["helix_diameter"]))
        self.every_pass_check.setChecked(bool(linking["every_pass"]))
        self.keep_down_check.setChecked(bool(linking.get("keep_down", False)))
        self.collision_tool_model_check.setChecked(bool(linking.get("collision_tool_model", True)))
        self.keep_down_distance_spin.setValue(float(linking.get("keep_down_distance", 50.0)))
        self.keep_down_lift_spin.setValue(float(linking.get("keep_down_lift", 0.5)))
        if hasattr(self, "retract_policy_combo"):
            self._set_combo(self.retract_policy_combo, linking.get("retract_policy", "full"))
            self.safe_distance_spin.setValue(float(linking.get("safe_distance", 2.0)))
        self.lead_in_feed_spin.setValue(float(params["cutting"].get("lead_in_feed", 0.0)))
        self.lead_out_feed_spin.setValue(float(params["cutting"].get("lead_out_feed", 0.0)))
        self.transition_feed_spin.setValue(float(params["cutting"].get("transition_feed", 0.0)))
        self.retract_feed_spin.setValue(float(params["cutting"].get("retract_feed", 0.0)))
        self._sync_lead_out_same()
        self._apply_linking_points(linking)
        if hasattr(self, "diameter_min_spin"):
            try:
                dmin = float(self._geometry.get("diameter_min", 0.0) or 0.0)
                dmax = float(self._geometry.get("diameter_max", 1000.0) or 1000.0)
                self.diameter_min_spin.blockSignals(True)
                self.diameter_max_spin.blockSignals(True)
                self.diameter_min_spin.setValue(max(0.0, min(1000.0, dmin)))
                self.diameter_max_spin.setValue(max(0.0, min(1000.0, dmax)))
                self.diameter_min_spin.blockSignals(False)
                self.diameter_max_spin.blockSignals(False)
            except Exception:
                pass
        self._refresh_geometry_list()
        self._refresh_wire_sync_label()
        if self._op is not None and self._gui is not None:
            try:
                if operation_toolpath(self._op).get("moves"):
                    viewport_preview.show_operation_toolpath(self._op)
            except Exception:
                pass

    @staticmethod
    def _set_combo(combo: QtWidgets.QComboBox, value: Any) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            index = idx
        else:
            index = 0
        combo.blockSignals(True)
        combo.setCurrentIndex(index)
        combo.blockSignals(False)

    # ============================================================ consultas
    def _get_tool(self) -> Any | None:
        return self._tool_objects.get(str(self.tool_combo.currentData() or ""))

    def _get_tool_data(self) -> dict[str, Any] | None:
        tool = self._get_tool()
        if tool is None:
            return None
        try:
            return tool.Proxy.get_tool_data(tool)
        except Exception:
            return None

    def _get_setup(self) -> Any | None:
        return self._setup_objects.get(str(self.setup_combo.currentData() or ""))

    def _stock_context(self) -> dict[str, float]:
        setup = self._get_setup()
        if setup is None:
            return op.default_stock_context(20.0)
        return stock_context_for_setup(setup)

    # ------------------------------------------------- alturas: setup/override
    def _setup_height_defaults(self) -> dict[str, dict[str, Any]]:
        return op.heights_from_setup(self._get_setup())

    def _apply_height_widgets(self, params: dict[str, Any] | None = None) -> None:
        """Mostra nas linhas o valor próprio (override) ou o padrão do setup."""
        defaults = self._setup_height_defaults()
        self._syncing_heights = True
        try:
            for key, widgets in self._height_widgets.items():
                override = bool(self._height_overrides.get(key, False))
                spec = None
                if override:
                    raw = params.get("heights", {}).get(key) if isinstance(params, dict) else None
                    if isinstance(raw, dict):
                        spec = {"from": raw.get("from"), "offset": raw.get("offset", 0.0),
                                "face_ref": raw.get("face_ref"), "face_z": raw.get("face_z", 0.0)}
                    else:
                        spec = {"from": str(widgets["from"].currentData()),
                                "offset": float(widgets["offset"].value())}
                        if spec["from"] == "face" and key in self._height_face_data:
                            spec.update(self._height_face_data[key])
                if spec is None:
                    spec = defaults[key]
                ref_value = str(spec.get("from") or "model_top")
                self._set_combo(widgets["from"], ref_value)
                widgets["offset"].blockSignals(True)
                widgets["offset"].setValue(float(spec.get("offset", 0.0) or 0.0))
                widgets["offset"].blockSignals(False)
                if ref_value == "face" and isinstance(spec.get("face_ref"), (list, tuple)) and len(spec["face_ref"]) == 2:
                    ref = [str(spec["face_ref"][0]), str(spec["face_ref"][1])]
                    obj = self._doc.getObject(ref[0]) if hasattr(self._doc, "getObject") else None
                    label = f"{getattr(obj, 'Label', ref[0])} · {ref[1]}"
                    self._height_face_data[key] = {"ref": ref, "face_z": float(spec.get("face_z", 0.0) or 0.0), "label": label}
                    self._set_height_face_text(widgets["from"], label)
                elif ref_value != "face":
                    self._height_face_data.pop(key, None)
                    self._set_height_face_text(widgets["from"], None)
                widgets["reset"].setEnabled(override)
                widgets["reset"].setToolTip(
                    "Esta altura é uma exceção da operação. Clique para voltar ao padrão do setup."
                    if override else "Seguindo o padrão definido no Setup."
                )
        finally:
            self._syncing_heights = False
        self._update_heights_source_labels()

    def _update_heights_source_labels(self) -> None:
        for key, widgets in self._height_widgets.items():
            override = bool(self._height_overrides.get(key, False))
            label = widgets["z"].text()
            widgets["z"].setToolTip(
                f"{op.HEIGHT_LABELS[key]}: valor próprio desta operação (não segue o setup)."
                if override else f"{op.HEIGHT_LABELS[key]}: usando o padrão do Setup."
            )

    @staticmethod
    def _set_height_face_text(combo: Any, label: str | None) -> None:
        idx = combo.findData("face")
        if idx >= 0:
            combo.setItemText(idx, f"Face: {label}" if label else "Face selecionada…")
            combo.setItemData(idx, "Clique no modelo para escolher/trocar a face" if label else "Clique no modelo para escolher uma face", QtCore.Qt.ToolTipRole)

    def _on_height_combo_changed(self, key: str) -> None:
        if self._loading or self._syncing_heights:
            return
        widgets = self._height_widgets.get(key)
        if widgets is None:
            return
        if str(widgets["from"].currentData()) != "face":
            self._height_face_data.pop(key, None)
            self._set_height_face_text(widgets["from"], None)
            self._on_height_field_changed(key)
            return
        if self._gui is not None and hasattr(self._gui, "getMainWindow"):
            self._pick_face_keep_open(key)
            return
        self._set_status("Escolha uma face no viewport (disponível na interface gráfica do FreeCAD).", "warn")
        self._on_height_reset(key)

    def _on_height_field_changed(self, key: str) -> None:
        if self._loading or self._syncing_heights:
            return
        if not self._height_overrides.get(key, False):
            self._height_overrides[key] = True
            self._apply_height_reset_state(key)
        self._on_changed()

    def _apply_height_reset_state(self, key: str) -> None:
        widgets = self._height_widgets.get(key)
        if widgets is None:
            return
        override = bool(self._height_overrides.get(key, False))
        widgets["reset"].setEnabled(override)
        widgets["reset"].setToolTip(
            "Esta altura é uma exceção da operação. Clique para voltar ao padrão do setup."
            if override else "Seguindo o padrão definido no Setup."
        )

    def _on_height_reset(self, key: str) -> None:
        if self._loading or self._syncing_heights:
            return
        self._height_overrides[key] = False
        self._height_face_data.pop(key, None)
        spec = self._setup_height_defaults()[key]
        widgets = self._height_widgets[key]
        self._syncing_heights = True
        try:
            self._set_combo(widgets["from"], spec["from"])
            widgets["offset"].blockSignals(True)
            widgets["offset"].setValue(float(spec.get("offset", 0.0)))
            widgets["offset"].blockSignals(False)
            if spec.get("from") == "face" and isinstance(spec.get("face_ref"), (list, tuple)) and len(spec["face_ref"]) == 2:
                ref = [str(spec["face_ref"][0]), str(spec["face_ref"][1])]
                obj = self._doc.getObject(ref[0]) if hasattr(self._doc, "getObject") else None
                label = f"{getattr(obj, 'Label', ref[0])} · {ref[1]}"
                self._height_face_data[key] = {"ref": ref, "face_z": float(spec.get("face_z", 0.0) or 0.0), "label": label}
                self._set_height_face_text(widgets["from"], label)
            else:
                self._set_height_face_text(widgets["from"], None)
        finally:
            self._syncing_heights = False
        self._apply_height_reset_state(key)
        self._on_changed()

    def _on_wire_add_pass(self) -> None:
        r = self.wire_pass_table.rowCount()
        self.wire_pass_table.insertRow(r)
        self.wire_pass_table.setItem(r, 0, QtWidgets.QTableWidgetItem("0.0"))
        self.wire_pass_table.setItem(r, 1, QtWidgets.QTableWidgetItem(str(int(self.wire_offset_number_spin.value()) + r)))
        self.wire_pass_table.setItem(r, 2, QtWidgets.QTableWidgetItem(self.wire_condition_edit.text() or "C1"))
        self.wire_pass_table.setItem(r, 3, QtWidgets.QTableWidgetItem(str(self.wire_feed_spin.value())))
        self.wire_pass_table.setItem(r, 4, QtWidgets.QTableWidgetItem("0"))
        self._on_changed()

    def _wire_pass_table_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for r in range(self.wire_pass_table.rowCount()):
            def cell(c: int) -> str:
                it = self.wire_pass_table.item(r, c)
                return it.text().strip() if it is not None else ""
            try:
                rows.append({
                    "offset": float(cell(0) or 0.0),
                    "d_number": int(float(cell(1) or 0)),
                    "condition": cell(2) or "C1",
                    "feed": max(0.01, float(cell(3) or 6.0)),
                    "skim": cell(4).lower() in ("1", "true", "sim", "yes"),
                })
            except (TypeError, ValueError):
                continue
        return rows

    def _collect_params(self) -> dict[str, Any]:
        heights = {}
        for key, widgets in self._height_widgets.items():
            entry = {
                "from": str(widgets["from"].currentData()),
                "offset": float(widgets["offset"].value()),
                "override": bool(self._height_overrides.get(key, False)),
            }
            if entry["from"] == "face":
                face = self._height_face_data.get(key)
                if face is not None:
                    entry["face_ref"] = list(face["ref"])
                    entry["face_z"] = float(face["face_z"])
            heights[key] = entry
        direction_value = str(self.direction_combo.currentData())
        if uses_boundary_list(self._kind()):
            # Desbaste (Adaptive 2D e Cavidade 2D) usa sempre concordante
            # (climb); não é permitido alternar concordante/discordante.
            direction_value = "climb"
        params = {
            "geometry": {
                "side": str(self.side_combo.currentData()),
                "boundary_side": str(self.boundary_side_combo.currentData() or "inside"),
                "direction": direction_value,
                "compensation": str(self.compensation_combo.currentData()),
                "boundary_mode": str(self.boundary_mode_combo.currentData()),
                "tool_position": str(self.tool_position_combo.currentData()),
                "boundary_offset": float(self.boundary_offset_spin.value()),
            },
            "cutting": {
                "preset": self.preset_edit.text().strip() or "Padrão",
                "rpm": int(self.rpm_spin.value()),
                "speed_mode": str(self.speed_mode_combo.currentData() or "rpm"),
                "surface_speed": float(self.surface_speed_spin.value()),
                "material": str((self._selected_tool_cutting_row(self._get_tool_data() or {}) or {}).get("material", "")),
                "feed_per_tooth": float(self.fz_spin.value()),
                "plunge_feed": float(self.plunge_feed_spin.value()),
                "ramp_feed": float(self.ramp_feed_spin.value()),
                "lead_in_feed": float(self.lead_in_feed_spin.value()),
                "lead_out_feed": float(self.lead_out_feed_spin.value()),
                "retract_feed": float(self.retract_feed_spin.value()),
                "transition_feed": float(self.transition_feed_spin.value()),
                "coolant": str(self.coolant_combo.currentData()),
            },
            "heights": heights,
            "passes": {
                "multiple_depths": bool(self.multiple_depths_check.isChecked()),
                "max_stepdown": float(self.max_stepdown_spin.value()),
                "stepover": float(self.stepover_spin.value()),
                "stepover_min": float(self.stepover_min_spin.value()),
                "stepover_max": float(self.stepover_max_spin.value()),
                "pocket_pattern": str(self.pocket_pattern_combo.currentData()),
                "pocket_start": str(self.pocket_start_combo.currentData()),
                "pocket_angle": float(self.pocket_angle_spin.value()),
                "stock_to_leave_radial": float(self.stock_radial_spin.value()),
                "stock_to_leave_axial": float(self.stock_axial_spin.value()),
                "finish_passes": int(self.finish_passes_spin.value()),
                "finish_stepover": float(self.finish_stepover_spin.value()),
                "bottom_finish_passes": int(self.bottom_finish_passes_spin.value()),
                "spring_pass": bool(self.spring_pass_check.isChecked()),
                "radial_rough_passes": int(self.radial_rough_passes_spin.value()),
                "radial_rough_stepover": float(self.radial_rough_stepover_spin.value()),
                "depth_order": str(self.depth_order_combo.currentData()),
                "tolerance": float(self.tolerance_spin.value()),
                "smoothing": int(self.smoothing_spin.value()),
                "tabs": bool(self.tabs_check.isChecked()),
                "tab_mode": str(self.tab_mode_combo.currentData()),
                "tab_count": int(self.tab_count_spin.value()),
                "tab_positions": self.tab_positions_edit.text(),
                "tab_width": float(self.tab_width_spin.value()),
                "tab_height": float(self.tab_height_spin.value()),
                "tab_angle": float(self.tab_angle_spin.value()),
                "tab_shape": str(self.tab_shape_combo.currentData()),
                "taper_angle": float(self.taper_angle_spin.value()),
                "chamfer_width": float(self.chamfer_width_spin.value()),
                "chamfer_tip_offset": float(self.chamfer_tip_offset_spin.value()),
                "open_extension_start": float(self.open_ext_start_spin.value()),
                "open_extension_end": float(self.open_ext_end_spin.value()),
                "rest_machining": bool(self.rest_machining_check.isChecked()),
                "rest_tool_diameter": float(self.rest_tool_diameter_spin.value()),
                "finish_depth": float(self.finish_depth_spin.value()),
                "finish_depth_passes": int(self.finish_depth_passes_spin.value()),
                "pocket_corner_radius": float(self.pocket_corner_radius_spin.value()),
                "adaptive_min_radius": float(self.adaptive_min_radius_spin.value()),
                "flat_area_detection": bool(self.flat_area_detection_check.isChecked()),
                "pre_drill_entry": bool(self.pre_drill_entry_check.isChecked()),
                "pre_drill_depth": float(self.pre_drill_depth_spin.value()),
                "bore_diameter": float(self.bore_diameter_spin.value()),
                "bore_pitch": float(self.bore_pitch_spin.value()),
                "bore_pitch_mode": str(self.bore_pitch_mode_combo.currentData() or "pitch"),
                "bore_ramp_angle": float(self.bore_ramp_angle_spin.value()),
                "bore_direction": str(self.bore_direction_combo.currentData() or "climb"),
                "bore_bottom_pass": bool(self.bore_bottom_pass_check.isChecked()),
                "bore_depth": float(self.bore_depth_spin.value()),
                "circle_mode": str(self.circle_mode_combo.currentData()),
                "circle_diameter": float(self.circle_diameter_spin.value()),
                "circle_offset": float(self.circle_offset_spin.value()),
                "thread_mode": str(self.thread_mode_combo.currentData()),
                "thread_diameter": float(self.thread_diameter_spin.value()),
                "thread_pitch": float(self.thread_pitch_spin.value()),
                "thread_starts": int(self.thread_starts_spin.value()),
                "trace_offset": float(self.trace_offset_spin.value()),
                "engrave_depth": float(self.engrave_depth_spin.value()),
                "engrave_passes": int(self.engrave_passes_spin.value()),
                "engrave_width": float(self.engrave_width_spin.value()),
                "adaptive_load": float(self.adaptive_load_spin.value()),
                "stock_3d": float(self.stock_3d_spin.value()),
                "waterline_min_slope": float(self.waterline_min_slope_spin.value()),
                "waterline_max_slope": float(self.waterline_max_slope_spin.value()),
                "rough_stepover": float(self.rough_stepover_spin.value()),
                "scallop_height": float(self.scallop_height_spin.value()),
                "steep_angle": float(self.steep_angle_spin.value()),
                "pencil_min_angle": float(self.pencil_min_angle_spin.value()),
                "pencil_depth": float(self.pencil_depth_spin.value()),
                "rest_previous_diameter": float(self.rest_previous_diameter_spin.value()),
                "rest_threshold": float(self.rest_threshold_spin.value()),
                "lathe_profile_start_ext": float(self.lathe_profile_start_ext_spin.value()),
                "lathe_profile_end_ext": float(self.lathe_profile_end_ext_spin.value()),
                "lathe_hole_depth": float(self.lathe_hole_depth_spin.value()),
                "lathe_groove_z": float(self.lathe_groove_z_spin.value()),
                "lathe_groove_width": float(self.lathe_groove_width_spin.value()),
                "lathe_groove_depth": float(self.lathe_groove_depth_spin.value()),
                "lathe_groove_overlap": float(self.lathe_groove_overlap_spin.value()) / 100.0,
                "lathe_groove_peck_depth": float(self.lathe_groove_peck_spin.value()),
                "lathe_groove_finish": bool(self.lathe_groove_finish_check.isChecked()),
                "lathe_partoff_z": float(self.lathe_partoff_z_spin.value()),
                "lathe_partoff_feed_reduction": float(self.lathe_partoff_feed_red_spin.value()) / 100.0,
                "lathe_thread_length": float(self.lathe_thread_length_spin.value()),
                "lathe_thread_clearance": float(self.lathe_thread_clearance_spin.value()),
                "lathe_thread_finish_passes": int(self.lathe_thread_finish_spin.value()),
                "lathe_thread_chamfer": int(self.lathe_thread_chamfer_spin.value()),
                "lathe_thread_spring_passes": int(self.lathe_thread_spring_spin.value()),
                "pass_direction": str(self.pass_direction_combo.currentData()),
                "face_pattern": str(self.face_pattern_combo.currentData()),
                "face_start": str(self.face_start_combo.currentData()),
                "pass_mode": str(self.pass_mode_combo.currentData()),
                "pass_angle": float(self.pass_angle_spin.value()),
                "stock_extension": float(self.stock_extension_spin.value()),
                "blank_distance": float(self.blank_distance_spin.value()),
                "floor_stock": float(self.floor_stock_spin.value()),
                "wall_stock": float(self.wall_stock_spin.value()),
                "drill_template": str(self.drill_template_combo.currentData()),
                "drill_cycle": str(self.drill_cycle_combo.currentData()),
                "drill_order": str(self.drill_order_combo.currentData()),
                "drill_return_plane": str(self.drill_return_plane_combo.currentData()),
                "dwell_time": float(self.dwell_spin.value()),
                "ream_allowance": float(self.ream_allowance_spin.value()),
                "counterbore_diameter": float(self.counterbore_diameter_spin.value()),
                "counterbore_depth": float(self.counterbore_depth_spin.value()),
                "spot_depth": float(self.spot_depth_spin.value()),
                "bore_shift": float(self.bore_shift_spin.value()),
                "bore_shift_dir": str(self.bore_shift_dir_combo.currentData() or "-X"),
                "peck_depth": float(self.peck_depth_spin.value()),
                "chip_break_retract": float(self.chip_break_retract_spin.value()),
                "drill_tip_through": bool(self.drill_tip_through_check.isChecked()),
                "drill_breakthrough": float(self.drill_breakthrough_spin.value()),
                "wire_diameter": float(self.wire_diameter_spin.value()),
                "wire_gap": float(self.wire_gap_spin.value()),
                "wire_stock": float(self.wire_stock_spin.value()),
                "wire_compensation": str(self.wire_compensation_combo.currentData()),
                "wire_offset_number": int(self.wire_offset_number_spin.value()),
                "wire_condition": self.wire_condition_edit.text().strip() or "C1",
                "wire_feed": float(self.wire_feed_spin.value()),
                "wire_skim_passes": int(self.wire_skim_passes_spin.value()),
                "wire_skim_offset": float(self.wire_skim_offset_spin.value()),
                "wire_alternate_skim": bool(self.wire_alternate_check.isChecked()),
                "wire_passes": self._wire_pass_table_rows(),
                "wire_taper_angle": float(self.wire_taper_angle_spin.value()),
                "wire_taper_mode": str(self.wire_taper_mode_combo.currentData()),
                "wire_taper_reference": str(self.wire_taper_ref_combo.currentData()),
                "wire_corner_treatment": str(self.wire_corner_treatment_combo.currentData()),
                "wire_max_angle": float(self.wire_max_angle_spin.value()),
                "wire_entry_type": str(self.wire_entry_type_combo.currentData()),
                "wire_entry_radius": float(self.wire_entry_radius_spin.value()),
                "wire_bridge": bool(self.wire_bridge_check.isChecked()),
                "wire_bridge_length": float(self.wire_bridge_length_spin.value()),
                "wire_bridge_stop": str(self.wire_bridge_stop_combo.currentData()),
                "wire_nocore_stepover": float(self.wire_nocore_stepover_spin.value()),
                "wire_nocore_max_passes": int(self.wire_nocore_max_passes_spin.value()),
            },
            "linking": {
                "lead_in_type": str(self.lead_in_combo.currentData()),
                "lead_in_size": float(self.lead_in_size_spin.value()),
                "lead_out_type": (
                    str(self.lead_in_combo.currentData())
                    if self.lead_out_same_check.isChecked()
                    else str(self.lead_out_combo.currentData())
                ),
                "lead_out_size": float(self.lead_out_size_spin.value()),
                "overlap": float(self.overlap_spin.value()),
                "ramp_type": str(self.ramp_combo.currentData()),
                "ramp_angle": float(self.ramp_angle_spin.value()),
                "ramp_length": float(self.ramp_length_spin.value()),
                "helix_diameter": float(self.helix_diameter_spin.value()),
                "every_pass": bool(self.every_pass_check.isChecked()),
                "lead_out_same_as_in": bool(self.lead_out_same_check.isChecked()),
                "lead_in_sweep_angle": float(self.lead_in_sweep_spin.value()),
                "lead_out_sweep_angle": float(self.lead_out_sweep_spin.value()),
                "lead_vertical": bool(self.lead_vertical_check.isChecked()),
                "keep_down": bool(self.keep_down_check.isChecked()),
                "collision_tool_model": bool(self.collision_tool_model_check.isChecked()),
                "keep_down_distance": float(self.keep_down_distance_spin.value()),
                "keep_down_lift": float(self.keep_down_lift_spin.value()),
                "retract_policy": str(self.retract_policy_combo.currentData()),
                "safe_distance": float(self.safe_distance_spin.value()),
                "entry": self._collect_point_params("entry"),
                "exit": self._collect_point_params("exit"),
            },
        }
        return op.merge_parameters(params)

    # ============================================================ eventos
    def _on_name_changed(self, *_args: Any) -> None:
        if not self._loading:
            self._on_changed()

    def _on_save_drill_template(self) -> None:
        tool_data = self._get_tool_data()
        if not tool_data:
            self._set_status("Selecione uma ferramenta antes de salvar o modelo de furação.", "warn")
            return
        name, ok = _uimsg.get_text(self, "Salvar modelo de furação", "Nome do modelo:")
        if not ok or not str(name).strip():
            return
        try:
            from . import drill_templates as dtpl
            params = self._collect_params()
            tpl = {"name": str(name).strip(), "operations": [{
                "role": "drill", "kind": "mill_drill", "tool": tool_data,
                "passes": params.get("passes", {}), "cutting": params.get("cutting", {}),
                "heights": params.get("heights", {}),
            }]}
            dtpl.save_drill_template(str(name).strip(), tpl)
            data = f"saved:{str(name).strip()}"
            if self.drill_template_combo.findData(data) < 0:
                self.drill_template_combo.addItem(f"Salvo: {str(name).strip()}", data)
            self._set_combo(self.drill_template_combo, data)
            self._set_status(f'Modelo de furação "{str(name).strip()}" salvo.', "info")
        except Exception as exc:
            self._set_status(f"Não foi possível salvar o modelo: {exc}", "error")

    def _reload_drill_templates(self) -> None:
        try:
            from . import drill_templates as dtpl
            for i in range(self.drill_template_combo.count() - 1, -1, -1):
                data = str(self.drill_template_combo.itemData(i) or "")
                if data.startswith("saved:"):
                    self.drill_template_combo.removeItem(i)
            for tname in sorted(dtpl.list_drill_templates().keys()):
                data = f"saved:{tname}"
                if self.drill_template_combo.findData(data) < 0:
                    self.drill_template_combo.addItem(f"Salvo: {tname}", data)
        except Exception:
            pass

    def _on_edit_drill_templates(self) -> None:
        try:
            from .drill_template_editor import DrillTemplateEditorDialog
        except Exception as exc:
            self._set_status(f"Editor de modelos indisponível: {exc}", "warn")
            return
        dlg = DrillTemplateEditorDialog(parent=self, templates_path=getattr(self, "_drill_templates_path", None))
        if dlg.exec_() == QtWidgets.QDialog.Accepted:
            self._reload_drill_templates()
            self._set_status("Modelos de furação atualizados.", "info")

    def _on_apply_drill_template(self) -> None:
        from . import drill_templates as dtpl
        data = str(self.drill_template_combo.currentData() or "")
        tool_data = self._get_tool_data()
        setup_obj = self._get_setup()
        if setup_obj is None:
            try:
                setup_obj = camdoc.add_setup(self._doc, self._job, operation_type="Milling",
                                             apply_user_defaults=True)
                self._job.ActiveSetup = setup_obj
            except Exception as exc:
                self._set_status(f"Não foi possível criar setup para o modelo: {exc}", "error")
                return
        try:
            if data == "builtin_sequence":
                if not tool_data:
                    self._set_status("Selecione a ferramenta de furo para o modelo de sequência.", "warn")
                    return
                tpl = dtpl.builtin_spot_drill_thread_template(drill_tool=tool_data)
            elif data.startswith("saved:"):
                tname = data.split(":", 1)[1]
                templates = dtpl.list_drill_templates()
                if tname not in templates:
                    self._set_status(f'Modelo "{tname}" não encontrado.', "error")
                    return
                tpl = templates[tname]
            else:
                self._set_status("Escolha um modelo salvo ou a sequência centro + furo + rosca.", "info")
                return
            geometry = copy.deepcopy(self._geometry)
            try:
                base_params = self._collect_params()
            except Exception:
                base_params = None
            ops = dtpl.apply_drill_template(
                self._doc, self._job, setup_obj, tpl, geometry, base_params=base_params,
            )
            self.created_operations = ops
            self.created_operation = ops[-1] if ops else None
            self._set_status(f"{len(ops)} operação(ões) criada(s) pelo modelo de furação.", "info")
            self.accept()
        except Exception as exc:
            self._set_status(f"Não foi possível aplicar o modelo: {exc}", "error")
            _uimsg.warning(self, "Modelo de furação", str(exc))

    def _on_drill_template_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        template = str(self.drill_template_combo.currentData() or "custom")
        if template == "builtin_sequence" or template.startswith("saved:"):
            return
        mapping = {
            "spot_drill": ("drill", max(0.5, float(self.dwell_spin.value()))),
            "drill_tap": ("tap", None),
            "drill_peck": ("peck", None),
            "drill_ream": ("ream", None),
            "drill_bore": ("bore", max(0.25, float(self.dwell_spin.value()))),
            "drill_counterbore": ("counterbore", max(0.5, float(self.dwell_spin.value()))),
        }
        if template in mapping:
            cycle, dwell = mapping[template]
            self._set_combo(self.drill_cycle_combo, cycle)
            if dwell is not None:
                self.dwell_spin.setValue(dwell)
        self._refresh_drill_cycle_widgets()
        self._on_changed()

    def _refresh_bore_widgets(self) -> None:
        pform = getattr(self, "_passes_form", None)
        if pform is None or not hasattr(self, "bore_pitch_mode_combo"):
            return
        if str(self.kind_combo.currentData() or "") != "mill_bore":
            return
        by_angle = str(self.bore_pitch_mode_combo.currentData() or "pitch") == "angle"
        self._set_row_visible(pform, self.bore_pitch_spin, not by_angle)
        self._set_row_visible(pform, self.bore_ramp_angle_spin, by_angle)

    def _refresh_drill_cycle_widgets(self) -> None:
        if not hasattr(self, "drill_cycle_combo"):
            return
        cycle = str(self.drill_cycle_combo.currentData() or "drill")
        template = str(self.drill_template_combo.currentData() or "custom") if hasattr(self, "drill_template_combo") else "custom"
        pform = getattr(self, "_passes_form", None)
        for attr, visible in (("peck_depth_spin", cycle in ("peck", "chip_break")),
                              ("chip_break_retract_spin", cycle == "chip_break"),
                              # Sobremetal de alargamento não muda o caminho: oculto.
                              ("ream_allowance_spin", False),
                              ("spot_depth_spin", template == "spot_drill"),
                              ("bore_shift_spin", cycle == "fine_bore"),
                              ("bore_shift_dir_combo", cycle == "fine_bore"),
                              ("counterbore_diameter_spin", cycle == "counterbore"),
                              ("counterbore_depth_spin", cycle == "counterbore")):
            w = getattr(self, attr, None)
            if w is None:
                continue
            if pform is not None:
                self._set_row_visible(pform, w, visible)
            else:
                w.setVisible(visible)
            w.setEnabled(visible)

    # Campos sem botão ⋮: identidade da operação, seleção de geometria e dados
    # que vêm da ferramenta (rotação/avanços seguem a ferramenta escolhida).
    _NO_USER_DEFAULT = (
        "kind_combo", "setup_combo", "tool_combo", "material_combo", "name_edit",
        "preset_edit", "tab_positions_edit", "drill_template_combo", "speed_mode_combo",
    )
    _NO_USER_DEFAULT_PARTS = ("feed", "rpm", "surface_speed", "fz_")

    def _user_defaults_scope(self) -> str:
        return "op/" + (self._kind() or "generic")

    def _attach_user_defaults(self) -> None:
        names = user_defaults.input_attribute_names(
            self, exclude=self._NO_USER_DEFAULT, exclude_parts=self._NO_USER_DEFAULT_PARTS,
        )
        user_defaults.register_attributes(self, names, self._user_defaults_scope)
        # Alturas: um ⋮ por linha (referência + deslocamento juntos). As alturas
        # são as mesmas para todas as operações, então o padrão é comum a elas.
        for key, widgets in self._height_widgets.items():
            user_defaults.register(
                self,
                [(f"height_{key}_from", widgets["from"]), (f"height_{key}_offset", widgets["offset"])],
                "op/heights",
                anchor=widgets["reset"],
            )
        user_defaults.install_buttons(self, self.tabs)

    def _apply_user_defaults(self) -> None:
        try:
            user_defaults.apply_all(self)
            # Tolerância salva pelo usuário não deve ser trocada pela sugestão automática.
            if user_defaults.get_default(self._user_defaults_scope(), "tolerance_spin") is not None:
                self._auto_tolerance = None
        except Exception:
            pass

    def _on_kind_changed(self, *_args: Any) -> None:
        if self._loading or self._op is not None:
            return
        self._apply_user_defaults()
        kind = str(self.kind_combo.currentData())
        if self._auto_tolerance is not None:
            try:
                if abs(float(self.tolerance_spin.value()) - float(self._auto_tolerance)) < 1e-9:
                    suggested = op.tolerance_for_kind(kind, self._get_setup())
                    self.tolerance_spin.setValue(float(suggested))
                    self._auto_tolerance = float(suggested)
            except Exception:
                pass
        if self.name_edit.text().strip() == self._auto_name:
            self._auto_name = camdoc._unique_numbered_label(self._doc, operations.op_type_label(kind))
            self.name_edit.blockSignals(True)
            self.name_edit.setText(self._auto_name)
            self.name_edit.blockSignals(False)
        self._refresh_header_title()
        self._on_changed()

    def _on_boundary_mode_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        self._update_geometry_info()
        self._on_changed()

    def _on_tool_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        # Trocar de ferramenta recarrega os dados de corte dela.
        data = self._get_tool_data() or {}
        self._populate_material_presets(data)
        self._apply_tool_data_fields()
        self._on_changed()

    def _populate_material_presets(self, data: dict[str, Any], *,
                                   preset: str | None = None, material: str | None = None) -> None:
        rows = data.get("cutting_data") or []
        self.material_combo.blockSignals(True)
        self.material_combo.clear()
        chosen = 0
        for idx, row in enumerate(rows):
            if not isinstance(row, dict):
                continue
            mat_key = str(row.get("material", "") or "")
            mat_label = MATERIALS.get(mat_key, mat_key or "Padrão")
            row_name = str(row.get("name", "") or "").strip()
            label = mat_label + (f" — {row_name}" if row_name and row_name != mat_label else "")
            self.material_combo.addItem(label, idx)
            if material and mat_key == material:
                chosen = self.material_combo.count() - 1
            if preset and (row_name == preset or mat_label == preset or (not row_name and mat_label == preset)):
                chosen = self.material_combo.count() - 1
        if self.material_combo.count() > 0:
            self.material_combo.setCurrentIndex(min(chosen, self.material_combo.count() - 1))
        self.material_combo.blockSignals(False)

    def _selected_tool_cutting_row(self, data: dict[str, Any], *, sync_from_combo: bool = True) -> dict[str, Any] | None:
        rows = [r for r in (data.get("cutting_data") or []) if isinstance(r, dict)]
        if not rows:
            return None
        idx = self.material_combo.currentData() if sync_from_combo else None
        try:
            idx_int = int(idx)
            if 0 <= idx_int < len(rows):
                return rows[idx_int]
        except Exception:
            pass
        return rows[0]

    def _on_material_preset_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        if self._apply_tool_data_fields():
            self._on_changed()

    def _speed_rule_for_setup(self) -> str:
        setup = self._get_setup()
        op_type = str(getattr(setup, "OperationType", "") or "") if setup is not None else ""
        family = str(getattr(self, "_family", "milling") or "milling")
        if op_type == "MillTurn":
            return "choice"
        if op_type == "Milling" or (not op_type and family == "milling"):
            return "rpm"
        if op_type == "Turning" or (not op_type and family == "turning"):
            return "surface_speed"
        if op_type == "Wire" or family == "wire":
            return "none"
        return "choice"

    def _set_tool_row_visible(self, widget: Any, visible: bool) -> None:
        try:
            self._tool_form.setRowVisible(widget, bool(visible))
        except Exception:
            try:
                widget.setVisible(bool(visible))
            except Exception:
                pass

    def _apply_speed_mode_state(self) -> None:
        rule = self._speed_rule_for_setup()
        if rule in ("rpm", "surface_speed"):
            idx = self.speed_mode_combo.findData(rule)
            if idx >= 0:
                self.speed_mode_combo.blockSignals(True)
                self.speed_mode_combo.setCurrentIndex(idx)
                self.speed_mode_combo.blockSignals(False)
        if rule == "choice":
            # Fresamento (padrão Fusion): RPM e Vc visíveis e ligados; sai G97 com RPM.
            idx = self.speed_mode_combo.findData("rpm")
            if idx >= 0 and self.speed_mode_combo.currentIndex() != idx:
                # Operação antiga em modo Vc: preserva a Vc convertendo para RPM.
                if float(self.surface_speed_spin.value()) > 1e-9:
                    self._sync_rpm_from_surface_speed()
                self.speed_mode_combo.blockSignals(True)
                self.speed_mode_combo.setCurrentIndex(idx)
                self.speed_mode_combo.blockSignals(False)
        mode = str(self.speed_mode_combo.currentData() or "rpm")
        show_mode = False
        show_rpm = rule in ("rpm", "choice")
        show_surface = rule in ("surface_speed", "choice")
        self._set_tool_row_visible(self.speed_mode_combo, show_mode)
        self._set_tool_row_visible(self.rpm_spin, show_rpm)
        self._set_tool_row_visible(self.surface_speed_spin, show_surface)
        self.rpm_spin.setEnabled(show_rpm)
        self.surface_speed_spin.setEnabled(show_surface)
        if rule == "surface_speed":
            if float(self.surface_speed_spin.value()) <= 1e-9 and float(self.rpm_spin.value()) > 0:
                self._sync_surface_speed_from_rpm()
            self._sync_rpm_from_surface_speed()
        elif mode == "surface_speed":
            self._sync_rpm_from_surface_speed()
        else:
            self._sync_surface_speed_from_rpm()

    def _sync_rpm_from_surface_speed(self) -> None:
        data = self._get_tool_data() or {}
        try:
            dia = float(data.get("diameter", 0.0) or 0.0)
            vc = float(self.surface_speed_spin.value())
            rpm = int(round(1000.0 * vc / (math.pi * dia))) if dia > 1e-9 else 0
        except Exception:
            rpm = 0
        self.rpm_spin.blockSignals(True)
        self.rpm_spin.setValue(max(0, min(100000, rpm)))
        self.rpm_spin.blockSignals(False)

    def _sync_surface_speed_from_rpm(self) -> None:
        data = self._get_tool_data() or {}
        try:
            dia = float(data.get("diameter", 0.0) or 0.0)
            rpm = float(self.rpm_spin.value())
            vc = math.pi * dia * rpm / 1000.0 if dia > 1e-9 else 0.0
        except Exception:
            vc = 0.0
        self.surface_speed_spin.blockSignals(True)
        self.surface_speed_spin.setValue(round(vc, 3))
        self.surface_speed_spin.blockSignals(False)

    def _on_speed_mode_changed(self, *_args: Any) -> None:
        if self._loading:
            self._apply_speed_mode_state()
            return
        self._apply_speed_mode_state()
        self._on_changed()

    def _on_surface_speed_changed(self, *_args: Any) -> None:
        """Vc editada: recalcula a rotação (RPM = 1000·Vc/(π·Ø))."""
        if self._loading:
            return
        self._sync_rpm_from_surface_speed()
        self._on_changed()

    def _on_rpm_changed(self, *_args: Any) -> None:
        """Rotação editada: recalcula a velocidade de corte."""
        if self._loading:
            return
        self._sync_surface_speed_from_rpm()

    def _apply_tool_data_fields(self) -> bool:
        data = self._get_tool_data() or {}
        rows = data.get("cutting_data") or []
        if not rows:
            return False
        row = self._selected_tool_cutting_row(data) or rows[0]
        flutes = max(1, int(data.get("flutes", 1)))
        rpm = int(row.get("rpm", 0))
        fz = float(row.get("feed_per_tooth", 0.0))
        base_feed = max(50.0, rpm * flutes * fz) if rpm and fz else 0.0
        self.preset_edit.setText(str(row.get("name") or MATERIALS.get(str(row.get("material")), "Padrão")))
        self.rpm_spin.setValue(rpm)
        # Se o preset/material traz velocidade de corte, mantém o modo atual coerente.
        try:
            vc_row = float(row.get("surface_speed", 0.0) or 0.0)
        except Exception:
            vc_row = 0.0
        if str(self.speed_mode_combo.currentData() or "rpm") == "surface_speed" and vc_row > 0.0:
            self.surface_speed_spin.blockSignals(True)
            self.surface_speed_spin.setValue(vc_row)
            self.surface_speed_spin.blockSignals(False)
            self._sync_rpm_from_surface_speed()
        else:
            self._sync_surface_speed_from_rpm()
        self.fz_spin.setValue(fz)
        if float(row.get("plunge_feed", 0.0)) > 0.0:
            self.plunge_feed_spin.setValue(float(row["plunge_feed"]))
        else:
            self.plunge_feed_spin.setValue(round(base_feed * 0.5, 1))
        if float(row.get("ramp_feed", 0.0)) > 0.0:
            self.ramp_feed_spin.setValue(float(row["ramp_feed"]))
        else:
            self.ramp_feed_spin.setValue(round(base_feed * 0.6, 1))
        self._set_combo(self.coolant_combo, row.get("coolant", "flood"))
        if float(row.get("stepover", 0.0)) > 0.0:
            self.stepover_spin.setValue(float(row["stepover"]))
        if float(row.get("stepdown", 0.0)) > 0.0:
            self.max_stepdown_spin.setValue(float(row["stepdown"]))
        return True

    def _on_setup_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        # Alturas herdadas passam a mostrar o padrão do novo setup; overrides ficam.
        self._apply_height_widgets(self._collect_params())
        self._apply_speed_mode_state()
        self._on_changed()

    def _on_apply_tool_data(self) -> None:
        tool = self._get_tool()
        if tool is None:
            self._set_status("Selecione uma ferramenta primeiro.", "error")
            return
        data = self._get_tool_data() or {}
        if not (data.get("cutting_data") or []):
            self._set_status("A ferramenta selecionada não tem dados de corte cadastrados.", "warn")
            return
        self._apply_tool_data_fields()
        self._on_changed()
        self._set_status("Dados de corte da ferramenta aplicados à operação.", "info")

    def _open_tool_manager(self) -> None:
        before = {tool.Name for tool in camdoc.job_tools(self._job)}
        dialog = ToolManagerDialog(shared_catalog(), parent=None, freecad_gui=self._gui)
        dialog.exec_()
        after_tools = sorted(camdoc.job_tools(self._job), key=lambda o: int(getattr(o, "Number", 0)))
        new_tools = [tool for tool in after_tools if tool.Name not in before]
        self._populate_tools(new_tools[0].Name if new_tools else str(self.tool_combo.currentData() or ""))
        if new_tools:
            self._on_tool_changed()
            self._set_status(f'Ferramenta "{new_tools[0].ToolName}" inserida e selecionada.', "info")
        else:
            self._on_changed()

    def _sync_lead_out_same(self) -> None:
        """Espelha o tipo de aproximação na saída quando a opção está marcada."""
        if not hasattr(self, "lead_out_same_check") or not hasattr(self, "lead_out_combo"):
            return
        same = bool(self.lead_out_same_check.isChecked())
        if same:
            value = self.lead_in_combo.currentData()
            if self.lead_out_combo.currentData() != value:
                self._set_combo(self.lead_out_combo, value)
        self.lead_out_combo.setEnabled(not same)
        self.lead_out_combo.setToolTip(
            "Definido por “Saída igual à entrada”: usa o mesmo tipo de aproximação."
            if same else "Tipo de movimento de saída (lead-out) do contorno."
        )

    def _on_lead_out_same_toggled(self, _checked: bool = False) -> None:
        if self._loading:
            return
        self._sync_lead_out_same()
        self._on_changed()

    def _on_lead_in_type_for_same(self, *_args: Any) -> None:
        if self._loading:
            return
        if self.lead_out_same_check.isChecked():
            self._sync_lead_out_same()
            self._on_changed()

    def _refresh_adaptive_notes(self) -> None:
        """Avisos do Adaptive e da pré-furação, visíveis na própria aba."""
        try:
            kind = str(self.kind_combo.currentData() or "")
        except Exception:
            return
        is_area = kind in BOUNDARY_LIST_KINDS
        pre = getattr(self, "pre_drill_entry_check", None)
        predrill = bool(pre is not None and pre.isChecked()
                        and (is_area or kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot")))
        note = getattr(self, "entry_predrill_note", None)
        if note is not None:
            note.setVisible(predrill)
        label = getattr(self, "adaptive_note_label", None)
        if label is None:
            return
        msgs: list[str] = []
        if kind == "mill_adaptive":
            min_r = float(self.adaptive_min_radius_spin.value()) if hasattr(self, "adaptive_min_radius_spin") else 0.0
            rest = bool(getattr(self, "rest_machining_check", None) and self.rest_machining_check.isChecked())
            if min_r > 1e-9 or rest:
                why = "raio mínimo" if min_r > 1e-9 else "usinagem de sobra"
                msgs.append(
                    f"Com {why} ligado o Adaptive não usa o algoritmo de carga constante: "
                    "gera offsets concêntricos simples (mais rápido, porém com engajamento variável)."
                )
            try:
                from . import preferences as _prefs
                fast = _prefs.get_bool("AdaptiveFast")
            except Exception:
                fast = False
            tol = float(self.tolerance_spin.value()) if hasattr(self, "tolerance_spin") else 0.0
            if fast and tol < 0.05 - 1e-9:
                msgs.append(
                    f"Tolerância {tol:.3f} mm será usada como 0,050 mm no Adaptive "
                    "(preferência “Adaptive rápido” ligada)."
                )
        label.setText("\n".join(msgs))
        label.setVisible(bool(msgs))

    def _update_enabled_states(self) -> None:
        self._refresh_adaptive_notes()
        multiple = self.multiple_depths_check.isChecked()
        self.max_stepdown_spin.setEnabled(multiple)
        lead_in = str(self.lead_in_combo.currentData())
        self.lead_in_size_spin.setEnabled(lead_in != "none")
        lead_out = str(self.lead_out_combo.currentData())
        self.lead_out_size_spin.setEnabled(lead_out != "none")
        self.overlap_spin.setEnabled(lead_out != "none" or lead_in != "none")
        ramp = str(self.ramp_combo.currentData())
        self.ramp_angle_spin.setEnabled(ramp != "none")
        self.ramp_length_spin.setEnabled(ramp in ("linear", "zigzag"))
        is_adaptive_kind = str(self.kind_combo.currentData() or "") == "mill_adaptive"
        self.helix_diameter_spin.setEnabled(ramp == "helix" or (is_adaptive_kind and ramp != "none"))
        self.ramp_angle_spin.setEnabled(ramp != "none")
        self.every_pass_check.setEnabled(ramp != "none")

    def _set_status(self, text: str, kind: str = "info") -> None:
        object_name = {"info": "StatusInfo", "warn": "StatusWarn", "error": "StatusError"}.get(kind, "StatusInfo")
        self.status_label.setObjectName(object_name)
        self.status_label.setText(text)
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _ensure_tooltips(self) -> None:
        tips = {
            "name_edit": "Nome exibido na árvore CAM e no programa G-code.",
            "kind_combo": "Estratégia de usinagem: Facear, Contorno 2D, Cavidade 2D, Furação, Canal ou Chanfro 2D.",
            "setup_combo": "Setup que define estoque, modelo, WCS e alturas padrão.",
            "tool_combo": "Ferramenta do documento; trocar recarrega os dados de corte dela.",
            "preset_edit": "Nome do preset de corte aplicado à operação.",
            "rpm_spin": "Rotação do fuso (rpm).",
            "fz_spin": "Avanço por dente (mm/dente).",
            "plunge_feed_spin": "Avanço de mergulho vertical (mm/min).",
            "ramp_feed_spin": "Avanço de rampa/entrada inclinada (mm/min).",
            "coolant_combo": "Modo de refrigeração (M08/M07/M09 no pós).",
            "multiple_depths_check": "Divide a profundidade total em vários passes axiais.",
            "max_stepdown_spin": "Profundidade máxima removida por passe axial (mm).",
            "pass_direction_combo": "Direção das linhas de passe do Facear: X ou Y.",
            "pass_mode_combo": "Vai-e-volta alterna o sentido das linhas; mão única mantém o mesmo sentido.",
            "drill_cycle_combo": "Ciclo de furação: Furar (G81), Quebra-cavaco (G73), Pica-pau (G83) ou Roscar (G84).",
            "peck_depth_spin": "Incremento de profundidade por pique nos ciclos de quebra-cavaco/pica-pau.",
            "chip_break_retract_spin": "Pequena retração para quebrar cavaco entre piques (G73).",
            "drill_tip_through_check": "Acrescenta a ponta cônica da broca além da profundidade da geometria.",
            "finish_passes_spin": "Número de passadas de acabamento do contorno.",
            "finish_stepover_spin": "Incremento radial entre passadas de acabamento (mm).",
            "lead_in_combo": "Tipo de aproximação antes de entrar no contorno.",
            "lead_in_size_spin": "Raio/comprimento da aproximação (mm).",
            "lead_out_combo": "Tipo de afastamento ao sair do contorno.",
            "lead_out_size_spin": "Raio/comprimento do afastamento (mm).",
            "overlap_spin": "Sobreposição do corte além do ponto inicial (mm).",
            "ramp_combo": "Tipo de rampa de entrada: linear, zigue-zague, helicoidal ou nenhuma.",
            "ramp_angle_spin": "Ângulo de descida da rampa (graus).",
            "ramp_length_spin": "Comprimento/curso da rampa (mm).",
            "helix_diameter_spin": "Diâmetro da hélice de entrada (mm).",
            "every_pass_check": "Aplica a rampa em todos os passes; desligado só rampa no primeiro.",
            "same_diameter_check": "Inclui todos os furos do modelo com o mesmo diâmetro do furo clicado.",
        }
        for attr, tip in tips.items():
            widget = getattr(self, attr, None)
            if widget is None:
                continue
            try:
                if not widget.toolTip():
                    widget.setToolTip(tip)
            except Exception:
                pass

    # ================================================ E3 prévia ao vivo
    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if self._op is None:
            self._schedule_live_preview()

    def _schedule_live_preview(self) -> None:
        if self._loading or self._op is not None:
            return
        self._live_preview_token += 1
        self._live_preview_timer.start()

    def _stop_live_preview(self) -> None:
        try:
            self._live_preview_timer.stop()
        except Exception:
            pass
        self._live_preview_token += 1

    def _clear_live_preview_objects(self) -> None:
        op = self._live_preview_op
        self._live_preview_op = None
        self._live_preview_result = None
        if op is not None:
            try:
                viewport_preview.clear_toolpath(op)
            except Exception:
                pass
            try:
                op.PreviewGroup = None
            except Exception:
                pass

    def _on_dialog_finished(self, _result: int = 0) -> None:
        # Cancelar/fechar ou aceitar: a prévia temporária nunca fica no documento.
        self._stop_live_preview()
        self._clear_live_preview_objects()

    def _preview_pump(self, token: int) -> Any:
        """Callback de progresso da prévia: mantém a janela respondendo e aborta
        a prévia se a seleção/parâmetros mudaram no meio do cálculo."""
        state = {"t": 0.0}

        def pump(_percent: int = 0, _message: str = "") -> None:
            from .toolpath import GenerationCancelled
            now = time.monotonic()
            if now - state["t"] >= 0.08:
                state["t"] = now
                try:
                    QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)
                except Exception:
                    pass
            if token != self._live_preview_token or not self.isVisible():
                raise GenerationCancelled("Prévia substituída por outra mais nova.")
        return pump

    def _update_live_preview(self) -> None:
        if self._loading or self._op is not None or not self.isVisible():
            return
        if getattr(self, "_live_preview_busy", False):
            # Já há uma prévia calculando: tenta de novo quando ela terminar.
            self._live_preview_timer.start()
            return
        token = self._live_preview_token
        kind = self._kind()
        tool_obj = self._get_tool()
        setup_obj = self._get_setup()
        if tool_obj is None or setup_obj is None or kind not in SUPPORTED_KINDS:
            self._clear_live_preview_objects()
            return
        try:
            params = self._collect_params()
            tool_data = self._get_tool_data() or {}
            ctx = self._stock_context()
            errors = op.validate_parameters(params, tool_data, ctx, setup=setup_obj)
        except Exception as exc:
            self._clear_live_preview_objects()
            self._live_preview_error = str(exc)
            return
        if errors:
            self._clear_live_preview_objects()
            self._live_preview_error = errors[0]
            return
        temp = _PreviewOperation(self._doc, kind, setup_obj, tool_obj, params,
                                 copy.deepcopy(self._geometry) if isinstance(self._geometry, dict) else {},
                                 self.name_edit.text().strip() or "Prévia", self._family)
        from . import toolpath as _tpmod
        self._live_preview_busy = True
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.BusyCursor)
        try:
            _tpmod.set_progress_callback(self._preview_pump(token))
            result = generate_operation(temp)
        except Exception as exc:
            result = {"ok": False, "error": str(exc)}
        finally:
            try:
                _tpmod.set_progress_callback(None)
            except Exception:
                pass
            QtWidgets.QApplication.restoreOverrideCursor()
            self._live_preview_busy = False
        if token != self._live_preview_token or self._op is not None or not self.isVisible():
            return
        if not result.get("ok") or not result.get("moves"):
            self._clear_live_preview_objects()
            self._live_preview_error = str(result.get("error", ""))
            return
        self._live_preview_error = ""
        self._live_preview_result = dict(result)
        old = self._live_preview_op
        if old is not None:
            try:
                viewport_preview.clear_toolpath(old)
            except Exception:
                pass
        self._live_preview_op = temp
        try:
            viewport_preview.show_toolpath(
                temp, result.get("moves", []), origin=result.get("origin"),
                boundaries=result.get("boundaries"), boundary_z=result.get("boundary_z"),
            )
        except Exception:
            pass

    def _on_feed_rate_edited(self, value: float) -> None:
        """Usuário digitou o avanço em mm/min: recalcula o avanço por dente."""
        if self._loading:
            return
        tool_data = self._get_tool_data()
        rpm_eff = op.effective_rpm(self._collect_params(), tool_data)
        try:
            flutes = max(1, int((tool_data or {}).get("flutes", 1) or 1))
        except Exception:
            flutes = 1
        if rpm_eff <= 0:
            return
        self.fz_spin.setValue(max(0.0, float(value)) / float(rpm_eff * flutes))

    def _on_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        self._sync_lead_out_same()
        self._update_enabled_states()
        params = self._collect_params()
        tool_data = self._get_tool_data()
        ctx = self._stock_context()
        setup_obj = self._get_setup()
        summary = op.computed_summary(params, tool_data, ctx, setup=setup_obj,
                                      kind=str(self.kind_combo.currentData() or ""))
        errors = op.validate_parameters(params, tool_data, ctx, setup=setup_obj)
        for key, widgets in self._height_widgets.items():
            widgets["z"].setToolTip(
                f"{op.HEIGHT_LABELS[key]}: valor próprio desta operação (não segue o setup)."
                if self._height_overrides.get(key, False)
                else f"{op.HEIGHT_LABELS[key]}: usando o padrão do Setup."
            )
        warnings = list(summary["warnings"])
        kind_now = self._kind()
        if kind_now.startswith("mill_3d_"):
            try:
                from .mill3d import base as m3base
                if m3base.ocl_available():
                    warnings.append(m3base.opencamlib_unvalidated_warning())
                else:
                    warnings.append(m3base.missing_ocl_warning())
            except Exception:
                pass

        # Alturas resolvidas e diagrama
        for key, z in summary["heights"].items():
            widgets = self._height_widgets[key]
            widgets["z"].setText(f"Z = {z:.2f} mm")
            spec = params["heights"][key]
            widgets["z"].setToolTip(
                f"{op.REFERENCE_LABELS.get(spec['from'], spec['from'])} {'+' if spec['offset'] >= 0 else '−'} "
                f"{abs(spec['offset']):.2f} mm = Z {z:.2f} mm"
            )
        self.heights_diagram.set_levels(summary["heights"], ctx)
        try:
            self.illustration.set_context(kind_now, params=params, tool=tool_data or {})
        except Exception:
            pass

        # Ferramenta / prévia
        tool = self._get_tool()
        if tool_data:
            self.preview.set_tool(tool_data)
            self.tool_card.setText(
                f"T{int(tool_data.get('number', 0)):02d} · {tool_data.get('name', '')} — "
                f"{tool_type_label(tool_data)} Ø{float(tool_data.get('diameter', 0.0)):.2f} mm, "
                f"{int(tool_data.get('flutes', 0))} canais, corte {float(tool_data.get('flute_length', 0.0)):.1f} mm"
            )
            self.apply_tool_btn.setEnabled(True)
        else:
            self.preview.set_tool(None)
            self.tool_card.setText("Nenhuma ferramenta selecionada. Use “Inserir ferramenta…” para abrir o gerenciador.")
            self.apply_tool_btn.setEnabled(False)

        rpm_eff = op.effective_rpm(params, tool_data)
        try:
            flutes = max(1, int((tool_data or {}).get("flutes", 1) or 1))
        except Exception:
            flutes = 1
        fz_val = float(params.get("cutting", {}).get("feed_per_tooth", 0.0) or 0.0)
        self.feed_rate_spin.blockSignals(True)
        self.feed_rate_spin.setValue(round(float(summary["feed_rate"])))
        self.feed_rate_spin.blockSignals(False)
        self.feed_rate_spin.setEnabled(rpm_eff > 0)
        self.feed_rate_label.setText(
            f"Vf = {fz_val:.4g} mm/dente × {flutes} canais × {rpm_eff} rpm = {summary['feed_rate']:.0f} mm/min"
            if summary["feed_rate"] > 0 else "— (informe rotação, canais e avanço por dente)"
        )
        self.passes_count_label.setText(
            f"{summary['passes']} passe(s) · profundidade total {summary['total_depth']:.2f} mm"
            if summary["passes"] > 0 else f"0 passes · profundidade total {summary['total_depth']:.2f} mm"
        )

        # Resumo lateral
        linking = params["linking"]
        passes_cfg = params["passes"]
        lines = [
            f"<b>{self.name_edit.text().strip() or operations.op_type_label(str(self.kind_combo.currentData()))}</b>",
            f"<span style='color:#64748B'>{operations.op_type_label(str(self.kind_combo.currentData()))}</span>",
            "",
            f"<b>Avanço:</b> {summary['feed_rate']:.0f} mm/min",
            f"<b>Profundidade:</b> {summary['total_depth']:.2f} mm em {summary['passes']} passe(s)",
            f"<b>Topo / fundo:</b> {summary['heights']['top']:.2f} / {summary['heights']['bottom']:.2f} mm",
            f"<b>Passo lateral:</b> {float(passes_cfg['stepover']):.2f} mm · sobremetal {float(passes_cfg['stock_to_leave_radial']):.2f} radial",
            f"<b>Entrada:</b> {op.LEAD_TYPES.get(linking['lead_in_type'], '?')}"
            + (f" {float(linking['lead_in_size']):.2f} mm" if linking["lead_in_type"] != "none" else ""),
            f"<b>Saída:</b> {op.LEAD_TYPES.get(linking['lead_out_type'], '?')}"
            + (f" {float(linking['lead_out_size']):.2f} mm" if linking["lead_out_type"] != "none" else ""),
            f"<b>Rampa:</b> {op.RAMP_TYPES.get(linking['ramp_type'], '?')}"
            + (
                f" {float(linking['ramp_angle']):.2f}° · {float(linking['ramp_length']):.2f} mm"
                if linking["ramp_type"] in ("linear", "zigzag")
                else (f" Ø{float(linking['helix_diameter']):.2f} mm" if linking["ramp_type"] == "helix" else "")
            ),
        ]
        try:
            from .times import estimate_operation_time, estimate_moves_time, format_duration
            if self._op is not None:
                _est = estimate_operation_time(self._op)
            else:
                _est = estimate_moves_time(
                    (self._live_preview_result or {}).get("moves", []), params, tool_data or {}
                )
            if float(_est.get("seconds", 0.0) or 0.0) > 0.0:
                lines.append(f"<b>Tempo estimado:</b> {format_duration(_est['seconds'])}")
        except Exception:
            pass
        for which, label in (("entry", "Ponto de entrada do contorno"), ("exit", "Ponto de saída do contorno")):
            point = linking.get(which) if isinstance(linking.get(which), dict) else {}
            mode = str(point.get("mode") or "auto")
            if mode == "auto":
                text = "Automático"
            else:
                kind_label = "absoluto" if mode == "absolute" else "clicado"
                text = (
                    f"{kind_label}: X {float(point.get('x', 0.0)):.2f} · "
                    f"Y {float(point.get('y', 0.0)):.2f} · Z {float(point.get('z', 0.0)):.2f} mm"
                )
            lines.append(f"<b>{label}:</b> {text}")
        self.summary_label.setText("<br>".join(lines))

        self._update_geometry_info()
        if hasattr(self, "simulate_btn"):
            has_tp = bool(self._op is not None and operation_toolpath(self._op).get("moves"))
            self.simulate_btn.setEnabled(has_tp)
            self.post_btn.setEnabled(has_tp)
        if errors:
            self.warning_label.setObjectName("StatusError")
            self.warning_label.setText("Erro: " + errors[0] + (f" (+{len(errors) - 1})" if len(errors) > 1 else ""))
            self.warning_label.setToolTip("\n".join(errors))
        elif warnings:
            self.warning_label.setObjectName("StatusWarn")
            self.warning_label.setText("Aviso: " + warnings[0])
            self.warning_label.setToolTip("\n".join(warnings))
        else:
            self.warning_label.setObjectName("StatusWarn")
            self.warning_label.setText("")
            self.warning_label.setToolTip("")
        self.warning_label.setVisible(bool(errors or warnings))
        self.warning_label.style().unpolish(self.warning_label)
        self.warning_label.style().polish(self.warning_label)
        if errors:
            if self.status_label.text() != "Corrija os campos indicados antes de salvar.":
                self._set_status("Corrija os campos indicados antes de salvar.", "error")
        elif self.status_label.objectName() == "StatusError" or not self.status_label.text():
            self._set_status("Pronto para salvar.", "info")
        if self._op is None and self.isVisible():
            self._schedule_live_preview()

    # ------------------------------------------------- seleção de geometria
    def _kind(self) -> str:
        return str(self.kind_combo.currentData() or "")

    def _contour_refs(self) -> list[list[str]]:
        contour = self._geometry.get("contour") if isinstance(self._geometry, dict) else None
        refs = contour.get("refs") if isinstance(contour, dict) else []
        out: list[list[str]] = []
        for ref in refs or []:
            if isinstance(ref, (list, tuple)) and len(ref) == 2:
                out.append([str(ref[0]), str(ref[1])])
        return out

    def _stock_boundary_refs(self) -> list[list[str]]:
        sb = self._geometry.get("stock_boundary") if isinstance(self._geometry, dict) else None
        refs = sb.get("refs") if isinstance(sb, dict) else []
        out: list[list[str]] = []
        for ref in refs or []:
            if isinstance(ref, (list, tuple)) and len(ref) == 2:
                out.append([str(ref[0]), str(ref[1])])
        return out

    def _on_select_contour_button(self) -> None:
        self._select_target = "contour"
        self._extra_replace_index = None
        self._extra_replace_group = None
        self._on_select_contour()

    def _on_select_pocket_boundary(self) -> None:
        self._select_target = "stock_boundary"
        self._on_select_contour()

    def _on_clear_pocket_boundary(self) -> None:
        if isinstance(self._geometry, dict):
            self._geometry.pop("stock_boundary", None)
        self._refresh_geometry_list()
        self._update_geometry_info()
        self._on_changed()

    def _selection_refs(self) -> list[list[str]]:
        if self._kind() == "mill_drill":
            source = self._geometry.get("holes_source") if isinstance(self._geometry, dict) else None
            refs = source.get("refs") if isinstance(source, dict) else []
            out: list[list[str]] = []
            for ref in refs or []:
                if isinstance(ref, (list, tuple)) and len(ref) == 2:
                    out.append([str(ref[0]), str(ref[1])])
            return out
        return self._contour_refs()

    def _filtered_holes(self) -> tuple[list[dict[str, Any]], float, float, list[dict[str, Any]]]:
        holes = self._geometry.get("holes") if isinstance(self._geometry, dict) else []
        if not isinstance(holes, list):
            holes = []
        valid = [h for h in holes if isinstance(h, dict)]
        try:
            d_min = float(self.diameter_min_spin.value())
            d_max = float(self.diameter_max_spin.value())
        except Exception:
            d_min, d_max = 0.0, 1000.0
        if d_max < d_min:
            d_min, d_max = d_max, d_min
        selected = []
        for hole in valid:
            try:
                diameter = float(hole.get("diameter", 0.0))
            except (TypeError, ValueError):
                continue
            if d_min - 1e-6 <= diameter <= d_max + 1e-6:
                selected.append(hole)
        return selected, d_min, d_max, valid

    def _ref_display_text(self, ref: list[str]) -> tuple[str, bool]:
        obj_name, sub = str(ref[0]), str(ref[1])
        obj = self._doc.getObject(obj_name) if hasattr(self._doc, "getObject") else None
        if obj is None:
            return f"{obj_name}  ·  {sub}  (referência perdida)", False
        nm = str(getattr(obj, "Label", obj_name))
        return (nm if sub == "Sketch" else f"{nm}  ·  {sub}"), True

    def _contour_direction_kinds(self) -> bool:
        kind = self._kind()
        return kind == "mill_contour_2d" or kind.startswith("wire_")

    def _contour_direction_labels(self) -> tuple[bool, str, str]:
        kind = self._kind()
        if kind in ("mill_pocket_2d", "mill_adaptive"):
            side_label = op.BOUNDARY_SIDES.get(str(self.boundary_side_combo.currentData() or "inside"), "?")
        else:
            side_label = op.SIDES.get(str(self.side_combo.currentData() or "outside"), "?")
        direction_label = (
            "Concordante (fixo)" if uses_boundary_list(kind)
            else op.DIRECTIONS.get(str(self.direction_combo.currentData() or "climb"), "?")
        )
        return self._contour_rotation_clockwise(), side_label, direction_label

    def _attach_contour_direction_widget(self, list_w: Any, item: Any, text: str,
                                         foreground: Any = None) -> None:
        if not self._contour_direction_kinds():
            return
        widget = _ContourDirectionWidget(text, item, list_w, self._invert_contour_direction,
                                         foreground=foreground)
        cw, side_label, direction_label = self._contour_direction_labels()
        widget.set_direction(cw, side_label, direction_label)
        item.setSizeHint(QtCore.QSize(0, 31))
        list_w.setItemWidget(item, widget)

    def _refresh_contour_direction_widgets(self) -> None:
        if not hasattr(self, "extra_geometry_list") or not self._contour_direction_kinds():
            return
        cw, side_label, direction_label = self._contour_direction_labels()
        for i in range(self.extra_geometry_list.count()):
            item = self.extra_geometry_list.item(i)
            widget = self.extra_geometry_list.itemWidget(item)
            if isinstance(widget, _ContourDirectionWidget):
                widget.set_direction(cw, side_label, direction_label)

    def _invert_contour_direction(self) -> None:
        if self._loading:
            return
        current = str(self.direction_combo.currentData() or "climb")
        if uses_boundary_list(self._kind()):
            current_side = str(self.boundary_side_combo.currentData() or "inside")
            new_side = "outside" if current_side == "inside" else "inside"
            self.boundary_side_combo.blockSignals(True)
            self.boundary_side_combo.setCurrentIndex(max(0, self.boundary_side_combo.findData(new_side)))
            self.boundary_side_combo.blockSignals(False)
        else:
            new_value = "conventional" if current == "climb" else "climb"
            self._set_combo(self.direction_combo, new_value)
        self._refresh_contour_direction_widgets()
        self._update_arrow_button()
        self._refresh_selection_mini_bar()
        self._on_changed()

    def _refresh_geometry_list(self) -> None:
        self._fill_machining_geometry_list()
        self._fill_avoid_geometry_list()
        self._update_geometry_info()

    def _refresh_extra_geometry_list(self) -> None:
        # Mantido como alias: atualiza as duas listas sem reentrar em _update_geometry_info.
        self._fill_machining_geometry_list()
        self._fill_avoid_geometry_list()

    def _fill_machining_geometry_list(self) -> None:
        if not hasattr(self, "extra_geometry_list"):
            return
        list_w = self.extra_geometry_list
        list_w.blockSignals(True)
        list_w.clear()
        kind = self._kind()
        if kind == "mill_drill":
            refs = self._selection_refs()
            selected, d_min, d_max, all_holes = self._filtered_holes()
            if not refs:
                item = QtWidgets.QListWidgetItem("Nenhuma face ou aresta selecionada para furação")
                item.setForeground(QtGui.QColor("#77889B"))
                list_w.addItem(item)
            elif not all_holes:
                item = QtWidgets.QListWidgetItem("Nenhum furo detectado na seleção (use face com furos internos ou aresta circular)")
                item.setForeground(QtGui.QColor("#A15C00"))
                list_w.addItem(item)
            elif not selected:
                item = QtWidgets.QListWidgetItem(
                    f"Nenhum furo na faixa Ø {d_min:.2f}–Ø {d_max:.2f} mm ({len(all_holes)} detectado(s))"
                )
                item.setForeground(QtGui.QColor("#A15C00"))
                list_w.addItem(item)
            else:
                ctx = self._stock_context()
                ox, oy = float(ctx.get("origin_x", 0.0)), float(ctx.get("origin_y", 0.0))
                for hole in selected:
                    try:
                        text = (
                            f"Ø {float(hole.get('diameter', 0.0)):.2f} mm  ·  "
                            f"X {float(hole.get('x', 0.0)) - ox:.2f}  Y {float(hole.get('y', 0.0)) - oy:.2f}"
                        )
                        if hole.get("label"):
                            text += f"   ({hole.get('label')})"
                    except (TypeError, ValueError):
                        text = str(hole)
                    list_w.addItem(QtWidgets.QListWidgetItem(text))
            list_w.blockSignals(False)
            group = str(self.extra_group_combo.currentData() or "primary") if hasattr(self, "extra_group_combo") else "primary"
            has = bool(refs) or bool(self._geometry.get("holes"))
            if hasattr(self, "extra_clear_btn"):
                self.extra_clear_btn.setEnabled(bool(has))
            if hasattr(self, "extra_auto_walls_check"):
                self.extra_auto_walls_check.setVisible(False)
            self._on_geometry_item_selection_changed()
            return

        count = 0
        # Geometria principal
        for idx, ref in enumerate(self._contour_refs()):
            target, ok = self._ref_display_text(ref)
            prefix_txt = "Pocket / Contour" if uses_boundary_list(kind) else "Principal"
            if uses_boundary_list(kind):
                found = self._adaptive_side_of_ref(ref)
                if found is not None:
                    gi, side = found
                    prefix_txt = f"Pocket / Contour {gi + 1}"
                    target = f"{target}  —  {op.BOUNDARY_SIDES.get(side, side)}"
            item = QtWidgets.QListWidgetItem(f"{prefix_txt}: {target}")
            if not ok:
                item.setForeground(QtGui.QColor("#C0273A"))
            item.setData(QtCore.Qt.UserRole, ("primary", idx, [ref[0], ref[1]]))
            list_w.addItem(item)
            prefix = "Pocket / Contour" if uses_boundary_list(kind) else "Principal"
            self._attach_contour_direction_widget(list_w, item, f"{prefix}: {target}",
                                                  QtGui.QColor("#C0273A") if not ok else None)
            count += 1
        # Geometrias extras de usinagem (Cut Area / Paredes / Trim); Check fica no outro cartão.
        # Adaptive 2D tem apenas a seleção principal (sem combo de tipo).
        extra_keys = [] if uses_boundary_list(kind) else list(MACHINING_EXTRA_KEYS)
        for key in extra_keys:
            refs = self._extra_group_refs(key)
            block = self._geometry.get(key) if isinstance(self._geometry, dict) else None
            auto = bool(block.get("auto")) if isinstance(block, dict) else False
            short = EXTRA_GEOMETRY_GROUPS[key].split(" (")[0]
            for idx, ref in enumerate(refs):
                target, ok = self._ref_display_text(ref)
                item = QtWidgets.QListWidgetItem(f"{short}: {target}")
                if not ok:
                    item.setForeground(QtGui.QColor("#C0273A"))
                item.setData(QtCore.Qt.UserRole, (key, idx, [ref[0], ref[1]]))
                list_w.addItem(item)
                self._attach_contour_direction_widget(list_w, item, f"{short}: {target}",
                                                      QtGui.QColor("#C0273A") if not ok else None)
                count += 1
            if auto and not refs:
                item = QtWidgets.QListWidgetItem(f"{short}: automáticas (use Cut Area)")
                item.setForeground(QtGui.QColor("#77889B"))
                list_w.addItem(item)
        if count == 0:
            item = QtWidgets.QListWidgetItem("Nenhuma geometria selecionada")
            item.setForeground(QtGui.QColor("#77889B"))
            list_w.addItem(item)
        list_w.blockSignals(False)
        group = str(self.extra_group_combo.currentData() or "primary") if hasattr(self, "extra_group_combo") else "primary"
        if group == "primary":
            has = bool(self._selection_refs())
        else:
            block = self._geometry.get(group) if isinstance(self._geometry, dict) else None
            auto = bool(block.get("auto")) if isinstance(block, dict) else False
            has = bool(self._extra_group_refs(group)) or (group == "wall_geometry" and auto)
        if hasattr(self, "extra_clear_btn"):
            self.extra_clear_btn.setEnabled(bool(has))
        if hasattr(self, "extra_auto_walls_check"):
            self.extra_auto_walls_check.setVisible(group == "wall_geometry")
        self._on_geometry_item_selection_changed()

    def _fill_avoid_geometry_list(self) -> None:
        if not hasattr(self, "avoid_geometry_list"):
            return
        list_w = self.avoid_geometry_list
        list_w.blockSignals(True)
        list_w.clear()
        refs = self._extra_group_refs("check")
        for idx, ref in enumerate(refs):
            target, ok = self._ref_display_text(ref)
            side = CHECK_SIDE_LABELS.get(self._check_side_of_ref(ref), "")
            item = QtWidgets.QListWidgetItem(f"Check: {target}  —  {side}")
            if not ok:
                item.setForeground(QtGui.QColor("#C0273A"))
            item.setData(QtCore.Qt.UserRole, ("check", idx, [ref[0], ref[1]]))
            list_w.addItem(item)
        if not refs:
            item = QtWidgets.QListWidgetItem("Nenhuma geometria a evitar definida")
            item.setForeground(QtGui.QColor("#77889B"))
            list_w.addItem(item)
        list_w.blockSignals(False)
        if hasattr(self, "avoid_clear_btn"):
            self.avoid_clear_btn.setEnabled(bool(refs))
        self._on_avoid_item_selection_changed()

    def _geometry_help_text(self) -> str:
        kind = self._kind()
        text = GEOMETRY_HELP_TEXTS.get(kind)
        if text:
            return text
        if str(kind).startswith("mill_3d_"):
            return GEOMETRY_HELP_TEXTS.get("mill_3d_parallel", "")
        if str(kind).startswith("wire_"):
            return GEOMETRY_HELP_TEXTS.get("wire_contour", "")
        return "Selecione a geometria da operação no modelo."

    def _on_geometry_help(self) -> None:
        try:
            _uimsg.information(
                self, f"Ajuda — {operations.op_type_label(self._kind())}", self._geometry_help_text()
            )
        except Exception:
            pass

    def _geometry_info_text(self) -> str:
        """Só mensagens reais de validação/status; textos tutoriais ficam na ajuda oculta."""
        kind = self._kind()
        if kind == "mill_drill":
            refs = self._selection_refs()
            if not refs:
                return ""
            selected, d_min, d_max, all_holes = self._filtered_holes()
            if not all_holes:
                return "A seleção não tem furos circulares detectáveis."
            if not selected:
                return (
                    f"{len(all_holes)} furo(s) detectado(s), mas nenhum na faixa Ø {d_min:.2f}–Ø {d_max:.2f} mm. "
                    "Ajuste o filtro de diâmetro."
                )
            return f"{len(selected)} de {len(all_holes)} furo(s) na faixa Ø {d_min:.2f}–Ø {d_max:.2f} mm."
        refs = self._selection_refs()
        if not refs:
            return ""
        return f"{len(refs)} elemento(s) selecionado(s)."

    @staticmethod
    def _set_row_visible(form: Any, field: Any, visible: bool) -> None:
        if form is None or field is None:
            return
        try:
            label = form.labelForField(field)
            if label is not None:
                label.setVisible(bool(visible))
        except Exception:
            pass
        try:
            field.setVisible(bool(visible))
        except Exception:
            pass

    def _update_kind_visibility(self) -> None:
        kind = self._kind()
        is_drill = kind == "mill_drill"
        is_face = kind == "mill_face"
        is_pocket = kind == "mill_pocket_2d"
        is_contour_like = kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot")
        is_bore = kind == "mill_bore"
        is_circle = kind == "mill_circle"
        is_thread = kind == "mill_thread"
        is_trace = kind == "mill_trace"
        is_engrave = kind == "mill_engrave"
        is_adaptive = kind == "mill_adaptive"
        is_3d_parallel = kind == "mill_3d_parallel"
        is_3d_waterline = kind == "mill_3d_waterline"
        is_3d_roughing = kind == "mill_3d_roughing"
        is_3d_horizontal = kind == "mill_3d_horizontal"
        is_3d_scallop = kind == "mill_3d_scallop"
        is_3d_pencil = kind == "mill_3d_pencil"
        is_3d_rest = kind == "mill_3d_rest"
        is_3d = str(kind).startswith("mill_3d_")
        is_3d_spiral = kind == "mill_3d_spiral"
        is_3d_radial = kind == "mill_3d_radial"
        is_3d_ramp = kind == "mill_3d_ramp"
        is_3d_project = kind == "mill_3d_project"
        is_3d_pocket = kind == "mill_3d_pocket"
        is_3d_steep = kind == "mill_3d_steep_shallow"
        is_3d_new_step = is_3d_spiral or is_3d_radial or is_3d_ramp or is_3d_project or is_3d_steep
        is_lathe = kind.startswith("lathe_")
        is_wire = kind.startswith("wire_")
        is_lathe_face = kind == "lathe_face"
        is_lathe_profile = kind == "lathe_profile"
        is_lathe_bore = kind == "lathe_bore"
        is_lathe_drill = kind == "lathe_drill"
        is_lathe_groove = kind == "lathe_groove"
        is_lathe_partoff = kind == "lathe_partoff"
        is_lathe_thread = kind == "lathe_thread"
        gform = getattr(self, "_geometry_form", None)
        for attr, visible in (("side_combo", is_contour_like or is_wire),
                              # Cavidade/Adaptive: lado por contorno (na seleção) e sentido
                              # sempre concordante (desbaste), sem combos globais.
                              ("boundary_side_combo", False),
                              ("direction_combo", is_contour_like or is_circle or is_wire
                               or is_3d_parallel or is_3d_waterline or is_3d_horizontal or is_3d_scallop or is_3d_rest),
                              ("compensation_combo", is_contour_like),
                              ("boundary_mode_combo", is_face or is_3d_parallel or is_3d_roughing or is_3d_scallop or is_3d_rest or is_3d_new_step or is_3d_pocket),
                              ("tool_position_combo", is_face or is_3d_parallel or is_3d_roughing or is_3d_scallop or is_3d_rest or is_3d_new_step or is_3d_pocket),
                              ("boundary_offset_spin", is_face or is_3d_parallel or is_3d_roughing or is_3d_scallop or is_3d_rest or is_3d_new_step or is_3d_pocket)):
            field = getattr(self, attr, None)
            self._set_row_visible(gform, field, visible)
            if field is not None:
                field.setEnabled(visible)
        pform = getattr(self, "_passes_form", None)
        _face_spiral = is_face and hasattr(self, "face_pattern_combo") and \
            str(self.face_pattern_combo.currentData() or "lines") == "spiral"
        self._set_row_visible(pform, getattr(self, "face_pattern_combo", None), is_face)
        self._set_row_visible(pform, getattr(self, "face_start_combo", None), _face_spiral)
        self._set_row_visible(pform, getattr(self, "pass_direction_combo", None), is_face and not _face_spiral)
        self._set_row_visible(pform, getattr(self, "pass_mode_combo", None), (is_face and not _face_spiral) or is_3d_parallel or is_3d_scallop or is_3d_horizontal or is_3d_rest)
        self._set_row_visible(pform, getattr(self, "stepover_spin", None), is_face or is_pocket or is_3d_parallel or is_3d_horizontal or is_3d_rest or is_3d_new_step)
        self._set_row_visible(pform, getattr(self, "stepover_min_spin", None), is_pocket)
        self._set_row_visible(pform, getattr(self, "stepover_max_spin", None), is_pocket)
        self._set_row_visible(pform, getattr(self, "pocket_pattern_combo", None), is_pocket)
        _pat = str(self.pocket_pattern_combo.currentData() or "offset") if hasattr(self, "pocket_pattern_combo") else "offset"
        _raster = _pat in ("zigzag", "parallel")
        self._set_row_visible(pform, getattr(self, "pocket_start_combo", None), is_pocket and not _raster)
        self._set_row_visible(pform, getattr(self, "pocket_angle_spin", None), is_pocket and _raster)
        self._set_row_visible(pform, getattr(self, "pass_angle_spin", None), (is_face and not _face_spiral) or is_3d_parallel or is_3d_scallop or is_3d_horizontal or is_3d_rest)
        self._set_row_visible(pform, getattr(self, "stock_extension_spin", None), is_face)
        for attr in ("blank_distance_spin", "floor_stock_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_face)
        self._set_row_visible(pform, getattr(self, "wall_stock_spin", None), is_face or is_3d)
        for attr in ("stock_3d_spin", "tolerance_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_3d)
        self._set_row_visible(pform, getattr(self, "rough_stepover_spin", None), is_3d_roughing or is_3d_pocket)
        for attr in ("waterline_min_slope_spin", "waterline_max_slope_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_3d_waterline)
        self._set_row_visible(pform, getattr(self, "scallop_height_spin", None), is_3d_scallop)
        self._set_row_visible(pform, getattr(self, "steep_angle_spin", None), is_3d_steep)
        for attr in ("pencil_min_angle_spin", "pencil_depth_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_3d_pencil)
        for attr in ("rest_previous_diameter_spin", "rest_threshold_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_3d_rest)
        for attr in ("lathe_profile_start_ext_spin", "lathe_profile_end_ext_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_lathe_profile or is_lathe_bore)
        self._set_row_visible(pform, getattr(self, "lathe_hole_depth_spin", None), is_lathe_drill)
        for attr in ("lathe_groove_z_spin", "lathe_groove_width_spin", "lathe_groove_depth_spin",
                     "lathe_groove_overlap_spin", "lathe_groove_peck_spin", "lathe_groove_finish_check"):
            self._set_row_visible(pform, getattr(self, attr, None), is_lathe_groove)
        for attr in ("lathe_partoff_z_spin", "lathe_partoff_feed_red_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_lathe_partoff)
        for attr in ("lathe_thread_length_spin", "lathe_thread_clearance_spin",
                     "lathe_thread_finish_spin", "lathe_thread_chamfer_spin", "lathe_thread_spring_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_lathe_thread)
        if hasattr(self, "lathe_trim_widget"):
            self.lathe_trim_widget.setVisible(is_lathe_profile or is_lathe_bore)
            self._refresh_lathe_trim_label()
        if hasattr(self, "pocket_boundary_widget"):
            # Retirado da interface: a lista de contornos Dentro/Fora já define a área.
            # Operações antigas com "stock_boundary" continuam sendo lidas pelo gerador.
            self.pocket_boundary_widget.setVisible(False)
            refs = self._stock_boundary_refs()
            if refs:
                self.pocket_boundary_label.setText(f"Fronteira do bruto: {len(refs)} elemento(s) selecionado(s)")
            else:
                self.pocket_boundary_label.setText("Fronteira do bruto: automática (bruto do setup)")
            self.clear_pocket_boundary_btn.setEnabled(bool(refs))
        self._set_row_visible(pform, getattr(self, "stock_radial_spin", None), is_contour_like or is_pocket or is_adaptive or is_lathe_profile or is_lathe_bore)
        self._set_row_visible(pform, getattr(self, "finish_passes_spin", None), is_contour_like or is_lathe_profile or is_lathe_bore)
        self._set_row_visible(pform, getattr(self, "finish_stepover_spin", None), is_contour_like)
        self._set_row_visible(pform, getattr(self, "radial_rough_passes_spin", None), is_contour_like)
        self._set_row_visible(pform, getattr(self, "radial_rough_stepover_spin", None), is_contour_like)
        self._set_row_visible(pform, getattr(self, "bottom_finish_passes_spin", None), is_contour_like or is_pocket)
        self._set_row_visible(pform, getattr(self, "spring_pass_check", None), is_contour_like or is_pocket)
        self._set_row_visible(pform, getattr(self, "depth_order_combo", None), is_pocket)
        # E7: tolerância e suavização uniformes também em torno/fio/furação.
        self._set_row_visible(pform, getattr(self, "tolerance_spin", None), True)
        self._set_row_visible(pform, getattr(self, "smoothing_spin", None), True)
        for attr in ("pre_drill_entry_check", "pre_drill_depth_spin"):
            self._set_row_visible(pform, getattr(self, attr, None),
                                  is_contour_like or is_pocket or is_adaptive)
        for attr in ("chamfer_width_spin", "chamfer_tip_offset_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), kind == "mill_chamfer_2d")
        for attr in ("taper_angle_spin", "tabs_check", "tab_mode_combo", "tab_count_spin",
                     "tab_positions_edit", "tab_width_spin", "tab_height_spin", "tab_angle_spin",
                     "tab_shape_combo"):
            self._set_row_visible(pform, getattr(self, attr, None), is_contour_like)
        for attr in ("rest_machining_check", "rest_tool_diameter_spin"):
            self._set_row_visible(pform, getattr(self, attr, None),
                                  is_contour_like or is_pocket or is_adaptive or is_3d)
        for attr in ("finish_depth_spin", "finish_depth_passes_spin"):
            self._set_row_visible(pform, getattr(self, attr, None),
                                  is_face or is_pocket or is_contour_like or is_adaptive or is_3d)
        self._set_row_visible(pform, getattr(self, "pocket_corner_radius_spin", None), is_pocket)
        self._set_row_visible(pform, getattr(self, "adaptive_min_radius_spin", None), is_adaptive)
        self._set_row_visible(pform, getattr(self, "flat_area_detection_check", None),
                              is_pocket or is_adaptive)
        self._set_row_visible(pform, getattr(self, "open_ext_widget", None), is_contour_like)
        self._set_row_visible(pform, getattr(self, "drill_cycle_combo", None), is_drill)
        self._set_row_visible(pform, getattr(self, "drill_return_plane_combo", None), is_drill)
        self._set_row_visible(pform, getattr(self, "peck_depth_spin", None), is_drill)
        self._set_row_visible(pform, getattr(self, "chip_break_retract_spin", None), is_drill)
        self._set_row_visible(pform, getattr(self, "drill_tip_through_check", None), is_drill)
        self._set_row_visible(pform, getattr(self, "drill_breakthrough_spin", None), is_drill)
        for attr in ("drill_template_combo", "drill_template_save_btn", "drill_template_apply_btn",
                     "drill_template_edit_btn", "drill_order_combo"):
            self._set_row_visible(pform, getattr(self, attr, None), is_drill)
        self._set_row_visible(pform, getattr(self, "dwell_spin", None), is_drill or is_lathe_drill or is_lathe_groove)
        for attr in ("ream_allowance_spin", "counterbore_diameter_spin", "counterbore_depth_spin",
                     "spot_depth_spin", "bore_shift_spin", "bore_shift_dir_combo"):
            self._set_row_visible(pform, getattr(self, attr, None), is_drill)
        if hasattr(self, "peck_depth_spin") and is_drill:
            self._refresh_drill_cycle_widgets()
            self.drill_cycle_combo.setEnabled(True)
        for attr in ("bore_diameter_spin", "bore_pitch_mode_combo", "bore_pitch_spin",
                     "bore_ramp_angle_spin", "bore_direction_combo", "bore_bottom_pass_check",
                     "bore_depth_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_bore)
        if is_bore:
            self._refresh_bore_widgets()
        for attr in ("circle_mode_combo", "circle_diameter_spin", "circle_offset_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_circle)
        for attr in ("thread_mode_combo", "thread_diameter_spin", "thread_pitch_spin", "thread_starts_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_thread or is_lathe_thread)
        self._set_row_visible(pform, getattr(self, "trace_offset_spin", None), is_trace)
        for attr in ("engrave_depth_spin", "engrave_passes_spin", "engrave_width_spin"):
            self._set_row_visible(pform, getattr(self, attr, None), is_engrave)
        self._set_row_visible(pform, getattr(self, "adaptive_load_spin", None), is_adaptive)
        # Só mostra na aba Ligações os campos que afetam a trajetória da estratégia.
        # Cavidade 2D não usa lead-in/lead-out (entra por rampa/ponto de entrada).
        lead_visible = (is_contour_like or is_circle or is_adaptive or is_3d or is_face)
        for group in (getattr(self, "_lead_in_group", None), getattr(self, "_lead_out_group", None)):
            if group is not None:
                group.setVisible(lead_visible)
        retract_group = getattr(self, "_retract_group", None)
        if retract_group is not None:
            retract_group.setVisible(not (is_lathe or is_wire))
        for w in getattr(self, "_link_feed_widgets", ()):
            self._set_tool_row_visible(w, not (is_lathe or is_wire))
        if hasattr(self, "_points_group"):
            self._points_group.setVisible(is_contour_like or is_drill or is_pocket or is_adaptive)
            area_kind = is_pocket or is_adaptive
            if is_drill:
                what = "da furação"
            elif area_kind:
                what = "da cavidade"
            else:
                what = "do contorno"
            # Cavidade/Adaptive só usam o ponto de entrada (a saída é o fim do desbaste).
            self._points_group.setTitle(
                f"Ponto de entrada {what}" if area_kind else f"Pontos de entrada e saída {what}"
            )
            for blk, word in ((getattr(self, "_entry_point_block", None), "entrada"),
                              (getattr(self, "_exit_point_block", None), "saída")):
                if blk is None:
                    continue
                blk.setTitle(f"Ponto de {word} {what}")
                hdr = getattr(blk, "_fcam_header", None)
                if hdr is not None:
                    hdr.setText(f"PONTO DE {word.upper()} {what.upper()}")
            if area_kind and getattr(self, "_entry_point_block", None) is not None:
                self._entry_point_block._fcam_desc.setText(
                    "Onde a ferramenta desce para começar o desbaste. Pode ficar fora do bloco "
                    "(clique no 3D ou digite X/Y no WCS): a descida usa o modo abaixo e só é "
                    "aplicada quando o caminho até o corte não atravessa a peça."
                )
            elif getattr(self, "_entry_point_block", None) is not None:
                self._entry_point_block._fcam_desc.setText(
                    "Onde a ferramenta começa o contorno (modo automático, X/Y/Z no WCS ou ponto clicado no modelo)."
                )
            if getattr(self, "_exit_point_block", None) is not None:
                self._exit_point_block.setVisible(not area_kind)
            self._refresh_adaptive_notes()
        if hasattr(self, "_ramp_group"):
            self._ramp_group.setVisible(is_contour_like or is_pocket or is_circle or is_adaptive
                                        or _face_spiral)
        ramp_form = getattr(self, "_ramp_form", None)
        if ramp_form is not None:
            self._set_row_visible(ramp_form, getattr(self, "helix_diameter_spin", None),
                                  is_contour_like or is_adaptive)
            self._set_row_visible(ramp_form, getattr(self, "every_pass_check", None),
                                  is_contour_like or is_pocket)
            # Adaptive: entrada sempre helicoidal (ângulo + diâmetro); sem comprimento.
            self._set_row_visible(ramp_form, getattr(self, "ramp_length_spin", None), not is_adaptive)
        if hasattr(self, "adaptive_ramp_note"):
            self.adaptive_ramp_note.setVisible(is_adaptive)
        if hasattr(self, "_keep_down_group"):
            self._keep_down_group.setVisible(
                is_contour_like or is_pocket
                or (is_3d and not is_3d_roughing and not is_3d_pencil)
            )
        try:
            self.tabs.setTabVisible(4, True)
        except Exception:
            pass
        # Drilling/Bore/Thread/Trace/Engrave não usam profundidades múltiplas nem sobremetal.
        depth_kinds = (is_face or is_pocket or is_contour_like or is_circle or is_adaptive
                       or is_3d_waterline or is_3d_roughing or is_lathe_face or is_lathe_profile or is_lathe_bore)
        self._set_row_visible(pform, getattr(self, "multiple_depths_check", None),
                              is_face or is_pocket or is_contour_like or is_circle or is_adaptive
                              or is_3d_waterline or is_3d_roughing or is_lathe_face)
        self._set_row_visible(pform, getattr(self, "max_stepdown_spin", None),
                              depth_kinds)
        self._set_row_visible(pform, getattr(self, "stock_axial_spin", None),
                              is_face or is_pocket or is_contour_like or is_circle or is_adaptive
                              or is_lathe_face or is_lathe_profile or is_lathe_bore)
        if hasattr(self, "wire_group"):
            self.wire_group.setVisible(is_wire)
        if hasattr(self, "wire_sync_widget"):
            show_sync = is_wire and kind == "wire_4axis"
            self.wire_sync_widget.setVisible(show_sync)
            if show_sync:
                self._refresh_wire_sync_label()
        if hasattr(self, "extra_geometry_widget"):
            self.extra_geometry_widget.setVisible(True)
            self._populate_extra_groups()
        if hasattr(self, "avoid_geometry_widget"):
            self.avoid_geometry_widget.setVisible("check" in extra_groups_for_kind(kind))
        self._update_arrow_button()

    def _update_geometry_info(self, *_args: Any) -> None:
        kind = self._kind()
        is_drill = kind == "mill_drill"
        has_geometry = bool(self._selection_refs()) or (is_drill and bool(self._geometry.get("holes")))
        if hasattr(self, "geometry_info"):
            info_text = self._geometry_info_text()
            self.geometry_info.setText(info_text)
            self.geometry_info.setVisible(bool(info_text))

        if hasattr(self, "select_contour_btn"):
            self.select_contour_btn.setEnabled(bool(kind in MILLING_KINDS or kind.startswith("wire_")))
            if is_drill:
                self.select_contour_btn.setText("Selecionar furos…")
            else:
                self.select_contour_btn.setText("Selecionar…")
            self.contour_list.setEnabled(True)
        if hasattr(self, "diameter_filter_widget"):
            self.diameter_filter_widget.setVisible(is_drill)
        if hasattr(self, "same_diameter_check"):
            self.same_diameter_check.setVisible(is_drill)
        self._update_kind_visibility()

    def _on_same_diameter_toggled(self, checked: bool) -> None:
        if self._loading or self._kind() != "mill_drill":
            return
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        self._geometry["same_diameter"] = bool(checked)
        holes = self._geometry.get("holes") or []
        if checked and holes:
            try:
                diameter = float(holes[0].get("diameter", 0.0))
            except Exception:
                diameter = 0.0
            all_same = detect_same_diameter_holes(self._doc, diameter) if diameter > 0.0 else []
            if all_same:
                self._geometry["holes"] = all_same
        self._refresh_geometry_list()
        self._on_changed()

    def _on_live_selection_changed(self, refs: list[Any]) -> None:
        if self._loading:
            return
        if not refs:
            return
        try:
            expanded = expand_chain_refs(self._doc, refs)
        except Exception:
            expanded = [list(r) for r in refs if isinstance(r, (list, tuple)) and len(r) == 2]
        if self._kind() == "mill_drill":
            holes = detect_holes(self._doc, expanded)
            if self.same_diameter_check.isChecked() and holes:
                try:
                    diameter = float(holes[0].get("diameter", 0.0))
                    same = detect_same_diameter_holes(self._doc, diameter)
                    if same:
                        holes = same
                except Exception:
                    pass
            self._geometry = {
                "holes_source": {"refs": expanded},
                "holes": holes,
                "diameter_min": float(self.diameter_min_spin.value()),
                "diameter_max": float(self.diameter_max_spin.value()),
                "same_diameter": bool(self.same_diameter_check.isChecked()),
            }
        else:
            if not isinstance(self._geometry, dict):
                self._geometry = {}
            self._geometry["contour"] = {"refs": expanded}
        self._refresh_geometry_list()
        self._on_changed()

    def _contour_rotation_clockwise(self) -> bool:
        kind = self._kind()
        if kind in ("mill_pocket_2d", "mill_adaptive"):
            side = str(self.boundary_side_combo.currentData() or "inside")
            climb = True if uses_boundary_list(kind) else str(self.direction_combo.currentData()) != "conventional"
        else:
            side = str(self.side_combo.currentData() or "outside")
            climb = str(self.direction_combo.currentData()) != "conventional"
        if uses_boundary_list(kind):
            # Desbaste fixo concordante; dentro = a cavidade gira anti-horária.
            return side == "inside"
        if side in ("outside", "center"):
            return climb
        if side == "inside":
            return not climb
        return False

    def _update_arrow_button(self) -> None:
        """Atualiza o sentido exibido nos itens da lista de contornos."""
        self._refresh_contour_direction_widgets()

    def _on_toggle_direction_arrow(self) -> None:
        self._invert_contour_direction()

    def _on_simulate(self) -> None:
        op_obj = self._op
        if op_obj is None or not operation_toolpath(op_obj).get("moves"):
            self._set_status("Salve/regere a operação para poder simular a trajetória.", "warn")
            return
        gui = self._gui
        main_window = None
        try:
            main_window = gui.getMainWindow() if gui is not None and hasattr(gui, "getMainWindow") else None
        except Exception:
            main_window = None
        if main_window is None:
            try:
                main_window = QtWidgets.QApplication.activeWindow()
            except Exception:
                main_window = None
        # Salva/regenera o que estiver mudado e fecha o painel para liberar o
        # viewport para a simulação 3D (antes abria o diálogo 2D antigo).
        self._on_accept()
        if self.result() != QtWidgets.QDialog.Accepted:
            return

        def _launch() -> None:
            try:
                from .sim.playback import simulate_3d

                simulate_3d(op_obj, parent=main_window, install_events=True, ask_holder=True)
            except Exception as exc:
                try:
                    import FreeCADGui as _Gui
                    from .commands import _status
                    _status(f"Não foi possível abrir a simulação 3D: {exc}", 8000)
                except Exception:
                    pass

        QtCore.QTimer.singleShot(0, _launch)

    def _on_post_gcode(self) -> None:
        if self._op is None:
            self._set_status("Salve a operação antes de gerar o G-code.", "warn")
            return
        try:
            from .post import PostError, fanuc_gcode, write_gcode
            from .post_dialog import PostDialog
        except Exception as exc:
            self._set_status(f"Pós-processador indisponível: {exc}", "warn")
            return
        try:
            dlg = PostDialog(self, operation=self._op)
            if dlg.exec_() != QtWidgets.QDialog.Accepted:
                return
            post_opts = dlg.values()
            fanuc_gcode(self._op, **post_opts)
        except PostError as exc:
            self._set_status(str(exc), "warn")
            return
        if self._kind().startswith("wire_"):
            try:
                from .wire.post import incomplete_gcode_reason
                reason = incomplete_gcode_reason(self._op)
            except Exception:
                reason = ""
            if reason:
                ans = _uimsg.question(
                    self, "G-code de fio incompleto",
                    reason + "\n\nGerar o G-code mesmo assim?",
                    QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
                    QtWidgets.QMessageBox.No,
                )
                if ans != QtWidgets.QMessageBox.Yes:
                    self._set_status("Geração de G-code cancelada: trajetória incompleta.", "info")
                    return
        try:
            from . import post_profiles as _pp
            _prof = _pp.profile_for_setup(getattr(self._op, "Setup", None))
            ext, plabel = _pp.file_extension(_prof), str(_prof.get("label", ""))
        except Exception:
            ext, plabel = ".nc", ""
        default_name = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(self._op.Label)) + ext
        path, _filt = QtWidgets.QFileDialog.getSaveFileName(
            self, f"Salvar G-code — {plabel}" if plabel else "Salvar G-code", default_name,
            "G-code (*.nc *.tap *.gcode *.ngc *.h *.mpf);;Todos os arquivos (*)"
        )
        if not path:
            return
        try:
            write_gcode(self._op, path, **post_opts)
            self._set_status(f"G-code ({plabel or 'pós do setup'}) salvo em {path}.", "info")
        except Exception as exc:
            self._set_status(f"Não foi possível salvar o G-code: {exc}", "warn")

    def _on_diameter_filter_changed(self, *_args: Any) -> None:
        if self._loading or self._kind() != "mill_drill":
            return
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        self._geometry["diameter_min"] = float(self.diameter_min_spin.value())
        self._geometry["diameter_max"] = float(self.diameter_max_spin.value())
        self._refresh_geometry_list()
        self._on_changed()

    def _refresh_lathe_trim_label(self) -> None:
        if not hasattr(self, "lathe_trim_label"):
            return
        trim = self._geometry.get("lathe_profile_trim") if isinstance(self._geometry, dict) else None
        if not isinstance(trim, dict) or not trim:
            self.lathe_trim_label.setText("Trecho do perfil: perfil inteiro")
            return
        parts = []
        for which, label in (("start", "início"), ("end", "fim")):
            ent = trim.get(which)
            if isinstance(ent, dict):
                parts.append(f"{label} r={float(ent.get('r', 0.0)):.2f} z={float(ent.get('z', 0.0)):.2f}")
        self.lathe_trim_label.setText("Trecho do perfil: " + (" · ".join(parts) if parts else "perfil inteiro"))

    def _pick_profile_trim(self, which: str) -> None:
        setup = self._get_setup()
        if setup is None or not camdoc.setup_compatible(setup, "turning"):
            self._set_status("Escolha um setup de torneamento para escolher o trecho do perfil.", "warn")
            return
        if self._gui is None or not hasattr(self._gui, "getMainWindow"):
            self._set_status("A escolha no modelo só está disponível na interface gráfica do FreeCAD.", "warn")
            return
        res = self._run_dialog_unblocked(lambda: pick_point_nonmodal(
            self._doc, self._gui, parent=None,
            title="Início do trecho do perfil" if which == "start" else "Fim do trecho do perfil",
            hint="Clique no perfil do modelo no ponto de início/fim do trecho e conclua.",
        ))
        self._apply_profile_trim_pick(which, res)

    def _apply_profile_trim_pick(self, which: str, res: dict[str, Any] | None) -> None:
        setup = self._get_setup()
        if setup is None or not camdoc.setup_compatible(setup, "turning"):
            self._set_status("Escolha um setup de torneamento para escolher o trecho do perfil.", "warn")
            return
        from .lathe import geo as lgeo
        try:
            ctx = lgeo.setup_context(setup, self._doc)
        except Exception as exc:
            self._set_status(f"Não foi possível ler o setup de torno: {exc}", "warn")
            return
        if not res:
            return
        try:
            gx, gy, gz = float(res.get("x", 0.0)), float(res.get("y", 0.0)), float(res.get("z", 0.0))
            r = math.hypot(gx - float(ctx["cx"]), gy - float(ctx["cy"]))
            z = gz - float(ctx["face_z"])
        except Exception:
            self._set_status("Ponto escolhido inválido para o perfil do torno.", "warn")
            return
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        trim = dict(self._geometry.get("lathe_profile_trim") or {})
        trim[which] = {"r": round(r, 4), "z": round(z, 4), "label": str(res.get("label", ""))}
        self._geometry["lathe_profile_trim"] = trim
        self._refresh_lathe_trim_label()
        self._update_geometry_info()
        self._on_changed()
        self._set_status(
            f"{'Início' if which == 'start' else 'Fim'} do trecho definido em r={r:.2f} mm, z={z:.2f} mm (torno).",
            "info",
        )

    def _refresh_wire_sync_label(self) -> None:
        if not hasattr(self, "wire_sync_label"):
            return
        sp = self._geometry.get("sync_point") if isinstance(self._geometry, dict) else None
        if isinstance(sp, dict):
            try:
                x, y = float(sp.get("x", 0.0)), float(sp.get("y", 0.0))
                label = str(sp.get("label", "") or "")
                self.wire_sync_label.setText(
                    f"Sincronismo 4 eixos: X {x:.3f} · Y {y:.3f} mm (WCS)"
                    + (f" — {label}" if label else "")
                )
                self.wire_sync_clear_btn.setEnabled(True)
                return
            except Exception:
                pass
        elif isinstance(sp, (list, tuple)) and len(sp) >= 2:
            try:
                self.wire_sync_label.setText(
                    f"Sincronismo 4 eixos: X {float(sp[0]):.3f} · Y {float(sp[1]):.3f} mm (WCS)"
                )
                self.wire_sync_clear_btn.setEnabled(True)
                return
            except Exception:
                pass
        self.wire_sync_label.setText("Sincronismo 4 eixos: automático")
        self.wire_sync_clear_btn.setEnabled(False)

    def _pick_wire_sync(self) -> None:
        if self._gui is None or not hasattr(self._gui, "getMainWindow"):
            self._set_status("O clique no modelo só está disponível na interface gráfica do FreeCAD.", "warn")
            return
        res = self._run_dialog_unblocked(lambda: pick_point_nonmodal(
            self._doc, self._gui, parent=None,
            title="Ponto de sincronismo (4 eixos)",
            hint="Clique no ponto dos perfis que deve sincronizar o perfil superior e o inferior e conclua.",
        ))
        self._apply_wire_sync_pick(res)

    def _apply_wire_sync_pick(self, res: dict[str, Any] | None) -> None:
        if res is None:
            self._refresh_wire_sync_label()
            return
        ctx = self._stock_context()
        try:
            wx = float(res.get("x", 0.0)) - float(ctx.get("origin_x", 0.0))
            wy = float(res.get("y", 0.0)) - float(ctx.get("origin_y", 0.0))
            wz = float(res.get("z", 0.0)) - float(ctx.get("origin_z", 0.0))
        except (TypeError, ValueError):
            wx = wy = wz = 0.0
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        self._geometry["sync_point"] = {
            "x": round(wx, 4), "y": round(wy, 4), "z": round(wz, 4),
            "label": str(res.get("label") or ""),
            "ref": list(res.get("ref") or []),
        }
        self._refresh_wire_sync_label()
        self._update_geometry_info()
        self._set_status(
            f"Ponto de sincronismo 4 eixos em X {wx:.3f} · Y {wy:.3f} mm (WCS).", "info"
        )
        self._on_changed()

    def _clear_wire_sync(self) -> None:
        if isinstance(self._geometry, dict):
            self._geometry.pop("sync_point", None)
        self._refresh_wire_sync_label()
        self._update_geometry_info()
        self._on_changed()

    def _clear_profile_trim(self) -> None:
        if isinstance(self._geometry, dict):
            self._geometry.pop("lathe_profile_trim", None)
        self._refresh_lathe_trim_label()
        self._update_geometry_info()
        self._on_changed()

    def _set_contour_refs(self, refs: list[Any], *, chain_mode: str | None = None) -> None:
        clean = []
        for ref in refs or []:
            if isinstance(ref, (list, tuple)) and len(ref) == 2:
                pair = [str(ref[0]), str(ref[1])]
                if pair not in clean:
                    clean.append(pair)
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        contour_data: dict[str, Any] = {"refs": clean}
        if chain_mode == "open":
            contour_data["chain_mode"] = "open"
        self._geometry["contour"] = contour_data
        self._normalize_adaptive_contours()
        self._refresh_geometry_list()
        self._on_changed()

    def _on_clear_contour(self) -> None:
        if not self._selection_refs() and not self._geometry.get("holes"):
            return
        if self._kind() == "mill_drill":
            self._geometry = {}
            self._refresh_geometry_list()
            self._on_changed()
        else:
            self._set_contour_refs([])
        if self._op is not None:
            try:
                viewport_preview.clear_toolpath(self._op)
            except Exception:
                pass
        self._set_status("Geometria removida da operação.", "info")

    def _gui_selected_refs(self) -> list[list[str]]:
        refs: list[list[str]] = []
        if self._gui is None:
            return refs
        try:
            selection = self._gui.Selection.getSelectionEx()
        except Exception:
            return refs
        for sel in selection:
            obj = sel.Object
            if camdoc._is_tool(obj) or camdoc._is_setup(obj) or camdoc._is_operation(obj) or camdoc._is_job(obj):
                continue
            if getattr(obj, "Shape", None) is None:
                continue
            type_id = str(getattr(obj, "TypeId", ""))
            subs = [str(s) for s in (getattr(sel, "SubElementNames", []) or [])]
            if type_id.startswith("Sketcher::"):
                ref = [obj.Name, "Sketch"]
                if ref not in refs:
                    refs.append(ref)
                continue
            for sub in subs:
                if sub.startswith("Edge") or sub.startswith("Face"):
                    ref = [obj.Name, sub]
                    if ref not in refs:
                        refs.append(ref)
        return refs

    def _preload_gui_selection(self, refs: list[Any]) -> None:
        if self._gui is None:
            return
        try:
            self._gui.Selection.clearSelection()
        except Exception:
            pass
        for ref in refs or []:
            try:
                if isinstance(ref, (list, tuple)) and len(ref) == 2:
                    obj = self._doc.getObject(str(ref[0]))
                    if obj is not None:
                        self._gui.Selection.addSelection(obj, str(ref[1]))
            except Exception:
                pass

    def _dock_dialog_for_selection(self) -> None:
        try:
            mw = self._gui.getMainWindow() if self._gui is not None else None
            if mw is None:
                return
            mw_rect = mw.geometry()
            width = min(620, max(430, int(mw_rect.width() * 0.42)))
            height = max(420, min(int(self.height()), int(mw_rect.height()) - 90))
            self.resize(width, height)
            self.move(mw_rect.x() + mw_rect.width() - width - 12, mw_rect.y() + 56)
        except Exception:
            pass

    def _refresh_selection_mini_bar(self) -> None:
        mini = getattr(self, "_selection_mini", None)
        if mini is None:
            return
        try:
            if self._live_multi_contour:
                with_sides = self._live_group_has_sides()
                mini.set_items(
                    [self._adaptive_group_label(item["refs"]) for item in self._live_contour_groups],
                    "",
                    pending_label="Seleção atual",
                    sides=[item.get("side") for item in self._live_contour_groups]
                    if with_sides else None,
                    on_side_changed=self._on_live_contour_side_changed if with_sides else None,
                    side_labels=CHECK_SIDE_LABELS if self._live_group == "check" else None,
                )
                self._update_live_buttons()
            else:
                mini.set_state(len(self._live_refs))
        except Exception:
            pass

    # ---------------------------------------------------- lado por contorno
    def _live_group_has_sides(self) -> bool:
        group = str(getattr(self, "_live_group", ""))
        if group == "check":
            return True  # evitar dentro / evitar fora
        return uses_boundary_list(self._kind()) and group == "primary"

    def _check_side_groups(self) -> list[dict[str, Any]]:
        """Geometrias a evitar com o lado (evitar dentro/fora), coerentes com as refs."""
        refs = [[str(r[0]), str(r[1])] for r in self._extra_group_refs("check")
                if isinstance(r, (list, tuple)) and len(r) == 2]
        block = self._geometry.get("check") if isinstance(self._geometry, dict) else None
        saved = block.get("groups") if isinstance(block, dict) else None
        present = {tuple(r) for r in refs}
        groups: list[dict[str, Any]] = []
        used: set[tuple[str, str]] = set()
        for item in saved if isinstance(saved, list) else []:
            if not isinstance(item, dict):
                continue
            grefs = [[str(r[0]), str(r[1])] for r in item.get("refs") or []
                     if isinstance(r, (list, tuple)) and len(r) == 2
                     and tuple(map(str, r)) in present and tuple(map(str, r)) not in used]
            if grefs:
                side = str(item.get("side") or "inside")
                groups.append({"refs": grefs, "side": side if side in ("inside", "outside") else "inside"})
                used.update(tuple(r) for r in grefs)
        remaining = [r for r in refs if tuple(r) not in used]
        for group in self._adaptive_contour_groups(remaining):
            groups.append({"refs": group, "side": "inside"})
        return groups

    def _check_side_of_ref(self, ref: list[str]) -> str:
        block = self._geometry.get("check") if isinstance(self._geometry, dict) else None
        for item in (block.get("groups") if isinstance(block, dict) else None) or []:
            if isinstance(item, dict) and [str(ref[0]), str(ref[1])] in [
                [str(r[0]), str(r[1])] for r in item.get("refs") or []
            ]:
                return str(item.get("side") or "inside")
        return "inside"

    def _default_boundary_side(self) -> str:
        try:
            side = str(self.boundary_side_combo.currentData() or "inside")
        except Exception:
            side = "inside"
        return side if side in ("inside", "outside") else "inside"

    def _adaptive_side_groups(self) -> list[dict[str, Any]]:
        """Contornos do Adaptive com o lado de cada um, coerentes com a geometria.

        Mantém o lado dos contornos que continuam selecionados, descarta os que
        saíram e dá o lado padrão ("Lado da área usinada") aos novos.
        """
        geo = self._geometry if isinstance(self._geometry, dict) else {}
        refs = [[str(r[0]), str(r[1])] for r in self._contour_refs()
                if isinstance(r, (list, tuple)) and len(r) == 2]
        present = {tuple(r) for r in refs}
        groups: list[dict[str, Any]] = []
        used: set[tuple[str, str]] = set()
        saved = geo.get("adaptive_contours")
        for item in saved if isinstance(saved, list) else []:
            if not isinstance(item, dict):
                continue
            grefs = [[str(r[0]), str(r[1])] for r in item.get("refs") or []
                     if isinstance(r, (list, tuple)) and len(r) == 2
                     and tuple(map(str, r)) in present and tuple(map(str, r)) not in used]
            if not grefs:
                continue
            side = str(item.get("side") or "inside")
            groups.append({"refs": grefs, "side": side if side in ("inside", "outside") else "inside"})
            used.update(tuple(r) for r in grefs)
        remaining = [r for r in refs if tuple(r) not in used]
        default = self._default_boundary_side()
        for group in self._adaptive_contour_groups(remaining):
            groups.append({"refs": group, "side": default})
        return groups

    def _normalize_adaptive_contours(self) -> None:
        """Grava ``adaptive_contours`` (refs + lado) a partir da geometria atual."""
        if not isinstance(self._geometry, dict):
            return
        if not uses_boundary_list(self._kind()):
            self._geometry.pop("adaptive_contours", None)
            return
        groups = self._adaptive_side_groups()
        if groups:
            self._geometry["adaptive_contours"] = groups
        else:
            self._geometry.pop("adaptive_contours", None)

    def _adaptive_side_of_ref(self, ref: list[str]) -> tuple[int, str] | None:
        saved = self._geometry.get("adaptive_contours") if isinstance(self._geometry, dict) else None
        for gi, item in enumerate(saved if isinstance(saved, list) else []):
            if isinstance(item, dict) and [str(ref[0]), str(ref[1])] in [
                [str(r[0]), str(r[1])] for r in item.get("refs") or []
            ]:
                return gi, str(item.get("side") or "inside")
        return None

    def _on_live_contour_side_changed(self, index: int, side: str) -> None:
        if not 0 <= int(index) < len(self._live_contour_groups):
            return
        self._live_contour_groups[int(index)]["side"] = side if side in ("inside", "outside") else "inside"
        self._apply_live_preview_refs(self._adaptive_live_refs(include_current=False))
        self._update_live_buttons()

    def _expand_adaptive_selection(self, refs: list[Any]) -> list[list[str]]:
        clean = [[str(r[0]), str(r[1])] for r in refs or []
                 if isinstance(r, (list, tuple)) and len(r) == 2]
        if not clean:
            return []
        try:
            return expand_chain_refs(self._doc, clean)
        except Exception:
            return clean

    def _adaptive_contour_groups(self, refs: list[Any]) -> list[list[list[str]]]:
        clean: list[list[str]] = []
        for ref in refs or []:
            if isinstance(ref, (list, tuple)) and len(ref) == 2:
                pair = [str(ref[0]), str(ref[1])]
                if pair not in clean:
                    clean.append(pair)
        if not clean:
            return []

        groups: list[list[list[str]]] = []
        edges: list[list[str]] = []
        for ref in clean:
            if ref[1].startswith("Edge"):
                edges.append(ref)
            else:
                groups.append([ref])
        if edges:
            try:
                chains = resolve_chains(self._doc, edges, origin_z=0.0, expand=False)
            except Exception:
                chains = []
            if chains:
                for chain in chains:
                    chain_refs = [
                        [str(ref[0]), str(ref[1])]
                        for ref in chain.get("refs", [])
                        if isinstance(ref, (list, tuple)) and len(ref) == 2
                    ]
                    if chain_refs:
                        groups.append(chain_refs)
            else:
                groups.extend([[ref] for ref in edges])
        return groups

    def _adaptive_group_label(self, group: list[list[str]]) -> str:
        if not group:
            return "Geometria"
        label, _ok = self._ref_display_text(group[0])
        edge_count = sum(1 for ref in group if str(ref[1]).startswith("Edge"))
        if edge_count > 1:
            return f"{label} (+{edge_count - 1} arestas)"
        return label

    def _adaptive_live_refs(self, *, include_current: bool = True) -> list[list[str]]:
        refs: list[list[str]] = []
        for item in self._live_contour_groups:
            for ref in item["refs"]:
                if ref not in refs:
                    refs.append(list(ref))
        if include_current:
            current = self._expand_adaptive_selection(self._live_refs)
            for ref in current:
                if ref not in refs:
                    refs.append(list(ref))
        return refs

    def _apply_live_preview_refs(self, refs: list[Any]) -> None:
        """Atualiza a geometria enquanto o usuário seleciona no viewport."""
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        group = str(getattr(self, "_live_group", "primary") or "primary")
        clean = [[str(r[0]), str(r[1])] for r in (refs or [])
                 if isinstance(r, (list, tuple)) and len(r) == 2]
        if group == "stock_boundary":
            self._geometry["stock_boundary"] = {"refs": clean}
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            self._set_status(
                f"Fronteira do bruto: {len(clean)} elemento(s) selecionado(s).", "info"
            )
            return
        if group in EXTRA_GEOMETRY_GROUPS:
            auto = bool(getattr(self, "extra_auto_walls_check", None) is not None and
                        self.extra_auto_walls_check.isChecked())
            effective = list(clean)
            if group == "wall_geometry" and auto:
                seed = list(clean) or self._extra_group_refs("cut_area") or self._selection_refs()
                if seed:
                    try:
                        detected = auto_wall_refs(self._doc, seed)
                    except Exception:
                        detected = []
                    if detected:
                        effective = [[str(r[0]), str(r[1])] for r in detected]
            self._geometry[group] = {"refs": effective, "auto": bool(auto and group == "wall_geometry")}
            if group == "check" and getattr(self, "_live_selecting", False) and self._live_multi_contour:
                self._geometry[group]["groups"] = [
                    {"refs": [list(r) for r in g["refs"]], "side": str(g.get("side") or "inside")}
                    for g in self._live_contour_groups
                ]
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            label = EXTRA_GEOMETRY_GROUPS.get(group, group)
            self._set_status(f"{label}: {len(effective)} elemento(s) selecionado(s).", "info")
            return
        kind = self._kind()
        if kind == "mill_drill":
            holes: list[dict[str, Any]] = []
            try:
                holes = detect_holes(self._doc, clean)
            except Exception:
                holes = []
            same = bool(getattr(self, "same_diameter_check", None) is not None and
                        self.same_diameter_check.isChecked())
            if same and holes:
                try:
                    all_same = detect_same_diameter_holes(self._doc, float(holes[0].get("diameter", 0.0)))
                    if all_same:
                        holes = all_same
                except Exception:
                    pass
            self._geometry = {
                "holes_source": {"refs": clean},
                "holes": holes,
                "diameter_min": float(self.diameter_min_spin.value()),
                "diameter_max": float(self.diameter_max_spin.value()),
                "same_diameter": same,
            }
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            self._set_status(f"{len(holes)} furo(s) detectado(s).", "info")
            return
        if self._live_chain_mode == "open":
            expanded = clean
        else:
            try:
                expanded = [[str(r[0]), str(r[1])] for r in expand_chain_refs(self._doc, clean)]
            except Exception:
                expanded = clean
        contour_data: dict[str, Any] = {"refs": expanded}
        if self._live_chain_mode == "open":
            contour_data["chain_mode"] = "open"
        self._geometry["contour"] = contour_data
        if uses_boundary_list(kind) and self._live_group == "primary":
            if getattr(self, "_live_selecting", False) and self._live_multi_contour:
                self._geometry["adaptive_contours"] = [
                    {"refs": [list(r) for r in g["refs"]], "side": str(g.get("side") or "inside")}
                    for g in self._live_contour_groups
                ]
            self._normalize_adaptive_contours()
        if kind == "mill_face" and str(self.boundary_mode_combo.currentData()) != "selection":
            self._set_combo(self.boundary_mode_combo, "selection")
        self._refresh_geometry_list()
        self._update_geometry_info()
        self._on_changed()
        self._set_status(
            f"Seleção ao vivo: {len(expanded)} elemento(s). Conclua ou cancele na mini-barra.",
            "info",
        )

    def _poll_viewport_direction_action(self) -> None:
        """Clique na seta de sentido desenhada no viewport inverte o corte."""
        try:
            if not self.isVisible() or self._gui is None:
                return
            selection = self._gui.Selection.getSelection()
        except Exception:
            return
        for obj in selection or []:
            try:
                if bool(getattr(obj, "FcamInvertDirection", False)):
                    try:
                        self._gui.Selection.clearSelection()
                    except Exception:
                        pass
                    self._invert_contour_direction()
                    return
            except Exception:
                continue

    def _poll_live_selection(self) -> None:
        if not getattr(self, "_live_selecting", False):
            return
        refs = self._gui_selected_refs()
        if self._live_multi_contour and self._live_highlight_refs:
            highlighted = {tuple(ref) for ref in self._live_highlight_refs}
            refs = [ref for ref in refs if tuple(ref) not in highlighted]
        if self._live_multi_contour and not getattr(self, "_live_armed", False):
            # Seleção ainda não armada: cliques no 3D não entram na lista.
            self._live_refs = []
            return
        if refs != self._live_refs:
            self._live_refs = [list(r) for r in refs]
            if self._live_multi_contour and refs:
                # Armado pelo "+ Adicionar": o clique vira o próximo item da lista.
                self._add_live_contour()
                return
            preview_refs = self._adaptive_live_refs() if self._live_multi_contour else refs
            self._apply_live_preview_refs(preview_refs)
            self._refresh_selection_mini_bar()

    def _highlight_live_contour(self, index: int) -> None:
        if not self._live_selecting or not self._live_multi_contour:
            return
        if not 0 <= int(index) < len(self._live_contour_groups):
            return
        refs = [list(ref) for ref in self._live_contour_groups[int(index)]["refs"]]
        self._live_highlight_refs = refs
        self._live_refs = []
        try:
            self._gui.Selection.clearSelection()
            for obj_name, sub in refs:
                obj = self._doc.getObject(str(obj_name))
                if obj is not None:
                    self._gui.Selection.addSelection(obj, str(sub))
        except Exception as exc:
            self._live_highlight_refs = []
            self._set_status(f"Não foi possível destacar a geometria selecionada: {exc}", "warn")
            return
        self._apply_live_preview_refs(self._adaptive_live_refs(include_current=False))

    def _live_missing_side(self) -> int | None:
        """Índice do contorno que ainda não tem Dentro/Fora escolhido."""
        if not self._live_group_has_sides():
            return None
        for i, item in enumerate(self._live_contour_groups):
            if item.get("side") not in ("inside", "outside"):
                return i
        return None

    def _arm_live_contour(self) -> None:
        """Botão "+ Adicionar": o próximo clique no 3D entra na lista."""
        if not self._live_selecting or not self._live_multi_contour:
            return
        missing = self._live_missing_side()
        if missing is not None:
            self._set_status(f"Escolha Dentro ou Fora do contorno {missing + 1} antes de adicionar outro.", "warn")
            return
        self._live_highlight_refs = []
        try:
            self._gui.Selection.clearSelection()
        except Exception:
            pass
        self._live_refs = []
        self._live_armed = True
        noun = "a geometria" if self._live_group == "check" else "o contorno"
        self._set_status(f"Clique no 3D para escolher {noun} (face, contorno de sketch ou linhas do Draft).", "info")
        self._update_live_buttons()

    def _update_live_buttons(self) -> None:
        mini = getattr(self, "_selection_mini", None)
        if mini is None or not self._live_multi_contour:
            return
        item_label = "geometria" if self._live_group == "check" else "contorno"
        missing = self._live_missing_side()
        count = len(self._live_contour_groups)
        if getattr(self, "_live_armed", False):
            mini.set_add_state(False, f"Clique no 3D para escolher o {item_label}…" if item_label == "contorno"
                               else "Clique no 3D para escolher a geometria…")
        elif missing is not None:
            mini.set_add_state(False, f"+ Adicionar {item_label}",
                               f"Escolha Dentro ou Fora do contorno {missing + 1} primeiro.")
        else:
            mini.set_add_state(True, f"+ Adicionar {item_label}",
                               f"Ativa a seleção: o próximo clique no 3D entra na lista.")
        mini.set_state(count, count_text=f"{count} {item_label}(s)",
                       can_accept=bool(count) and missing is None and not getattr(self, "_live_armed", False))

    def _add_live_contour(self) -> None:
        if not self._live_selecting or not self._live_multi_contour:
            return
        pending = self._adaptive_contour_groups(self._expand_adaptive_selection(self._live_refs))
        if not pending:
            self._set_status("Selecione uma face, sketch ou contorno antes de adicionar.", "warn")
            return
        known = {
            tuple(ref)
            for item in self._live_contour_groups
            for ref in item["refs"]
        }
        added = 0
        for group in pending:
            if any(tuple(ref) in known for ref in group):
                continue
            entry: dict[str, Any] = {"refs": group}
            if self._live_group_has_sides():
                entry["side"] = None  # escolhido na linha antes do próximo
            self._live_contour_groups.append(entry)
            known.update(tuple(ref) for ref in group)
            added += 1
        self._live_highlight_refs = []
        try:
            self._gui.Selection.clearSelection()
        except Exception:
            pass
        self._live_refs = []
        if added:
            self._live_armed = False
        self._apply_live_preview_refs(self._adaptive_live_refs(include_current=False))
        self._refresh_selection_mini_bar()
        if added and self._live_group_has_sides():
            self._set_status(f"Contorno {len(self._live_contour_groups)} adicionado: escolha Dentro ou Fora na linha.", "info")
        elif added:
            noun = "geometria(s)" if self._live_group == "check" else "contorno(s)"
            self._set_status(f"{added} {noun} adicionado(s). Use + Adicionar para outro ou conclua.", "info")
        else:
            noun = "geometria" if self._live_group == "check" else "contorno"
            self._set_status(f"Essa {noun} já está na lista.", "warn")

    def _remove_live_contour(self) -> None:
        mini = self._selection_mini
        if not self._live_selecting or not self._live_multi_contour or mini is None:
            return
        item = mini.contours_list.currentItem()
        index = item.data(QtCore.Qt.UserRole) if item is not None else None
        if not isinstance(index, int) or not 0 <= index < len(self._live_contour_groups):
            return
        self._live_contour_groups.pop(index)
        self._live_highlight_refs = []
        try:
            self._gui.Selection.clearSelection()
        except Exception:
            pass
        mini.contours_list.clearSelection()
        self._apply_live_preview_refs(self._adaptive_live_refs())
        self._refresh_selection_mini_bar()
        noun = "geometria" if self._live_group == "check" else "contorno"
        self._set_status(f"{noun.title()} removido da lista.", "info")

    def _start_live_selection(self) -> None:
        if self._gui is None or not hasattr(self._gui, "getMainWindow"):
            self._set_status("A seleção no viewport só está disponível na interface gráfica do FreeCAD.", "warn")
            return
        if getattr(self, "_live_selecting", False):
            self._finish_live_selection(apply=True)
            return
        self._live_backup_geometry = copy.deepcopy(self._geometry if isinstance(self._geometry, dict) else {})
        self._live_target = str(getattr(self, "_select_target", "contour") or "contour")
        if self._live_target in EXTRA_GEOMETRY_GROUPS:
            self._live_group = self._live_target
        elif self._live_target == "stock_boundary":
            self._live_group = "stock_boundary"
        else:
            self._live_group = "primary"
        opts = self._selection_options_snapshot()
        self._live_chain_mode = str(opts.get("selection_mode") or "") or None
        if self._live_group == "stock_boundary":
            existing = self._stock_boundary_refs()
        elif self._live_group in EXTRA_GEOMETRY_GROUPS:
            existing = self._extra_group_refs(self._live_group)
        else:
            existing = self._selection_refs() if self._kind() != "mill_drill" else self._selection_refs()
        self._live_multi_contour = (
            self._kind().startswith("mill_")
            and self._kind() not in ("mill_contour_2d", "mill_drill")
            and self._live_group in ("primary", "check")
        )
        self._live_highlight_refs = []
        if self._live_multi_contour:
            if self._live_group_has_sides():
                source = self._check_side_groups() if self._live_group == "check" else self._adaptive_side_groups()
                self._live_contour_groups = [
                    {"refs": [list(r) for r in g["refs"]], "side": g["side"]}
                    for g in source
                ]
            else:
                self._live_contour_groups = [
                    {"refs": group}
                    for group in self._adaptive_contour_groups(existing)
                ]
            self._live_refs = []
            try:
                self._gui.Selection.clearSelection()
            except Exception:
                pass
        else:
            self._live_contour_groups = []
            self._preload_gui_selection(existing)
            self._live_refs = [list(r) for r in existing]
        self._live_backup_geometry = copy.deepcopy(self._live_backup_geometry)
        # Fluxo passo a passo: com lista, nada fica ativo até "+ Adicionar".
        self._live_armed = not self._live_multi_contour
        self._live_selecting = True
        self._live_orig_modality = self.windowModality()
        try:
            self._live_orig_geometry = self.geometry()
        except Exception:
            self._live_orig_geometry = None
        try:
            self.setWindowModality(QtCore.Qt.NonModal)
        except Exception:
            pass
        if not self._live_multi_contour:
            self._dock_dialog_for_selection()
        title, hint = self._selection_bar_texts()
        try:
            if self._selection_mini is not None:
                self._selection_mini.deleteLater()
        except Exception:
            pass
        self._selection_mini = SelectionMiniBar(
            self._gui.getMainWindow() if hasattr(self._gui, "getMainWindow") else None,
            title, hint,
            on_accept=lambda: self._finish_live_selection(apply=True),
            on_cancel=lambda: self._finish_live_selection(apply=False),
            on_add_item=self._arm_live_contour if self._live_multi_contour else None,
            on_remove_item=self._remove_live_contour if self._live_multi_contour else None,
            on_item_selected=self._highlight_live_contour if self._live_multi_contour else None,
            item_label="geometria" if self._live_group == "check" else "contorno",
            auto_add=False,
        )
        self._refresh_selection_mini_bar()
        try:
            mw = self._gui.getMainWindow()
            if mw is not None:
                mr = mw.geometry()
                self._selection_mini.move(mr.x() + 18, mr.y() + 60)
        except Exception:
            pass
        self._selection_mini.show()
        self._selection_mini.raise_()
        if self._live_multi_contour:
            self.hide()
        self._live_timer.start()
        self._poll_live_selection()
        self._refresh_selection_mini_bar()

    def _finish_live_selection(self, apply: bool = True) -> None:
        if not self._live_selecting:
            return
        self._live_timer.stop()
        self._live_selecting = False
        multi_contour = self._live_multi_contour
        self._live_contour_groups_done = None
        if multi_contour:
            refs = self._adaptive_live_refs()
            if self._live_group_has_sides():
                done = [
                    {"refs": [list(r) for r in g["refs"]], "side": str(g.get("side") or "inside")}
                    for g in self._live_contour_groups
                ]
                # Seleção pendente (não guardada com +) entra com o lado padrão.
                pending = self._adaptive_contour_groups(self._expand_adaptive_selection(self._live_refs))
                known = {tuple(r) for g in done for r in g["refs"]}
                for grp in pending:
                    if not any(tuple(r) in known for r in grp):
                        done.append({"refs": grp, "side": self._default_boundary_side()})
                self._live_contour_groups_done = done
        else:
            refs = [list(r) for r in self._live_refs]
        group = str(getattr(self, "_live_group", "primary") or "primary")
        chain = getattr(self, "_live_chain_mode", None)
        mini = getattr(self, "_selection_mini", None)
        if self._live_highlight_refs:
            try:
                self._gui.Selection.clearSelection()
            except Exception:
                pass
        self._live_highlight_refs = []
        self._selection_mini = None
        if mini is not None:
            try:
                mini.hide()
                mini.deleteLater()
            except Exception:
                pass
        try:
            self.setWindowModality(getattr(self, "_live_orig_modality", QtCore.Qt.NonModal))
        except Exception:
            pass
        if getattr(self, "_live_orig_geometry", None) is not None:
            try:
                self.setGeometry(self._live_orig_geometry)
            except Exception:
                pass
        if apply and refs:
            if group in EXTRA_GEOMETRY_GROUPS:
                self._select_target = group
            elif group == "stock_boundary":
                self._select_target = "stock_boundary"
            else:
                self._select_target = "contour"
            self._apply_selected_contour_refs(
                refs, live=False,
                group=(group if group in EXTRA_GEOMETRY_GROUPS or group == "stock_boundary" else "primary"),
                chain_mode=chain,
            )
            if group == "check" and isinstance(self._geometry, dict) and isinstance(self._geometry.get("check"), dict):
                live_groups = getattr(self, "_live_contour_groups_done", None)
                if live_groups is not None:
                    self._geometry["check"]["groups"] = live_groups
                self._refresh_geometry_list()
            if group == "primary" and uses_boundary_list(self._kind()) and isinstance(self._geometry, dict):
                live_groups = getattr(self, "_live_contour_groups_done", None)
                if live_groups is not None:
                    self._geometry["adaptive_contours"] = live_groups
                self._normalize_adaptive_contours()
                self._refresh_geometry_list()
        elif not apply:
            self._geometry = copy.deepcopy(self._live_backup_geometry or self._geometry)
            self._refresh_geometry_list()
            self._update_geometry_info()
            self._on_changed()
            self._set_status("Seleção cancelada; geometria anterior mantida.", "info")
        else:
            self._set_status("Nenhum elemento selecionado; geometria anterior mantida.", "warn")
            self._on_changed()
        try:
            self._select_target = "contour"
        except Exception:
            pass
        self._live_multi_contour = False
        self._live_contour_groups = []
        if multi_contour:
            self.show()
            self.raise_()
            self.activateWindow()
            if apply:
                self._on_changed()
        try:
            self.select_contour_btn.setText(
                "Selecionar faces / furos…" if self._kind() == "mill_drill" else "Selecionar…"
            )
        except Exception:
            pass
        self.raise_()
        self.activateWindow()

    def _populate_extra_groups(self) -> None:
        if not hasattr(self, "extra_group_combo"):
            return
        kind = self._kind()
        groups = machining_groups_for_kind(kind)
        cur = str(self.extra_group_combo.currentData() or "")
        self.extra_group_combo.blockSignals(True)
        self.extra_group_combo.clear()
        self.extra_group_combo.addItem("Geometria principal (contorno / face)", "primary")
        for key in groups:
            self.extra_group_combo.addItem(EXTRA_GEOMETRY_GROUPS[key], key)
        desired = cur
        if desired and self.extra_group_combo.findData(desired) < 0:
            desired = ""
        if not desired:
            desired = "primary"
        if kind == "mill_face" and cur in ("", "primary") and self.extra_group_combo.findData("cut_area") >= 0:
            desired = "cut_area"
        idx = self.extra_group_combo.findData(desired)
        self.extra_group_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.extra_group_combo.blockSignals(False)
        if kind == "mill_face" and self.extra_group_combo.findData("cut_area") >= 0:
            # Facear: só "onde usinar" (área de corte) e "onde evitar", como a Cavidade.
            self.extra_group_combo.blockSignals(True)
            self.extra_group_combo.setCurrentIndex(self.extra_group_combo.findData("cut_area"))
            self.extra_group_combo.blockSignals(False)
            self.extra_group_combo.setVisible(False)
            if hasattr(self, "extra_select_btn"):
                self.extra_select_btn.setText("Selecionar área a facear…")
                self.extra_select_btn.setToolTip(
                    "Opcional: faces ou sketch que limitam onde facear. Sem seleção, faceia todo o bruto.")
            if hasattr(self, "extra_clear_btn"):
                self.extra_clear_btn.setToolTip("Remover a área selecionada (volta a facear todo o bruto).")
        elif uses_boundary_list(kind):
            idx = self.extra_group_combo.findData("primary")
            if idx >= 0:
                self.extra_group_combo.blockSignals(True)
                self.extra_group_combo.setCurrentIndex(idx)
                self.extra_group_combo.blockSignals(False)
            self.extra_group_combo.setVisible(False)
            if hasattr(self, "extra_select_btn"):
                self.extra_select_btn.setText("Selecionar geometria…")
                self.extra_select_btn.setToolTip(
                    "Seleciona no modelo a face do fundo/cavidade, contorno fechado ou sketch."
                )
            if hasattr(self, "extra_clear_btn"):
                self.extra_clear_btn.setToolTip("Remover a geometria selecionada.")
        else:
            self.extra_group_combo.setVisible(bool(groups))
            if hasattr(self, "extra_select_btn"):
                self.extra_select_btn.setText("Selecionar…")
                self.extra_select_btn.setToolTip("Seleciona no modelo a geometria do tipo escolhido acima (usinar).")
            if hasattr(self, "extra_clear_btn"):
                self.extra_clear_btn.setToolTip("Remover a geometria do tipo escolhido acima.")
        key = "primary" if uses_boundary_list(kind) else str(self.extra_group_combo.currentData() or "primary")
        simple = uses_boundary_list(kind) or kind == "mill_face"
        if hasattr(self, "extra_auto_walls_check"):
            self.extra_auto_walls_check.setVisible(key == "wall_geometry" and not uses_boundary_list(kind))
        if hasattr(self, "avoid_geometry_widget"):
            self.avoid_geometry_widget.setVisible("check" in extra_groups_for_kind(kind))
        if hasattr(self, "avoid_title_label"):
            self.avoid_title_label.setText(
                "GEOMETRIAS A EVITAR" if simple else "GEOMETRIAS A EVITAR (Check / Avoid)"
            )
        self._fill_machining_geometry_list()
        self._fill_avoid_geometry_list()

    def _on_extra_group_changed(self, *_args: Any) -> None:
        key = str(self.extra_group_combo.currentData() or "primary")
        if hasattr(self, "extra_auto_walls_check"):
            self.extra_auto_walls_check.setVisible(key == "wall_geometry")
        self._fill_machining_geometry_list()
        self._fill_avoid_geometry_list()

    def _extra_group_refs(self, group: str) -> list[list[str]]:
        if not isinstance(self._geometry, dict):
            return []
        block = self._geometry.get(group)
        refs = block.get("refs") if isinstance(block, dict) else block
        out: list[list[str]] = []
        for ref in refs or []:
            if isinstance(ref, (list, tuple)) and len(ref) == 2:
                out.append([str(ref[0]), str(ref[1])])
        return out

    def _selected_item_in(self, list_widget: Any) -> tuple[str, int, list[str]] | None:
        if list_widget is None:
            return None
        item = list_widget.currentItem()
        if item is None:
            return None
        data = item.data(QtCore.Qt.UserRole)
        if not (isinstance(data, (list, tuple)) and len(data) == 3):
            return None
        try:
            return str(data[0]), int(data[1]), [str(data[2][0]), str(data[2][1])]
        except Exception:
            return None

    def _selected_extra_item(self) -> tuple[str, int, list[str]] | None:
        return self._selected_item_in(getattr(self, "extra_geometry_list", None))

    def _on_geometry_item_selection_changed(self) -> None:
        has_item = self._selected_item_in(getattr(self, "extra_geometry_list", None)) is not None
        for attr in ("extra_remove_item_btn", "extra_replace_item_btn"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setEnabled(bool(has_item))

    def _on_extra_item_selection_changed(self) -> None:
        self._on_geometry_item_selection_changed()

    def _on_avoid_item_selection_changed(self) -> None:
        has_item = self._selected_item_in(getattr(self, "avoid_geometry_list", None)) is not None
        for attr in ("avoid_remove_item_btn", "avoid_replace_item_btn"):
            btn = getattr(self, attr, None)
            if btn is not None:
                btn.setEnabled(bool(has_item))

    def _write_extra_group_refs(self, key: str, refs: list[list[str]]) -> None:
        if not isinstance(self._geometry, dict):
            self._geometry = {}
        old = self._geometry.get(key)
        auto = bool(old.get("auto")) if isinstance(old, dict) else False
        if refs or (key == "wall_geometry" and auto):
            self._geometry[key] = {"refs": [list(r) for r in refs], "auto": bool(auto and key == "wall_geometry")}
        else:
            self._geometry.pop(key, None)

    def _remove_geometry_item_in(self, list_widget: Any) -> None:
        info = self._selected_item_in(list_widget)
        if info is None:
            return
        group, idx, _ref = info
        if group == "primary":
            refs = self._contour_refs()
            if 0 <= idx < len(refs):
                refs.pop(idx)
            contour_cfg = self._geometry.get("contour") if isinstance(self._geometry, dict) else None
            chain_mode = str(contour_cfg.get("chain_mode", "") or "") if isinstance(contour_cfg, dict) else ""
            self._set_contour_refs(refs, chain_mode=("open" if chain_mode == "open" else None))
            remaining = len(refs)
            label = "Geometria principal"
        else:
            refs = self._extra_group_refs(group)
            if 0 <= idx < len(refs):
                refs.pop(idx)
            self._write_extra_group_refs(group, refs)
            remaining = len(refs)
            label = EXTRA_GEOMETRY_GROUPS.get(group, group)
        self._extra_replace_index = None
        self._extra_replace_group = None
        self._refresh_geometry_list()
        self._on_changed()
        self._set_status(f"{label}: item removido; {remaining} restante(s).", "info")

    def _replace_geometry_item_in(self, list_widget: Any) -> None:
        info = self._selected_item_in(list_widget)
        if info is None:
            return
        group, idx, _ref = info
        if group == "primary":
            self._select_target = "contour"
        else:
            self._select_target = group
        self._extra_replace_index = idx
        self._extra_replace_group = group
        try:
            combo_group = "primary" if group == "primary" else group
            j = self.extra_group_combo.findData(combo_group)
            if j >= 0:
                self.extra_group_combo.blockSignals(True)
                self.extra_group_combo.setCurrentIndex(j)
                self.extra_group_combo.blockSignals(False)
        except Exception:
            pass
        self._on_select_contour()

    def _on_remove_machining_item(self) -> None:
        self._remove_geometry_item_in(getattr(self, "extra_geometry_list", None))

    def _on_replace_machining_item(self) -> None:
        self._replace_geometry_item_in(getattr(self, "extra_geometry_list", None))

    def _on_remove_avoid_item(self) -> None:
        self._remove_geometry_item_in(getattr(self, "avoid_geometry_list", None))

    def _on_replace_avoid_item(self) -> None:
        self._replace_geometry_item_in(getattr(self, "avoid_geometry_list", None))

    def _on_remove_extra_item(self) -> None:
        self._on_remove_machining_item()

    def _on_replace_extra_item(self) -> None:
        self._on_replace_machining_item()

    def _current_machining_group(self) -> str:
        if uses_boundary_list(self._kind()):
            return "primary"
        if not hasattr(self, "extra_group_combo"):
            return "primary"
        return str(self.extra_group_combo.currentData() or "primary")

    def _on_machining_select_clicked(self) -> None:
        group = self._current_machining_group()
        self._select_target = "contour" if group == "primary" else group
        self._extra_replace_index = None
        self._extra_replace_group = None
        self._on_select_contour()

    def _on_avoid_select_clicked(self) -> None:
        self._select_target = "check"
        self._extra_replace_index = None
        self._extra_replace_group = None
        self._on_select_contour()

    def _clear_machining_group(self) -> None:
        group = self._current_machining_group()
        if group == "primary":
            self._on_clear_contour()
            return
        self._extra_replace_index = None
        self._extra_replace_group = None
        if isinstance(self._geometry, dict):
            self._geometry.pop(group, None)
        self._refresh_geometry_list()
        self._on_changed()
        self._set_status(f"{EXTRA_GEOMETRY_GROUPS.get(group, group)}: grupo limpo.", "info")

    def _on_machining_clear_clicked(self) -> None:
        self._clear_machining_group()

    def _on_avoid_clear_clicked(self) -> None:
        self._extra_replace_index = None
        self._extra_replace_group = None
        if isinstance(self._geometry, dict):
            self._geometry.pop("check", None)
        self._refresh_geometry_list()
        self._on_changed()
        self._set_status("Geometrias a evitar: grupo limpo.", "info")

    def _on_select_extra_group(self) -> None:
        self._on_machining_select_clicked()

    def _on_extra_clear(self) -> None:
        self._clear_machining_group()

    def _geometry_group_refs_map(self) -> dict[str, list[list[str]]]:
        out = {"primary": self._selection_refs()}
        for key in EXTRA_GEOMETRY_GROUPS:
            out[key] = self._extra_group_refs(key)
        if isinstance(self._geometry, dict) and self._geometry.get("stock_boundary"):
            out["stock_boundary"] = self._stock_boundary_refs()
        return out

    def _on_select_contour(self) -> None:
        if self._gui is None or not hasattr(self._gui, "getMainWindow"):
            self._set_status("A seleção no viewport só está disponível na interface gráfica do FreeCAD.", "warn")
            return
        self._start_live_selection()

    # ================================================ progresso de geração
    def _begin_busy(self, message: str = "Calculando trajetória…") -> None:
        """Mostra barra de progresso se a geração demorar; mantém a janela respondendo."""
        try:
            self._end_busy()
        except Exception:
            pass
        dlg = QtWidgets.QProgressDialog(message, "Cancelar", 0, 100, self)
        dlg.setWindowTitle("FCam — Gerando trajetória")
        _uimsg.style_light(dlg)
        dlg.setWindowModality(QtCore.Qt.ApplicationModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        dlg.hide()
        self._generation_cancelled = False
        try:
            dlg.canceled.connect(self._on_generation_cancel)
        except Exception:
            pass
        self._progress_dialog = dlg
        self._progress_t0 = time.monotonic()
        try:
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        except Exception:
            pass

        def maybe_show() -> None:
            cur = self._progress_dialog
            if cur is None:
                return
            if not cur.isVisible():
                if time.monotonic() - self._progress_t0 >= 0.10:
                    try:
                        cur.show()
                        cur.raise_()
                    except Exception:
                        pass
                else:
                    QtCore.QTimer.singleShot(80, maybe_show)

        QtCore.QTimer.singleShot(80, maybe_show)

    def _on_generation_cancel(self) -> None:
        self._generation_cancelled = True

    def _on_generation_progress(self, percent: int, message: str = "") -> None:
        from .toolpath import GenerationCancelled
        if self._generation_cancelled:
            raise GenerationCancelled("Geração cancelada pelo usuário.")
        dlg = self._progress_dialog
        if dlg is None:
            return
        try:
            dlg.setValue(max(0, min(100, int(percent))))
            if message:
                dlg.setLabelText(message)
            if not dlg.isVisible() and time.monotonic() - self._progress_t0 >= 0.08:
                dlg.show()
                dlg.raise_()
        except Exception:
            pass
        now = time.monotonic()
        if now - getattr(self, "_progress_pump_t", 0.0) < 0.05:
            return
        self._progress_pump_t = now
        try:
            if dlg.isVisible():
                # Com o diálogo visível (modal), processa cliques para o botão
                # Cancelar funcionar; o diálogo bloqueia o painel por baixo.
                QtWidgets.QApplication.processEvents()
            else:
                QtWidgets.QApplication.processEvents(QtCore.QEventLoop.ExcludeUserInputEvents)
        except Exception:
            pass
        if self._generation_cancelled:
            raise GenerationCancelled("Geração cancelada pelo usuário.")

    def _end_busy(self) -> None:
        dlg = self._progress_dialog
        self._progress_dialog = None
        if dlg is not None:
            try:
                dlg.close()
                dlg.deleteLater()
            except Exception:
                pass
            try:
                QtWidgets.QApplication.restoreOverrideCursor()
            except Exception:
                pass

    # ============================================================ salvar
    def _on_accept(self) -> None:
        if getattr(self, "_live_selecting", False):
            self._finish_live_selection(apply=True)
        params = self._collect_params()
        tool_data = self._get_tool_data()
        ctx = self._stock_context()
        errors = op.validate_parameters(params, tool_data, ctx, setup=self._get_setup())
        name = self.name_edit.text().strip()
        if not name:
            errors.insert(0, "Informe um nome para a operação.")
        kind = str(self.kind_combo.currentData())
        if kind in ("mill_contour_2d", "mill_chamfer_2d", "mill_slot") and not self._contour_refs():
            errors.insert(0, "Selecione o contorno no modelo (aba Geometria) antes de salvar.")
        if kind == "mill_face" and str(self.boundary_mode_combo.currentData()) == "selection" and not self._contour_refs():
            errors.insert(0, "Com Fronteira = Seleção, selecione faces, arestas ou sketch da fronteira (aba Geometria).")
        if kind == "mill_pocket_2d" and not (self._contour_refs() or self._extra_group_refs("cut_area")):
            errors.insert(0, "Selecione a face do fundo ou o contorno da cavidade (ou Cut Area) antes de salvar.")
        selected_setup = self._get_setup()
        if selected_setup is not None and not camdoc.setup_compatible(selected_setup, self._family):
            label = {"milling": "fresamento", "turning": "torneamento", "wire": "fio"}.get(self._family, self._family)
            errors.insert(0, f"O setup selecionado não é compatível com {label}. Escolha ou crie um setup compatível.")
        if kind in ("mill_bore", "mill_circle", "mill_thread", "mill_trace", "mill_engrave") and not self._contour_refs():
            errors.insert(0, "Selecione a geometria da operação (aba Geometria) antes de salvar.")
        if uses_boundary_list(kind) and not (self._contour_refs() or self._extra_group_refs("cut_area")):
            errors.insert(0, "Selecione a geometria da operação (contorno ou Cut Area) antes de salvar.")
        if kind == "mill_drill":
            self._geometry["same_diameter"] = bool(self.same_diameter_check.isChecked())
            if not self._selection_refs():
                errors.insert(0, "Selecione faces com furos ou arestas circulares (aba Geometria) antes de salvar.")
            elif not self._filtered_holes()[0]:
                all_holes = self._filtered_holes()[3]
                if all_holes:
                    errors.insert(0, "Nenhum furo na faixa de diâmetro selecionada. Ajuste o filtro de diâmetro.")
                else:
                    errors.insert(0, "Nenhum furo foi detectado na seleção. Escolha uma face com furos internos ou arestas circulares.")
            else:
                self._geometry["diameter_min"] = float(self.diameter_min_spin.value())
                self._geometry["diameter_max"] = float(self.diameter_max_spin.value())
        if errors:
            self._set_status("Corrija os erros antes de salvar.", "error")
            _uimsg.warning(
                self, "Não foi possível salvar a operação",
                "Corrija os pontos abaixo:\n\n" + "\n".join(f"• {msg}" for msg in errors),
            )
            return
        tool_obj = self._get_tool()
        setup_obj = self._get_setup()
        self._stop_live_preview()
        self._clear_live_preview_objects()
        gen_result: dict[str, Any] | None = None
        try:
            if setup_obj is None:
                setup_obj = camdoc.add_setup(
                    self._doc, self._job,
                    operation_type=FAMILY_OPERATION_TYPE.get(self._family, "Milling"),
                    apply_user_defaults=True,
                )
                self._job.ActiveSetup = setup_obj
            if self._op is None:
                operation = camdoc.add_operation(
                    self._doc, kind, job=self._job, setup=setup_obj, tool=tool_obj,
                    label=name, parameters=params,
                )
                self.created_operation = operation
            else:
                operation = self._op
                old_setup = getattr(operation, "Setup", None)
                operation.Setup = setup_obj
                if old_setup is not setup_obj:
                    camdoc.refresh_setup_tree(old_setup, setup_obj)
                operation.Tool = tool_obj
                operation.Proxy.set_parameters(operation, params)
                if name != operation.Label:
                    operation.Label = camdoc._unique_plain_label(self._doc, name)
            operation.Proxy.set_geometry(operation, self._geometry)
            if tool_obj is not None:
                try:
                    self._job.LastTool = str(getattr(tool_obj, "Name", "") or "")
                except Exception:
                    pass
            if kind in SUPPORTED_KINDS:
                from . import toolpath as _tpmod
                self._begin_busy("Calculando trajetória…")
                try:
                    _tpmod.set_progress_callback(self._on_generation_progress)
                    _tpmod.report_progress(5, "Calculando trajetória…")
                    gen_result = generate_operation(operation)
                finally:
                    try:
                        _tpmod.set_progress_callback(None)
                    except Exception:
                        pass
                    self._end_busy()
                if gen_result.get("ok"):
                    viewport_preview.show_toolpath(
                        operation, gen_result.get("moves", []), origin=gen_result.get("origin"),
                        boundaries=gen_result.get("boundaries"),
                        boundary_z=gen_result.get("boundary_z"),
                    )
                else:
                    viewport_preview.clear_toolpath(operation)
            else:
                operation.ToolpathJson = "[]"
                operation.Status = "Rascunho"
                operation.StatusMessage = "Geração desta família de operação ainda não implementada."
            self._doc.recompute()
        except Exception as exc:
            _uimsg.warning(self, "Não foi possível salvar a operação", str(exc))
            return
        if gen_result is not None and isinstance(gen_result, dict) and gen_result.get("cancelled"):
            self._set_status("Geração cancelada; operação salva sem trajetória (rascunho).", "info")
        elif gen_result is not None and not gen_result.get("ok"):
            _uimsg.warning(
                self, "Operação salva, mas a trajetória não foi gerada",
                str(gen_result.get("error", "Falha ao gerar a trajetória."))
                + "\n\nA operação ficou com estado Erro na árvore; edite-a para corrigir.",
            )
        self.accept()

    def reject(self) -> None:
        if getattr(self, "_live_selecting", False):
            self._finish_live_selection(apply=False)
        super().reject()

    # ------------------------------------------------------------ ilustração
    def done(self, result: int) -> None:
        self._unhook_illustration()
        super().done(result)

    def _unhook_illustration(self) -> None:
        if getattr(self, "_focus_hooked", False):
            self._focus_hooked = False
            try:
                QtWidgets.QApplication.instance().focusChanged.disconnect(self._on_focus_illustration)
            except Exception:
                pass

    def _widget_attr(self, widget: Any) -> str:
        """Nome do atributo do editor que contém o widget (sobe pelos pais: spin → line edit)."""
        if not self._focus_attr_cache:
            for name, val in vars(self).items():
                if isinstance(val, QtWidgets.QWidget):
                    self._focus_attr_cache[id(val)] = name
            for key, widgets in (getattr(self, "_height_widgets", {}) or {}).items():
                for part, w in widgets.items():
                    if isinstance(w, QtWidgets.QWidget):
                        self._focus_attr_cache[id(w)] = f"height_{key}_{part}"
        w = widget
        for _ in range(4):
            if w is None:
                break
            name = self._focus_attr_cache.get(id(w))
            if name:
                return name
            w = w.parentWidget()
        return ""

    def _on_focus_illustration(self, _old: Any, new: Any) -> None:
        try:
            if new is None or not self.isAncestorOf(new):
                return
            attr = self._widget_attr(new)
            if not attr:
                return
            if self.tabs.currentIndex() == 0 or attr.startswith(("tool_", "apply_tool")):
                self.side_stack.setCurrentWidget(self.preview)
                return
            from .param_illustration import topic_for_attr
            self.illustration.set_context(self._kind(), topic=topic_for_attr(attr, self._kind()))
            self.side_stack.setCurrentWidget(self.illustration)
        except RuntimeError:  # diálogo já destruído
            self._unhook_illustration()
        except Exception:
            pass

    def _on_tab_changed_illustration(self, index: int) -> None:
        try:
            from .theme import install_tooltip_filter
            install_tooltip_filter(self)   # campos criados depois também com dica clara
        except Exception:
            pass
        try:
            from .param_illustration import default_topic
            if index == 0:
                self.side_stack.setCurrentWidget(self.preview)
                return
            title = self.tabs.tabText(index)
            kind = self._kind()
            topic = {"Alturas": "heights", "Ligações": "ramp"}.get(title) or default_topic(kind)
            self.illustration.set_context(kind, topic=topic)
            self.side_stack.setCurrentWidget(self.illustration)
        except Exception:
            pass

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802
        try:
            if event.key() == QtCore.Qt.Key_Escape and getattr(self, "_live_selecting", False):
                self._finish_live_selection(apply=True)
                return
        except Exception:
            pass
        super().keyPressEvent(event)


def _operation_dialog_with_loading(doc: Any, job: Any, operation: Any | None = None, *,
                                   parent: Any | None = None, freecad_gui: Any | None = None,
                                   initial_kind: str | None = None,
                                   family: str | None = None) -> OperationDialog:
    """Cria a janela da operação exibindo o cursor de espera (sem diálogo extra)."""
    app = QtWidgets.QApplication.instance()
    main_window = None
    old_cursor = None
    cursor_set = False
    if app is not None:
        busy = QtGui.QCursor(QtCore.Qt.WaitCursor)
        QtWidgets.QApplication.setOverrideCursor(busy)
        cursor_set = True
        try:
            if freecad_gui is not None and hasattr(freecad_gui, "getMainWindow"):
                main_window = freecad_gui.getMainWindow()
        except Exception:
            main_window = None
        if main_window is not None:
            try:
                old_cursor = main_window.cursor()
                main_window.setCursor(busy)
            except Exception:
                old_cursor = None
        # Deixa o event loop pintar o cursor (e o SO atualizar o ponteiro)
        # antes do trabalho pesado de construção da janela.
        try:
            loop = QtCore.QEventLoop()
            QtCore.QTimer.singleShot(80, loop.quit)
            loop.exec_()
        except Exception:
            pass
    try:
        return OperationDialog(
            doc, job, operation, parent=parent, freecad_gui=freecad_gui,
            initial_kind=initial_kind, family=family,
        )
    finally:
        if main_window is not None:
            try:
                if old_cursor is not None:
                    main_window.setCursor(old_cursor)
                else:
                    main_window.unsetCursor()
            except Exception:
                pass
        if cursor_set:
            try:
                current = QtWidgets.QApplication.overrideCursor()
                # Remove somente o nosso cursor de espera (não mexe em cursores
                # que o FreeCAD possa ter empilhado nesse meio-tempo).
                if current is not None and current.shape() == QtCore.Qt.WaitCursor:
                    QtWidgets.QApplication.restoreOverrideCursor()
            except Exception:
                pass


def new_operation_dialog(doc: Any, job: Any, *, parent: Any | None = None,
                         freecad_gui: Any | None = None,
                         initial_kind: str | None = None,
                         family: str | None = None) -> OperationDialog:
    return _operation_dialog_with_loading(
        doc, job, parent=parent, freecad_gui=freecad_gui,
        initial_kind=initial_kind, family=family,
    )


def edit_operation(operation: Any) -> bool:
    """Abre o painel para uma operação existente (usado no duplo clique)."""
    import FreeCADGui as Gui  # type: ignore

    doc = operation.Document
    job = next((o for o in getattr(operation, "InList", []) if hasattr(o, "ActiveSetup")), None) or camdoc.ensure_job(doc)
    dialog = _operation_dialog_with_loading(doc, job, operation, parent=None, freecad_gui=Gui)
    dialog.exec_()
    return True
