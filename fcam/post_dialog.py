"""Diálogo de opções de pós-processamento Fanuc (operação/programa)."""

from __future__ import annotations

from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from .icons import icon_path
from .tool_manager import app_style, apply_dark_palette, style_all_combos

WCS_CHOICES = ["G54", "G55", "G56", "G57", "G58", "G59"]
UNITS = {"mm": "Milímetros (G21)", "in": "Polegadas (G20)"}


def post_options_from_setup(setup: Any | None = None, *, label: str = "") -> dict[str, Any]:
    """Valores padrão do diálogo a partir do Setup (sem GUI, testável)."""
    try:
        number = int(getattr(setup, "ProgramNumber", 0) or 0)
    except Exception:
        number = 0
    if not number:
        digits = "".join(ch for ch in str(label or "") if ch.isdigit())
        number = int(digits[:4]) if digits else 1001
    number = max(1, min(9999, number))
    comment = str(getattr(setup, "ProgramComment", "") or "").strip() or str(label or "")
    wcs = str(getattr(setup, "WCSName", "G54") or "G54").strip().upper()
    if wcs not in WCS_CHOICES:
        wcs = "G54"
    unit = str(getattr(setup, "ProgramUnit", "mm") or "mm").strip().lower()
    if unit not in UNITS:
        unit = "mm"
    try:
        safe_z = float(getattr(setup, "SafeZ", 10.0))
    except Exception:
        safe_z = 10.0
    return {
        "program_number": number,
        "comment": comment,
        "wcs": wcs,
        "unit": unit,
        "safe_z": safe_z,
    }


def apply_post_options(setup: Any | None, options: dict[str, Any]) -> None:
    if setup is None or not isinstance(options, dict):
        return
    try:
        setup.ProgramNumber = max(1, min(9999, int(options.get("program_number", 1001))))
    except Exception:
        pass
    if hasattr(setup, "ProgramComment"):
        setup.ProgramComment = str(options.get("comment", "") or "").strip()
    wcs = str(options.get("wcs", "G54") or "G54").upper()
    if wcs in WCS_CHOICES and hasattr(setup, "WCSName"):
        setup.WCSName = wcs
    unit = str(options.get("unit", "mm") or "mm").lower()
    if unit in UNITS and hasattr(setup, "ProgramUnit"):
        setup.ProgramUnit = unit
    try:
        if hasattr(setup, "SafeZ"):
            setup.SafeZ = float(options.get("safe_z", getattr(setup, "SafeZ", 10.0)))
    except Exception:
        pass
    try:
        setup.Document.recompute()
    except Exception:
        pass


class PostDialog(QtWidgets.QDialog):
    """Edita número, comentário, WCS, unidade e posição segura antes do pós."""

    def __init__(self, parent: QtWidgets.QWidget | None = None, *,
                 operation: Any | None = None, setup: Any | None = None,
                 job: Any | None = None, title: str = "Pós-processamento Fanuc"):
        super().__init__(parent)
        self._operation = operation
        self._setup = setup or (getattr(operation, "Setup", None) if operation is not None else None)
        if self._setup is None and job is not None:
            self._setup = getattr(job, "ActiveSetup", None)
        default_label = str(getattr(operation, "Label", "") or getattr(job, "Label", "") or "")
        options = post_options_from_setup(self._setup, label=default_label)
        self.setWindowTitle(f"FCam — {title}")
        self.setWindowIcon(QtGui.QIcon(icon_path("tools_export")))
        self.setStyleSheet(app_style())
        apply_dark_palette(self)
        self.setMinimumWidth(430)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        heading = QtWidgets.QLabel(title)
        heading.setObjectName("Title")
        layout.addWidget(heading)
        form = QtWidgets.QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.program_spin = QtWidgets.QSpinBox()
        self.program_spin.setRange(1, 9999)
        self.program_spin.setValue(int(options["program_number"]))
        form.addRow("Número do programa (Oxxxx)", self.program_spin)
        self.comment_edit = QtWidgets.QLineEdit(str(options["comment"]))
        self.comment_edit.setPlaceholderText("Ex.: Setup 1 — face superior")
        form.addRow("Comentário", self.comment_edit)
        self.wcs_combo = QtWidgets.QComboBox()
        for w in WCS_CHOICES:
            self.wcs_combo.addItem(w, w)
        idx = self.wcs_combo.findData(options["wcs"])
        if idx >= 0:
            self.wcs_combo.setCurrentIndex(idx)
        form.addRow("Deslocamento de trabalho", self.wcs_combo)
        self.unit_combo = QtWidgets.QComboBox()
        for key, text in UNITS.items():
            self.unit_combo.addItem(text, key)
        idx = self.unit_combo.findData(options["unit"])
        if idx >= 0:
            self.unit_combo.setCurrentIndex(idx)
        form.addRow("Unidade do programa", self.unit_combo)
        self.safe_z_spin = QtWidgets.QDoubleSpinBox()
        self.safe_z_spin.setRange(-1000.0, 10000.0)
        self.safe_z_spin.setDecimals(2)
        self.safe_z_spin.setSingleStep(0.5)
        self.safe_z_spin.setSuffix(" mm")
        self.safe_z_spin.setValue(float(options["safe_z"]))
        form.addRow("Posição segura (Z)", self.safe_z_spin)
        layout.addLayout(form)
        hint = QtWidgets.QLabel(
            "Os valores ficam salvos no Setup e são usados no cabeçalho e nos eixos do G-code Fanuc."
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Gerar G-code")
        buttons.button(QtWidgets.QDialogButtonBox.Cancel).setText("Cancelar")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        style_all_combos(self)

    def values(self) -> dict[str, Any]:
        return {
            "program_number": int(self.program_spin.value()),
            "comment": self.comment_edit.text().strip(),
            "wcs": str(self.wcs_combo.currentData() or "G54"),
            "unit": str(self.unit_combo.currentData() or "mm"),
            "safe_z": float(self.safe_z_spin.value()),
        }

    def accept(self) -> None:
        apply_post_options(self._setup, self.values())
        super().accept()
