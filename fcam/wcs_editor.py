"""Editor do WCS (duplo clique no nó "WCS — G5x" da árvore), no estilo Fusion.

Painel pequeno e não modal: o viewport continua livre para escolher a face
(eixo Z) e a aresta (eixo X). A tríade é mostrada ao vivo; OK grava no Setup
(origem, rotação e offset G5x), Cancelar descarta.
"""

from __future__ import annotations

from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

import FreeCAD as App

from .face_picker import pick_face_nonmodal
from .icons import icon_path
from .program_settings import WCS_CHOICES
from .tool_manager import app_style, apply_dark_palette


class WcsDialog(QtWidgets.QDialog):
    def __init__(self, setup: Any, freecad_gui: Any | None = None, parent: Any | None = None):
        super().__init__(parent, QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint | QtCore.Qt.WindowCloseButtonHint)
        self._setup = setup
        self._doc = getattr(setup, "Document", None)
        self._gui = freecad_gui
        self._loading = True
        self.setWindowTitle("Fcam — WCS")
        self.setWindowIcon(QtGui.QIcon(icon_path("fcam_setup")))
        self.setStyleSheet(app_style())
        apply_dark_palette(self)
        self.setMinimumWidth(420)

        root = QtWidgets.QVBoxLayout(self)
        title = QtWidgets.QLabel(f"WCS — {getattr(setup, 'Label', 'Setup')}")
        title.setObjectName("Title")
        root.addWidget(title)
        form = QtWidgets.QFormLayout()
        form.setLabelAlignment(QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter)

        self.name_combo = QtWidgets.QComboBox()
        self.name_combo.setEditable(True)
        self.name_combo.addItems(WCS_CHOICES)
        self.name_combo.setCurrentText(str(getattr(setup, "WCSName", "G54") or "G54"))
        form.addRow("Offset", self.name_combo)

        origin = getattr(setup, "WCSOrigin", App.Vector(0, 0, 0))
        self.ox, self.oy, self.oz = (self._spin(-100000, 100000, " mm") for _ in range(3))
        for spin, val in ((self.ox, origin.x), (self.oy, origin.y), (self.oz, origin.z)):
            spin.setValue(float(val))
        form.addRow("Origem (mm)", self._xyz_row(self.ox, self.oy, self.oz))

        rot = getattr(setup, "WCSRotation", None) or App.Rotation()
        yaw, pitch, roll = rot.toEuler()
        self.rx, self.ry, self.rz = (self._spin(-360, 360, "°") for _ in range(3))
        self.rx.setValue(float(roll)); self.ry.setValue(float(pitch)); self.rz.setValue(float(yaw))
        form.addRow("Rotação (°)", self._xyz_row(self.rx, self.ry, self.rz))
        root.addLayout(form)

        align = QtWidgets.QHBoxLayout()
        reset_btn = QtWidgets.QPushButton("Zerar rotação")
        reset_btn.clicked.connect(self._reset_rotation)
        self.z_btn = QtWidgets.QPushButton("Z à face…")
        self.z_btn.setToolTip("Clique e escolha a face cuja normal será o eixo Z.")
        self.z_btn.clicked.connect(self._align_z)
        self.x_btn = QtWidgets.QPushButton("X à aresta…")
        self.x_btn.setToolTip("Clique e escolha a aresta que define o eixo X (gira em torno do Z atual).")
        self.x_btn.clicked.connect(self._align_x)
        for b in (reset_btn, self.z_btn, self.x_btn):
            align.addWidget(b)
        root.addLayout(align)

        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        for w in (self.ox, self.oy, self.oz, self.rx, self.ry, self.rz):
            w.valueChanged.connect(self._preview)
        self._loading = False
        self._preview()

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _spin(lo: float, hi: float, suffix: str) -> QtWidgets.QDoubleSpinBox:
        s = QtWidgets.QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(3)
        s.setSuffix(suffix)
        return s

    @staticmethod
    def _xyz_row(*spins: Any) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        for label, spin in zip(("X", "Y", "Z"), spins):
            row.addWidget(QtWidgets.QLabel(label))
            row.addWidget(spin, 1)
        return w

    def _rotation(self) -> Any:
        return App.Rotation(float(self.rz.value()), float(self.ry.value()), float(self.rx.value()))

    def _origin(self) -> Any:
        return App.Vector(float(self.ox.value()), float(self.oy.value()), float(self.oz.value()))

    def _preview(self, *_args: Any) -> None:
        if self._loading:
            return
        base = self._setup
        overrides = {"WCSOrigin": self._origin(), "WCSRotation": self._rotation()}

        class _Preview:
            def __getattr__(self, name: str) -> Any:
                return overrides[name] if name in overrides else getattr(base, name)

        try:
            from . import wcs_overlay
            wcs_overlay.show_wcs(_Preview())
        except Exception:
            pass

    def _set_axes(self, x_dir: Any, z_dir: Any) -> None:
        rot = App.Rotation(x_dir, App.Vector(0, 0, 0), z_dir, "ZXY")
        yaw, pitch, roll = rot.toEuler()
        self._loading = True
        self.rx.setValue(float(roll)); self.ry.setValue(float(pitch)); self.rz.setValue(float(yaw))
        self._loading = False
        self._preview()

    def _reset_rotation(self) -> None:
        self._set_axes(App.Vector(1, 0, 0), App.Vector(0, 0, 1))

    def _pick(self, element: str, title: str, hint: str) -> Any | None:
        try:
            import FreeCADGui as Gui  # type: ignore
            Gui.Selection.clearSelection()
        except Exception:
            pass
        res = pick_face_nonmodal(self._doc, self._gui, parent=None, title=title, hint=hint, element=element)
        try:
            import FreeCADGui as Gui  # type: ignore
            Gui.Selection.clearSelection()
        except Exception:
            pass
        self.raise_()
        self.activateWindow()
        if not res:
            return None
        try:
            return self._doc.getObject(res["ref"][0]).Shape.getElement(res["ref"][1])
        except Exception:
            return None

    @staticmethod
    def _project(v: Any, n: Any) -> Any:
        return v - n * v.dot(n)

    def _align_z(self) -> None:
        face = self._pick("Face", "Alinhar Z à face", "Clique na face cuja normal será o eixo Z do WCS e conclua.")
        if face is None:
            return
        u0, u1, v0, v1 = face.ParameterRange
        n = face.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0)
        n.normalize()
        x_dir = self._project(self._rotation().multVec(App.Vector(1, 0, 0)), n)
        for cand in (App.Vector(1, 0, 0), App.Vector(0, 1, 0)):
            if x_dir.Length > 1e-6:
                break
            x_dir = self._project(cand, n)
        x_dir.normalize()
        self._set_axes(x_dir, n)

    def _align_x(self) -> None:
        edge = self._pick("Edge", "Alinhar X à aresta", "Clique na aresta que define a direção X do WCS e conclua.")
        if edge is None:
            return
        d = edge.Vertexes[-1].Point - edge.Vertexes[0].Point
        z_dir = self._rotation().multVec(App.Vector(0, 0, 1))
        x_dir = self._project(d, z_dir)
        if x_dir.Length < 1e-6:
            QtWidgets.QMessageBox.information(self, "Alinhar X à aresta",
                                              "A aresta é paralela ao eixo Z do WCS; escolha outra.")
            return
        x_dir.normalize()
        self._set_axes(x_dir, z_dir)

    # ------------------------------------------------------------ fechar
    def _restore_overlay(self) -> None:
        try:
            from . import wcs_overlay
            wcs = getattr(self._setup, "WCSObject", None)
            vobj = getattr(wcs, "ViewObject", None) if wcs is not None else None
            if vobj is not None and bool(getattr(vobj, "Visibility", False)):
                wcs_overlay.show_wcs(self._setup)
            else:
                wcs_overlay.hide_wcs()
        except Exception:
            pass

    def _on_ok(self) -> None:
        setup = self._setup
        try:
            if self._doc is not None:
                self._doc.openTransaction("Editar WCS")
            setup.WCSName = str(self.name_combo.currentText() or "G54")
            setup.WCSOrigin = self._origin()
            setup.WCSRotation = self._rotation()
            if self._doc is not None:
                self._doc.commitTransaction()
                self._doc.recompute()
        except Exception as exc:
            try:
                if self._doc is not None:
                    self._doc.abortTransaction()
            except Exception:
                pass
            QtWidgets.QMessageBox.warning(self, "WCS", f"Não foi possível salvar o WCS: {exc}")
            return
        self.accept()
        self._restore_overlay()
        QtCore.QTimer.singleShot(0, self._restore_overlay)

    def reject(self) -> None:
        super().reject()
        self._restore_overlay()


def edit_wcs(setup: Any, freecad_gui: Any | None = None) -> bool:
    """Abre o editor do WCS sem bloquear o viewport; True se gravou."""
    if freecad_gui is None:
        try:
            import FreeCADGui as freecad_gui  # type: ignore
        except Exception:
            freecad_gui = None
    parent = None
    try:
        parent = freecad_gui.getMainWindow() if freecad_gui is not None else None
    except Exception:
        parent = None
    dlg = WcsDialog(setup, freecad_gui, parent)
    loop = QtCore.QEventLoop()
    dlg.finished.connect(loop.quit)
    dlg.setModal(False)
    dlg.show()
    dlg.raise_()
    loop.exec_()
    return dlg.result() == int(QtWidgets.QDialog.Accepted)
