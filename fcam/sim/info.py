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
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.setStyleSheet(_INFO_STYLE)
        self.setFixedHeight(30)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 8, 2)
        layout.setSpacing(4)
        self.labels: dict[str, QtWidgets.QLabel] = {}
        self._full: dict[str, str] = {}
        weights = {"operation": 2, "tool": 2, "point": 1, "move": 1,
                   "coords": 3, "feed": 1, "speed": 1}
        for key in ("operation", "tool", "point", "move", "coords", "feed", "speed"):
            lbl = QtWidgets.QLabel("")
            lbl.setMinimumWidth(0)
            lbl.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
            if key in ("operation", "tool"):
                lbl.setObjectName("SimInfoStrong")
            layout.addWidget(lbl, weights.get(key, 1))
            if key not in ("speed", "coords"):
                sep = QtWidgets.QLabel("|")
                sep.setStyleSheet("color:#6B7B8C;")
                layout.addWidget(sep, 0)
            self.labels[key] = lbl
        self.collision_label = QtWidgets.QLabel("● Sem colisão")
        self.collision_label.setMinimumWidth(0)
        self.collision_label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Preferred)
        self.collision_label.setObjectName("SimInfoOk")
        layout.addWidget(self.collision_label, 2)
        self.copy_btn = QtWidgets.QPushButton("Copiar")
        self.copy_btn.setToolTip("Copiar a operação, ferramenta, ponto, coordenadas e avanço atuais")
        self.copy_btn.setFixedWidth(62)
        self.copy_btn.clicked.connect(self.copy_coordinates)
        layout.addWidget(self.copy_btn, 0)
        self.setToolTip(
            "Faixa de status do ponto atual: operação | ferramenta | ponto | movimento | "
            "coordenadas | avanço | rotação | colisão. O botão Copiar leva este texto para a área de transferência."
        )
        self._plain_text = ""
        self._collision_full = "● Sem colisão"
        self._collision_bad = False

    def _elide(self, text: str, width: int) -> str:
        if width <= 4 or not text:
            return text
        return self.fontMetrics().elidedText(text, QtCore.Qt.ElideRight, max(8, width - 4))

    def _apply_texts(self) -> None:
        for key, lbl in self.labels.items():
            full = self._full.get(key, "")
            w = lbl.width()
            lbl.setText(self._elide(full, w) if w > 0 else full)
            lbl.setToolTip(full)
        w = self.collision_label.width()
        self.collision_label.setText(self._elide(self._collision_full, w) if w > 0 else self._collision_full)
        self.collision_label.setToolTip(self._collision_full)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_texts()

    def set_info(self, info: dict[str, Any], wcs: tuple[float, float, float],
                 collision: dict[str, Any] | None = None) -> None:
        family = str(info.get("family", "milling"))
        self._full["operation"] = str(info.get("operation", "—"))
        tool_num = int(info.get("tool_number", 0) or 0)
        self._full["tool"] = f"T{tool_num:02d} · {info.get('tool', '—')} Ø{float(info.get('tool_diameter', 0.0)):g}"
        self._full["point"] = f"Ponto {int(info.get('point_index', 0)) + 1}/{int(info.get('total_points', 0))}"
        self._full["move"] = str(info.get("move_label", "—"))
        if family == "turning":
            # No torno: X em diâmetro (2 x raio) e Z ao longo do eixo.
            coords = f"X {2.0 * float(wcs[0]):.3f}  Z {float(wcs[2]):.3f}"
        elif family == "wire":
            coords = f"X {float(wcs[0]):.3f}  Y {float(wcs[1]):.3f}"
        else:
            coords = f"X {float(wcs[0]):.3f}  Y {float(wcs[1]):.3f}  Z {float(wcs[2]):.3f}"
        self._full["coords"] = coords
        feed = float(info.get("feed", 0.0) or 0.0)
        rpm = float(info.get("rpm", 0.0) or 0.0)
        self._full["feed"] = f"F {feed:g}"
        self._full["speed"] = f"S {rpm:g}"
        collision = collision or {}
        if collision.get("collision"):
            names = collision.get("colliding", [])
            translated = []
            for n in names:
                translated.append({"cut": "corte", "shank": "haste", "holder": "suporte"}.get(n, n))
            self._collision_full = "● Colisão: " + ", ".join(translated)
            self._collision_bad = True
        else:
            # menor distância de haste/suporte até a peça (se disponíveis)
            dists = collision.get("distances") or {}
            parts = []
            for key, label in (("shank", "haste"), ("holder", "suporte")):
                if key in dists and dists[key] < 1e9:
                    parts.append(f"{label} a {dists[key]:.1f} mm da peça")
            suffix = (" · " + ", ".join(parts)) if parts else ""
            self._collision_full = "● Sem colisão" + suffix
            self._collision_bad = False
        self.collision_label.setObjectName("SimInfoBad" if self._collision_bad else "SimInfoOk")
        self.collision_label.style().unpolish(self.collision_label)
        self.collision_label.style().polish(self.collision_label)
        self._apply_texts()
        coords_plain = coords
        self._plain_text = (
            f"{self._full['operation']} | {self._full['tool']} | {self._full['point']} | "
            f"{self._full['move']} | {coords_plain} | {self._full['feed']} | {self._full['speed']} | "
            f"{self._collision_full.replace('● ', '')}"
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
