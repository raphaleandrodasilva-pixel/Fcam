"""Parâmetros de operação de fresamento 2,5D no padrão do Fusion.

O painel da operação segue as abas do Fusion: Ferramenta (dados de corte),
Geometria (lado/sentido), Alturas (referência + deslocamento), Passes e
Ligações (entrada, saída e rampa). Este módulo é puro Python e é a única
fonte de padrões, validação e números derivados.
"""

from __future__ import annotations

import copy
import json
import math
from typing import Any

from .models import COOLANTS, MATERIALS, tool_type_label

LEAD_TYPES: dict[str, str] = {
    "none": "Nenhuma",
    "line": "Reta",
    "arc": "Arco tangente",
    "perp": "Perpendicular",
}

RAMP_TYPES: dict[str, str] = {
    "none": "Nenhuma",
    "linear": "Linear",
    "zigzag": "Zigue-zague",
    "helix": "Helicoidal",
}

RETRACT_POLICIES: dict[str, str] = {
    "full": "Completa (altura de retração)",
    "minimal": "Mínima (distância de segurança sobre o corte)",
    "shortest": "Mais curta (ligação direta na altura segura)",
}

SIDES: dict[str, str] = {
    "outside": "Fora do contorno",
    "inside": "Dentro do contorno",
    "center": "Sobre o contorno",
}

DIRECTIONS: dict[str, str] = {
    "climb": "Concordante (subindo)",
    "conventional": "Discordante (descendo)",
}

PASS_DIRECTIONS: dict[str, str] = {
    "x": "Ao longo de X",
    "y": "Ao longo de Y",
}

PASS_MODES: dict[str, str] = {
    "zigzag": "Vai-e-volta (zigue-zague)",
    "one_way": "Mão única",
}

DEPTH_ORDERS: dict[str, str] = {
    "by_region": "Por cavidade",
    "by_depth": "Por profundidade",
}

TAB_MODES: dict[str, str] = {
    "count": "Quantidade",
    "positions": "Posições (graus)",
}

TAB_SHAPES: dict[str, str] = {
    "rect": "Retangular",
    "round": "Arredondada",
    "triangular": "Triangular",
}

DRILL_ORDERS: dict[str, str] = {
    "selection": "Ordem da seleção",
    "shortest": "Menor caminho",
}

BORE_PITCH_MODES: dict[str, str] = {
    "pitch": "Passo por volta (mm)",
    "angle": "Ângulo da rampa (°)",
}

BORE_DIRECTIONS: dict[str, str] = {
    "climb": "Concordante (anti-horário no furo)",
    "conventional": "Discordante (horário no furo)",
}

CIRCLE_MODES: dict[str, str] = {
    "hole": "Furo (interno)",
    "boss": "Pino (externo)",
}

CIRCLE_DESCENTS: dict[str, str] = {
    "levels": "Níveis de Z",
    "helix": "Helicoidal",
}

THREAD_MODES: dict[str, str] = {
    "internal": "Interna",
    "external": "Externa",
}

WIRE_COMPENSATIONS: dict[str, str] = {
    "control": "No controle (G41/G42 + D)",
    "cam": "Calculado no CAM",
}

WIRE_TAPER_MODES: dict[str, str] = {
    "inward": "Para dentro",
    "outward": "Para fora",
}

WIRE_TAPER_REFS: dict[str, str] = {
    "upper": "Plano superior",
    "lower": "Plano inferior",
}

WIRE_CORNER_TREATMENTS: dict[str, str] = {
    "sharp": "Aresta viva",
    "conical": "Cônica",
}

WIRE_ENTRY_TYPES: dict[str, str] = {
    "none": "Sem entrada",
    "line": "Reta a partir do furo",
    "arc": "Arco a partir do furo",
}

WIRE_BRIDGE_STOPS: dict[str, str] = {
    "M00": "M00 (parada obrigatória)",
    "M01": "M01 (parada opcional)",
}

DRILL_TEMPLATES: dict[str, str] = {
    # Modelos de UM ciclo (uma ferramenta). Para várias operações reais
    # (centro + furo + rosca) use "Criar sequência" (drill_templates.py).
    "custom": "Personalizado",
    "spot_drill": "Ponto de centro (raso, G82)",
    "drill_tap": "Roscar com macho (G84)",
    "drill_peck": "Pica-pau (G83)",
    "drill_ream": "Alargar (G85)",
    "drill_bore": "Mandrilar (G86/G89)",
    "drill_counterbore": "Rebaixar com espera (G82)",
}

POCKET_PATTERNS: dict[str, str] = {
    "offset": "Deslocamento (concêntrico)",
    "spiral": "Espiral",
    "morph": "Morph",
    "zigzag": "Zigue-zague (vai-e-volta)",
    "parallel": "Paralelo (um sentido)",
}

# Desbaste/Cavidade 3D: os padrões do 2D + adaptativo (carga constante, padrão).
ROUGH_3D_PATTERNS: dict[str, str] = {
    "adaptive": "Adaptativo (carga constante)",
    "offset": "Deslocamento (concêntrico)",
    "spiral": "Espiral",
    "zigzag": "Zigue-zague (vai-e-volta)",
    "parallel": "Paralelo (um sentido)",
}

FACE_PATTERNS: dict[str, str] = {
    "lines": "Linhas (zigue-zague / mão única)",
    "spiral": "Espiral (concêntrico)",
}

FACE_STARTS: dict[str, str] = {
    "outside_in": "Da periferia para o centro",
    "inside_out": "Do centro para a periferia",
}

# Ordem dos laços nos padrões concêntricos (deslocamento/espiral/morph).
POCKET_STARTS: dict[str, str] = {
    "outside_in": "De fora para dentro",
    "inside_out": "Do centro para fora",
}

BOUNDARY_MODES: dict[str, str] = {
    "stock": "Bruto",
    "selection": "Seleção",
}

TOOL_POSITIONS: dict[str, str] = {
    "inside": "Dentro",
    "center": "Centro",
    "outside": "Fora",
}

BOUNDARY_SIDES: dict[str, str] = {
    "inside": "Dentro da área (cavidade)",
    "outside": "Fora da área (face como ilha)",
}

# Operações de desbaste usam tolerância maior (0,03 mm típico) que acabamento (0,01 mm).
ROUGHING_KINDS = {
    "mill_pocket_2d", "mill_adaptive", "mill_3d_roughing", "mill_3d_rest",
}

DRILL_CYCLES: dict[str, str] = {
    "drill": "Furo direto (G81)",
    "counterbore": "Furo com espera no fundo / rebaixo (G82)",
    "chip_break": "Pica-pau com quebra-cavaco (G73)",
    "peck": "Pica-pau com saída total (G83)",
    "tap": "Rosquear com macho — rosca direita (G84)",
    "tap_left": "Rosquear com macho — rosca esquerda (G74)",
    "ream": "Alargar / mandrilar com saída em avanço (G85)",
    "bore": "Mandrilar — para o fuso e sai rápido (G86) / com espera (G89)",
    "fine_bore": "Mandrilamento fino — orienta e afasta antes de sair (G76)",
}

# Direção do afastamento no mandrilamento fino (G76 / Heidenhain Q214).
BORE_SHIFT_DIRS: dict[str, str] = {
    "-X": "−X", "+X": "+X", "-Y": "−Y", "+Y": "+Y",
}

DRILL_RETURN_PLANES: dict[str, str] = {
    "G99": "G99 — retornar ao plano R",
    "G98": "G98 — retornar ao plano inicial",
}

REFERENCE_LABELS: dict[str, str] = {
    "clearance_plane": "Absoluto (Z)",
    "stock_top": "Topo do bruto",
    "stock_bottom": "Fundo do bruto",
    "model_top": "Topo do modelo",
    "model_bottom": "Fundo do modelo",
    "face": "Face selecionada…",
}

# Todas as alturas aceitam as mesmas referências (inclusive clearance): topo/fundo
# do bruto (estoque), topo/fundo do modelo, absoluto em Z e uma face escolhida no
# modelo. A ordem só destaca a opção mais comum para cada altura.
_ALL_REFS = ["stock_top", "stock_bottom", "model_top", "model_bottom", "clearance_plane", "face"]
HEIGHT_REFERENCES: dict[str, list[str]] = {
    "clearance": ["clearance_plane", "stock_top", "stock_bottom", "model_top", "model_bottom", "face"],
    "retract": ["stock_top", "model_top", "stock_bottom", "model_bottom", "clearance_plane", "face"],
    "feed": ["stock_top", "model_top", "model_bottom", "stock_bottom", "clearance_plane", "face"],
    "top": ["model_top", "stock_top", "model_bottom", "stock_bottom", "clearance_plane", "face"],
    "bottom": ["model_bottom", "model_top", "stock_bottom", "stock_top", "clearance_plane", "face"],
}

HEIGHT_LABELS: dict[str, str] = {
    "clearance": "Altura de clearance",
    "retract": "Altura de retração",
    "feed": "Altura de entrada",
    "top": "Altura do topo",
    "bottom": "Altura do fundo",
}

DEFAULT_PARAMETERS: dict[str, dict[str, Any]] = {
    "geometry": {
        "side": "outside",
        "direction": "climb",
        "compensation": "off",
        "boundary_mode": "stock",
        "tool_position": "inside",
        "boundary_offset": 0.0,
        "boundary_side": "inside",
    },
    "cutting": {
        "preset": "Padrão",
        "rpm": 8000,
        "feed_per_tooth": 0.05,
        "plunge_feed": 300.0,
        "ramp_feed": 350.0,
        "lead_in_feed": 0.0,
        "lead_out_feed": 0.0,
        "retract_feed": 0.0,
        "transition_feed": 0.0,
        "speed_mode": "rpm",
        "surface_speed": 0.0,
        "material": "",
        "coolant": "flood",
    },
    "heights": {
        # "override": False = segue o padrão de alturas definido no Setup.
        "clearance": {"from": "clearance_plane", "offset": 10.0, "override": False},
        "retract": {"from": "stock_top", "offset": 5.0, "override": False},
        "feed": {"from": "stock_top", "offset": 1.0, "override": False},
        "top": {"from": "model_top", "offset": 0.0, "override": False},
        "bottom": {"from": "model_bottom", "offset": 0.0, "override": False},
    },
    "passes": {
        "multiple_depths": True,
        "max_stepdown": 2.0,
        "stepover": 5.0,
        "stepover_min": 0.0,
        "stepover_max": 0.0,
        "pocket_pattern": "offset",
        "pocket_start": "outside_in",
        "pocket_angle": 0.0,
        "stock_to_leave_radial": 0.0,
        "stock_to_leave_axial": 0.0,
        "finish_passes": 1,
        "finish_stepover": 0.2,
        "bottom_finish_passes": 0,
        "spring_pass": False,
        "radial_rough_passes": 1,
        "radial_rough_stepover": 0.0,
        "depth_order": "by_region",
        "tolerance": 0.01,
        "smoothing": 0,
        "tabs": False,
        "tab_mode": "count",
        "tab_count": 4,
        "tab_width": 4.0,
        "tab_height": 2.0,
        "tab_shape": "rect",
        "tab_angle": 0.0,
        "tab_positions": "0, 90, 180, 270",
        "taper_angle": 0.0,
        "chamfer_width": 0.5,
        "chamfer_tip_offset": 0.5,
        "open_extension_start": 0.0,
        "open_extension_end": 0.0,
        "rest_machining": False,
        "rest_tool_diameter": 0.0,
        "finish_depth": 0.0,
        "finish_depth_passes": 0,
        "flat_area_detection": False,
        "pocket_corner_radius": 0.0,
        "adaptive_min_radius": 0.0,
        "pre_drill_entry": False,
        "pre_drill_depth": 0.0,
        "pass_direction": "x",
        "pass_mode": "zigzag",
        "face_pattern": "lines",
        "face_start": "outside_in",
        "pass_angle": 0.0,
        "stock_extension": 2.0,
        "blank_distance": 0.0,
        "floor_stock": 0.0,
        "wall_stock": 0.0,
        "drill_cycle": "drill",
        "drill_order": "selection",
        "drill_template": "custom",
        "drill_return_plane": "G99",
        "dwell_time": 0.0,
        "ream_allowance": 0.0,
        "counterbore_diameter": 0.0,
        "counterbore_depth": 0.0,
        "spot_depth": 0.0,
        "bore_shift": 0.2,
        "bore_shift_dir": "-X",
        "peck_depth": 2.0,
        "chip_break_retract": 1.0,
        "drill_tip_through": False,
        "drill_breakthrough": 0.0,
        "bore_diameter": 0.0,
        "bore_pitch": 1.0,
        "bore_pitch_mode": "pitch",
        "bore_ramp_angle": 3.0,
        "bore_direction": "climb",
        "bore_bottom_pass": True,
        "bore_depth": 0.0,
        "circle_mode": "hole",
        "circle_descent": "levels",
        "circle_diameter": 0.0,
        "circle_offset": 0.0,
        "thread_mode": "internal",
        "thread_diameter": 0.0,
        "thread_pitch": 1.5,
        "thread_starts": 1,
        "trace_offset": 0.0,
        "engrave_depth": 0.2,
        "engrave_passes": 1,
        "engrave_width": 0.0,
        "adaptive_load": 40.0,
        "stock_3d": 0.0,
        "waterline_min_slope": 0.0,
        "waterline_max_slope": 90.0,
        "rough_stepover": 50.0,
        "rough_pattern": "adaptive",
        "lathe_hole_depth": 0.0,
        "lathe_profile_start_ext": 0.0,
        "lathe_profile_end_ext": 0.0,
        "lathe_groove_z": -10.0,
        "lathe_groove_width": 0.0,
        "lathe_groove_depth": 1.0,
        "lathe_groove_overlap": 0.25,
        "lathe_groove_peck_depth": 0.0,
        "lathe_groove_finish": True,
        "lathe_partoff_z": -10.0,
        "lathe_partoff_feed_reduction": 0.5,
        "lathe_thread_length": 20.0,
        "lathe_thread_clearance": 2.0,
        "lathe_thread_finish_passes": 1,
        "lathe_thread_chamfer": 0,
        "lathe_thread_spring_passes": 0,
        "scallop_height": 0.05,
        "pencil_min_angle": 30.0,
        "pencil_depth": 0.0,
        "rest_previous_diameter": 0.0,
        "rest_threshold": 0.05,
        "steep_angle": 45.0,
        # Fio (erosão) — Parte 4
        "wire_diameter": 0.25,
        "wire_gap": 0.03,
        "wire_stock": 0.1,
        "wire_skim_passes": 2,
        "wire_skim_offset": 0.02,
        "wire_alternate_skim": True,
        "wire_compensation": "control",
        "wire_offset_number": 1,
        "wire_condition": "C1",
        "wire_feed": 6.0,
        "wire_passes": [],
        "wire_taper_angle": 0.0,
        "wire_taper_mode": "inward",
        "wire_taper_reference": "upper",
        "wire_corner_treatment": "sharp",
        "wire_max_angle": 30.0,
        "wire_nocore_stepover": 2.0,
        "wire_nocore_max_passes": 60,
        "wire_entry_type": "line",
        "wire_entry_radius": 2.0,
        "wire_bridge": False,
        "wire_bridge_length": 3.0,
        "wire_bridge_stop": "M00",
    },
    "linking": {
        "lead_in_type": "arc",
        "lead_in_size": 2.0,
        "lead_out_type": "arc",
        "lead_out_size": 2.0,
        "overlap": 0.5,
        "ramp_type": "linear",
        "ramp_angle": 3.0,
        "ramp_length": 5.0,
        "helix_diameter": 6.0,
        "every_pass": True,
        "lead_out_same_as_in": False,
        "lead_in_sweep_angle": 90.0,
        "lead_out_sweep_angle": 90.0,
        "lead_vertical": True,
        "keep_down": False,
        "collision_tool_model": True,
        "keep_down_distance": 50.0,
        "keep_down_lift": 0.5,
        "retract_policy": "full",
        "safe_distance": 2.0,
        "entry": {"mode": "auto", "x": 0.0, "y": 0.0, "z": 0.0},
        "exit": {"mode": "auto", "x": 0.0, "y": 0.0, "z": 0.0},
    },
}

COMPENSATION_TYPES: dict[str, str] = {
    "off": "Desligada",
    "in_control": "No controle (G41/G42)",
    "in_computer": "No CAM",
    "wear": "Desgaste",
    "inverse_wear": "Inversa de desgaste (G41/G42)",
}

_HEIGHT_KEYS = ("clearance", "retract", "feed", "top", "bottom")

_INT_FIELDS = {
    ("cutting", "rpm"),
    ("passes", "finish_passes"),
    ("passes", "bottom_finish_passes"),
    ("passes", "radial_rough_passes"),
    ("passes", "smoothing"),
    ("passes", "tab_count"),
    ("passes", "thread_starts"),
    ("passes", "lathe_thread_finish_passes"),
    ("passes", "lathe_thread_chamfer"),
    ("passes", "lathe_thread_spring_passes"),
    ("passes", "engrave_passes"),
    ("passes", "wire_skim_passes"),
    ("passes", "wire_offset_number"),
    ("passes", "wire_nocore_max_passes"),
    ("passes", "finish_depth_passes"),
}
_FLOAT_FIELDS = {
    ("cutting", "feed_per_tooth"),
    ("cutting", "plunge_feed"),
    ("cutting", "ramp_feed"),
    ("cutting", "lead_in_feed"),
    ("cutting", "lead_out_feed"),
    ("cutting", "retract_feed"),
    ("cutting", "transition_feed"),
    ("cutting", "surface_speed"),
    ("passes", "max_stepdown"),
    ("passes", "stepover"),
    ("passes", "stock_to_leave_radial"),
    ("passes", "stock_to_leave_axial"),
    ("passes", "finish_stepover"),
    ("passes", "radial_rough_stepover"),
    ("passes", "tolerance"),
    ("passes", "tab_width"),
    ("passes", "tab_height"),
    ("passes", "tab_angle"),
    ("passes", "taper_angle"),
    ("passes", "chamfer_width"),
    ("passes", "chamfer_tip_offset"),
    ("passes", "open_extension_start"),
    ("passes", "open_extension_end"),
    ("passes", "rest_tool_diameter"),
    ("passes", "finish_depth"),
    ("passes", "pocket_corner_radius"),
    ("passes", "adaptive_min_radius"),
    ("passes", "pre_drill_depth"),
    ("passes", "stepover_min"),
    ("passes", "stepover_max"),
    ("passes", "pocket_angle"),
    ("passes", "dwell_time"),
    ("passes", "ream_allowance"),
    ("passes", "counterbore_diameter"),
    ("passes", "counterbore_depth"),
    ("passes", "spot_depth"),
    ("passes", "bore_shift"),
    ("passes", "pass_angle"),
    ("passes", "stock_extension"),
    ("passes", "blank_distance"),
    ("passes", "floor_stock"),
    ("passes", "wall_stock"),
    ("passes", "bore_diameter"),
    ("passes", "bore_pitch"),
    ("passes", "bore_ramp_angle"),
    ("passes", "bore_depth"),
    ("passes", "circle_diameter"),
    ("passes", "circle_offset"),
    ("passes", "thread_diameter"),
    ("passes", "thread_pitch"),
    ("passes", "trace_offset"),
    ("passes", "engrave_depth"),
    ("passes", "engrave_width"),
    ("passes", "adaptive_load"),
    ("passes", "stock_3d"),
    ("passes", "waterline_min_slope"),
    ("passes", "waterline_max_slope"),
    ("passes", "rough_stepover"),
    ("passes", "lathe_hole_depth"),
    ("passes", "lathe_profile_start_ext"),
    ("passes", "lathe_profile_end_ext"),
    ("passes", "lathe_groove_z"),
    ("passes", "lathe_groove_width"),
    ("passes", "lathe_groove_depth"),
    ("passes", "lathe_groove_overlap"),
    ("passes", "lathe_groove_peck_depth"),
    ("passes", "lathe_partoff_z"),
    ("passes", "lathe_partoff_feed_reduction"),
    ("passes", "lathe_thread_length"),
    ("passes", "lathe_thread_clearance"),
    ("passes", "lathe_thread_finish_passes"),
    ("passes", "lathe_thread_chamfer"),
    ("passes", "lathe_thread_spring_passes"),
    ("passes", "scallop_height"),
    ("passes", "pencil_min_angle"),
    ("passes", "pencil_depth"),
    ("passes", "rest_previous_diameter"),
    ("passes", "steep_angle"),
    ("passes", "rest_threshold"),
    ("passes", "wire_diameter"),
    ("passes", "wire_gap"),
    ("passes", "wire_stock"),
    ("passes", "wire_skim_offset"),
    ("passes", "wire_feed"),
    ("passes", "wire_taper_angle"),
    ("passes", "wire_max_angle"),
    ("passes", "wire_nocore_stepover"),
    ("passes", "wire_entry_radius"),
    ("passes", "wire_bridge_length"),
    ("geometry", "boundary_offset"),
    ("linking", "lead_in_sweep_angle"),
    ("linking", "lead_out_sweep_angle"),
    ("linking", "keep_down_distance"),
    ("linking", "keep_down_lift"),
    ("passes", "peck_depth"),
    ("passes", "chip_break_retract"),
    ("passes", "drill_breakthrough"),
    ("linking", "lead_in_size"),
    ("linking", "lead_out_size"),
    ("linking", "overlap"),
    ("linking", "ramp_angle"),
    ("linking", "ramp_length"),
    ("linking", "helix_diameter"),
    ("linking", "safe_distance"),
}


def default_stock_context(height: float = 20.0) -> dict[str, float]:
    """Contexto de alturas quando só se conhece a altura do estoque.

    O topo do estoque e o topo do modelo ficam em Z=0; o fundo do modelo é
    o fundo do estoque. O painel usa isto para mostrar os Z resolvidos antes
    de a geometria real ser selecionada.
    """
    height = max(0.0, float(height))
    return {
        "stock_top": 0.0,
        "stock_bottom": -height,
        "model_top": 0.0,
        "model_bottom": -height,
    }


def setup_tolerances(setup: Any | None = None) -> tuple[float, float]:
    """Tolerâncias padrão do setup (acabamento, desbaste) em mm."""
    def _val(name: str, default: float) -> float:
        try:
            v = float(getattr(setup, name, default) if setup is not None else default)
            return v if math.isfinite(v) and v > 0.0 else default
        except Exception:
            return default
    return _val("DefaultTolerance", 0.01), _val("RoughingTolerance", 0.03)


def tolerance_for_kind(kind: str, setup: Any | None = None) -> float:
    finish, rough = setup_tolerances(setup)
    return rough if str(kind or "") in ROUGHING_KINDS else finish


def default_parameters(tool: dict[str, Any] | None = None,
                       stock_context: dict[str, float] | None = None) -> dict[str, Any]:
    """Parâmetros iniciais; usa os dados de corte e a altura do estoque."""
    params = copy.deepcopy(DEFAULT_PARAMETERS)
    try:  # preferência do usuário (Editar → Preferências → FCam)
        from . import preferences

        params["linking"]["collision_tool_model"] = preferences.get_bool("CollisionToolModel")
    except Exception:
        pass
    ctx = default_stock_context(stock_context.get("stock_top", 0.0) - stock_context.get("stock_bottom", -20.0)) if stock_context else default_stock_context()
    if stock_context:
        ctx.update({k: float(stock_context[k]) for k in ctx if k in stock_context})
    params["heights"]["clearance"] = {"from": "clearance_plane", "offset": round(ctx["stock_top"] + 10.0, 3), "override": False}
    params["heights"]["retract"] = {"from": "stock_top", "offset": 5.0, "override": False}
    params["heights"]["feed"] = {"from": "stock_top", "offset": 1.0, "override": False}
    params["heights"]["top"] = {"from": "model_top", "offset": 0.0, "override": False}
    params["heights"]["bottom"] = {"from": "model_bottom", "offset": 0.0, "override": False}
    if tool:
        rows = tool.get("cutting_data") or []
        if rows:
            row = rows[0]
            params["cutting"]["preset"] = str(
                row.get("name") or MATERIALS.get(str(row.get("material", "")), "Padrão")
            )
            params["cutting"]["rpm"] = int(row.get("rpm", params["cutting"]["rpm"]))
            params["cutting"]["feed_per_tooth"] = float(
                row.get("feed_per_tooth", params["cutting"]["feed_per_tooth"])
            )
            params["cutting"]["coolant"] = str(row.get("coolant", params["cutting"]["coolant"]))
            flutes = max(1, int(tool.get("flutes", 1)))
            base_feed = max(50.0, params["cutting"]["rpm"] * flutes * params["cutting"]["feed_per_tooth"])
            params["cutting"]["plunge_feed"] = float(row.get("plunge_feed", round(base_feed * 0.5, 1)))
            params["cutting"]["ramp_feed"] = float(row.get("ramp_feed", round(base_feed * 0.6, 1)))
            if float(row.get("stepover", 0.0)) > 0.0:
                params["passes"]["stepover"] = float(row["stepover"])
            if float(row.get("stepdown", 0.0)) > 0.0:
                params["passes"]["max_stepdown"] = float(row["stepdown"])
        diameter = float(tool.get("diameter", 0.0))
        if diameter > 0.0:
            params["linking"]["helix_diameter"] = round(max(1.0, diameter * 0.8), 2)
    return params


def merge_parameters(data: dict[str, Any] | None) -> dict[str, Any]:
    """Completa um dicionário parcial com os padrões, converte tipos e
    aceita o formato antigo (heights como números, cutting.stepdown etc.)."""
    params = copy.deepcopy(DEFAULT_PARAMETERS)
    legacy_cutting = data.get("cutting") if isinstance(data, dict) and isinstance(data.get("cutting"), dict) else {}
    legacy_passes = data.get("passes") if isinstance(data, dict) and isinstance(data.get("passes"), dict) else {}

    if isinstance(data, dict):
        for group, defaults in DEFAULT_PARAMETERS.items():
            incoming = data.get(group)
            if not isinstance(incoming, dict):
                continue
            if group == "heights":
                for key in _HEIGHT_KEYS:
                    raw = incoming.get(key)
                    if isinstance(raw, dict):
                        override = bool(raw.get("override", True))
                        if raw.get("from") in HEIGHT_REFERENCES[key]:
                            params["heights"][key]["from"] = raw["from"]
                        try:
                            value = float(raw.get("offset", 0.0))
                            if math.isfinite(value):
                                params["heights"][key]["offset"] = value
                        except (TypeError, ValueError):
                            pass
                        if raw.get("from") == "face":
                            face_ref = raw.get("face_ref")
                            if isinstance(face_ref, (list, tuple)) and len(face_ref) == 2:
                                params["heights"][key]["face_ref"] = [str(face_ref[0]), str(face_ref[1])]
                                try:
                                    fz = float(raw.get("face_z", 0.0))
                                    if math.isfinite(fz):
                                        params["heights"][key]["face_z"] = fz
                                except (TypeError, ValueError):
                                    params["heights"][key]["face_z"] = 0.0
                        params["heights"][key]["override"] = override
                    elif isinstance(raw, (int, float)):
                        # Formato antigo: número absoluto em Z (sempre sobrescreve).
                        ref = "clearance_plane" if key == "clearance" else params["heights"][key]["from"]
                        params["heights"][key] = {"from": ref, "offset": float(raw), "override": True}
            else:
                for key in defaults:
                    if key in incoming:
                        params[group][key] = incoming[key]

    # Compatibilidade com o esquema anterior (stepdown/stock_to_leave em cutting).
    if "stepdown" in legacy_cutting and "max_stepdown" not in legacy_passes:
        params["passes"]["max_stepdown"] = legacy_cutting["stepdown"]
    if "stepover" in legacy_cutting and "stepover" not in legacy_passes:
        params["passes"]["stepover"] = legacy_cutting["stepover"]
    if "stock_to_leave" in legacy_cutting:
        if "stock_to_leave_radial" not in legacy_passes:
            params["passes"]["stock_to_leave_radial"] = legacy_cutting["stock_to_leave"]
        if "stock_to_leave_axial" not in legacy_passes:
            params["passes"]["stock_to_leave_axial"] = legacy_cutting["stock_to_leave"]

    for group, key in _INT_FIELDS:
        try:
            params[group][key] = int(round(float(params[group][key])))
        except (TypeError, ValueError):
            params[group][key] = int(DEFAULT_PARAMETERS[group][key])
    for group, key in _FLOAT_FIELDS:
        try:
            value = float(params[group][key])
            params[group][key] = value if math.isfinite(value) else float(DEFAULT_PARAMETERS[group][key])
        except (TypeError, ValueError):
            params[group][key] = float(DEFAULT_PARAMETERS[group][key])
    params["cutting"]["preset"] = str(params["cutting"]["preset"] or "Padrão")
    params["cutting"]["coolant"] = str(params["cutting"]["coolant"] or "off")
    if params["cutting"].get("speed_mode") not in ("rpm", "surface_speed"):
        params["cutting"]["speed_mode"] = "rpm"
    if not isinstance(params["cutting"].get("material"), str):
        params["cutting"]["material"] = ""
    params["passes"]["multiple_depths"] = bool(params["passes"]["multiple_depths"])
    params["passes"]["drill_tip_through"] = bool(params["passes"].get("drill_tip_through", False))
    params["passes"]["bore_bottom_pass"] = bool(params["passes"].get("bore_bottom_pass", True))
    for which in ("entry", "exit"):
        raw_point = data.get("linking", {}).get(which) if isinstance(data, dict) and isinstance(data.get("linking"), dict) else None
        default_point = copy.deepcopy(DEFAULT_PARAMETERS["linking"][which])
        if isinstance(raw_point, dict):
            mode = str(raw_point.get("mode") or "auto")
            if mode in ("auto", "absolute", "point"):
                default_point["mode"] = mode
            for axis in ("x", "y", "z"):
                try:
                    value = float(raw_point.get(axis, 0.0))
                    if math.isfinite(value):
                        default_point[axis] = value
                except (TypeError, ValueError):
                    pass
            if which == "entry" and str(raw_point.get("descent", "")) == "ramp":
                default_point["descent"] = "ramp"  # ausente = mergulho reto
            if mode == "point" and isinstance(raw_point.get("ref"), (list, tuple)) and len(raw_point["ref"]) == 2:
                default_point["ref"] = [str(raw_point["ref"][0]), str(raw_point["ref"][1])]
                if raw_point.get("label"):
                    default_point["label"] = str(raw_point["label"])
        params["linking"][which] = default_point
    params["linking"]["every_pass"] = bool(params["linking"].get("every_pass", True))
    params["linking"]["lead_out_same_as_in"] = bool(params["linking"].get("lead_out_same_as_in", False))
    params["linking"]["lead_vertical"] = bool(params["linking"].get("lead_vertical", True))
    params["linking"]["keep_down"] = bool(params["linking"].get("keep_down", False))
    params["linking"]["collision_tool_model"] = bool(params["linking"].get("collision_tool_model", True))
    params["passes"]["spring_pass"] = bool(params["passes"].get("spring_pass", False))
    params["passes"]["tabs"] = bool(params["passes"].get("tabs", False))
    params["passes"]["lathe_groove_finish"] = bool(params["passes"].get("lathe_groove_finish", True))
    params["passes"]["rest_machining"] = bool(params["passes"].get("rest_machining", False))
    params["passes"]["flat_area_detection"] = bool(params["passes"].get("flat_area_detection", False))
    params["passes"]["pre_drill_entry"] = bool(params["passes"].get("pre_drill_entry", False))
    params["passes"]["wire_alternate_skim"] = bool(params["passes"].get("wire_alternate_skim", True))
    params["passes"]["wire_bridge"] = bool(params["passes"].get("wire_bridge", False))
    # Tabela por passada do fio (lista JSON): valida forma básica aqui.
    wp = params["passes"].get("wire_passes")
    if isinstance(wp, list):
        clean_wp = []
        for row in wp:
            if not isinstance(row, dict):
                continue
            try:
                clean_wp.append({
                    "offset": max(0.0, float(row.get("offset", 0.0) or 0.0)),
                    "d_number": max(0, int(row.get("d_number", 0) or 0)),
                    "condition": str(row.get("condition", "C1") or "C1"),
                    "feed": max(0.01, float(row.get("feed", 6.0) or 6.0)),
                    "skim": bool(row.get("skim", False)),
                    "direction": str(row.get("direction", "climb") or "climb"),
                })
            except (TypeError, ValueError):
                continue
        params["passes"]["wire_passes"] = clean_wp
    else:
        params["passes"]["wire_passes"] = []
    for key, options in (("wire_compensation", WIRE_COMPENSATIONS),
                         ("wire_taper_mode", WIRE_TAPER_MODES),
                         ("wire_taper_reference", WIRE_TAPER_REFS),
                         ("wire_corner_treatment", WIRE_CORNER_TREATMENTS),
                         ("wire_entry_type", WIRE_ENTRY_TYPES),
                         ("wire_bridge_stop", WIRE_BRIDGE_STOPS)):
        if params["passes"].get(key) not in options:
            params["passes"][key] = DEFAULT_PARAMETERS["passes"][key]
    if not str(params["passes"].get("wire_condition", "") or "").strip():
        params["passes"]["wire_condition"] = "C1"
    params["passes"]["tab_positions"] = str(params["passes"].get("tab_positions", "") or "")
    for group, key in (("geometry", "side"), ("geometry", "direction"), ("geometry", "compensation"),
                       ("geometry", "boundary_mode"), ("geometry", "tool_position"),
                       ("linking", "lead_in_type"), ("linking", "lead_out_type"), ("linking", "ramp_type")):
        params[group][key] = str(params[group][key] or "none")
    if params["geometry"].get("boundary_side") not in BOUNDARY_SIDES:
        params["geometry"]["boundary_side"] = "inside"
    # Quando "saída igual à entrada" está marcada, o tipo de saída espelha o da entrada.
    if params["linking"]["lead_out_same_as_in"] and params["linking"]["lead_in_type"] in LEAD_TYPES:
        params["linking"]["lead_out_type"] = params["linking"]["lead_in_type"]
    if params["linking"].get("retract_policy") not in RETRACT_POLICIES:
        params["linking"]["retract_policy"] = "full"
    for key, options in (("pass_direction", PASS_DIRECTIONS), ("pass_mode", PASS_MODES),
                         ("depth_order", DEPTH_ORDERS), ("tab_mode", TAB_MODES),
                         ("tab_shape", TAB_SHAPES), ("pocket_pattern", POCKET_PATTERNS),
                         ("pocket_start", POCKET_STARTS),
                         ("rough_pattern", ROUGH_3D_PATTERNS),
                         ("face_pattern", FACE_PATTERNS), ("face_start", FACE_STARTS),
                         ("drill_cycle", DRILL_CYCLES), ("bore_shift_dir", BORE_SHIFT_DIRS), ("drill_order", DRILL_ORDERS),
                         ("drill_template", DRILL_TEMPLATES), ("circle_mode", CIRCLE_MODES),
                         ("circle_descent", CIRCLE_DESCENTS),
                         ("bore_pitch_mode", BORE_PITCH_MODES), ("bore_direction", BORE_DIRECTIONS),
                         ("drill_return_plane", DRILL_RETURN_PLANES), ("thread_mode", THREAD_MODES)):
        if params["passes"].get(key) not in options:
            params["passes"][key] = DEFAULT_PARAMETERS["passes"][key]
    return params


def heights_from_setup(setup: Any | None = None) -> dict[str, dict[str, Any]]:
    """Alturas padrão definidas no Setup (referência + deslocamento, sem override).

    Se o setup não tem a propriedade ou ela está inválida, usa os padrões do
    sistema. Nunca inclui a chave "override": isto é o default do setup.
    """
    result = {
        key: {"from": DEFAULT_PARAMETERS["heights"][key]["from"],
              "offset": float(DEFAULT_PARAMETERS["heights"][key]["offset"])}
        for key in _HEIGHT_KEYS
    }
    raw = getattr(setup, "DefaultHeightsJson", None) if setup is not None else None
    if not raw:
        return result
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return result
    if not isinstance(data, dict):
        return result
    for key in _HEIGHT_KEYS:
        entry = data.get(key)
        if not isinstance(entry, dict):
            continue
        if entry.get("from") in HEIGHT_REFERENCES[key]:
            result[key]["from"] = str(entry["from"])
        try:
            value = float(entry.get("offset", result[key]["offset"]))
            if math.isfinite(value):
                result[key]["offset"] = value
        except (TypeError, ValueError):
            pass
        if entry.get("from") == "face":
            face_ref = entry.get("face_ref")
            if isinstance(face_ref, (list, tuple)) and len(face_ref) == 2:
                result[key]["face_ref"] = [str(face_ref[0]), str(face_ref[1])]
                try:
                    fz = float(entry.get("face_z", 0.0))
                    if math.isfinite(fz):
                        result[key]["face_z"] = fz
                except (TypeError, ValueError):
                    result[key]["face_z"] = 0.0
        elif "face_ref" in result[key]:
            result[key].pop("face_ref", None)
            result[key].pop("face_z", None)
    return result


def heights_to_setup_json(heights: dict[str, Any]) -> str:
    """Serializa alturas (com ou sem override) para FcamSetup.DefaultHeightsJson."""
    clean = {}
    for key in _HEIGHT_KEYS:
        entry = heights.get(key) if isinstance(heights, dict) else None
        if isinstance(entry, dict) and entry.get("from") in HEIGHT_REFERENCES[key]:
            try:
                offset = float(entry.get("offset", 0.0))
            except (TypeError, ValueError):
                offset = float(DEFAULT_PARAMETERS["heights"][key]["offset"])
            clean[key] = {"from": entry["from"], "offset": offset if math.isfinite(offset) else 0.0}
            if entry["from"] == "face":
                face_ref = entry.get("face_ref")
                if isinstance(face_ref, (list, tuple)) and len(face_ref) == 2:
                    clean[key]["face_ref"] = [str(face_ref[0]), str(face_ref[1])]
                    try:
                        clean[key]["face_z"] = float(entry.get("face_z", 0.0))
                    except (TypeError, ValueError):
                        clean[key]["face_z"] = 0.0
        else:
            clean[key] = {"from": DEFAULT_PARAMETERS["heights"][key]["from"],
                          "offset": float(DEFAULT_PARAMETERS["heights"][key]["offset"])}
    return json.dumps(clean, ensure_ascii=False, sort_keys=True)


def effective_heights(params: dict[str, Any], setup: Any | None = None) -> dict[str, dict[str, Any]]:
    """Alturas efetivas: override da operação ou padrão do setup."""
    defaults = heights_from_setup(setup)
    own = params.get("heights", {}) if isinstance(params, dict) else {}
    out: dict[str, dict[str, Any]] = {}
    for key in _HEIGHT_KEYS:
        spec = own.get(key) if isinstance(own, dict) else None
        if isinstance(spec, dict) and spec.get("from") in HEIGHT_REFERENCES[key] and bool(spec.get("override", True)):
            entry = {"from": str(spec["from"]), "offset": float(spec.get("offset", 0.0))}
            if entry["from"] == "face":
                entry["face_ref"] = spec.get("face_ref")
                entry["face_z"] = float(spec.get("face_z", 0.0) or 0.0)
            out[key] = entry
        else:
            out[key] = defaults[key]
    return out


def resolve_height(spec: dict[str, Any], ctx: dict[str, float]) -> float:
    ref = str(spec.get("from", "model_top"))
    offset = float(spec.get("offset", 0.0))
    if ref == "face":
        # face_z é gravado em coordenadas globais do modelo; converte para o WCS.
        base = float(spec.get("face_z", 0.0) or 0.0) - float(ctx.get("origin_z", 0.0))
    else:
        base = {
            "clearance_plane": 0.0,
            "stock_top": float(ctx.get("stock_top", 0.0)),
            "stock_bottom": float(ctx.get("stock_bottom", -20.0)),
            "model_top": float(ctx.get("model_top", 0.0)),
            "model_bottom": float(ctx.get("model_bottom", -20.0)),
        }.get(ref, 0.0)
    return base + offset


def resolved_heights(params: dict[str, Any], ctx: dict[str, float],
                     setup: Any | None = None) -> dict[str, float]:
    heights = effective_heights(params, setup)
    return {key: resolve_height(heights[key], ctx) for key in _HEIGHT_KEYS}


class IssueList(list):
    """Lista de mensagens (str) com o campo de origem de cada uma em ``fields``."""

    def __init__(self, *args):
        super().__init__(*args)
        self.fields: list[str] = [""] * len(self)

    def add(self, field: str, message: str) -> None:
        super().append(message)
        self.fields.append(str(field or ""))

    # Mensagens acrescentadas sem campo mantêm ``fields`` alinhado à lista.
    def append(self, message: Any) -> None:
        self.add("", message)

    def insert(self, index: int, message: Any) -> None:
        super().insert(index, message)
        self.fields.insert(index, "")

    def extend(self, messages: Any) -> None:
        fields = list(getattr(messages, "fields", []) or [])
        for i, m in enumerate(list(messages)):
            self.add(fields[i] if i < len(fields) else "", m)

    def by_field(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {}
        for field, msg in zip(self.fields, self):
            out.setdefault(field, []).append(msg)
        return out


def validate_parameters(params: dict[str, Any], tool: dict[str, Any] | None = None,
                        stock_context: dict[str, float] | None = None,
                        *, require_tool: bool = True, setup: Any | None = None) -> list[str]:
    """Valida os parâmetros; devolve a lista de erros (vazia = válido).

    A lista é uma ``IssueList``: continua sendo uma lista de textos, mas
    ``errors.fields[i]`` diz qual campo ("grupo.chave") causou o erro i.
    """
    errors = IssueList()
    ctx = default_stock_context()
    if stock_context:
        ctx.update({k: float(v) for k, v in stock_context.items() if k in ctx or k in ("origin_x", "origin_y", "origin_z")})
    geometry = params.get("geometry", {})
    cutting = params.get("cutting", {})
    heights = params.get("heights", {})
    passes = params.get("passes", {})
    linking = params.get("linking", {})

    if require_tool and not tool:
        errors.add("tool", "Selecione uma ferramenta para a operação.")
    if geometry.get("side") not in SIDES:
        errors.add("geometry.side", "Lado do contorno inválido.")
    if geometry.get("direction") not in DIRECTIONS:
        errors.add("geometry.direction", "Sentido de corte inválido.")
    if geometry.get("compensation") not in COMPENSATION_TYPES:
        errors.add("geometry.compensation", "Tipo de compensação inválido.")
    if geometry.get("boundary_mode", "stock") not in BOUNDARY_MODES:
        errors.add("geometry.boundary_mode", "Fronteira inválida.")
    if geometry.get("tool_position", "inside") not in TOOL_POSITIONS:
        errors.add("geometry.tool_position", "Posição da ferramenta na fronteira inválida.")
    if geometry.get("boundary_side", "inside") not in BOUNDARY_SIDES:
        errors.add("geometry.boundary_side", "Lado da boundary inválido (dentro ou fora da área).")
    try:
        if not math.isfinite(float(geometry.get("boundary_offset", 0.0))):
            raise ValueError
    except (TypeError, ValueError):
        errors.add("geometry.boundary_offset", "O offset adicional da fronteira precisa ser um número válido.")

    if int(cutting.get("rpm", 0)) < 0:
        errors.add("cutting.rpm", "A rotação não pode ser negativa.")
    if float(cutting.get("feed_per_tooth", 0.0)) < 0.0:
        errors.add("cutting.feed_per_tooth", "O avanço por dente não pode ser negativo.")
    if float(cutting.get("plunge_feed", 0.0)) < 0.0:
        errors.add("cutting.plunge_feed", "O avanço de mergulho não pode ser negativo.")
    if float(cutting.get("ramp_feed", 0.0)) < 0.0:
        errors.add("cutting.ramp_feed", "O avanço de rampa não pode ser negativo.")
    for key, label in (("lead_in_feed", "entrada"), ("lead_out_feed", "saída"),
                       ("retract_feed", "retração"), ("transition_feed", "transição")):
        if float(cutting.get(key, 0.0) or 0.0) < 0.0:
            errors.add(f"cutting.{key}", f"O avanço de {label} não pode ser negativo.")
    if cutting.get("coolant") not in COOLANTS:
        errors.add("cutting.coolant", "Refrigeração inválida.")
    if cutting.get("speed_mode", "rpm") not in ("rpm", "surface_speed"):
        errors.add("cutting.speed_mode", "Modo de velocidade inválido.")
    if float(cutting.get("surface_speed", 0.0) or 0.0) < 0.0:
        errors.add("cutting.surface_speed", "A velocidade de corte não pode ser negativa.")

    if passes.get("multiple_depths") and float(passes.get("max_stepdown", 0.0)) <= 0.0:
        errors.add("passes.max_stepdown", "A profundidade máxima por passe precisa ser maior que zero.")
    if float(passes.get("max_stepdown", 0.0)) < 0.0:
        errors.add("passes.max_stepdown", "A profundidade máxima por passe não pode ser negativa.")
    if not (0.0 <= float(passes.get("steep_angle", 45.0) or 45.0) <= 89.0):
        errors.add("passes.steep_angle", "O ângulo do Aço e raso precisa estar entre 0° e 89°.")
    if float(passes.get("stepover", 0.0)) < 0.0:
        errors.add("passes.stepover", "O passo lateral não pode ser negativo.")
    if float(passes.get("stock_to_leave_radial", 0.0)) < 0.0:
        errors.add("passes.stock_to_leave_radial", "O sobremetal radial não pode ser negativo.")
    if float(passes.get("stock_to_leave_axial", 0.0)) < 0.0:
        errors.add("passes.stock_to_leave_axial", "O sobremetal axial não pode ser negativo.")
    if int(passes.get("finish_passes", 0)) < 0:
        errors.add("passes.finish_passes", "O número de passes de acabamento não pode ser negativo.")
    if int(passes.get("finish_passes", 0)) > 20:
        errors.add("passes.finish_passes", "Use no máximo 20 passes de acabamento.")
    if float(passes.get("finish_stepover", 0.0)) < 0.0:
        errors.add("passes.finish_stepover", "O passo de acabamento não pode ser negativo.")
    if int(passes.get("bottom_finish_passes", 0)) < 0:
        errors.add("passes.bottom_finish_passes", "O número de passes de acabamento no fundo não pode ser negativo.")
    if int(passes.get("bottom_finish_passes", 0)) > 20:
        errors.add("passes.bottom_finish_passes", "Use no máximo 20 passes de acabamento no fundo.")
    if int(passes.get("radial_rough_passes", 1)) < 1:
        errors.add("passes.radial_rough_passes", "A quantidade de passes radiais de desbaste precisa ser pelo menos 1.")
    if float(passes.get("radial_rough_stepover", 0.0)) < 0.0:
        errors.add("passes.radial_rough_stepover", "O passo radial de desbaste não pode ser negativo.")
    if passes.get("depth_order", "by_region") not in DEPTH_ORDERS:
        errors.add("passes.depth_order", "Ordem de profundidade inválida.")
    if float(passes.get("tolerance", 0.01)) < 0.0:
        errors.add("passes.tolerance", "A tolerância não pode ser negativa.")
    if int(passes.get("smoothing", 0)) < 0:
        errors.add("passes.smoothing", "A suavização não pode ser negativa.")
    if passes.get("tab_mode", "count") not in TAB_MODES:
        errors.add("passes.tab_mode", "Modo de posição das abas inválido.")
    if passes.get("tab_shape", "rect") not in TAB_SHAPES:
        errors.add("passes.tab_shape", "Forma das abas inválida.")
    if int(passes.get("tab_count", 4)) < 0:
        errors.add("passes.tab_count", "A quantidade de abas não pode ser negativa.")
    if float(passes.get("bore_diameter", 0.0)) < 0.0:
        errors.add("passes.bore_diameter", "O diâmetro do Bore não pode ser negativo.")
    if float(passes.get("bore_pitch", 1.0)) <= 0.0:
        errors.add("passes.bore_pitch", "O passo helicoidal do Bore precisa ser maior que zero.")
    if passes.get("bore_pitch_mode", "pitch") == "angle" and not (
            0.0 < float(passes.get("bore_ramp_angle", 3.0)) < 89.0):
        errors.add("passes.bore_ramp_angle", "O ângulo da rampa do Bore precisa estar entre 0 e 89°.")
    if float(passes.get("bore_depth", 0.0)) < 0.0:
        errors.add("passes.bore_depth", "A profundidade do Bore não pode ser negativa.")
    if passes.get("circle_mode", "hole") not in CIRCLE_MODES:
        errors.add("passes.circle_mode", "Modo do Circular inválido.")
    if passes.get("circle_descent", "levels") not in CIRCLE_DESCENTS:
        errors.add("passes.circle_descent", "Descida do Circular inválida.")
    if float(passes.get("circle_diameter", 0.0)) < 0.0:
        errors.add("passes.circle_diameter", "O diâmetro do Circular não pode ser negativo.")
    if passes.get("thread_mode", "internal") not in THREAD_MODES:
        errors.add("passes.thread_mode", "Modo da rosca inválido.")
    if float(passes.get("thread_diameter", 0.0)) < 0.0:
        errors.add("passes.thread_diameter", "O diâmetro da rosca não pode ser negativo.")
    if float(passes.get("thread_pitch", 1.5)) <= 0.0:
        errors.add("passes.thread_pitch", "O passo da rosca precisa ser maior que zero.")
    if int(passes.get("thread_starts", 1)) < 1:
        errors.add("passes.thread_starts", "A rosca precisa de pelo menos uma entrada.")
    if float(passes.get("engrave_depth", 0.2)) <= 0.0:
        errors.add("passes.engrave_depth", "A profundidade de gravação precisa ser maior que zero.")
    if int(passes.get("engrave_passes", 1)) < 1:
        errors.add("passes.engrave_passes", "A gravação precisa de pelo menos um passe.")
    if float(passes.get("engrave_width", 0.0)) < 0.0:
        errors.add("passes.engrave_width", "A largura de gravação não pode ser negativa.")
    if not (1.0 <= float(passes.get("adaptive_load", 40.0)) <= 90.0):
        errors.add("passes.adaptive_load", "A carga radial do Adaptive precisa estar entre 1% e 90%.")
    if float(passes.get("stock_3d", 0.0)) < 0.0:
        errors.add("passes.stock_3d", "O sobremetal 3D não pode ser negativo.")
    wmin = float(passes.get("waterline_min_slope", 0.0))
    wmax = float(passes.get("waterline_max_slope", 90.0))
    if wmin < 0.0 or wmax > 90.0 or wmin > wmax:
        errors.add("passes.waterline_min_slope", "A faixa de inclinação do waterline precisa estar entre 0° e 90° (mín <= máx).")
    if not (1.0 <= float(passes.get("rough_stepover", 50.0)) <= 90.0):
        errors.add("passes.rough_stepover", "O passo do desbaste 3D precisa estar entre 1% e 90% do diâmetro.")
    if float(passes.get("lathe_hole_depth", 0.0)) < 0.0:
        errors.add("passes.lathe_hole_depth", "A profundidade do furo no torno não pode ser negativa.")
    if float(passes.get("lathe_profile_start_ext", 0.0)) < 0.0 or float(passes.get("lathe_profile_end_ext", 0.0)) < 0.0:
        errors.add("passes.lathe_profile_start_ext", "As extensões do perfil do torno não podem ser negativas.")
    if float(passes.get("lathe_groove_depth", 1.0)) <= 0.0:
        errors.add("passes.lathe_groove_depth", "A profundidade do canal do torno precisa ser maior que zero.")
    if float(passes.get("lathe_groove_width", 0.0)) < 0.0:
        errors.add("passes.lathe_groove_width", "A largura do canal do torno não pode ser negativa.")
    if not (0.0 <= float(passes.get("lathe_groove_overlap", 0.25)) < 1.0):
        errors.add("passes.lathe_groove_overlap", "A sobreposição do canal precisa estar entre 0% e 100%.")
    if float(passes.get("lathe_groove_peck_depth", 0.0)) < 0.0:
        errors.add("passes.lathe_groove_peck_depth", "A profundidade de quebra-cavaco do canal não pode ser negativa.")
    if not (0.05 <= float(passes.get("lathe_partoff_feed_reduction", 0.5)) <= 1.0):
        errors.add("passes.lathe_partoff_feed_reduction", "A redução de avanço do corte precisa estar entre 5% e 100%.")
    if float(passes.get("scallop_height", 0.05)) <= 0.0:
        errors.add("passes.scallop_height", "A altura de crista (scallop) precisa ser maior que zero.")
    if not (0.0 <= float(passes.get("pencil_min_angle", 30.0)) <= 180.0):
        errors.add("passes.pencil_min_angle", "O ângulo mínimo do Pencil precisa estar entre 0° e 180°.")
    if float(passes.get("pencil_depth", 0.0)) < 0.0:
        errors.add("passes.pencil_depth", "A profundidade do Pencil não pode ser negativa.")
    if float(passes.get("rest_previous_diameter", 0.0)) < 0.0:
        errors.add("passes.rest_previous_diameter", "O diâmetro da ferramenta anterior (sobra) não pode ser negativo.")
    if float(passes.get("rest_threshold", 0.05)) < 0.0:
        errors.add("passes.rest_threshold", "O limiar da sobra 3D não pode ser negativo.")
    if float(passes.get("lathe_thread_length", 20.0)) <= 0.0:
        errors.add("passes.lathe_thread_length", "O comprimento da rosca do torno precisa ser maior que zero.")
    for key, label in (("lathe_thread_finish_passes", "passes de acabamento da rosca"),
                       ("lathe_thread_chamfer", "chanfro da rosca"),
                       ("lathe_thread_spring_passes", "passadas vazias da rosca")):
        if int(passes.get(key, 0)) < 0 or int(passes.get(key, 0)) > 99:
            errors.add(f"passes.{key}", f"O campo {label} precisa estar entre 0 e 99.")
    if float(passes.get("tab_width", 4.0)) < 0.0:
        errors.add("passes.tab_width", "A largura das abas não pode ser negativa.")
    if float(passes.get("tab_height", 2.0)) < 0.0:
        errors.add("passes.tab_height", "A altura das abas não pode ser negativa.")
    if not (-360.0 <= float(passes.get("tab_angle", 0.0)) <= 360.0):
        errors.add("passes.tab_angle", "O ângulo inicial das abas precisa estar entre -360° e 360°.")
    if not (0.0 <= float(passes.get("taper_angle", 0.0)) < 90.0):
        errors.add("passes.taper_angle", "O ângulo de inclinação (taper) precisa estar entre 0° e 90°.")
    if float(passes.get("open_extension_start", 0.0)) < 0.0:
        errors.add("passes.open_extension_start", "A extensão inicial do contorno aberto não pode ser negativa.")
    if float(passes.get("open_extension_end", 0.0)) < 0.0:
        errors.add("passes.open_extension_end", "A extensão final do contorno aberto não pode ser negativa.")
    if float(passes.get("rest_tool_diameter", 0.0)) < 0.0:
        errors.add("passes.rest_tool_diameter", "O diâmetro da ferramenta anterior (usinagem de sobra) não pode ser negativo.")
    if float(passes.get("finish_depth", 0.0) or 0.0) < 0.0:
        errors.add("passes.finish_depth", "A profundidade de acabamento (Z) não pode ser negativa.")
    if int(passes.get("finish_depth_passes", 0) or 0) < 0:
        errors.add("passes.finish_depth_passes", "Os passes de acabamento (Z) não podem ser negativos.")
    if float(passes.get("pocket_corner_radius", 0.0) or 0.0) < 0.0:
        errors.add("passes.pocket_corner_radius", "O raio de canto arredondado da cavidade não pode ser negativo.")
    if float(passes.get("adaptive_min_radius", 0.0) or 0.0) < 0.0:
        errors.add("passes.adaptive_min_radius", "O raio mínimo de corte do Adaptive não pode ser negativo.")
    if float(passes.get("drill_breakthrough", 0.0) or 0.0) < 0.0:
        errors.add("passes.drill_breakthrough", "A profundidade de rompimento da furação não pode ser negativa.")
    if float(passes.get("pre_drill_depth", 0.0)) < 0.0:
        errors.add("passes.pre_drill_depth", "A profundidade da pré-furação não pode ser negativa.")
    if float(passes.get("stepover_min", 0.0)) < 0.0:
        errors.add("passes.stepover_min", "O passo lateral mínimo não pode ser negativo.")
    if float(passes.get("stepover_max", 0.0)) < 0.0:
        errors.add("passes.stepover_max", "O passo lateral máximo não pode ser negativo.")
    if (float(passes.get("stepover_max", 0.0)) > 0.0
            and float(passes.get("stepover_min", 0.0)) > float(passes.get("stepover_max", 0.0)) + 1e-9):
        errors.add("passes.stepover_min", "O passo lateral mínimo não pode ser maior que o máximo.")
    if passes.get("pocket_pattern", "offset") not in POCKET_PATTERNS:
        errors.add("passes.pocket_pattern", "Padrão de cavidade inválido.")
    if not (-360.0 <= float(passes.get("pass_angle", 0.0)) <= 360.0):
        errors.add("passes.pass_angle", "O ângulo do passe de Facear precisa estar entre -360° e 360°.")
    if float(passes.get("stock_extension", 2.0)) < 0.0:
        errors.add("passes.stock_extension", "A extensão além do bruto não pode ser negativa.")
    if float(passes.get("blank_distance", 0.0)) < 0.0:
        errors.add("passes.blank_distance", "A distância do bruto (Blank Distance) não pode ser negativa.")
    if float(passes.get("wall_stock", 0.0)) < 0.0:
        errors.add("passes.wall_stock", "O sobremetal de parede (Wall Stock) não pode ser negativo.")
    if not (-1000.0 <= float(passes.get("floor_stock", 0.0)) <= 1000.0):
        errors.add("passes.floor_stock", "O sobremetal de fundo (Floor Stock) precisa estar entre -1000 e 1000 mm.")
    if passes.get("pass_direction") not in PASS_DIRECTIONS:
        errors.add("passes.pass_direction", "Direção do passe inválida.")
    if passes.get("pass_mode") not in PASS_MODES:
        errors.add("passes.pass_mode", "Modo do passe inválido.")
    if passes.get("drill_cycle") not in DRILL_CYCLES:
        errors.add("passes.drill_cycle", "Ciclo de furação inválido.")
    if passes.get("drill_return_plane", "G99") not in DRILL_RETURN_PLANES:
        errors.add("passes.drill_return_plane", "Plano de retorno da furação inválido (use G98 ou G99).")
    if float(passes.get("peck_depth", 0.0)) <= 0.0:
        errors.add("passes.peck_depth", "A profundidade do pica-pau/quebra-cavaco precisa ser maior que zero.")
    if float(passes.get("chip_break_retract", 0.0)) < 0.0:
        errors.add("passes.chip_break_retract", "A retração do quebra-cavaco não pode ser negativa.")
    if float(passes.get("dwell_time", 0.0)) < 0.0:
        errors.add("passes.dwell_time", "O tempo de temporização no fundo não pode ser negativo.")
    if float(passes.get("ream_allowance", 0.0)) < 0.0:
        errors.add("passes.ream_allowance", "A sobremetal de alargamento não pode ser negativa.")
    if float(passes.get("counterbore_diameter", 0.0)) < 0.0:
        errors.add("passes.counterbore_diameter", "O diâmetro do escareamento não pode ser negativo.")
    if float(passes.get("counterbore_depth", 0.0)) < 0.0:
        errors.add("passes.counterbore_depth", "A profundidade do escareamento não pode ser negativa.")
    if int(passes.get("tab_count", 4)) < 0:
        errors.add("passes.tab_count", "A quantidade de abas não pode ser negativa.")

    base_heights = heights_from_setup(setup)
    for key in _HEIGHT_KEYS:
        spec = heights.get(key, {}) if isinstance(heights, dict) else {}
        if isinstance(spec, dict) and bool(spec.get("override", True)):
            if spec.get("from") not in HEIGHT_REFERENCES[key]:
                errors.add(f"heights.{key}", f"{HEIGHT_LABELS[key]}: referência inválida.")
            elif spec.get("from") == "face" and not (
                isinstance(spec.get("face_ref"), (list, tuple)) and len(spec.get("face_ref")) == 2
            ):
                errors.add(f"heights.{key}", f"{HEIGHT_LABELS[key]}: escolha uma face no modelo para esta altura.")
        else:
            base = base_heights[key]
            if base.get("from") not in HEIGHT_REFERENCES[key]:
                errors.add(f"heights.{key}", f"{HEIGHT_LABELS[key]}: referência inválida no padrão do setup.")
            elif base.get("from") == "face" and not (
                isinstance(base.get("face_ref"), (list, tuple)) and len(base.get("face_ref")) == 2
            ):
                errors.add(f"heights.{key}", f"{HEIGHT_LABELS[key]}: o padrão do setup usa face, mas nenhuma face está escolhida.")
    resolved = resolved_heights(params, ctx, setup)
    if resolved["clearance"] < resolved["retract"] - 1e-9:
        errors.add("heights.clearance", "A altura de clearance precisa ficar acima ou igual à altura de retração.")
    if resolved["retract"] < resolved["feed"] - 1e-9:
        errors.add("heights.retract", "A altura de retração precisa ficar acima ou igual à altura de entrada.")
    if resolved["feed"] < resolved["top"] - 1e-9:
        errors.add("heights.feed", "A altura de entrada precisa ficar acima ou igual à altura do topo.")
    if resolved["top"] <= resolved["bottom"] + 1e-9:
        errors.add("heights.bottom", "A altura do topo precisa ser maior que a altura do fundo.")

    if linking.get("lead_in_type") not in LEAD_TYPES:
        errors.add("linking.lead_in_type", "Tipo de entrada (lead-in) inválido.")
    if linking.get("lead_out_type") not in LEAD_TYPES:
        errors.add("linking.lead_out_type", "Tipo de saída (lead-out) inválido.")
    if float(linking.get("lead_in_size", 0.0)) < 0.0:
        errors.add("linking.lead_in_size", "O tamanho da entrada não pode ser negativo.")
    if float(linking.get("lead_out_size", 0.0)) < 0.0:
        errors.add("linking.lead_out_size", "O tamanho da saída não pode ser negativo.")
    if float(linking.get("overlap", 0.0)) < 0.0:
        errors.add("linking.overlap", "A sobreposição não pode ser negativa.")
    if linking.get("ramp_type") not in RAMP_TYPES:
        errors.add("linking.ramp_type", "Tipo de rampa inválido.")
    if linking.get("ramp_type") != "none":
        angle = float(linking.get("ramp_angle", 0.0))
        if not (0.0 < angle <= 45.0):
            errors.add("linking.ramp_angle", "O ângulo da rampa precisa estar entre 0° e 45°.")
        if float(linking.get("ramp_length", 0.0)) < 0.0:
            errors.add("linking.ramp_length", "O comprimento da rampa não pode ser negativo.")
    if linking.get("ramp_type") == "helix" and float(linking.get("helix_diameter", 0.0)) <= 0.0:
        errors.add("linking.helix_diameter", "O diâmetro da hélice precisa ser maior que zero.")
    for key, label in (("lead_in_sweep_angle", "entrada"), ("lead_out_sweep_angle", "saída")):
        angle = float(linking.get(key, 90.0))
        if not (1.0 <= angle <= 270.0):
            errors.add(f"linking.{key}", f"O ângulo de varredura do lead de {label} precisa estar entre 1° e 270°.")
    if float(linking.get("keep_down_distance", 0.0)) < 0.0:
        errors.add("linking.keep_down_distance", "A distância máxima para permanecer abaixo não pode ser negativa.")
    if float(linking.get("keep_down_lift", 0.0)) < 0.0:
        errors.add("linking.keep_down_lift", "A altura de levantamento (keep tool down) não pode ser negativa.")
    if linking.get("retract_policy", "full") not in RETRACT_POLICIES:
        errors.add("linking.retract_policy", "Política de retração inválida.")
    if float(linking.get("safe_distance", 2.0)) < 0.0:
        errors.add("linking.safe_distance", "A distância de segurança não pode ser negativa.")
    for which, label in (("entry", "entrada"), ("exit", "saída")):
        point = linking.get(which) or {}
        if point.get("mode") not in ("auto", "absolute", "point"):
            errors.add(f"linking.{which}", f"Modo do ponto de {label} inválido.")
        elif point.get("mode") in ("absolute", "point"):
            for axis in ("x", "y", "z"):
                try:
                    if not math.isfinite(float(point.get(axis, 0.0))):
                        raise ValueError
                except (TypeError, ValueError):
                    errors.add(f"linking.{which}", f"Coordenada {axis.upper()} do ponto de {label} inválida.")
            if point.get("mode") == "point":
                ref = point.get("ref")
                if not (isinstance(ref, (list, tuple)) and len(ref) == 2):
                    errors.add(f"linking.{which}", 
                        f"Ponto de {label}: escolha um ponto no modelo com “Escolher no modelo…” "
                        "ou use coordenada absoluta."
                    )
    # Fio (erosão)
    if float(passes.get("wire_diameter", 0.25)) <= 0.0:
        errors.add("passes.wire_diameter", "O diâmetro do fio precisa ser maior que zero.")
    if float(passes.get("wire_gap", 0.03)) < 0.0:
        errors.add("passes.wire_gap", "A folga de faísca (gap) do fio não pode ser negativa.")
    if float(passes.get("wire_stock", 0.1)) < 0.0:
        errors.add("passes.wire_stock", "O sobremetal do fio não pode ser negativo.")
    if int(passes.get("wire_skim_passes", 2)) < 0 or int(passes.get("wire_skim_passes", 2)) > 20:
        errors.add("passes.wire_skim_passes", "As passadas de acabamento do fio precisam estar entre 0 e 20.")
    if float(passes.get("wire_skim_offset", 0.02)) < 0.0:
        errors.add("passes.wire_skim_offset", "O offset das passadas de acabamento do fio não pode ser negativo.")
    if int(passes.get("wire_offset_number", 1)) < 0 or int(passes.get("wire_offset_number", 1)) > 999:
        errors.add("passes.wire_offset_number", "O número D do fio precisa estar entre 0 e 999.")
    if float(passes.get("wire_feed", 6.0)) <= 0.0:
        errors.add("passes.wire_feed", "O avanço do fio precisa ser maior que zero.")
    if not str(passes.get("wire_condition", "C1") or "").strip():
        errors.add("passes.wire_condition", "Informe a condição de corte do fio.")
    if passes.get("wire_compensation", "control") not in WIRE_COMPENSATIONS:
        errors.add("passes.wire_compensation", "Modo de compensação do fio inválido.")
    if passes.get("wire_taper_mode", "inward") not in WIRE_TAPER_MODES:
        errors.add("passes.wire_taper_mode", "Modo do cônico do fio inválido.")
    if passes.get("wire_taper_reference", "upper") not in WIRE_TAPER_REFS:
        errors.add("passes.wire_taper_reference", "Plano de referência do cônico do fio inválido.")
    if passes.get("wire_corner_treatment", "sharp") not in WIRE_CORNER_TREATMENTS:
        errors.add("passes.wire_corner_treatment", "Tratamento de canto do fio inválido.")
    if passes.get("wire_entry_type", "line") not in WIRE_ENTRY_TYPES:
        errors.add("passes.wire_entry_type", "Tipo de entrada do fio inválido.")
    if passes.get("wire_bridge_stop", "M00") not in WIRE_BRIDGE_STOPS:
        errors.add("passes.wire_bridge_stop", "Parada programada da ponte do fio inválida.")
    if not (0.0 <= float(passes.get("wire_taper_angle", 0.0)) < 89.0):
        errors.add("passes.wire_taper_angle", "O ângulo do cônico do fio precisa estar entre 0° e 89°.")
    if not (0.0 < float(passes.get("wire_max_angle", 30.0)) <= 90.0):
        errors.add("passes.wire_max_angle", "O ângulo máximo da máquina de fio precisa estar entre 0° e 90°.")
    if float(passes.get("wire_nocore_stepover", 2.0)) <= 0.0:
        errors.add("passes.wire_nocore_stepover", "O passo dos offsets sem retalho precisa ser maior que zero.")
    if int(passes.get("wire_nocore_max_passes", 60)) < 1:
        errors.add("passes.wire_nocore_max_passes", "O número máximo de offsets sem retalho precisa ser pelo menos 1.")
    if float(passes.get("wire_entry_radius", 2.0)) < 0.0:
        errors.add("passes.wire_entry_radius", "O raio da entrada em arco do fio não pode ser negativo.")
    if float(passes.get("wire_bridge_length", 3.0)) < 0.0:
        errors.add("passes.wire_bridge_length", "O comprimento da ponte do fio não pode ser negativo.")
    for ri, row in enumerate(passes.get("wire_passes", []) or []):
        if not isinstance(row, dict):
            errors.add("passes.wire_passes", f"Passada {ri + 1} da tabela do fio inválida.")
            continue
        if float(row.get("offset", 0.0)) < 0.0:
            errors.add("passes.wire_passes", f"Passada {ri + 1} do fio: offset não pode ser negativo.")
        if float(row.get("feed", 0.0)) <= 0.0:
            errors.add("passes.wire_passes", f"Passada {ri + 1} do fio: avanço precisa ser maior que zero.")
        if int(row.get("d_number", 0)) < 0 or int(row.get("d_number", 0)) > 999:
            errors.add("passes.wire_passes", f"Passada {ri + 1} do fio: número D inválido.")
        if not str(row.get("condition", "") or "").strip():
            errors.add("passes.wire_passes", f"Passada {ri + 1} do fio: condição de corte vazia.")
    return errors


_STEPOVER_KINDS = ("mill_pocket_2d", "mill_face", "mill_3d_parallel", "mill_3d_spiral", "mill_3d_radial")
_DEPTH_KINDS = ("mill_contour_2d", "mill_pocket_2d", "mill_slot", "mill_adaptive", "mill_face", "mill_circle")


def parameter_warnings(params: dict[str, Any], tool: dict[str, Any] | None = None,
                       stock_context: dict[str, float] | None = None, *, kind: str = "",
                       setup: Any | None = None) -> IssueList:
    """Avisos de coerência entre campos e com a ferramenta (não bloqueiam a geração).

    Complementa ``validate_parameters`` (valores isolados): aqui entram relações
    como passo lateral maior que o diâmetro ou profundidade maior que o corte.
    """
    warns = IssueList()
    params = params or {}
    passes = params.get("passes", {}) or {}
    cutting = params.get("cutting", {}) or {}
    linking = params.get("linking", {}) or {}
    tool = tool or {}

    def num(d: dict[str, Any], key: str, default: float = 0.0) -> float:
        try:
            v = float(d.get(key, default) or 0.0)
            return v if math.isfinite(v) else default
        except (TypeError, ValueError):
            return default

    diameter = num(tool, "diameter")
    flute = num(tool, "flute_length")
    milling = kind.startswith("mill_")
    if milling and diameter > 0.0 and kind in _STEPOVER_KINDS:
        stepover = num(passes, "stepover")
        if stepover > diameter + 1e-9:
            warns.add("passes.stepover",
                      f"Passo lateral {stepover:g} mm maior que o diâmetro da ferramenta ({diameter:g} mm): "
                      "sobra material entre os passes.")
    if milling and flute > 0.0 and kind in _DEPTH_KINDS:
        if passes.get("multiple_depths") and num(passes, "max_stepdown") > flute + 1e-9:
            warns.add("passes.max_stepdown",
                      f"Profundidade por passe {num(passes, 'max_stepdown'):g} mm maior que o comprimento "
                      f"de corte da ferramenta ({flute:g} mm).")
        try:
            ctx = default_stock_context()
            if stock_context:
                ctx.update({k: float(v) for k, v in stock_context.items()})
            h = resolved_heights(params, ctx, setup)
            depth = float(h["top"]) - float(h["bottom"])
        except Exception:
            depth = 0.0
        if depth > flute + 1e-6:
            warns.add("heights.bottom",
                      f"Profundidade total {depth:g} mm maior que o comprimento de corte ({flute:g} mm): "
                      "risco de a haste encostar na parede.")
        if depth > 0.0 and num(passes, "stock_to_leave_axial") >= depth - 1e-9:
            warns.add("passes.stock_to_leave_axial",
                      "O sobremetal axial é maior ou igual à profundidade: nada será cortado no fundo.")
    if milling and diameter > 0.0 and linking.get("ramp_type") == "helix":
        hd = num(linking, "helix_diameter")
        if hd > 0.0 and hd < diameter * 0.1:
            warns.add("linking.helix_diameter",
                      f"Diâmetro da hélice ({hd:g} mm) muito pequeno para a ferramenta Ø{diameter:g}: "
                      "a entrada vira praticamente um mergulho.")
    if milling and kind in _STEPOVER_KINDS:
        fs = num(passes, "finish_stepover")
        if int(num(passes, "finish_passes")) > 0 and fs > 0.0 and fs > num(passes, "stepover") > 0.0:
            warns.add("passes.finish_stepover", "O passo de acabamento é maior que o passo de desbaste.")
    if tool and not kind.startswith("wire_") and kind not in ("", "mill_probe"):
        if num(cutting, "rpm") <= 0.0 and cutting.get("speed_mode", "rpm") == "rpm":
            warns.add("cutting.rpm", "Rotação zero: o programa sairá sem velocidade de spindle.")
    return warns


def effective_rpm(params: dict[str, Any], tool: dict[str, Any] | None = None) -> int:
    """RPM efetivo considerando modo RPM ou velocidade de corte (m/min)."""
    cutting = params.get("cutting", {}) if isinstance(params, dict) else {}
    if str(cutting.get("speed_mode", "rpm") or "rpm") == "surface_speed":
        vc = max(0.0, float(cutting.get("surface_speed", 0.0) or 0.0))
        dia = float((tool or {}).get("diameter", 0.0) or 0.0)
        if vc > 0.0 and dia > 1e-9:
            return int(round(1000.0 * vc / (math.pi * dia)))
    return max(0, int(cutting.get("rpm", 0) or 0))


def effective_feed_rate(params: dict[str, Any], tool: dict[str, Any] | None = None) -> float:
    """Avanço de corte (mm/min) coerente com o RPM efetivo (RPM ou Vc)."""
    cutting = params.get("cutting", {}) if isinstance(params, dict) else {}
    try:
        flutes = max(1, int((tool or {}).get("flutes", 1) or 1))
    except Exception:
        flutes = 1
    fpt = max(0.0, float(cutting.get("feed_per_tooth", 0.0) or 0.0))
    return effective_rpm(params, tool) * flutes * fpt


def computed_summary(params: dict[str, Any], tool: dict[str, Any] | None = None,
                     stock_context: dict[str, float] | None = None,
                     *, setup: Any | None = None, kind: str = "") -> dict[str, Any]:
    """Números derivados mostrados no painel (sem gerar trajetória)."""
    ctx = default_stock_context()
    if stock_context:
        ctx.update({k: float(v) for k, v in stock_context.items() if k in ctx or k in ("origin_x", "origin_y", "origin_z")})
    cutting = params.get("cutting", {})
    passes_cfg = params.get("passes", {})
    heights = resolved_heights(params, ctx, setup)
    flutes = max(0, int(tool.get("flutes", 0))) if tool else 0
    rpm = effective_rpm(params, tool)
    feed_per_tooth = max(0.0, float(cutting.get("feed_per_tooth", 0.0)))
    feed_rate = rpm * flutes * feed_per_tooth if flutes else 0.0
    total_depth = max(0.0, heights["top"] - heights["bottom"])
    max_stepdown = float(passes_cfg.get("max_stepdown", 0.0))
    if not passes_cfg.get("multiple_depths", True):
        passes = 1 if total_depth > 0.0 else 0
    else:
        passes = int(math.ceil(total_depth / max_stepdown - 1e-9)) if max_stepdown > 0.0 and total_depth > 0.0 else 0
    warnings: list[str] = []
    if tool:
        flute_length = float(tool.get("flute_length", 0.0))
        if flute_length > 0.0 and total_depth > flute_length + 1e-9:
            warnings.append(
                f"A profundidade total ({total_depth:.2f} mm) é maior que o comprimento de corte da ferramenta ({flute_length:.2f} mm)."
            )
        diameter = float(tool.get("diameter", 0.0))
        stepover = float(passes_cfg.get("stepover", 0.0))
        if diameter > 0.0 and stepover > diameter + 1e-9:
            warnings.append(
                f"O passo lateral ({stepover:.2f} mm) é maior que o diâmetro da ferramenta ({diameter:.2f} mm)."
            )
        if max_stepdown > 0.0 and flute_length > 0.0 and max_stepdown > flute_length + 1e-9:
            warnings.append("A profundidade por passe é maior que o comprimento de corte da ferramenta.")
        mill_types = ("flat_end_mill", "bull_nose_end_mill", "ball_end_mill", "chamfer_mill")
        if kind == "mill_thread":
            mill_types = mill_types + ("thread_mill",)
        # Furação aceita broca/macho/fresa; o diâmetro é conferido no gerador.
        if kind != "mill_drill" and (tool.get("type") or "") not in mill_types:
            warnings.append(
                f"O tipo de ferramenta selecionado ({tool_type_label(tool)}) não é uma fresa de fresamento."
            )
    return {
        "feed_rate": feed_rate,
        "total_depth": total_depth,
        "passes": passes,
        "heights": heights,
        "warnings": warnings,
    }
