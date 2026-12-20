"""Editor de Setup no estilo do Fusion (abas Setup, Estoque e Pós-processamento)."""

from __future__ import annotations

import json

import math
from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

import FreeCAD as App

from . import document as camdoc
from . import operation_params as op
from . import post_profiles as postprof
from . import coords as coord
from . import user_defaults
from .program_settings import WCS_CHOICES, apply_program_options, program_options_from_setup
from .face_picker import pick_face_nonmodal, pick_multi_nonmodal
from .icons import icon_path
from .tool_manager import app_style, apply_dark_palette, style_all_combos
from . import ui_messages as _uimsg  # noqa: E402

OPERATION_TYPE_LABELS = {
    "Milling": "Fresamento",
    "Turning": "Torneamento",
    "MillTurn": "Mill-turn (torno com ferramentas rotativas)",
    "Wire": "Fio (erosão a fio)",
}

STOCK_MODE_LABELS = {
    "FixedBox": "Tamanho fixo (caixa)",
    "RelativeBox": "Relativo ao modelo (caixa)",
    "Cylinder": "Cilindro",
    "Solid": "Corpo sólido do documento",
}


def _is_cam_object(obj: Any) -> bool:
    return bool(
        hasattr(obj, "StockLength") or hasattr(obj, "Definition")
        or hasattr(obj, "Kind") or hasattr(obj, "ActiveSetup")
    )


def _model_candidates(doc: Any) -> list[tuple[str, Any]]:
    """Corpos/peças com sólido que podem ser o modelo do setup.

    Inclui o PartDesign::Body (não os recursos internos como Pad/Origin) e
    peças sólidas soltas (Part::Box, Part::Feature com sólido etc.). Exclui
    eixos, planos, sketches e os próprios objetos CAM.
    """
    result = []
    for obj in getattr(doc, "Objects", []):
        if _is_cam_object(obj):
            continue
        type_id = str(getattr(obj, "TypeId", "") or "")
        if type_id.startswith("App::"):
            continue
        # Recursos internos de um Body não entram na lista; o Body representa o conjunto.
        in_body = any(str(getattr(parent, "TypeId", "")) == "PartDesign::Body" for parent in getattr(obj, "InList", []))
        if in_body:
            continue
        shape = getattr(obj, "Shape", None)
        if shape is None:
            continue
        try:
            if shape.isNull():
                continue
            solids = getattr(shape, "Solids", None)
            if solids is not None and len(solids) == 0:
                continue
            box = shape.BoundBox
            if box.XLength <= 0.0 or box.YLength <= 0.0 or box.ZLength <= 0.0:
                continue
        except Exception:
            continue
        result.append((obj, obj.Label))
    return result


def _round_up(value: float, step: float) -> float:
    if step <= 0.0:
        return value
    return math.ceil(value / step - 1e-9) * step


def stock_points(mode: str, length: float, width: float, height: float, diameter: float = 0.0) -> list[dict[str, Any]]:
    """Pontos de referência do estoque (estilo Stock Box Point do Fusion).

    O referencial de usinagem tem Z para cima, topo do estoque em Z=0 e
    centro do topo em X=Y=0. A caixa vai de -L/2..L/2, -W/2..W/2, -H..0.
    No cilindro (torno) o eixo é Z, face frontal em Z=0 e comprimento em -Z.
    """
    if mode == "Cylinder":
        length = max(0.01, float(length))
        return [
            {"key": "custom", "label": "Personalizado", "point": None, "dot": False},
            {"key": "cyl_front", "label": "Face frontal — centro", "point": (0.0, 0.0, 0.0), "dot": True},
            {"key": "cyl_mid", "label": "Meio do comprimento — centro", "point": (0.0, 0.0, -length / 2.0), "dot": True},
            {"key": "cyl_back", "label": "Face traseira — centro", "point": (0.0, 0.0, -length), "dot": True},
        ]
    hl = max(0.01, float(length)) / 2.0
    hw = max(0.01, float(width)) / 2.0
    h = max(0.01, float(height))
    return [
        {"key": "custom", "label": "Personalizado", "point": None, "dot": False},
        {"key": "top_center", "label": "Topo — centro", "point": (0.0, 0.0, 0.0), "dot": True},
        {"key": "top_xneg_ymin", "label": "Topo — canto X− Y−", "point": (-hl, -hw, 0.0), "dot": True},
        {"key": "top_xpos_ymin", "label": "Topo — canto X+ Y− (frontal)", "point": (hl, -hw, 0.0), "dot": True},
        {"key": "top_xpos_ypos", "label": "Topo — canto X+ Y+", "point": (hl, hw, 0.0), "dot": True},
        {"key": "top_xneg_ypos", "label": "Topo — canto X− Y+", "point": (-hl, hw, 0.0), "dot": True},
        {"key": "top_xneg_mid", "label": "Topo — meio X−", "point": (-hl, 0.0, 0.0), "dot": True},
        {"key": "top_xpos_mid", "label": "Topo — meio X+", "point": (hl, 0.0, 0.0), "dot": True},
        {"key": "top_ymin_mid", "label": "Topo — meio Y−", "point": (0.0, -hw, 0.0), "dot": True},
        {"key": "top_ymax_mid", "label": "Topo — meio Y+", "point": (0.0, hw, 0.0), "dot": True},
        {"key": "bottom_xneg_ymin", "label": "Fundo — canto X− Y−", "point": (-hl, -hw, -h), "dot": True},
        {"key": "bottom_xpos_ymin", "label": "Fundo — canto X+ Y− (frontal)", "point": (hl, -hw, -h), "dot": True},
        {"key": "bottom_xpos_ypos", "label": "Fundo — canto X+ Y+", "point": (hl, hw, -h), "dot": True},
        {"key": "bottom_xneg_ypos", "label": "Fundo — canto X− Y+", "point": (-hl, hw, -h), "dot": False},
        {"key": "bottom_center", "label": "Fundo — centro", "point": (0.0, 0.0, -h), "dot": False},
    ]


def find_origin_key(points: list[dict[str, Any]], xyz: tuple[float, float, float], tol: float = 1e-6) -> str:
    for item in points:
        point = item.get("point")
        if point is not None and all(abs(float(point[i]) - float(xyz[i])) <= tol for i in range(3)):
            return str(item["key"])
    return "custom"


class SetupPreview(QtWidgets.QWidget):
    """Miniatura 3D interativa do estoque + peça para escolher o ponto zero.

    Arrastar gira (yaw/pitch), a roda dá zoom, duplo clique centraliza a vista.
    Os pontos brancos do estoque são clicáveis e emitem pointClicked.
    A peça é desenhada a partir da malha triangulada do modelo (Shape.tessellate),
    com pintura por profundidade (algoritmo do pintor), sem depender de OpenGL.
    """

    pointClicked = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None):
        super().__init__(parent)
        self._data: dict[str, Any] = {}
        self._hits: list[tuple[str, QtCore.QPointF]] = []
        self._hover: str | None = None
        self._yaw = 45.0
        self._pitch = 35.264
        self._zoom = 1.0
        self._press_pos: QtCore.QPointF | None = None
        self._last_pos: QtCore.QPointF | None = None
        self._dragging = False
        self.setMouseTracking(True)
        self.setMinimumHeight(300)
        self.setToolTip("Arraste para girar, use a roda para zoom, duplo clique para centralizar. Clique nos pontos brancos para escolher o zero.")

    # ---------------------------------------------------------------- dados
    def set_data(self, **data: Any) -> None:
        self._data = data
        if self._hover and self._hover not in {h[0] for h in self._hits}:
            self._hover = None
        self.update()

    # ------------------------------------------------------------- câmera
    def reset_view(self) -> None:
        self._yaw, self._pitch, self._zoom = 45.0, 35.264, 1.0
        self.update()

    def orbit(self, dx: float, dy: float) -> None:
        self._yaw = (self._yaw - dx * 0.55) % 360.0
        self._pitch = max(-85.0, min(85.0, self._pitch + dy * 0.45))
        self.update()

    def zoom_by(self, steps: float) -> None:
        self._zoom = max(0.45, min(4.5, self._zoom * (1.16 ** steps)))
        self.update()

    # ------------------------------------------------------------- eventos
    def _nearest_hit(self, pos: QtCore.QPointF) -> str | None:
        best: tuple[float, str] | None = None
        for name, point in self._hits:
            dist = math.hypot(point.x() - pos.x(), point.y() - pos.y())
            if dist <= 12.0 and (best is None or dist < best[0]):
                best = (dist, name)
        return best[1] if best else None

    def mousePressEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == QtCore.Qt.LeftButton:
            self._press_pos = QtCore.QPointF(event.position())
            self._last_pos = QtCore.QPointF(event.position())
            self._dragging = False
            self.setCursor(QtCore.Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:  # noqa: N802
        pos = QtCore.QPointF(event.position())
        if self._press_pos is not None and (event.buttons() & QtCore.Qt.LeftButton):
            if not self._dragging and (pos - self._press_pos).manhattanLength() > 3.0:
                self._dragging = True
                self._hover = None
            if self._dragging and self._last_pos is not None:
                delta = pos - self._last_pos
                self._last_pos = QtCore.QPointF(pos)
                self.orbit(delta.x(), delta.y())
            event.accept()
            return
        hit = self._nearest_hit(pos)
        if hit != self._hover:
            self._hover = hit
            self.setCursor(QtCore.Qt.PointingHandCursor if hit else QtCore.Qt.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == QtCore.Qt.LeftButton and self._press_pos is not None:
            was_drag = self._dragging
            self._press_pos = None
            self._last_pos = None
            self._dragging = False
            self.setCursor(QtCore.Qt.ArrowCursor)
            if not was_drag:
                hit = self._nearest_hit(QtCore.QPointF(event.position()))
                if hit is not None:
                    self.pointClicked.emit(hit)
                    event.accept()
                    return
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == QtCore.Qt.LeftButton:
            self._press_pos = None
            self._last_pos = None
            self._dragging = False
            self.reset_view()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event: Any) -> None:  # noqa: N802
        delta = event.angleDelta().y()
        if delta:
            self.zoom_by(delta / 120.0)
            event.accept()
            return
        super().wheelEvent(event)

    def leaveEvent(self, event: Any) -> None:  # noqa: N802
        if self._hover is not None and self._press_pos is None:
            self._hover = None
            self.setCursor(QtCore.Qt.ArrowCursor)
            self.update()

    # ------------------------------------------------------------- pintura
    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        rect = QtCore.QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        bg = QtGui.QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QtGui.QColor("#FFFFFF"))
        bg.setColorAt(1.0, QtGui.QColor("#EEF2F7"))
        p.setPen(QtGui.QPen(QtGui.QColor("#D3DCE6"), 1.0))
        p.setBrush(QtGui.QBrush(bg))
        p.drawRoundedRect(rect, 8.0, 8.0)

        font = p.font()
        font.setPointSizeF(7.0)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QtGui.QColor("#64748B"))
        p.drawText(QtCore.QRectF(rect.left() + 12, rect.top() + 8, rect.width() - 24, 16),
                   QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, "PRÉVIA DO SETUP")
        mode = self._data.get("mode", "FixedBox")
        title = "TORNEAMENTO" if mode == "Cylinder" else "FRESAMENTO"
        p.setPen(QtGui.QColor("#1677D2"))
        p.drawText(QtCore.QRectF(rect.left() + 12, rect.top() + 8, rect.width() - 24, 16),
                   QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, title)

        p.save()
        p.setClipRect(rect.adjusted(8, 26, -8, -8))
        pen = QtGui.QPen(QtGui.QColor(31, 45, 61, 16), 0.7)
        p.setPen(pen)
        step = 16.0
        x = rect.left() + step
        while x < rect.right():
            p.drawLine(QtCore.QPointF(x, rect.top() + 26), QtCore.QPointF(x, rect.bottom() - 6))
            x += step
        y = rect.bottom() - step
        while y > rect.top() + 26:
            p.drawLine(QtCore.QPointF(rect.left() + 8, y), QtCore.QPointF(rect.right() - 8, y))
            y -= step
        p.restore()

        self._hits = []
        warnings = self._data.get("warnings") or []
        if warnings:
            p.setPen(QtGui.QColor("#A15C00"))
            p.setFont(QtGui.QFont(self.font().family(), 9))
            p.drawText(rect.adjusted(16, 0, -16, -16), QtCore.Qt.AlignCenter | QtCore.Qt.TextWordWrap, warnings[0])
            p.end()
            return

        plot = rect.adjusted(18, 36, -18, -42)
        try:
            self._paint_scene(p, rect, plot)
        except Exception:
            # Uma malha problemática do modelo nunca deve derrubar o diálogo.
            p.setPen(QtGui.QColor("#A15C00"))
            p.drawText(rect.adjusted(16, 0, -16, -16), QtCore.Qt.AlignCenter | QtCore.Qt.TextWordWrap,
                       "Não foi possível desenhar a prévia 3D deste modelo.")
        font = p.font()
        font.setPointSizeF(6.8)
        font.setBold(False)
        p.setFont(font)
        p.setPen(QtGui.QColor("#77889B"))
        p.drawText(QtCore.QRectF(rect.left() + 10, rect.bottom() - 24, rect.width() - 20, 16),
                   QtCore.Qt.AlignHCenter | QtCore.Qt.AlignVCenter,
                   "Arraste: girar  ·  Roda: zoom  ·  2 cliques: centralizar")
        p.end()

    # ------------------------------------------------------------- cena 3D
    def _paint_scene(self, p: QtGui.QPainter, rect: QtCore.QRectF, plot: QtCore.QRectF) -> None:
        mode = "Cylinder" if self._data.get("mode") == "Cylinder" else "FixedBox"
        length = max(0.001, float(self._data.get("length", 100.0)))
        width = max(0.001, float(self._data.get("width", 100.0)))
        height = max(0.001, float(self._data.get("height", 20.0)))
        diameter = max(0.001, float(self._data.get("diameter", 0.0)))
        origin = tuple(float(v) for v in (self._data.get("origin") or (0.0, 0.0, 0.0)))
        origin_key = str(self._data.get("origin_key") or "custom")
        relative_top = self._data.get("relative_top")
        part_mesh = self._data.get("part_mesh")

        yaw = math.radians(self._yaw)
        pitch = math.radians(self._pitch)
        cy_, sy_ = math.cos(yaw), math.sin(yaw)
        cp, sp = math.cos(pitch), math.sin(pitch)

        def view_vec(x: float, y: float, z: float) -> tuple[float, float, float]:
            vx = x * cy_ + y * sy_
            vy = -x * sy_ * sp + y * cy_ * sp + z * cp
            vz = x * sy_ * cp - y * cy_ * cp + z * sp
            return vx, vy, vz

        if mode == "Cylinder":
            radius = max(0.5 * math.sqrt(length * length + diameter * diameter), 1e-6)
            center_world = (0.0, 0.0, -length / 2.0)
        else:
            radius = max(0.5 * math.sqrt(length * length + width * width + height * height), 1e-6)
            center_world = (0.0, 0.0, -height / 2.0)
        base_scale = min(plot.width(), plot.height()) / (2.08 * radius)
        scale = max(1e-4, base_scale * self._zoom)
        c_vx, c_vy, _ = view_vec(*center_world)

        def proj(x: float, y: float, z: float) -> tuple[QtCore.QPointF, float]:
            vx, vy, vz = view_vec(x, y, z)
            return (
                QtCore.QPointF(plot.center().x() + (vx - c_vx) * scale,
                               plot.center().y() - (vy - c_vy) * scale),
                vz,
            )

        stock_polys: list[tuple[float, list[QtCore.QPointF], QtGui.QColor, QtGui.QColor, float]] = []
        part_polys: list[tuple[float, list[QtCore.QPointF], QtGui.QColor, QtGui.QColor, float]] = []

        def add_poly(points3: list[tuple[float, float, float]], fill: QtGui.QColor,
                     border: QtGui.QColor, border_width: float, bucket: list[Any] | None = None) -> None:
            qpts: list[QtCore.QPointF] = []
            depth = 0.0
            for x, y, z in points3:
                pt, vz = proj(x, y, z)
                qpts.append(pt)
                depth += vz
            if len(qpts) >= 3:
                (bucket if bucket is not None else stock_polys).append(
                    (depth / len(qpts), qpts, fill, border, border_width)
                )

        # ---------------------------------------------------- estoque
        stock_fill = QtGui.QColor(96, 150, 215, 44)
        stock_border = QtGui.QColor(86, 120, 158, 220)
        if mode == "Cylinder":
            seg = 30
            r = diameter / 2.0
            ring0 = [(r * math.cos(2 * math.pi * i / seg), r * math.sin(2 * math.pi * i / seg), 0.0) for i in range(seg)]
            ring1 = [(x, y, -length) for x, y, _ in ring0]
            for i in range(seg):
                j = (i + 1) % seg
                add_poly([ring0[i], ring0[j], ring1[j], ring1[i]], stock_fill, stock_border, 1.0)
            for i in range(1, seg - 1):
                add_poly([ring0[0], ring0[i], ring0[i + 1]], stock_fill, stock_border, 0.9)
                add_poly([ring1[0], ring1[i], ring1[i + 1]], stock_fill, stock_border, 0.9)
            center_world_z = -length / 2.0
        else:
            hl, hw = length / 2.0, width / 2.0
            corners = [
                (-hl, -hw, 0.0), (hl, -hw, 0.0), (hl, hw, 0.0), (-hl, hw, 0.0),
                (-hl, -hw, -height), (hl, -hw, -height), (hl, hw, -height), (-hl, hw, -height),
            ]
            for face in ([0, 1, 2, 3], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]):
                add_poly([corners[i] for i in face], stock_fill, stock_border, 1.1)
            center_world_z = -height / 2.0

        # ---------------------------------------------------- peça (malha)
        if isinstance(part_mesh, dict) and part_mesh.get("vertices") and part_mesh.get("facets"):
            bbox = part_mesh["bbox"]
            xmin, xmax, ymin, ymax, zmin, zmax = (float(v) for v in bbox)
            mx, my = (xmin + xmax) / 2.0, (ymin + ymax) / 2.0
            if mode == "Cylinder":
                top_model = (zmin + zmax) / 2.0 + length / 2.0
            elif relative_top is not None:
                top_model = zmax + float(relative_top)
            else:
                top_model = (zmin + zmax) / 2.0 + height / 2.0
            verts = [
                (float(x) - mx, float(y) - my, float(z) - top_model)
                for x, y, z in part_mesh["vertices"]
            ]
            # luz fixa no mundo (vinda de cima/frente/direita)
            lx, ly, lz = 0.35, -0.55, 0.76
            inv = 1.0 / math.sqrt(lx * lx + ly * ly + lz * lz)
            lx, ly, lz = lx * inv, ly * inv, lz * inv
            base = (92, 144, 200)
            # vetor da cena para a câmera (R × U): usado para descartar faces de costas
            cam_x, cam_y, cam_z = sy_ * cp, -cy_ * cp, sp
            for facet in part_mesh["facets"]:
                try:
                    ia, ib, ic = int(facet[0]), int(facet[1]), int(facet[2])
                    a, b, c = verts[ia], verts[ib], verts[ic]
                except (IndexError, TypeError, ValueError):
                    continue
                ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
                vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
                nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
                if nlen < 1e-12:
                    continue
                # Backface culling: triângulos virados para longe da câmera não
                # são desenhados, evitando que faces traseiras grandes cubram as frontais.
                if (nx * cam_x + ny * cam_y + nz * cam_z) <= 0.0:
                    continue
                shade = 0.60 + 0.40 * abs((nx * lx + ny * ly + nz * lz) / nlen)
                fill = QtGui.QColor(int(base[0] * shade), int(base[1] * shade), int(base[2] * shade))
                # Borda com a mesma cor do preenchimento: fecha as micro-frestas
                # do antialiasing sem escurecer leques de triângulos finos.
                add_poly([a, b, c], fill, QtGui.QColor(fill), 0.7, bucket=part_polys)

        # Estoque primeiro (translúcido); a peça opaca é desenhada depois, já
        # ordenada por profundidade, para não misturar faces grandes do estoque
        # com os triângulos da peça no algoritmo do pintor.
        def draw_polys(items: list[Any], reverse: bool = False) -> None:
            items.sort(key=lambda item: item[0], reverse=reverse)
            for _, qpts, fill, border, bw in items:
                path = QtGui.QPainterPath(qpts[0])
                for pt in qpts[1:]:
                    path.lineTo(pt)
                path.closeSubpath()
                p.setPen(QtGui.QPen(border, bw))
                p.setBrush(fill)
                p.drawPath(path)

        draw_polys(stock_polys)
        draw_polys(part_polys)

        # ------------------------------------------ pontos de referência
        points = stock_points("Cylinder" if mode == "Cylinder" else "FixedBox", length, width, height, diameter)
        hit_list: list[tuple[str, QtCore.QPointF]] = []
        for item in points:
            if not item.get("dot") or item.get("point") is None:
                continue
            pt, _ = proj(*item["point"])
            hit_list.append((str(item["key"]), pt))
            is_selected = item["key"] == origin_key
            is_hover = item["key"] == self._hover
            if is_selected or is_hover:
                radius_px = 5.8 if is_hover else 5.2
                p.setPen(QtCore.Qt.NoPen)
                p.setBrush(QtGui.QColor(11, 132, 255, 60))
                p.drawEllipse(pt, radius_px + 4.5, radius_px + 4.5)
                p.setPen(QtGui.QPen(QtGui.QColor("#0B84FF") if is_hover and not is_selected else QtGui.QColor("#2B425C"), 1.4))
                p.setBrush(QtGui.QColor("#0B84FF") if is_selected else QtGui.QColor("#FFFFFF"))
                p.drawEllipse(pt, radius_px, radius_px)
            else:
                p.setPen(QtGui.QPen(QtGui.QColor("#2B425C"), 1.5))
                p.setBrush(QtGui.QColor("#FFFFFF"))
                p.drawEllipse(pt, 4.0, 4.0)
        self._hits = hit_list

        # ----------------------------------------------------- eixos WCS
        start, _ = proj(*origin)
        wcs_axes = self._data.get("wcs_axes") or ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
        axes = (
            (tuple(wcs_axes[0]), "#E8573A", "X"),
            (tuple(wcs_axes[1]), "#1B9E63", "Y"),
            (tuple(wcs_axes[2]), "#0B84FF", "Z"),
        )
        axis_len = 27.0
        for (ax, ay, az), color, label in axes:
            vx, vy, _ = view_vec(ax, ay, az)
            vlen = math.hypot(vx, vy)
            if vlen < 1e-9:
                direction = QtCore.QPointF(0.0, -1.0)
            else:
                direction = QtCore.QPointF(vx / vlen, -vy / vlen)
            end = start + direction * axis_len
            p.setPen(QtGui.QPen(QtGui.QColor("#FFFFFF"), 5.0, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
            p.drawLine(start, end)
            p.setPen(QtGui.QPen(QtGui.QColor(color), 2.8, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
            p.drawLine(start, end)
            side = QtCore.QPointF(-direction.y(), direction.x()) * 4.0
            back = end - direction * 8.0
            arrow = QtGui.QPainterPath(end)
            arrow.lineTo(back + side)
            arrow.lineTo(back - side)
            arrow.closeSubpath()
            p.setBrush(QtGui.QColor(color))
            p.setPen(QtCore.Qt.NoPen)
            p.drawPath(arrow)
            p.setPen(QtGui.QColor(color))
            p.setFont(QtGui.QFont(self.font().family(), 8, QtGui.QFont.Bold))
            p.drawText(end + direction * 13.0 + QtCore.QPointF(-3, 3), label)

        # --------------------------------------------------------- cotas
        p.setFont(QtGui.QFont(self.font().family(), 8))

        def label_at(point3: tuple[float, float, float], text: str, dist: float = 17.0, fallback: tuple[float, float] = (0.0, 14.0)) -> None:
            pt, _ = proj(*point3)
            center_pt, _ = proj(0.0, 0.0, center_world_z)
            dx, dy = pt.x() - center_pt.x(), pt.y() - center_pt.y()
            norm = math.hypot(dx, dy)
            if norm < 6.0:
                off = QtCore.QPointF(*fallback)
            else:
                off = QtCore.QPointF(dx / norm * dist, dy / norm * dist)
            self._tag(p, pt + off, text)

        if mode == "Cylinder":
            label_at((0.0, 0.0, -length / 2.0), f"Comprimento {length:.1f}", fallback=(0.0, 16.0))
            label_at((diameter * 0.35, 0.0, 0.0), f"Ø {diameter:.1f}", dist=16.0, fallback=(0.0, -14.0))
        else:
            hl, hw = length / 2.0, width / 2.0
            label_at((0.0, -hw, 0.0), f"X {length:.1f}", dist=18.0, fallback=(0.0, 15.0))
            label_at((hl, 0.0, 0.0), f"Y {width:.1f}", dist=18.0, fallback=(15.0, 6.0))
            label_at((-hl, -hw, -height / 2.0), f"Z {height:.1f}", dist=18.0, fallback=(-18.0, 0.0))

    @staticmethod
    def _tag(p: QtGui.QPainter, pos: QtCore.QPointF, text: str) -> None:
        metrics = QtGui.QFontMetrics(p.font())
        width = metrics.horizontalAdvance(text) + 10
        rect = QtCore.QRectF(pos.x() - width / 2, pos.y() - 9, width, 18)
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(255, 255, 255, 235))
        p.drawRoundedRect(rect, 4, 4)
        p.setPen(QtGui.QColor("#1F2D3D"))
        p.drawText(rect, QtCore.Qt.AlignCenter, text)


class SetupDialog(QtWidgets.QDialog):
    """Cria ou edita um FcamSetup com abas no estilo do Fusion."""

    def __init__(self, doc: Any, job: Any, setup: Any | None = None, *,
                 default_model: Any | None = None,
                 default_stock: tuple[float, float, float] | None = None,
                 default_operation_type: str | None = None,
                 parent: QtWidgets.QWidget | None = None, freecad_gui: Any | None = None,
                 focus: str | None = None):
        super().__init__(parent)
        self._doc = doc
        self._job = job
        self._setup = setup
        self._focus = str(focus or "")
        self._post_value = "fanuc"
        self._default_operation_type = default_operation_type
        self._gui = freecad_gui
        self.created_setup: Any | None = None
        self._loading = True
        self._syncing_origin = False
        self._origin_key = "custom"
        self._detect_origin = False
        self._model_objects: dict[str, Any] = {}
        self._models: list[tuple[str, str]] = []
        self._mesh_cache: dict[str, Any] = {}
        self._setup_height_widgets: dict[str, dict[str, Any]] = {}
        self._setup_height_faces: dict[str, dict[str, Any]] = {}
        self._pending_pick: Any | None = None
        self._syncing_setup_heights = False

        self.setWindowTitle("FCam — Setup")
        self.setWindowIcon(QtGui.QIcon(icon_path("fcam_setup")))
        self.setStyleSheet(app_style())
        apply_dark_palette(self)
        self.resize(1040, 720)
        self.setMinimumSize(960, 620)

        self._build_ui()
        style_all_combos(self)
        self._attach_user_defaults()
        self._load_initial(default_model=default_model, default_stock=default_stock)
        if self._setup is None:
            # Setup novo: aplica os padrões que o usuário salvou pelo botão ⋮.
            user_defaults.apply_all(self)
            self._on_stock_mode_changed()
        self._loading = False
        self._on_changed()
        if self._focus == "wcs":
            try:
                self.tabs.setCurrentIndex(0)
                self.wcs_x.setFocus()
                self.wcs_x.selectAll()
            except Exception:
                pass

    # ================================================================== UI
    # Campos sem botão ⋮: identificam este setup/peça, não são preferência.
    _NO_USER_DEFAULT = (
        "name_edit", "model_combo", "op_type_combo", "program_comment_edit",
        "wcs_x", "wcs_y", "wcs_z", "wcs_rx", "wcs_ry", "wcs_rz",
        "length_spin", "width_spin", "height_spin",
        "cylinder_diameter_spin", "cylinder_length_spin",
    )

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if not getattr(self, "_fitted_to_content", False):
            self._fitted_to_content = True
            QtCore.QTimer.singleShot(0, self._fit_height_to_content)

    def _fit_height_to_content(self) -> None:
        """Aumenta a altura da janela para a aba Setup caber sem rolagem (limitado à tela)."""
        try:
            scroll = self._setup_scroll
            page = scroll.widget()
            extra = page.sizeHint().height() - scroll.viewport().height()
            if extra <= 0:
                return
            screen = self.screen() if hasattr(self, "screen") else None
            avail = screen.availableGeometry() if screen is not None else None
            target = self.height() + extra + 2
            if avail is not None:
                frame_extra = self.frameGeometry().height() - self.height()
                target = min(target, avail.height() - frame_extra)
            if target <= self.height():
                return
            self.resize(self.width(), target)
            if avail is not None:
                geo = self.frameGeometry()
                if geo.bottom() > avail.bottom() or geo.top() < avail.top():
                    self.move(geo.left(), max(avail.top(), avail.top() + (avail.height() - geo.height()) // 2))
        except Exception:
            pass

    def _attach_user_defaults(self) -> None:
        scope = "setup"
        names = user_defaults.input_attribute_names(self, exclude=self._NO_USER_DEFAULT)
        user_defaults.register_attributes(self, names, scope)
        for key, widgets in self._setup_height_widgets.items():
            user_defaults.register(
                self,
                [(f"height_{key}_from", widgets["from"]), (f"height_{key}_offset", widgets["offset"])],
                scope, anchor=widgets["offset"],
            )
        user_defaults.install_buttons(self, self.tabs)

    def _new_form(self) -> QtWidgets.QFormLayout:
        form = QtWidgets.QFormLayout()
        form.setContentsMargins(12, 12, 12, 12)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.AllNonFixedFieldsGrow)
        return form

    def _refresh_machine_completer(self) -> None:
        try:
            from . import machines as _mc
            names = [m["name"] for m in _mc.load_machines() if m.get("name")]
        except Exception:
            names = []
        comp = QtWidgets.QCompleter(names, self.machine_edit)
        comp.setCaseSensitivity(QtCore.Qt.CaseInsensitive)
        comp.setFilterMode(QtCore.Qt.MatchContains)
        self.machine_edit.setCompleter(comp)

    def _open_machines(self) -> None:
        from .machine_manager import open_machine_manager
        if open_machine_manager(self):
            self._refresh_machine_completer()

    def _line_edit(self, placeholder: str = "") -> QtWidgets.QLineEdit:
        edit = QtWidgets.QLineEdit()
        edit.setPlaceholderText(placeholder)
        return edit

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

    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(12)

        header = QtWidgets.QHBoxLayout()
        titles = QtWidgets.QVBoxLayout()
        titles.setSpacing(1)
        self.title_label = QtWidgets.QLabel("Novo setup" if self._setup is None else "Editar setup")
        self.title_label.setObjectName("Title")
        subtitle = QtWidgets.QLabel("Defina máquina, sistema de coordenadas, estoque e dados do programa.")
        subtitle.setObjectName("Subtitle")
        titles.addWidget(self.title_label)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        root.addLayout(header)

        body = QtWidgets.QHBoxLayout()
        body.setSpacing(12)
        root.addLayout(body, 1)

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        self._build_setup_tab()
        self._build_stock_tab()
        self._build_heights_tab()
        self._build_post_tab()
        body.addWidget(self.tabs, 1)

        right = QtWidgets.QWidget()
        right.setFixedWidth(330)
        right_layout = QtWidgets.QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(8)
        self.preview = SetupPreview()
        self.preview.pointClicked.connect(self._on_preview_point_clicked)
        right_layout.addWidget(self.preview, 1)
        self.info_label = QtWidgets.QLabel()
        self.info_label.setObjectName("Muted")
        self.info_label.setWordWrap(True)
        self.warning_label = QtWidgets.QLabel()
        self.warning_label.setObjectName("StatusWarn")
        self.warning_label.setWordWrap(True)
        right_layout.addWidget(self.info_label)
        right_layout.addWidget(self.warning_label)
        right_layout.addStretch(0)
        body.addWidget(right)

        footer = QtWidgets.QHBoxLayout()
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("StatusInfo")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)
        self.save_btn = QtWidgets.QPushButton("Salvar setup")
        self.save_btn.setObjectName("Primary")
        self.save_btn.setIcon(QtGui.QIcon(icon_path("status_ok")))
        self.save_btn.clicked.connect(self._on_accept)
        footer.addWidget(self.save_btn)
        cancel_btn = QtWidgets.QPushButton("Cancelar")
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)
        root.addLayout(footer)

    def _build_setup_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(8, 4, 8, 4)
        form = self._new_form()

        self.name_edit = self._line_edit("Ex.: Setup 1 — face superior")
        self.name_edit.textChanged.connect(self._on_changed)
        form.addRow("Nome", self.name_edit)

        self.model_combo = QtWidgets.QComboBox()
        self.model_combo.currentIndexChanged.connect(self._on_model_changed)
        form.addRow("Modelo", self.model_combo)

        self.op_type_combo = QtWidgets.QComboBox()
        for key, label in OPERATION_TYPE_LABELS.items():
            self.op_type_combo.addItem(label, key)
        self.op_type_combo.currentIndexChanged.connect(self._on_op_type_changed)
        form.addRow("Tipo de operação", self.op_type_combo)

        tol_row = QtWidgets.QHBoxLayout()
        tol_row.setSpacing(6)
        self.tolerance_finish_spin = self._spin(0.001, 10.0, 3, 0.005, " mm")
        self.tolerance_finish_spin.setToolTip(
            "Tolerância cordal padrão para operações de acabamento (ex.: 0,01 mm). "
            "O valor pode ser ajustado em cada operação."
        )
        self.tolerance_rough_spin = self._spin(0.001, 10.0, 3, 0.005, " mm")
        # Largura mínima menor: a linha tem dois campos + botões ⋮ e não pode
        # forçar a aba a ficar mais larga que a área visível.
        self.tolerance_finish_spin.setMinimumWidth(92)
        self.tolerance_rough_spin.setMinimumWidth(92)
        self.tolerance_rough_spin.setToolTip(
            "Tolerância cordal padrão para operações de desbaste (ex.: 0,03 mm). "
            "Tolerâncias maiores deixam o cálculo mais rápido."
        )
        tol_row.addWidget(QtWidgets.QLabel("Acabamento"))
        tol_row.addWidget(self.tolerance_finish_spin, 1)
        tol_row.addWidget(QtWidgets.QLabel("Desbaste"))
        tol_row.addWidget(self.tolerance_rough_spin, 1)
        form.addRow("Tolerâncias (mm)", tol_row)

        self.machine_edit = self._line_edit("Ex.: Centro de usinagem 3 eixos / Torno CNC")
        self.machine_edit.setToolTip(
            "Nome de uma máquina cadastrada (botão Máquinas…): cursos, rotação máxima, trocador e WCS "
            "passam a ser conferidos no pós. Texto livre também é aceito, só como descrição."
        )
        self.machine_edit.textChanged.connect(self._on_changed)
        self._refresh_machine_completer()
        machine_row = QtWidgets.QHBoxLayout()
        machine_row.addWidget(self.machine_edit, 1)
        self.machine_btn = QtWidgets.QPushButton("Máquinas…")
        self.machine_btn.clicked.connect(self._open_machines)
        machine_row.addWidget(self.machine_btn)
        form.addRow("Máquina", machine_row)
        self.fixture_edit = self._line_edit("Ex.: Morsa de precisão, castelo, chuck…")
        self.fixture_edit.textChanged.connect(self._on_changed)
        form.addRow("Fixação", self.fixture_edit)

        wcs_group = QtWidgets.QGroupBox("Sistema de coordenadas da peça (WCS)")
        wcs_group.setSizePolicy(QtWidgets.QSizePolicy.Preferred, QtWidgets.QSizePolicy.Minimum)
        self.wcs_group = wcs_group
        wcs_form = self._new_form()
        wcs_form.setContentsMargins(10, 12, 10, 10)
        wcs_form.setVerticalSpacing(7)
        self.wcs_name_combo = QtWidgets.QComboBox()
        self.wcs_name_combo.setEditable(True)
        for name in WCS_CHOICES:
            self.wcs_name_combo.addItem(name)
        self.wcs_name_combo.currentTextChanged.connect(self._on_changed)
        wcs_form.addRow("Offset", self.wcs_name_combo)
        self.origin_point_combo = QtWidgets.QComboBox()
        self.origin_point_combo.addItem("Personalizado", "custom")
        self.origin_point_combo.setToolTip(
            "Pontos de referência do estoque (Stock Box Point). Clique em um ponto branco no bloco ou escolha na lista."
        )
        self.origin_point_combo.currentIndexChanged.connect(self._on_origin_combo_changed)
        wcs_form.addRow("Ponto de origem", self.origin_point_combo)
        origin_row = QtWidgets.QHBoxLayout()
        origin_row.setSpacing(4)
        self.wcs_x = self._spin(-100000.0, 100000.0, 2, 1.0)
        self.wcs_y = self._spin(-100000.0, 100000.0, 2, 1.0)
        self.wcs_z = self._spin(-100000.0, 100000.0, 2, 1.0)
        for widget in (self.wcs_x, self.wcs_y, self.wcs_z):
            widget.setMinimumWidth(64)
            widget.valueChanged.disconnect(self._on_changed)
            widget.valueChanged.connect(self._on_origin_spin_changed)
        for label, widget in (("X", self.wcs_x), ("Y", self.wcs_y), ("Z", self.wcs_z)):
            origin_row.addWidget(QtWidgets.QLabel(label))
            origin_row.addWidget(widget, 1)
        wcs_form.addRow("Origem (mm)", origin_row)
        rot_row = QtWidgets.QHBoxLayout()
        rot_row.setSpacing(4)
        self.wcs_rx = self._spin(-360.0, 360.0, 2, 1.0, "°")
        self.wcs_ry = self._spin(-360.0, 360.0, 2, 1.0, "°")
        self.wcs_rz = self._spin(-360.0, 360.0, 2, 1.0, "°")
        for widget in (self.wcs_rx, self.wcs_ry, self.wcs_rz):
            widget.setMinimumWidth(64)
            widget.setToolTip("Rotação do WCS em torno do eixo global do modelo (graus).")
            widget.valueChanged.connect(self._on_changed)
        for label, widget in (("X", self.wcs_rx), ("Y", self.wcs_ry), ("Z", self.wcs_rz)):
            rot_row.addWidget(QtWidgets.QLabel(label))
            rot_row.addWidget(widget, 1)
        wcs_form.addRow("Rotação (°)", rot_row)
        align_row = QtWidgets.QHBoxLayout()
        align_row.setSpacing(4)
        self.wcs_reset_btn = QtWidgets.QPushButton("Zerar rotação")
        self.wcs_reset_btn.setToolTip("Volta o WCS alinhado aos eixos X/Y/Z do modelo.")
        self.wcs_reset_btn.clicked.connect(self._reset_wcs_rotation)
        self.wcs_align_z_btn = QtWidgets.QPushButton("Z à face…")
        self.wcs_align_z_btn.setToolTip("Alinha o eixo Z do WCS à normal da face selecionada no modelo.")
        self.wcs_align_z_btn.clicked.connect(self._align_wcs_z_to_selected_face)
        self.wcs_align_x_btn = QtWidgets.QPushButton("X à aresta…")
        self.wcs_align_x_btn.setToolTip("Alinha o eixo X do WCS à direção da aresta selecionada (giro em Z).")
        self.wcs_align_x_btn.clicked.connect(self._align_wcs_x_to_selected_edge)
        for btn in (self.wcs_reset_btn, self.wcs_align_z_btn, self.wcs_align_x_btn):
            btn.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
            btn.setMinimumHeight(26)
            align_row.addWidget(btn, 1)
        wcs_form.addRow("Alinhar", align_row)
        hint = QtWidgets.QLabel(
            "Topo do estoque em Z=0 e centro em X=Y=0. A rotação orienta o WCS para faces inclinadas "
            "(compensada no pós Fanuc; perfis sem suporte bloqueiam)."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        hint.setMinimumHeight(30)
        wcs_form.addRow(hint)
        wcs_group.setLayout(wcs_form)
        form.addRow(wcs_group)

        self.turning_group = QtWidgets.QGroupBox("Torno — planos de referência")
        turning_form = self._new_form()
        turning_form.setContentsMargins(8, 12, 8, 8)
        self.safe_z_spin = self._spin(-10000.0, 10000.0, 2, 1.0)
        self.safe_x_spin = self._spin(0.0, 100000.0, 2, 1.0)
        self.chuck_plane_spin = self._spin(-10000.0, 10000.0, 2, 1.0)
        self.face_offset_spin = self._spin(0.0, 10000.0, 2, 0.5)
        turning_form.addRow("Safe Z (retração)", self.safe_z_spin)
        turning_form.addRow("Safe X (raio seguro)", self.safe_x_spin)
        turning_form.addRow("Plano do chuck", self.chuck_plane_spin)
        turning_form.addRow("Sobremetal na face", self.face_offset_spin)
        turning_hint = QtWidgets.QLabel("O eixo Z do WCS é o eixo de rotação e X aponta na direção da ferramenta.")
        turning_hint.setObjectName("Muted")
        turning_hint.setWordWrap(True)
        turning_form.addRow(turning_hint)
        self.turning_group.setLayout(turning_form)
        form.addRow(self.turning_group)

        self.wire_group = QtWidgets.QGroupBox("Fio (erosão) — espessura, zero e guias")
        wire_form = self._new_form()
        wire_form.setContentsMargins(8, 12, 8, 8)
        self.wire_thickness_spin = self._spin(0.01, 10000.0, 2, 1.0, " mm")
        self.wire_zero_z_spin = self._spin(-10000.0, 10000.0, 2, 1.0, " mm")
        self.wire_guide_upper_spin = self._spin(-10000.0, 10000.0, 2, 1.0, " mm")
        self.wire_guide_lower_spin = self._spin(-10000.0, 10000.0, 2, 1.0, " mm")
        self.wire_thickness_spin.setToolTip("Espessura da peça ao longo do eixo do fio (Z).")
        self.wire_zero_z_spin.setToolTip("Z zero da peça no setup de fio.")
        self.wire_guide_upper_spin.setToolTip("Plano Z do guia superior do fio.")
        self.wire_guide_lower_spin.setToolTip("Plano Z do guia inferior do fio.")
        wire_form.addRow("Espessura da peça", self.wire_thickness_spin)
        wire_form.addRow("Zero da peça (Z)", self.wire_zero_z_spin)
        wire_form.addRow("Plano do guia superior", self.wire_guide_upper_spin)
        wire_form.addRow("Plano do guia inferior", self.wire_guide_lower_spin)
        wire_hint = QtWidgets.QLabel(
            "O fio é desenhado entre os planos dos guias; o zero e a espessura definem os planos superior e inferior da peça."
        )
        wire_hint.setObjectName("Muted")
        wire_hint.setWordWrap(True)
        wire_form.addRow(wire_hint)
        self.wire_group.setLayout(wire_form)
        form.addRow(self.wire_group)

        self.notes_edit = QtWidgets.QPlainTextEdit()
        self.notes_edit.setFixedHeight(48)
        self.notes_edit.setPlaceholderText("Observações do setup")
        self.notes_edit.setTabChangesFocus(True)
        self.notes_edit.textChanged.connect(self._on_changed)
        form.addRow("Notas", self.notes_edit)

        layout.addLayout(form)
        layout.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        self._setup_scroll = scroll
        self.tabs.addTab(scroll, "Setup")

    def _build_stock_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        form_top = QtWidgets.QFormLayout()
        form_top.setContentsMargins(0, 0, 0, 0)
        self.stock_mode_combo = QtWidgets.QComboBox()
        for key, label in STOCK_MODE_LABELS.items():
            self.stock_mode_combo.addItem(label, key)
        self.stock_mode_combo.currentIndexChanged.connect(self._on_stock_mode_changed)
        form_top.addRow("Modo do estoque", self.stock_mode_combo)
        layout.addLayout(form_top)

        # Caixa em tamanho fixo
        self.fixed_group = QtWidgets.QGroupBox("Dimensões da caixa (mm)")
        fixed_form = self._new_form()
        fixed_form.setContentsMargins(8, 12, 8, 8)
        self.length_spin = self._spin(0.01, 100000.0, 2, 1.0)
        self.width_spin = self._spin(0.01, 100000.0, 2, 1.0)
        self.height_spin = self._spin(0.01, 100000.0, 2, 1.0)
        fixed_form.addRow("Comprimento X", self.length_spin)
        fixed_form.addRow("Largura Y", self.width_spin)
        fixed_form.addRow("Altura Z", self.height_spin)
        self.fixed_group.setLayout(fixed_form)
        layout.addWidget(self.fixed_group)

        # Caixa relativa ao modelo
        self.relative_group = QtWidgets.QGroupBox("Folgas em relação ao modelo (mm)")
        relative_form = self._new_form()
        relative_form.setContentsMargins(8, 12, 8, 8)
        self.model_info_label = QtWidgets.QLabel("Selecione um modelo na aba Setup.")
        self.model_info_label.setObjectName("Muted")
        self.model_info_label.setWordWrap(True)
        relative_form.addRow("Modelo", self.model_info_label)
        self.side_offset_spin = self._spin(0.0, 10000.0, 2, 0.5)
        self.top_offset_spin = self._spin(0.0, 10000.0, 2, 0.5)
        self.bottom_offset_spin = self._spin(0.0, 10000.0, 2, 0.5)
        relative_form.addRow("Folga lateral", self.side_offset_spin)
        relative_form.addRow("Folga superior", self.top_offset_spin)
        relative_form.addRow("Folga inferior", self.bottom_offset_spin)
        self.computed_dims_label = QtWidgets.QLabel("—")
        relative_form.addRow("Estoque calculado", self.computed_dims_label)
        self.relative_group.setLayout(relative_form)
        layout.addWidget(self.relative_group)

        # Cilindro (torno)
        self.cylinder_group = QtWidgets.QGroupBox("Dimensões do cilindro (mm)")
        cyl_form = self._new_form()
        cyl_form.setContentsMargins(8, 12, 8, 8)
        self.cylinder_diameter_spin = self._spin(0.01, 100000.0, 2, 1.0)
        self.cylinder_length_spin = self._spin(0.01, 100000.0, 2, 1.0)
        cyl_form.addRow("Diâmetro", self.cylinder_diameter_spin)
        cyl_form.addRow("Comprimento (eixo Z)", self.cylinder_length_spin)
        cyl_hint = QtWidgets.QLabel("O comprimento inclui a sobra para fixação no chuck (ex.: offset além da face frontal do modelo).")
        cyl_hint.setObjectName("Muted")
        cyl_hint.setWordWrap(True)
        cyl_form.addRow(cyl_hint)
        self.cylinder_group.setLayout(cyl_form)
        layout.addWidget(self.cylinder_group)

        # Bruto a partir de um corpo sólido (peça pré-usinada, fundido, forjado…)
        self.solid_group = QtWidgets.QGroupBox("Corpo sólido do bruto")
        solid_form = self._new_form()
        solid_form.setContentsMargins(8, 12, 8, 8)
        self.stock_object_combo = QtWidgets.QComboBox()
        self.stock_object_combo.currentIndexChanged.connect(self._on_changed)
        stock_row = QtWidgets.QHBoxLayout()
        stock_row.addWidget(self.stock_object_combo, 1)
        self.stock_object_pick_btn = QtWidgets.QPushButton("Selecionar no modelo…")
        self.stock_object_pick_btn.setToolTip("Clique no corpo do bruto na vista 3D.")
        self.stock_object_pick_btn.clicked.connect(lambda: self._request_object_pick("stock_body"))
        stock_row.addWidget(self.stock_object_pick_btn)
        solid_form.addRow("Corpo", stock_row)
        solid_hint = QtWidgets.QLabel(
            "Use um corpo modelado como bruto (fundido, forjado, peça já usinada). A simulação parte da forma "
            "real; topo e fundo do bruto vêm do corpo. O corpo deve envolver o modelo."
        )
        solid_hint.setObjectName("Muted")
        solid_hint.setWordWrap(True)
        solid_form.addRow(solid_hint)
        self.solid_group.setLayout(solid_form)
        layout.addWidget(self.solid_group)

        self.round_up_spin = self._spin(0.0, 1000.0, 2, 0.5)
        self.round_up_spin.setToolTip("Arredonda cada medida da caixa para cima até um múltiplo deste valor. 0 = não arredondar.")
        round_form = QtWidgets.QFormLayout()
        round_form.setContentsMargins(0, 0, 0, 0)
        round_form.addRow("Arredondar para cima até (mm)", self.round_up_spin)
        layout.addLayout(round_form)
        self._build_fixtures_group(layout)
        layout.addStretch(1)
        self.tabs.addTab(page, "Estoque")

    # ------------------------------------------------------------ fixações
    FIXTURE_COLUMNS = ["Objeto", "Topo Z (mm)", "Offset lateral", "Offset Z"]

    def _build_fixtures_group(self, layout: Any) -> None:
        self.fixtures_group = QtWidgets.QGroupBox("Fixações (as operações de fresa não usinam nestas regiões)")
        lay = QtWidgets.QVBoxLayout(self.fixtures_group)
        fx_hint = QtWidgets.QLabel(
            "Cada linha é uma fixação (adicione quantas precisar). Use \"Selecionar corpos\" para clicar nas "
            "morsas/grampos na vista 3D (vários de uma vez) ou \"Selecionar contorno\" para clicar nas arestas "
            "ou numa face que delimitam a fixação."
        )
        fx_hint.setObjectName("Muted")
        fx_hint.setWordWrap(True)
        lay.addWidget(fx_hint)
        self.fixtures_table = QtWidgets.QTableWidget(0, len(self.FIXTURE_COLUMNS))
        self.fixtures_table.setHorizontalHeaderLabels(self.FIXTURE_COLUMNS)
        self.fixtures_table.verticalHeader().setVisible(False)
        self.fixtures_table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        self.fixtures_table.setMinimumHeight(110)
        self.fixtures_table.setToolTip(
            "Corpo modelado (morsa, grampo) ou contorno fechado (sketch). Topo Z vazio = topo do objeto. "
            "A ferramenta fica a pelo menos 'offset lateral' da fixação e passa 'offset Z' acima dela."
        )
        lay.addWidget(self.fixtures_table)
        row = QtWidgets.QHBoxLayout()
        self.fixture_add_btn = QtWidgets.QPushButton("Adicionar fixação")
        self.fixture_add_btn.clicked.connect(lambda: self._add_fixture_row(None))
        self.fixture_del_btn = QtWidgets.QPushButton("Remover")
        self.fixture_del_btn.clicked.connect(self._remove_fixture_row)
        self.fixture_pick_btn = QtWidgets.QPushButton("Selecionar corpos…")
        self.fixture_pick_btn.setToolTip("Clique nos corpos das fixações na vista 3D; cada corpo vira uma linha.")
        self.fixture_pick_btn.clicked.connect(lambda: self._request_object_pick("fixture_objects"))
        self.fixture_contour_btn = QtWidgets.QPushButton("Selecionar contorno…")
        self.fixture_contour_btn.setToolTip(
            "Clique nas arestas de um contorno fechado ou em faces (contorno externo) na vista 3D.")
        self.fixture_contour_btn.clicked.connect(lambda: self._request_object_pick("fixture_contour"))
        row.addWidget(self.fixture_pick_btn)
        row.addWidget(self.fixture_contour_btn)
        row.addWidget(self.fixture_add_btn)
        row.addWidget(self.fixture_del_btn)
        row.addStretch(1)
        lay.addLayout(row)
        layout.addWidget(self.fixtures_group)

    def _fixture_candidates(self) -> list[tuple[str, str]]:
        out = []
        for obj in getattr(self._doc, "Objects", []) or []:
            shape = getattr(obj, "Shape", None)
            if shape is None or str(getattr(obj, "TypeId", "")).startswith("App::"):
                continue
            try:
                if shape.isNull() or not (shape.Solids or any(w.isClosed() for w in shape.Wires)):
                    continue
            except Exception:
                continue
            if getattr(getattr(obj, "Proxy", None), "Type", "").startswith("Fcam::"):
                continue
            out.append((obj.Name, str(getattr(obj, "Label", obj.Name))))
        return out

    def _add_fixture_row(self, item: dict[str, Any] | None) -> None:
        item = item or {}
        t = self.fixtures_table
        r = t.rowCount()
        t.insertRow(r)
        combo = QtWidgets.QComboBox()
        for name, label in self._fixture_candidates():
            combo.addItem(label, name)
        if item.get("refs"):
            obj = self._doc.getObject(str(item.get("object", ""))) if self._doc is not None else None
            label = str(getattr(obj, "Label", item.get("object", "")))
            subs = ", ".join(sub for _o, sub in item["refs"][:4]) + ("…" if len(item["refs"]) > 4 else "")
            combo.insertItem(0, f"Contorno: {label} · {subs}",
                             "refs:" + json.dumps({"object": item.get("object"), "refs": item["refs"]}))
            combo.setCurrentIndex(0)
        elif item.get("object"):
            idx = combo.findData(item["object"])
            if idx < 0:
                combo.addItem(f"{item['object']} (não encontrado)", item["object"])
                idx = combo.count() - 1
            combo.setCurrentIndex(idx)
        combo.currentIndexChanged.connect(self._on_changed)
        t.setCellWidget(r, 0, combo)
        top = item.get("top")
        t.setItem(r, 1, QtWidgets.QTableWidgetItem("" if top in (None, "") else f"{float(top):g}"))
        for col, key, default in ((2, "side_offset", 2.0), (3, "z_offset", 2.0)):
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(0.0, 500.0)
            spin.setDecimals(2)
            spin.setSuffix(" mm")
            spin.setValue(float(item.get(key, default)))
            spin.valueChanged.connect(self._on_changed)
            t.setCellWidget(r, col, spin)
        self._on_changed()

    def _remove_fixture_row(self) -> None:
        r = self.fixtures_table.currentRow()
        if r < 0:
            r = self.fixtures_table.rowCount() - 1
        if r >= 0:
            self.fixtures_table.removeRow(r)
            self._on_changed()

    def _collect_fixtures(self) -> list[dict[str, Any]]:
        out = []
        t = self.fixtures_table
        for r in range(t.rowCount()):
            combo = t.cellWidget(r, 0)
            name = str(combo.currentData() or "") if combo is not None else ""
            if not name:
                continue
            refs: list[list[str]] = []
            if name.startswith("refs:"):
                try:
                    data = json.loads(name[5:])
                    name, refs = str(data.get("object") or ""), [list(r) for r in data.get("refs") or []]
                except Exception:
                    continue
            txt = (t.item(r, 1).text() if t.item(r, 1) is not None else "").strip().replace(",", ".")
            try:
                top = float(txt) if txt else None
            except ValueError:
                top = None
            out.append({"name": combo.currentText(), "object": name, "top": top,
                        "side_offset": float(t.cellWidget(r, 2).value()),
                        "z_offset": float(t.cellWidget(r, 3).value()), "enabled": True})
            if refs:
                out[-1]["refs"] = refs
        return out

    # ------------------------------------------------- seleção por clique
    def _request_object_pick(self, kind: str) -> None:
        if self.isModal() and self._gui is not None and hasattr(self._gui, "getMainWindow"):
            self._pending_pick = (kind, None)
            self.done(2)
            return
        self.status_label.setText("Seleção no modelo disponível na interface gráfica.")

    def _run_object_pick(self, kind: str) -> None:
        if kind == "stock_body":
            res = pick_multi_nonmodal(self._doc, self._gui, mode="objects", single=True,
                                      title="Corpo do bruto",
                                      hint="Clique no corpo sólido que é o bruto e depois em Concluir seleção.")
            self._apply_stock_pick(res)
        elif kind == "fixture_objects":
            self._apply_fixture_pick(pick_multi_nonmodal(self._doc, self._gui, mode="objects",
                                                         title="Fixações (corpos)"))
        else:
            self._apply_fixture_pick(pick_multi_nonmodal(self._doc, self._gui, mode="contour",
                                                         title="Fixação (contorno)"))
        self._clear_viewport_selection()

    def _apply_stock_pick(self, res: dict[str, Any] | None) -> None:
        if not res or not res.get("objects"):
            return
        name = str(res["objects"][0])
        combo = self.stock_object_combo
        idx = combo.findData(name)
        if idx < 0:
            obj = self._doc.getObject(name) if self._doc is not None else None
            if obj is None or not getattr(getattr(obj, "Shape", None), "Solids", None):
                _uimsg.information(self, "Corpo do bruto", "O objeto escolhido não é um sólido.")
                return
            self._model_objects[name] = obj
            combo.addItem(str(getattr(obj, "Label", name)), name)
            idx = combo.count() - 1
        combo.setCurrentIndex(idx)
        self._on_changed()

    def _apply_fixture_pick(self, res: dict[str, Any] | None) -> None:
        if not res:
            return
        if res.get("refs"):
            refs = [list(r) for r in res["refs"]]
            self._add_fixture_row({"object": refs[0][0], "refs": refs})
            return
        existing = {str(it["object"]) for it in self._collect_fixtures() if not it.get("refs")}
        for name in res.get("objects") or []:
            if str(name) not in existing:
                self._add_fixture_row({"object": str(name)})

    def _load_fixtures(self) -> None:
        self.fixtures_table.setRowCount(0)
        if self._setup is None:
            return
        try:
            from .toolpath.fixtures import load_fixtures
            for item in load_fixtures(self._setup):
                self._add_fixture_row(item)
        except Exception:
            pass

    def _build_heights_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        form = self._new_form()
        for key in ("clearance", "retract", "feed", "top", "bottom"):
            row = QtWidgets.QHBoxLayout()
            row.setSpacing(6)
            ref_combo = QtWidgets.QComboBox()
            for ref in op.HEIGHT_REFERENCES[key]:
                ref_combo.addItem(op.REFERENCE_LABELS[ref], ref)
            ref_combo.currentIndexChanged.connect(lambda _i, k=key: self._on_height_combo_changed(k))
            offset_spin = self._spin(-100000.0, 100000.0, 2, 0.5)
            offset_spin.setMinimumWidth(118)
            z_label = QtWidgets.QLabel("Z = — mm")
            z_label.setMinimumWidth(92)
            z_label.setAlignment(QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter)
            z_label.setStyleSheet("color:#0B6FD6; font-weight:600;")
            row.addWidget(ref_combo, 1)
            row.addWidget(offset_spin)
            row.addWidget(z_label)
            form.addRow(op.HEIGHT_LABELS[key], row)
            self._setup_height_widgets[key] = {"from": ref_combo, "offset": offset_spin, "z": z_label}
        layout.addLayout(form)
        hint = QtWidgets.QLabel(
            "Estas são as alturas padrão do setup, usadas por todas as operações que não tiverem valor próprio. "
            "Na operação, alterar uma altura cria uma exceção só para aquela operação; o restante continua seguindo o setup. "
            "O plano de clearance é absoluto em Z; as demais alturas partem do estoque ou do modelo."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        hint.setContentsMargins(12, 4, 12, 8)
        layout.addWidget(hint)
        layout.addStretch(1)
        self.tabs.addTab(page, "Alturas")

    def _build_post_tab(self) -> None:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        form = self._new_form()
        self.program_number_spin = QtWidgets.QSpinBox()
        self.program_number_spin.setRange(1, 9999)
        self.program_number_spin.setKeyboardTracking(False)
        self.program_number_spin.valueChanged.connect(self._on_changed)
        form.addRow("Número do programa", self.program_number_spin)
        self.program_comment_edit = self._line_edit("Ex.: Setup 1 — face superior")
        self.program_comment_edit.textChanged.connect(self._on_changed)
        form.addRow("Comentário do programa", self.program_comment_edit)
        self.program_unit_combo = QtWidgets.QComboBox()
        self.program_unit_combo.addItem("Milímetros (G21)", "mm")
        self.program_unit_combo.addItem("Polegadas (G20)", "in")
        form.addRow("Unidade do programa", self.program_unit_combo)
        self.post_combo = QtWidgets.QComboBox()
        self.post_combo.currentIndexChanged.connect(self._on_post_changed)
        post_row = QtWidgets.QHBoxLayout()
        post_row.addWidget(self.post_combo, 1)
        self.post_manage_btn = QtWidgets.QPushButton("Gerenciar…")
        self.post_manage_btn.setToolTip("Abrir o gerenciador de pós-processadores (por máquina e fabricante).")
        self.post_manage_btn.clicked.connect(self._on_manage_posts)
        post_row.addWidget(self.post_manage_btn)
        form.addRow("Pós-processador", post_row)
        self.post_info_label = QtWidgets.QLabel("")
        self.post_info_label.setObjectName("Muted")
        self.post_info_label.setWordWrap(True)
        form.addRow(self.post_info_label)
        hint = QtWidgets.QLabel("Os dados do programa ficam guardados no setup e são usados no diálogo de pós-processamento e no G-code.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        form.addRow(hint)
        self._refresh_post_choices()
        layout.addLayout(form)
        layout.addStretch(1)
        self.tabs.addTab(page, "Pós-processamento")

    def _on_manage_posts(self) -> None:
        current = str(self.post_combo.currentData() or "fanuc")
        try:
            from .post_manager import open_post_manager
            open_post_manager(self)
        except Exception as exc:
            _uimsg.warning(self, "Pós-processadores", str(exc))
        self._refresh_post_choices(current)

    def _refresh_post_choices(self, selected: str | None = None) -> None:
        if not hasattr(self, "post_combo"):
            return
        op_type = str(self.op_type_combo.currentData() or "Milling") if hasattr(self, "op_type_combo") else "Milling"
        choices = postprof.choices_for_operation_type(op_type)
        current = selected if selected not in (None, "") else getattr(self, "_post_value", "") or str(self.post_combo.currentData() or "fanuc")
        self.post_combo.blockSignals(True)
        self.post_combo.clear()
        for pid, label in choices:
            self.post_combo.addItem(label, pid)
        idx = self.post_combo.findData(current)
        if idx < 0:
            idx = 0
        self.post_combo.setCurrentIndex(idx)
        self.post_combo.blockSignals(False)
        self._update_post_info()

    def _update_post_info(self) -> None:
        if not hasattr(self, "post_info_label"):
            return
        pid = str(self.post_combo.currentData() or "fanuc")
        try:
            prof = postprof.get_profile(pid)
            families = {"milling": "fresamento", "turning": "torneamento", "wire": "fio"}
            fams = ", ".join(families.get(f, f) for f in (prof.get("families") or ()))
            units = ", ".join(prof.get("units") or ())
            self.post_info_label.setText(
                f"{prof.get('description', '')} Famílias: {fams}. Unidades: {units}."
            )
        except Exception:
            self.post_info_label.setText("")

    def _on_post_changed(self, *_args: Any) -> None:
        self._update_post_info()
        self._on_changed()

    # ============================================================ carga
    def _load_initial(self, *, default_model: Any | None, default_stock: tuple[float, float, float] | None) -> None:
        self._model_objects = {}
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItem("Nenhum", "")
        for obj, label in _model_candidates(self._doc):
            self._model_objects[obj.Name] = obj
            self.model_combo.addItem(label, obj.Name)
        self.model_combo.blockSignals(False)
        self.stock_object_combo.blockSignals(True)
        self.stock_object_combo.clear()
        self.stock_object_combo.addItem("Nenhum", "")
        for name, obj in self._model_objects.items():
            self.stock_object_combo.addItem(str(getattr(obj, "Label", name)), name)
        current_stock = getattr(self._setup, "StockObject", None) if self._setup is not None else None
        if current_stock is not None:
            self.stock_object_combo.setCurrentIndex(max(0, self.stock_object_combo.findData(current_stock.Name)))
        self.stock_object_combo.blockSignals(False)
        self._load_fixtures()

        setup = self._setup
        if setup is None:
            self.name_edit.setText(camdoc._unique_numbered_label(self._doc, "Setup"))
            # Sem seleção explícita, mas com um único corpo/peça no documento,
            # ele já vem escolhido como modelo (ex.: Body de um Part Design).
            if default_model is None and len(self._model_objects) == 1:
                default_model = next(iter(self._model_objects.values()))
            model = default_model
            if model is not None and hasattr(model, "Shape"):
                try:
                    box = model.Shape.BoundBox
                    derived_stock = (box.XLength + 4.0, box.YLength + 4.0, box.ZLength + 2.0)
                except Exception:
                    derived_stock = None
            else:
                derived_stock = None
            stock = default_stock or derived_stock or (100.0, 100.0, 20.0)
            values = {
                "op_type": str(self._default_operation_type or "Milling"), "machine": "", "fixture": "", "wcs_name": "G54",
                "wcs": (0.0, 0.0, 0.0), "notes": "", "stock_mode": "FixedBox",
                "length": stock[0], "width": stock[1], "height": stock[2],
                "diameter": max(stock[0], stock[1]), "round_up": 0.0,
                "side": 2.0, "top": 1.0, "bottom": 1.0, "safe_z": 10.0, "safe_x": 0.0, "face_offset": 0.0, "chuck": 0.0,
                "wire_thickness": 20.0, "wire_zero_z": 0.0, "wire_guide_upper": 30.0, "wire_guide_lower": -25.0,
                "program": 1001,
                "program_unit": "mm",
                "comment": self.name_edit.text(),
                "tolerance_finish": 0.01,
                "tolerance_rough": 0.03,
            }
        else:
            model = setup.Model
            stock_mode = str(getattr(setup, "StockMode", "FixedBox") or "FixedBox")
            if stock_mode not in STOCK_MODE_LABELS:
                stock_mode = "Cylinder" if str(setup.StockType) == "Cylinder" else "FixedBox"
            values = {
                "op_type": str(getattr(setup, "OperationType", "Milling") or "Milling"),
                "machine": str(getattr(setup, "Machine", "") or ""),
                "fixture": str(getattr(setup, "Fixture", "") or ""),
                "wcs_name": str(getattr(setup, "WCSName", "G54") or "G54"),
                "wcs": (float(setup.WCSOrigin.x), float(setup.WCSOrigin.y), float(setup.WCSOrigin.z)),
                "post": str(getattr(setup, "PostProcessor", "fanuc") or "fanuc"),
                "notes": str(getattr(setup, "Notes", "") or ""),
                "stock_mode": stock_mode,
                "length": float(setup.StockLength), "width": float(setup.StockWidth),
                "height": float(setup.StockHeight), "diameter": float(setup.StockDiameter),
                "round_up": float(getattr(setup, "StockRoundUp", 0.0) or 0.0),
                "side": float(getattr(setup, "StockSideOffset", 2.0) or 0.0),
                "top": float(getattr(setup, "StockTopOffset", 1.0) or 0.0),
                "bottom": float(getattr(setup, "StockBottomOffset", 1.0) or 0.0),
                "safe_z": float(getattr(setup, "SafeZ", 10.0) or 0.0),
                "safe_x": float(getattr(setup, "SafeX", 0.0) or 0.0),
                "face_offset": float(getattr(setup, "StockFaceOffset", 0.0) or 0.0),
                "chuck": float(getattr(setup, "ChuckPlane", 0.0) or 0.0),
                "wire_thickness": float(getattr(setup, "WireThickness", 20.0) or 20.0),
                "wire_zero_z": float(getattr(setup, "WireZeroZ", 0.0) or 0.0),
                "wire_guide_upper": float(getattr(setup, "WireGuideUpperZ", 30.0)),
                "wire_guide_lower": float(getattr(setup, "WireGuideLowerZ", -25.0)),
                "program": int(program_options_from_setup(setup)["program_number"]),
                "program_unit": str(program_options_from_setup(setup)["unit"]),
                "comment": str(program_options_from_setup(setup)["comment"]),
                "tolerance_finish": op.setup_tolerances(setup)[0],
                "tolerance_rough": op.setup_tolerances(setup)[1],
            }
            self._post_value = values.get("post", "fanuc")
            self.name_edit.setText(setup.Label)
        if model is not None:
            idx = self.model_combo.findData(model.Name)
            if idx >= 0:
                self.model_combo.setCurrentIndex(idx)
        self.op_type_combo.setCurrentIndex(max(0, self.op_type_combo.findData(values["op_type"])))
        self._post_value = str(values.get("post", "fanuc") or "fanuc")
        self._refresh_post_choices(self._post_value)
        self.machine_edit.setText(values["machine"])
        self.fixture_edit.setText(values["fixture"])
        self.wcs_name_combo.setCurrentText(values["wcs_name"])
        self.wcs_x.setValue(values["wcs"][0])
        self.wcs_y.setValue(values["wcs"][1])
        self.wcs_z.setValue(values["wcs"][2])
        try:
            _rot = getattr(self._setup, "WCSRotation", None) if self._setup is not None else None
            _eu = _rot.toEuler() if _rot is not None else (0.0, 0.0, 0.0)
            self.wcs_rz.setValue(float(_eu[0]))
            self.wcs_ry.setValue(float(_eu[1]))
            self.wcs_rx.setValue(float(_eu[2]))
        except Exception:
            self.wcs_rx.setValue(0.0); self.wcs_ry.setValue(0.0); self.wcs_rz.setValue(0.0)
        self.notes_edit.setPlainText(values["notes"])
        self.safe_z_spin.setValue(values["safe_z"])
        self.safe_x_spin.setValue(values.get("safe_x", 0.0))
        self.face_offset_spin.setValue(values.get("face_offset", 0.0))
        self.chuck_plane_spin.setValue(values["chuck"])
        self.wire_thickness_spin.setValue(values.get("wire_thickness", 20.0))
        self.wire_zero_z_spin.setValue(values.get("wire_zero_z", 0.0))
        self.wire_guide_upper_spin.setValue(values.get("wire_guide_upper", 30.0))
        self.wire_guide_lower_spin.setValue(values.get("wire_guide_lower", -25.0))
        self.stock_mode_combo.setCurrentIndex(max(0, self.stock_mode_combo.findData(values["stock_mode"])))
        self.length_spin.setValue(values["length"])
        self.width_spin.setValue(values["width"])
        self.height_spin.setValue(values["height"])
        self.cylinder_diameter_spin.setValue(values["diameter"])
        self.cylinder_length_spin.setValue(values["length"])
        self.round_up_spin.setValue(values["round_up"])
        self.side_offset_spin.setValue(values["side"])
        self.top_offset_spin.setValue(values["top"])
        self.bottom_offset_spin.setValue(values["bottom"])
        self.program_number_spin.setValue(values["program"])
        self.program_comment_edit.setText(values["comment"] or self.name_edit.text())
        unit_idx = self.program_unit_combo.findData(values.get("program_unit", "mm"))
        if unit_idx >= 0:
            self.program_unit_combo.setCurrentIndex(unit_idx)
        self.tolerance_finish_spin.setValue(values.get("tolerance_finish", 0.01))
        self.tolerance_rough_spin.setValue(values.get("tolerance_rough", 0.03))
        self._setup_height_faces = {}
        self._apply_setup_height_specs(op.heights_from_setup(self._setup))
        self._origin_key = "custom"
        self._detect_origin = True
        self._on_op_type_changed()
        self._on_stock_mode_changed()

    # ============================================================ eventos
    def _current_model(self) -> Any | None:
        name = self.model_combo.currentData()
        return self._model_objects.get(str(name or ""))

    def _on_model_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        self._on_changed()

    def _on_op_type_changed(self, *_args: Any) -> None:
        op_type = str(self.op_type_combo.currentData() or "Milling")
        if hasattr(self, "post_combo") and not self._loading:
            current_post = str(self.post_combo.currentData() or "fanuc")
            if postprof.profile_supports_setup(postprof.all_profiles().get(current_post, postprof.PROFILES["fanuc"]), op_type):
                self._refresh_post_choices(current_post)
            else:
                self._refresh_post_choices("fanuc")
        is_turning = op_type in ("Turning", "MillTurn")
        self.turning_group.setVisible(is_turning)
        self.wire_group.setVisible(op_type == "Wire")
        if not self._loading:
            mode = str(self.stock_mode_combo.currentData())
            if is_turning and mode != "Cylinder":
                self.stock_mode_combo.setCurrentIndex(max(0, self.stock_mode_combo.findData("Cylinder")))
            elif not is_turning and mode == "Cylinder":
                self.stock_mode_combo.setCurrentIndex(max(0, self.stock_mode_combo.findData("FixedBox")))
        self._on_changed()

    def _on_stock_mode_changed(self, *_args: Any) -> None:
        mode = str(self.stock_mode_combo.currentData() or "FixedBox")
        self.fixed_group.setVisible(mode == "FixedBox")
        self.relative_group.setVisible(mode == "RelativeBox")
        self.cylinder_group.setVisible(mode == "Cylinder")
        self.solid_group.setVisible(mode == "Solid")
        self.round_up_spin.setEnabled(mode in ("FixedBox", "RelativeBox"))
        self._on_changed()

    def _compute_stock(self) -> dict[str, Any]:
        mode = str(self.stock_mode_combo.currentData() or "FixedBox")
        round_up = float(self.round_up_spin.value())
        warnings: list[str] = []
        if mode == "RelativeBox":
            model = self._current_model()
            if model is None:
                self.model_info_label.setText("Selecione um modelo na aba Setup para calcular o estoque relativo.")
                return {"mode": mode, "valid": False, "warnings": ["Selecione um modelo na aba Setup para usar o estoque relativo."]}
            box = model.Shape.BoundBox
            length = _round_up(box.XLength + 2.0 * float(self.side_offset_spin.value()), round_up)
            width = _round_up(box.YLength + 2.0 * float(self.side_offset_spin.value()), round_up)
            height = _round_up(box.ZLength + float(self.top_offset_spin.value()) + float(self.bottom_offset_spin.value()), round_up)
            self.model_info_label.setText(
                f"{model.Label}: {box.XLength:.2f} × {box.YLength:.2f} × {box.ZLength:.2f} mm"
            )
            self.computed_dims_label.setText(f"{length:.2f} × {width:.2f} × {height:.2f} mm")
            return {"mode": mode, "valid": length > 0 and width > 0 and height > 0, "length": length,
                    "width": width, "height": height, "diameter": 0.0, "round_up": round_up, "warnings": warnings}
        if mode == "Solid":
            sobj = self._model_objects.get(str(self.stock_object_combo.currentData() or ""))
            if sobj is None or getattr(sobj, "Shape", None) is None or not sobj.Shape.Solids:
                return {"mode": mode, "valid": False,
                        "warnings": ["Escolha um corpo sólido para o bruto."]}
            sb = sobj.Shape.BoundBox
            model = self._current_model()
            if model is not None and not sb.isInside(model.Shape.BoundBox):
                warnings.append("O corpo do bruto não envolve totalmente o modelo.")
            self.computed_dims_label.setText(f"{sb.XLength:.2f} × {sb.YLength:.2f} × {sb.ZLength:.2f} mm")
            return {"mode": mode, "valid": True, "length": sb.XLength, "width": sb.YLength,
                    "height": sb.ZLength, "diameter": 0.0, "round_up": 0.0, "warnings": warnings,
                    "stock_object": sobj}
        if mode == "Cylinder":
            diameter = float(self.cylinder_diameter_spin.value())
            length = float(self.cylinder_length_spin.value())
            if round_up > 0.0:
                diameter = _round_up(diameter, round_up)
                length = _round_up(length, round_up)
            return {"mode": mode, "valid": diameter > 0 and length > 0, "length": length, "width": diameter,
                    "height": length, "diameter": diameter, "round_up": round_up, "warnings": warnings}
        length = _round_up(float(self.length_spin.value()), round_up)
        width = _round_up(float(self.width_spin.value()), round_up)
        height = _round_up(float(self.height_spin.value()), round_up)
        return {"mode": mode, "valid": length > 0 and width > 0 and height > 0, "length": length,
                "width": width, "height": height, "diameter": 0.0, "round_up": round_up, "warnings": warnings}

    # ------------------------------------------------- pontos de origem do WCS
    def _current_points(self, stock: dict[str, Any]) -> list[dict[str, Any]]:
        mode = "Cylinder" if stock.get("mode") == "Cylinder" else "FixedBox"
        return stock_points(
            mode,
            float(stock.get("length", 100.0) or 100.0),
            float(stock.get("width", 100.0) or 100.0),
            float(stock.get("height", 20.0) or 20.0),
            float(stock.get("diameter", 0.0) or 0.0),
        )

    def _set_origin_spins(self, point: tuple[float, float, float]) -> None:
        self._syncing_origin = True
        try:
            for spin, value in zip((self.wcs_x, self.wcs_y, self.wcs_z), point):
                spin.setValue(float(value))
        finally:
            self._syncing_origin = False

    def _sync_origin_combo(self, stock: dict[str, Any]) -> list[dict[str, Any]]:
        points = self._current_points(stock)
        keys = [str(p["key"]) for p in points]
        combo = self.origin_point_combo
        self._syncing_origin = True
        try:
            current_keys = [str(combo.itemData(i)) for i in range(combo.count())]
            if current_keys != keys or [combo.itemText(i) for i in range(combo.count())] != [p["label"] for p in points]:
                combo.clear()
                for item in points:
                    combo.addItem(str(item["label"]), str(item["key"]))
            xyz = (float(self.wcs_x.value()), float(self.wcs_y.value()), float(self.wcs_z.value()))
            if self._detect_origin:
                self._origin_key = find_origin_key(points, xyz)
                self._detect_origin = False
            if self._origin_key not in keys:
                self._origin_key = "custom"
            if self._origin_key != "custom":
                point = next((p["point"] for p in points if p["key"] == self._origin_key), None)
                if point is not None:
                    for spin, value in zip((self.wcs_x, self.wcs_y, self.wcs_z), point):
                        spin.blockSignals(True)
                        spin.setValue(float(value))
                        spin.blockSignals(False)
            idx = combo.findData(self._origin_key)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
        finally:
            self._syncing_origin = False
        return points

    def _select_origin_key(self, key: str, stock: dict[str, Any] | None = None) -> None:
        stock = stock or self._compute_stock()
        points = self._current_points(stock)
        point = next((p["point"] for p in points if p["key"] == key), None)
        if point is None:
            return
        self._origin_key = key
        self._set_origin_spins(point)
        self._syncing_origin = True
        try:
            idx = self.origin_point_combo.findData(key)
            if idx >= 0:
                self.origin_point_combo.setCurrentIndex(idx)
        finally:
            self._syncing_origin = False
        self._on_changed()

    def _on_origin_combo_changed(self, *_args: Any) -> None:
        if self._loading or self._syncing_origin:
            return
        key = str(self.origin_point_combo.currentData() or "custom")
        if key == "custom":
            self._origin_key = "custom"
            self._on_changed()
            return
        self._select_origin_key(key)

    def _on_origin_spin_changed(self, *_args: Any) -> None:
        if self._loading or self._syncing_origin:
            return
        self._origin_key = "custom"
        self._syncing_origin = True
        try:
            idx = self.origin_point_combo.findData("custom")
            if idx >= 0:
                self.origin_point_combo.setCurrentIndex(idx)
        finally:
            self._syncing_origin = False
        self._on_changed()

    def _on_preview_point_clicked(self, key: str) -> None:
        if self._loading:
            return
        self._select_origin_key(key)

    def _get_part_mesh(self) -> dict[str, Any] | None:
        """Malha triangulada do modelo para a miniatura (com cache por objeto)."""
        model = self._current_model()
        if model is None:
            return None
        name = str(getattr(model, "Name", ""))
        if name in self._mesh_cache:
            return self._mesh_cache[name]
        mesh: dict[str, Any] | None = None
        try:
            shape = getattr(model, "Shape", None)
            if shape is not None and not shape.isNull():
                box = shape.BoundBox
                diag = max(1e-6, math.sqrt(box.XLength ** 2 + box.YLength ** 2 + box.ZLength ** 2))
                last = None
                for factor in (0.002, 0.004, 0.008, 0.016, 0.03, 0.05):
                    verts, facets = shape.tessellate(diag * factor)
                    if not facets:
                        continue
                    last = (verts, facets)
                    if len(facets) <= 4000:
                        break
                if last is not None:
                    verts, facets = last
                    if len(facets) > 9000:
                        facets = facets[:9000]
                    mesh = {
                        "bbox": (box.XMin, box.XMax, box.YMin, box.YMax, box.ZMin, box.ZMax),
                        "vertices": [(float(v.x), float(v.y), float(v.z)) for v in verts],
                        "facets": [(int(f[0]), int(f[1]), int(f[2])) for f in facets],
                    }
        except Exception:
            mesh = None
        self._mesh_cache[name] = mesh
        return mesh

    # ------------------------------------------------ alturas padrão do setup
    @staticmethod
    def _set_combo(combo: Any, value: Any) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.blockSignals(True)
            combo.setCurrentIndex(idx)
            combo.blockSignals(False)

    @staticmethod
    def _set_face_item_text(combo: Any, label: str | None) -> None:
        idx = combo.findData("face")
        if idx >= 0:
            combo.setItemText(idx, f"Face: {label}" if label else "Face selecionada…")
            combo.setItemData(idx, f"Face {label} (clique para trocar)" if label else "Clique no modelo para escolher uma face", QtCore.Qt.ToolTipRole)

    def _apply_setup_height_specs(self, specs: dict[str, Any]) -> None:
        self._syncing_setup_heights = True
        try:
            for key, widgets in self._setup_height_widgets.items():
                spec = specs.get(key, op.DEFAULT_PARAMETERS["heights"][key])
                ref_value = str(spec.get("from") or op.DEFAULT_PARAMETERS["heights"][key]["from"])
                self._set_combo(widgets["from"], ref_value)
                widgets["offset"].blockSignals(True)
                widgets["offset"].setValue(float(spec.get("offset", 0.0) or 0.0))
                widgets["offset"].blockSignals(False)
                if ref_value == "face" and isinstance(spec.get("face_ref"), (list, tuple)) and len(spec["face_ref"]) == 2:
                    ref = [str(spec["face_ref"][0]), str(spec["face_ref"][1])]
                    obj = self._doc.getObject(ref[0]) if hasattr(self._doc, "getObject") else None
                    label = f"{getattr(obj, 'Label', ref[0])} · {ref[1]}"
                    self._setup_height_faces[key] = {"ref": ref, "face_z": float(spec.get("face_z", 0.0) or 0.0), "label": label}
                    self._set_face_item_text(widgets["from"], label)
                else:
                    self._setup_height_faces.pop(key, None)
                    self._set_face_item_text(widgets["from"], None)
        finally:
            self._syncing_setup_heights = False

    def _on_height_combo_changed(self, key: str) -> None:
        if self._loading or self._syncing_setup_heights:
            return
        widgets = self._setup_height_widgets.get(key)
        if widgets is None:
            return
        if str(widgets["from"].currentData()) == "face":
            if key not in self._setup_height_faces:
                if self.isModal() and self._gui is not None and hasattr(self._gui, "getMainWindow"):
                    self._pending_pick = ("setup_height", key)
                    self.done(2)
                    return
                self.status_label.setText("Escolha uma face no viewport (disponível na interface gráfica).")
                return
            self._on_changed()
            return
        self._setup_height_faces.pop(key, None)
        self._set_face_item_text(widgets["from"], None)
        self._on_changed()

    def exec_(self) -> int:
        """Execução modal com pausa para escolher uma face no viewport."""
        while True:
            code = super().exec_()
            if code == 2 and self._pending_pick:
                _kind, key = self._pending_pick
                self._pending_pick = None
                if _kind in ("stock_body", "fixture_objects", "fixture_contour"):
                    self._run_object_pick(_kind)
                    continue
                if _kind in ("wcs_z", "wcs_x"):
                    is_z = _kind == "wcs_z"
                    res = pick_face_nonmodal(
                        self._doc, self._gui, parent=None,
                        title="Alinhar Z à face" if is_z else "Alinhar X à aresta",
                        hint=("Clique na face cuja normal será o eixo Z do WCS e conclua." if is_z
                              else "Clique na aresta que define a direção X do WCS e conclua."),
                        element="Face" if is_z else "Edge",
                    )
                    if res:
                        if is_z:
                            self._align_wcs_z_to_face_ref(list(res["ref"]))
                        else:
                            self._align_wcs_x_to_edge_ref(list(res["ref"]))
                    continue
                parent = None
                if self._gui is not None and hasattr(self._gui, "getMainWindow"):
                    try:
                        parent = self._gui.getMainWindow()
                    except Exception:
                        parent = None
                res = pick_face_nonmodal(
                    self._doc, self._gui, parent=None, title="Face para a altura",
                    hint="Clique na face do modelo que define a altura (o Z da face é usado como referência) e conclua.",
                )
                self._apply_setup_height_face(key, res)
                continue
            return code

    def _apply_setup_height_face(self, key: str, res: dict[str, Any] | None) -> None:
        """Aplica (ou cancela) a face escolhida para uma altura padrão do setup."""
        if res is None:
            self._apply_setup_height_specs(op.heights_from_setup(self._setup))
            self._on_changed()
            return
        self._setup_height_faces[key] = {
            "ref": list(res["ref"]), "face_z": float(res["z"]), "label": res.get("label", ""),
        }
        widgets = self._setup_height_widgets.get(key)
        if widgets is not None:
            self._syncing_setup_heights = True
            self._set_combo(widgets["from"], "face")
            self._set_face_item_text(widgets["from"], res.get("label", ""))
            self._syncing_setup_heights = False
        self._on_changed()

    def _collect_setup_heights(self) -> dict[str, dict[str, Any]]:
        heights: dict[str, dict[str, Any]] = {}
        for key, widgets in self._setup_height_widgets.items():
            entry = {
                "from": str(widgets["from"].currentData()),
                "offset": float(widgets["offset"].value()),
            }
            face = self._setup_height_faces.get(key)
            if entry["from"] == "face" and face is not None:
                entry["face_ref"] = list(face["ref"])
                entry["face_z"] = float(face["face_z"])
            heights[key] = entry
        return heights

    def _heights_context(self, stock: dict[str, Any]) -> dict[str, float]:
        height = float(stock.get("height", 20.0) or 20.0) if stock.get("valid", True) else 20.0
        model = self._current_model()
        shape = getattr(model, "Shape", None) if model is not None else None
        valid = False
        if shape is not None:
            try:
                if not shape.isNull() and shape.BoundBox.XLength > 0.0:
                    valid = True
            except Exception:
                valid = False
        zlen = height
        model_top_stock = 0.0
        top_stock_model = 0.0
        if valid:
            box = shape.BoundBox
            zmin, zmax = float(box.ZMin), float(box.ZMax)
            zlen = zmax - zmin
            if str(stock.get("mode")) == "RelativeBox":
                top_stock_model = zmax + float(self.top_offset_spin.value())
            else:
                top_stock_model = (zmin + zmax) / 2.0 + height / 2.0
            model_top_stock = zmax - top_stock_model
        wz = float(self.wcs_z.value())
        return {
            "clearance_plane": 0.0,
            "stock_top": -wz,
            "stock_bottom": -height - wz,
            "model_top": model_top_stock - wz,
            "model_bottom": model_top_stock - zlen - wz,
            "origin_z": top_stock_model + wz,
        }

    def _resolved_setup_heights(self, stock: dict[str, Any]) -> dict[str, float]:
        ctx = self._heights_context(stock)
        specs = self._collect_setup_heights()
        return {key: op.resolve_height(specs[key], ctx) for key in specs}

    def _refresh_setup_heights(self, stock: dict[str, Any]) -> None:
        if not self._setup_height_widgets:
            return
        try:
            resolved = self._resolved_setup_heights(stock)
        except Exception:
            resolved = {}
        for key, widgets in self._setup_height_widgets.items():
            if key in resolved:
                widgets["z"].setText(f"Z = {resolved[key]:.2f} mm")
            else:
                widgets["z"].setText("Z = — mm")

    def _wcs_axes_tuples(self) -> tuple[tuple[float, float, float], ...]:
        try:
            rot = self._wcs_rotation()
            out = []
            for v in (App.Vector(1, 0, 0), App.Vector(0, 1, 0), App.Vector(0, 0, 1)):
                w = rot.multVec(v)
                out.append((float(w.x), float(w.y), float(w.z)))
            return tuple(out)
        except Exception:
            return ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))

    def _wcs_rotation(self) -> Any:
        return App.Rotation(float(self.wcs_rz.value()), float(self.wcs_ry.value()), float(self.wcs_rx.value()))

    def _reset_wcs_rotation(self) -> None:
        self._loading = True
        try:
            self.wcs_rx.setValue(0.0); self.wcs_ry.setValue(0.0); self.wcs_rz.setValue(0.0)
        finally:
            self._loading = False
        self._on_changed()

    @staticmethod
    def _element_from_ref(doc: Any, ref: Any) -> Any | None:
        """Face/aresta em coordenadas globais (o Shape do objeto já inclui o Placement)."""
        try:
            obj = doc.getObject(str(ref[0]))
            return obj.Shape.getElement(str(ref[1]))
        except Exception:
            return None

    def _selected_ref(self, prefix: str) -> list[str] | None:
        """Pré-seleção do viewport (feita antes de clicar no botão)."""
        try:
            import FreeCADGui as Gui  # type: ignore
            sel = Gui.Selection.getSelectionEx()
        except Exception:
            sel = []
        for item in sel or []:
            obj = getattr(item, "Object", None)
            for name in list(getattr(item, "SubElementNames", []) or []):
                if obj is not None and str(name).startswith(prefix):
                    return [obj.Name, str(name)]
        return None

    def _request_pick(self, kind: str, prefix: str) -> list[str] | None:
        """Sempre abre a barra de seleção (fluxo do Fusion): pausa o diálogo modal."""
        self._clear_viewport_selection()
        self._pending_pick = (kind, None)
        self.done(2)
        return None

    @staticmethod
    def _clear_viewport_selection() -> None:
        # Sem isso o próximo clique em "Z à face"/"X à aresta" reaproveitaria a
        # mesma seleção e não abriria a barra para escolher outra.
        try:
            import FreeCADGui as Gui  # type: ignore
            Gui.Selection.clearSelection()
        except Exception:
            pass

    def _apply_wcs_axes(self, x_dir: Any, z_dir: Any) -> None:
        self._clear_viewport_selection()
        rot = App.Rotation(x_dir, App.Vector(0.0, 0.0, 0.0), z_dir, "ZXY")
        yaw, pitch, roll = rot.toEuler()
        self._loading = True
        try:
            self.wcs_rz.setValue(float(yaw)); self.wcs_ry.setValue(float(pitch)); self.wcs_rx.setValue(float(roll))
        finally:
            self._loading = False
        self._on_changed()

    @staticmethod
    def _project_on_plane(v: Any, n: Any) -> Any:
        return v - n * v.dot(n)

    def _align_wcs_z_to_selected_face(self) -> None:
        ref = self._request_pick("wcs_z", "Face")
        if ref is not None:
            self._align_wcs_z_to_face_ref(ref)

    def _align_wcs_z_to_face_ref(self, ref: list[str]) -> None:
        face = self._element_from_ref(self._doc, ref)
        try:
            u0, u1, v0, v1 = face.ParameterRange
            n = face.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0)
            n.normalize()
            # Mantém o X atual (projetado no plano da face); se degenerar, usa X ou Y globais.
            cur_x = self._wcs_rotation().multVec(App.Vector(1.0, 0.0, 0.0))
            x_dir = self._project_on_plane(cur_x, n)
            for cand in (App.Vector(1.0, 0.0, 0.0), App.Vector(0.0, 1.0, 0.0)):
                if x_dir.Length > 1e-6:
                    break
                x_dir = self._project_on_plane(cand, n)
            x_dir.normalize()
            self._apply_wcs_axes(x_dir, n)
        except Exception as exc:
            _uimsg.warning(self, "Alinhar Z à face", f"Face inválida: {exc}")

    def _align_wcs_x_to_selected_edge(self) -> None:
        ref = self._request_pick("wcs_x", "Edge")
        if ref is not None:
            self._align_wcs_x_to_edge_ref(ref)

    def _align_wcs_x_to_edge_ref(self, ref: list[str]) -> None:
        edge = self._element_from_ref(self._doc, ref)
        try:
            d = edge.Vertexes[-1].Point - edge.Vertexes[0].Point
            z_dir = self._wcs_rotation().multVec(App.Vector(0.0, 0.0, 1.0))
            x_dir = self._project_on_plane(d, z_dir)
            if x_dir.Length < 1e-6:
                _uimsg.information(
                    self, "Alinhar X à aresta",
                    "A aresta é paralela ao eixo Z do WCS; escolha uma aresta no plano XY do WCS.")
                return
            x_dir.normalize()
            self._apply_wcs_axes(x_dir, z_dir)
        except Exception as exc:
            _uimsg.warning(self, "Alinhar X à aresta", f"Aresta inválida: {exc}")

    def _on_changed(self, *_args: Any) -> None:
        if self._loading:
            return
        self._live_wcs_preview()
        stock = self._compute_stock()
        self._sync_origin_combo(stock)
        self._refresh_setup_heights(stock)
        self.preview.set_data(
            mode="Cylinder" if stock["mode"] == "Cylinder" else "Box",
            length=stock.get("length", 0.0), width=stock.get("width", 0.0),
            height=stock.get("height", 0.0), diameter=stock.get("diameter", 0.0),
            warnings=stock.get("warnings", []),
            origin=(float(self.wcs_x.value()), float(self.wcs_y.value()), float(self.wcs_z.value())),
            origin_key=self._origin_key,
            part_mesh=self._get_part_mesh(),
            relative_top=(float(self.top_offset_spin.value()) if stock.get("mode") == "RelativeBox" else None),
            wcs_axes=self._wcs_axes_tuples(),
        )
        if stock.get("valid"):
            if stock["mode"] == "Cylinder":
                dims = f"Ø {stock['diameter']:.2f} × {stock['length']:.2f} mm"
            else:
                dims = f"{stock['length']:.2f} × {stock['width']:.2f} × {stock['height']:.2f} mm"
            self.info_label.setText(
                f"Estoque: {dims}\nWCS {self.wcs_name_combo.currentText() or 'G54'} em "
                f"({self.wcs_x.value():.2f}, {self.wcs_y.value():.2f}, {self.wcs_z.value():.2f})"
            )
            self.status_label.setText("")
        self.save_btn.setEnabled(bool(stock.get("valid")) and bool(self.name_edit.text().strip()))

    # ============================================================ salvar
    def _on_accept(self) -> None:
        name = self.name_edit.text().strip()
        stock = self._compute_stock()
        if not name:
            _uimsg.warning(self, "Setup", "Informe um nome para o setup.")
            return
        if not stock.get("valid"):
            _uimsg.warning(
                self, "Setup", stock.get("warnings", ["Defina um estoque com medidas maiores que zero."])[0]
            )
            return
        heights = self._collect_setup_heights()
        resolved = self._resolved_setup_heights(stock)
        order_errors = []
        if resolved["clearance"] < resolved["retract"] - 1e-9:
            order_errors.append("A altura de clearance precisa ficar acima ou igual à altura de retração.")
        if resolved["retract"] < resolved["feed"] - 1e-9:
            order_errors.append("A altura de retração precisa ficar acima ou igual à altura de entrada.")
        if resolved["feed"] < resolved["top"] - 1e-9:
            order_errors.append("A altura de entrada precisa ficar acima ou igual à altura do topo.")
        if resolved["top"] <= resolved["bottom"] + 1e-9:
            order_errors.append("A altura do topo precisa ser maior que a altura do fundo.")
        if order_errors:
            _uimsg.warning(self, "Alturas padrão do setup", "\n".join(order_errors))
            return
        heights_json = op.heights_to_setup_json(heights)
        old_heights_json = str(getattr(self._setup, "DefaultHeightsJson", "") or "") if self._setup is not None else None
        mode = stock["mode"]
        model = self._current_model()
        wcs_origin = (float(self.wcs_x.value()), float(self.wcs_y.value()), float(self.wcs_z.value()))
        wcs_name = self.wcs_name_combo.currentText().strip() or "G54"
        stock_type = "Cylinder" if mode == "Cylinder" else "Box"
        dims = (stock["length"], stock["width"], stock["height"])
        op_type_value = str(self.op_type_combo.currentData() or "Milling")
        unit_value = str(self.program_unit_combo.currentData() or "mm")
        post_value = str(self.post_combo.currentData() or "fanuc")
        try:
            postprof.validate_profile_for_setup(post_value, op_type_value, unit_value)
        except ValueError as exc:
            _uimsg.warning(self, "Pós-processador incompatível", str(exc))
            return
        try:
            _rot_vals = self._wcs_rotation()
            if op_type_value in ("Turning", "Wire") and not coord._rotation_is_identity(_rot_vals):
                raise ValueError(
                    "Setup de torneamento/fio não suporta WCS rotacionado; "
                    "zere a rotação do WCS antes de salvar."
                )
            if not coord._rotation_is_identity(_rot_vals) and not postprof.get_profile(post_value).get("wcs_rotation"):
                raise ValueError(
                    f"O pós-processador '{postprof.profile_label(post_value)}' não suporta WCS rotacionado/inclinado. "
                    "Use o Fanuc nativo ou zere a rotação do WCS."
                )
        except coord.CoordinateError as exc:
            _uimsg.warning(self, "WCS inválido", str(exc))
            return
        except ValueError as exc:
            _uimsg.warning(self, "WCS incompatível", str(exc))
            return
        try:
            if self._setup is None:
                setup = camdoc.add_setup(
                    self._doc, self._job, label=name, stock=dims, stock_type=stock_type,
                    wcs_origin=wcs_origin, wcs_name=wcs_name, model=model,
                    machine=self.machine_edit.text().strip(), fixture=self.fixture_edit.text().strip(),
                    operation_type=op_type_value, post_processor=post_value,
                )
                self.created_setup = setup
            else:
                setup = self._setup
                if name != setup.Label:
                    setup.Label = camdoc._unique_plain_label(self._doc, name)
                setup.StockType = stock_type
                setup.StockLength = float(dims[0])
                setup.StockWidth = float(dims[1])
                setup.StockHeight = float(dims[2])
                setup.WCSOrigin = App.Vector(*wcs_origin)
                setup.WCSName = wcs_name
                try:
                    setup.WCSRotation = self._wcs_rotation()
                except Exception:
                    pass
                setup.Machine = self.machine_edit.text().strip()
                setup.Fixture = self.fixture_edit.text().strip()
                setup.Model = model
            setup.StockMode = mode
            try:
                setup.StockObject = stock.get("stock_object") if mode == "Solid" else None
            except Exception:
                pass
            try:
                from .toolpath.fixtures import save_fixtures
                save_fixtures(setup, self._collect_fixtures())
            except Exception:
                pass
            setup.OperationType = str(self.op_type_combo.currentData() or "Milling")
            try:
                setup.WCSRotation = self._wcs_rotation()
            except Exception:
                pass
            setup.StockDiameter = float(stock.get("diameter", 0.0) or 0.0)
            setup.StockSideOffset = float(self.side_offset_spin.value())
            setup.StockTopOffset = float(self.top_offset_spin.value())
            setup.StockBottomOffset = float(self.bottom_offset_spin.value())
            setup.StockRoundUp = float(self.round_up_spin.value())
            setup.SafeZ = float(self.safe_z_spin.value())
            setup.SafeX = float(self.safe_x_spin.value())
            setup.StockFaceOffset = float(self.face_offset_spin.value())
            setup.ChuckPlane = float(self.chuck_plane_spin.value())
            setup.WireThickness = float(self.wire_thickness_spin.value())
            setup.WireZeroZ = float(self.wire_zero_z_spin.value())
            setup.WireGuideUpperZ = float(self.wire_guide_upper_spin.value())
            setup.WireGuideLowerZ = float(self.wire_guide_lower_spin.value())
            apply_program_options(setup, {
                "program_number": int(self.program_number_spin.value()),
                "comment": self.program_comment_edit.text().strip(),
                "unit": str(self.program_unit_combo.currentData() or "mm"),
            })
            setup.DefaultTolerance = float(self.tolerance_finish_spin.value())
            setup.RoughingTolerance = float(self.tolerance_rough_spin.value())
            if hasattr(setup, "PostProcessor"):
                setup.PostProcessor = post_value
            setup.Notes = self.notes_edit.toPlainText().strip()
            setup.DefaultHeightsJson = heights_json
            if old_heights_json is not None and old_heights_json != heights_json and self._job is not None:
                for operation in camdoc.job_operations(self._job):
                    if getattr(operation, "Status", "") == "Gerada":
                        operation.Status = "Desatualizada"
                        operation.StatusMessage = "Alturas padrão do setup alteradas; gere novamente a trajetória."
            if self._job is not None:
                self._job.ActiveSetup = setup
            self._doc.recompute()
        except Exception as exc:
            _uimsg.warning(self, "Não foi possível salvar o setup", str(exc))
            return
        self.accept()
        # OK no Setup: esconde a tríade do WCS no viewport (também após eventos pendentes
        # do recompute, que podem redesenhá-la).
        saved_setup = self.created_setup or self._setup

        def _hide() -> None:
            try:
                wcs = getattr(saved_setup, "WCSObject", None) if saved_setup is not None else None
                vobj = getattr(wcs, "ViewObject", None) if wcs is not None else None
                if vobj is not None:
                    vobj.Visibility = False  # olho fechado na árvore; clique no olho para mostrar
            except Exception:
                pass
            try:
                from . import wcs_overlay
                wcs_overlay.hide_wcs()
            except Exception:
                pass
        _hide()
        QtCore.QTimer.singleShot(0, _hide)

    def reject(self) -> None:
        super().reject()
        # Cancelou: volta a tríade para o WCS salvo no Setup.
        try:
            from . import wcs_overlay
            wcs = getattr(self._setup, "WCSObject", None) if self._setup is not None else None
            vobj = getattr(wcs, "ViewObject", None) if wcs is not None else None
            if vobj is not None and bool(getattr(vobj, "Visibility", False)):
                wcs_overlay.show_wcs(self._setup)
            else:
                wcs_overlay.hide_wcs()
        except Exception:
            pass

    def _live_wcs_preview(self) -> None:
        """Mostra no viewport a tríade com a origem/rotação que estão no diálogo."""
        try:
            from . import wcs_overlay
        except Exception:
            return
        base = self._setup
        overrides = {
            "WCSOrigin": App.Vector(float(self.wcs_x.value()), float(self.wcs_y.value()), float(self.wcs_z.value())),
            "WCSRotation": self._wcs_rotation(),
        }

        class _Preview:
            def __getattr__(self, name: str) -> Any:
                if name in overrides:
                    return overrides[name]
                if base is None:
                    raise AttributeError(name)
                return getattr(base, name)

        try:
            wcs_overlay.show_wcs(_Preview())
        except Exception:
            pass


def new_setup_dialog(doc: Any, job: Any, *, default_model: Any | None = None,
                     default_stock: tuple[float, float, float] | None = None,
                     parent: Any | None = None, freecad_gui: Any | None = None,
                     focus: str | None = None) -> SetupDialog:
    return SetupDialog(doc, job, None, default_model=default_model, default_stock=default_stock,
                       parent=parent, freecad_gui=freecad_gui, focus=focus)


def edit_setup(setup: Any, focus: str | None = None) -> bool:
    """Abre o editor para um setup existente (usado no duplo clique)."""
    import FreeCADGui as Gui  # type: ignore

    doc = setup.Document
    job = next((o for o in getattr(setup, "InList", []) if hasattr(o, "ActiveSetup")), None) or camdoc.ensure_job(doc)
    dialog = SetupDialog(doc, job, setup, parent=None, freecad_gui=Gui, focus=focus)
    dialog.exec_()
    return True
