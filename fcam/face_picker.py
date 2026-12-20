"""Seletor de uma face no viewport (para alturas e furação).

A barra é não modal para o usuário girar/dar zoom e clicar na face no
FreeCAD. Os painéis Fcam a chamam mantendo o diálogo aberto e apenas
desativando a modalidade durante a escolha (sem fechar/reabrir), ou
diretamente em testes por pick_face_nonmodal().
"""

from __future__ import annotations

from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

from .icons import icon_path
from .tool_manager import app_style, apply_app_palette


def _face_z(face: Any) -> float:
    try:
        center = face.CenterOfMass
        return float(center.z)
    except Exception:
        try:
            box = face.BoundBox
            return float((box.ZMin + box.ZMax) / 2.0)
        except Exception:
            return 0.0


class FacePickBar(QtWidgets.QDialog):
    """Janela pequena e não modal para escolher uma face no modelo."""

    def __init__(self, doc: Any, parent: QtWidgets.QWidget | None = None,
                 freecad_gui: Any | None = None, title: str = "Selecionar face",
                 hint: str = "Clique em uma face do modelo no viewport e depois em Concluir seleção."):
        super().__init__(None, QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint | QtCore.Qt.WindowCloseButtonHint | QtCore.Qt.WindowStaysOnTopHint)
        self._doc = doc
        self._gui = freecad_gui
        self._chosen: dict[str, Any] | None = None
        self.setWindowTitle(f"FCam — {title}")
        self.setWindowIcon(QtGui.QIcon(icon_path("fcam_setup")))
        self.setStyleSheet(app_style())
        apply_app_palette(self)
        self.resize(560, 140)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 12)
        layout.setSpacing(8)
        title_label = QtWidgets.QLabel(title)
        title_label.setStyleSheet("font-size: 16px; font-weight: 700; color:#14212F;")
        layout.addWidget(title_label)
        hint_label = QtWidgets.QLabel(hint)
        hint_label.setObjectName("Muted")
        hint_label.setWordWrap(True)
        layout.addWidget(hint_label)
        row = QtWidgets.QHBoxLayout()
        self.info_label = QtWidgets.QLabel("Nenhuma face selecionada")
        self.info_label.setStyleSheet("font-weight: 600;")
        row.addWidget(self.info_label)
        row.addStretch(1)
        self.done_btn = QtWidgets.QPushButton("Concluir seleção")
        self.done_btn.setObjectName("Primary")
        self.done_btn.setIcon(QtGui.QIcon(icon_path("status_ok")))
        self.done_btn.clicked.connect(self._accept_if_face)
        row.addWidget(self.done_btn)
        cancel_btn = QtWidgets.QPushButton("Cancelar")
        cancel_btn.clicked.connect(self.reject)
        row.addWidget(cancel_btn)
        layout.addLayout(row)
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self._poll)
        self._timer.start()
        self._poll()

    def selected_face(self) -> dict[str, Any] | None:
        if self._gui is None:
            return self._chosen
        try:
            selection = self._gui.Selection.getSelectionEx()
        except Exception:
            return None
        for sel in selection:
            obj = sel.Object
            shape = getattr(obj, "Shape", None)
            if shape is None or getattr(obj, "Shape", None).isNull():
                continue
            for sub in getattr(sel, "SubElementNames", []) or []:
                if not str(sub).startswith(getattr(self, "_element", "Face")):
                    continue
                try:
                    face = shape.getElement(str(sub))
                    try:
                        z = _face_z(face)
                    except Exception:
                        z = 0.0
                    return {
                        "ref": [obj.Name, str(sub)],
                        "z": round(float(z), 4),
                        "label": f"{getattr(obj, 'Label', obj.Name)} · {sub}",
                    }
                except Exception:
                    continue
        return None

    def _poll(self) -> None:
        res = self.selected_face()
        self.done_btn.setEnabled(res is not None)
        self.info_label.setText(res["label"] if res else ("Nenhuma face selecionada" if getattr(self, "_element", "Face") == "Face" else "Nenhuma aresta selecionada"))

    def _accept_if_face(self) -> None:
        res = self.selected_face()
        if res is not None:
            self._chosen = res
            self.accept()

    def accept(self) -> None:
        self._timer.stop()
        super().accept()

    def reject(self) -> None:
        self._timer.stop()
        super().reject()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._timer.stop()
        super().closeEvent(event)


def pick_face_nonmodal(doc: Any, freecad_gui: Any, parent: QtWidgets.QWidget | None = None,
                       title: str = "Selecionar face", hint: str | None = None,
                       element: str = "Face") -> dict[str, Any] | None:
    """Abre a barra e espera uma face sem bloquear o viewport. None = cancelado."""
    if freecad_gui is None or not hasattr(freecad_gui, "getMainWindow"):
        return None
    if parent is None:
        try:
            parent = freecad_gui.getMainWindow()
        except Exception:
            parent = None
    kwargs: dict[str, Any] = {"parent": parent, "freecad_gui": freecad_gui, "title": title}
    if hint:
        kwargs["hint"] = hint
    kwargs["parent"] = None
    bar = FacePickBar(doc, **kwargs)
    bar._element = str(element or "Face")
    if bar._element != "Face":
        bar.info_label.setText("Nenhuma aresta selecionada")
    loop = QtCore.QEventLoop()
    bar.finished.connect(loop.exit)
    bar.show()
    bar.raise_()
    bar.activateWindow()
    loop.exec_()
    result = bar._chosen if bar.result() == int(QtWidgets.QDialog.Accepted) else None
    bar.deleteLater()
    return result


class PointPickBar(FacePickBar):
    """Escolhe um ponto clicado no modelo (para entrada/saída de operação)."""

    def __init__(self, doc: Any, parent: QtWidgets.QWidget | None = None,
                 freecad_gui: Any | None = None, title: str = "Selecionar ponto",
                 hint: str = "Clique em um ponto do modelo no viewport e depois em Concluir seleção.",
                 plane_z: float | None = None, on_point_changed: Any | None = None):
        self._plane_z = plane_z
        self._on_point_changed = on_point_changed
        self._last_key: Any = None
        self._free_point: dict[str, Any] | None = None
        self._coin_view: Any = None
        self._coin_cb: Any = None
        super().__init__(doc, parent=parent, freecad_gui=freecad_gui, title=title, hint=hint)
        if plane_z is not None:
            self._install_free_click()
            self.finished.connect(lambda *_a: self._remove_free_click())

    # Clique fora do modelo: ponto no plano Z = plane_z (ex.: topo do bruto).
    def _install_free_click(self) -> None:
        try:
            from pivy import coin

            view = self._gui.ActiveDocument.ActiveView
            self._coin_cb = view.addEventCallbackPivy(
                coin.SoMouseButtonEvent.getClassTypeId(), self._on_coin_click)
            self._coin_view = view
        except Exception:
            self._coin_view = None
            self._coin_cb = None

    def _remove_free_click(self) -> None:
        if self._coin_view is None or self._coin_cb is None:
            return
        try:
            from pivy import coin

            self._coin_view.removeEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), self._coin_cb)
        except Exception:
            pass
        self._coin_view = None
        self._coin_cb = None

    def _on_coin_click(self, event_cb: Any) -> None:
        try:
            from pivy import coin

            ev = event_cb.getEvent()
            if ev.getButton() != coin.SoMouseButtonEvent.BUTTON1 or ev.getState() != coin.SoButtonEvent.DOWN:
                return
            x, y = ev.getPosition().getValue()
            view = self._coin_view
            if view.getObjectInfo((int(x), int(y))):
                self._free_point = None  # clicou no modelo: vale a seleção normal
                return
            p = view.getPoint(int(x), int(y))
            d = view.getViewDirection()
            if abs(float(d.z)) < 1e-6:
                return
            t = (float(self._plane_z) - float(p.z)) / float(d.z)
            px, py, pz = float(p.x + d.x * t), float(p.y + d.y * t), float(self._plane_z)
            self._free_point = {
                "x": px, "y": py, "z": pz, "ref": None,
                "label": f"Fora do modelo ({px:.2f}, {py:.2f}, {pz:.2f})",
            }
            try:
                self._gui.Selection.clearSelection()
            except Exception:
                pass
        except Exception:
            pass

    def selected_point(self) -> dict[str, Any] | None:
        if self._gui is None:
            return self._chosen
        try:
            selection = self._gui.Selection.getSelectionEx()
        except Exception:
            return self._free_point
        if not selection and self._free_point is not None:
            return self._free_point
        for sel in selection:
            obj = sel.Object
            if getattr(obj, "Shape", None) is None:
                continue
            points = list(getattr(sel, "PickedPoints", []) or [])
            if not points:
                continue
            point = points[-1]
            subs = list(getattr(sel, "SubElementNames", []) or [])
            sub = str(subs[0]) if subs else ""
            return {
                "x": float(point.x), "y": float(point.y), "z": float(point.z),
                "ref": [obj.Name, sub],
                "label": f"{getattr(obj, 'Label', obj.Name)} ({float(point.x):.2f}, {float(point.y):.2f}, {float(point.z):.2f})",
            }
        return None

    def _poll(self) -> None:
        res = self.selected_point()
        self.done_btn.setEnabled(res is not None)
        self.info_label.setText(res["label"] if res else "Nenhum ponto selecionado")
        # Prévia ao vivo: avisa quem chamou a cada ponto novo (marca no 3D).
        key = (round(res["x"], 4), round(res["y"], 4), round(res["z"], 4)) if res else None
        if key != self._last_key:
            self._last_key = key
            if self._on_point_changed is not None and res is not None:
                try:
                    self._on_point_changed(res)
                except Exception:
                    pass

    def _accept_if_face(self) -> None:
        res = self.selected_point()
        if res is not None:
            self._chosen = res
            self.accept()


def pick_point_nonmodal(doc: Any, freecad_gui: Any, parent: QtWidgets.QWidget | None = None,
                        title: str = "Selecionar ponto", hint: str | None = None,
                        plane_z: float | None = None,
                        on_point_changed: Any | None = None) -> dict[str, Any] | None:
    """Abre a barra e espera um ponto clicado no modelo. None = cancelado.

    ``on_point_changed(res)`` é chamado a cada ponto novo (prévia ao vivo)."""
    if freecad_gui is None or not hasattr(freecad_gui, "getMainWindow"):
        return None
    kwargs: dict[str, Any] = {"parent": None, "freecad_gui": freecad_gui, "title": title}
    if hint:
        kwargs["hint"] = hint
    if plane_z is not None:
        kwargs["plane_z"] = float(plane_z)
    if on_point_changed is not None:
        kwargs["on_point_changed"] = on_point_changed
    bar = PointPickBar(doc, **kwargs)
    loop = QtCore.QEventLoop()
    bar.finished.connect(loop.exit)
    bar.show()
    bar.raise_()
    bar.activateWindow()
    loop.exec_()
    result = bar._chosen if bar.result() == int(QtWidgets.QDialog.Accepted) else None
    bar.deleteLater()
    return result


class MultiPickBar(FacePickBar):
    """Seleção por clique de vários objetos (``mode="objects"``) ou de arestas/faces
    que formam um contorno (``mode="contour"``). Aceita também a pré-seleção."""

    def __init__(self, doc: Any, mode: str = "objects", freecad_gui: Any | None = None,
                 title: str = "Selecionar no modelo", hint: str | None = None, single: bool = False):
        self._mode = mode
        self._single = bool(single)
        if hint is None:
            hint = ("Clique nos corpos no viewport (Ctrl+clique para vários) e depois em Concluir seleção."
                    if mode == "objects" else
                    "Clique nas arestas que formam um contorno fechado (Ctrl+clique) ou em faces planas "
                    "(o contorno externo de cada face é usado) e depois em Concluir seleção.")
        super().__init__(doc, parent=None, freecad_gui=freecad_gui, title=title, hint=hint)

    @staticmethod
    def _usable_object(obj: Any) -> bool:
        if getattr(getattr(obj, "Proxy", None), "Type", "").startswith("Fcam::"):
            return False
        shape = getattr(obj, "Shape", None)
        try:
            return shape is not None and not shape.isNull() and bool(
                shape.Solids or any(w.isClosed() for w in shape.Wires))
        except Exception:
            return False

    def selected_face(self) -> dict[str, Any] | None:  # nome herdado da barra base
        if self._gui is None:
            return self._chosen
        try:
            selection = self._gui.Selection.getSelectionEx()
        except Exception:
            return None
        if self._mode == "objects":
            names: list[str] = []
            labels: list[str] = []
            for sel in selection:
                obj = getattr(sel, "Object", None)
                if obj is None or obj.Name in names or not self._usable_object(obj):
                    continue
                names.append(obj.Name)
                labels.append(str(getattr(obj, "Label", obj.Name)))
            if not names:
                return None
            if self._single:
                names, labels = names[-1:], labels[-1:]
            return {"objects": names, "label": ", ".join(labels)}
        refs: list[list[str]] = []
        for sel in selection:
            obj = getattr(sel, "Object", None)
            if obj is None:
                continue
            for sub in getattr(sel, "SubElementNames", []) or []:
                sub = str(sub)
                if sub.startswith(("Edge", "Face")) and [obj.Name, sub] not in refs:
                    refs.append([obj.Name, sub])
        if not refs:
            return None
        n_e = sum(1 for _o, s in refs if s.startswith("Edge"))
        n_f = len(refs) - n_e
        parts = ([f"{n_e} aresta(s)"] if n_e else []) + ([f"{n_f} face(s)"] if n_f else [])
        return {"refs": refs, "label": " + ".join(parts)}

    def _poll(self) -> None:
        res = self.selected_face()
        self.done_btn.setEnabled(res is not None)
        if res:
            self.info_label.setText(res["label"])
        else:
            self.info_label.setText("Nenhum corpo selecionado" if self._mode == "objects"
                                    else "Nenhuma aresta/face selecionada")


def pick_multi_nonmodal(doc: Any, freecad_gui: Any, mode: str = "objects", title: str = "Selecionar no modelo",
                        hint: str | None = None, single: bool = False) -> dict[str, Any] | None:
    """Abre a barra de seleção múltipla sem bloquear o viewport. None = cancelado."""
    if freecad_gui is None or not hasattr(freecad_gui, "getMainWindow"):
        return None
    bar = MultiPickBar(doc, mode=mode, freecad_gui=freecad_gui, title=title, hint=hint, single=single)
    loop = QtCore.QEventLoop()
    bar.finished.connect(loop.exit)
    bar.show()
    bar.raise_()
    bar.activateWindow()
    loop.exec_()
    result = bar._chosen if bar.result() == int(QtWidgets.QDialog.Accepted) else None
    bar.deleteLater()
    return result
