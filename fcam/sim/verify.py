"""V1 — Verificar posição no percurso (comportamento estilo NX)."""

from __future__ import annotations

import math
import time
from typing import Any

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:  # pragma: no cover
    from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore

import FreeCAD as App
import FreeCADGui as Gui

from . import collision as simcol
from . import info as siminfo
from . import path as simpath
from . import scene as simscene

try:
    from pivy import coin
except Exception:  # pragma: no cover
    coin = None  # type: ignore

_ACTIVE_SESSION: Any = None


def _pref_bool(key: str) -> bool:
    try:
        from .. import preferences

        return preferences.get_bool(key)
    except Exception:
        return True


def _pref_speed() -> float:
    try:
        from .. import preferences

        return preferences.get_float("PlayerSpeed")
    except Exception:
        return 4.0


def _tool_data(operation: Any) -> dict[str, Any]:
    tool_obj = getattr(operation, "Tool", None)
    if tool_obj is None:
        return {}
    try:
        return dict(tool_obj.Proxy.get_tool_data(tool_obj))
    except Exception:
        return {}


class VerifyPositionSession(QtCore.QObject):
    """Sessão de verificação de posição: clique no percurso, setas, Esc e colisão."""

    def __init__(self, operation: Any, parent: Any | None = None, *, view: Any | None = None,
                 ask_holder: bool = True, holder: dict[str, Any] | None = None,
                 install_ui: bool = True, install_events: bool = True):
        super().__init__(parent)
        self.operation = operation
        self.parent_widget = parent
        self.closed = False
        # Player (mesmo da simulação): a subclasse já pode ter definido antes.
        if not hasattr(self, "playing"):
            self.playing = False
        if not hasattr(self, "speed"):
            self.speed = _pref_speed()
        if not hasattr(self, "playback_bar"):
            self.playback_bar = None
        if not hasattr(self, "_timer"):
            self._timer = None
        self.ask_holder = bool(ask_holder)
        self.path = simpath.build_path(operation)
        self.points = self.path.get("points", [])
        self.segments = self.path.get("segments", [])
        self.origin = tuple(self.path.get("origin", (0.0, 0.0, 0.0)))
        self.family = "turning" if str(getattr(operation, "Kind", "") or "").startswith("lathe_") else "milling"
        self.kind = str(getattr(operation, "Kind", "") or "")
        self.tool = _tool_data(operation)
        self.holder = holder if holder is not None else simcol.ensure_holder(self.tool, parent, ask=ask_holder)
        self.setup = getattr(operation, "Setup", None)
        self.model = getattr(self.setup, "Model", None) if self.setup is not None else None
        self.part_shape = getattr(self.model, "Shape", None) if self.model is not None else None
        self.stock_shape = simscene.stock_shape_for_setup(self.setup) if self.setup is not None else None
        self.view = view
        if self.view is None:
            self.view = self._resolve_active_view()
        self._widget = self._find_view_widget()
        self.scene = simscene.CoinScene(self.view) if self.view is not None else None
        self._event_installed = False
        self._tool_mesh_cache: dict[str, Any] = {}
        self._tool_cache_key: Any = None
        self._doc_tool: dict[str, Any] = {}
        self._doc_tool_group: Any = None
        self._doc_tool_key: Any = None
        self._doc_tool_failed = False
        self._check_cut_collision = True
        self.info_bar: Any | None = None
        self.info_bubble: Any | None = None
        self.hint_label: Any | None = None
        self.last_collision: dict[str, Any] = {}
        self.current_index = 0
        self.current_world = self.points[0]["global"] if self.points else self.origin
        self.current_wcs = (self.points[0]["x"], self.points[0]["y"], self.points[0]["z"]) if self.points else (0.0, 0.0, 0.0)
        self.current_move_index = int(self.points[0].get("move", 0)) if self.points else 0
        self.last_pick_text = ""
        self._press_pos: tuple[float, float] | None = None
        self._shortcuts: list[Any] = []
        self._build_scene()
        if install_ui:
            self._build_ui()
        self._app_filter = False
        if install_events:
            try:
                if self._widget is not None:
                    self._widget.installEventFilter(self)
                    self._widget.setFocusPolicy(QtCore.Qt.StrongFocus)
                    self._event_installed = True
            except Exception:
                pass
        # Clique no percurso pelo próprio evento Coin da vista 3D: a posição vem
        # no mesmo sistema de getPointOnViewport (origem embaixo, pixels do
        # dispositivo), então clique e projeção do percurso batem sempre.
        self._coin_cb = None
        self._coin_move_cb = None
        self._hover_edge: Any = None
        self._hover_t = 0.0
        self._edge_cache_key: Any = None
        self._edge_cache: list[Any] = []
        self._coin_press: tuple[float, float] | None = None
        if install_events and self.view is not None and coin is not None:
            try:
                self._coin_cb = self.view.addEventCallbackPivy(
                    coin.SoMouseButtonEvent.getClassTypeId(), self._on_coin_mouse)
            except Exception:
                self._coin_cb = None
            try:
                self._coin_move_cb = self.view.addEventCallbackPivy(
                    coin.SoLocation2Event.getClassTypeId(), self._on_coin_move)
            except Exception:
                self._coin_move_cb = None
        if install_events:
            self._install_fallback_events()
        if self.points:
            self.set_point(0)

    def _install_fallback_events(self) -> None:
        """Filtro global de teclas/cliques só sem o evento Coin ou sem atalhos.

        Os atalhos Esc/←/→ são criados uma vez só em _build_ui: dois QShortcut
        com a mesma tecla na mesma janela ficam ambíguos e nenhum dispara. Um
        filtro na aplicação inteira deixa a simulação e o giro da vista lentos.
        """
        self._shortcuts = getattr(self, "_shortcuts", None) or []
        if getattr(self, "_coin_cb", None) is None or not self._shortcuts:
            try:
                app = QtWidgets.QApplication.instance()
                if app is not None:
                    app.installEventFilter(self)
                    self._app_filter = True
            except Exception:
                pass

    # ---------------------------------------------------------------- view
    def _resolve_active_view(self) -> Any:
        """Obtém a vista 3D ativa; em ambientes sem GL pode aparecer após eventos."""
        try:
            v = Gui.ActiveDocument.ActiveView if Gui.ActiveDocument is not None else None
            if v is not None:
                return v
        except Exception:
            pass
        try:
            app = QtWidgets.QApplication.instance()
            if app is not None:
                app.processEvents()
                return Gui.ActiveDocument.ActiveView if Gui.ActiveDocument is not None else None
        except Exception:
            pass
        return None

    def _find_view_widget(self) -> Any:
        if self.view is None:
            return None
        # No FreeCAD/Coin a vista 3D é um QGraphicsView; o viewport é o widget
        # que recebe cliques, teclas e tem o tamanho em pixels da projeção.
        try:
            gv = self.view.graphicsView()
            if gv is not None:
                vp = gv.viewport()
                if vp is not None and vp.width() > 1 and vp.height() > 1:
                    return vp
                return gv
        except Exception:
            pass
        for getter in (lambda: self.view.getViewer().getWidget(),
                       lambda: self.view.getViewer().getGraphicsView(),
                       lambda: self.view.getWidget()):
            try:
                w = getter()
                if w is not None:
                    return w
            except Exception:
                continue
        return None

    def project(self, point: tuple[float, float, float]) -> tuple[float, float] | None:
        """Projeta um ponto global para pixels do widget da vista."""
        if self.view is None or coin is None:
            return None
        w = self._widget.width() if self._widget is not None else 800
        h = self._widget.height() if self._widget is not None else 600
        if w <= 1 or h <= 1:
            return None
        try:
            cam = self.view.getCameraNode()
            pos = cam.position.getValue()
            ori = cam.orientation.getValue()
            v = coin.SbVec3f(float(point[0]) - pos[0], float(point[1]) - pos[1], float(point[2]) - pos[2])
            q = ori.inverse().multVec(v)
            x, y, z = q.getValue()
            aspect = float(w) / float(h)
            type_name = str(cam.getTypeId().getName()) if hasattr(cam, "getTypeId") else ""
            if "Orthographic" in type_name:
                try:
                    world_h = float(cam.height.getValue())
                except Exception:
                    world_h = 100.0
                if world_h <= 1e-9:
                    world_h = 100.0
                # Coin SoOrthographicCamera.height é a altura do volume em
                # unidades de mundo usada pelo NDC (x em [-1,1], y em [-1,1]).
                ndc_x = x / (world_h * aspect)
                ndc_y = y / world_h
            else:
                ha = float(cam.heightAngle.getValue())
                if ha <= 1e-6:
                    ha = math.radians(45.0)
                if z >= -1e-6:
                    return None
                ndc_x = (x / -z) / (math.tan(ha / 2.0) * aspect)
                ndc_y = (y / -z) / math.tan(ha / 2.0)
            return ((ndc_x * 0.5 + 0.5) * w, (1.0 - (ndc_y * 0.5 + 0.5)) * h)
        except Exception:
            return None

    # --------------------------------------------------------------- cena
    def _build_scene(self) -> None:
        if self.scene is None or not self.scene.available():
            return
        # A peça só é desenhada se o modelo estiver visível na árvore: com o Body
        # escondido o usuário quer ver só o percurso (a colisão continua usando a peça).
        self._part_drawn = None
        self._sync_part_visibility()
        # O bruto não é desenhado: a verificação é para ler as coordenadas da
        # ferramenta no percurso (ele continua sendo usado na checagem de colisão).
        cut_segs, rapid_segs, other_segs = [], [], []
        for seg in self.segments:
            a, b = seg["a"], seg["b"]
            mtype = str(seg.get("type", "cut"))
            if mtype == "cut":
                cut_segs.append((a, b))
            elif mtype in ("rapid", "retract"):
                rapid_segs.append((a, b))
            else:
                other_segs.append((a, b))
        self.scene.set_polyline("path_cut", cut_segs, (0.12, 0.56, 1.0), width=2.6)
        self.scene.set_polyline("path_rapid", rapid_segs, (0.95, 0.62, 0.10), width=1.2)
        self.scene.set_polyline("path_other", other_segs, (0.95, 0.45, 0.10), width=2.2)

    def _model_visible(self) -> bool:
        """Body visível na árvore? Apagado/inválido conta como escondido."""
        model = self.model
        if model is None:
            return False
        try:
            doc = model.Document
            if doc is None or doc.getObject(model.Name) is None:
                return False
            vo = model.ViewObject
            return bool(vo.Visibility) if vo is not None else False
        except Exception:
            return False

    def _sync_part_visibility(self) -> None:
        """Peça segue o olho do Body na árvore, também durante o play."""
        if self.scene is None or not self.scene.available():
            return
        want = self.part_shape is not None and self._model_visible()
        if want == getattr(self, "_part_drawn", None):
            return
        try:
            if want:
                self.scene.set_shape("part", self.part_shape, (0.62, 0.69, 0.77),
                                     transparency=0.0, tolerance=0.6)
            else:
                self.scene.set_empty("part")
            self._part_drawn = want
        except Exception:
            pass

    def _build_ui(self) -> None:
        parent = self.parent_widget
        if parent is None:
            try:
                parent = Gui.getMainWindow()
            except Exception:
                parent = None
        if parent is None:
            return
        self.info_bar = siminfo.SimInfoBar(parent)
        self.info_bar.show()
        self.info_bubble = siminfo.make_hint_label(
            parent,
            "Clique no percurso: a ferramenta vai para o ponto. Use o player para animar; ← → andam ponto a ponto. Esc sai.",
        )
        self.hint_label = siminfo.make_hint_label(parent, "Sem colisão")
        try:
            from .playback import SimPlaybackBar

            self.playback_bar = SimPlaybackBar(self, parent)
            self.playback_bar.show()
            self._timer = QtCore.QTimer(self)
            self._timer.setInterval(60)
            self._timer.timeout.connect(self._on_tick)
        except Exception:
            self.playback_bar = None
            self._timer = None
        self._layout_overlays()
        try:
            parent.installEventFilter(self)
        except Exception:
            pass
        self._shortcuts = getattr(self, "_shortcuts", None) or []
        if not self._shortcuts:
            try:
                Shortcut = getattr(QtGui, "QShortcut", None) or getattr(QtWidgets, "QShortcut")
                for key, callback in ((QtCore.Qt.Key_Left, lambda: self.step(-1)),
                                      (QtCore.Qt.Key_Right, lambda: self.step(1)),
                                      (QtCore.Qt.Key_Escape, self.close)):
                    sc = Shortcut(QtGui.QKeySequence(key), parent)
                    sc.setContext(QtCore.Qt.WindowShortcut)
                    sc.activated.connect(callback)
                    # Se o FreeCAD (ou outro módulo) usar a mesma tecla, o Qt
                    # emite "ambíguo" em vez de "ativado": trata igual.
                    sc.activatedAmbiguously.connect(callback)
                    self._shortcuts.append(sc)
            except Exception:
                self._shortcuts = []

    def _viewport_rect(self) -> tuple[int, int, int, int] | None:
        """Retângulo do viewport 3D nas coordenadas do widget pai (janela)."""
        parent = self.parent_widget
        if parent is None:
            return None
        widget = self._widget
        if widget is not None:
            try:
                if widget.width() > 1 and widget.height() > 1:
                    tl = widget.mapTo(parent, QtCore.QPoint(0, 0))
                    return int(tl.x()), int(tl.y()), int(widget.width()), int(widget.height())
            except Exception:
                pass
        try:
            return 0, 0, int(parent.width()), int(parent.height())
        except Exception:
            return None

    def _layout_overlays(self) -> None:
        if self.parent_widget is None:
            self.parent_widget = self.info_bar.parentWidget() if self.info_bar is not None else None
        parent = self.parent_widget
        if parent is None:
            return
        rect = self._viewport_rect()
        if rect is None:
            return
        vx, vy, vw, vh = rect
        if self.info_bar is not None:
            self.info_bar.setGeometry(vx, vy + max(0, vh - 30), vw, 30)
            self.info_bar.raise_()
        bar_top = vy + vh - 30
        if self.playback_bar is not None:
            bar_h = max(38, int(self.playback_bar.height()))
            w = min(760, max(360, vw - 40))
            if vw < 400:
                w = max(240, vw - 12)
            bar_top = vy + vh - 30 - bar_h - 8
            self.playback_bar.setGeometry(vx + max(4, (vw - w) // 2), bar_top, w, bar_h)
            self.playback_bar.raise_()
        if self.info_bubble is not None:
            w = min(340, max(180, vw - 20))
            self.info_bubble.setFixedWidth(w)
            self.info_bubble.adjustSize()
            self.info_bubble.move(vx + max(6, vw - w - 10), vy + 10)
            self.info_bubble.show()
            self.info_bubble.raise_()
        if self.hint_label is not None:
            w = min(320, max(180, vw - 20))
            self.hint_label.setFixedWidth(w)
            self.hint_label.adjustSize()
            h = max(30, self.hint_label.height())
            self.hint_label.move(vx + max(6, vw - w - 10), max(vy + 10, bar_top - h - 10))
            self.hint_label.show()
            self.hint_label.raise_()

    def _update_tool_scene(self, result: dict[str, Any]) -> None:
        if self.scene is None or not self.scene.available():
            return
        key = (self.family, str(self.kind), repr(self.tool), repr(self.holder))
        if key != self._tool_cache_key:
            self._tool_mesh_cache = {}
            try:
                local_solids = simcol.tool_solids_for_pose(
                    self.tool, (0.0, 0.0, 0.0), family=self.family,
                    holder=self.holder, tool_type=str(self.tool.get("type", "") or ""),
                )
                grouped = simcol.group_solids(local_solids)
            except Exception:
                grouped = {}
            for name in ("cut", "shank", "holder"):
                shape = grouped.get(name)
                if shape is None:
                    continue
                try:
                    verts, tris = simscene.shape_mesh(shape, tolerance=0.4)
                except Exception:
                    verts, tris = [], []
                if verts and tris:
                    self._tool_mesh_cache[name] = (verts, tris)
            self._tool_cache_key = key
        colliding = set(result.get("colliding", []))
        colors = {
            "cut": (1.0, 0.54, 0.12) if "cut" not in colliding else (0.90, 0.12, 0.12),
            "shank": (0.78, 0.82, 0.86) if "shank" not in colliding else (0.90, 0.12, 0.12),
            "holder": (0.33, 0.38, 0.43) if "holder" not in colliding else (0.90, 0.12, 0.12),
        }
        trans = {"cut": 0.35, "shank": 0.55, "holder": 0.30}
        wx, wy, wz = [float(v) for v in self.current_world]
        # Ferramenta como sólido temporário do documento (estilo NX): dá para
        # selecionar as faces e medir até a parede com o Measure do FreeCAD.
        if self._update_doc_tool(colors, trans, (wx, wy, wz)):
            for name in ("cut", "shank", "holder"):
                self.scene.set_empty(f"tool_{name}")
            return
        for name in ("cut", "shank", "holder"):
            mesh = self._tool_mesh_cache.get(name)
            if mesh:
                verts, tris = mesh
                self.scene.set_tool_mesh(f"tool_{name}", key, verts, tris, colors[name],
                                         trans[name], (wx, wy, wz), visible=self._tool_part_visible(name))
            else:
                self.scene.set_empty(f"tool_{name}")

    _TOOL_PART_FLAGS = {"cut": "_show_tool", "shank": "_show_shank", "holder": "_show_holder"}

    def _tool_part_visible(self, name: str) -> bool:
        """Opções Ferramenta/Haste/Suporte do painel da simulação (padrão: visível)."""
        flag = self._TOOL_PART_FLAGS.get(name)
        return bool(getattr(self, flag, True)) if flag else True

    def _apply_doc_tool_visibility(self) -> None:
        for name, obj in (getattr(self, "_doc_tool", None) or {}).items():
            vo = getattr(obj, "ViewObject", None)
            if vo is None:
                continue
            # O eixo acompanha a parte de corte.
            want = self._tool_part_visible("cut" if name == "axis" else name)
            try:
                if bool(vo.Visibility) != want:
                    vo.Visibility = want
            except Exception:
                pass

    _DOC_TOOL_LABELS = {"cut": "Ferramenta — corte", "shank": "Ferramenta — haste",
                        "holder": "Ferramenta — suporte"}

    def _add_doc_tool_axis(self, doc: Any, group: Any, local: dict[str, Any]) -> None:
        """Linha de centro + ponto no centro da ponta: medir a partir do eixo."""
        if self.family != "milling":
            return
        try:
            import Part

            zmax = 0.0
            for shape in local.values():
                if shape is not None and not shape.isNull():
                    zmax = max(zmax, float(shape.BoundBox.ZMax))
            if zmax <= 1e-6:
                return
            axis = Part.Compound([
                Part.LineSegment(App.Vector(0, 0, 0), App.Vector(0, 0, zmax)).toShape(),
                Part.Vertex(App.Vector(0, 0, 0)),
            ])
            obj = doc.addObject("Part::Feature", "FcamVerify_axis")
            obj.Label = "Ferramenta — eixo (centro)"
            obj.Shape = axis
            group.addObject(obj)
            vo = getattr(obj, "ViewObject", None)
            if vo is not None:
                for prop, value in (("LineColor", (0.10, 0.30, 0.85)), ("LineWidth", 1.5),
                                    ("DrawStyle", "Dashdot"), ("PointColor", (0.10, 0.30, 0.85)),
                                    ("PointSize", 7.0)):
                    try:
                        setattr(vo, prop, value)
                    except Exception:
                        pass
            self._doc_tool["axis"] = obj
        except Exception:
            pass

    def _update_doc_tool(self, colors: dict[str, Any], trans: dict[str, float],
                         pos: tuple[float, float, float]) -> bool:
        """Cria/move os sólidos temporários da ferramenta. False = usar o desenho Coin."""
        if getattr(self, "_doc_tool_failed", False) or not _pref_bool("VerifySelectableTool"):
            return False
        doc = getattr(self.operation, "Document", None)
        if doc is None:
            return False
        try:
            if self._doc_tool_key != self._tool_cache_key:
                self._remove_doc_tool()
                local = simcol.group_solids(simcol.tool_solids_for_pose(
                    self.tool, (0.0, 0.0, 0.0), family=self.family,
                    holder=self.holder, tool_type=str(self.tool.get("type", "") or "")))
                group = doc.addObject("App::DocumentObjectGroup", "FcamVerifyTool")
                group.Label = "Verificação (temporário)"
                for name in ("cut", "shank", "holder"):
                    shape = local.get(name)
                    if shape is None:
                        continue
                    obj = doc.addObject("Part::Feature", f"FcamVerify_{name}")
                    obj.Label = self._DOC_TOOL_LABELS[name]
                    obj.Shape = shape
                    group.addObject(obj)
                    self._doc_tool[name] = obj
                self._add_doc_tool_axis(doc, group, local)
                self._doc_tool_group = group
                self._doc_tool_key = self._tool_cache_key
            placement = App.Placement(App.Vector(*pos), App.Rotation())
            for name, obj in self._doc_tool.items():
                obj.Placement = placement
                vo = getattr(obj, "ViewObject", None)
                if vo is not None and name in colors:
                    vo.ShapeColor = tuple(colors[name])
                    vo.Transparency = int(round(trans[name] * 100))
            self._apply_doc_tool_visibility()
            return bool(self._doc_tool)
        except Exception:
            self._doc_tool_failed = True
            self._remove_doc_tool()
            return False

    def _remove_doc_tool(self) -> None:
        doc = getattr(self.operation, "Document", None)
        objs = list(getattr(self, "_doc_tool", {}).values())
        group = getattr(self, "_doc_tool_group", None)
        if group is not None:
            objs.append(group)
        for obj in objs:
            try:
                if doc is not None and doc.getObject(obj.Name) is not None:
                    doc.removeObject(obj.Name)
            except Exception:
                pass
        self._doc_tool = {}
        self._doc_tool_group = None
        self._doc_tool_key = None

    def _is_doc_tool_hit(self, pos: tuple[float, float]) -> bool:
        """O clique caiu na ferramenta temporária? (aí o FreeCAD seleciona/mede)."""
        if not getattr(self, "_doc_tool", None):
            return False
        try:
            info = self.view.getObjectInfo((int(round(pos[0])), int(round(pos[1]))))
        except Exception:
            info = None
        if not info:
            return False
        name = str(info.get("Object", "") or "")
        return any(name == o.Name for o in self._doc_tool.values())

    # ------------------------------------------------------------ posição
    def _update_position(self, world: tuple[float, float, float], wcs: tuple[float, float, float],
                         point_index: int, move_index: int) -> None:
        self.current_world = world
        self.current_wcs = wcs
        self.current_index = int(point_index)
        self.current_move_index = int(move_index)
        if getattr(self, "_hover_edge", None) is not None:
            self._hover_edge = None
            self._show_edge_hover(None)
        if type(self) is VerifyPositionSession:
            self._sync_part_visibility()
        if self.playing and getattr(self, "_skip_live_collision", True):
            # Durante o play não há booleana do OCC por quadro (era o maior custo):
            # a checagem completa roda ao pausar/avançar e em "Verificar colisões".
            self.last_collision = {"collision": False, "colliding": [], "volumes": {},
                                   "distances": {}, "stock_distances": {}, "solids": {},
                                   "skipped": True}
        else:
            self.last_collision = simcol.check_tool_collision(
                self.part_shape, self.tool, world, family=self.family, holder=self.holder,
                measure_distances=bool(getattr(self, "_measure_distances", True)) and not self.playing,
                check_cut=bool(getattr(self, "_check_cut_collision", True)),
            )
        self._update_tool_scene(self.last_collision)
        info = simpath.move_info(self.operation, self.current_move_index,
                                 self.current_index, max(1, len(self.points)))
        if self.info_bar is not None:
            self.info_bar.set_info(info, wcs, self.last_collision)
        self._update_hint(self.last_collision)

    def _update_hint(self, result: dict[str, Any]) -> None:
        if self.hint_label is None:
            return
        if result.get("collision"):
            names = []
            for n in result.get("colliding", []):
                names.append({"cut": "corte", "shank": "haste", "holder": "suporte"}.get(n, n))
            text = "Colisão: " + ", ".join(names) + ". A parte que colide fica vermelha."
        else:
            dists = result.get("distances") or {}
            parts = []
            for key, label in (("shank", "haste"), ("holder", "suporte")):
                if key in dists and dists[key] < 1e9:
                    parts.append(f"{label} a {dists[key]:.1f} mm")
            text = "Agora: sem colisão" + ((" · " + ", ".join(parts) + " da peça") if parts else "")
        self.hint_label.setText(text)
        self.hint_label.setStyleSheet(
            ("background-color:#FDECEC; color:#7F1D1D; border:1px solid #F0A8A8; border-radius:5px;"
             " padding:6px 10px; font-size:12px;") if result.get("collision") else
            ("background-color:#FFF8E1; color:#4A3B00; border:1px solid #E2C56B; border-radius:5px;"
             " padding:6px 10px; font-size:12px;")
        )
        if self.hint_label is not None:
            self.hint_label.setVisible(True)
            self.hint_label.raise_()

    def set_point(self, index: int) -> None:
        if not self.points:
            return
        index = max(0, min(len(self.points) - 1, int(index)))
        p = self.points[index]
        self._update_position(tuple(p["global"]), (float(p["x"]), float(p["y"]), float(p["z"])),
                              index, int(p.get("move", 0)))
        self._update_playback()

    def step(self, delta: int) -> None:
        self.set_point(self.current_index + int(delta))

    # ------------------------------------------------------------- player
    def _update_playback(self) -> None:
        if self.playback_bar is not None:
            self.playback_bar.sync(self.current_index, max(1, len(self.points)))

    def set_speed(self, value: float) -> None:
        self.speed = max(0.25, min(50.0, float(value)))
        bar = self.playback_bar
        if bar is not None and hasattr(bar, "set_speed_value"):
            bar.set_speed_value(self.speed)
        self._update_playback()

    def goto_start(self) -> None:
        self.pause()
        self.set_point(0)

    def goto_end(self) -> None:
        self.pause()
        self.set_point(max(0, len(self.points) - 1))

    def toggle_play(self) -> None:
        if self.playing:
            self.pause()
        else:
            self.play()

    def play(self) -> None:
        if not self.points:
            return
        if self.current_index >= len(self.points) - 1:
            self.set_point(0)
        self.playing = True
        if self._timer is not None:
            self._timer.start()
        self._update_playback()

    def pause(self) -> None:
        was_playing = self.playing
        self.playing = False
        if self._timer is not None:
            self._timer.stop()
        if was_playing and self.points and not self.closed:
            self.set_point(self.current_index)  # mede as distâncias no ponto parado
        else:
            self._update_playback()

    def _on_tick(self) -> None:
        if not self.playing or self.closed:
            return
        advance = max(1, int(round(self.speed)))
        nxt = self.current_index + advance
        if nxt >= len(self.points) - 1:
            self.set_point(len(self.points) - 1)
            self.pause()
        else:
            self.set_point(nxt)

    def _viewport_projector(self) -> Any:
        """Projeção de pontos do mundo para o viewport (convenção Coin), com cache."""
        view = self.view
        fn = getattr(view, "getPointOnViewport", None) or getattr(view, "getPointOnScreen", None)
        if fn is None:
            return None
        cache: dict[tuple[float, float, float], tuple[float, float] | None] = {}

        def proj(p: Any) -> tuple[float, float] | None:
            key = (float(p[0]), float(p[1]), float(p[2]))
            if key not in cache:
                try:
                    v = fn(App.Vector(*key))
                    cache[key] = (float(v[0]), float(v[1]))
                except Exception:
                    cache[key] = None
            return cache[key]
        return proj

    def _on_coin_mouse(self, event_cb: Any) -> None:
        """Botão esquerdo na vista 3D: se caiu sobre o percurso, leva a ferramenta
        ao ponto e consome o evento (o FreeCAD não seleciona a peça)."""
        try:
            ev = event_cb.getEvent()
            self._dragging = ev.getState() == coin.SoButtonEvent.DOWN
            if ev.getButton() != coin.SoMouseButtonEvent.BUTTON1:
                return
            if ev.getState() != coin.SoButtonEvent.DOWN:
                if getattr(self, "_consumed_press", False):
                    self._consumed_press = False
                    event_cb.setHandled()
                pending = getattr(self, "_pending_edge", None)
                if pending is not None:
                    self._pending_edge = None
                    # Depois do FreeCAD tratar o clique: a aresta fica selecionada
                    # (e a medição rápida da barra de status mostra centro/raio).
                    QtCore.QTimer.singleShot(0, lambda e=pending[0], a=pending[1]: self._select_tool_edge(e, a))
                return
            x, y = ev.getPosition().getValue()
            edge = self._tool_edge_near((float(x), float(y)))
            if edge is not None:
                self._pending_edge = (edge, bool(ev.wasCtrlDown()))
                self._consumed_press = True
                event_cb.setHandled()
                return
            if self._is_doc_tool_hit((float(x), float(y))):
                return  # clique na ferramenta: seleção normal (medir, informações)
            if self.pick_at_viewport((float(x), float(y))):
                self._consumed_press = True
                event_cb.setHandled()
        except Exception:
            pass

    # ------------------------------------------- arestas da ferramenta (ímã)
    def _tool_edges_world(self) -> list[Any]:
        """(obj, "EdgeN", pontos no mundo, ponto médio) das arestas da ferramenta."""
        key = (tuple(self.current_world), self._doc_tool_key, tuple(o.Name for o in self._doc_tool.values()))
        if key == self._edge_cache_key:
            return self._edge_cache
        edges: list[Any] = []
        for obj in self._doc_tool.values():
            try:
                shape = obj.Shape
                for i, edge in enumerate(shape.Edges, start=1):
                    # Costura do cilindro (aresta reta vertical na superfície):
                    # na tela cai em cima do eixo e roubaria o clique.
                    if obj is not self._doc_tool.get("axis") and self._is_seam(shape, edge):
                        continue
                    try:
                        pts = [(p.x, p.y, p.z) for p in edge.discretize(Number=32)]
                    except Exception:
                        continue
                    if len(pts) >= 2:
                        edges.append((obj, f"Edge{i}", pts))
            except Exception:
                continue
        self._edge_cache_key = key
        self._edge_cache = edges
        return edges

    @staticmethod
    def _is_seam(shape: Any, edge: Any) -> bool:
        """Aresta que é costura de uma face (a mesma face dos dois lados)."""
        try:
            faces = [f for f in shape.ancestorsOfType(edge, __import__("Part").Face)]
            if len(faces) >= 2 and all(f.isSame(faces[0]) for f in faces):
                return True
            if len(faces) == 1:
                return any(e.isSame(edge) for e in faces[0].Edges) and edge.isSeam(faces[0])
        except Exception:
            pass
        return False

    def _tool_edge_near(self, pos: tuple[float, float]) -> Any:
        """Aresta da ferramenta mais próxima do cursor (tolerância em pixels)."""
        if not getattr(self, "_doc_tool", None) or self.playing:
            return None
        proj = self._viewport_projector()
        if proj is None:
            return None
        try:
            dpr = float(self._widget.devicePixelRatioF()) if self._widget is not None else 1.0
        except Exception:
            dpr = 1.0
        tol = 12.0 * max(1.0, dpr)
        px, py = pos
        axis_obj = self._doc_tool.get("axis")
        best = None
        best_d = tol
        for obj, sub, pts in self._tool_edges_world():
            prev = None
            prev_w = None
            for w in pts:
                cur = proj(w)
                if cur is None:
                    prev = None
                    continue
                if prev is not None:
                    ax, ay = prev
                    bx, by = cur
                    dx, dy = bx - ax, by - ay
                    ll = dx * dx + dy * dy
                    t = 0.0 if ll < 1e-12 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
                    d = math.hypot(ax + t * dx - px, ay + t * dy - py)
                    if obj is axis_obj:
                        d -= 0.6 * tol  # eixo/centro tem prioridade
                    if d < best_d:
                        best_d = d
                        wp = tuple(prev_w[k] + t * (w[k] - prev_w[k]) for k in range(3))
                        best = (obj, sub, pts, wp)
                prev = cur
                prev_w = w
        return best

    def _show_edge_hover(self, edge: Any) -> None:
        if self.scene is None or not self.scene.available():
            return
        if edge is None:
            self.scene.set_empty("tool_edge_hover")
            return
        pts = edge[2]
        segs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        self.scene.set_polyline("tool_edge_hover", segs, (1.0, 0.85, 0.0), width=5.0, on_top=True)

    def _on_coin_move(self, event_cb: Any) -> None:
        """Passar o mouse perto de uma aresta da ferramenta a realça (amarelo)."""
        try:
            if getattr(self, "_dragging", False):
                return  # arrastando (girar/mover a vista): sem cálculo de hover
            now = time.monotonic()
            if now - self._hover_t < 0.03:
                if self._hover_edge is not None:
                    event_cb.setHandled()
                return
            self._hover_t = now
            x, y = event_cb.getEvent().getPosition().getValue()
            edge = self._tool_edge_near((float(x), float(y)))
            if edge is not None:
                # Perto da aresta: o FreeCAD não pré-seleciona a face por baixo.
                event_cb.setHandled()
            old = self._hover_edge
            same = (edge is not None and old is not None and edge[0] is old[0] and edge[1] == old[1])
            if same or (edge is None and old is None):
                self._hover_edge = edge
                return
            self._hover_edge = edge
            self._show_edge_hover(edge)
            try:
                Gui.Selection.clearPreselection()
                if edge is not None:
                    obj, sub, _pts, wp = edge
                    Gui.Selection.setPreselection(obj, sub, float(wp[0]), float(wp[1]), float(wp[2]))
            except Exception:
                pass
            try:
                if edge is not None:
                    self._widget.setCursor(QtCore.Qt.CrossCursor)
                else:
                    self._widget.unsetCursor()
            except Exception:
                pass
        except Exception:
            pass

    def _select_tool_edge(self, edge: Any, add: bool) -> None:
        """Seleciona a aresta (Ctrl soma à seleção, como no FreeCAD) para medir."""
        if self.closed:
            return
        obj, sub, _pts, wp = edge
        try:
            if not add:
                Gui.Selection.clearSelection()
            elif Gui.Selection.isSelected(obj, sub):
                Gui.Selection.removeSelection(obj, sub)  # Ctrl na já selecionada: tira
                return
            Gui.Selection.addSelection(obj.Document.Name, obj.Name, sub,
                                       float(wp[0]), float(wp[1]), float(wp[2]))
        except Exception:
            try:
                Gui.Selection.addSelection(obj, sub)
            except Exception:
                pass

    def pick_at_viewport(self, pos: tuple[float, float]) -> bool:
        """Clique em coordenadas Coin do viewport: leva a ferramenta ao ponto do percurso.

        Vários níveis Z se sobrepõem na tela; entre os trechos dentro da
        tolerância vence o mais próximo do olho (o que o usuário está vendo)."""
        proj = self._viewport_projector()
        if proj is None:
            return False
        try:
            dpr = float(self._widget.devicePixelRatioF()) if self._widget is not None else 1.0
        except Exception:
            dpr = 1.0
        tol = 10.0 * max(1.0, dpr)
        try:
            d = self.view.getViewDirection()
            vdir = (float(d.x), float(d.y), float(d.z))
        except Exception:
            vdir = (0.0, 0.0, -1.0)
        best = None
        for seg in self.path.get("segments", []):
            s0, s1 = proj(seg["a"]), proj(seg["b"])
            if s0 is None or s1 is None:
                continue
            dx, dy = s1[0] - s0[0], s1[1] - s0[1]
            L2 = dx * dx + dy * dy
            t = 0.0 if L2 <= 1e-12 else max(0.0, min(1.0, ((pos[0] - s0[0]) * dx + (pos[1] - s0[1]) * dy) / L2))
            dist = math.hypot(pos[0] - (s0[0] + dx * t), pos[1] - (s0[1] + dy * t))
            if dist > tol:
                continue
            a, b = seg["a"], seg["b"]
            world = tuple(a[k] + (b[k] - a[k]) * t for k in range(3))
            depth = sum(world[k] * vdir[k] for k in range(3))
            key = (round(depth, 3), dist)
            if best is None or key < best[0]:
                wa, wb = seg["wcs_a"], seg["wcs_b"]
                best = (key, {"distance": dist, "t": t, "segment": seg, "point": world,
                              "wcs": tuple(wa[k] + (wb[k] - wa[k]) * t for k in range(3))})
        if best is None:
            return False
        self._apply_hit(best[1])
        return True

    def _apply_hit(self, hit: dict[str, Any]) -> None:
        seg = hit["segment"]
        world = tuple(float(v) for v in hit["point"])
        wcs = tuple(float(v) for v in hit["wcs"])
        t = float(hit["t"])
        p0, p1 = seg.get("p0", {}), seg.get("p1", {})
        pt_index = int(p0.get("index", 0))
        if t >= 0.5:
            pt_index = int(p1.get("index", pt_index))
        self._update_position(world, wcs, pt_index, int(seg.get("move", 0)))

    def pick_at_screen(self, sx: float, sy: float) -> bool:
        target = (float(sx), float(sy))
        hit = simpath.nearest_path_point(self.path, self.project, target, max_px=12.0)
        if hit is not None:
            seg = hit["segment"]
            world = tuple(float(v) for v in hit["point"])
            wcs = tuple(float(v) for v in hit["wcs"])
            # ponto exato no segmento clicado (não só no vértice)
            t = float(hit["t"])
            p0, p1 = seg.get("p0", {}), seg.get("p1", {})
            pt_index = int(p0.get("index", 0))
            if t >= 0.5:
                pt_index = int(p1.get("index", pt_index))
            self._update_position(world, wcs, pt_index, int(seg.get("move", 0)))
            return True
        # Clique fora do percurso: tenta mostrar coordenadas da peça/aresta clicada.
        self._pick_part(target)
        return False

    def _pick_part(self, target: tuple[float, float]) -> None:
        if self.view is None:
            return
        info = None
        try:
            info = self.view.getObjectInfo((int(round(target[0])), int(round(target[1]))))
        except Exception:
            info = None
        if not info:
            return
        try:
            x, y, z = float(info.get("x", 0.0)), float(info.get("y", 0.0)), float(info.get("z", 0.0))
            obj_name = str(info.get("Object", "") or info.get("object", ""))
            comp = str(info.get("Component", "") or info.get("component", ""))
            text = f"Clique na peça: X {x:.3f} Y {y:.3f} Z {z:.3f}"
            if obj_name:
                text += f" · {obj_name}"
            if comp:
                text += f" · {comp}"
            self.last_pick_text = text
            if self.info_bubble is not None:
                self.info_bubble.setText(text)
        except Exception:
            pass

    def info_text(self) -> str:
        return self.info_bar.plain_text() if self.info_bar is not None else self._fallback_info_text()

    def _fallback_info_text(self) -> str:
        info = simpath.move_info(self.operation, self.current_move_index, self.current_index,
                                 max(1, len(self.points)))
        family = info["family"]
        x, y, z = self.current_wcs
        coords = f"X {2*x:.3f} Z {z:.3f}" if family == "turning" else f"X {x:.3f} Y {y:.3f} Z {z:.3f}"
        status = "Colisão" if self.last_collision.get("collision") else "Sem colisão"
        return (f"{info['operation']} | T{int(info['tool_number']):02d} {info['tool']} | "
                f"Ponto {self.current_index + 1}/{max(1, len(self.points))} | {info['move_label']} | "
                f"{coords} | F {info['feed']:g} | S {info['rpm']:g} | {status}")

    # ------------------------------------------------------------- eventos
    def _event_viewport_pos(self, obj: Any, event: Any) -> tuple[float, float] | None:
        """Converte a posição do mouse para coordenadas locais do viewport 3D."""
        try:
            if self._widget is None:
                return None
            local = event.position()
            if obj is self._widget:
                return (float(local.x()), float(local.y()))
            if self._app_filter and hasattr(event, "globalPosition"):
                gp = event.globalPosition()
                wp = self._widget.mapFromGlobal(QtCore.QPoint(int(gp.x()), int(gp.y())))
                if 0 <= wp.x() <= self._widget.width() and 0 <= wp.y() <= self._widget.height():
                    return (float(wp.x()), float(wp.y()))
                return None
            if hasattr(event, "globalPos") and hasattr(event, "globalPosition"):
                return None
            return (float(local.x()), float(local.y()))
        except Exception:
            return None

    def eventFilter(self, obj: Any, event: Any) -> bool:  # noqa: N802
        try:
            etype = event.type()
            if etype == QtCore.QEvent.KeyPress:
                key = event.key()
                if key == QtCore.Qt.Key_Escape:
                    self.close()
                    return True
                if key in (QtCore.Qt.Key_Left, QtCore.Qt.Key_Right):
                    self.step(-1 if key == QtCore.Qt.Key_Left else 1)
                    return True
            elif getattr(self, "_coin_cb", None) is not None and etype in (
                    QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseButtonRelease):
                pass  # clique tratado pelo evento Coin (_on_coin_mouse)
            elif etype == QtCore.QEvent.MouseButtonPress and event.button() == QtCore.Qt.LeftButton:
                pos = self._event_viewport_pos(obj, event)
                if pos is not None:
                    self._press_pos = pos
            elif etype == QtCore.QEvent.MouseButtonRelease and event.button() == QtCore.Qt.LeftButton:
                pos = self._event_viewport_pos(obj, event)
                if pos is not None:
                    if self._press_pos is not None and math.hypot(pos[0] - self._press_pos[0], pos[1] - self._press_pos[1]) <= 4.0:
                        self.pick_at_screen(pos[0], pos[1])
                    self._press_pos = None
            elif etype in (QtCore.QEvent.Resize, QtCore.QEvent.Show):
                self._layout_overlays()
        except Exception:
            pass
        return False

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self.playing = False
        if self._timer is not None:
            try:
                self._timer.stop()
            except Exception:
                pass
        if self.playback_bar is not None:
            try:
                self.playback_bar.hide()
                self.playback_bar.setParent(None)
                self.playback_bar.deleteLater()
            except Exception:
                pass
            self.playback_bar = None
        if getattr(self, "_coin_cb", None) is not None and self.view is not None:
            try:
                self.view.removeEventCallbackPivy(coin.SoMouseButtonEvent.getClassTypeId(), self._coin_cb)
            except Exception:
                pass
            self._coin_cb = None
        if getattr(self, "_coin_move_cb", None) is not None and self.view is not None:
            try:
                self.view.removeEventCallbackPivy(coin.SoLocation2Event.getClassTypeId(), self._coin_move_cb)
            except Exception:
                pass
            self._coin_move_cb = None
        self._hover_edge = None
        if self._event_installed and self._widget is not None:
            try:
                self._widget.removeEventFilter(self)
            except Exception:
                pass
        if self.parent_widget is not None:
            try:
                self.parent_widget.removeEventFilter(self)
            except Exception:
                pass
        for sc in getattr(self, "_shortcuts", []) or []:
            try:
                sc.setEnabled(False)
                sc.deleteLater()
            except Exception:
                pass
        self._shortcuts = []
        if getattr(self, "_app_filter", False):
            try:
                app = QtWidgets.QApplication.instance()
                if app is not None:
                    app.removeEventFilter(self)
            except Exception:
                pass
            self._app_filter = False
        for sc in getattr(self, "_shortcuts", []) or []:
            try:
                sc.setEnabled(False)
                sc.deleteLater()
            except Exception:
                pass
        self._shortcuts = []
        for w in (self.info_bar, self.info_bubble, self.hint_label):
            if w is not None:
                try:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()
                except Exception:
                    pass
        self.info_bar = None
        self.info_bubble = None
        self.hint_label = None
        self._remove_doc_tool()
        if self.scene is not None:
            try:
                self.scene.cleanup()
            except Exception:
                pass
            self.scene = None
        global _ACTIVE_SESSION
        if _ACTIVE_SESSION is self:
            _ACTIVE_SESSION = None


def verify_position(operation: Any, parent: Any | None = None, **kwargs: Any) -> VerifyPositionSession:
    global _ACTIVE_SESSION
    close_stale_sessions()
    session = VerifyPositionSession(operation, parent=parent, **kwargs)
    _ACTIVE_SESSION = session
    App._fcam_verify_session = session
    return session


def close_stale_sessions() -> None:
    """Fecha a verificação/simulação aberta, inclusive a de antes do recarrega
    (o reload zera a variável do módulo, mas a sessão antiga continua na vista)."""
    global _ACTIVE_SESSION
    for sess in (_ACTIVE_SESSION, getattr(App, "_fcam_verify_session", None)):
        if sess is not None and not getattr(sess, "closed", True):
            try:
                sess.close()
            except Exception:
                pass
    _ACTIVE_SESSION = None
    App._fcam_verify_session = None


def active_session() -> Any:
    return _ACTIVE_SESSION
