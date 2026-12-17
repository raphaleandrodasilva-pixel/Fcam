"""Editor de modelos de furação com vários passos (E7)."""

from __future__ import annotations

from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from . import drill_templates as dtpl
from .icons import icon_path
from .tool_manager import app_style, apply_dark_palette, style_all_combos


class DrillTemplateEditorDialog(QtWidgets.QDialog):
    """Lista/edita modelos de furação, cada um com uma sequência de passos."""

    COLS = ["Papel (spot/drill/thread)", "Ciclo (drill/peck/tap)", "Ø (mm)", "Peck/Passo (mm)", "Dwell (s)"]

    def __init__(self, parent: QtWidgets.QWidget | None = None,
                 templates_path: Any | None = None):
        super().__init__(parent)
        self._path = templates_path
        self._templates: dict[str, dict[str, Any]] = {}
        self.setWindowTitle("FCam — Editor de modelos de furação")
        self.setWindowIcon(QtGui.QIcon(icon_path("mill_drill")))
        self.setStyleSheet(app_style())
        apply_dark_palette(self)
        self.resize(760, 480)
        self.setMinimumSize(640, 380)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        title = QtWidgets.QLabel("Modelos de furação (vários passos)")
        title.setObjectName("Title")
        layout.addWidget(title)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(QtWidgets.QLabel("Modelo"))
        self.template_combo = QtWidgets.QComboBox()
        self.template_combo.currentIndexChanged.connect(self._on_template_changed)
        top.addWidget(self.template_combo, 1)
        top.addWidget(QtWidgets.QLabel("Nome"))
        self.name_edit = QtWidgets.QLineEdit()
        self.name_edit.setPlaceholderText("Ex.: Centro + furo + rosca")
        top.addWidget(self.name_edit, 1)
        layout.addLayout(top)

        self.table = QtWidgets.QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        for col in range(len(self.COLS)):
            self.table.horizontalHeader().setSectionResizeMode(col, QtWidgets.QHeaderView.Stretch)
        layout.addWidget(self.table, 1)

        row_btns = QtWidgets.QHBoxLayout()
        row_btns.setSpacing(6)
        self.add_btn = QtWidgets.QPushButton("Adicionar passo")
        self.add_btn.clicked.connect(lambda _c=False: self.add_step())
        row_btns.addWidget(self.add_btn)
        self.remove_btn = QtWidgets.QPushButton("Remover passo")
        self.remove_btn.clicked.connect(self._on_remove_step)
        row_btns.addWidget(self.remove_btn)
        self.up_btn = QtWidgets.QPushButton("Subir")
        self.up_btn.clicked.connect(lambda _c=False: self._move_row(-1))
        row_btns.addWidget(self.up_btn)
        self.down_btn = QtWidgets.QPushButton("Descer")
        self.down_btn.clicked.connect(lambda _c=False: self._move_row(1))
        row_btns.addWidget(self.down_btn)
        row_btns.addStretch(1)
        layout.addLayout(row_btns)

        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("Muted")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        footer = QtWidgets.QHBoxLayout()
        footer.setSpacing(6)
        self.delete_btn = QtWidgets.QPushButton("Excluir modelo")
        self.delete_btn.clicked.connect(self._on_delete)
        footer.addWidget(self.delete_btn)
        footer.addStretch(1)
        self.save_btn = QtWidgets.QPushButton("Salvar modelo")
        self.save_btn.setObjectName("Primary")
        self.save_btn.clicked.connect(lambda _c=False: self.save_current())
        footer.addWidget(self.save_btn)
        self.apply_btn = QtWidgets.QPushButton("Salvar e fechar")
        self.apply_btn.clicked.connect(self._on_save_and_close)
        footer.addWidget(self.apply_btn)
        close_btn = QtWidgets.QPushButton("Fechar")
        close_btn.clicked.connect(self.reject)
        footer.addWidget(close_btn)
        layout.addLayout(footer)
        style_all_combos(self)
        self.reload_templates(select=None)

    def _load_dict(self) -> dict[str, dict[str, Any]]:
        try:
            return dtpl.list_drill_templates(self._path)
        except Exception:
            return {}

    def reload_templates(self, select: str | None = None) -> None:
        self._templates = self._load_dict()
        self.template_combo.blockSignals(True)
        self.template_combo.clear()
        self.template_combo.addItem("— Novo modelo —", "")
        for name in sorted(self._templates):
            self.template_combo.addItem(name, name)
        idx = self.template_combo.findData(select or "")
        self.template_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.template_combo.blockSignals(False)
        self._load_template(select or "")

    def _on_template_changed(self, *_args: Any) -> None:
        self._load_template(str(self.template_combo.currentData() or ""))

    def _load_template(self, name: str) -> None:
        self.table.setRowCount(0)
        tpl = self._templates.get(name)
        if not tpl:
            self.name_edit.setText("")
            self.delete_btn.setEnabled(False)
            return
        self.name_edit.setText(str(tpl.get("name", name)))
        self.delete_btn.setEnabled(True)
        for op in tpl.get("operations", []) or []:
            if not isinstance(op, dict):
                continue
            role = str(op.get("role", "drill") or "drill")
            passes = op.get("passes") if isinstance(op.get("passes"), dict) else {}
            tool = op.get("tool") if isinstance(op.get("tool"), dict) else {}
            cycle = str(passes.get("drill_cycle", "peck") or "peck")
            try:
                dia = float(tool.get("diameter", 6.0) or 6.0)
            except (TypeError, ValueError):
                dia = 6.0
            try:
                peck = float(passes.get("peck_depth", tool.get("pitch", 2.0)) or 2.0)
            except (TypeError, ValueError):
                peck = 2.0
            try:
                dwell = float(passes.get("dwell_time", 0.0) or 0.0)
            except (TypeError, ValueError):
                dwell = 0.0
            self.add_step(role=role, cycle=cycle, diameter=dia, peck_depth=peck, dwell_time=dwell)

    def add_step(self, *, role: str = "drill", cycle: str = "peck", diameter: float = 6.0,
                 peck_depth: float = 2.0, dwell_time: float = 0.0) -> int:
        row = self.table.rowCount()
        self.table.insertRow(row)
        values = [str(role), str(cycle), f"{float(diameter):g}",
                  f"{float(peck_depth):g}", f"{float(dwell_time):g}"]
        for col, val in enumerate(values):
            self.table.setItem(row, col, QtWidgets.QTableWidgetItem(val))
        return row

    def _on_remove_step(self) -> None:
        row = self.table.currentRow()
        if row < 0 and self.table.rowCount() > 0:
            row = self.table.rowCount() - 1
        if row >= 0:
            self.table.removeRow(row)

    def _move_row(self, delta: int) -> None:
        row = self.table.currentRow()
        target = row + int(delta)
        if row < 0 or target < 0 or target >= self.table.rowCount():
            return
        rows = self.rows_data()
        rows[row], rows[target] = rows[target], rows[row]
        self.table.setRowCount(0)
        for item in rows:
            self.add_step(**item)
        self.table.setCurrentCell(target, 0)

    def rows_data(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for row in range(self.table.rowCount()):
            def _txt(col: int, default: str = "") -> str:
                it = self.table.item(row, col)
                return str(it.text()).strip() if it is not None else default
            role = _txt(0, "drill").lower() or "drill"
            cycle = _txt(1, "peck").lower() or "peck"
            try:
                dia = float(_txt(2, "6") or 6.0)
            except ValueError:
                dia = 6.0
            try:
                peck = float(_txt(3, "2") or 2.0)
            except ValueError:
                peck = 2.0
            try:
                dwell = float(_txt(4, "0") or 0.0)
            except ValueError:
                dwell = 0.0
            out.append({"role": role, "cycle": cycle, "diameter": dia,
                        "peck_depth": peck, "dwell_time": dwell})
        return out

    def save_current(self) -> bool:
        name = self.name_edit.text().strip()
        try:
            tpl = dtpl.template_from_rows(name, self.rows_data())
            dtpl.save_drill_template(name, tpl, self._path)
        except Exception as exc:
            self.status_label.setText(str(exc))
            return False
        self.status_label.setText(f"Modelo '{name}' salvo ({len(tpl['operations'])} passo(s)).")
        self.reload_templates(select=name)
        return True

    def _on_save_and_close(self) -> None:
        if self.save_current():
            self.accept()

    def _on_delete(self) -> None:
        name = str(self.template_combo.currentData() or "")
        if not name:
            return
        try:
            dtpl.delete_drill_template(name, self._path)
        except Exception as exc:
            self.status_label.setText(str(exc))
            return
        self.status_label.setText(f"Modelo '{name}' excluído.")
        self.reload_templates(select=None)
