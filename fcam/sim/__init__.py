"""Simulação 3D e verificação de posição no viewport do FreeCAD."""

from .path import build_path, nearest_path_point, point_on_move, move_info
from .collision import check_tool_collision, tool_solids_for_pose, ensure_holder
from .verify import VerifyPositionSession, verify_position
from .playback import Simulation3DSession, simulate_3d
from .stats import simulate_operation

__all__ = [
    "build_path", "nearest_path_point", "point_on_move", "move_info",
    "check_tool_collision", "tool_solids_for_pose", "ensure_holder",
    "VerifyPositionSession", "verify_position",
    "Simulation3DSession", "simulate_3d", "simulate_operation",
]
