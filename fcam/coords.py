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


def rotation_matrix(value: Any) -> tuple[float, ...]:
    """Matriz 3×3 (linha maior, tupla de 9) da rotação do WCS/modelo.

    Aceita ``App.Rotation``, quaternion (x,y,z,w), ângulos de Euler em graus
    (rx, ry, rz), ou None para identidade.
    """
    if value is None:
        return (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    try:
        if hasattr(value, "toMatrix"):
            m = value.toMatrix()
            return (float(m.A11), float(m.A12), float(m.A13),
                    float(m.A21), float(m.A22), float(m.A23),
                    float(m.A31), float(m.A32), float(m.A33))
    except Exception as exc:
        raise CoordinateError(f"Rotação do WCS inválida: {value!r}") from exc
    if isinstance(value, (tuple, list)):
        if len(value) == 4:
            try:
                x, y, z, w = (float(v) for v in value)
            except (TypeError, ValueError) as exc:
                raise CoordinateError(f"Quaternion do WCS inválido: {value!r}") from exc
            n = math.sqrt(x * x + y * y + z * z + w * w)
            if n <= 1e-12 or not math.isfinite(n):
                raise CoordinateError("Quaternion do WCS inválido (norma zero).")
            x, y, z, w = x / n, y / n, z / n, w / n
            return (
                1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w),
                2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w),
                2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y),
            )
        if len(value) == 3:
            try:
                rx, ry, rz = (math.radians(float(v)) for v in value)
            except (TypeError, ValueError) as exc:
                raise CoordinateError(f"Ângulos do WCS inválidos: {value!r}") from exc
            cx, sx = math.cos(rx), math.sin(rx)
            cy, sy = math.cos(ry), math.sin(ry)
            cz, sz = math.cos(rz), math.sin(rz)
            # R = Rz * Ry * Rx (mesma convenção do App.Rotation(rz, ry, rx))
            return (
                cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx,
                sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx,
                -sy, cy * sx, cy * cx,
            )
    raise CoordinateError(f"Rotação do WCS com formato não suportado: {value!r}")


def is_identity_matrix(m: tuple[float, ...]) -> bool:
    ident = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    return all(abs(float(a) - b) <= 1e-9 for a, b in zip(m, ident))


def setup_rotation_matrix(setup: Any) -> tuple[float, ...]:
    if setup is None:
        return rotation_matrix(None)
    for attr in ("WCSRotation", "SetupRotation"):
        value = getattr(setup, attr, None)
        if value is not None:
            return rotation_matrix(value)
    return rotation_matrix(None)


def validate_setup_frame(setup: Any) -> None:
    """Valida a rotação do WCS/setup; torneamento e fio exigem frame alinhado."""
    if setup is None:
        return
    value = None
    for attr in ("WCSRotation", "SetupRotation"):
        if hasattr(setup, attr):
            value = getattr(setup, attr, None)
            if value is not None:
                break
    if value is None or _rotation_is_identity(value):
        return
    # Garante que a rotação é representável (mesmo que não seja identidade).
    rotation_matrix(value)
    op_type = str(getattr(setup, "OperationType", "") or "")
    if op_type in ("Turning", "Wire"):
        raise CoordinateError(
            "Setup de torneamento/fio não suporta WCS rotacionado; "
            "zere a rotação do WCS no Setup."
        )


def stock_definition_for_setup(setup: Any) -> dict[str, Any]:
    """Define a geometria global do estoque (uma única fonte para UI, simulação e pós).

    Coincide com as alturas de WCS de ``context_for_setup``: topo/base globais,
    centro XY no centro da caixa do modelo e dimensões efetivas do Setup.
    """
    height = float(getattr(setup, "StockHeight", 20.0)) if setup is not None else 20.0
    length = float(getattr(setup, "StockLength", 100.0)) if setup is not None else 100.0
    width = float(getattr(setup, "StockWidth", 100.0)) if setup is not None else 100.0
    diameter = float(getattr(setup, "StockDiameter", 0.0) or 0.0) if setup is not None else 0.0
    mode = str(getattr(setup, "StockMode", "FixedBox") or "FixedBox") if setup is not None else "FixedBox"
    stock_type = str(getattr(setup, "StockType", "Box") or "Box") if setup is not None else "Box"
    if height <= 0.0:
        height = 20.0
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
        cx = (float(box.XMin) + float(box.XMax)) / 2.0
        cy = (float(box.YMin) + float(box.YMax)) / 2.0
        zmin, zmax = float(box.ZMin), float(box.ZMax)
        zlen = max(0.0, zmax - zmin)
        if mode == "RelativeBox":
            top_offset = float(getattr(setup, "StockTopOffset", 0.0) or 0.0)
            stock_top_global = zmax + top_offset
        else:
            stock_top_global = (zmin + zmax) / 2.0 + height / 2.0
        model_top_stock = zmax - stock_top_global
    else:
        zlen = height
        stock_top_global = 0.0
        model_top_stock = 0.0
    bottom_global = stock_top_global - height
    solid_shape = None
    if mode == "Solid":
        sobj = getattr(setup, "StockObject", None) if setup is not None else None
        sshape = getattr(sobj, "Shape", None) if sobj is not None else None
        try:
            if sshape is not None and not sshape.isNull() and sshape.Solids:
                solid_shape = sshape
        except Exception:
            solid_shape = None
    if solid_shape is not None:
        sb = solid_shape.BoundBox
        if not valid:
            cx = (float(sb.XMin) + float(sb.XMax)) / 2.0
            cy = (float(sb.YMin) + float(sb.YMax)) / 2.0
            zlen = float(sb.ZLength)
        # Caixa centrada no WCS que cobre o sólido (faceamento/extensões usam a caixa).
        length = 2.0 * max(cx - float(sb.XMin), float(sb.XMax) - cx)
        width = 2.0 * max(cy - float(sb.YMin), float(sb.YMax) - cy)
        height = float(sb.ZLength)
        stock_top_global = float(sb.ZMax)
        bottom_global = float(sb.ZMin)
        model_top_stock = (float(box.ZMax) - stock_top_global) if (valid and box is not None) else 0.0
    cylinder = (mode == "Cylinder" or stock_type == "Cylinder") and solid_shape is None
    if cylinder and diameter <= 0.0:
        diameter = max(length, width, 0.0)
    return {
        "mode": mode, "stock_type": stock_type, "cylinder": cylinder,
        "model_valid": valid,
        "center_x": cx, "center_y": cy,
        "length": length, "width": width, "height": height, "diameter": diameter,
        "zlen": zlen,
        "stock_top_global": stock_top_global,
        "stock_bottom_global": bottom_global,
        "model_top_stock": model_top_stock,
        "solid_shape": solid_shape,
    }


def context_for_setup(setup: Any) -> dict[str, float]:
    """Mesmo contrato de ``toolpath.stock_context_for_setup``, em um só lugar."""
    validate_setup_frame(setup)
    d = stock_definition_for_setup(setup)
    height = float(d["height"])
    wcs = getattr(setup, "WCSOrigin", None) if setup is not None else None
    wcs_x = float(wcs.x) if wcs is not None else 0.0
    wcs_y = float(wcs.y) if wcs is not None else 0.0
    wcs_z = float(wcs.z) if wcs is not None else 0.0
    cx, cy = float(d["center_x"]), float(d["center_y"])
    zlen = float(d["zlen"])
    stock_top_model = float(d["stock_top_global"])
    model_top_stock = float(d["model_top_stock"])
    origin_x = cx + wcs_x
    origin_y = cy + wcs_y
    origin_z = stock_top_model + wcs_z
    rot = setup_rotation_matrix(setup)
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
        "rotation": rot,
        "rotation_identity": is_identity_matrix(rot),
    }


def stock_shape_for_setup(setup: Any, ctx: dict[str, float] | None = None) -> Any:
    """Constrói o sólido do estoque global a partir da definição única do Setup."""
    try:
        import FreeCAD as App
        import Part
    except Exception:
        return None
    try:
        d = stock_definition_for_setup(setup)
        if d.get("solid_shape") is not None:
            return d["solid_shape"].copy()
        height = float(d["height"])
        cx, cy = float(d["center_x"]), float(d["center_y"])
        bottom = float(d["stock_bottom_global"])
        if d["cylinder"]:
            dia = float(d["diameter"]) or max(float(d["length"]), float(d["width"]))
            if dia <= 0.0:
                return None
            return Part.makeCylinder(dia / 2.0, height, App.Vector(cx, cy, bottom))
        length, width = float(d["length"]), float(d["width"])
        if length <= 0.0 or width <= 0.0:
            return None
        return Part.makeBox(length, width, height, App.Vector(cx - length / 2.0, cy - width / 2.0, bottom))
    except Exception:
        return None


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


def rotate_vector_to_wcs(vx: float, vy: float, vz: float, matrix: tuple[float, ...]) -> tuple[float, float, float]:
    """Leva um vetor do referencial do modelo para o referencial do WCS (Rᵀ·v)."""
    m = matrix
    x, y, z = float(vx), float(vy), float(vz)
    return (
        m[0] * x + m[3] * y + m[6] * z,
        m[1] * x + m[4] * y + m[7] * z,
        m[2] * x + m[5] * y + m[8] * z,
    )


def _linearize_xy_arc(prev: dict[str, Any], mv: dict[str, Any], max_step_deg: float = 7.5) -> list[dict[str, Any]]:
    """Arco XY (I/J relativos ao ponto anterior) em segmentos retos do mesmo tipo."""
    import math
    x0, y0 = float(prev.get("x", 0.0)), float(prev.get("y", 0.0))
    z0, z1 = float(prev.get("z", 0.0)), float(mv.get("z", 0.0))
    cx, cy = x0 + float(mv.get("i", 0.0) or 0.0), y0 + float(mv.get("j", 0.0) or 0.0)
    x1, y1 = float(mv.get("x", 0.0)), float(mv.get("y", 0.0))
    r = math.hypot(x0 - cx, y0 - cy)
    a0 = math.atan2(y0 - cy, x0 - cx)
    a1 = math.atan2(y1 - cy, x1 - cx)
    ccw = str(mv.get("arc", "")) in ("arc_ccw", "ccw", "G03")
    if ccw and a1 <= a0:
        a1 += 2.0 * math.pi
    if not ccw and a1 >= a0:
        a1 -= 2.0 * math.pi
    n = max(2, int(math.ceil(abs(a1 - a0) / math.radians(max_step_deg))))
    base = {k: v for k, v in mv.items() if k not in ("arc", "i", "j", "k", "x", "y", "z")}
    out = []
    for k in range(1, n + 1):
        t = k / n
        a = a0 + (a1 - a0) * t
        seg = dict(base)
        if k == n:
            seg.update({"x": x1, "y": y1, "z": z1})
        else:
            seg.update({"x": round(cx + r * math.cos(a), 6), "y": round(cy + r * math.sin(a), 6),
                        "z": round(z0 + (z1 - z0) * t, 6)})
        out.append(seg)
    return out


def transform_moves_for_post(setup: Any, moves: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compensa a rotação do WCS nos movimentos neutros antes de emitir G-code.

    Os geradores trabalham alinhados ao modelo; quando o WCS está inclinado/rotacionado
    em relação à máquina, cada coordenada/vetor é levado para o referencial do WCS.
    Arcos com rotação não identidade são bloqueados (viram curva 3D fora dos planos G17/18/19).
    """
    if setup is None:
        return moves
    validate_setup_frame(setup)
    rot = setup_rotation_matrix(setup)
    if is_identity_matrix(rot):
        return moves
    out: list[dict[str, Any]] = []
    prev: dict[str, Any] | None = None
    expanded: list[dict[str, Any]] = []
    # Leads em arco (curtos, no plano XY) viram segmentos retos; os demais arcos
    # continuam bloqueados com WCS rotacionado.
    for mv in moves or []:
        if (isinstance(mv, dict) and str(mv.get("type", "")) in ("lead_in", "lead_out")
                and str(mv.get("arc", "") or "") and prev is not None):
            expanded.extend(_linearize_xy_arc(prev, mv))
        else:
            expanded.append(mv)
        if isinstance(mv, dict) and all(k in mv for k in ("x", "y", "z")):
            prev = mv
    for idx, mv in enumerate(expanded):
        if not isinstance(mv, dict):
            out.append(mv)
            continue
        mtype = str(mv.get("type", "cut") or "cut")
        if mtype in ("arc_cw", "arc_ccw") or str(mv.get("arc", "") or ""):
            raise CoordinateError(
                f"Movimento {idx} é um arco e o WCS está rotacionado/inclinado; "
                "arcos não são suportados com WCS rotacionado. Use um perfil dedicado "
                "ou alinhe o WCS aos eixos da máquina."
            )
        nm = dict(mv)
        if all(k in nm for k in ("x", "y", "z")):
            vx, vy, vz = rotate_vector_to_wcs(nm.get("x", 0.0), nm.get("y", 0.0), nm.get("z", 0.0), rot)
            nm["x"] = round(vx, 6)
            nm["y"] = round(vy, 6)
            nm["z"] = round(vz, 6)
        for key in ("i", "j", "k"):
            if key in nm and nm.get(key) is not None:
                # offsets já são vetores no referencial do modelo
                dx, dy, dz = (float(nm.get("i", 0.0) or 0.0), float(nm.get("j", 0.0) or 0.0),
                              float(nm.get("k", 0.0) or 0.0)) if key == "i" else (
                              (float(nm.get("i", 0.0) or 0.0), float(nm.get("j", 0.0) or 0.0),
                               float(nm.get("k", 0.0) or 0.0)))
                rx, ry, rz = rotate_vector_to_wcs(dx, dy, dz, rot)
                nm["i"], nm["j"], nm["k"] = round(rx, 6), round(ry, 6), round(rz, 6)
                break
        out.append(nm)
    return out
