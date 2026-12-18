"""Simulação simples da trajetória com a ferramenta antes do G-code."""

from __future__ import annotations

from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from . import operation_params as op
from .icons import icon_path
from .toolpath import operation_toolpath, stock_context_for_setup
from .tool_manager import app_style


def _dist(a: dict[str, Any], b: dict[str, Any]) -> float:
    return ((float(a.get("x", 0.0)) - float(b.get("x", 0.0))) ** 2 +
            (float(a.get("y", 0.0)) - float(b.get("y", 0.0))) ** 2 +
            (float(a.get("z", 0.0)) - float(b.get("z", 0.0))) ** 2) ** 0.5


def simulate_operation(operation: Any) -> dict[str, Any]:
    """Calcula estatísticas e valida rápido/retração da trajetória gerada."""
    data = operation_toolpath(operation)
    moves = data.get("moves") if isinstance(data, dict) else None
    result: dict[str, Any] = {
        "ok": False, "error": "", "moves": moves if isinstance(moves, list) else [],
        "move_count": 0, "cut_length": 0.0, "rapid_length": 0.0, "plunge_length": 0.0,
        "ramp_length": 0.0, "duration_s": 0.0, "levels": [], "warnings": [],
        "rapid_below_retract": False,
        "retract_policy": data.get("retract_policy") if isinstance(data, dict) else None,
        "retract_policy_applied": bool(data.get("retract_policy_applied", False)) if isinstance(data, dict) else False,
        "link_counts": dict(data.get("link_counts") or {}) if isinstance(data, dict) else {},
    }
    if not isinstance(moves, list) or not moves:
        result["error"] = "A operação não tem trajetória gerada para simular."
        return result
    setup = getattr(operation, "Setup", None)
    ctx = stock_context_for_setup(setup)
    params = op.merge_parameters(operation.Proxy.get_parameters(operation))
    heights = op.resolved_heights(params, ctx, setup)
    retract = float(heights.get("retract", 0.0))
    tool_obj = getattr(operation, "Tool", None)
    try:
        tool = tool_obj.Proxy.get_tool_data(tool_obj) if tool_obj is not None else {}
    except Exception:
        tool = {}
    cutting = params.get("cutting", {})
    feed_rate = max(1.0, op.effective_feed_rate(params, tool))
    plunge_feed = max(1.0, float(cutting.get("plunge_feed", 0.0)) or feed_rate * 0.5)
    ramp_feed = max(1.0, float(cutting.get("ramp_feed", 0.0)) or feed_rate * 0.6)
    rapid_feed = 5000.0
    cut_len = rapid_len = plunge_len = ramp_len = 0.0
    duration = 0.0
    for prev, cur in zip(moves, moves[1:]):
        seg = _dist(prev, cur)
        typ = str(cur.get("type", "cut"))
        if typ == "dwell":
            duration += max(0.0, float(cur.get("seconds", 0.0) or 0.0))
            continue
        if typ == "rapid":
            rapid_len += seg
            duration += seg / rapid_feed * 60.0
            if float(cur.get("z", 0.0)) < retract - 1e-4:
                result["rapid_below_retract"] = True
        elif typ == "retract":
            duration += seg / rapid_feed * 60.0
        elif typ in ("plunge", "tap"):
            plunge_len += seg
            duration += seg / plunge_feed * 60.0
        elif typ == "ramp":
            ramp_len += seg
            duration += seg / ramp_feed * 60.0
        else:
            cut_len += seg
            duration += seg / feed_rate * 60.0
    link_unsafe = int((result.get("link_counts") or {}).get("UNSAFE", 0) or 0)
    result.update({
        "ok": (not result["rapid_below_retract"]) and link_unsafe == 0,
        "move_count": len(moves),
        "cut_length": round(cut_len, 3),
        "rapid_length": round(rapid_len, 3),
        "plunge_length": round(plunge_len, 3),
        "ramp_length": round(ramp_len, 3),
        "duration_s": round(duration, 2),
        "levels": data.get("levels", []),
        "warnings": list(data.get("warnings", []) or []),
        "tool": {
            "name": tool.get("name", ""), "diameter": float(tool.get("diameter", 0.0)),
            "radius": float(tool.get("diameter", 0.0)) / 2.0,
        },
    })
    if result["rapid_below_retract"]:
        result["error"] = "Rápido abaixo do plano de retração detectado na simulação."
    elif link_unsafe:
        result["error"] = (
            f"{link_unsafe} ligação(ões) UNSAFE detectada(s) na verificação de colisão das ligações."
        )
    return result


class PathCanvas(QtWidgets.QWidget):
    """Prévia 2D da trajetória com a ferramenta na posição atual."""

    def __init__(self, moves: list[dict[str, Any]], parent: QtWidgets.QWidget | None = None):
        super().__init__(parent)
        self._moves = moves
        self._index = 0
        self._radius = 5.0
        self.setMinimumHeight(260)
        self._bounds = self._calc_bounds()

    def _calc_bounds(self) -> tuple[float, float, float, float]:
        if not self._moves:
            return (-10.0, 10.0, -10.0, 10.0)
        xs = [float(m.get("x", 0.0)) for m in self._moves]
        ys = [float(m.get("y", 0.0)) for m in self._moves]
        xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
        if xmax - xmin < 1.0:
            xmin -= 1.0; xmax += 1.0
        if ymax - ymin < 1.0:
            ymin -= 1.0; ymax += 1.0
        pad = max(xmax - xmin, ymax - ymin) * 0.08 + 1.0
        return (xmin - pad, xmax + pad, ymin - pad, ymax + pad)

    def set_progress(self, index: int) -> None:
        self._index = max(0, min(len(self._moves) - 1, int(index)))
        self.update()

    def set_tool_radius(self, radius: float) -> None:
        self._radius = max(0.1, float(radius))
        self.update()

    def paintEvent(self, event: Any) -> None:  # noqa: N802
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        rect = QtCore.QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        p.fillRect(rect, QtGui.QColor("#FFFFFF"))
        p.setPen(QtGui.QPen(QtGui.QColor("#D3DCE6"), 1.0))
        p.drawRoundedRect(rect, 8.0, 8.0)
        if not self._moves:
            p.setPen(QtGui.QColor("#64748B"))
            p.drawText(rect, QtCore.Qt.AlignCenter, "Sem trajetória")
            p.end()
            return
        xmin, xmax, ymin, ymax = self._bounds
        w = max(1e-6, xmax - xmin)
        h = max(1e-6, ymax - ymin)
        margin = 14.0
        scale = min((rect.width() - 2 * margin) / w, (rect.height() - 2 * margin) / h)

        def to_px(x: float, y: float) -> QtCore.QPointF:
            return QtCore.QPointF(
                rect.left() + margin + (x - xmin) * scale,
                rect.bottom() - margin - (y - ymin) * scale,
            )

        colors = {
            "rapid": "#E09A1A", "retract": "#E09A1A", "plunge": "#7A47D1",
            "ramp": "#FF7A1A", "lead_in": "#1F9D62", "lead_out": "#1F9D62",
            "cut": "#0B7AF0", "tap": "#0B7AF0",
        }
        for idx in range(1, min(len(self._moves), self._index + 1)):
            a, b = self._moves[idx - 1], self._moves[idx]
            typ = str(b.get("type", "cut"))
            pen = QtGui.QPen(QtGui.QColor(colors.get(typ, "#0B7AF0")), 1.6)
            if typ in ("rapid", "retract"):
                pen.setStyle(QtCore.Qt.DashLine)
            p.setPen(pen)
            p.drawLine(to_px(float(a.get("x", 0.0)), float(a.get("y", 0.0))),
                       to_px(float(b.get("x", 0.0)), float(b.get("y", 0.0))))
        cur = self._moves[self._index]
        pos = to_px(float(cur.get("x", 0.0)), float(cur.get("y", 0.0)))
        rad = max(3.0, self._radius * scale)
        p.setPen(QtGui.QPen(QtGui.QColor("#1F2D3D"), 1.5))
        p.setBrush(QtGui.QColor(11, 132, 255, 55))
        p.drawEllipse(pos, rad, rad)
        p.setBrush(QtGui.QColor("#1F2D3D"))
        p.drawEllipse(pos, 2.5, 2.5)
        p.setPen(QtGui.QColor("#62748A"))
        p.drawText(QtCore.QRectF(rect.left() + 10, rect.bottom() - 20, rect.width() - 20, 16),
                   QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter,
                   f"Movimento {self._index + 1} de {len(self._moves)} · {cur.get('type', 'cut')} · "
                   f"X {float(cur.get('x', 0.0)):.2f}  Y {float(cur.get('y', 0.0)):.2f}  Z {float(cur.get('z', 0.0)):.2f}")
        p.end()


class SimulationDialog(QtWidgets.QDialog):
    """Janela de simulação da trajetória: play/pausa, passo, barra de progresso e prévia 2D."""

    def __init__(self, operation: Any, parent: QtWidgets.QWidget | None = None):
        super().__init__(parent)
        self._operation = operation
        self._data = operation_toolpath(operation)
        self._moves = list(self._data.get("moves", []) or [])
        self._stats = simulate_operation(operation)
        self._index = 0
        self._playing = False
        self.setWindowTitle("FCam — Simular trajetória")
        self.setWindowIcon(QtGui.QIcon(icon_path("simulate")))
        self.setStyleSheet(app_style())
        self.resize(760, 560)
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        title = QtWidgets.QLabel(f"Simulação — {getattr(operation, 'Label', 'Operação')}")
        title.setStyleSheet("font-size: 16px; font-weight: 700;")
        root.addWidget(title)
        self.canvas = PathCanvas(self._moves)
        radius = float(self._stats.get("tool", {}).get("radius", 5.0) or 5.0)
        self.canvas.set_tool_radius(radius)
        root.addWidget(self.canvas, 1)
        info = QtGui.QFontMetrics(self.font())
        self.info_label = QtWidgets.QLabel("")
        self.info_label.setObjectName("Muted")
        self.info_label.setWordWrap(True)
        root.addWidget(self.info_label)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, max(0, len(self._moves) - 1))
        self.slider.valueChanged.connect(self.set_index)
        root.addWidget(self.slider)
        row = QtWidgets.QHBoxLayout()
        self.play_btn = QtWidgets.QPushButton("Iniciar")
        self.play_btn.setIcon(QtGui.QIcon(icon_path("simulate")))
        self.play_btn.clicked.connect(self.toggle_play)
        row.addWidget(self.play_btn)
        self.step_btn = QtWidgets.QPushButton("Passo")
        self.step_btn.clicked.connect(self.step)
        row.addWidget(self.step_btn)
        self.speed_spin = QtWidgets.QSpinBox()
        self.speed_spin.setRange(10, 2000)
        self.speed_spin.setValue(250)
        self.speed_spin.setSuffix(" mov/min")
        row.addWidget(QtWidgets.QLabel("Velocidade"))
        row.addWidget(self.speed_spin)
        row.addStretch(1)
        close_btn = QtWidgets.QPushButton("Fechar")
        close_btn.clicked.connect(self.close)
        row.addWidget(close_btn)
        root.addLayout(row)
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self.step)
        if not self._moves:
            self.play_btn.setEnabled(False)
            self.step_btn.setEnabled(False)
            self.slider.setEnabled(False)
        self.set_index(0)

    def set_index(self, index: int) -> None:
        self._index = max(0, min(len(self._moves) - 1, int(index))) if self._moves else 0
        if self.slider.value() != self._index:
            self.slider.blockSignals(True)
            self.slider.setValue(self._index)
            self.slider.blockSignals(False)
        self.canvas.set_progress(self._index)
        stats = self._stats
        if self._moves:
            cur = self._moves[self._index]
            text = (
                f"Movimento {self._index + 1}/{len(self._moves)} · {cur.get('type', 'cut')} · "
                f"X {float(cur.get('x', 0.0)):.2f} · Y {float(cur.get('y', 0.0)):.2f} · Z {float(cur.get('z', 0.0)):.2f} mm"
            )
        else:
            text = stats.get("error") or "Sem movimentos."
        if self._moves and stats.get("ok"):
            text += (
                f" · corte {stats.get('cut_length', 0.0):.1f} mm · rápido {stats.get('rapid_length', 0.0):.1f} mm · "
                f"tempo ~{stats.get('duration_s', 0.0):.1f} s"
            )
        if stats.get("warnings"):
            text += " — aviso: " + str(stats["warnings"][0])
        self.info_label.setText(text)

    def step(self) -> None:
        if not self._moves:
            return
        if self._index < len(self._moves) - 1:
            self.set_index(self._index + 1)
        else:
            self.pause()

    def toggle_play(self) -> None:
        if self._playing:
            self.pause()
        else:
            self.play()

    def play(self) -> None:
        if not self._moves:
            return
        if self._index >= len(self._moves) - 1:
            self.set_index(0)
        self._playing = True
        self.play_btn.setText("Pausar")
        self._timer.start(max(15, int(60000 / max(10, self.speed_spin.value()))))

    def pause(self) -> None:
        self._playing = False
        self._timer.stop()
        self.play_btn.setText("Iniciar")

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self.pause()
        super().closeEvent(event)
