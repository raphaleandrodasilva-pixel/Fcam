"""Manipulador dinâmico do WCS no viewport (estilo "WCS dinâmico" do NX).

Alças desenhadas sobre a tríade do WCS:
  - setas X/Y/Z: arrastar move a origem ao longo daquele eixo;
  - esferas nos arcos: arrastar gira o WCS em torno do terceiro eixo;
  - esfera laranja na origem: arrastar move a origem no plano da tela.
Os incrementos (mm e graus) vêm de ``get_state`` e são ajustáveis no editor.

O manipulador não grava nada no documento: ele chama ``on_change(origin_offset,
rotation)`` e o diálogo do WCS atualiza os campos (OK grava, Cancelar descarta).
"""

from __future__ import annotations

import math
from typing import Any, Callable

import FreeCAD as App

try:
    from pivy import coin
except Exception:  # pragma: no cover
    coin = None  # type: ignore

TRANSLATE_STEP = 1.0      # mm
ROTATE_STEP = 15.0        # graus
PICK_PIXELS = 9.0         # tolerância de clique em pixels

_AXIS_COLORS = {
    "x": (0.91, 0.34, 0.23),
    "y": (0.11, 0.62, 0.39),
    "z": (0.04, 0.52, 1.0),
}
# Visual do "WCS dinâmico" do NX: cones e esferas amarelos, arcos claros,
# esfera laranja na origem e rótulos XC/YC/ZC na cor de cada eixo.
_HANDLE_COLOR = (0.98, 0.80, 0.12)
_ACTIVE_COLOR = (1.0, 0.45, 0.05)
_ORIGIN_COLOR = (0.95, 0.45, 0.08)
_ARC_COLOR = (0.88, 0.88, 0.88)
_ARC_RATIO = 0.72  # raio dos arcos em relação ao comprimento dos eixos


def _snap(value: float, step: float) -> float:
    return round(value / step) * step if step > 0 else value


class WcsManipulator:
    """Alças + tratamento de mouse na vista 3D ativa."""

    def __init__(self, get_state: Callable[[], dict[str, Any]],
                 on_change: Callable[[Any, Any], None]) -> None:
        # get_state() -> {"base": Vector, "offset": Vector, "rotation": Rotation, "length": float,
        #                 "step_mm": float, "step_deg": float}  (passo 0 = livre)
        #   origem no mundo = base + offset
        self._get_state = get_state
        self._on_change = on_change
        self._view: Any = None
        self._root: Any = None
        self._sep: Any = None
        self._cb_button: Any = None
        self._cb_move: Any = None
        self._drag: dict[str, Any] | None = None
        self._active_handle: str | None = None

    # ------------------------------------------------------------ ciclo de vida
    def start(self) -> bool:
        if coin is None or not getattr(App, "GuiUp", False):
            return False
        try:
            import FreeCADGui as Gui
            view = Gui.ActiveDocument.ActiveView
            root = view.getSceneGraph()
        except Exception:
            return False
        self._view, self._root = view, root
        try:
            self._cb_button = view.addEventCallbackPivy(
                coin.SoMouseButtonEvent.getClassTypeId(), self._on_button)
            self._cb_move = view.addEventCallbackPivy(
                coin.SoLocation2Event.getClassTypeId(), self._on_move)
        except Exception:
            self._cb_button = self._cb_move = None
        self.refresh()
        return True

    def stop(self) -> None:
        view = self._view
        if view is not None:
            for kind, cb in ((coin.SoMouseButtonEvent, self._cb_button),
                             (coin.SoLocation2Event, self._cb_move)):
                if cb is not None:
                    try:
                        view.removeEventCallbackPivy(kind.getClassTypeId(), cb)
                    except Exception:
                        pass
        self._cb_button = self._cb_move = None
        self._remove_geometry()
        self._view = self._root = None
        self._drag = None

    # ------------------------------------------------------------ geometria
    def _frame(self) -> dict[str, Any]:
        st = self._get_state()
        rot = st["rotation"]
        origin = st["base"] + st["offset"]
        axes = {
            "x": rot.multVec(App.Vector(1, 0, 0)),
            "y": rot.multVec(App.Vector(0, 1, 0)),
            "z": rot.multVec(App.Vector(0, 0, 1)),
        }
        length = float(st.get("length", 20.0))
        return {"origin": origin, "axes": axes, "length": length, "state": st}

    @staticmethod
    def _rot_handle_pos(fr: dict[str, Any], axis: str) -> Any:
        # esfera entre os outros dois eixos; girá-la roda em torno de ``axis``
        a, b = {"x": ("y", "z"), "y": ("z", "x"), "z": ("x", "y")}[axis]
        d = fr["axes"][a] + fr["axes"][b]
        d.normalize()
        return fr["origin"] + d * (fr["length"] * _ARC_RATIO)

    def _remove_geometry(self) -> None:
        if self._sep is not None and self._root is not None:
            try:
                self._root.removeChild(self._sep)
            except Exception:
                pass
        self._sep = None
        if self._root is not None:
            from .wcs_overlay import remove_named_children
            remove_named_children(self._root, "FcamWCSManipulator")

    def refresh(self) -> None:
        """Redesenha as alças na posição/rotação atuais do WCS."""
        if self._root is None or coin is None:
            return
        self._remove_geometry()
        try:
            fr = self._frame()
        except Exception:
            return
        sep = coin.SoAnnotation()  # desenhado por cima do modelo
        sep.setName("FcamWCSManipulator")
        radius = max(0.6, fr["length"] * 0.075)

        def sphere(center: Any, color: tuple[float, float, float], r: float) -> None:
            sub = coin.SoSeparator()
            mat = coin.SoMaterial()
            mat.diffuseColor.setValue(*color)
            mat.emissiveColor.setValue(color[0] * 0.4, color[1] * 0.4, color[2] * 0.4)
            sub.addChild(mat)
            tr = coin.SoTranslation()
            tr.translation.setValue(float(center.x), float(center.y), float(center.z))
            sub.addChild(tr)
            sp = coin.SoSphere()
            sp.radius.setValue(float(r))
            sub.addChild(sp)
            sep.addChild(sub)

        def cone(axis: str) -> None:
            # ponta das setas (alça de translação mais visível)
            vec = fr["axes"][axis]
            tip = fr["origin"] + vec * fr["length"]
            h = max(1.2, fr["length"] * 0.16)
            color = _ACTIVE_COLOR if self._active_handle == "t" + axis else _HANDLE_COLOR
            sub = coin.SoSeparator()
            mat = coin.SoMaterial()
            mat.diffuseColor.setValue(*color)
            mat.emissiveColor.setValue(color[0] * 0.4, color[1] * 0.4, color[2] * 0.4)
            sub.addChild(mat)
            tr = coin.SoTranslation()
            center = tip - vec * (h / 2.0)
            tr.translation.setValue(float(center.x), float(center.y), float(center.z))
            sub.addChild(tr)
            ro = coin.SoRotation()
            q = App.Rotation(App.Vector(0, 1, 0), vec).Q  # SoCone aponta para +Y
            ro.rotation.setValue(q[0], q[1], q[2], q[3])
            sub.addChild(ro)
            cn = coin.SoCone()
            cn.bottomRadius.setValue(float(h * 0.42))
            cn.height.setValue(float(h))
            sub.addChild(cn)
            sep.addChild(sub)

        def arc(axis: str) -> None:
            # quarto de círculo entre os dois outros eixos (plano de rotação de ``axis``)
            a, b = {"x": ("y", "z"), "y": ("z", "x"), "z": ("x", "y")}[axis]
            va, vb = fr["axes"][a], fr["axes"][b]
            r = fr["length"] * _ARC_RATIO
            n = 24
            pts = []
            for i in range(n + 1):
                t = (math.pi / 2.0) * i / n
                q = fr["origin"] + va * (r * math.cos(t)) + vb * (r * math.sin(t))
                pts.append((float(q.x), float(q.y), float(q.z)))
            sub = coin.SoSeparator()
            mat = coin.SoMaterial()
            col = _ACTIVE_COLOR if self._active_handle == "r" + axis else _ARC_COLOR
            mat.diffuseColor.setValue(*col)
            mat.emissiveColor.setValue(col[0] * 0.6, col[1] * 0.6, col[2] * 0.6)
            sub.addChild(mat)
            ds = coin.SoDrawStyle()
            ds.lineWidth.setValue(2.5)
            sub.addChild(ds)
            co = coin.SoCoordinate3()
            co.point.setValues(0, len(pts), pts)
            sub.addChild(co)
            ls = coin.SoLineSet()
            ls.numVertices.setValue(len(pts))
            sub.addChild(ls)
            sep.addChild(sub)

        def label(axis: str) -> None:
            vec = fr["axes"][axis]
            q = fr["origin"] + vec * (fr["length"] * 1.18)
            sub = coin.SoSeparator()
            mat = coin.SoMaterial()
            mat.diffuseColor.setValue(*_AXIS_COLORS[axis])
            sub.addChild(mat)
            tr = coin.SoTranslation()
            tr.translation.setValue(float(q.x), float(q.y), float(q.z))
            sub.addChild(tr)
            font = coin.SoFont()
            font.size.setValue(14)
            sub.addChild(font)
            txt = coin.SoText2()
            txt.string.setValue(axis.upper() + "C")
            sub.addChild(txt)
            sep.addChild(sub)

        def shaft(axis: str) -> None:
            vec = fr["axes"][axis]
            p0 = fr["origin"]
            p1 = fr["origin"] + vec * fr["length"]
            sub = coin.SoSeparator()
            mat = coin.SoMaterial()
            col = _AXIS_COLORS[axis]
            mat.diffuseColor.setValue(*col)
            mat.emissiveColor.setValue(col[0] * 0.5, col[1] * 0.5, col[2] * 0.5)
            sub.addChild(mat)
            ds = coin.SoDrawStyle()
            ds.lineWidth.setValue(3.0)
            sub.addChild(ds)
            co = coin.SoCoordinate3()
            co.point.setValues(0, 2, [(float(p0.x), float(p0.y), float(p0.z)),
                                      (float(p1.x), float(p1.y), float(p1.z))])
            sub.addChild(co)
            ls = coin.SoLineSet()
            ls.numVertices.setValue(2)
            sub.addChild(ls)
            sep.addChild(sub)

        for axis in ("x", "y", "z"):
            shaft(axis)
            arc(axis)
            cone(axis)
            label(axis)
            color = _ACTIVE_COLOR if self._active_handle == "r" + axis else _HANDLE_COLOR
            sphere(self._rot_handle_pos(fr, axis), color, radius)
        sphere(fr["origin"], _ACTIVE_COLOR if self._active_handle == "o" else _ORIGIN_COLOR, radius * 1.25)
        self._root.addChild(sep)
        self._sep = sep

    # ------------------------------------------------------------ raio do mouse
    def _ray(self, pos: tuple[int, int]) -> tuple[Any, Any, float] | None:
        view = self._view
        try:
            x, y = int(pos[0]), int(pos[1])
            p = view.getPoint(x, y)
            p1 = view.getPoint(x + 1, y)
            pixel = max(1e-9, (p1 - p).Length)
            cam = view.getCameraNode()
            if cam.getTypeId() == coin.SoPerspectiveCamera.getClassTypeId():
                c = cam.position.getValue().getValue()
                d = p - App.Vector(c[0], c[1], c[2])
                # pixel na distância do ponto clicado (aproximação suficiente)
            else:
                d = view.getViewDirection()
            if d.Length < 1e-12:
                return None
            d.normalize()
            return p, d, pixel
        except Exception:
            return None

    @staticmethod
    def _dist_ray_point(p: Any, d: Any, q: Any) -> float:
        w = q - p
        return (w - d * w.dot(d)).Length

    @staticmethod
    def _closest_on_axis(o: Any, a: Any, p: Any, d: Any) -> float | None:
        """Parâmetro s do ponto do eixo (o + a*s) mais próximo do raio (p + d*t)."""
        b = a.dot(d)
        denom = 1.0 - b * b
        if denom < 1e-6:
            return None
        w0 = o - p
        return (b * d.dot(w0) - a.dot(w0)) / denom

    @staticmethod
    def _plane_hit(o: Any, n: Any, p: Any, d: Any) -> Any | None:
        dn = d.dot(n)
        if abs(dn) < 1e-6:
            return None
        t = (o - p).dot(n) / dn
        return p + d * t

    def _pick(self, pos: tuple[int, int]) -> str | None:
        ray = self._ray(pos)
        if ray is None:
            return None
        p, d, pixel = ray
        fr = self._frame()
        tol = PICK_PIXELS * pixel
        best: tuple[float, str] | None = None

        def consider(dist: float, name: str, limit: float) -> None:
            nonlocal best
            if dist <= limit and (best is None or dist < best[0]):
                best = (dist, name)

        radius = max(0.6, fr["length"] * 0.075)
        consider(self._dist_ray_point(p, d, fr["origin"]), "o", tol + radius * 1.15)
        for axis in ("x", "y", "z"):
            consider(self._dist_ray_point(p, d, self._rot_handle_pos(fr, axis)), "r" + axis, tol + radius)
            a = fr["axes"][axis]
            s = self._closest_on_axis(fr["origin"], a, p, d)
            if s is not None and fr["length"] * 0.15 <= s <= fr["length"] * 1.05:
                consider(self._dist_ray_point(p, d, fr["origin"] + a * s), "t" + axis, tol)
        return best[1] if best else None

    # ------------------------------------------------------------ eventos
    def _on_button(self, event_cb: Any) -> None:
        try:
            ev = event_cb.getEvent()
            if ev.getButton() != coin.SoMouseButtonEvent.BUTTON1:
                return
            pos = ev.getPosition().getValue()
            if ev.getState() == coin.SoMouseButtonEvent.DOWN:
                handle = self._pick(pos)
                if handle is None:
                    return
                self._begin_drag(handle, pos)
                event_cb.setHandled()
            elif ev.getState() == coin.SoMouseButtonEvent.UP and self._drag is not None:
                self._drag = None
                self._active_handle = None
                self.refresh()
                event_cb.setHandled()
        except Exception:
            self._drag = None

    def _on_move(self, event_cb: Any) -> None:
        if self._drag is None:
            return
        try:
            pos = event_cb.getEvent().getPosition().getValue()
            self._continue_drag(pos)
            event_cb.setHandled()
        except Exception:
            pass

    def _begin_drag(self, handle: str, pos: tuple[int, int]) -> None:
        ray = self._ray(pos)
        if ray is None:
            return
        p, d, _pixel = ray
        fr = self._frame()
        st = fr["state"]
        drag: dict[str, Any] = {
            "handle": handle,
            "origin": App.Vector(fr["origin"]),
            "offset": App.Vector(st["offset"]),
            "rotation": App.Rotation(st["rotation"]),
            "axes": {k: App.Vector(v) for k, v in fr["axes"].items()},
            "step_mm": float(st.get("step_mm", TRANSLATE_STEP) or 0.0),
            "step_deg": float(st.get("step_deg", ROTATE_STEP) or 0.0),
        }
        kind, axis = handle[0], handle[1:]
        if kind == "t":
            s0 = self._closest_on_axis(fr["origin"], fr["axes"][axis], p, d)
            if s0 is None:
                return
            drag["s0"] = s0
        elif kind == "r":
            hit = self._plane_hit(fr["origin"], fr["axes"][axis], p, d)
            if hit is None:
                return
            drag["v0"] = hit - fr["origin"]
        else:  # origem: plano da tela passando pela origem
            n = App.Vector(d)
            hit = self._plane_hit(fr["origin"], n, p, d)
            if hit is None:
                return
            drag["n"] = n
            drag["h0"] = hit
        self._drag = drag
        self._active_handle = handle
        self.refresh()

    def _continue_drag(self, pos: tuple[int, int]) -> None:
        drag = self._drag
        ray = self._ray(pos)
        if drag is None or ray is None:
            return
        p, d, _pixel = ray
        handle = drag["handle"]
        kind, axis = handle[0], handle[1:]
        offset = App.Vector(drag["offset"])
        rotation = App.Rotation(drag["rotation"])
        if kind == "t":
            a = drag["axes"][axis]
            s = self._closest_on_axis(drag["origin"], a, p, d)
            if s is None:
                return
            offset = drag["offset"] + a * _snap(s - drag["s0"], drag["step_mm"])
        elif kind == "r":
            c = drag["axes"][axis]
            hit = self._plane_hit(drag["origin"], c, p, d)
            if hit is None:
                return
            v0, v1 = drag["v0"], hit - drag["origin"]
            if v0.Length < 1e-9 or v1.Length < 1e-9:
                return
            ang = math.degrees(math.atan2(c.dot(v0.cross(v1)), v0.dot(v1)))
            ang = _snap(ang, drag["step_deg"])
            rotation = App.Rotation(c, ang).multiply(drag["rotation"])
        else:
            hit = self._plane_hit(drag["origin"], drag["n"], p, d)
            if hit is None:
                return
            delta = hit - drag["h0"]
            # passos de 1 mm nos eixos do WCS
            snapped = App.Vector(0, 0, 0)
            for k in ("x", "y", "z"):
                a = drag["axes"][k]
                snapped = snapped + a * _snap(delta.dot(a), drag["step_mm"])
            offset = drag["offset"] + snapped
        last = drag.get("last")
        key = (round(offset.x, 6), round(offset.y, 6), round(offset.z, 6), tuple(round(q, 9) for q in rotation.Q))
        if key == last:
            return
        drag["last"] = key
        self._on_change(offset, rotation)
