"""Frame de coordenadas do Fcam: geometria global do FreeCAD ⇄ WCS do Setup.

Convenção interna: comprimentos em mm; WCS = coordenadas globais do modelo
menos ``origin = (centro_bbox_XY + WCSOrigin.XY, topo_estoque + WCSOrigin.Z)``.
Os geradores devem usar ``to_wcs_xy``/``to_wcs_z``/``to_wcs_xyz`` em vez de
repetir a subtração da origem. A conversão de unidade do G-code fica em
``fcam.units`` e acontece apenas no pós-processador.
"""

from __future__ import annotations

import math
from typing import Any

WCS_ORIGIN_ROUND_DECIMALS = 4
WCS_ROUNDTRIP_TOL = 1e-3  # mm; cobre o arredondamento de 4 casas do percurso

VALID_WCS = ("G54", "G55", "G56", "G57", "G58", "G59")


class CoordinateError(RuntimeError):
    """Frame/WCS não suportado ou inválido."""


def normalize_wcs_name(value: Any, default: str = "G54") -> str:
    text = str(value or "").strip().upper()
    if not text:
        text = default
    if text not in VALID_WCS:
        raise CoordinateError(f"Deslocamento de trabalho inválido: {value!r} (use G54 a G59).")
    return text


def _rotation_is_identity(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, (tuple, list)):
        if len(value) == 3:
            try:
                return all(abs(float(v)) <= 1e-9 or abs(abs(float(v)) - 360.0) <= 1e-9
                           for v in value)
            except (TypeError, ValueError):
                return False
        if len(value) == 4:  # quaternion (x, y, z, w)
            try:
                x, y, z, w = (float(v) for v in value)
                return abs(abs(w) - 1.0) <= 1e-9 and abs(x) + abs(y) + abs(z) <= 1e-9
            except (TypeError, ValueError):
                return False
        return False
    # FreeCAD Rotation / objeto semelhante: identity tem Angle == 0.
    angle = getattr(value, "Angle", None)
    if angle is not None:
        try:
            return abs(float(angle)) <= 1e-9 or abs(abs(float(angle)) - 2.0 * math.pi) <= 1e-9
        except (TypeError, ValueError):
            return False
    if isinstance(value, (int, float)):
        return abs(float(value)) <= 1e-9 or abs(abs(float(value)) - 360.0) <= 1e-9
    return False


def validate_setup_frame(setup: Any) -> None:
    """Bloqueia rotação de WCS/setup inexistente no Fcam v1 com erro claro."""
    if setup is None:
        return
    for attr in ("WCSRotation", "SetupRotation"):
        if hasattr(setup, attr):
            value = getattr(setup, attr, None)
            if value is not None and not _rotation_is_identity(value):
                raise CoordinateError(
                    "Setup/WCS rotacionado não é suportado nesta versão; "
                    "aligne o WCS com os eixos X/Y/Z ou remova a rotação do setup."
                )


def context_for_setup(setup: Any) -> dict[str, float]:
    """Mesmo contrato de ``toolpath.stock_context_for_setup``, em um só lugar."""
    validate_setup_frame(setup)
    height = float(getattr(setup, "StockHeight", 20.0)) if setup is not None else 20.0
    mode = str(getattr(setup, "StockMode", "FixedBox") or "FixedBox") if setup is not None else "FixedBox"
    wcs = getattr(setup, "WCSOrigin", None) if setup is not None else None
    wcs_x = float(wcs.x) if wcs is not None else 0.0
    wcs_y = float(wcs.y) if wcs is not None else 0.0
    wcs_z = float(wcs.z) if wcs is not None else 0.0
    model = getattr(setup, "Model", None) if setup is not None else None
    shape = getattr(model, "Shape", None) if model is not None else None
    cx = cy = 0.0
    valid = False
    box = None
    if shape is not None:
        try:
            if not shape.isNull() and shape.BoundBox.XLength > 0.0:
                box = shape.BoundBox
                valid = True
        except Exception:
            valid = False
    if valid and box is not None:
        cx = (box.XMin + box.XMax) / 2.0
        cy = (box.YMin + box.YMax) / 2.0
        zmin, zmax = float(box.ZMin), float(box.ZMax)
        zlen = zmax - zmin
        if mode == "RelativeBox":
            top_offset = float(getattr(setup, "StockTopOffset", 0.0) or 0.0)
            stock_top_model = zmax + top_offset
        else:
            stock_top_model = (zmin + zmax) / 2.0 + height / 2.0
        model_top_stock = zmax - stock_top_model
    else:
        zlen = height
        stock_top_model = 0.0
        model_top_stock = 0.0
    origin_x = cx + wcs_x
    origin_y = cy + wcs_y
    origin_z = stock_top_model + wcs_z
    return {
        "stock_top": -wcs_z,
        "stock_bottom": -height - wcs_z,
        "model_top": model_top_stock - wcs_z,
        "model_bottom": model_top_stock - zlen - wcs_z,
        "center_x": origin_x,
        "center_y": origin_y,
        "origin_x": origin_x,
        "origin_y": origin_y,
        "origin_z": origin_z,
    }


def to_wcs_xy(x: float, y: float, ctx: dict[str, float]) -> tuple[float, float]:
    return (float(x) - float(ctx.get("origin_x", 0.0)),
            float(y) - float(ctx.get("origin_y", 0.0)))


def to_wcs_z(z: float, ctx: dict[str, float]) -> float:
    return float(z) - float(ctx.get("origin_z", 0.0))


def to_wcs_xyz(x: float, y: float, z: float, ctx: dict[str, float]) -> tuple[float, float, float]:
    return (float(x) - float(ctx.get("origin_x", 0.0)),
            float(y) - float(ctx.get("origin_y", 0.0)),
            float(z) - float(ctx.get("origin_z", 0.0)))


def to_wcs_xyz_origin(x: float, y: float, z: float,
                      origin: list[float] | tuple[float, float, float]) -> tuple[float, float, float]:
    return (float(x) - float(origin[0]),
            float(y) - float(origin[1]),
            float(z) - float(origin[2]))


def from_wcs_xy(x: float, y: float, ctx: dict[str, float]) -> tuple[float, float]:
    return (float(x) + float(ctx.get("origin_x", 0.0)),
            float(y) + float(ctx.get("origin_y", 0.0)))


def from_wcs_xyz(x: float, y: float, z: float, ctx: dict[str, float]) -> tuple[float, float, float]:
    return (float(x) + float(ctx.get("origin_x", 0.0)),
            float(y) + float(ctx.get("origin_y", 0.0)),
            float(z) + float(ctx.get("origin_z", 0.0)))


def roundtrip_error(x: float, y: float, z: float, ctx: dict[str, float]) -> float:
    wx, wy, wz = to_wcs_xyz(x, y, z, ctx)
    bx, by, bz = from_wcs_xyz(wx, wy, wz, ctx)
    return max(abs(bx - float(x)), abs(by - float(y)), abs(bz - float(z)))


def z_wcs(z: float, origin_z: float) -> float:
    return float(z) - float(origin_z)
