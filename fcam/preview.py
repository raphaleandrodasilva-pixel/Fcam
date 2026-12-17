"""Prévia 3D interativa da ferramenta e do suporte.

A ferramenta é modelada como sólidos de revolução (cilindros, cones, esfera,
haste, suporte e nariz do collet) e desenhada por um pipeline simples em
QPainter: projeção ortográfica com yaw/pitch, backface culling, ordenação por
profundidade e sombreamento difuso. Arrastar gira, a roda dá zoom e o duplo
clique centraliza. As hélices dos canais e as roscas acompanham a rotação.
"""

from __future__ import annotations

import math
from typing import Any

try:  # PySide6 no FreeCAD 26.x; PySide2 em versões antigas.
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore


_CATEGORY_BASE: dict[str, tuple[int, int, int]] = {
    "milling": (58, 158, 235),
    "drilling": (34, 166, 160),
    "threading": (122, 100, 218),
    "turning": (236, 140, 52),
    "wire": (48, 178, 118),
}
_CATEGORY_TEXT: dict[str, str] = {
    "milling": "#1677D2",
    "drilling": "#0F8F86",
    "threading": "#6B4FD8",
    "turning": "#D9690C",
    "wire": "#1A9A64",
}
STEEL_BASE = (156, 172, 192)
HOLDER_BASE = (136, 156, 180)
NOSE_BASE = (108, 128, 152)


def _category_for(tool: dict[str, Any]) -> str:
    try:
        from .models import tool_category

        return tool_category(tool)
    except Exception:
        return "milling"


def _type_label(tool: dict[str, Any]) -> str:
    try:
        from .models import tool_type_label

        return tool_type_label(tool)
    except Exception:
        return str(tool.get("type", ""))


class ToolPreview(QtWidgets.QWidget):
    """Desenha a ferramenta em 3D leve, com rotação, zoom e reset."""

    def __init__(self, parent: QtWidgets.QWidget | None = None):
        super().__init__(parent)
        self._tool: dict[str, Any] | None = None
        self._yaw = 32.0
        self._pitch = 14.0
        self._zoom = 1.0
        self._press_pos: QtCore.QPointF | None = None
        self._last_pos: QtCore.QPointF | None = None
        self._dragging = False
        self.setMinimumHeight(226)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.setToolTip("Arraste para girar, use a roda para zoom, duplo clique para centralizar")

    def sizeHint(self) -> QtCore.QSize:  # noqa: N802 (API Qt)
        return QtCore.QSize(380, 234)

    def set_tool(self, tool: dict[str, Any] | None) -> None:
        self._tool = dict(tool) if tool else None
        if self._tool is not None:
            self._yaw, self._pitch, self._zoom = 32.0, 14.0, 1.0
        self.update()

    def tool(self) -> dict[str, Any] | None:
        return dict(self._tool) if self._tool else None

    # ------------------------------------------------------------- câmera
    def reset_view(self) -> None:
        self._yaw, self._pitch, self._zoom = 32.0, 14.0, 1.0
        self.update()

    def orbit(self, dx: float, dy: float) -> None:
        self._yaw = (self._yaw - dx * 0.65) % 360.0
        self._pitch = max(-65.0, min(78.0, self._pitch + dy * 0.45))
        self.update()

    def zoom_by(self, steps: float) -> None:
        self._zoom = max(0.45, min(4.5, self._zoom * (1.16 ** steps)))
        self.update()

    # ------------------------------------------------------------- eventos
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
        if self._press_pos is not None and (event.buttons() & QtCore.Qt.LeftButton):
            pos = QtCore.QPointF(event.position())
            if not self._dragging and (pos - self._press_pos).manhattanLength() > 2.0:
                self._dragging = True
            if self._dragging and self._last_pos is not None:
                delta = pos - self._last_pos
                self._last_pos = QtCore.QPointF(pos)
                self.orbit(delta.x(), delta.y())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:  # noqa: N802
        if event.button() == QtCore.Qt.LeftButton and self._press_pos is not None:
            self._press_pos = None
            self._last_pos = None
            self._dragging = False
            self.setCursor(QtCore.Qt.ArrowCursor)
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
        if self._tool is None:
            return
        delta = event.angleDelta().y()
        if delta:
            self.zoom_by(delta / 120.0)
            event.accept()
            return
        super().wheelEvent(event)

    # ------------------------------------------------------------- pintura
    def paintEvent(self, event: Any) -> None:  # noqa: N802
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.TextAntialiasing, True)
        rect = QtCore.QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        self._paint_background(painter, rect)
        tool = self._tool
        if not tool or float(tool.get("diameter", 0.0)) <= 0.0:
            painter.setPen(QtGui.QColor("#64748B"))
            painter.setFont(QtGui.QFont(self.font().family(), 9))
            painter.drawText(rect, QtCore.Qt.AlignCenter, "Selecione uma ferramenta para ver a prévia")
            painter.end()
            return
        category = _category_for(tool)
        accent = _CATEGORY_TEXT.get(category, _CATEGORY_TEXT["milling"])
        self._paint_header(painter, rect, tool, accent)
        label_w = 98.0 if rect.width() >= 350 else 86.0
        plot = rect.adjusted(14.0, 30.0, -label_w, -20.0)
        try:
            self._paint_scene(painter, plot, tool, category)
        except Exception:
            painter.setPen(QtGui.QColor("#A15C00"))
            painter.drawText(rect, QtCore.Qt.AlignCenter, "Não foi possível desenhar a prévia")
        self._paint_labels(painter, rect, tool, accent)
        font = painter.font()
        font.setPointSizeF(6.6)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(QtGui.QColor("#77889B"))
        painter.drawText(QtCore.QRectF(rect.left() + 8, rect.bottom() - 18, rect.width() - 16, 14),
                         QtCore.Qt.AlignHCenter | QtCore.Qt.AlignVCenter,
                         "Arraste: girar  ·  Roda: zoom  ·  2 cliques: centralizar")
        painter.end()

    def _paint_background(self, painter: QtGui.QPainter, rect: QtCore.QRectF) -> None:
        bg = QtGui.QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QtGui.QColor("#FFFFFF"))
        bg.setColorAt(0.55, QtGui.QColor("#F7F9FC"))
        bg.setColorAt(1.0, QtGui.QColor("#EEF2F7"))
        painter.setPen(QtGui.QPen(QtGui.QColor("#D3DCE6"), 1.0))
        painter.setBrush(QtGui.QBrush(bg))
        painter.drawRoundedRect(rect, 8.0, 8.0)
        painter.save()
        painter.setClipRect(rect.adjusted(8.0, 8.0, -8.0, -8.0))
        grid_pen = QtGui.QPen(QtGui.QColor(31, 45, 61, 16), 0.7)
        painter.setPen(grid_pen)
        step = 16.0
        x = rect.left() + step
        while x < rect.right():
            painter.drawLine(QtCore.QPointF(x, rect.top() + 24.0), QtCore.QPointF(x, rect.bottom() - 6.0))
            x += step
        yy = rect.bottom() - step
        while yy > rect.top() + 26.0:
            painter.drawLine(QtCore.QPointF(rect.left() + 8.0, yy), QtCore.QPointF(rect.right() - 8.0, yy))
            yy -= step
        painter.restore()

    def _paint_header(self, painter: QtGui.QPainter, rect: QtCore.QRectF, tool: dict[str, Any], accent: str) -> None:
        font = painter.font()
        font.setPointSizeF(7.0)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QtGui.QColor("#64748B"))
        painter.drawText(QtCore.QRectF(rect.left() + 12.0, rect.top() + 7.0, rect.width() - 24.0, 16.0),
                         QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, "PRÉVIA DA FERRAMENTA")
        painter.setPen(QtGui.QColor(accent))
        painter.drawText(QtCore.QRectF(rect.left() + 12.0, rect.top() + 7.0, rect.width() - 24.0, 16.0),
                         QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, _type_label(tool).upper())

    # ------------------------------------------------------------- cena 3D
    def _paint_scene(self, p: QtGui.QPainter, plot: QtCore.QRectF, tool: dict[str, Any], category: str) -> None:
        diameter = max(0.001, float(tool.get("diameter", 0.0)))
        radius = diameter / 2.0
        flute_len = max(0.0, float(tool.get("flute_length", 0.0)))
        overall = max(flute_len, float(tool.get("overall_length", 0.0)))
        shank_r = max(0.0, float(tool.get("shank_diameter", diameter)) / 2.0)
        corner_r = max(0.0, float(tool.get("corner_radius", 0.0)))
        neck_d = max(0.0, float(tool.get("neck_diameter", 0.0)))
        neck_len = max(0.0, float(tool.get("neck_length", 0.0)))
        tip_angle = max(10.0, min(180.0, float(tool.get("tip_angle", 90.0))))
        pitch = max(0.0, float(tool.get("pitch", 0.0)))
        tool_type = str(tool.get("type", "flat_end_mill"))
        holder = tool.get("holder") or {}
        holder_d = max(0.0, float(holder.get("diameter", 0.0)))
        holder_len = max(0.0, float(holder.get("length", 0.0)))
        gauge = max(0.0, float(holder.get("gauge_length", 0.0)))
        has_holder = holder_d > 0.0 and holder_len > 0.0
        if not has_holder:
            holder_d = holder_len = gauge = 0.0

        tool_visible_top = overall
        if has_holder and gauge > 0.0:
            tool_visible_top = min(overall, max(flute_len * 0.35, gauge)) if gauge >= flute_len else gauge
        # altura total para enquadrar
        top_z = (gauge + holder_len) if has_holder else overall
        max_radius = max(radius, shank_r, holder_d / 2.0, diameter * 0.06, 0.05)

        yaw = math.radians(self._yaw)
        pitch = math.radians(self._pitch)
        cy_, sy_ = math.cos(yaw), math.sin(yaw)
        cp, sp = math.cos(pitch), math.sin(pitch)

        def view_vec(x: float, y: float, z: float) -> tuple[float, float, float]:
            vx = x * cy_ + y * sy_
            vy = -x * sy_ * sp + y * cy_ * sp + z * cp
            vz = x * sy_ * cp - y * cy_ * cp + z * sp
            return vx, vy, vz

        # centro vertical: base (ponta) em z=0; o eixo horizontal fica no centro do plot.
        z_mid = top_z / 2.0
        # Enquadramento: altura domina; largura limitada para suportes muito largos.
        scale_h = (plot.height() - 10.0) / max(top_z, 1e-6)
        scale_w = (plot.width() - 10.0) / max(2.0 * max_radius * 1.15, 1e-6)
        base_scale = min(scale_h, scale_w)
        # Ferramenta muito fina e comprida: mantém proporção, mas não deixa o
        # diâmetro sumir completamente (mínimo visual de ~9 px de largura).
        if diameter * base_scale < 9.0 and not has_holder:
            base_scale = max(base_scale, 9.0 / diameter)
        scale = max(1e-4, base_scale * self._zoom)
        c_vx, c_vy, _ = view_vec(0.0, 0.0, z_mid)
        center_px = plot.center()

        def proj(x: float, y: float, z: float) -> tuple[QtCore.QPointF, float]:
            vx, vy, vz = view_vec(x, y, z)
            return (QtCore.QPointF(center_px.x() + (vx - c_vx) * scale,
                                   center_px.y() - (vy - c_vy) * scale), vz)

        cam = (sy_ * cp, -cy_ * cp, sp)
        lx, ly, lz = 0.35, -0.55, 0.76
        inv = 1.0 / math.sqrt(lx * lx + ly * ly + lz * lz)
        lx, ly, lz = lx * inv, ly * inv, lz * inv
        base_cut = _CATEGORY_BASE.get(category, _CATEGORY_BASE["milling"])

        polys: list[tuple[float, list[QtCore.QPointF], QtGui.QColor]] = []

        def clip_rings(rings: list[tuple[float, float]], z_top: float) -> list[tuple[float, float]]:
            if z_top <= rings[0][0] + 1e-9:
                return []
            out: list[tuple[float, float]] = []
            for i, (z, r) in enumerate(rings):
                if z <= z_top + 1e-9:
                    out.append((z, r))
                    continue
                # interpola o raio no corte
                pz, pr = rings[i - 1]
                if z > pz + 1e-9:
                    t = (z_top - pz) / (z - pz)
                    out.append((z_top, pr + (r - pr) * max(0.0, min(1.0, t))))
                break
            return out

        def add_solid(rings: list[tuple[float, float]], base: tuple[int, int, int], *,
                      cap_bottom: bool = False, cap_top: bool = False, segments: int = 28) -> None:
            if len(rings) < 2:
                return
            for i in range(len(rings) - 1):
                z0, r0 = rings[i]
                z1, r1 = rings[i + 1]
                if z1 - z0 < 1e-9 and abs(r1 - r0) < 1e-9:
                    continue
                for k in range(segments):
                    a0 = 2.0 * math.pi * k / segments
                    a1 = 2.0 * math.pi * (k + 1) / segments
                    p00 = (r0 * math.cos(a0), r0 * math.sin(a0), z0)
                    p01 = (r0 * math.cos(a1), r0 * math.sin(a1), z0)
                    p11 = (r1 * math.cos(a1), r1 * math.sin(a1), z1)
                    p10 = (r1 * math.cos(a0), r1 * math.sin(a0), z1)
                    ux, uy, uz = p01[0] - p00[0], p01[1] - p00[1], p01[2] - p00[2]
                    vx, vy, vz = p10[0] - p00[0], p10[1] - p00[1], p10[2] - p00[2]
                    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                    nl = math.sqrt(nx * nx + ny * ny + nz * nz)
                    if nl < 1e-12:
                        continue
                    nx, ny, nz = nx / nl, ny / nl, nz / nl
                    # normais para fora (o cilindro é convexo): aponta para longe do eixo
                    am = 0.5 * (a0 + a1)
                    if nx * math.cos(am) + ny * math.sin(am) < 0.0:
                        nx, ny, nz = -nx, -ny, -nz
                    if nx * cam[0] + ny * cam[1] + nz * cam[2] <= 0.0:
                        continue
                    shade = 0.48 + 0.52 * max(0.0, nx * lx + ny * ly + nz * lz)
                    # realce especular suave no lado iluminado
                    spec = max(0.0, nx * lx + ny * ly + nz * lz) ** 8 * 0.22
                    fill = QtGui.QColor(
                        min(255, int(base[0] * shade + 255 * spec)),
                        min(255, int(base[1] * shade + 255 * spec)),
                        min(255, int(base[2] * shade + 255 * spec)),
                    )
                    qpts = []
                    depth = 0.0
                    for vx3, vy3, vz3 in (p00, p01, p11, p10):
                        pt, vz3d = proj(vx3, vy3, vz3)
                        qpts.append(pt)
                        depth += vz3d
                    polys.append((depth / 4.0, qpts, fill))

            def add_cap(z: float, r: float, facing_up: bool, fill: QtGui.QColor) -> None:
                if r <= 1e-6:
                    return
                normal = (0.0, 0.0, 1.0 if facing_up else -1.0)
                if normal[0] * cam[0] + normal[1] * cam[1] + normal[2] * cam[2] <= 0.0:
                    return
                qpts = []
                depth = 0.0
                for k in range(segments):
                    a = 2.0 * math.pi * k / segments
                    pt, vz = proj(r * math.cos(a), r * math.sin(a), z)
                    qpts.append(pt)
                    depth += vz
                bright = 1.0 if facing_up else 0.72
                cap_fill = QtGui.QColor(int(fill.red() * bright), int(fill.green() * bright), int(fill.blue() * bright))
                polys.append((depth / segments, qpts, cap_fill))

            if cap_bottom:
                z0, r0 = rings[0]
                add_cap(z0, r0, False, QtGui.QColor(*base))
            if cap_top:
                z1, r1 = rings[-1]
                add_cap(z1, r1, True, QtGui.QColor(*base))

        # ---------------------------------------------- parte cortante
        cut_rings: list[tuple[float, float]] = []
        if flute_len > 0.0:
            if tool_type == "ball_end_mill":
                rr = min(radius, flute_len)
                for i in range(7):
                    ang = (math.pi / 2.0) * i / 6.0
                    cut_rings.append((rr * (1.0 - math.cos(ang)), max(0.02, rr * math.sin(ang))))
                if flute_len > rr + 1e-9:
                    cut_rings.append((flute_len, radius))
                cut_rings[-1] = (flute_len, max(cut_rings[-1][1], 0.02))
            elif tool_type == "bull_nose_end_mill" and corner_r > 0.0:
                rc = min(corner_r, radius, flute_len)
                cut_rings = [(0.0, max(0.02, radius - rc)), (rc, radius)]
                if flute_len > rc + 1e-9:
                    cut_rings.append((flute_len, radius))
            elif tool_type in ("drill", "chamfer_mill"):
                half = math.radians(tip_angle / 2.0)
                cone_len = min(flute_len, radius / max(0.05, math.tan(half)))
                cut_rings = [(0.0, max(0.02, radius * 0.02)), (cone_len, radius)]
                if flute_len > cone_len + 1e-9:
                    cut_rings.append((flute_len, radius))
            else:
                cut_rings = [(0.0, radius), (flute_len, radius)]
        cut_visible = clip_rings(cut_rings, min(tool_visible_top, flute_len)) if cut_rings else []
        if cut_visible:
            add_solid(cut_visible, base_cut, cap_bottom=(tool_type not in ("ball_end_mill", "drill", "chamfer_mill") and self._pitch >= 0.0))

        # ---------------------------------------------- haste e pescoço
        if overall > flute_len + 1e-9 and tool_visible_top > flute_len + 1e-9:
            shank_rings: list[tuple[float, float]] = []
            z_cursor = flute_len
            if neck_d > 0.0 and neck_len > 0.0:
                neck_top = min(tool_visible_top, flute_len + neck_len)
                shank_rings.append((z_cursor, max(0.02, neck_d / 2.0)))
                shank_rings.append((neck_top, max(0.02, neck_d / 2.0)))
                z_cursor = neck_top
            if tool_visible_top > z_cursor + 1e-9:
                shank_rings.append((z_cursor, max(0.02, shank_r)))
                shank_rings.append((tool_visible_top, max(0.02, shank_r)))
            if len(shank_rings) >= 2:
                add_solid(shank_rings, STEEL_BASE)

        # ---------------------------------------------- suporte e collet
        if has_holder and holder_len > 0.0:
            holder_r = holder_d / 2.0
            nose_len = min(holder_len * 0.24, max(8.0, holder_d * 0.28))
            body_rings = [(gauge + nose_len * 0.6, holder_r), (gauge + holder_len, holder_r)]
            add_solid(body_rings, HOLDER_BASE, cap_top=True, cap_bottom=True)
            nose_rings = [(gauge, holder_r * 0.92), (gauge + nose_len * 0.35, holder_r * 1.04),
                          (gauge + nose_len, holder_r * 1.04)]
            add_solid(nose_rings, NOSE_BASE, cap_bottom=True)

        # Ordena e desenha (algoritmo do pintor)
        polys.sort(key=lambda item: item[0])
        for _, qpts, fill in polys:
            path = QtGui.QPainterPath(qpts[0])
            for pt in qpts[1:]:
                path.lineTo(pt)
            path.closeSubpath()
            p.setPen(QtGui.QPen(fill, 0.8))
            p.setBrush(fill)
            p.drawPath(path)

        # ---------------------------------------------- canais / roscas
        cut_top_visible = min(tool_visible_top, flute_len)
        if flute_len <= 0.0 or cut_top_visible <= 0.0:
            return

        def surface_visible(theta: float) -> bool:
            return math.cos(theta) * cam[0] + math.sin(theta) * cam[1] > 0.05

        if tool_type in ("tap", "thread_mill") and pitch > 0.0:
            paint = QtGui.QColor(*[int(c * 0.60) for c in base_cut])
            width = max(1.2, min(4.0, radius * scale * 0.13))
            z = pitch * 0.6
            count = 0
            while z < cut_top_visible and count < 40:
                r_seg = radius * 1.006
                path = QtGui.QPainterPath()
                drawing = False
                steps = 36
                for k in range(steps + 1):
                    theta = 2.0 * math.pi * k / steps
                    if not surface_visible(theta):
                        drawing = False
                        continue
                    pt, _ = proj(r_seg * math.cos(theta), r_seg * math.sin(theta), z)
                    if drawing:
                        path.lineTo(pt)
                    else:
                        path.moveTo(pt)
                        drawing = True
                p.setPen(QtGui.QPen(paint, width, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
                p.setBrush(QtCore.Qt.NoBrush)
                p.drawPath(path)
                z += pitch
                count += 1
        else:
            flutes = max(1, min(6, int(tool.get("flutes", 3) or 3)))
            twist = math.radians(70.0 if tool_type not in ("drill",) else 55.0)
            paint = QtGui.QColor(*[int(c * 0.62) for c in base_cut])
            width = max(1.2, min(5.0, radius * scale * 0.16))
            for flute in range(flutes):
                path = QtGui.QPainterPath()
                drawing = False
                steps = 18
                for k in range(steps + 1):
                    z = cut_top_visible * k / steps
                    # helicidade: o ângulo muda com z; a rotação da câmera gira tudo junto
                    theta = 2.0 * math.pi * flute / flutes + twist * (z / max(flute_len, 1e-6))
                    if not surface_visible(theta):
                        drawing = False
                        continue
                    # raio efetivo no perfil (para ponta esférica/cone)
                    r_eff = radius
                    if tool_type == "ball_end_mill":
                        rr = min(radius, flute_len)
                        if z < rr:
                            r_eff = max(0.02, math.sqrt(max(0.0, rr * rr - (rr - z) ** 2)))
                    elif tool_type in ("drill", "chamfer_mill"):
                        half = math.radians(tip_angle / 2.0)
                        cone_len = min(flute_len, radius / max(0.05, math.tan(half)))
                        if z < cone_len:
                            r_eff = max(0.02, radius * z / max(cone_len, 1e-6))
                    pt, _ = proj(r_eff * 1.008 * math.cos(theta), r_eff * 1.008 * math.sin(theta), z)
                    if drawing:
                        path.lineTo(pt)
                    else:
                        path.moveTo(pt)
                        drawing = True
                p.setPen(QtGui.QPen(paint, width, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap))
                p.setBrush(QtCore.Qt.NoBrush)
                p.drawPath(path)

    # --------------------------------------------------------------- etiquetas
    def _paint_labels(self, painter: QtGui.QPainter, rect: QtCore.QRectF, tool: dict[str, Any], accent: str) -> None:
        x = rect.right() - 96.0
        y = rect.top() + 36.0
        font = painter.font()
        font.setPointSizeF(8.0)
        font.setBold(False)
        painter.setFont(font)
        holder = tool.get("holder") or {}
        rows = [
            (accent, f"Ø {float(tool.get('diameter', 0.0)):.2f} mm"),
            (accent, f"Corte {float(tool.get('flute_length', 0.0)):.1f} mm"),
            ("#33475E", f"Total {float(tool.get('overall_length', 0.0)):.1f} mm"),
        ]
        gauge = float(holder.get("gauge_length", 0.0))
        if float(holder.get("diameter", 0.0)) > 0.0 and float(holder.get("length", 0.0)) > 0.0 and gauge > 0.0:
            rows.append(("#55677C", f"Projeção {gauge:.1f} mm"))
        for color, text in rows:
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(color))
            painter.drawEllipse(QtCore.QPointF(x, y + 4.0), 2.2, 2.2)
            painter.setPen(QtGui.QColor("#33475E"))
            painter.drawText(QtCore.QRectF(x + 8.0, y - 4.0, 88.0, 16.0), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, text)
            y += 18.0


__all__ = ["ToolPreview"]
