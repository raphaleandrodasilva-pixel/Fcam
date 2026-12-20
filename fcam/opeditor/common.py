"""Base compartilhada do painel de operação: imports, constantes e widgets auxiliares."""

from __future__ import annotations

import copy
import math
import time
from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from .. import document as camdoc
from .. import operation_params as op
from .. import operations
from .. import user_defaults
from .. import viewport as viewport_preview
from ..face_picker import pick_face_nonmodal, pick_point_nonmodal
from ..icons import icon_path
from ..library import shared_catalog
from ..models import COOLANTS, MATERIALS, tool_category, tool_type_label
from ..preview import ToolPreview
from ..tool_manager import ToolManagerDialog, app_style, apply_dark_palette, style_all_combos
from ..theme import style_combo
from .. import ui_messages as _uimsg  # noqa: E402
from ..toolpath import (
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


# Operações 3D com fronteira: mesmo esquema do 2D (contornos com Dentro/Fora
# na lista de geometrias; sem contorno = bruto). Os combos "Fronteira de
# usinagem / Posição da ferramenta / Offset adicional" saíram da tela.
SIDE_BOUNDARY_3D_KINDS = ("mill_3d_roughing", "mill_3d_pocket", "mill_3d_parallel", "mill_3d_scallop",
                          "mill_3d_rest", "mill_3d_spiral", "mill_3d_radial", "mill_3d_ramp",
                          "mill_3d_steep_shallow")


def uses_side_contours(kind: str) -> bool:
    """Contornos com lado (Dentro/Fora) na seleção principal: 2D Cavidade/Adaptive e 3D."""
    return uses_boundary_list(kind) or str(kind) in SIDE_BOUNDARY_3D_KINDS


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

    # Prévia ao vivo: o validador pula a checagem de invasão (cara); o "Gerar"
    # de verdade faz a validação completa.
    skip_heavy_validation = True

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
        # Clicar de novo no mesmo item (ou no único da lista) não muda a linha
        # atual: o clique também destaca a geometria no 3D.
        self.contours_list.itemClicked.connect(
            lambda it: self._on_current_item_changed(self.contours_list.row(it)))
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
                  side_labels: dict[str, str] | None = None,
                  offset: float | None = None, on_offset_changed: Any | None = None) -> QtWidgets.QWidget:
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
        if on_offset_changed is not None:
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(-100.0, 100.0)
            spin.setDecimals(2)
            spin.setSingleStep(0.1)
            spin.setSuffix(" mm")
            spin.setValue(float(offset or 0.0))
            spin.setFixedHeight(30)
            spin.setMinimumWidth(92)
            spin.setToolTip("Offset adicional desta fronteira (mm): positivo afasta a ferramenta "
                            "da linha para o lado escolhido; negativo aproxima/ultrapassa.")
            spin.valueChanged.connect(lambda v, n=index: on_offset_changed(n, float(v)))
            off_lbl = QtWidgets.QLabel("Offset")
            off_lbl.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
            lay.addWidget(off_lbl, 0, QtCore.Qt.AlignVCenter)
            lay.addWidget(spin, 0, QtCore.Qt.AlignVCenter)
        return row

    def set_items(self, labels: list[str], pending: str = "", *,
                  pending_label: str = "Seleção atual",
                  sides: list[str | None] | None = None,
                  on_side_changed: Any | None = None,
                  side_labels: dict[str, str] | None = None,
                  offsets: list[float] | None = None,
                  on_offset_changed: Any | None = None,
                  empty_hint: str | None = None) -> None:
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
                        item, self._side_row(
                            text, index - 1, sides[index - 1], on_side_changed, side_labels,
                            offset=(offsets[index - 1] if offsets is not None and index - 1 < len(offsets) else 0.0),
                            on_offset_changed=on_offset_changed,
                        )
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
                hint_text = empty_hint or f"Clique em “+ Adicionar {self.item_label}” para começar."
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
