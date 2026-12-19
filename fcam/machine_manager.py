"""Janela "Máquinas": cadastro de máquinas CNC (lista à esquerda, ficha à direita)."""

from __future__ import annotations

import copy
from typing import Any

try:
    from PySide6 import QtCore, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtWidgets  # type: ignore

from . import machines as mc
from . import ui_messages as _uimsg


def _dspin(lo: float, hi: float, dec: int = 1, suffix: str = "") -> QtWidgets.QDoubleSpinBox:
    s = QtWidgets.QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(dec)
    if suffix:
        s.setSuffix(suffix)
    return s


def _ispin(lo: int, hi: int, suffix: str = "") -> QtWidgets.QSpinBox:
    s = QtWidgets.QSpinBox()
    s.setRange(lo, hi)
    if suffix:
        s.setSuffix(suffix)
    return s


class MachineManagerDialog(QtWidgets.QDialog):
    def __init__(self, parent: Any = None, *, path: Any = None):
        super().__init__(parent)
        self.setWindowTitle("Máquinas CNC")
        self.resize(820, 600)
        self._path = path
        self._items: list[dict[str, Any]] = mc.load_machines(path=path)
        self._current = -1
        self._loading = False
        self._build()
        self._refresh_list()
        if self._items:
            self.list.setCurrentRow(0)
        else:
            self._set_form_enabled(False)

    # ------------------------------------------------------------------ UI
    def _build(self) -> None:
        root = QtWidgets.QHBoxLayout(self)
        left = QtWidgets.QVBoxLayout()
        self.list = QtWidgets.QListWidget()
        self.list.currentRowChanged.connect(self._on_row)
        left.addWidget(self.list, 1)
        row = QtWidgets.QHBoxLayout()
        self.add_btn = QtWidgets.QPushButton("Nova")
        self.copy_btn = QtWidgets.QPushButton("Duplicar")
        self.del_btn = QtWidgets.QPushButton("Excluir")
        for b, fn in ((self.add_btn, self._add), (self.copy_btn, self._duplicate), (self.del_btn, self._delete)):
            b.clicked.connect(fn)
            row.addWidget(b)
        left.addLayout(row)
        root.addLayout(left, 1)

        right = QtWidgets.QVBoxLayout()
        self.form_box = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(self.form_box)
        self.name_edit = QtWidgets.QLineEdit()
        self.type_combo = QtWidgets.QComboBox()
        for k, v in mc.MACHINE_TYPES.items():
            self.type_combo.addItem(v, k)
        self.axes_spin = _ispin(2, 9, " eixos")
        form.addRow("Nome", self.name_edit)
        form.addRow("Tipo", self.type_combo)
        form.addRow("Eixos", self.axes_spin)

        travel = QtWidgets.QGridLayout()
        self.travel: dict[str, tuple[QtWidgets.QDoubleSpinBox, QtWidgets.QDoubleSpinBox]] = {}
        travel.addWidget(QtWidgets.QLabel("mín."), 0, 1)
        travel.addWidget(QtWidgets.QLabel("máx."), 0, 2)
        for r, ax in enumerate(mc.LINEAR_AXES, start=1):
            lo, hi = _dspin(-10000, 10000, 1, " mm"), _dspin(-10000, 10000, 1, " mm")
            self.travel[ax] = (lo, hi)
            travel.addWidget(QtWidgets.QLabel(ax), r, 0)
            travel.addWidget(lo, r, 1)
            travel.addWidget(hi, r, 2)
        tw = QtWidgets.QWidget()
        tw.setLayout(travel)
        tw.setToolTip("Curso de cada eixo no sistema da peça. 0 e 0 = sem limite.")
        form.addRow("Cursos", tw)

        self.rotary_edit = QtWidgets.QLineEdit()
        self.rotary_edit.setPlaceholderText("Ex.: A -120 120; C -360 360 (vazio = sem eixo rotativo)")
        form.addRow("Eixos rotativos", self.rotary_edit)
        self.rpm_spin = _ispin(0, 200000, " rpm")
        self.feed_spin = _dspin(0, 200000, 0, " mm/min")
        self.rapid_spin = _dspin(0, 200000, 0, " mm/min")
        form.addRow("Rotação máx.", self.rpm_spin)
        form.addRow("Avanço máx.", self.feed_spin)
        form.addRow("Rápido", self.rapid_spin)

        self.changer_combo = QtWidgets.QComboBox()
        for k, v in mc.CHANGER_TYPES.items():
            self.changer_combo.addItem(v, k)
        self.capacity_spin = _ispin(0, 999, " posições")
        self.change_time_spin = _dspin(0, 600, 1, " s")
        form.addRow("Trocador", self.changer_combo)
        form.addRow("Capacidade", self.capacity_spin)
        form.addRow("Tempo de troca", self.change_time_spin)

        self.wcs_edit = QtWidgets.QLineEdit()
        self.wcs_edit.setPlaceholderText("G54, G55, G56…")
        form.addRow("Sistemas de coordenadas", self.wcs_edit)
        self.post_combo = QtWidgets.QComboBox()
        self.post_combo.addItem("(definido no Setup)", "")
        try:
            from . import post_profiles as pp
            for pid, prof in pp.all_profiles().items():
                self.post_combo.addItem(str(prof.get("label", pid)), pid)
        except Exception:
            pass
        form.addRow("Pós-processador", self.post_combo)
        self.safe_z_edit = QtWidgets.QLineEdit()
        self.safe_z_edit.setPlaceholderText("vazio = usar o do Setup")
        self.max_len_spin = _dspin(0, 2000, 1, " mm")
        self.max_dia_spin = _dspin(0, 1000, 1, " mm")
        form.addRow("Z seguro (troca)", self.safe_z_edit)
        form.addRow("Comprimento máx. ferramenta", self.max_len_spin)
        form.addRow("Diâmetro máx. ferramenta", self.max_dia_spin)
        self.notes_edit = QtWidgets.QPlainTextEdit()
        self.notes_edit.setMaximumHeight(60)
        form.addRow("Observações", self.notes_edit)
        right.addWidget(self.form_box, 1)
        self.error_label = QtWidgets.QLabel("")
        self.error_label.setStyleSheet("color:#B42318;")
        self.error_label.setWordWrap(True)
        right.addWidget(self.error_label)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Save | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        right.addWidget(buttons)
        root.addLayout(right, 2)

    def _set_form_enabled(self, on: bool) -> None:
        self.form_box.setEnabled(on)
        self.copy_btn.setEnabled(on)
        self.del_btn.setEnabled(on)

    # ------------------------------------------------------------ dados
    def _refresh_list(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for m in self._items:
            self.list.addItem(f"{m['name'] or '(sem nome)'} — {mc.MACHINE_TYPES[m['type']]}")
        self.list.blockSignals(False)

    def _form_to_machine(self) -> dict[str, Any]:
        rotary: dict[str, list[float]] = {}
        for part in self.rotary_edit.text().replace(",", " ").split(";"):
            bits = part.split()
            if len(bits) == 3 and bits[0].upper() in mc.ROTARY_AXES:
                try:
                    rotary[bits[0].upper()] = [float(bits[1]), float(bits[2])]
                except ValueError:
                    pass
        return mc.normalize_machine({
            "id": self._items[self._current]["id"] if 0 <= self._current < len(self._items) else "",
            "name": self.name_edit.text(),
            "type": self.type_combo.currentData(),
            "axes": self.axes_spin.value(),
            "travel": {ax: [lo.value(), hi.value()] for ax, (lo, hi) in self.travel.items()},
            "rotary": rotary,
            "max_rpm": self.rpm_spin.value(), "max_feed": self.feed_spin.value(),
            "rapid_feed": self.rapid_spin.value(),
            "tool_changer": {"type": self.changer_combo.currentData(), "capacity": self.capacity_spin.value(),
                             "change_time": self.change_time_spin.value()},
            "wcs": [w for w in self.wcs_edit.text().replace(";", ",").split(",") if w.strip()],
            "post_profile": self.post_combo.currentData() or "",
            "safety": {"safe_z": self.safe_z_edit.text().strip().replace(",", ".") or None,
                       "max_tool_length": self.max_len_spin.value(),
                       "max_tool_diameter": self.max_dia_spin.value()},
            "notes": self.notes_edit.toPlainText(),
        })

    def _machine_to_form(self, m: dict[str, Any]) -> None:
        self._loading = True
        self.name_edit.setText(m["name"])
        self.type_combo.setCurrentIndex(max(0, self.type_combo.findData(m["type"])))
        self.axes_spin.setValue(int(m["axes"]))
        for ax, (lo, hi) in self.travel.items():
            lo.setValue(float(m["travel"][ax][0]))
            hi.setValue(float(m["travel"][ax][1]))
        self.rotary_edit.setText("; ".join(f"{ax} {lo:g} {hi:g}" for ax, (lo, hi) in m["rotary"].items()))
        self.rpm_spin.setValue(int(m["max_rpm"]))
        self.feed_spin.setValue(float(m["max_feed"]))
        self.rapid_spin.setValue(float(m["rapid_feed"]))
        tc = m["tool_changer"]
        self.changer_combo.setCurrentIndex(max(0, self.changer_combo.findData(tc["type"])))
        self.capacity_spin.setValue(int(tc["capacity"]))
        self.change_time_spin.setValue(float(tc["change_time"]))
        self.wcs_edit.setText(", ".join(m["wcs"]))
        self.post_combo.setCurrentIndex(max(0, self.post_combo.findData(m["post_profile"])))
        sz = m["safety"]["safe_z"]
        self.safe_z_edit.setText("" if sz is None else f"{sz:g}")
        self.max_len_spin.setValue(float(m["safety"]["max_tool_length"]))
        self.max_dia_spin.setValue(float(m["safety"]["max_tool_diameter"]))
        self.notes_edit.setPlainText(m["notes"])
        self._loading = False

    def _store_current(self) -> None:
        if 0 <= self._current < len(self._items):
            self._items[self._current] = self._form_to_machine()

    def _on_row(self, row: int) -> None:
        self._store_current()
        self._current = row
        ok = 0 <= row < len(self._items)
        self._set_form_enabled(ok)
        if ok:
            self._machine_to_form(self._items[row])
        self._refresh_list()
        self.list.blockSignals(True)
        self.list.setCurrentRow(row)
        self.list.blockSignals(False)
        self.error_label.setText("")

    def _unique_id(self, base: str) -> str:
        ids = {m["id"] for m in self._items}
        cand, n = base, 2
        while cand in ids:
            cand, n = f"{base}_{n}", n + 1
        return cand

    def _add(self) -> None:
        self._store_current()
        m = mc.normalize_machine({"name": "Nova máquina"})
        m["id"] = self._unique_id(m["id"])
        self._items.append(m)
        self._refresh_list()
        self.list.setCurrentRow(len(self._items) - 1)

    def _duplicate(self) -> None:
        self._store_current()
        if not (0 <= self._current < len(self._items)):
            return
        m = copy.deepcopy(self._items[self._current])
        m["name"] = f"{m['name']} (cópia)"
        m["id"] = self._unique_id(mc.slug(m["name"]))
        self._items.append(m)
        self._refresh_list()
        self.list.setCurrentRow(len(self._items) - 1)

    def _delete(self) -> None:
        if not (0 <= self._current < len(self._items)):
            return
        del self._items[self._current]
        self._current = -1
        self._refresh_list()
        if self._items:
            self.list.setCurrentRow(0)
        else:
            self._set_form_enabled(False)

    def _save(self) -> None:
        self._store_current()
        try:
            mc.save_machines(self._items, path=self._path)
        except mc.MachineError as exc:
            self.error_label.setText(str(exc))
            return
        except OSError as exc:
            _uimsg.warning(self, "Máquinas", f"Não foi possível salvar: {exc}")
            return
        self.accept()

    def machines(self) -> list[dict[str, Any]]:
        self._store_current()
        return copy.deepcopy(self._items)


def open_machine_manager(parent: Any = None) -> bool:
    dlg = MachineManagerDialog(parent)
    res = dlg.exec_() if hasattr(dlg, "exec_") else dlg.exec()
    return bool(res)
