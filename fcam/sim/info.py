"""Barra de informação e avisos flutuantes da verificação/simulação."""

from __future__ import annotations

from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore


_INFO_STYLE = (
    "QWidget#FcamSimInfoBar { background:#1F2A36; border-top:1px solid #31404F; }"
    "QLabel { color:#E7EEF5; font-size:12px; padding:2px 5px; }"
    "QLabel#SimInfoStrong { font-weight:700; color:#FFFFFF; }"
    "QLabel#SimInfoOk { color:#4ADE80; font-weight:600; }"
    "QLabel#SimInfoBad { color:#FF6B6B; font-weight:700; }"
    "QPushButton { background:#2B3A49; color:#E7EEF5; border:1px solid #41556A;"
    " border-radius:4px; padding:3px 8px; font-size:11px; }"
    "QPushButton:hover { background:#35495C; }"
)


class SimInfoBar(QtWidgets.QWidget):
    def __init__(self, parent: Any | None = None, *, compact: bool = False):
        super().__init__(parent)
        self.setObjectName("FcamSimInfoBar")
        self.setStyleSheet(_INFO_STYLE)
        self.setFixedHeight(30)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 8, 2)
        layout.setSpacing(4)
        self.labels: dict[str, QtWidgets.QLabel] = {}
        for key in ("operation", "tool", "point", "move", "coords", "feed", "speed"):
            lbl = QtWidgets.QLabel("")
            if key in ("operation", "tool"):
                lbl.setObjectName("SimInfoStrong")
            layout.addWidget(lbl)
            if key not in ("speed", "coords"):
                sep = QtWidgets.QLabel("|")
                sep.setStyleSheet("color:#6B7B8C;")
                layout.addWidget(sep)
            self.labels[key] = lbl
        layout.addStretch(1)
        self.collision_label = QtWidgets.QLabel("● Sem colisão")
        self.collision_label.setObjectName("SimInfoOk")
        layout.addWidget(self.collision_label)
        self.copy_btn = QtWidgets.QPushButton("Copiar")
        self.copy_btn.setToolTip("Copiar coordenadas e dados da posição")
        self.copy_btn.clicked.connect(self.copy_coordinates)
        layout.addWidget(self.copy_btn)
        self._plain_text = ""

    def set_info(self, info: dict[str, Any], wcs: tuple[float, float, float],
                 collision: dict[str, Any] | None = None) -> None:
        family = str(info.get("family", "milling"))
        self.labels["operation"].setText(str(info.get("operation", "—")))
        tool_num = int(info.get("tool_number", 0) or 0)
        self.labels["tool"].setText(
            f"T{tool_num:02d} · {info.get('tool', '—')} Ø{float(info.get('tool_diameter', 0.0)):g}"
        )
        self.labels["point"].setText(f"Ponto {int(info.get('point_index', 0)) + 1}/{int(info.get('total_points', 0))}")
        self.labels["move"].setText(str(info.get("move_label", "—")))
        if family == "turning":
            # No torno: X em diâmetro (2 x raio) e Z ao longo do eixo.
            coords = f"X {2.0 * float(wcs[0]):.3f}  Z {float(wcs[2]):.3f}"
        elif family == "wire":
            coords = f"X {float(wcs[0]):.3f}  Y {float(wcs[1]):.3f}"
        else:
            coords = f"X {float(wcs[0]):.3f}  Y {float(wcs[1]):.3f}  Z {float(wcs[2]):.3f}"
        self.labels["coords"].setText(coords)
        feed = float(info.get("feed", 0.0) or 0.0)
        rpm = float(info.get("rpm", 0.0) or 0.0)
        self.labels["feed"].setText(f"F {feed:g}")
        self.labels["speed"].setText(f"S {rpm:g}")
        collision = collision or {}
        if collision.get("collision"):
            names = collision.get("colliding", [])
            translated = []
            for n in names:
                translated.append({"cut": "corte", "shank": "haste", "holder": "suporte"}.get(n, n))
            self.collision_label.setText("● Colisão: " + ", ".join(translated))
            self.collision_label.setObjectName("SimInfoBad")
        else:
            # menor distância de haste/suporte até a peça (se disponíveis)
            dists = collision.get("distances") or {}
            parts = []
            for key, label in (("shank", "haste"), ("holder", "suporte")):
                if key in dists and dists[key] < 1e9:
                    parts.append(f"{label} a {dists[key]:.1f} mm da peça")
            suffix = (" · " + ", ".join(parts)) if parts else ""
            self.collision_label.setText("● Sem colisão" + suffix)
            self.collision_label.setObjectName("SimInfoOk")
        self.collision_label.setStyleSheet("")
        self.collision_label.style().unpolish(self.collision_label)
        self.collision_label.style().polish(self.collision_label)
        self._plain_text = (
            f"{self.labels['operation'].text()} | {self.labels['tool'].text()} | "
            f"{self.labels['point'].text()} | {self.labels['move'].text()} | {coords} | "
            f"F {feed:g} | S {rpm:g} | {self.collision_label.text().replace('● ', '')}"
        )

    def plain_text(self) -> str:
        return self._plain_text

    def copy_coordinates(self) -> None:
        try:
            QtWidgets.QApplication.clipboard().setText(self._plain_text)
        except Exception:
            pass

    def copy_values(self) -> str:
        return self._plain_text


def make_hint_label(parent: Any, text: str) -> Any:
    lbl = QtWidgets.QLabel(parent)
    lbl.setText(text)
    lbl.setWordWrap(True)
    lbl.setStyleSheet(
        "background-color:#FFF8E1; color:#4A3B00; border:1px solid #E2C56B; border-radius:5px;"
        " padding:6px 10px; font-size:12px;"
    )
    lbl.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
    lbl.show()
    return lbl
