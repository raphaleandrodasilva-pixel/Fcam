"""Registro das operações CAM.

Nesta fase o registro guarda só identidade (rótulo, ícone e família). Os
esquemas de parâmetros e os geradores entram nas próximas fases, mas os
tipos já ficam estáveis para a árvore, o documento e os ícones.
"""

from __future__ import annotations

OP_TYPES: dict[str, dict[str, str]] = {
    # Fresamento
    "mill_face": {"label": "Facear", "icon": "mill_face", "family": "milling"},
    "mill_contour_2d": {"label": "Contorno 2D", "icon": "mill_contour", "family": "milling"},
    "mill_pocket_2d": {"label": "Cavidade 2D", "icon": "mill_pocket", "family": "milling"},
    "mill_drill": {"label": "Furação", "icon": "mill_drill", "family": "milling"},
    "mill_slot": {"label": "Canal", "icon": "mill_slot", "family": "milling"},
    "mill_chamfer_2d": {"label": "Chanfro 2D", "icon": "mill_chamfer", "family": "milling"},
    "mill_bore": {"label": "Interpolação helicoidal (furo)", "icon": "mill_bore", "family": "milling"},
    "mill_circle": {"label": "Circular", "icon": "mill_circle", "family": "milling"},
    "mill_thread": {"label": "Roscar (fresamento)", "icon": "mill_thread", "family": "milling"},
    "mill_trace": {"label": "Trace", "icon": "mill_trace", "family": "milling"},
    "mill_engrave": {"label": "Engrave", "icon": "mill_engrave", "family": "milling"},
    "mill_adaptive": {"label": "Adaptive 2D", "icon": "mill_adaptive", "family": "milling"},
    "mill_3d_parallel": {"label": "Paralelo 3D", "icon": "mill_3d_parallel", "family": "milling"},
    "mill_3d_waterline": {"label": "Contorno 3D (waterline)", "icon": "mill_3d_waterline", "family": "milling"},
    "mill_3d_roughing": {"label": "Desbaste 3D por níveis", "icon": "mill_3d_roughing", "family": "milling"},
    "mill_3d_horizontal": {"label": "Horizontal 3D", "icon": "mill_3d_horizontal", "family": "milling"},
    "mill_3d_scallop": {"label": "Scallop 3D", "icon": "mill_3d_scallop", "family": "milling"},
    "mill_3d_pencil": {"label": "Pencil 3D", "icon": "mill_3d_pencil", "family": "milling"},
    "mill_3d_rest": {"label": "Sobra 3D (rest)", "icon": "mill_3d_rest", "family": "milling"},
    "mill_3d_steep_shallow": {"label": "Aço e raso (Steep and Shallow)", "icon": "mill_3d_scallop", "family": "milling"},
    "mill_3d_spiral": {"label": "Espiral 3D", "icon": "mill_3d_parallel", "family": "milling"},
    "mill_3d_radial": {"label": "Radial 3D", "icon": "mill_3d_horizontal", "family": "milling"},
    "mill_3d_ramp": {"label": "Rampa 3D", "icon": "mill_3d_waterline", "family": "milling"},
    "mill_3d_project": {"label": "Projeção 3D", "icon": "mill_3d_pencil", "family": "milling"},
    "mill_3d_pocket": {"label": "Cavidade 3D", "icon": "mill_3d_roughing", "family": "milling"},
    # Torneamento
    "lathe_face": {"label": "Facear (torno)", "icon": "lathe_face", "family": "turning"},
    "lathe_profile": {"label": "Perfil externo", "icon": "lathe_profile", "family": "turning"},
    "lathe_groove": {"label": "Canal (torno)", "icon": "lathe_groove", "family": "turning"},
    "lathe_thread": {"label": "Rosca (torno)", "icon": "lathe_thread", "family": "turning"},
    "lathe_drill": {"label": "Furar (torno)", "icon": "lathe_drill", "family": "turning"},
    "lathe_bore": {"label": "Mandrilar (torno)", "icon": "lathe_bore", "family": "turning"},
    "lathe_partoff": {"label": "Corte (torno)", "icon": "lathe_partoff", "family": "turning"},
    # Fio
    "wire_contour": {"label": "Contorno (fio)", "icon": "wire_contour", "family": "wire", "implemented": True},
    "wire_nocore": {"label": "Sem retalho (cavidade)", "icon": "wire_nocore", "family": "wire", "implemented": True},
    "wire_taper": {"label": "Contorno cônico", "icon": "wire_taper", "family": "wire", "implemented": True},
    "wire_4axis": {"label": "4 eixos (perfis superior e inferior)", "icon": "wire_4axis", "family": "wire", "implemented": True},
}

DEFAULT_OPERATION_KIND = "mill_contour_2d"


def op_type_label(kind: str) -> str:
    return OP_TYPES.get(kind, {}).get("label", kind or "Operação")


def op_icon_name(kind: str) -> str:
    return OP_TYPES.get(kind, {}).get("icon", "fcam_operation")


def op_family(kind: str) -> str:
    return OP_TYPES.get(kind, {}).get("family", "milling")


def is_valid_kind(kind: str) -> bool:
    return kind in OP_TYPES


def is_implemented(kind: str) -> bool:
    """Estratégia já gera percurso (false = botão desativado 'em desenvolvimento')."""
    spec = OP_TYPES.get(str(kind))
    return bool(spec and spec.get("implemented", True))


def family_kinds(family: str) -> list[str]:
    return [key for key, spec in OP_TYPES.items() if spec.get("family") == family]
