"""Núcleo 2,5D — geração de trajetórias neutras (Facear, Contorno, Cavidade, Canal, Chanfro e Furação).

Implementação própria em cima do Part/OCCT do FreeCAD. Os movimentos são
guardados em ToolpathJson como dicionários neutros {type,x,y,z} em
coordenadas do WCS; o campo origin informa onde fica o zero do WCS no
documento para a prévia 3D e para o pós-processador.

Pacote dividido por estratégia; este módulo reexporta todos os nomes
(públicos e internos) para manter ``from fcam import toolpath`` compatível.
"""

from __future__ import annotations

from .errors import (  # noqa: F401
    GenerationCancelled,
    ToolpathError,
)
from .progress import (  # noqa: F401
    _PROGRESS_CB,
    report_progress,
    set_progress_callback,
)
from .geometry import (  # noqa: F401
    _apply_smoothing,
    _arc_points,
    _ccw,
    _clean_loop,
    _clean_path,
    _depth_levels,
    _detect_flat_z_levels,
    _edge_index_ref,
    _edge_points3,
    _edges_to_chains,
    _find_planar_wire_for_edge,
    _largest_wire_loop,
    _lead_arc_data,
    _tangent_lead_arc,
    _lead_in_points,
    _lead_out_points,
    _loop_from_wire,
    _orient_closed,
    _origin,
    _point_in_polygon,
    _point_segment_distance,
    _polygon_edge_distance,
    _polygon_min_distance,
    _polyline_edge_distance,
    _polyline_min_distance,
    _quad_bezier,
    _rotate_pt,
    _round_polygon_corners,
    _segments_intersect,
    _signed_area,
    _simplify_path,
    _slice_z,
    _smooth_path,
    _unit,
    _wire_loop_points,
    _wire_loop_raw,
    _wire_path,
    _wire_polygon,
    expand_chain_refs,
    intersect_region_with_stock_contour,
    is_open_chain,
    offset_contour,
    resolve_chains,
    resolve_contour,
    stock_context_for_setup,
)
from .moves import (  # noqa: F401
    _add_arc_move,
    _add_guarded_link,
    _add_move,
    _add_rapid,
    _append_flat_loop,
    _append_path_ramp,
    _audit_rapids,
    _contour_clockwise,
    _effective_bottom,
    _emit_tabbed_loop,
    _finish_offsets,
    _kind_is_chamfer,
    _mv,
    _path_between,
    _path_segments,
    _path_total_length,
    _prepare_operation,
    _ramp_behind_closed,
    _ramp_distance,
    _tab_centers,
    _tab_intervals,
)
from .regions import (  # noqa: F401
    _circle_polygon,
    _extra_geometry_refs,
    _intersect_intervals,
    _line_polygon_intervals,
    _loops_have_nesting,
    _region_warnings_prefix,
    _stock_xy_bounds_wcs,
    _subtract_intervals,
    _union_intervals,
    auto_wall_refs,
    resolve_feature_regions,
)
from .masks import (  # noqa: F401
    _CUT_MOVE_TYPES,
    _apply_extra_move_masks,
    _move_mask_checker,
    _offset_loop_safe,
    check_loops_with_offset,
    check_refs_by_side,
)
from .contour import (  # noqa: F401
    generate_contour_toolpath,
)
from .face import (  # noqa: F401
    generate_face_toolpath,
)
from .pocket import (  # noqa: F401
    _pocket_geometry,
    _raster_link_ok,
    apply_stock_boundary,
    generate_pocket_toolpath,
    offset_region_loops,
    pocket_raster_chains,
)
from .drill import (  # noqa: F401
    _cylinder_faces,
    _drill_tip_extra,
    _flatten_hole,
    _hole_lookup,
    detect_holes,
    detect_same_diameter_holes,
    filter_excluded_holes,
    hole_key,
    generate_drill_toolpath,
)
from .entry import (  # noqa: F401
    _DESCENT_TYPES,
    _entry_descents,
    _entry_path_clear,
    apply_entry_point,
    apply_pre_drill_entry,
)
from .generate import (  # noqa: F401
    _Rest3DOperation,
    _Rest3DProxy,
    _apply_3d_rest_option,
    _apply_entry_exit_links,
    _apply_link_policy,
    _apply_pattern_offset,
    _demote_unsafe_stay_down,
    generate_operation,
    operation_toolpath,
)
