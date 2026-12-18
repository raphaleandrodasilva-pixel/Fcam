"""Diálogo de opções de pós-processamento Fanuc (operação/programa)."""

from __future__ import annotations

from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from . import post_profiles as postprof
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
    wcs = str(options.get("wcs", "G54") or "").upper()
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
        self._job = job
        try:
            self._profile = postprof.profile_for_setup(self._setup)
        except KeyError:
            self._profile = dict(postprof.PROFILES["fanuc"])
        try:
            setups = []
            if job is not None:
                from . import document as camdoc
                setups = list(camdoc.job_setups(job))
            self._setups = setups
        except Exception:
            self._setups = []
        title_text = f"Pós-processamento — {self._profile.get('label', self._profile.get('id', 'Fanuc'))}"
        self.setWindowTitle(f"FCam — {title_text}")
        self.setWindowIcon(QtGui.QIcon(icon_path("tools_export")))
        self.setStyleSheet(app_style())
        apply_dark_palette(self)
        self.setMinimumWidth(460)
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
        self.wcs_combo.addItem("Usar o WCS de cada Setup (automático)", "")
        for w in WCS_CHOICES:
            self.wcs_combo.addItem(w, w)
        auto_default = len(self._setups) > 1 and len({str(getattr(s, "WCSName", "G54") or "G54") for s in self._setups}) > 1
        idx = self.wcs_combo.findData("" if auto_default else options["wcs"])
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
        self.profile_label = QtWidgets.QLabel(
            f"Perfil do Setup: {self._profile.get('label', self._profile.get('id', 'Fanuc'))} · "
            f"unidades: {', '.join(self._profile.get('units') or ())}"
        )
        self.profile_label.setObjectName("Muted")
        self.profile_label.setWordWrap(True)
        layout.addWidget(self.profile_label)
        self.setup_wcs_label = QtWidgets.QLabel("")
        self.setup_wcs_label.setWordWrap(True)
        self.setup_wcs_label.setStyleSheet("color:#26384B; font-size:11px;")
        if self._setups:
            lines = []
            for s in self._setups:
                wcs = str(getattr(s, "WCSName", "G54") or "G54")
                try:
                    o = s.WCSOrigin
                    zero = f"({float(o.x):.2f}, {float(o.y):.2f}, {float(o.z):.2f})"
                except Exception:
                    zero = "(0, 0, 0)"
                lines.append(f"{getattr(s, 'Label', 'Setup')} → {wcs}, zero {zero}")
            self.setup_wcs_label.setText("WCS por Setup:\n" + "\n".join(lines))
        else:
            wcs = str(options.get("wcs", "G54") or "G54")
            self.setup_wcs_label.setText(f"WCS: {wcs} (pertence ao Setup desta operação)")
        layout.addWidget(self.setup_wcs_label)
        hint = QtWidgets.QLabel(
            "Os valores ficam salvos no Setup e são usados no cabeçalho e no G-code do perfil escolhido. "
            "Em programa com vários Setups, deixe o WCS automático para usar o zero de cada Setup."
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
            "wcs": str(self.wcs_combo.currentData() or ""),
            "unit": str(self.unit_combo.currentData() or "mm"),
            "safe_z": float(self.safe_z_spin.value()),
        }

    def accept(self) -> None:
        apply_post_options(self._setup, self.values())
        super().accept()
