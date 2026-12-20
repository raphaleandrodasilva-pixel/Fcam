"""V3 — remoção de material: mapa de alturas 3 eixos (numpy) e perfil de torno."""

from __future__ import annotations

import math
from typing import Any

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None  # type: ignore

# Paleta de cores por operação (RGB 0..1)
OP_COLORS: list[tuple[float, float, float]] = [
    (0.10, 0.55, 1.00), (1.00, 0.55, 0.10), (0.18, 0.78, 0.55),
    (0.75, 0.42, 0.95), (0.95, 0.30, 0.45), (0.25, 0.75, 0.90),
    (0.85, 0.70, 0.15), (0.55, 0.65, 0.25),
]
STOCK_COLOR = (0.90, 0.83, 0.64)  # padrão (areia clara); trocável no painel da simulação

# Paleta oferecida no painel da simulação (nome, RGB 0..1).
STOCK_PALETTE = (
    ("Areia", (0.90, 0.83, 0.64)),
    ("Alumínio", (0.80, 0.84, 0.88)),
    ("Aço", (0.62, 0.66, 0.72)),
    ("Latão", (0.92, 0.76, 0.30)),
    ("Cobre", (0.88, 0.55, 0.38)),
    ("Madeira", (0.80, 0.60, 0.40)),
    ("Plástico branco", (0.96, 0.96, 0.94)),
    ("Azul", (0.45, 0.65, 0.92)),
    ("Verde", (0.55, 0.80, 0.55)),
)


def set_stock_color(rgb: tuple[float, float, float]) -> None:
    """Cor do bruto ainda não usinado (lida em tempo de execução pelas malhas)."""
    global STOCK_COLOR
    STOCK_COLOR = tuple(max(0.0, min(1.0, float(c))) for c in rgb[:3])  # type: ignore[assignment]


def color_to_hex(rgb: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{int(round(max(0.0, min(1.0, float(c))) * 255)):02x}" for c in rgb[:3])


def hex_to_color(text: str) -> tuple[float, float, float] | None:
    t = str(text or "").strip().lstrip("#")
    if len(t) != 6:
        return None
    try:
        return tuple(int(t[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        return None


def op_color(op_index: int) -> tuple[float, float, float]:
    if int(op_index) < 0:
        return STOCK_COLOR
    return OP_COLORS[int(op_index) % len(OP_COLORS)]


def _rise(tool: dict[str, Any], d: float) -> float:
    """Altura da superfície inferior da ferramenta a uma distância radial d."""
    kind = str(tool.get("type", "flat_end_mill") or "flat_end_mill")
    r = max(0.05, float(tool.get("diameter", 0.0) or 0.0) / 2.0)
    if d > r:
        return float("inf")
    corner = max(0.0, min(r, float(tool.get("corner_radius", 0.0) or 0.0)))
    if kind == "ball_end_mill":
        return r - math.sqrt(max(0.0, r * r - d * d))
    if kind == "bull_nose_end_mill" and corner > 1e-9:
        flat = r - corner
        if d <= flat:
            return 0.0
        dd = min(corner, d - flat)
        return corner - math.sqrt(max(0.0, corner * corner - dd * dd))
    if kind in ("drill", "lathe_center_drill"):
        ang = max(10.0, min(170.0, float(tool.get("tip_angle", 118.0) or 118.0)))
        cone_h = r / max(1e-6, math.tan(math.radians(ang / 2.0)))
        if d <= r:
            return cone_h * (d / r)
        return float("inf")
    return 0.0


class MaterialSimulation:
    """Interface comum: aplica pontos (WCS/global), guarda snapshots e gera malha."""

    kind = "base"

    def __init__(self, resolution: float = 1.0):
        self.resolution = max(0.1, float(resolution))
        self.snapshots: dict[int, Any] = {}
        # Último ponto aplicado (-1 = nenhum); usado para não reaplicar pontos.
        self.applied_index = -1
        self.state_version = 0
        self.warnings: list[str] = []
        self.rewinds = 0

    def apply_point(self, point: dict[str, Any], context: dict[str, Any], op_index: int = 0) -> None:
        raise NotImplementedError

    def step_to(self, index: int, apply_fn=None) -> None:
        raise NotImplementedError

    def mesh(self, color_transparent: float = 0.25) -> tuple[list[tuple[float, float, float]],
                                                             list[tuple[int, int, int]],
                                                             list[tuple[float, float, float]]]:
        raise NotImplementedError


class HeightmapRemoval(MaterialSimulation):
    """Mapa de alturas do topo do bruto (3 eixos). Não representa rebaixos."""

    kind = "heightmap"

    def __init__(self, stock_shape: Any, resolution: float = 1.0, stock_top: float | None = None,
                 margin: float = 0.5):
        super().__init__(resolution)
        self.warnings = ["Mapa de alturas 3 eixos não representa rebaixos/undercuts."]
        box = stock_shape.BoundBox
        self.xmin = float(box.XMin) - margin
        self.xmax = float(box.XMax) + margin
        self.ymin = float(box.YMin) - margin
        self.ymax = float(box.YMax) + margin
        self.zmin = float(box.ZMin)
        self.zmax = float(stock_top if stock_top is not None else box.ZMax)
        self.nx = max(2, int(math.ceil((self.xmax - self.xmin) / self.resolution)) + 1)
        self.ny = max(2, int(math.ceil((self.ymax - self.ymin) / self.resolution)) + 1)
        if np is not None:
            self.heights = np.full((self.ny, self.nx), self.zmax, dtype=float)
            self.color_ids = np.full((self.ny, self.nx), -1, dtype=np.int32)
            self._xs = self.xmin + np.arange(self.nx, dtype=float) * self.resolution
            self._ys = self.ymin + np.arange(self.ny, dtype=float) * self.resolution
            self._mesh_x = np.tile(self._xs, self.ny)
            self._mesh_y = np.repeat(self._ys, self.nx)
        else:  # fallback puro Python
            self.heights = [[self.zmax] * self.nx for _ in range(self.ny)]
            self.color_ids = [[-1] * self.nx for _ in range(self.ny)]
            self._xs = [self.xmin + ix * self.resolution for ix in range(self.nx)]
            self._ys = [self.ymin + iy * self.resolution for iy in range(self.ny)]
        self.snapshots = {}
        self.applied_index = -1
        self.state_version = 0
        self._initial = self._copy_state()
        self._state_bytes = (self.nx * self.ny) * (8 + 4)
        self.snapshot_budget = 32 * 1024 * 1024
        self.snapshot_stride = 8
        self.snapshot_limit = max(8, int(self.snapshot_budget / max(1, self._state_bytes)))
        self._mesh_topo = None
        self._dirty_rows: Any = "all"

    def _mark_dirty(self, iy0: int, iy1: int) -> None:
        d = self._dirty_rows
        if d == "all":
            return
        self._dirty_rows = (iy0, iy1) if d is None else (min(d[0], iy0), max(d[1], iy1))

    def take_dirty_rows(self) -> Any:
        """Linhas alteradas desde a última leitura: None, (iy0, iy1) ou "all"."""
        d = self._dirty_rows
        self._dirty_rows = None
        return "all" if np is None else d

    def mesh_rows(self, iy0: int, iy1: int) -> tuple[int, list, int, list]:
        """Só a faixa de linhas alterada: (início vértice, vértices, início face, cores)."""
        nx, ny = self.nx, self.ny
        iy0 = max(0, int(iy0))
        iy1 = min(ny - 1, int(iy1))
        sl = slice(iy0 * nx, (iy1 + 1) * nx)
        surf = np.empty(((iy1 - iy0 + 1) * nx, 3), dtype=float)
        surf[:, 0] = self._mesh_x[sl]
        surf[:, 1] = self._mesh_y[sl]
        surf[:, 2] = self.heights[iy0:iy1 + 1, :].ravel()
        verts = surf.tolist()
        c0 = max(0, iy0 - 1)
        c1 = min(ny - 2, iy1)
        colors: list = []
        if c1 >= c0 and nx > 1:
            cells = self.color_ids[c0:c1 + 1, :nx - 1].ravel()
            lut = self._color_lut()
            rows = np.where(cells >= 0, (cells % len(OP_COLORS)) + 1, 0)
            colors = np.repeat(lut[rows], 2, axis=0).tolist()
        return iy0 * nx, verts, c0 * (nx - 1) * 2, colors

    def _color_lut(self):
        lut = getattr(self, "_lut", None)
        if lut is None:
            lut = np.empty((len(OP_COLORS) + 1, 3), dtype=float)
            lut[0] = STOCK_COLOR
            for i, color in enumerate(OP_COLORS):
                lut[i + 1] = color
            self._lut = lut
        return lut

    def _copy_state(self):
        if np is not None:
            return (self.heights.copy(), self.color_ids.copy())
        return ([row[:] for row in self.heights], [row[:] for row in self.color_ids])

    def _restore_state(self, state) -> None:
        if np is not None:
            self.heights = state[0].copy()
            self.color_ids = state[1].copy()
        else:
            self.heights = [row[:] for row in state[0]]
            self.color_ids = [row[:] for row in state[1]]
        self._dirty_rows = "all"

    def snapshot(self, index: int) -> None:
        while len(self.snapshots) >= self.snapshot_limit and self.snapshot_stride < 4096:
            self.snapshot_stride *= 2
            self.snapshot_limit = max(8, int(self.snapshot_budget / max(1, self._state_bytes)))
            self.snapshots = {k: v for k, v in self.snapshots.items()
                              if k % self.snapshot_stride == 0}
        self.snapshots[int(index)] = self._copy_state()

    def apply_tool_at(self, x: float, y: float, z: float, tool: dict[str, Any], op_index: int = 0,
                      cut: bool = True) -> None:
        if not cut:
            return
        r = max(0.0, float(tool.get("diameter", 0.0) or 0.0) / 2.0)
        if r <= 0.0:
            return
        ix0 = max(0, int(math.floor((x - r - self.xmin) / self.resolution)))
        ix1 = min(self.nx - 1, int(math.ceil((x + r - self.xmin) / self.resolution)))
        iy0 = max(0, int(math.floor((y - r - self.ymin) / self.resolution)))
        iy1 = min(self.ny - 1, int(math.ceil((y + r - self.ymin) / self.resolution)))
        if ix0 > ix1 or iy0 > iy1:
            return
        if np is not None:
            # Carimba o disco da ferramenta de uma vez (vetorizado) em vez de
            # percorrer célula a célula em Python a cada ponto do percurso.
            xs = self._xs[ix0:ix1 + 1]
            ys = self._ys[iy0:iy1 + 1]
            d2 = (xs[None, :] - x) ** 2 + (ys[:, None] - y) ** 2
            valid = d2 <= (r + 1e-9) ** 2
            if not bool(valid.any()):
                return
            kind = str(tool.get("type", "flat_end_mill") or "flat_end_mill")
            corner = max(0.0, min(r, float(tool.get("corner_radius", 0.0) or 0.0)))
            if kind == "ball_end_mill":
                rise = r - np.sqrt(np.maximum(0.0, r * r - d2))
            elif kind == "bull_nose_end_mill" and corner > 1e-9:
                flat = r - corner
                d = np.sqrt(np.maximum(0.0, d2))
                dd = np.minimum(corner, np.maximum(0.0, d - flat))
                rise = np.where(d <= flat, 0.0,
                                corner - np.sqrt(np.maximum(0.0, corner * corner - dd * dd)))
            elif kind in ("drill", "lathe_center_drill"):
                ang = max(10.0, min(170.0, float(tool.get("tip_angle", 118.0) or 118.0)))
                cone_h = r / max(1e-6, math.tan(math.radians(ang / 2.0)))
                d = np.sqrt(np.maximum(0.0, d2))
                rise = np.where(d <= r, cone_h * (d / r), float("inf"))
            else:
                rise = np.zeros_like(d2)
            new_top = z + rise
            ok = valid & (new_top <= self.zmax + 1e-9)
            if not bool(ok.any()):
                return
            hv = self.heights[iy0:iy1 + 1, ix0:ix1 + 1]
            cv = self.color_ids[iy0:iy1 + 1, ix0:ix1 + 1]
            cut_mask = ok & (new_top < hv - 1e-9)
            if bool(cut_mask.any()):
                hv[cut_mask] = np.maximum(self.zmin, new_top[cut_mask])
                cv[cut_mask] = int(op_index)
                self._mark_dirty(iy0, iy1)
            if z < self.zmax - 1e-6:
                eq_mask = ok & (np.abs(new_top - hv) <= 1e-9) & (cv < 0)
                if bool(eq_mask.any()):
                    cv[eq_mask] = int(op_index)
                    self._mark_dirty(iy0, iy1)
            return
        for iy in range(iy0, iy1 + 1):
            gy = self.ymin + iy * self.resolution
            for ix in range(ix0, ix1 + 1):
                gx = self.xmin + ix * self.resolution
                d = math.hypot(gx - x, gy - y)
                if d > r + 1e-9:
                    continue
                new_top = float(z) + _rise(tool, d)
                if new_top > self.zmax + 1e-9:
                    continue
                if new_top < float(self.heights[iy][ix]) - 1e-9:
                    self.heights[iy][ix] = max(self.zmin, new_top)
                    self.color_ids[iy][ix] = int(op_index)
                elif abs(new_top - float(self.heights[iy][ix])) <= 1e-9 and float(z) < self.zmax - 1e-6:
                    if int(self.color_ids[iy][ix]) < 0:
                        self.color_ids[iy][ix] = int(op_index)

    def apply_point(self, point: dict[str, Any], context: dict[str, Any], op_index: int = 0) -> None:
        tool = context.get("tool") or {}
        mtype = str(point.get("type", "cut"))
        if mtype in ("rapid", "retract", "dwell"):
            return
        cut = mtype not in ("rapid", "retract")
        gx, gy, gz = [float(v) for v in point["global"]]
        prev = point.get("prev_global")
        if prev is not None:
            px, py, pz = [float(v) for v in prev]
            dist = math.hypot(gx - px, gy - py)
            n = max(1, int(math.ceil(dist / max(0.2, self.resolution * 0.4))))
            for i in range(n + 1):
                t = i / n
                self.apply_tool_at(px + (gx - px) * t, py + (gy - py) * t, pz + (gz - pz) * t,
                                   tool, op_index=op_index, cut=cut)
        else:
            self.apply_tool_at(gx, gy, gz, tool, op_index=op_index, cut=cut)
        self.state_version += 1

    def step_to(self, index: int, apply_fn=None) -> None:
        """Avança/retrocede usando snapshots; apply_fn(start, end, simulation) aplica o intervalo."""
        index = max(0, int(index))
        if index < self.applied_index:
            self.rewinds += 1
            keys = [k for k in self.snapshots if k <= index]
            if keys:
                k = max(keys)
                self._restore_state(self.snapshots[k])
                self.applied_index = k
            else:
                self._restore_state(self._initial)
                self.applied_index = -1
            self.state_version += 1
        if apply_fn is not None and index > self.applied_index:
            k = self.applied_index + 1
            while k <= index:
                boundary = ((k + self.snapshot_stride - 1) // self.snapshot_stride) * self.snapshot_stride
                nxt = min(index, boundary)
                apply_fn(k, nxt, self)
                self.applied_index = nxt
                if nxt == index or (nxt > 0 and nxt % self.snapshot_stride == 0):
                    self.snapshot(nxt)
                k = nxt + 1

    def _mesh_topology(self):
        if self._mesh_topo is not None:
            return self._mesh_topo
        nx, ny = self.nx, self.ny

        def vid(ix, iy):
            return iy * nx + ix

        tris: list[tuple[int, int, int]] = []
        for iy in range(ny - 1):
            for ix in range(nx - 1):
                a = vid(ix, iy); b = vid(ix + 1, iy); c = vid(ix + 1, iy + 1); d = vid(ix, iy + 1)
                tris.append((a, b, c))
                tris.append((a, c, d))
        n_surface_tris = len(tris)
        side_verts: list[tuple[float, float, float]] = []
        side_tris: list[tuple[int, int, int]] = []
        base = nx * ny
        if ny > 1 and nx > 1:
            for ix in range(nx - 1):
                for iy, flip in ((0, False), (ny - 1, True)):
                    a = vid(ix, iy); b = vid(ix + 1, iy)
                    ab = base + len(side_verts)
                    side_verts.append((float(self._xs[ix]), float(self._ys[iy]), self.zmin))
                    bb = base + len(side_verts)
                    side_verts.append((float(self._xs[ix + 1]), float(self._ys[iy]), self.zmin))
                    if not flip:
                        side_tris.extend([(a, ab, bb), (a, bb, b)])
                    else:
                        side_tris.extend([(a, bb, ab), (a, b, bb)])
            for iy in range(ny - 1):
                for ix, flip in ((0, False), (nx - 1, True)):
                    a = vid(ix, iy); b = vid(ix, iy + 1)
                    ab = base + len(side_verts)
                    side_verts.append((float(self._xs[ix]), float(self._ys[iy]), self.zmin))
                    bb = base + len(side_verts)
                    side_verts.append((float(self._xs[ix]), float(self._ys[iy + 1]), self.zmin))
                    if not flip:
                        side_tris.extend([(a, bb, ab), (a, b, bb)])
                    else:
                        side_tris.extend([(a, ab, bb), (a, bb, b)])
        all_tris = tris + side_tris
        coord_idx: list[int] = []
        for a, b, c in all_tris:
            coord_idx.extend((a, b, c, -1))
        side_colors = [STOCK_COLOR] * len(side_tris)
        self._mesh_topo = (all_tris, coord_idx, side_verts, side_colors, n_surface_tris)
        return self._mesh_topo

    def mesh(self, color_transparent: float = 0.25, cell_colors: Any = None):
        nx, ny = self.nx, self.ny
        if np is not None:
            all_tris, _coord_idx, side_verts, side_colors, n_surface_tris = self._mesh_topology()
            surf = np.empty((nx * ny, 3), dtype=float)
            surf[:, 0] = self._mesh_x
            surf[:, 1] = self._mesh_y
            surf[:, 2] = self.heights.ravel()
            verts = [tuple(v) for v in surf.tolist()]
            if side_verts:
                verts.extend(side_verts)
            if cell_colors is not None:
                arr = np.asarray(cell_colors, dtype=float)
                if arr.ndim == 3 and arr.shape[0] == ny and arr.shape[1] == nx:
                    cells_rgb = arr[:max(0, ny - 1), :max(0, nx - 1), :3].reshape(-1, 3)
                else:
                    cells_rgb = arr.reshape(-1, 3)
                surf_cols = np.repeat(cells_rgb, 2, axis=0)
                colors = [tuple(c) for c in surf_cols.tolist()]
            else:
                cells = self.color_ids[:max(0, ny - 1), :max(0, nx - 1)].ravel()
                lut = np.empty((len(OP_COLORS) + 1, 3), dtype=float)
                lut[0] = STOCK_COLOR
                for i, color in enumerate(OP_COLORS):
                    lut[i + 1] = color
                rows = np.where(cells >= 0, (cells % len(OP_COLORS)) + 1, 0)
                surf_cols = np.repeat(lut[rows], 2, axis=0)
                colors = [tuple(c) for c in surf_cols.tolist()]
            if side_colors:
                colors.extend(side_colors)
            return verts, all_tris, colors
        # fallback puro Python
        verts, tris, colors = [], [], []

        def vid(ix, iy):
            return iy * nx + ix
        for iy in range(ny):
            for ix in range(nx):
                verts.append((self.xmin + ix * self.resolution, self.ymin + iy * self.resolution,
                              float(self.heights[iy][ix])))
        for iy in range(ny - 1):
            for ix in range(nx - 1):
                a = vid(ix, iy); b = vid(ix + 1, iy); c = vid(ix + 1, iy + 1); d = vid(ix, iy + 1)
                if cell_colors is not None:
                    try:
                        cc = cell_colors[iy][ix]
                        col = tuple(float(v) for v in cc)
                    except Exception:
                        col = STOCK_COLOR
                else:
                    col = op_color(int(self.color_ids[iy][ix]))
                tris.append((a, b, c)); tris.append((a, c, d))
                colors.append(col); colors.append(col)
        if ny > 1 and nx > 1:
            for ix in range(nx - 1):
                for iy, flip in ((0, False), (ny - 1, True)):
                    a = vid(ix, iy); b = vid(ix + 1, iy)
                    ab = len(verts); verts.append((verts[a][0], verts[a][1], self.zmin))
                    bb = len(verts); verts.append((verts[b][0], verts[b][1], self.zmin))
                    if not flip:
                        tris.extend([(a, ab, bb), (a, bb, b)])
                    else:
                        tris.extend([(a, bb, ab), (a, b, bb)])
                    colors.extend([STOCK_COLOR, STOCK_COLOR])
            for iy in range(ny - 1):
                for ix, flip in ((0, False), (nx - 1, True)):
                    a = vid(ix, iy); b = vid(ix, iy + 1)
                    ab = len(verts); verts.append((verts[a][0], verts[a][1], self.zmin))
                    bb = len(verts); verts.append((verts[b][0], verts[b][1], self.zmin))
                    if not flip:
                        tris.extend([(a, bb, ab), (a, b, bb)])
                    else:
                        tris.extend([(a, ab, bb), (a, bb, b)])
                    colors.extend([STOCK_COLOR, STOCK_COLOR])
        return verts, tris, colors


class LatheRemoval(MaterialSimulation):
    """Perfil de raio externo/interno ao longo de Z no torno."""

    kind = "lathe"

    def __init__(self, axis_cx: float, axis_cy: float, face_z: float, stock_radius: float,
                 stock_top: float, stock_bottom: float, resolution: float = 1.0,
                 operation_kind: str = ""):
        super().__init__(resolution)
        self.threads: list[dict[str, Any]] = []
        self.cx = float(axis_cx)
        self.cy = float(axis_cy)
        self.face_z = float(face_z)
        self.stock_radius = max(0.1, float(stock_radius))
        self.zmin = float(stock_bottom)
        self.zmax = float(stock_top)
        self.nz = max(2, int(math.ceil((self.zmax - self.zmin) / self.resolution)) + 1)
        if np is not None:
            self.outer = np.full(self.nz, self.stock_radius, dtype=float)
            self.inner = np.zeros(self.nz, dtype=float)
            self.color_ids = np.full(self.nz, -1, dtype=int)
        else:
            self.outer = [self.stock_radius] * self.nz
            self.inner = [0.0] * self.nz
            self.color_ids = [-1] * self.nz
        self.snapshots = {}
        self.applied_index = -1
        self.state_version = 0
        self._initial = self._copy_state()
        self.snapshot_stride = 8

    def _copy_state(self):
        threads = [dict(t) for t in getattr(self, "threads", [])]
        if np is not None:
            return (self.outer.copy(), self.inner.copy(), self.color_ids.copy(), threads)
        return (self.outer[:], self.inner[:], self.color_ids[:], threads)

    def _restore_state(self, state) -> None:
        if np is not None:
            self.outer = state[0].copy(); self.inner = state[1].copy(); self.color_ids = state[2].copy()
        else:
            self.outer = state[0][:]; self.inner = state[1][:]; self.color_ids = state[2][:]
        self.threads = [dict(t) for t in (state[3] if len(state) > 3 else [])]

    def _apply_thread(self, meta: dict[str, Any], op_index: int) -> None:
        """Registra a zona de rosca (o filete é desenhado na malha, em hélice)."""
        z0, z1 = float(meta.get("z0", 0.0)), float(meta.get("z1", 0.0))
        for t in self.threads:
            if abs(t["z0"] - z0) < 1e-6 and abs(t["z1"] - z1) < 1e-6 and t["mode"] == meta.get("mode"):
                if t["mode"] == "internal":
                    t["r_cut"] = max(t["r_cut"], float(meta.get("r_cut", 0.0)))
                else:
                    t["r_cut"] = min(t["r_cut"], float(meta.get("r_cut", 0.0)))
                return
        self.threads.append({"z0": z0, "z1": z1, "r_cut": float(meta.get("r_cut", 0.0)),
                             "pitch": max(0.05, float(meta.get("pitch", 1.5))),
                             "starts": max(1, int(meta.get("starts", 1))),
                             "angle": float(meta.get("angle", 60.0) or 60.0),
                             "mode": str(meta.get("mode", "external")), "op": int(op_index)})
        for i in range(self.nz):
            zl = self.zmin + (self.zmax - self.zmin) * i / max(1, self.nz - 1)
            if z0 - 1e-9 <= zl <= z1 + 1e-9:
                self.color_ids[i] = int(op_index)

    def _thread_radius(self, z: float, theta: float, r_out: float, r_in: float) -> tuple[float, float]:
        """Raios externo/interno com o sulco helicoidal em V das roscas registradas."""
        for t in self.threads:
            if not (t["z0"] - 1e-9 <= z <= t["z1"] + 1e-9):
                continue
            pitch = t["pitch"]
            lead = pitch * t["starts"]
            u = (z - t["z0"] - lead * theta / (2.0 * math.pi)) % pitch
            s_ax = abs(u - pitch / 2.0)
            slope = 1.0 / max(1e-6, math.tan(math.radians(t["angle"]) / 2.0))
            if t["mode"] == "internal":
                r_in = max(r_in, min(r_out, t["r_cut"] - s_ax * slope))
            else:
                r_out = min(r_out, max(r_in, t["r_cut"] + s_ax * slope))
        return r_out, r_in

    def snapshot(self, index: int) -> None:
        self.snapshots[int(index)] = self._copy_state()

    def _zi(self, z: float) -> int:
        if self.nz <= 1:
            return 0
        t = (float(z) - self.zmin) / max(1e-9, self.zmax - self.zmin)
        return max(0, min(self.nz - 1, int(round(t * (self.nz - 1)))))

    def apply_point(self, point: dict[str, Any], context: dict[str, Any], op_index: int = 0) -> None:
        mtype = str(point.get("type", "cut"))
        if mtype in ("rapid", "retract", "dwell"):
            return
        if isinstance(point.get("thread"), dict):
            self._apply_thread(point["thread"], op_index)
            self.state_version += 1
            return
        tool = context.get("tool") or {}
        kind = str(context.get("operation") and getattr(context["operation"], "Kind", "") or "")
        internal = kind in ("lathe_bore", "lathe_drill") or (
            kind == "lathe_thread" and str(context.get("mode", "")) == "internal"
        )
        # wcs do ponto: x = raio, z = eixo
        wx = float(point.get("x", 0.0)); wz = float(point.get("z", 0.0))
        p0 = point.get("prev") or {}
        w0 = (float(p0.get("x", wx)), float(p0.get("z", wz))) if p0 else (wx, wz)
        n = max(1, int(math.ceil(max(abs(wx - w0[0]), abs(wz - w0[1])) / max(0.2, self.resolution * 0.5))))
        for i in range(n + 1):
            t = i / n
            x = w0[0] + (wx - w0[0]) * t
            z = w0[1] + (wz - w0[1]) * t
            zi = self._zi(z)
            if internal:
                # furo: aumenta o raio interno até o raio cortado (limitado ao externo)
                val = max(0.0, min(float(x), float(self.outer[zi])))
                if val > float(self.inner[zi]) + 1e-7:
                    self.inner[zi] = val
                    self.color_ids[zi] = int(op_index)
            else:
                val = max(0.0, float(x))
                # perfil externo / facear / canal: reduz o raio externo
                if kind in ("lathe_face",) or kind.startswith("lathe_"):
                    # só remove se a ferramenta está na altura/material (evita retângulo de aproximação)
                    if val < float(self.outer[zi]) - 1e-7:
                        self.outer[zi] = max(float(self.inner[zi]), val)
                        self.color_ids[zi] = int(op_index)
        self.state_version += 1

    def step_to(self, index: int, apply_fn=None) -> None:
        index = max(0, int(index))
        if index < self.applied_index:
            self.rewinds += 1
            keys = [k for k in self.snapshots if k <= index]
            if keys:
                k = max(keys)
                self._restore_state(self.snapshots[k])
                self.applied_index = k
            else:
                self._restore_state(self._initial)
                self.applied_index = -1
            self.state_version += 1
        if apply_fn is not None and index > self.applied_index:
            k = self.applied_index + 1
            while k <= index:
                boundary = ((k + self.snapshot_stride - 1) // self.snapshot_stride) * self.snapshot_stride
                nxt = min(index, boundary)
                apply_fn(k, nxt, self)
                self.applied_index = nxt
                if nxt == index or (nxt > 0 and nxt % self.snapshot_stride == 0):
                    self.snapshot(nxt)
                k = nxt + 1

    def mesh(self, color_transparent: float = 0.25, slice_colors: Any = None):
        verts, tris, colors = [], [], []
        threads = list(getattr(self, "threads", []) or [])
        ntheta = 72 if threads else 36
        nz = self.nz
        span = self.zmax - self.zmin
        rows = [self.zmin + span * i / max(1, nz - 1) for i in range(nz)]
        for t in threads:   # linhas extras na zona da rosca (filete visível)
            step = t["pitch"] / 10.0
            n_extra = min(3000, int(math.ceil((t["z1"] - t["z0"]) / max(1e-6, step))))
            rows.extend(t["z0"] + (t["z1"] - t["z0"]) * j / max(1, n_extra) for j in range(n_extra + 1))
        rows = sorted(set(round(z, 6) for z in rows))
        nrows = len(rows)
        # superfície externa e interna + tampas, em coordenadas globais (eixo Z no centro)
        row_zi = []
        for z in rows:
            zi = self._zi(z)
            row_zi.append(zi)
            zg = self.face_z + z
            ro0 = float(self.outer[zi]); ri0 = float(self.inner[zi])
            for k in range(ntheta):
                a = 2.0 * math.pi * k / ntheta
                ro, ri = (self._thread_radius(z, a, ro0, ri0) if threads else (ro0, ri0))
                ca, sa = math.cos(a), math.sin(a)
                verts.append((self.cx + ro * ca, self.cy + ro * sa, zg))  # externa
                verts.append((self.cx + ri * ca, self.cy + ri * sa, zg))  # interna
        stride = ntheta * 2

        def vid(i, k, inner):
            return i * stride + ((k % ntheta) * 2 + (1 if inner else 0))

        for i in range(nrows - 1):
            zi = row_zi[i]
            if slice_colors is not None and zi < len(slice_colors):
                try:
                    col = tuple(float(v) for v in slice_colors[zi])
                except Exception:
                    col = op_color(int(self.color_ids[zi]))
            else:
                col = op_color(int(self.color_ids[zi]))
            for k in range(ntheta):
                # externa
                a = vid(i, k, False); b = vid(i, k + 1, False)
                c = vid(i + 1, k + 1, False); d = vid(i + 1, k, False)
                tris.append((a, b, c)); tris.append((a, c, d))
                colors.extend([col, col])
                # interna (sentido invertido)
                a = vid(i, k, True); b = vid(i + 1, k, True)
                c = vid(i + 1, k + 1, True); d = vid(i, k + 1, True)
                tris.append((a, b, c)); tris.append((a, c, d))
                colors.extend([col, col])
        # tampas superior/inferior (anéis)
        for i, flip in ((0, True), (nrows - 1, False)):
            for k in range(ntheta):
                o0 = vid(i, k, False); o1 = vid(i, k + 1, False)
                i0 = vid(i, k, True); i1 = vid(i, k + 1, True)
                if not flip:
                    tris.extend([(i0, o0, o1), (i0, o1, i1)])
                else:
                    tris.extend([(i0, o1, o0), (i0, i1, o1)])
                colors.extend([STOCK_COLOR, STOCK_COLOR])
        return verts, tris, colors


def _heightmap_height_at(self, x: float, y: float) -> float | None:
    ix = int(round((float(x) - self.xmin) / self.resolution))
    iy = int(round((float(y) - self.ymin) / self.resolution))
    if ix < 0 or iy < 0 or ix >= self.nx or iy >= self.ny:
        return None
    return float(self.heights[iy][ix])


HeightmapRemoval.height_at = _heightmap_height_at


def _lathe_outer_at(self, z_wcs: float) -> float:
    return float(self.outer[self._zi(z_wcs)])


def _lathe_inner_at(self, z_wcs: float) -> float:
    return float(self.inner[self._zi(z_wcs)])


def _lathe_profile_at(self, z_wcs: float) -> tuple[float, float]:
    zi = self._zi(z_wcs)
    return float(self.inner[zi]), float(self.outer[zi])


LatheRemoval.outer_at = _lathe_outer_at
LatheRemoval.inner_at = _lathe_inner_at
LatheRemoval.profile_at = _lathe_profile_at
