"""Ilustração animada do parâmetro em foco (estilo NX) na janela da operação.

O quadro muda conforme o campo em que o usuário está (passo lateral, ângulo,
profundidade, alturas, rampa, ciclo de furação…) e é desenhado com os valores
atuais da operação: mudar o passo deixa as linhas mais juntas na hora.
Tudo é desenhado com QPainter (sem imagens externas).
"""

from __future__ import annotations

import math
from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

P = QtCore.QPointF

BLUE = QtGui.QColor("#0B6FD6")
LIGHT_BLUE = QtGui.QColor("#7FB6EE")
RED = QtGui.QColor("#E5484D")
PURPLE = QtGui.QColor("#8A5CF6")
ORANGE = QtGui.QColor("#E08A00")
GREEN = QtGui.QColor("#2E9E5B")
STOCK = QtGui.QColor("#D9DFE6")
STOCK_EDGE = QtGui.QColor("#8B98A6")
FLOOR = QtGui.QColor("#EEF2F6")
PART = QtGui.QColor("#B7C2CD")
TEXT = QtGui.QColor("#26384B")
MUTED = QtGui.QColor("#667788")

# ------------------------------------------------------------------ tópicos
TOPIC_TITLES = {
    "pattern": "Padrão de corte", "stepover": "Passo lateral", "angle": "Ângulo das linhas",
    "stepdown": "Profundidade por passe", "stock": "Sobremetal", "ramp": "Entrada (rampa / hélice)",
    "lead": "Entrada e saída", "direction": "Sentido de corte", "tabs": "Abas de fixação",
    "linking": "Ligações (permanecer embaixo)", "feeds": "Rotação e avanço", "tolerance": "Tolerância",
    "drill": "Ciclo de furação", "helix": "Interpolação helicoidal", "circle": "Circular",
    "thread": "Rosca fresada", "chamfer": "Chanfro", "engrave": "Gravação", "trace": "Trace",
    "adaptive": "Adaptive (engajamento constante)", "heights": "Alturas", "contour": "Contorno",
    "slot": "Canal", "lathe": "Torneamento", "wire": "Eletroerosão a fio", "mill3d": "Fresamento 3D",
}

_ATTR_TOPICS = [
    (("pocket_pattern", "rough_pattern", "face_pattern", "pocket_start", "face_start", "pass_mode", "pass_direction",
      "pocket_corner_radius", "boundary_"), "pattern"),
    (("stepover", "overlap", "radial_rough", "adaptive_load", "wire_nocore_stepover"), "stepover"),
    (("pocket_angle", "pass_angle"), "angle"),
    (("max_stepdown", "multiple_depths", "finish_depth", "depth_order", "bottom_finish"), "stepdown"),
    (("wall_stock", "floor_stock", "stock_radial", "stock_axial", "stock_3d", "stock_extension",
      "blank_distance"), "stock"),
    (("ramp", "helix_diameter", "pre_drill"), "ramp"),
    (("lead_",), "lead"),
    (("direction_combo", "side_combo", "compensation", "tool_position"), "direction"),
    # "tab" sozinho casava com o QTabWidget ("tabs") das abas do editor.
    (("tabs_check", "tab_"), "tabs"),
    (("keep_down", "retract_policy", "safe_distance"), "linking"),
    (("rpm", "surface_speed", "fz_", "plunge_feed", "transition_feed", "retract_feed", "coolant"), "feeds"),
    (("tolerance", "smoothing"), "tolerance"),
    (("drill_", "peck_depth", "chip_break", "dwell", "spot_depth", "counterbore", "bore_shift",
      "ream_", "diameter_min", "diameter_max", "same_diameter"), "drill"),
    (("bore_",), "helix"),
    (("circle_",), "circle"),
    (("thread_",), "thread"),
    (("chamfer_",), "chamfer"),
    (("engrave_",), "engrave"),
    (("trace_",), "trace"),
    (("adaptive_min_radius", "rest_"), "adaptive"),
    (("height_",), "heights"),
    (("lathe_",), "lathe"),
    (("wire_",), "wire"),
]

_KIND_DEFAULT = {
    "mill_3d_roughing": "pattern", "mill_3d_pocket": "pattern",
    "mill_pocket_2d": "pattern", "mill_face": "pattern", "mill_adaptive": "adaptive",
    "mill_contour_2d": "contour", "mill_drill": "drill", "mill_bore": "helix", "mill_circle": "circle",
    "mill_thread": "thread", "mill_chamfer_2d": "chamfer", "mill_engrave": "engrave",
    "mill_trace": "trace", "mill_slot": "slot",
}


_ROUGH3D_KINDS = ("mill_3d_roughing", "mill_3d_pocket")


def topic_for_attr(attr: str, kind: str = "") -> str:
    """Tópico da ilustração para o atributo do campo em foco (sem GUI, testável)."""
    name = str(attr or "")
    for keys, topic in _ATTR_TOPICS:
        if any(k in name for k in keys):
            if topic == "ramp" and kind == "mill_bore":
                return "helix"
            return topic
    return default_topic(kind)


def default_topic(kind: str) -> str:
    kind = str(kind or "")
    if kind in _KIND_DEFAULT:
        return _KIND_DEFAULT[kind]
    if kind.startswith("lathe_"):
        return "lathe"
    if kind.startswith("wire_"):
        return "wire"
    if kind.startswith("mill_3d"):
        return "mill3d"
    return "pattern"


_SECTIONS = ("passes", "geometry", "linking", "cutting")


def _lookup(params: dict[str, Any], section: str, key: str) -> Any:
    """Procura a chave na seção indicada e depois nas demais (o layout varia por grupo)."""
    for sec in (section,) + tuple(x for x in _SECTIONS if x != section):
        block = params.get(sec) if isinstance(params, dict) else None
        if isinstance(block, dict) and key in block:
            return block[key]
    return None


def _f(params: dict[str, Any], section: str, key: str, default: float) -> float:
    try:
        v = _lookup(params, section, key)
        return float(default if v is None else v)
    except (TypeError, ValueError):
        return float(default)


def _s(params: dict[str, Any], section: str, key: str, default: str) -> str:
    v = _lookup(params, section, key)
    return str(v or default)


def _num(v: float) -> str:
    text = f"{v:.2f}".rstrip("0").rstrip(".")
    return text.replace(".", ",") or "0"


# ------------------------------------------------------------------ geometria 2D
def _clip_line_rect(p0: tuple[float, float], d: tuple[float, float],
                    rect: QtCore.QRectF) -> tuple[float, float] | None:
    """Intervalo de t em que p0 + t·d fica dentro do retângulo (Liang-Barsky)."""
    t0, t1 = -1e9, 1e9
    for p, dv, lo, hi in ((p0[0], d[0], rect.left(), rect.right()), (p0[1], d[1], rect.top(), rect.bottom())):
        if abs(dv) < 1e-12:
            if p < lo or p > hi:
                return None
            continue
        a, b = (lo - p) / dv, (hi - p) / dv
        t0, t1 = max(t0, min(a, b)), min(t1, max(a, b))
    return (t0, t1) if t1 > t0 else None


def _subtract_circle(p0, d, t0, t1, c, r) -> list[tuple[float, float]]:
    fx, fy = p0[0] - c[0], p0[1] - c[1]
    a = d[0] ** 2 + d[1] ** 2
    b = 2 * (fx * d[0] + fy * d[1])
    cc = fx * fx + fy * fy - r * r
    disc = b * b - 4 * a * cc
    if disc <= 0:
        return [(t0, t1)]
    s = math.sqrt(disc)
    u0, u1 = (-b - s) / (2 * a), (-b + s) / (2 * a)
    out = []
    if u0 > t0:
        out.append((t0, min(u0, t1)))
    if u1 < t1:
        out.append((max(u1, t0), t1))
    return [seg for seg in out if seg[1] - seg[0] > 1e-6]


def raster_segments(rect: QtCore.QRectF, angle_deg: float, step: float,
                    island: tuple[tuple[float, float], float] | None = None) -> list[list[P]]:
    """Linhas paralelas (ângulo, passo em px) recortadas no retângulo, contornando a ilha."""
    ang = math.radians(angle_deg)
    d = (math.cos(ang), -math.sin(ang))
    nrm = (-d[1], d[0])
    c = rect.center()
    half = math.hypot(rect.width(), rect.height()) / 2.0
    lines: list[list[P]] = []
    step = max(3.0, step)
    k = -half
    while k <= half:
        p0 = (c.x() + nrm[0] * k, c.y() + nrm[1] * k)
        span = _clip_line_rect(p0, d, rect)
        if span:
            segs = [span]
            if island is not None:
                segs = _subtract_circle(p0, d, span[0], span[1], island[0], island[1])
            for i, (a, b) in enumerate(segs):
                seg = _Seg([P(p0[0] + d[0] * a, p0[1] + d[1] * a), P(p0[0] + d[0] * b, p0[1] + d[1] * b)])
                seg.side = 1 if (i == 1 and len(segs) == 2) else 0
                lines.append(seg)
        k += step
    return lines


def zigzag_path(lines: list[list[P]], one_way: bool = False) -> list[P]:
    """Liga as passadas; trechos separados pela ilha são feitos lado a lado
    (primeiro o lado antes da ilha, depois o outro), como o CAM faz."""
    groups: list[list[list[P]]] = [[], []]
    for seg in lines:
        # raster_segments devolve, por linha, 1 ou 2 trechos (lado da ilha em .side)
        groups[getattr(seg, "side", 0)].append(seg)
    path: list[P] = []
    for group in groups:
        flip = False
        for seg in group:
            a, b = seg[0], seg[1]
            if flip and not one_way:
                a, b = b, a
            path.extend([a, b])
            flip = not flip
    return path


class _Seg(list):
    side = 0


def offset_loops(rect: QtCore.QRectF, step: float, radius: float = 14.0) -> list[list[P]]:
    loops = []
    r = QtCore.QRectF(rect)
    while r.width() > 6 and r.height() > 6:
        loops.append(_rounded_rect_points(r, max(1.0, radius)))
        r = r.adjusted(step, step, -step, -step)
        radius = max(1.0, radius - step * 0.6)
    return loops


def _rounded_rect_points(r: QtCore.QRectF, rad: float, n: int = 6) -> list[P]:
    rad = min(rad, r.width() / 2.0, r.height() / 2.0)
    pts: list[P] = []
    corners = [(r.right() - rad, r.top() + rad, -90.0), (r.right() - rad, r.bottom() - rad, 0.0),
               (r.left() + rad, r.bottom() - rad, 90.0), (r.left() + rad, r.top() + rad, 180.0)]
    for cx, cy, a0 in corners:
        for i in range(n + 1):
            a = math.radians(a0 + 90.0 * i / n)
            pts.append(P(cx + rad * math.cos(a), cy + rad * math.sin(a)))
    pts.append(P(pts[0]))
    return pts


def spiral_path(center: P, rx: float, ry: float, step: float, inward: bool) -> list[P]:
    turns = max(1.0, min(rx, ry) / max(2.0, step))
    n = int(turns * 48)
    pts = []
    for i in range(n + 1):
        f = i / n
        a = f * turns * 2 * math.pi
        pts.append(P(center.x() + rx * f * math.cos(a), center.y() + ry * f * math.sin(a)))
    return list(reversed(pts)) if inward else pts


def path_length(pts: list[P]) -> list[float]:
    acc = [0.0]
    for a, b in zip(pts, pts[1:]):
        acc.append(acc[-1] + math.hypot(b.x() - a.x(), b.y() - a.y()))
    return acc


def point_at(pts: list[P], acc: list[float], s: float) -> tuple[P, int]:
    if not pts:
        return P(0, 0), 0
    s = max(0.0, min(acc[-1], s))
    for i in range(1, len(acc)):
        if acc[i] >= s:
            seg = acc[i] - acc[i - 1]
            f = 0.0 if seg <= 1e-9 else (s - acc[i - 1]) / seg
            a, b = pts[i - 1], pts[i]
            return P(a.x() + (b.x() - a.x()) * f, a.y() + (b.y() - a.y()) * f), i
    return P(pts[-1]), len(pts) - 1


# ------------------------------------------------------------------ widget
class ParamIllustration(QtWidgets.QWidget):
    """Quadro com a ilustração animada do parâmetro em foco."""

    PERIOD_MS = 4200

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(300, 250)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.kind = ""
        self.topic = "pattern"
        self.params: dict[str, Any] = {}
        self.tool: dict[str, Any] = {}
        self._phase = 0.0
        self._elapsed = QtCore.QElapsedTimer()
        self._elapsed.start()
        self._rapid_idx: set[int] = set()
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._tick)
        self.caption = ""

    # ------------------------------------------------------------ API
    def set_context(self, kind: str, topic: str | None = None, params: dict[str, Any] | None = None,
                    tool: dict[str, Any] | None = None) -> None:
        self.kind = str(kind or "")
        if topic:
            self.topic = topic
        if params is not None:
            self.params = params
        if tool is not None:
            self.tool = tool
        self.update()

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()

    def _tick(self) -> None:
        self._phase = (self._elapsed.elapsed() % self.PERIOD_MS) / float(self.PERIOD_MS)
        self.update()

    # ------------------------------------------------------------ util
    def _tool_d(self) -> float:
        try:
            return max(0.1, float(self.tool.get("diameter", 10.0) or 10.0))
        except (TypeError, ValueError):
            return 10.0

    def _pen(self, color: QtGui.QColor, w: float = 2.0, dash: bool = False) -> QtGui.QPen:
        pen = QtGui.QPen(color, w)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        pen.setJoinStyle(QtCore.Qt.RoundJoin)
        if dash:
            pen.setStyle(QtCore.Qt.DashLine)
        return pen

    def _label(self, p: QtGui.QPainter, pos: P, text: str, color: QtGui.QColor = RED, box: bool = True) -> None:
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(text) + 10
        h = fm.height() + 4
        rect = QtCore.QRectF(pos.x() - w / 2, pos.y() - h / 2, w, h)
        if box:
            p.setPen(self._pen(color, 1))
            p.setBrush(QtGui.QColor("#FFFFFF"))
            p.drawRoundedRect(rect, 4, 4)
        p.setPen(color)
        p.drawText(rect, QtCore.Qt.AlignCenter, text)

    def _arrow(self, p: QtGui.QPainter, a: P, b: P, color: QtGui.QColor = RED, both: bool = True) -> None:
        p.setPen(self._pen(color, 2))
        p.drawLine(a, b)
        p.setBrush(color)
        for tip, tail in ((b, a), (a, b)) if both else ((b, a),):
            ang = math.atan2(tip.y() - tail.y(), tip.x() - tail.x())
            l = 8.0
            pts = [tip, P(tip.x() - l * math.cos(ang - 0.4), tip.y() - l * math.sin(ang - 0.4)),
                   P(tip.x() - l * math.cos(ang + 0.4), tip.y() - l * math.sin(ang + 0.4))]
            p.drawPolygon(QtGui.QPolygonF(pts))

    def _animate_path(self, p: QtGui.QPainter, pts: list[P], tool_r: float, phase: float | None = None,
                      color: QtGui.QColor = BLUE) -> P | None:
        if len(pts) < 2:
            return None
        acc = path_length(pts)
        ph = self._phase if phase is None else phase
        here, idx = point_at(pts, acc, acc[-1] * ph)
        p.setBrush(QtCore.Qt.NoBrush)
        p.setPen(self._pen(LIGHT_BLUE, 1.4, dash=True))
        p.drawPolyline(QtGui.QPolygonF(pts))
        # saltos longos entre regiões (passando sobre a ilha) = movimento rápido
        rapid = set(getattr(self, "_rapid_idx", set()) or set())
        done = pts[:idx] + [here]
        p.setPen(self._pen(color, 2.4))
        if not rapid:
            p.drawPolyline(QtGui.QPolygonF(done))
        else:
            for i in range(1, len(done)):
                if i in rapid:
                    p.setPen(self._pen(PURPLE, 1.4, dash=True))
                else:
                    p.setPen(self._pen(color, 2.4))
                p.drawLine(done[i - 1], done[i])
        p.setPen(self._pen(color, 1.6))
        p.setBrush(QtGui.QColor(63, 169, 245, 45))
        p.drawEllipse(here, tool_r, tool_r)
        p.setBrush(color)
        p.drawEllipse(here, 2.5, 2.5)
        return here

    # ------------------------------------------------------------ pintura
    def paintEvent(self, _event: Any) -> None:  # noqa: N802
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(self._pen(QtGui.QColor("#D3DCE6"), 1))
        p.setBrush(QtGui.QColor("#FBFCFE"))
        p.drawRoundedRect(r, 8, 8)
        font = p.font()
        font.setPointSizeF(max(7.0, font.pointSizeF() - 1.0))
        p.setFont(font)
        bold = QtGui.QFont(font)
        bold.setBold(True)
        p.setFont(bold)
        p.setPen(MUTED)
        p.drawText(QtCore.QRectF(r.left() + 10, r.top() + 6, r.width() - 20, 18),
                   QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, "ILUSTRAÇÃO")
        p.setPen(BLUE)
        p.drawText(QtCore.QRectF(r.left() + 10, r.top() + 6, r.width() - 20, 18),
                   QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, TOPIC_TITLES.get(self.topic, "").upper())
        p.setFont(font)
        area = QtCore.QRectF(r.left() + 12, r.top() + 28, r.width() - 24, r.height() - 72)
        self.caption = ""
        draw = getattr(self, f"_draw_{self.topic}", None) or self._draw_pattern
        try:
            draw(p, area)
        except Exception as exc:  # ilustração nunca pode derrubar a janela
            p.setPen(MUTED)
            p.drawText(area, QtCore.Qt.AlignCenter, f"(ilustração indisponível: {exc})")
        p.setPen(TEXT)
        p.drawText(QtCore.QRectF(r.left() + 10, r.bottom() - 42, r.width() - 20, 38),
                   QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter | QtCore.Qt.TextWordWrap, self.caption)
        p.end()

    # ------------------------------------------------------------ cenários de planta
    def _plan_scene(self, p: QtGui.QPainter, area: QtCore.QRectF, island: bool) -> tuple[QtCore.QRectF, Any, float]:
        """Desenha bruto + cavidade (e ilha); devolve (região útil, ilha, escala px/mm)."""
        p.setPen(self._pen(STOCK_EDGE, 1.5))
        p.setBrush(STOCK)
        p.drawRoundedRect(area, 6, 6)
        pocket = area.adjusted(16, 14, -16, -14)
        scale = pocket.width() / 100.0          # cavidade "vale" 100 mm de largura
        p.setBrush(FLOOR)
        p.setPen(self._pen(QtGui.QColor("#5D6B7A"), 1.6))
        p.drawRoundedRect(pocket, 14, 14)
        isl = None
        if island:
            c = P(pocket.center().x() + pocket.width() * 0.18, pocket.center().y())
            rad = min(pocket.width(), pocket.height()) * 0.17
            p.setBrush(STOCK)
            p.drawEllipse(c, rad, rad)
            isl = ((c.x(), c.y()), rad)
        return pocket, isl, scale

    def _pattern_paths(self, region: QtCore.QRectF, isl: Any, scale: float) -> tuple[list[P], dict[str, Any]]:
        kind, prm = self.kind, self.params
        tool_d = self._tool_d()
        step_mm = max(0.05, _f(prm, "passes", "stepover", tool_d * 0.5))
        step = max(6.0, step_mm * scale)
        info: dict[str, Any] = {"step_mm": step_mm, "step": step}
        tool_r = max(4.0, tool_d * scale / 2.0)
        inner = region.adjusted(tool_r, tool_r, -tool_r, -tool_r)
        isl_off = None if isl is None else (isl[0], isl[1] + tool_r)
        if kind == "mill_face":
            pat = _s(prm, "passes", "face_pattern", "lines")
            inner = region.adjusted(-tool_r * 0.6, tool_r, tool_r * 0.6, -tool_r)
            if pat == "spiral":
                inward = _s(prm, "passes", "face_start", "outside_in") == "outside_in"
                c = inner.center()
                info.update(pattern="spiral", inward=inward)
                return spiral_path(c, inner.width() / 2, inner.height() / 2, step, inward), info
            ang = _f(prm, "passes", "pass_angle", 0.0)
            if _s(prm, "geometry", "pass_direction", "x") == "y" and abs(ang) < 1e-9:
                ang = 90.0
            one_way = _s(prm, "geometry", "pass_mode", "zigzag") == "one_way"
            lines = raster_segments(inner, ang, step)
            info.update(pattern="lines", angle=ang, lines=lines)
            return zigzag_path(lines, one_way), info
        pat = (_s(prm, "passes", "rough_pattern", "adaptive") if kind in _ROUGH3D_KINDS
               else _s(prm, "passes", "pocket_pattern", "offset"))
        start = _s(prm, "passes", "pocket_start", "outside_in")
        if pat in ("zigzag", "parallel"):
            ang = _f(prm, "passes", "pocket_angle", 0.0)
            lines = raster_segments(inner, ang, step, isl_off)
            info.update(pattern=pat, angle=ang, lines=lines)
            return zigzag_path(lines, one_way=(pat == "parallel")), info
        if pat == "spiral":
            c = inner.center()
            info.update(pattern="spiral")
            return spiral_path(c, inner.width() / 2, inner.height() / 2, step, start == "outside_in"), info
        loops = offset_loops(inner, step)
        if start == "inside_out":
            loops = list(reversed(loops))
        path: list[P] = []
        for lp in loops:
            path.extend(lp)
        info.update(pattern="offset", loops=loops)
        return path, info

    def _draw_pattern(self, p: QtGui.QPainter, area: QtCore.QRectF, show_step: bool = False,
                      show_angle: bool = False) -> None:
        # Ilha só nos padrões em linhas (mostra o desvio); offset/espiral ficam limpos.
        if self.kind in _ROUGH3D_KINDS and _s(self.params, "passes", "rough_pattern", "adaptive") == "adaptive":
            return self._draw_adaptive(p, area, show_step=show_step)
        island = ((self.kind in ("mill_pocket_2d", "")
                   and _s(self.params, "passes", "pocket_pattern", "offset") in ("zigzag", "parallel"))
                  or (self.kind in _ROUGH3D_KINDS
                      and _s(self.params, "passes", "rough_pattern", "adaptive") in ("zigzag", "parallel")))
        region, isl, scale = self._plan_scene(p, area, island)
        path, info = self._pattern_paths(region, isl, scale)
        tool_r = max(4.0, self._tool_d() * scale / 2.0)
        self._rapid_idx = set()
        if isl is not None:
            (cx, cy), rad = isl
            for i in range(1, len(path)):
                a, b = path[i - 1], path[i]
                dx, dy = b.x() - a.x(), b.y() - a.y()
                L2 = dx * dx + dy * dy
                if L2 < 1e-9:
                    continue
                t = max(0.0, min(1.0, ((cx - a.x()) * dx + (cy - a.y()) * dy) / L2))
                if math.hypot(a.x() + t * dx - cx, a.y() + t * dy - cy) < rad:
                    self._rapid_idx.add(i)
        self._animate_path(p, path, tool_r)
        self._rapid_idx = set()
        pat = info.get("pattern")
        names = {"offset": "Offset (laços do contorno)", "spiral": "Espiral", "zigzag": "Zigue-zague",
                 "parallel": "Paralelo (uma direção)", "lines": "Linhas"}
        if show_step:
            lines = info.get("lines")
            if lines and len(lines) > 2:
                mid = len(lines) // 2
                a0, a1 = lines[mid]
                b0, b1 = lines[mid + 1]
                ax = P((a0.x() + a1.x()) / 2, (a0.y() + a1.y()) / 2)
                ang = math.radians(info.get("angle", 0.0))
                nrm = (math.sin(ang), math.cos(ang))
                bx = P(ax.x() + nrm[0] * info["step"], ax.y() + nrm[1] * info["step"])
                self._arrow(p, ax, bx)
                self._label(p, P(bx.x() + 34, bx.y()), f"{_num(info['step_mm'])} mm")
            elif info.get("loops") and len(info["loops"]) > 1:
                l0, l1 = info["loops"][0], info["loops"][1]
                a = P(l0[0].x(), l0[0].y())
                b = P(a.x(), l1[0].y())
                self._arrow(p, a, b)
                self._label(p, P(a.x() + 34, (a.y() + b.y()) / 2), f"{_num(info['step_mm'])} mm")
            else:
                c = region.center()
                self._arrow(p, P(c.x(), c.y()), P(c.x() + info["step"], c.y()))
                self._label(p, P(c.x() + info["step"] / 2, c.y() - 14), f"{_num(info['step_mm'])} mm")
            self.caption = ("Distância entre passadas vizinhas. Menor = melhor acabamento e menos "
                            "crista, porém mais tempo.")
            return
        if show_angle:
            ang = info.get("angle", 0.0)
            c = P(region.left() + 34, region.bottom() - 26)
            p.setPen(self._pen(PURPLE, 1.6))
            p.drawLine(c, P(c.x() + 60, c.y()))
            p.drawLine(c, P(c.x() + 60 * math.cos(math.radians(ang)), c.y() - 60 * math.sin(math.radians(ang))))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawArc(QtCore.QRectF(c.x() - 36, c.y() - 36, 72, 72), 0, int(ang * 16))
            self._label(p, P(c.x() + 74, c.y() - 22), f"{_num(ang)}°", PURPLE)
            self.caption = "Direção das linhas em relação ao eixo X. Alinhe com o lado maior para menos viradas."
            return
        if self.kind == "mill_face":
            self.caption = (f"{names.get(pat, 'Linhas')}: aplaina o topo; ligações no mesmo nível, por fora "
                            "do bruto, sem levantar a ferramenta.")
        else:
            self.caption = (f"{names.get(pat, pat)}: esvazia a cavidade"
                            + (" desviando da ilha (saltos em rápido)." if isl is not None else "."))

    def _draw_stepover(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        if self.kind == "mill_adaptive" or (
                self.kind in _ROUGH3D_KINDS
                and _s(self.params, "passes", "rough_pattern", "adaptive") == "adaptive"):
            return self._draw_adaptive(p, area, show_step=True)
        self._draw_pattern(p, area, show_step=True)

    def _draw_angle(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        self._draw_pattern(p, area, show_angle=True)

    def _draw_adaptive(self, p: QtGui.QPainter, area: QtCore.QRectF, show_step: bool = False) -> None:
        region, _isl, scale = self._plan_scene(p, area, False)
        tool_r = max(5.0, self._tool_d() * scale / 2.0)
        step_mm = max(0.05, _f(self.params, "passes", "stepover", self._tool_d() * 0.1))
        step = max(3.0, step_mm * scale)
        pts = []
        y = region.top() + tool_r + 4
        x0, x1 = region.left() + tool_r + 4, region.right() - tool_r - 4
        n = 0
        while y < region.bottom() - tool_r:
            xs = [x0 + i * step for i in range(int((x1 - x0) / step) + 1)]
            if n % 2:
                xs = list(reversed(xs))
            for x in xs:
                for k in range(10):
                    a = 2 * math.pi * k / 10
                    pts.append(P(x + tool_r * 0.6 * math.cos(a) * (1 if n % 2 == 0 else -1),
                                 y + tool_r * 0.6 * math.sin(a)))
            y += tool_r * 1.6
            n += 1
        self._animate_path(p, pts, tool_r)
        if show_step:
            a = P(x0 + step * 4, region.top() + tool_r + 4)
            self._arrow(p, a, P(a.x() + step, a.y()))
            self._label(p, P(a.x() + step / 2, a.y() - 16), f"{_num(step_mm)} mm")
        self.caption = ("Trocoides: o passo lateral pequeno mantém o engajamento constante, permitindo "
                        "profundidade grande com menos esforço na ferramenta.")

    def _draw_contour(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        p.setPen(self._pen(STOCK_EDGE, 1.5))
        p.setBrush(STOCK)
        p.drawRoundedRect(area, 6, 6)
        part = area.adjusted(area.width() * 0.22, area.height() * 0.22, -area.width() * 0.22, -area.height() * 0.22)
        p.setBrush(PART)
        p.drawRoundedRect(part, 10, 10)
        scale = part.width() / 60.0
        tool_r = max(5.0, self._tool_d() * scale / 2.0)
        path = _rounded_rect_points(part.adjusted(-tool_r, -tool_r, tool_r, tool_r), 10 + tool_r)
        start = path[0]
        lead = [P(start.x() - 2 * tool_r, start.y() - 2 * tool_r), P(start.x() - tool_r, start.y() - 0.4 * tool_r), start]
        self._animate_path(p, lead + path, tool_r)
        side = _s(self.params, "geometry", "side", "outside")
        self.caption = (f"Segue o perfil {'por fora' if side != 'inside' else 'por dentro'} com o raio "
                        "compensado, em níveis de Z; entrada em arco tangente.")

    def _draw_direction(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        p.setPen(self._pen(STOCK_EDGE, 1.5))
        p.setBrush(STOCK)
        wall = QtCore.QRectF(area.left(), area.center().y(), area.width(), area.height() / 2)
        p.drawRect(wall)
        climb = _s(self.params, "geometry", "direction", "climb") == "climb"
        r = min(area.width(), area.height()) * 0.18
        x = area.left() + r + (area.width() - 2 * r) * self._phase
        c = P(x, wall.top() - r * 0.95)
        p.setPen(self._pen(BLUE, 2))
        p.setBrush(QtGui.QColor(63, 169, 245, 45))
        p.drawEllipse(c, r, r)
        # rotação horária (M03 visto de cima)
        p.setBrush(QtCore.Qt.NoBrush)
        p.setPen(self._pen(PURPLE, 2))
        p.drawArc(QtCore.QRectF(c.x() - r * 0.6, c.y() - r * 0.6, r * 1.2, r * 1.2), 30 * 16, -240 * 16)
        self._arrow(p, P(c.x() + r * 1.2, c.y()), P(c.x() + r * 2.2, c.y()), GREEN, both=False)
        self._label(p, P(c.x() + r * 1.7, c.y() - 14), "avanço", GREEN, box=False)
        self.caption = ("Concordante (climb): o dente entra grosso e sai fino; melhor acabamento e vida "
                        "da ferramenta em CNC." if climb else
                        "Discordante: o dente entra fino e sai grosso; útil em material com casca dura "
                        "ou máquina com folga.")

    def _section_scene(self, p: QtGui.QPainter, area: QtCore.QRectF, depth_mm: float) -> tuple[QtCore.QRectF, float]:
        p.setPen(self._pen(STOCK_EDGE, 1.5))
        p.setBrush(STOCK)
        top = area.top() + area.height() * 0.22
        block = QtCore.QRectF(area.left(), top, area.width(), area.bottom() - top)
        p.drawRect(block)
        scale = (block.height() * 0.75) / max(1.0, depth_mm)
        return block, scale

    def _draw_stepdown(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        depth = 12.0
        step = max(0.1, _f(self.params, "passes", "max_stepdown", 3.0))
        block, scale = self._section_scene(p, area, depth)
        pocket = QtCore.QRectF(block.left() + block.width() * 0.15, block.top(), block.width() * 0.7, depth * scale)
        p.setBrush(QtGui.QColor("#FFFFFF"))
        p.setPen(self._pen(QtGui.QColor("#5D6B7A"), 1.4))
        p.drawRect(pocket)
        n = max(1, int(math.ceil(depth / step - 1e-9)))
        levels = [block.top() + min(depth, step * (i + 1)) * scale for i in range(n)]
        p.setPen(self._pen(LIGHT_BLUE, 1.2, dash=True))
        for y in levels:
            p.drawLine(P(pocket.left(), y), P(pocket.right(), y))
        k = min(n - 1, int(self._phase * n))
        y = levels[k]
        tw = max(10.0, self._tool_d() * scale)
        x = pocket.left() + tw / 2 + (pocket.width() - tw) * ((self._phase * n) % 1.0)
        p.setPen(self._pen(BLUE, 1.6))
        p.setBrush(QtGui.QColor(63, 169, 245, 90))
        p.drawRect(QtCore.QRectF(x - tw / 2, y - 40, tw, 40))
        if n >= 1:
            y0 = block.top()
            self._arrow(p, P(pocket.right() + 16, y0), P(pocket.right() + 16, levels[0]))
            self._label(p, P(pocket.right() + 16, (y0 + levels[0]) / 2), f"{_num(step)} mm")
        self.caption = f"Desce no máximo {_num(step)} mm por nível ({n} níveis neste exemplo de 12 mm)."

    def _draw_stock(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        wall = _f(self.params, "passes", "wall_stock", 0.0)
        floor = _f(self.params, "passes", "floor_stock", 0.0)
        block, scale = self._section_scene(p, area, 10.0)
        pocket = QtCore.QRectF(block.left() + block.width() * 0.2, block.top(), block.width() * 0.6, 10.0 * scale)
        p.setBrush(QtGui.QColor("#FFFFFF"))
        p.setPen(self._pen(QtGui.QColor("#5D6B7A"), 1.4))
        p.drawRect(pocket)
        ws = max(6.0, min(30.0, wall * 40.0)) if wall > 0 else 0.0
        fs = max(6.0, min(24.0, floor * 40.0)) if floor > 0 else 0.0
        hatch = QtGui.QBrush(ORANGE, QtCore.Qt.BDiagPattern)
        p.setPen(self._pen(ORANGE, 1))
        p.setBrush(hatch)
        if ws:
            p.drawRect(QtCore.QRectF(pocket.left(), pocket.top(), ws, pocket.height()))
            p.drawRect(QtCore.QRectF(pocket.right() - ws, pocket.top(), ws, pocket.height()))
            self._label(p, P(pocket.left() + ws + 40, pocket.top() + 18), f"parede {_num(wall)} mm", ORANGE)
        if fs:
            p.drawRect(QtCore.QRectF(pocket.left(), pocket.bottom() - fs, pocket.width(), fs))
            self._label(p, P(pocket.center().x(), pocket.bottom() - fs - 14), f"fundo {_num(floor)} mm", ORANGE)
        if not ws and not fs:
            self._label(p, pocket.center(), "sem sobremetal (acabado)", GREEN)
        self.caption = "Material deixado para a operação de acabamento (exagerado no desenho)."

    def _draw_heights(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        h = self.params.get("heights") or {}
        names = [("clearance", "Clearance", PURPLE), ("retract", "Retração", BLUE), ("feed", "Entrada", GREEN),
                 ("top", "Topo", TEXT), ("bottom", "Fundo", RED)]
        block_top = area.top() + area.height() * 0.55
        p.setPen(self._pen(STOCK_EDGE, 1.5))
        p.setBrush(STOCK)
        p.drawRect(QtCore.QRectF(area.left() + 70, block_top, area.width() - 70, area.bottom() - block_top))
        ys = {"clearance": area.top() + 8, "retract": area.top() + area.height() * 0.30,
              "feed": area.top() + area.height() * 0.45, "top": block_top, "bottom": area.bottom() - 10}
        for key, label, color in names:
            y = ys[key]
            p.setPen(self._pen(color, 1.2, dash=key not in ("top", "bottom")))
            p.drawLine(P(area.left() + 70, y), P(area.right(), y))
            spec = h.get(key) if isinstance(h, dict) else None
            off = ""
            if isinstance(spec, dict):
                off = f" {_num(float(spec.get('offset', 0.0) or 0.0))}"
            p.setPen(color)
            p.drawText(QtCore.QRectF(area.left(), y - 9, 68, 18), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
                       f"{label}{off}")
        # ferramenta: rápido até retração, avanço até o fundo
        x = area.left() + 70 + (area.width() - 70) * 0.5
        ph = self._phase
        if ph < 0.4:
            y = ys["clearance"] + (ys["feed"] - ys["clearance"]) * (ph / 0.4)
            col = PURPLE
        else:
            y = ys["feed"] + (ys["bottom"] - ys["feed"]) * min(1.0, (ph - 0.4) / 0.5)
            col = BLUE
        p.setPen(self._pen(col, 1.6))
        p.setBrush(QtGui.QColor(63, 169, 245, 90))
        p.drawRect(QtCore.QRectF(x - 9, y - 46, 18, 46))
        self.caption = ("Rápido até a entrada; abaixo dela tudo em avanço. Clearance é absoluto; "
                        "as demais partem do bruto/modelo (valores = deslocamentos).")

    def _draw_ramp(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        mode = _s(self.params, "linking", "ramp_type", "linear")
        ang = _f(self.params, "linking", "ramp_angle", 3.0)
        block, _scale = self._section_scene(p, area, 10.0)
        top, bot = block.top(), block.top() + block.height() * 0.75
        width = block.width() * 0.5
        x0 = block.left() + block.width() * 0.25
        n = 4
        pts = []
        for i in range(n * 30 + 1):
            f = i / (n * 30)
            if mode == "helix":
                x = x0 + width / 2 + width / 2 * math.cos(f * n * 2 * math.pi)
            elif mode == "none":
                x = x0 + width / 2
            elif mode == "linear":
                x = x0 + width * f
            else:
                tri = (f * n) % 2.0
                x = x0 + width * (tri if tri <= 1 else 2 - tri)
            pts.append(P(x, top - 20 + (bot - top + 20) * f))
        self._animate_path(p, pts, 6.0)
        if mode != "none":
            self._label(p, P(block.right() - 50, top + 20), f"{_num(ang)}°", PURPLE)
        self.caption = {
            "helix": "Hélice: desce girando dentro da área; a mais suave para a ferramenta.",
            "none": "Mergulho reto: só com ferramenta de corte ao centro ou pré-furo.",
            "linear": "Rampa linear: desce no ângulo indicado ao longo de uma reta.",
        }.get(mode, "Rampa em zigue-zague: desce no ângulo indicado indo e voltando numa linha.")

    def _draw_lead(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        p.setPen(self._pen(STOCK_EDGE, 1.5))
        p.setBrush(PART)
        wall_y = area.center().y() + 20
        p.drawRect(QtCore.QRectF(area.left(), wall_y, area.width(), area.bottom() - wall_y))
        size = max(4.0, _f(self.params, "linking", "lead_in_size", 3.0)) * 6.0
        tool_r = 12.0
        y = wall_y - tool_r
        cx = area.left() + area.width() * 0.3
        pts = [P(cx - size, y - size)]
        for i in range(13):
            a = math.pi + (math.pi / 2) * i / 12
            pts.append(P(cx + size * math.cos(a), y - size - size * math.sin(a) + 0))
        pts = [P(cx - size, y - size * 2)] + [P(cx - size + size * math.sin(math.pi / 2 * i / 12),
                                                  y - size + size * (1 - math.cos(math.pi / 2 * i / 12)))
                                                for i in range(13)]
        pts.append(P(area.right() - area.width() * 0.3, y))
        end = pts[-1]
        pts += [P(end.x() + size * math.sin(math.pi / 2 * i / 12), y - size * (1 - math.cos(math.pi / 2 * i / 12)))
                for i in range(1, 13)]
        self._animate_path(p, pts, tool_r)
        self.caption = "Entra e sai em arco tangente à parede: sem marca no ponto de entrada."

    def _draw_tabs(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        block, scale = self._section_scene(p, area, 10.0)
        cut_y = block.top() + 10.0 * scale
        th = max(6.0, _f(self.params, "passes", "tab_height", 2.0) * scale)
        tw = max(10.0, _f(self.params, "passes", "tab_width", 6.0) * scale * 0.5)
        p.setBrush(QtGui.QColor("#FFFFFF"))
        p.setPen(self._pen(QtGui.QColor("#5D6B7A"), 1.4))
        p.drawRect(QtCore.QRectF(block.left(), block.top(), block.width(), cut_y - block.top()))
        p.setBrush(ORANGE)
        for fx in (0.3, 0.7):
            x = block.left() + block.width() * fx
            p.drawRect(QtCore.QRectF(x - tw / 2, cut_y - th, tw, th))
        pts = []
        for i in range(101):
            x = block.left() + block.width() * i / 100
            yy = cut_y
            for fx in (0.3, 0.7):
                if abs(x - (block.left() + block.width() * fx)) < tw / 2 + 4:
                    yy = cut_y - th
            pts.append(P(x, yy))
        self._animate_path(p, pts, 5.0)
        self.caption = "Abas: a ferramenta sobe sobre elas no último nível e a peça fica presa ao bruto."

    def _draw_linking(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        block, scale = self._section_scene(p, area, 10.0)
        keep = bool(_lookup(self.params, "linking", "keep_down"))
        y = block.top() + 4.0 * scale
        a = P(block.left() + block.width() * 0.2, y)
        b = P(block.left() + block.width() * 0.8, y)
        if keep:
            pts = [P(a.x(), y - 40), a, P(a.x() + 20, y), P(b.x() - 20, y), b, P(b.x(), y - 40)]
        else:
            pts = [P(a.x(), y - 40), a, P(a.x(), area.top() + 4), P(b.x(), area.top() + 4), b, P(b.x(), y - 40)]
        self._animate_path(p, pts, 6.0, color=GREEN if keep else BLUE)
        self.caption = ("Permanecer embaixo: liga as regiões no nível de corte quando o caminho é livre "
                        "(verificado contra a peça)." if keep else
                        "Sobe até a retração entre regiões. Ative 'permanecer embaixo' para economizar tempo.")

    def _draw_feeds(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        c = area.center()
        r = min(area.width(), area.height()) * 0.3
        p.setPen(self._pen(BLUE, 2))
        p.setBrush(QtGui.QColor(63, 169, 245, 40))
        p.drawEllipse(c, r, r)
        z = int(self.tool.get("flutes", 4) or 4) if self.tool else 4
        rot = self._phase * 2 * math.pi
        for k in range(max(1, z)):
            a = rot + 2 * math.pi * k / max(1, z)
            p.drawLine(c, P(c.x() + r * math.cos(a), c.y() + r * math.sin(a)))
        rpm = _lookup(self.params, "cutting", "rpm") or ""
        self._label(p, P(c.x(), c.y() - r - 14), f"n = {rpm} rpm" if rpm else "rotação", PURPLE)
        self._arrow(p, P(c.x() + r + 8, c.y()), P(c.x() + r + 60, c.y()), GREEN, both=False)
        self._label(p, P(c.x() + r + 36, c.y() + 16), "Vf", GREEN, box=False)
        self.caption = f"Vc = π·D·n/1000   ·   Vf = fz · z · n  ({z} canais)."

    def _draw_tolerance(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        c = P(area.center().x(), area.bottom() + area.height() * 0.4)
        r = area.height() * 1.1
        p.setPen(self._pen(PART.darker(140), 2))
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawArc(QtCore.QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), 50 * 16, 80 * 16)
        tol = max(0.001, _f(self.params, "passes", "tolerance", 0.01))
        n = int(max(3, min(24, 3 / math.sqrt(tol / 0.01))))
        pts = [P(c.x() + r * math.cos(math.radians(50 + 80 * i / n)), c.y() - r * math.sin(math.radians(50 + 80 * i / n)))
               for i in range(n + 1)]
        self._animate_path(p, pts, 4.0)
        self.caption = f"Curvas viram segmentos com desvio de até {_num(tol)} mm. Menor = mais pontos e mais suave."

    def _draw_drill(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        cycle = _s(self.params, "geometry", "drill_cycle", "drill")
        depth = 20.0
        block, scale = self._section_scene(p, area, depth)
        d = max(12.0, self._tool_d() * scale)
        cx = block.center().x()
        hole = QtCore.QRectF(cx - d / 2, block.top(), d, depth * scale)
        p.setBrush(QtGui.QColor("#FFFFFF"))
        p.setPen(self._pen(QtGui.QColor("#5D6B7A"), 1.4))
        p.drawRect(hole)
        top, bot = block.top(), block.top() + depth * scale
        rz = top - 18
        peck = max(1.0, _f(self.params, "passes", "peck_depth", 5.0)) * scale
        zs = [rz]
        if cycle in ("peck", "chip_break"):
            z = top
            while z < bot - 1e-6:
                z = min(bot, z + peck)
                zs.append(z)
                if z < bot:
                    zs.append(rz if cycle == "peck" else z - 6)
        else:
            zs.append(bot)
        zs.append(rz)
        pts = [P(cx, z) for z in zs]
        acc = path_length(pts)
        here, _i = point_at(pts, acc, acc[-1] * self._phase)
        p.setPen(self._pen(LIGHT_BLUE, 1, dash=True))
        p.drawLine(P(cx - d, rz), P(cx + d, rz))
        p.setPen(MUTED)
        p.drawText(QtCore.QRectF(cx + d, rz - 9, 60, 18), QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, "plano R")
        p.setPen(self._pen(BLUE, 1.6))
        p.setBrush(QtGui.QColor(63, 169, 245, 110))
        tip = here.y()
        p.drawPolygon(QtGui.QPolygonF([P(cx - d / 2 + 1, tip - 60), P(cx + d / 2 - 1, tip - 60),
                                       P(cx + d / 2 - 1, tip - d * 0.3), P(cx, tip), P(cx - d / 2 + 1, tip - d * 0.3)]))
        if cycle in ("tap", "tap_left"):
            p.setPen(self._pen(PURPLE, 1))
            for k in range(int(depth * scale / 6)):
                yy = top + k * 6
                p.drawLine(P(cx - d / 2, yy), P(cx + d / 2, yy + 3))
        if cycle == "fine_bore":
            self._arrow(p, P(cx, bot - 6), P(cx - 14, bot - 6), RED, both=False)
        texts = {
            "drill": "Furo direto (G81): desce em avanço e sai em rápido.",
            "counterbore": "Com espera no fundo (G82): limpa o fundo/rebaixo.",
            "chip_break": "Quebra-cavaco (G73): pequenos recuos dentro do furo para quebrar o cavaco.",
            "peck": "Pica-pau (G83): sai até o plano R a cada incremento para tirar o cavaco.",
            "tap": "Rosca direita com macho (G84): F = rotação × passo; sai invertendo o fuso.",
            "tap_left": "Rosca esquerda (G74): fuso reverso (M04).",
            "ream": "Alargar (G85): entra e sai em avanço para não riscar a parede.",
            "bore": "Mandrilar (G86): para o fuso no fundo e sai em rápido.",
            "fine_bore": "Mandrilamento fino (G76): orienta o fuso e afasta a ponta antes de sair.",
        }
        self.caption = texts.get(cycle, "Ciclo de furação.")

    def _draw_helix(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        by_angle = _s(self.params, "geometry", "bore_pitch_mode", "pitch") == "angle"
        pitch = max(0.05, _f(self.params, "geometry", "bore_pitch", 1.0))
        block, scale = self._section_scene(p, area, 10.0)
        d = block.width() * 0.45
        cx = block.center().x()
        bot = block.top() + 10.0 * scale
        p.setBrush(QtGui.QColor("#FFFFFF"))
        p.setPen(self._pen(QtGui.QColor("#5D6B7A"), 1.4))
        p.drawRect(QtCore.QRectF(cx - d / 2, block.top(), d, bot - block.top()))
        turns = max(1.0, min(8.0, 10.0 / max(0.2, pitch)))
        pts = []
        n = int(turns * 40)
        tool_r = max(6.0, d * 0.22)
        for i in range(n + 1):
            f = i / n
            pts.append(P(cx + (d / 2 - tool_r) * math.cos(f * turns * 2 * math.pi), block.top() - 6 + (bot - block.top() + 6) * f))
        pts += [P(cx + (d / 2 - tool_r) * math.cos(2 * math.pi * k / 40), bot) for k in range(41)]
        pts.append(P(cx, bot))
        self._animate_path(p, pts, tool_r)
        self._label(p, P(block.right() - 50, block.top() + 16),
                    f"{_num(_f(self.params, 'geometry', 'bore_ramp_angle', 3.0))}°" if by_angle else f"{_num(pitch)} mm/volta",
                    PURPLE)
        self.caption = ("A fresa desce em hélice pela parede e abre um furo maior que ela; volta completa "
                        "no fundo e sai pelo centro.")

    def _draw_circle(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        self._draw_helix(p, area)
        self.caption = "Passes circulares em degraus de Z (furo interno ou pino externo)."

    def _draw_thread(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        self._draw_helix(p, area)
        self.caption = "A fresa de rosca percorre uma hélice com o passo da rosca (1 volta por passo)."

    def _line_job(self, p: QtGui.QPainter, area: QtCore.QRectF, color_band: QtGui.QColor | None = None,
                  band: float = 0.0) -> None:
        p.setPen(self._pen(STOCK_EDGE, 1.5))
        p.setBrush(STOCK)
        p.drawRoundedRect(area, 6, 6)
        pts = [P(area.left() + 20 + (area.width() - 40) * i / 60,
                 area.center().y() + area.height() * 0.25 * math.sin(i / 60 * 2 * math.pi)) for i in range(61)]
        if color_band is not None and band > 0:
            p.setPen(self._pen(color_band, band))
            p.drawPolyline(QtGui.QPolygonF(pts))
        self._animate_path(p, pts, 6.0)

    def _draw_slot(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        self._line_job(p, area, QtGui.QColor("#FFFFFF"), 18.0)
        self.caption = "Canal da largura da ferramenta ao longo da linha, em níveis de profundidade."

    def _draw_trace(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        self._line_job(p, area)
        self.caption = "O centro da ferramenta segue exatamente a linha selecionada (sem compensar o raio)."

    def _draw_engrave(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        self._line_job(p, area, QtGui.QColor("#FFFFFF"), 6.0)
        self.caption = "Gravação com ponta em V: a largura do traço depende da profundidade e do ângulo."

    def _draw_chamfer(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        block, scale = self._section_scene(p, area, 10.0)
        w = max(8.0, _f(self.params, "passes", "chamfer_width", 1.0) * 14.0)
        corner = P(block.left() + block.width() * 0.6, block.top())
        p.setBrush(QtGui.QColor("#FBFCFE"))
        p.setPen(QtCore.Qt.NoPen)
        p.drawPolygon(QtGui.QPolygonF([P(corner.x() - w, corner.y()), corner, P(corner.x(), corner.y() + w)]))
        p.setPen(self._pen(ORANGE, 2))
        p.drawLine(P(corner.x() - w, corner.y()), P(corner.x(), corner.y() + w))
        x = corner.x() - w / 2
        y = corner.y() + w / 2
        bob = 4 * math.sin(self._phase * 2 * math.pi)
        p.setPen(self._pen(BLUE, 1.6))
        p.setBrush(QtGui.QColor(63, 169, 245, 110))
        p.drawPolygon(QtGui.QPolygonF([P(x - 30, y - 50 + bob), P(x + 30, y - 50 + bob), P(x + 30, y - 30 + bob),
                                       P(x + w * 0.2, y + w * 0.2 + bob), P(x - 30, y - 30 + bob)]))
        self._label(p, P(corner.x() + 40, corner.y() + 14), f"{_num(_f(self.params, 'passes', 'chamfer_width', 1.0))} mm",
                    ORANGE)
        self.caption = "Quebra a quina com a ponta em V; a profundidade sai do ângulo da ponta."

    def _draw_lathe(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        axis_y = area.bottom() - 8
        p.setPen(self._pen(MUTED, 1, dash=True))
        p.drawLine(P(area.left(), axis_y), P(area.right(), axis_y))
        p.setPen(self._pen(STOCK_EDGE, 1.5))
        p.setBrush(STOCK)
        p.drawRect(QtCore.QRectF(area.left() + 20, area.top() + 20, area.width() - 40, axis_y - area.top() - 20))
        prof = [P(area.right() - 20, area.top() + 60), P(area.left() + area.width() * 0.55, area.top() + 60),
                P(area.left() + area.width() * 0.45, area.top() + 40), P(area.left() + 20, area.top() + 40)]
        p.setBrush(PART)
        p.drawPolygon(QtGui.QPolygonF(prof + [P(area.left() + 20, axis_y), P(area.right() - 20, axis_y)]))
        self._animate_path(p, [P(area.right(), area.top() + 26)] + prof, 5.0)
        self.caption = "Torneamento: a ferramenta segue o perfil da peça (meia seção, eixo embaixo)."

    def _draw_wire(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        p.setPen(self._pen(STOCK_EDGE, 1.5))
        p.setBrush(STOCK)
        plate = area.adjusted(30, area.height() * 0.3, -30, -area.height() * 0.2)
        p.drawRect(plate)
        taper = _f(self.params, "passes", "wire_taper_angle", 0.0)
        x = plate.left() + plate.width() * (0.2 + 0.6 * self._phase)
        dx = math.tan(math.radians(taper)) * plate.height()
        p.setPen(self._pen(QtGui.QColor("#F2B134"), 2.5))
        p.drawLine(P(x - dx / 2, area.top() + 6), P(x + dx / 2, area.bottom() - 6))
        self.caption = ("Fio atravessa a placa; com conicidade o guia superior se desloca (U/V)."
                        if taper else "Fio vertical cortando o contorno com compensação de fio + gap.")

    def _draw_mill3d(self, p: QtGui.QPainter, area: QtCore.QRectF) -> None:
        p.setPen(self._pen(STOCK_EDGE, 1.5))
        p.setBrush(STOCK)
        p.drawRoundedRect(area, 6, 6)
        c = area.center()
        p.setBrush(PART)
        p.drawEllipse(c, area.width() * 0.3, area.height() * 0.3)
        lines = raster_segments(area.adjusted(12, 12, -12, -12), 0.0, 12.0)
        self._animate_path(p, zigzag_path(lines), 6.0)
        self.caption = "Fresamento 3D: a ferramenta acompanha a superfície (paralelo, waterline, scallop…)."
