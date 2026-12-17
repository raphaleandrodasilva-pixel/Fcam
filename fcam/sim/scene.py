"""Nós temporários Coin3D na vista do FreeCAD (sem criar objetos no documento)."""

from __future__ import annotations

import math
from typing import Any

import FreeCAD as App
import Part

try:
    from pivy import coin
except Exception:  # pragma: no cover
    try:
        from pivy import coin  # type: ignore
    except Exception:
        coin = None  # type: ignore


def shape_mesh(shape: Any, tolerance: float = 0.5) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Tessela uma Shape em vértices e triângulos para Coin3D."""
    if shape is None:
        return [], []
    try:
        if shape.isNull():
            return [], []
        vertices, facets = shape.tessellate(max(0.05, float(tolerance)))
    except Exception:
        return [], []
    verts = [(float(v.x), float(v.y), float(v.z)) for v in vertices]
    tris = [(int(f[0]), int(f[1]), int(f[2])) for f in facets if len(f) >= 3]
    return verts, tris


def stock_shape_for_setup(setup: Any, ctx: dict[str, float] | None = None) -> Any | None:
    try:
        model = getattr(setup, "Model", None)
        shape = getattr(model, "Shape", None) if model is not None else None
        if shape is None or shape.isNull():
            return None
        box = shape.BoundBox
        cx, cy = (box.XMin + box.XMax) / 2.0, (box.YMin + box.YMax) / 2.0
        mode = str(getattr(setup, "StockMode", "FixedBox") or "FixedBox")
        length = float(getattr(setup, "StockLength", box.XLength + 4.0) or box.XLength + 4.0)
        width = float(getattr(setup, "StockWidth", box.YLength + 4.0) or box.YLength + 4.0)
        height = float(getattr(setup, "StockHeight", box.ZLength + 2.0) or box.ZLength + 2.0)
        if mode == "RelativeBox":
            top = box.ZMax + float(getattr(setup, "StockTopOffset", 0.0) or 0.0)
            bottom = box.ZMin - float(getattr(setup, "StockBottomOffset", 0.0) or 0.0)
            length = box.XLength + 2.0 * float(getattr(setup, "StockSideOffset", 0.0) or 0.0)
            width = box.YLength + 2.0 * float(getattr(setup, "StockSideOffset", 0.0) or 0.0)
            height = max(0.1, top - bottom)
        elif mode == "Cylinder" or str(getattr(setup, "StockType", "Box")) == "Cylinder":
            top = (box.ZMin + box.ZMax) / 2.0 + height / 2.0
        else:
            top = (box.ZMin + box.ZMax) / 2.0 + height / 2.0
        bottom = top - height
        if mode == "Cylinder" or str(getattr(setup, "StockType", "Box")) == "Cylinder":
            dia = float(getattr(setup, "StockDiameter", 0.0) or min(length, width) or 0.0)
            if dia <= 0.0:
                dia = max(length, width)
            return Part.makeCylinder(dia / 2.0, height, App.Vector(cx, cy, bottom))
        return Part.makeBox(length, width, height, App.Vector(cx - length / 2.0, cy - width / 2.0, bottom))
    except Exception:
        return None


def _rgba(color: tuple[float, float, float], transparency: float = 0.0) -> Any:
    mat = coin.SoMaterial()
    mat.diffuseColor.setValue(float(color[0]), float(color[1]), float(color[2]))
    mat.transparency.setValue(float(max(0.0, min(1.0, transparency))))
    return mat


class CoinScene:
    """Camada temporária sobre o grafo Coin da vista; cleanup remove tudo."""

    def __init__(self, view: Any):
        self.view = view
        self.root = None
        self.entry = None
        self.switches: dict[str, Any] = {}
        self.nodes: dict[str, Any] = {}
        self._colored_cache: dict[str, dict[str, Any]] = {}
        self._tool_cache: dict[str, dict[str, Any]] = {}
        if coin is None or view is None:
            return
        try:
            self.root = view.getSceneGraph()
            self.entry = coin.SoSeparator()
            self.entry.setName("FcamSimulationTemp")
            self.root.addChild(self.entry)
        except Exception:
            self.root = None
            self.entry = None

    def available(self) -> bool:
        return self.entry is not None

    def _switch(self, name: str) -> Any:
        if self.entry is None:
            return None
        sw = self.switches.get(name)
        if sw is None:
            sw = coin.SoSwitch()
            sw.setName(f"FcamSim_{name}")
            sep = coin.SoSeparator()
            sep.setName(f"FcamSimContent_{name}")
            sw.addChild(sep)
            self.entry.addChild(sw)
            self.switches[name] = sw
        return sw

    @staticmethod
    def _clear_sep(sep: Any) -> None:
        while sep.getNumChildren() > 0:
            sep.removeChild(0)

    def set_shape(self, name: str, shape: Any, color: tuple[float, float, float],
                  transparency: float = 0.0, tolerance: float = 0.5,
                  visible: bool = True) -> bool:
        sw = self._switch(name)
        if sw is None:
            return False
        sep = sw.getChild(0)
        self._clear_sep(sep)
        verts, tris = shape_mesh(shape, tolerance=tolerance)
        if not verts or not tris:
            sw.whichChild.setValue(-1)
            return False
        sep.addChild(_rgba(color, transparency))
        coords = coin.SoCoordinate3()
        coords.point.setValues(0, len(verts), verts)
        sep.addChild(coords)
        face = coin.SoIndexedFaceSet()
        idx = []
        for a, b, c in tris:
            idx.extend((a, b, c, -1))
        face.coordIndex.setValues(0, len(idx), idx)
        sep.addChild(face)
        sw.whichChild.setValue(0 if visible else -1)
        self.nodes[name] = sep
        return True

    def set_colored_mesh(self, name: str, vertices: list[tuple[float, float, float]],
                         triangles: list[tuple[int, int, int]],
                         face_colors: list[tuple[float, float, float]],
                         transparency: float = 0.25, visible: bool = True) -> bool:
        """Malha temporária com cor por face; reaproveita os nós quando a topologia não muda."""
        sw = self._switch(name)
        if sw is None:
            return False
        sep = sw.getChild(0)
        if not vertices or not triangles:
            self._clear_sep(sep)
            self._colored_cache.pop(name, None)
            sw.whichChild.setValue(-1)
            return False
        n_tri = len(triangles)
        if len(face_colors) < n_tri:
            face_colors = list(face_colors) + [(0.8, 0.8, 0.8)] * (n_tri - len(face_colors))
        cache = self._colored_cache.get(name)
        if cache is not None and cache["nv"] == len(vertices) and cache["nt"] == n_tri:
            mat = cache["mat"]
            coords = cache["coords"]
            mat.transparency.setValue(float(max(0.0, min(1.0, transparency))))
            coords.point.setValues(0, len(vertices), vertices)
            mat.diffuseColor.setValues(0, n_tri, face_colors)
            sw.whichChild.setValue(0 if visible else -1)
            return True
        self._clear_sep(sep)
        mat = coin.SoMaterial()
        mat.diffuseColor.setValues(0, n_tri, face_colors)
        mat.transparency.setValue(float(max(0.0, min(1.0, transparency))))
        sep.addChild(mat)
        binding = coin.SoMaterialBinding()
        binding.value.setValue(coin.SoMaterialBinding.PER_FACE)
        sep.addChild(binding)
        coords = coin.SoCoordinate3()
        coords.point.setValues(0, len(vertices), vertices)
        sep.addChild(coords)
        face = coin.SoIndexedFaceSet()
        idx: list[int] = []
        for a, b, c in triangles:
            idx.extend((int(a), int(b), int(c), -1))
        face.coordIndex.setValues(0, len(idx), idx)
        if hasattr(face, "materialIndex"):
            mids = list(range(n_tri))
            face.materialIndex.setValues(0, len(mids), mids)
        sep.addChild(face)
        self._colored_cache[name] = {"nv": len(vertices), "nt": n_tri,
                                     "mat": mat, "coords": coords, "face": face}
        self.nodes[name] = sep
        sw.whichChild.setValue(0 if visible else -1)
        return True

    def set_tool_mesh(self, name: str, key: Any, vertices: list[tuple[float, float, float]],
                      triangles: list[tuple[int, int, int]], color: tuple[float, float, float],
                      transparency: float, translate: tuple[float, float, float],
                      visible: bool = True) -> bool:
        """Desenha malha cacheada da ferramenta movendo só a translação da pose."""
        sw = self._switch(name)
        if sw is None:
            return False
        sep = sw.getChild(0)
        if not vertices or not triangles:
            self._clear_sep(sep)
            self._tool_cache.pop(name, None)
            sw.whichChild.setValue(-1)
            return False
        cache = self._tool_cache.get(name)
        tx, ty, tz = float(translate[0]), float(translate[1]), float(translate[2])
        if (cache is None or cache["key"] != key or cache["nv"] != len(vertices)
                or cache["nt"] != len(triangles)):
            self._clear_sep(sep)
            tr = coin.SoTranslation()
            tr.translation.setValue(tx, ty, tz)
            sep.addChild(tr)
            mat = coin.SoMaterial()
            mat.diffuseColor.setValue(float(color[0]), float(color[1]), float(color[2]))
            mat.transparency.setValue(float(max(0.0, min(1.0, transparency))))
            sep.addChild(mat)
            coords = coin.SoCoordinate3()
            coords.point.setValues(0, len(vertices), vertices)
            sep.addChild(coords)
            face = coin.SoIndexedFaceSet()
            idx: list[int] = []
            for a, b, c in triangles:
                idx.extend((int(a), int(b), int(c), -1))
            face.coordIndex.setValues(0, len(idx), idx)
            sep.addChild(face)
            cache = {"key": key, "nv": len(vertices), "nt": len(triangles),
                     "tr": tr, "mat": mat, "coords": coords, "face": face}
            self._tool_cache[name] = cache
            self.nodes[name] = sep
        else:
            cache["tr"].translation.setValue(tx, ty, tz)
            cache["mat"].diffuseColor.setValue(float(color[0]), float(color[1]), float(color[2]))
            cache["mat"].transparency.setValue(float(max(0.0, min(1.0, transparency))))
        sw.whichChild.setValue(0 if visible else -1)
        return True

    def set_empty(self, name: str, visible: bool = False) -> None:
        sw = self._switch(name)
        if sw is None:
            return
        self._clear_sep(sw.getChild(0))
        sw.whichChild.setValue(0 if visible else -1)

    def set_polyline(self, name: str, segments: list[tuple[tuple[float, float, float], tuple[float, float, float]]],
                     color: tuple[float, float, float], width: float = 2.0, visible: bool = True) -> None:
        sw = self._switch(name)
        if sw is None:
            return
        sep = sw.getChild(0)
        self._clear_sep(sep)
        if not segments:
            sw.whichChild.setValue(-1)
            return
        sep.addChild(_rgba(color, 0.0))
        draw = coin.SoDrawStyle()
        draw.lineWidth.setValue(float(width))
        sep.addChild(draw)
        coords = coin.SoCoordinate3()
        pts: list[tuple[float, float, float]] = []
        idx: list[int] = []
        for a, b in segments:
            i = len(pts)
            pts.extend((a, b))
            idx.extend((i, i + 1, -1))
        coords.point.setValues(0, len(pts), pts)
        sep.addChild(coords)
        line = coin.SoIndexedLineSet()
        line.coordIndex.setValues(0, len(idx), idx)
        sep.addChild(line)
        sw.whichChild.setValue(0 if visible else -1)

    def set_visible(self, name: str, visible: bool) -> None:
        sw = self.switches.get(name)
        if sw is not None:
            sw.whichChild.setValue(0 if visible else -1)

    def cleanup(self) -> None:
        if self.entry is not None and self.root is not None:
            try:
                self.root.removeChild(self.entry)
            except Exception:
                pass
        self.switches.clear()
        self.nodes.clear()
        self._colored_cache.clear()
        self._tool_cache.clear()
        self.entry = None
        self.root = None

    def node_count(self) -> int:
        if self.entry is None:
            return 0
        try:
            return int(self.entry.getNumChildren())
        except Exception:
            return 0
