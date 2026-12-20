"""Objetos CAM persistentes dentro do documento do FreeCAD.

A árvore fica no próprio .FCStd:

    FcamJob (grupo)
      ├── FcamSetup
      ├── FcamTool
      └── FcamOperation

Cada objeto é um FeaturePython com Proxy e propriedades nativas. As funções
create_*/add_* no fim do módulo funcionam sem interface gráfica (FreeCADCmd)
e criam também os ViewProviders quando o FreeCAD está com GUI.
"""

from __future__ import annotations

import copy
import json
from typing import Any

import FreeCAD as App

from . import models, operation_params, operations
from .icons import icon_path
from .library import LibraryError
from . import ui_messages as _uimsg  # noqa: E402


# ---------------------------------------------------------------------------
# Utilitários
# ---------------------------------------------------------------------------

def _unique_numbered_label(doc: Any, base: str) -> str:
    used = {obj.Label for obj in doc.Objects}
    index = 1
    while f"{base} {index}" in used:
        index += 1
    return f"{base} {index}"


def _unique_plain_label(doc: Any, base: str, *, separator: str = " (") -> str:
    used = {obj.Label for obj in doc.Objects}
    base = base.strip() or "Ferramenta"
    if base not in used:
        return base
    index = 2
    while f"{base}{separator}{index})" in used:
        index += 1
    return f"{base}{separator}{index})"


def _jsonable(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _loads(text: str, default: Any) -> Any:
    try:
        return json.loads(text) if text else default
    except Exception:
        return default


def _attach_view_provider(obj: Any, provider: Any) -> None:
    if App.GuiUp and getattr(obj, "ViewObject", None) is not None:
        obj.ViewObject.Proxy = provider
        if hasattr(provider, "attach"):
            # O FreeCAD chama attach() ao definir o Proxy, mas chamar de novo
            # mantém o comportamento igual em versões antigas e novas.
            try:
                provider.attach(obj.ViewObject)
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Proxy dos objetos
# ---------------------------------------------------------------------------

class FcamJob:
    """Grupo raiz de um trabalho CAM (setups, ferramentas e operações)."""

    Type = "Fcam::Job"

    def __init__(self, obj: Any):
        obj.Proxy = self
        self._ensure_props(obj)

    @staticmethod
    def _ensure_props(obj: Any) -> None:
        if not hasattr(obj, "ActiveSetup"):
            obj.addProperty("App::PropertyLink", "ActiveSetup", "Fcam", "Setup ativo do trabalho")
        if not hasattr(obj, "Notes"):
            obj.addProperty("App::PropertyString", "Notes", "Fcam", "Observações do trabalho")
            obj.Notes = ""
        if not hasattr(obj, "LastTool"):
            obj.addProperty("App::PropertyString", "LastTool", "Fcam",
                            "Última ferramenta usada (preset da próxima operação)")
            obj.LastTool = ""

    def onChanged(self, obj: Any, prop: str) -> None:
        if prop == "ActiveSetup":
            refresh_setup_icons(obj)

    def execute(self, obj: Any) -> None:
        return None

    def onDocumentRestored(self, obj: Any) -> None:
        obj.Proxy = self
        self._ensure_props(obj)
        try:
            normalize_operation_setups(obj)
        except Exception:
            pass

    def __getstate__(self) -> dict[str, Any]:
        return {}

    def __setstate__(self, state: dict[str, Any]) -> None:
        return None


class FcamTool:
    """Ferramenta embutida no documento.

    A definição completa (incluindo dados de corte e suporte) fica em
    Definition, em JSON; as propriedades nativas expõem os campos principais
    para a árvore, relatórios e futuras operações.
    """

    Type = "Fcam::Tool"

    def __init__(self, obj: Any, tool_data: dict[str, Any] | None = None):
        obj.Proxy = self
        self._ensure_props(obj)
        if tool_data is not None:
            self.apply_tool_data(obj, tool_data)

    @staticmethod
    def _ensure_props(obj: Any) -> None:
        if hasattr(obj, "Definition"):
            return
        obj.addProperty("App::PropertyString", "Definition", "Fcam", "Definição completa da ferramenta (JSON)")
        obj.addProperty("App::PropertyString", "ToolName", "Fcam", "Nome da ferramenta")
        obj.addProperty("App::PropertyInteger", "Number", "Fcam", "Número da ferramenta")
        obj.addProperty("App::PropertyString", "ToolType", "Fcam", "Tipo da ferramenta")
        obj.addProperty("App::PropertyFloat", "Diameter", "Fcam", "Diâmetro de corte (mm)")
        obj.addProperty("App::PropertyFloat", "CornerRadius", "Fcam", "Raio de canto (mm)")
        obj.addProperty("App::PropertyFloat", "FluteLength", "Fcam", "Comprimento de corte (mm)")
        obj.addProperty("App::PropertyFloat", "OverallLength", "Fcam", "Comprimento total (mm)")
        obj.addProperty("App::PropertyFloat", "ShankDiameter", "Fcam", "Diâmetro da haste (mm)")
        obj.addProperty("App::PropertyInteger", "Flutes", "Fcam", "Número de canais")
        obj.addProperty("App::PropertyFloat", "TipAngle", "Fcam", "Ângulo da ponta (graus)")
        obj.addProperty("App::PropertyFloat", "Pitch", "Fcam", "Passo (mm)")
        obj.addProperty("App::PropertyString", "HolderName", "Fcam", "Nome do suporte")
        obj.addProperty("App::PropertyFloat", "HolderDiameter", "Fcam", "Diâmetro do suporte (mm)")
        obj.addProperty("App::PropertyFloat", "HolderLength", "Fcam", "Comprimento do suporte (mm)")
        obj.addProperty("App::PropertyFloat", "GaugeLength", "Fcam", "Projeção do suporte (mm)")
        obj.addProperty("App::PropertyString", "SourceLibrary", "Fcam", "Origem da ferramenta")
        obj.addProperty("App::PropertyString", "Vendor", "Fcam", "Fornecedor")
        obj.addProperty("App::PropertyString", "ProductCode", "Fcam", "Código do produto")
        obj.addProperty("App::PropertyString", "Description", "Fcam", "Descrição")
        obj.addProperty("App::PropertyString", "Notes", "Fcam", "Notas")
        obj.addProperty("App::PropertyBool", "Favorite", "Fcam", "Favorita")
        obj.addProperty("App::PropertyStringList", "CuttingMaterials", "Fcam", "Materiais com dados de corte")

    def apply_tool_data(self, obj: Any, tool_data: dict[str, Any], *, source: str | None = None) -> dict[str, Any]:
        tool = models.normalize_tool(tool_data)
        errors = models.validate_tool(tool)
        if errors:
            raise models.ToolValidationError(errors)
        tool["id"] = tool.get("id") or models.new_tool_id()
        obj.Definition = _jsonable(tool)
        obj.ToolName = tool["name"]
        obj.Number = int(tool["number"])
        obj.ToolType = tool["type"]
        obj.Diameter = float(tool["diameter"])
        obj.CornerRadius = float(tool["corner_radius"])
        obj.FluteLength = float(tool["flute_length"])
        obj.OverallLength = float(tool["overall_length"])
        obj.ShankDiameter = float(tool["shank_diameter"])
        obj.Flutes = int(tool["flutes"])
        obj.TipAngle = float(tool["tip_angle"])
        obj.Pitch = float(tool["pitch"])
        holder = tool["holder"]
        obj.HolderName = holder["name"]
        obj.HolderDiameter = float(holder["diameter"])
        obj.HolderLength = float(holder["length"])
        obj.GaugeLength = float(holder["gauge_length"])
        if source is not None:
            obj.SourceLibrary = source
        obj.Vendor = tool["vendor"]
        obj.ProductCode = tool["product_code"]
        obj.Description = tool["description"]
        obj.Notes = tool["notes"]
        obj.Favorite = bool(tool["favorite"])
        obj.CuttingMaterials = [row["material"] for row in tool["cutting_data"]]
        obj.Label = tool["name"] if not getattr(obj, "Label", "") else obj.Label
        return tool

    def get_tool_data(self, obj: Any) -> dict[str, Any]:
        data = _loads(getattr(obj, "Definition", ""), None)
        if isinstance(data, dict):
            try:
                return models.normalize_tool(data)
            except models.ToolValidationError:
                pass
        # Reconstrução de emergência a partir das propriedades nativas.
        fallback = models.empty_tool(getattr(obj, "ToolType", "flat_end_mill"))
        fallback.update(
            {
                "id": models.new_tool_id(),
                "name": getattr(obj, "ToolName", "") or getattr(obj, "Label", ""),
                "number": int(getattr(obj, "Number", 1)),
                "type": getattr(obj, "ToolType", "flat_end_mill"),
                "diameter": float(getattr(obj, "Diameter", 0.0)),
                "corner_radius": float(getattr(obj, "CornerRadius", 0.0)),
                "flute_length": float(getattr(obj, "FluteLength", 0.0)),
                "overall_length": float(getattr(obj, "OverallLength", 0.0)),
                "shank_diameter": float(getattr(obj, "ShankDiameter", 0.0)),
                "flutes": int(getattr(obj, "Flutes", 1)),
                "tip_angle": float(getattr(obj, "TipAngle", 90.0)),
                "pitch": float(getattr(obj, "Pitch", 1.0)),
                "holder": {
                    "name": getattr(obj, "HolderName", ""),
                    "diameter": float(getattr(obj, "HolderDiameter", 0.0)),
                    "length": float(getattr(obj, "HolderLength", 0.0)),
                    "gauge_length": float(getattr(obj, "GaugeLength", 0.0)),
                },
            }
        )
        return models.normalize_tool(fallback)

    def execute(self, obj: Any) -> None:
        return None

    def onDocumentRestored(self, obj: Any) -> None:
        obj.Proxy = self
        self._ensure_props(obj)

    def __getstate__(self) -> dict[str, Any]:
        return {}

    def __setstate__(self, state: dict[str, Any]) -> None:
        return None


class FcamSetup:
    """Setup de usinagem: estoque, origem (WCS), fixação e notas."""

    Type = "Fcam::Setup"

    STOCK_TYPES = ["Box", "Cylinder", "FromModel"]
    STOCK_MODES = ["FixedBox", "RelativeBox", "Cylinder", "Solid"]
    OPERATION_TYPES = ["Milling", "Turning", "MillTurn", "Wire"]

    def __init__(self, obj: Any):
        obj.Proxy = self
        self._ensure_props(obj)

    @classmethod
    def _ensure_props(cls, obj: Any) -> None:
        # Propriedades da Fase 0 podem já existir ao restaurar documentos antigos;
        # as novas são acrescentadas individualmente. Os padrões só são
        # aplicados em objetos novos, nunca em documentos restaurados.
        is_new = not hasattr(obj, "StockLength")

        def ensure(prop_type: str, name: str, description: str) -> None:
            if not hasattr(obj, name):
                obj.addProperty(prop_type, name, "Fcam", description)

        ensure("App::PropertyLink", "Model", "Corpo ou peça usinada")
        if not hasattr(obj, "StockType"):
            obj.addProperty("App::PropertyEnumeration", "StockType", "Fcam", "Forma do estoque")
            obj.StockType = cls.STOCK_TYPES
            obj.StockType = "Box"
        ensure("App::PropertyLength", "StockLength", "Estoque no eixo X (mm)")
        ensure("App::PropertyLength", "StockWidth", "Estoque no eixo Y (mm)")
        ensure("App::PropertyLength", "StockHeight", "Estoque no eixo Z (mm)")
        ensure("App::PropertyLength", "StockDiameter", "Diâmetro do estoque cilíndrico (mm)")
        ensure("App::PropertyVector", "WCSOrigin", "Origem do sistema de coordenadas da peça")
        ensure("App::PropertyString", "WCSName", "Nome do offset de trabalho")
        if not hasattr(obj, "WCSRotation"):
            obj.addProperty("App::PropertyRotation", "WCSRotation", "Fcam",
                            "Rotação/orientação do WCS em relação ao modelo/máquina")
            obj.WCSRotation = App.Rotation()
        if not hasattr(obj, "WCSObject"):
            obj.addProperty("App::PropertyLink", "WCSObject", "Fcam",
                            "Nó WCS manipulável dentro do Setup")
        ensure("App::PropertyString", "Fixture", "Fixação")
        ensure("App::PropertyString", "Machine", "Máquina")
        ensure("App::PropertyString", "Notes", "Observações do setup")
        ensure("App::PropertyString", "AxisLimitsJson",
               "Limites de eixo do pós em mm (JSON: {\"X\":[min,max], ...}; vazio = sem limite)")
        if not hasattr(obj, "OperationType"):
            obj.addProperty("App::PropertyEnumeration", "OperationType", "Fcam", "Tipo de operação do setup")
            obj.OperationType = cls.OPERATION_TYPES
            obj.OperationType = "Milling"
        if not hasattr(obj, "StockMode"):
            obj.addProperty("App::PropertyEnumeration", "StockMode", "Fcam", "Modo de definição do estoque")
            obj.StockMode = cls.STOCK_MODES
            obj.StockMode = "FixedBox"
        else:
            try:
                if "Solid" not in obj.getEnumerationsOfProperty("StockMode"):
                    current = str(obj.StockMode)
                    obj.StockMode = cls.STOCK_MODES
                    obj.StockMode = current
            except Exception:
                pass
        if not hasattr(obj, "FixturesJson"):
            obj.addProperty("App::PropertyString", "FixturesJson", "Fcam",
                            "Fixações do setup (corpos/contornos evitados pelas operações)")
            obj.FixturesJson = "[]"
        if not hasattr(obj, "StockObject"):
            obj.addProperty("App::PropertyLink", "StockObject", "Fcam",
                            "Corpo sólido usado como bruto (modo Solid)")
        ensure("App::PropertyFloat", "StockSideOffset", "Folga lateral do estoque relativo (mm)")
        ensure("App::PropertyFloat", "StockTopOffset", "Folga superior do estoque relativo (mm)")
        ensure("App::PropertyFloat", "StockBottomOffset", "Folga inferior do estoque relativo (mm)")
        ensure("App::PropertyFloat", "StockRoundUp", "Arredondar o estoque para cima até (mm; 0 = não)")
        ensure("App::PropertyFloat", "SafeZ", "Plano Safe Z (mm)")
        ensure("App::PropertyFloat", "SafeX", "Plano seguro em X do torno (raio, mm)")
        ensure("App::PropertyFloat", "StockFaceOffset", "Sobremetal na face do bruto para torneamento (mm)")
        ensure("App::PropertyFloat", "ChuckPlane", "Plano do chuck (mm)")
        # Setup de fio (erosão): espessura, zero e planos dos guias.
        if not hasattr(obj, "WireThickness"):
            obj.addProperty("App::PropertyFloat", "WireThickness", "Wire", "Espessura da peça no fio (mm)")
            obj.WireThickness = 20.0
        if not hasattr(obj, "WireZeroZ"):
            obj.addProperty("App::PropertyFloat", "WireZeroZ", "Wire", "Zero de Z da peça no fio (mm)")
            obj.WireZeroZ = 0.0
        if not hasattr(obj, "WireGuideUpperZ"):
            obj.addProperty("App::PropertyFloat", "WireGuideUpperZ", "Wire", "Plano Z do guia superior do fio (mm)")
            obj.WireGuideUpperZ = 30.0
        if not hasattr(obj, "WireGuideLowerZ"):
            obj.addProperty("App::PropertyFloat", "WireGuideLowerZ", "Wire", "Plano Z do guia inferior do fio (mm)")
            obj.WireGuideLowerZ = -25.0
        if not hasattr(obj, "DefaultTolerance"):
            obj.addProperty("App::PropertyFloat", "DefaultTolerance", "Fcam",
                            "Tolerância padrão de acabamento das operações (mm)")
            obj.DefaultTolerance = 0.01
        elif float(getattr(obj, "DefaultTolerance", 0.0) or 0.0) <= 0.0:
            obj.DefaultTolerance = 0.01
        if not hasattr(obj, "RoughingTolerance"):
            obj.addProperty("App::PropertyFloat", "RoughingTolerance", "Fcam",
                            "Tolerância padrão de desbaste das operações (mm)")
            obj.RoughingTolerance = 0.03
        elif float(getattr(obj, "RoughingTolerance", 0.0) or 0.0) <= 0.0:
            obj.RoughingTolerance = 0.03
        ensure("App::PropertyInteger", "ProgramNumber", "Número do programa NC")
        ensure("App::PropertyString", "ProgramComment", "Comentário do programa NC")
        if not hasattr(obj, "ProgramUnit"):
            obj.addProperty("App::PropertyEnumeration", "ProgramUnit", "Fcam", "Unidade do programa NC (mm = G21, in = G20)")
            obj.ProgramUnit = ["mm", "in"]
        if not str(getattr(obj, "ProgramUnit", "") or ""):
            obj.ProgramUnit = "mm"
        ensure("App::PropertyLink", "ToolsGroup", "Pasta de ferramentas do setup")
        if not hasattr(obj, "PostProcessor"):
            obj.addProperty("App::PropertyString", "PostProcessor", "Fcam",
                            "Pós-processador/máquina do setup (fanuc, grbl, linuxcnc…)")
        if not str(getattr(obj, "PostProcessor", "") or "").strip():
            obj.PostProcessor = "fanuc"
        ensure("App::PropertyString", "DefaultHeightsJson", "Alturas padrão das operações (JSON)")
        if not getattr(obj, "DefaultHeightsJson", ""):
            obj.DefaultHeightsJson = operation_params.heights_to_setup_json(
                operation_params.DEFAULT_PARAMETERS["heights"]
            )
        if is_new:
            obj.StockLength = 100.0
            obj.StockWidth = 100.0
            obj.StockHeight = 20.0
            obj.StockDiameter = 50.0
            obj.WCSName = "G54"
            obj.SafeZ = 10.0
            obj.SafeX = 0.0
            obj.StockFaceOffset = 0.0
            obj.ChuckPlane = 0.0
            obj.ProgramNumber = 1001
            obj.StockMode = "FixedBox"
            obj.OperationType = "Milling"

    def execute(self, obj: Any) -> None:
        return None

    def onChanged(self, obj: Any, prop: str) -> None:
        if prop in ("WCSOrigin", "WCSRotation", "WCSName", "WCSObject"):
            try:
                sync_wcs_from_setup(obj, invalidate=prop in ("WCSOrigin", "WCSRotation"))
            except Exception:
                pass

    def onDocumentRestored(self, obj: Any) -> None:
        obj.Proxy = self
        self._ensure_props(obj)
        try:
            ensure_setup_wcs(getattr(obj, "Document", None), obj)
        except Exception:
            pass

    def __getstate__(self) -> dict[str, Any]:
        return {}

    def __setstate__(self, state: dict[str, Any]) -> None:
        return None


class FcamWCS:
    """Nó WCS manipulável do Setup (origem + rotação/orientação)."""

    Type = "Fcam::WCS"

    def __init__(self, obj: Any):
        obj.Proxy = self
        self._ensure_props(obj)

    @classmethod
    def _ensure_props(cls, obj: Any) -> None:
        if not hasattr(obj, "Origin"):
            obj.addProperty("App::PropertyVector", "Origin", "WCS", "Origem do WCS")
            obj.Origin = App.Vector(0.0, 0.0, 0.0)
        if not hasattr(obj, "Rotation"):
            obj.addProperty("App::PropertyRotation", "Rotation", "WCS", "Rotação do WCS")
            obj.Rotation = App.Rotation()
        if not hasattr(obj, "WCSName"):
            obj.addProperty("App::PropertyString", "WCSName", "WCS", "Offset de trabalho")
            obj.WCSName = "G54"
        if not hasattr(obj, "SetupName"):
            obj.addProperty("App::PropertyString", "SetupName", "WCS",
                            "Nome do Setup dono deste WCS (evita link circular)")
            obj.SetupName = ""

    def execute(self, obj: Any) -> None:
        return None

    def onChanged(self, obj: Any, prop: str) -> None:
        if prop in ("Origin", "Rotation", "WCSName"):
            try:
                sync_setup_from_wcs(obj)
            except Exception:
                pass

    def onDocumentRestored(self, obj: Any) -> None:
        obj.Proxy = self
        self._ensure_props(obj)

    def __getstate__(self) -> dict[str, Any]:
        return {}

    def __setstate__(self, state: dict[str, Any]) -> None:
        return None


_WCS_SYNCING = False


def _wcs_origin_tuple(vec: Any) -> tuple[float, float, float]:
    try:
        return (float(vec.x), float(vec.y), float(vec.z))
    except Exception:
        return (0.0, 0.0, 0.0)


def _wcs_rotation_angle(rot: Any) -> float:
    try:
        return float(getattr(rot, "Angle", 0.0) or 0.0)
    except Exception:
        return 0.0


def _rotation_equal(a: Any, b: Any) -> bool:
    try:
        qa = getattr(a, "Q", None)
        qb = getattr(b, "Q", None)
        if qa is not None and qb is not None:
            return all(abs(float(x) - float(y)) <= 1e-9 for x, y in zip(qa, qb))
    except Exception:
        pass
    return False


def _mark_setup_ops_stale(setup: Any, reason: str) -> None:
    doc = getattr(setup, "Document", None)
    if doc is None:
        return
    try:
        for obj in doc.Objects:
            if _is_operation(obj) and getattr(obj, "Setup", None) is setup:
                if str(getattr(obj, "Status", "")) == "Gerada":
                    obj.Status = "Desatualizada"
                    obj.StatusMessage = reason
    except Exception:
        pass


def _refresh_wcs_visual(setup: Any) -> None:
    try:
        from . import wcs_overlay
        wcs_overlay.show_wcs(setup)
    except Exception:
        pass


def _update_wcs_label(wcs: Any, name: str) -> None:
    if wcs is None:
        return
    try:
        doc = getattr(wcs, "Document", None)
        base = f"WCS — {name}"
        if doc is None:
            wcs.Label = base
            return
        used = {o.Label for o in doc.Objects if o is not wcs}
        label = base
        if label in used:
            idx = 2
            while f"{base} ({idx})" in used:
                idx += 1
            label = f"{base} ({idx})"
        wcs.Label = label
    except Exception:
        pass


def sync_wcs_from_setup(setup: Any, *, invalidate: bool = False, restore: bool = False) -> Any:
    """Copia WCSOrigin/WCSRotation/WCSName do Setup para o nó WCS (sem recursão)."""
    global _WCS_SYNCING
    if setup is None:
        return None
    wcs = getattr(setup, "WCSObject", None)
    if wcs is None or _WCS_SYNCING:
        return wcs
    _WCS_SYNCING = True
    changed_origin = False
    changed_rot = False
    try:
        origin = getattr(setup, "WCSOrigin", App.Vector(0.0, 0.0, 0.0))
        rot = getattr(setup, "WCSRotation", App.Rotation())
        name = str(getattr(setup, "WCSName", "G54") or "G54")
        old_origin = getattr(wcs, "Origin", App.Vector(0.0, 0.0, 0.0))
        old_rot = getattr(wcs, "Rotation", App.Rotation())
        changed_origin = any(abs(a - b) > 1e-9 for a, b in zip(_wcs_origin_tuple(origin), _wcs_origin_tuple(old_origin)))
        changed_rot = not _rotation_equal(rot, old_rot)
        wcs.Origin = App.Vector(*_wcs_origin_tuple(origin))
        wcs.Rotation = rot if hasattr(rot, "Q") else App.Rotation()
        wcs.WCSName = name
        try:
            wcs.SetupName = str(getattr(setup, "Name", "") or "")
        except Exception:
            pass
        # Rótulo do nó na árvore acompanha o offset de trabalho.
        _update_wcs_label(wcs, name)
    finally:
        _WCS_SYNCING = False
    if invalidate and not restore and (changed_origin or changed_rot):
        reason = "WCS do Setup alterado; gere novamente a trajetória."
        _mark_setup_ops_stale(setup, reason)
    if not restore:
        _refresh_wcs_visual(setup)
    return wcs


def wcs_owner_setup(wcs: Any) -> Any:
    """Devolve o Setup dono de um nó WCS (sem depender de link circular)."""
    if wcs is None:
        return None
    doc = getattr(wcs, "Document", None)
    if doc is not None:
        for obj in doc.Objects:
            if getattr(obj, "WCSObject", None) is wcs:
                return obj
    return None


def sync_setup_from_wcs(wcs: Any) -> None:
    """Copia mudanças feitas no nó WCS de volta para o Setup dono."""
    global _WCS_SYNCING
    if wcs is None or _WCS_SYNCING:
        return
    setup = wcs_owner_setup(wcs)
    if setup is None:
        return
    _WCS_SYNCING = True
    try:
        try:
            wcs.SetupName = str(getattr(setup, "Name", "") or "")
        except Exception:
            pass
        origin = App.Vector(*_wcs_origin_tuple(getattr(wcs, "Origin", App.Vector(0.0, 0.0, 0.0))))
        rot = getattr(wcs, "Rotation", App.Rotation())
        name = str(getattr(wcs, "WCSName", "G54") or "G54")
        changed = False
        try:
            if any(abs(a - b) > 1e-9 for a, b in zip(_wcs_origin_tuple(origin), _wcs_origin_tuple(setup.WCSOrigin))):
                setup.WCSOrigin = origin
                changed = True
        except Exception:
            pass
        try:
            if not _rotation_equal(rot, getattr(setup, "WCSRotation", App.Rotation())):
                setup.WCSRotation = rot
                changed = True
        except Exception:
            pass
        try:
            if str(getattr(setup, "WCSName", "")) != name:
                setup.WCSName = name
        except Exception:
            pass
    finally:
        _WCS_SYNCING = False
    if changed:
        _mark_setup_ops_stale(setup, "WCS do Setup alterado; gere novamente a trajetória.")
    try:
        _update_wcs_label(wcs, name)
    except Exception:
        pass
    try:
        doc = getattr(setup, "Document", None)
        if doc is not None:
            doc.recompute()
    except Exception:
        pass
    _refresh_wcs_visual(setup)


def ensure_setup_wcs(doc: Any, setup: Any) -> Any:
    """Garante o nó FcamWCS visível dentro do Setup e sincroniza origem/rotação."""
    if doc is None or setup is None:
        return None
    wcs = getattr(setup, "WCSObject", None)
    if wcs is None:
        wcs = doc.addObject("App::FeaturePython", "FcamWCS")
        FcamWCS(wcs)
        try:
            _update_wcs_label(wcs, str(getattr(setup, 'WCSName', 'G54') or 'G54'))
        except Exception:
            pass
        _attach_view_provider(wcs, FcamWCSViewProvider())
        try:
            setup.WCSObject = wcs
        except Exception:
            pass
    try:
        wcs.SetupName = str(getattr(setup, "Name", "") or "")
    except Exception:
        pass
    sync_wcs_from_setup(setup, restore=True)
    return wcs


class FcamOperation:
    """Operação CAM. Nesta fase guarda identidade, vínculos e parâmetros."""

    Type = "Fcam::Operation"

    STATUSES = ["Rascunho", "Gerada", "Desatualizada", "Erro"]

    def __init__(self, obj: Any, kind: str = operations.DEFAULT_OPERATION_KIND):
        obj.Proxy = self
        self._ensure_props(obj)
        self._ensure_toolpath_prop(obj)
        obj.Kind = kind if operations.is_valid_kind(kind) else operations.DEFAULT_OPERATION_KIND
        obj.Status = "Rascunho"

    @classmethod
    def _ensure_props(cls, obj: Any) -> None:
        if hasattr(obj, "Kind"):
            return
        obj.addProperty("App::PropertyString", "Kind", "Fcam", "Tipo da operação")
        obj.addProperty("App::PropertyLink", "Setup", "Fcam", "Setup da operação")
        obj.addProperty("App::PropertyLink", "Tool", "Fcam", "Ferramenta da operação")
        obj.addProperty("App::PropertyString", "GeometryJson", "Fcam", "Seleções de geometria (JSON)")
        obj.addProperty("App::PropertyString", "ParametersJson", "Fcam", "Parâmetros da operação (JSON)")
        obj.addProperty("App::PropertyLink", "PreviewGroup", "Fcam", "Grupo da prévia da trajetória no viewport")
        obj.addProperty("App::PropertyEnumeration", "Status", "Fcam", "Estado da operação")
        obj.Status = cls.STATUSES
        obj.addProperty("App::PropertyString", "StatusMessage", "Fcam", "Mensagem de estado")
        obj.Kind = operations.DEFAULT_OPERATION_KIND
        obj.GeometryJson = "{}"
        obj.ParametersJson = "{}"
        obj.Status = "Rascunho"

    @classmethod
    def _ensure_toolpath_prop(cls, obj: Any) -> None:
        if not hasattr(obj, "ToolpathJson"):
            obj.addProperty("App::PropertyString", "ToolpathJson", "Fcam", "Trajetória gerada (movimentos neutros em JSON)")
            obj.ToolpathJson = "[]"
        if not hasattr(obj, "PreviewGroup"):
            obj.addProperty("App::PropertyLink", "PreviewGroup", "Fcam", "Grupo da prévia da trajetória no viewport")
        if not hasattr(obj, "Suppressed"):
            obj.addProperty("App::PropertyBool", "Suppressed", "Fcam", "Operação suprimida (não entra no G-code/simulação)")
            obj.Suppressed = False
        if not hasattr(obj, "PatternOffsetX"):
            obj.addProperty("App::PropertyFloat", "PatternOffsetX", "Fcam", "Deslocamento X do padrão de operações (mm)")
            obj.PatternOffsetX = 0.0
        if not hasattr(obj, "PatternOffsetY"):
            obj.addProperty("App::PropertyFloat", "PatternOffsetY", "Fcam", "Deslocamento Y do padrão de operações (mm)")
            obj.PatternOffsetY = 0.0
        from . import op_state
        op_state.ensure_state_props(obj)

    # Acesso estruturado aos parâmetros e à geometria --------------------
    def get_parameters(self, obj: Any) -> dict[str, Any]:
        data = _loads(getattr(obj, "ParametersJson", "{}"), {})
        return data if isinstance(data, dict) else {}

    def set_parameters(self, obj: Any, params: dict[str, Any]) -> None:
        obj.ParametersJson = _jsonable(params)
        if getattr(obj, "Status", "Rascunho") in ("Gerada", "Erro"):
            obj.Status = "Desatualizada"
            obj.StatusMessage = "Parâmetros alterados; regenere a operação para atualizar a trajetória."

    def get_geometry(self, obj: Any) -> dict[str, Any]:
        data = _loads(getattr(obj, "GeometryJson", "{}"), {})
        return data if isinstance(data, dict) else {}

    def set_geometry(self, obj: Any, geometry: dict[str, Any]) -> None:
        obj.GeometryJson = _jsonable(geometry)
        if getattr(obj, "Status", "Rascunho") in ("Gerada", "Erro"):
            obj.Status = "Desatualizada"
            obj.StatusMessage = "Geometria alterada; regenere a operação para atualizar a trajetória."

    def execute(self, obj: Any) -> None:
        return None

    def onDocumentRestored(self, obj: Any) -> None:
        obj.Proxy = self
        self._ensure_props(obj)
        self._ensure_toolpath_prop(obj)

    def __getstate__(self) -> dict[str, Any]:
        return {}

    def __setstate__(self, state: dict[str, Any]) -> None:
        return None


class FcamFolder:
    """Pasta de operações na árvore CAM (agrupamento sem alterar a usinagem)."""

    Type = "Fcam::Folder"

    def __init__(self, obj: Any):
        obj.Proxy = self
        self._ensure_props(obj)

    @staticmethod
    def _ensure_props(obj: Any) -> None:
        if not hasattr(obj, "IsOperationFolder"):
            obj.addProperty("App::PropertyBool", "IsOperationFolder", "Fcam", "Pasta de operações")
            obj.IsOperationFolder = True
        if not hasattr(obj, "Notes"):
            obj.addProperty("App::PropertyString", "Notes", "Fcam", "Observações da pasta")
            obj.Notes = ""
        if not hasattr(obj, "Setup"):
            obj.addProperty("App::PropertyLink", "Setup", "Fcam", "Setup dono da pasta")

    def execute(self, obj: Any) -> None:
        return None

    def onDocumentRestored(self, obj: Any) -> None:
        obj.Proxy = self
        self._ensure_props(obj)

    def __getstate__(self) -> dict[str, Any]:
        return {}

    def __setstate__(self, state: dict[str, Any]) -> None:
        return None


class FcamToolsGroup:
    """Pasta 'Ferramentas' dentro de um setup (grupo de ferramentas)."""

    Type = "Fcam::ToolsGroup"

    def __init__(self, obj: Any):
        obj.Proxy = self

    def execute(self, obj: Any) -> None:
        return None

    def onDocumentRestored(self, obj: Any) -> None:
        obj.Proxy = self

    def __getstate__(self) -> dict[str, Any]:
        return {}

    def __setstate__(self, state: dict[str, Any]) -> None:
        return None


# ---------------------------------------------------------------------------
# ViewProviders (só usados com GUI)
# ---------------------------------------------------------------------------

def _set_children_visibility(vobj: Any, visible: bool) -> None:
    """Propaga o olho (Visibility) do grupo para os filhos exibidos na árvore."""
    proxy = getattr(vobj, "Proxy", None)
    if proxy is None or not hasattr(proxy, "claimChildren"):
        return
    try:
        children = proxy.claimChildren()
    except Exception:
        return
    for child in children:
        child_vo = getattr(child, "ViewObject", None)
        if child_vo is None:
            continue
        try:
            if bool(child_vo.Visibility) != bool(visible):
                child_vo.Visibility = bool(visible)
        except Exception:
            pass


def _fcam_workbench_active() -> bool:
    try:
        import FreeCADGui as Gui  # type: ignore
        wb = Gui.activeWorkbench()
        return type(wb).__name__ == "FcamWorkbench" or str(getattr(wb, "MenuText", "")) == "FCam"
    except Exception:
        return False


def _keep_only_fcam_actions(menu: Any) -> None:
    """Na bancada Fcam, deixa no menu de contexto só as ações do Fcam.

    O FreeCAD monta nossos itens num menu temporário, copia para o menu real e
    acrescenta os itens padrão (Toggle Visibility, Appearance, Cut, Rename…).
    Por isso a limpeza roda logo depois que o menu real abre (singleShot(0)
    dentro do exec do menu), sobre o popup ativo. Nas outras bancadas o menu
    fica como o FreeCAD monta."""
    if not _fcam_workbench_active():
        return
    try:
        from . import preferences

        if not preferences.get_bool("FilterContextMenu"):
            return
    except Exception:
        pass
    try:
        from PySide6 import QtCore, QtWidgets
    except ImportError:  # pragma: no cover
        from PySide2 import QtCore, QtWidgets  # type: ignore
    ours = list(menu.actions())
    if not ours:
        return

    def prune(attempt: int = 0) -> None:
        popup = QtWidgets.QApplication.activePopupWidget()
        if not isinstance(popup, QtWidgets.QMenu) or not any(a in popup.actions() for a in ours):
            if attempt < 5:
                QtCore.QTimer.singleShot(10, lambda: prune(attempt + 1))
            return
        try:
            for action in list(popup.actions()):
                if action not in ours:
                    popup.removeAction(action)
            popup.adjustSize()
            # O Qt posicionou o menu com o tamanho cheio (empurrado para cima
            # para caber na tela); depois de encolher, volta para junto do clique.
            from PySide6 import QtGui
            pos = QtGui.QCursor.pos()
            screen = QtGui.QGuiApplication.screenAt(pos) or popup.screen()
            area = screen.availableGeometry()
            size = popup.sizeHint()
            x = min(max(pos.x(), area.left()), area.right() - size.width())
            y = pos.y() if pos.y() + size.height() <= area.bottom() else pos.y() - size.height()
            popup.move(x, max(area.top(), y))
        except Exception:
            pass

    QtCore.QTimer.singleShot(0, prune)


def _fcam_context_target(obj: Any) -> Any:
    """Objeto FCam cujo menu deve abrir (sobe da prévia/fronteira para a operação)."""
    seen = 0
    while obj is not None and seen < 4:
        proxy = getattr(getattr(obj, "ViewObject", None), "Proxy", None)
        if (proxy is not None and hasattr(proxy, "setupContextMenu")
                and str(type(proxy).__module__).startswith("fcam")
                and not str(getattr(getattr(obj, "Proxy", None), "Type", "")).startswith("Fcam::BoundaryItem")):
            return obj
        parents = [o for o in getattr(obj, "InList", []) or [] if _is_operation(o)]
        if not parents:
            parents = list(getattr(obj, "InList", []) or [])
        obj = parents[0] if parents else None
        seen += 1
    return None


def _picked_fcam_target() -> Any:
    """Objeto FCam (operação/setup/trabalho) sob o cursor na área gráfica."""
    try:
        import FreeCAD as App  # type: ignore
        import FreeCADGui as Gui  # type: ignore
        view = Gui.ActiveDocument.ActiveView
        info = view.getObjectInfo(view.getCursorPos())
        if not info:
            return None
        doc_name = info.get("Document") or App.ActiveDocument.Name
        picked = App.getDocument(doc_name).getObject(info.get("Object"))
    except Exception:
        return None
    return _fcam_context_target(picked) if picked is not None else None


def _cursor_in_3d_view() -> bool:
    """True se o clique direito foi na área gráfica (não na árvore/popup)."""
    try:
        from PySide6 import QtGui, QtWidgets
    except ImportError:  # pragma: no cover
        from PySide2 import QtGui, QtWidgets  # type: ignore
    try:
        w = QtWidgets.QApplication.widgetAt(QtGui.QCursor.pos())
    except Exception:
        return False
    depth = 0
    while w is not None and depth < 12:
        try:
            name = str(w.metaObject().className())
        except Exception:
            name = ""
        if "TreeWidget" in name or isinstance(w, QtWidgets.QMenu):
            return False
        if "View3DInventor" in name or "QuarterWidget" in name or "QOpenGLWidget" in name:
            return True
        w = w.parentWidget()
        depth += 1
    return False


def _skip_menu_in_3d(obj: Any) -> bool:
    """O FreeCAD também chama o menu do objeto SELECIONADO no clique direito do
    3D. Só usamos nosso menu lá se o cursor estiver sobre a trajetória/objeto
    dele; fora disso o menu do FreeCAD fica intacto."""
    if not _cursor_in_3d_view():
        return False
    target = _picked_fcam_target()
    if target is None or obj is None:
        return True
    return getattr(target, "Name", None) != getattr(obj, "Name", None)


def view_context_menu(recipient: str) -> None:
    """Botão direito na área gráfica: sobre a trajetória (ou outro objeto FCam)
    troca o menu padrão pelo menu FCam da operação (o mesmo da árvore). Na peça
    ou no vazio, o menu do FreeCAD fica como está."""
    if str(recipient) != "View":
        return
    # Vale o que está sob o cursor (não a seleção, que pode ter ficado presa
    # numa operação clicada antes na árvore): sobre a trajetória/objeto FCam →
    # menu FCam; na peça ou no vazio → menu normal do FreeCAD.
    target = _picked_fcam_target()
    if target is None:
        return
    try:
        from PySide6 import QtCore, QtGui, QtWidgets
    except ImportError:  # pragma: no cover
        from PySide2 import QtCore, QtGui, QtWidgets  # type: ignore
    name = target.Name
    doc = target.Document

    def fill(attempt: int = 0) -> None:
        popup = QtWidgets.QApplication.activePopupWidget()
        if not isinstance(popup, QtWidgets.QMenu):
            if attempt < 10:
                QtCore.QTimer.singleShot(10, lambda: fill(attempt + 1))
            return
        obj = doc.getObject(name) if doc is not None else None
        vobj = getattr(obj, "ViewObject", None)
        proxy = getattr(vobj, "Proxy", None)
        if proxy is None:
            return
        try:
            for action in list(popup.actions()):
                popup.removeAction(action)
            proxy.setupContextMenu(vobj, popup)
            if not popup.actions():
                return
            popup.adjustSize()
            pos = QtGui.QCursor.pos()
            screen = QtGui.QGuiApplication.screenAt(pos) or popup.screen()
            area = screen.availableGeometry()
            size = popup.sizeHint()
            x = min(max(pos.x(), area.left()), area.right() - size.width())
            y = pos.y() if pos.y() + size.height() <= area.bottom() else pos.y() - size.height()
            popup.move(x, max(area.top(), y))
        except Exception:
            pass

    QtCore.QTimer.singleShot(0, fill)


class _BaseViewProvider:
    _default_icon = "fcam_operation"

    def __init__(self, vobj: Any | None = None, icon: str = "fcam_operation"):
        self._icon = icon
        self.Object = None
        self.ViewObject = None
        if vobj is not None:
            vobj.Proxy = self
            self.attach(vobj)

    def attach(self, vobj: Any) -> None:
        self.ViewObject = vobj
        self.Object = vobj.Object

    def getIcon(self) -> str:
        # Restauração de documento pode chamar o ícone antes de attach/__init__
        # (ou com import bloqueado); nunca deixar faltar o ícone padrão.
        icon = getattr(self, "_icon", None) or getattr(self, "_default_icon", "fcam_operation")
        return icon_path(str(icon))

    def isShow(self) -> bool:
        """Controla o estado do ícone/olho na árvore: colorido quando visível, apagado quando oculto."""
        try:
            if self.ViewObject is not None:
                return bool(self.ViewObject.Visibility)
        except Exception:
            pass
        try:
            vo = getattr(self.Object, "ViewObject", None) if self.Object is not None else None
            if vo is not None:
                return bool(vo.Visibility)
        except Exception:
            pass
        return True

    def claimChildren(self) -> list[Any]:
        group = getattr(self.Object, "Group", None)
        return list(group) if group is not None else []

    def updateData(self, fp: Any, prop: str) -> None:
        return None

    def onChanged(self, vobj: Any, prop: str) -> None:
        if prop == "Visibility" and self.Object is not None:
            _set_children_visibility(vobj, bool(getattr(vobj, "Visibility", True)))

    def setEdit(self, vobj: Any, mode: int) -> bool:
        return False

    def unsetEdit(self, vobj: Any, mode: int) -> None:
        return None

    def dumps(self) -> None:
        return None

    def loads(self, state: Any) -> None:
        return None

    def __getstate__(self) -> None:
        return None

    def __setstate__(self, state: Any) -> None:
        return None


class FcamJobViewProvider(_BaseViewProvider):
    _default_icon = "fcam_job"

    def __init__(self, vobj: Any | None = None):
        super().__init__(vobj, icon="fcam_job")

    def onDelete(self, vobj: Any, *_subelements: Any) -> bool:  # noqa: N802
        # Apagar o contêiner apaga tudo o que é dele (não deixa WCS/ferramentas soltos na raiz).
        try:
            if self.Object is not None:
                delete_owned_objects(self.Object)
        except Exception:
            import traceback
            traceback.print_exc()
        return True

    def attach(self, vobj: Any) -> None:
        super().attach(vobj)
        try:
            normalize_operation_setups(self.Object)
        except Exception:
            pass
        try:
            from . import viewport as _vp
            _vp.schedule_orphan_preview_cleanup(getattr(self.Object, "Document", None))
        except Exception:
            pass

    def claimChildren(self) -> list[Any]:
        group = list(getattr(self.Object, "Group", None) or [])
        # As pastas de ferramentas pertencem visualmente aos seus setups e as
        # prévias de trajetória às suas operações; não aparecem soltas na raiz
        # do trabalho CAM (são exibidas dentro de cada setup/operação).
        owned: set[str] = set()
        setups: list[Any] = []
        for o in group:
            tools_group = getattr(o, "ToolsGroup", None)
            if tools_group is not None:
                owned.add(tools_group.Name)
            for _attr in ("PreviewGroup", "BoundaryGroup"):
                preview_group = getattr(o, _attr, None)
                if preview_group is not None:
                    owned.add(preview_group.Name)
            if hasattr(o, "StockLength") and hasattr(o, "StockType"):
                setups.append(o)
                wcs = getattr(o, "WCSObject", None)
                if wcs is not None:
                    owned.add(wcs.Name)
        for o in group:
            if hasattr(o, "Kind") and hasattr(o, "ParametersJson"):
                setup_ref = getattr(o, "Setup", None)
                if setup_ref is not None and setup_ref in setups:
                    owned.add(o.Name)
            elif _is_folder(o):
                setup_ref = _folder_setup(o, group)
                if setup_ref is not None and setup_ref in setups:
                    owned.add(o.Name)
        return [o for o in group if o.Name not in owned]

    # Menu de contexto do trabalho: pós-processar programa inteiro ou operações selecionadas.
    def setupContextMenu(self, vobj: Any, menu: Any) -> bool:  # noqa: N802
        if _skip_menu_in_3d(getattr(self, "Object", None)):
            return False
        try:
            for action in list(menu.actions()):
                menu.removeAction(action)
        except Exception:
            pass
        post_all = menu.addAction("Pós-processar programa inteiro…")
        post_all.triggered.connect(lambda _checked=False: self._post_operations(False))
        post_sel = menu.addAction("Pós-processar operações selecionadas…")
        post_sel.triggered.connect(lambda _checked=False: self._post_operations(True))
        sheet_action = menu.addAction("Gerar folha de setup (HTML)…")
        sheet_action.triggered.connect(lambda _checked=False: self._generate_setup_sheet())
        folder_action = menu.addAction("Nova pasta de operações…")
        folder_action.triggered.connect(lambda _checked=False: self._create_folder_ui())
        menu.addSeparator()
        try:
            from PySide6 import QtGui as _QtGui
        except ImportError:  # pragma: no cover
            from PySide2 import QtGui as _QtGui  # type: ignore
        delete = menu.addAction(_QtGui.QIcon(icon_path("status_error")), "Excluir trabalho CAM")
        delete.setShortcut(_QtGui.QKeySequence("Delete"))
        delete.triggered.connect(lambda _checked=False: self._delete_job_ui())
        _keep_only_fcam_actions(menu)
        return True

    def _delete_job_ui(self) -> None:
        """Exclui o trabalho e tudo o que está dentro (setups, WCS, ferramentas, operações)."""
        job = self.Object
        if job is None:
            return
        try:
            from PySide6 import QtWidgets
        except ImportError:  # pragma: no cover
            from PySide2 import QtWidgets  # type: ignore
        n = len(owned_objects(job))
        ans = _uimsg.question(
            None, "Excluir trabalho CAM",
            f"Excluir \"{job.Label}\" e tudo o que está dentro ({n} objeto(s): setups, WCS, "
            "ferramentas e operações)?\nA peça (modelo) não é apagada. Dá para desfazer com Ctrl+Z.")
        if ans != QtWidgets.QMessageBox.Yes:
            return
        try:
            import FreeCADGui as Gui  # type: ignore
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(job)
            Gui.runCommand("Std_Delete", 0)
        except Exception:
            pass

    def _create_folder_ui(self) -> Any | None:
        if self.Object is None:
            return None
        try:
            from PySide6 import QtWidgets
        except ImportError:  # pragma: no cover
            from PySide2 import QtWidgets  # type: ignore
        name, ok = _uimsg.get_text(None, "Nova pasta de operações", "Nome da pasta:", text="Pasta de operações")
        if not ok or not str(name or "").strip():
            return None
        try:
            return create_folder(self.Object.Document, self.Object, str(name).strip())
        except Exception as exc:
            _uimsg.warning(None, "Não foi possível criar a pasta", str(exc))
            return None

    def _generate_setup_sheet(self) -> bool:
        if self.Object is None:
            return False
        try:
            from PySide6 import QtWidgets
        except ImportError:  # pragma: no cover
            from PySide2 import QtWidgets  # type: ignore
        from .setup_sheet import write_setup_sheet
        job = self.Object
        base = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(getattr(job, "Label", "setup")))
        path, _filt = QtWidgets.QFileDialog.getSaveFileName(
            None, "Salvar folha de setup", f"{base}_setup.html", "HTML (*.html *.htm)"
        )
        if not path:
            return False
        try:
            write_setup_sheet(job, path)
        except Exception as exc:
            _uimsg.warning(None, "Não foi possível gerar a folha de setup", str(exc))
            return False
        try:
            import FreeCADGui as Gui

            window = Gui.getMainWindow()
            if window is not None and window.statusBar() is not None:
                window.statusBar().showMessage(f"Folha de setup salva em {path}.", 8000)
        except Exception:
            pass
        return True

    def _post_operations(self, selected_only: bool) -> bool:
        if self.Object is None:
            return False
        try:
            from PySide6 import QtWidgets
            from .post import PostError, fanuc_program, write_program
            from .post_dialog import PostDialog
        except ImportError:  # pragma: no cover
            from PySide2 import QtWidgets  # type: ignore
            from .post import PostError, fanuc_program, write_program
            from .post_dialog import PostDialog
        job = self.Object
        if selected_only:
            ops = selected_job_operations(job)
            if not ops:
                _uimsg.information(
                    None,
                    "Pós-processar operações selecionadas",
                    "Selecione uma ou mais operações na árvore (Ctrl+clique) e use novamente "
                    "Trabalho CAM → Pós-processar operações selecionadas…",
                )
                return False
            default_name = "operacoes_selecionadas.nc"
        else:
            ops = job_operations(job)
            if not ops:
                _uimsg.information(
                    None, "Pós-processar programa inteiro",
                    "O trabalho CAM ainda não tem operações para pós-processar.",
                )
                return False
            base = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(job.Label or "programa"))
            default_name = f"{base}.nc"
        active_ops = [o for o in ops if not getattr(o, "Suppressed", False)]
        if not active_ops:
            _uimsg.information(
                None, "Pós-processar", "Todas as operações selecionadas estão suprimidas."
            )
            return False
        dlg = PostDialog(None, job=job, setup=getattr(active_ops[0], "Setup", None)
                         or getattr(job, "ActiveSetup", None))
        if dlg.exec_() != QtWidgets.QDialog.Accepted:
            return False
        post_opts = dlg.values()
        try:
            # Valida todas as operações antes de pedir o caminho do arquivo.
            fanuc_program(ops, job=job, **post_opts)
        except PostError as exc:
            _uimsg.warning(None, "Não foi possível pós-processar", str(exc))
            return False
        except Exception as exc:
            _uimsg.warning(None, "Não foi possível pós-processar", str(exc))
            return False
        try:
            from . import post_profiles as _pp
            _ext = _pp.file_extension(_pp.profile_for_setup(getattr(ops[0], "Setup", None)))
            if _ext != ".nc" and str(default_name).endswith(".nc"):
                default_name = str(default_name)[:-3] + _ext
        except Exception:
            pass
        path, _filt = QtWidgets.QFileDialog.getSaveFileName(
            None, "Salvar programa CNC", default_name,
            "Programa CNC (*.nc *.tap *.gcode *.h *.mpf);;Todos os arquivos (*)",
        )
        if not path:
            return False
        try:
            write_program(ops, path, job=job, **post_opts)
            try:
                from .cutting_data import record_program_usage
                record_program_usage(ops, path)
            except Exception:
                pass
        except Exception as exc:
            _uimsg.warning(None, "Não foi possível salvar o G-code", str(exc))
            return False
        try:
            import FreeCADGui as Gui

            window = Gui.getMainWindow()
            if window is not None and window.statusBar() is not None:
                window.statusBar().showMessage(
                    f"{len(ops)} operação(ões) pós-processada(s) em {path}.", 8000
                )
        except Exception:
            pass
        return True


class FcamFolderViewProvider(_BaseViewProvider):
    _default_icon = "fcam_tools_folder"

    def __init__(self, vobj: Any | None = None):
        super().__init__(vobj, icon="fcam_tools_folder")

    def claimChildren(self) -> list[Any]:
        return list(getattr(self.Object, "Group", None) or [])

    # Arrastar operações de uma pasta para reordenar o programa.
    def canDragObjects(self, *_args: Any) -> bool:
        return True

    def canDragObject(self, *args: Any) -> bool:
        obj = _dragged_operation_from_args(args)
        folder = self.Object
        return bool(
            obj is not None
            and folder is not None
            and obj in (getattr(folder, "Group", None) or [])
        )

    def dragObject(self, *_args: Any) -> None:
        # A reordenação é aplicada pelo destino no drop.
        return None


class FcamToolsGroupViewProvider(_BaseViewProvider):
    _default_icon = "fcam_tools_folder"

    def __init__(self, vobj: Any | None = None):
        super().__init__(vobj, icon="fcam_tools_folder")


class FcamToolViewProvider(_BaseViewProvider):
    _default_icon = "fcam_tool"

    def __init__(self, vobj: Any | None = None):
        super().__init__(vobj, icon="fcam_tool")

    def _open_editor(self) -> bool:
        if self.Object is None:
            return False
        try:
            from .tool_editor import edit_tool

            return bool(edit_tool(self.Object))
        except Exception:
            import traceback

            traceback.print_exc()
            return False

    def setEdit(self, vobj: Any, mode: int) -> bool:  # noqa: N802
        return self._open_editor()

    def doubleClicked(self, vobj: Any) -> bool:
        return self._open_editor()

    def _refresh_icon(self) -> None:
        obj = getattr(self, "Object", None)
        data = _loads(getattr(obj, "Definition", "") if obj is not None else "", {})
        if isinstance(data, dict):
            self._icon = models.tool_icon_name(data)

    def attach(self, vobj: Any) -> None:
        super().attach(vobj)
        self._refresh_icon()
        try:
            from . import tool_preview
            tool_preview.install()
        except Exception:
            pass

    def onChanged(self, vobj: Any, prop: str) -> None:
        if prop == "Visibility" and not bool(getattr(vobj, "Visibility", True)):
            try:
                from . import tool_preview
                tool_preview.clear()
            except Exception:
                pass

    def updateData(self, fp: Any, prop: str) -> None:
        if prop in ("Definition", "ToolType"):
            self._refresh_icon()

    def getIcon(self) -> str:
        try:
            self._refresh_icon()
        except Exception:
            pass
        return icon_path(str(getattr(self, "_icon", None) or self._default_icon))


class FcamWCSViewProvider(_BaseViewProvider):
    _default_icon = "fcam_wcs"

    def __init__(self, vobj: Any | None = None):
        super().__init__(vobj, icon="fcam_wcs")

    def getToolTip(self) -> str:
        obj = getattr(self, "Object", None)
        if obj is None:
            return ""
        try:
            o = obj.Origin
            origin = f"({float(o.x):.2f}, {float(o.y):.2f}, {float(o.z):.2f})"
        except Exception:
            origin = "(0, 0, 0)"
        rot = getattr(obj, "Rotation", None)
        try:
            e = rot.toEuler() if rot is not None else (0.0, 0.0, 0.0)
            rot_txt = f"rot X {float(e[2]):.1f}° Y {float(e[1]):.1f}° Z {float(e[0]):.1f}°"
        except Exception:
            rot_txt = ""
        name = str(getattr(obj, "WCSName", "G54") or "G54")
        return f"{name} — origem {origin} · {rot_txt} (duplo clique para editar o WCS)"

    def _open_editor(self) -> bool:
        if self.Object is None:
            return False
        try:
            wcs = self.Object
            setup = wcs_owner_setup(wcs)
            if setup is None:
                name = str(getattr(wcs, "SetupName", "") or "")
                doc = getattr(wcs, "Document", None)
                if name and doc is not None:
                    setup = doc.getObject(name)
            if setup is None:
                return False
            # Duplo clique no WCS abre o editor do próprio WCS (estilo Fusion), não o Setup.
            from .wcs_editor import edit_wcs
            return bool(edit_wcs(setup))
        except Exception:
            import traceback
            traceback.print_exc()
            return False

    def setEdit(self, vobj: Any, mode: int) -> bool:  # noqa: N802
        return self._open_editor()

    def doubleClicked(self, vobj: Any) -> bool:
        return self._open_editor()

    def onChanged(self, vobj: Any, prop: str) -> None:
        if prop in ("Visibility", "Origin", "Rotation", "WCSName"):
            try:
                from . import wcs_overlay
                setup = wcs_owner_setup(self.Object)
                if bool(getattr(vobj, "Visibility", True)):
                    wcs_overlay.show_wcs(setup)
                else:
                    wcs_overlay.hide_wcs(setup)
            except Exception:
                pass


class FcamSetupViewProvider(_BaseViewProvider):
    _default_icon = "fcam_setup"

    def __init__(self, vobj: Any | None = None):
        super().__init__(vobj, icon="fcam_setup")

    def onDelete(self, vobj: Any, *_subelements: Any) -> bool:  # noqa: N802
        # Apagar o contêiner apaga tudo o que é dele (não deixa WCS/ferramentas soltos na raiz).
        try:
            if self.Object is not None:
                try:
                    from . import wcs_overlay
                    wcs_overlay.hide_wcs(self.Object)
                except Exception:
                    pass
                delete_owned_objects(self.Object)
        except Exception:
            import traceback
            traceback.print_exc()
        return True

    def attach(self, vobj: Any) -> None:
        super().attach(vobj)
        try:
            ensure_setup_wcs(getattr(self.Object, "Document", None), self.Object)
        except Exception:
            pass
        try:
            from . import wcs_overlay
            wcs_overlay.show_wcs(self.Object)
        except Exception:
            pass

    def onChanged(self, vobj: Any, prop: str) -> None:
        if prop == "Visibility" and self.Object is not None:
            try:
                from . import wcs_overlay
                if bool(getattr(vobj, "Visibility", True)):
                    wcs_overlay.show_wcs(self.Object)
                else:
                    wcs_overlay.hide_wcs(self.Object)
            except Exception:
                pass

    # Arrastar operações para reordenar o programa (estilo Fusion).
    def canDragObjects(self, *_args: Any) -> bool:
        return True

    def canDragObject(self, *args: Any) -> bool:
        obj = _dragged_operation_from_args(args)
        setup = self.Object
        if obj is None or setup is None or not _is_operation(obj):
            return False
        return getattr(obj, "Setup", None) is setup

    def dragObject(self, *_args: Any) -> None:
        # A reordenação acontece no dropObjectEx do destino.
        return None

    def canDropObjects(self, *_args: Any) -> bool:
        # Soltar no Setup: o FreeCAD barra com "Dependency loop" (a operação
        # depende do Setup) antes de chamar o FCam. Para ir ao começo, solte na
        # metade de cima da primeira operação ou use "Mover para o início".
        return False

    def canDropObject(self, *_args: Any) -> bool:
        return False

    def canDropObjectEx(self, *_args: Any) -> bool:
        return False

    def claimChildren(self) -> list[Any]:
        children: list[Any] = []
        setup = self.Object
        wcs = getattr(setup, "WCSObject", None)
        if wcs is not None:
            children.append(wcs)
        tools_group = getattr(setup, "ToolsGroup", None)
        if tools_group is not None:
            children.append(tools_group)
        job = None
        for parent in getattr(setup, "InList", []) or []:
            if hasattr(parent, "ActiveSetup") and hasattr(parent, "Group"):
                job = parent
                break
        if job is not None:
            for o in getattr(job, "Group", []) or []:
                if _is_folder(o) and _folder_setup(o, job) is setup:
                    children.append(o)
            for o in getattr(job, "Group", []) or []:
                if (hasattr(o, "Kind") and hasattr(o, "ParametersJson")
                        and getattr(o, "Setup", None) is setup):
                    children.append(o)
        return children

    def getToolTip(self) -> str:
        obj = getattr(self, "Object", None)
        if obj is None:
            return ""
        text = f"{getattr(obj, 'Label', 'Setup')} — Setup {getattr(obj, 'OperationType', '')}"
        try:
            if is_active_setup(obj):
                text += " · ATIVO"
        except Exception:
            pass
        try:
            from .times import estimate_setup_time, format_duration
            est = estimate_setup_time(obj)
            text += f" · tempo est. {format_duration(est['seconds'])}"
        except Exception:
            pass
        return text

    def _open_editor(self) -> bool:
        if self.Object is None:
            return False
        try:
            from .setup_editor import edit_setup

            return bool(edit_setup(self.Object))
        except Exception:
            import traceback

            traceback.print_exc()
            return False

    def setEdit(self, vobj: Any, mode: int) -> bool:  # noqa: N802
        return self._open_editor()

    def doubleClicked(self, vobj: Any) -> bool:
        # FreeCAD 26.x chama doubleClicked() no duplo clique da árvore;
        # versões anteriores chamam setEdit(vobj, 0). Ambos abrem o painel.
        return self._open_editor()

    def getIcon(self) -> str:
        obj = getattr(self, "Object", None)
        try:
            if obj is not None and is_active_setup(obj):
                return icon_path("fcam_setup_active")
        except Exception:
            pass
        return icon_path("fcam_setup")

    def setupContextMenu(self, vobj: Any, menu: Any) -> bool:  # noqa: N802
        if _skip_menu_in_3d(getattr(self, "Object", None)):
            return False
        try:
            from PySide6 import QtGui
        except ImportError:  # pragma: no cover
            from PySide2 import QtGui  # type: ignore
        setup = self.Object
        active = setup is not None and is_active_setup(setup)
        act = menu.addAction(QtGui.QIcon(icon_path("fcam_setup_active")),
                             "Setup ativo" if active else "Ativar setup")
        act.setCheckable(True)
        act.setChecked(active)
        act.setEnabled(not active)
        act.triggered.connect(lambda _checked=False: set_active_setup(self.Object))
        edit = menu.addAction(QtGui.QIcon(icon_path("fcam_setup")), "Editar setup")
        edit.triggered.connect(lambda _checked=False: self._open_editor())
        menu.addSeparator()
        delete = menu.addAction(QtGui.QIcon(icon_path("status_error")), "Excluir setup")
        delete.setShortcut(QtGui.QKeySequence("Delete"))
        delete.triggered.connect(lambda _checked=False: self._delete_native())
        _keep_only_fcam_actions(menu)
        return True

    def _delete_native(self) -> None:
        """Exclusão padrão do FreeCAD (mesmo comportamento da tecla Del)."""
        try:
            import FreeCADGui as Gui  # type: ignore
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(self.Object)
            Gui.runCommand("Std_Delete", 0)
        except Exception:
            pass


class FcamOperationViewProvider(_BaseViewProvider):
    _default_icon = "fcam_operation"

    def __init__(self, vobj: Any | None = None):
        super().__init__(vobj, icon="fcam_operation")

    def _status_icon(self) -> str:
        obj = getattr(self, "Object", None)
        status = getattr(obj, "Status", "Rascunho") if obj is not None else "Rascunho"
        if status == "Erro":
            return "status_error"
        if getattr(obj, "Suppressed", False):
            return "status_warning"
        if status == "Desatualizada":
            return "status_stale"
        if status == "Gerada":
            from .op_state import warning_count
            return "status_warning" if warning_count(obj) > 0 else "status_ok"
        return operations.op_icon_name(getattr(obj, "Kind", "") if obj is not None else "")

    def attach(self, vobj: Any) -> None:
        super().attach(vobj)

    def getIcon(self) -> str:
        # Estilo Fusion: ícone do tipo da operação + selo de estado no canto.
        try:
            obj = getattr(self, "Object", None)
            kind_icon = operations.op_icon_name(getattr(obj, "Kind", "") if obj is not None else "")
            status = self._status_icon()
            badge = status if status.startswith("status_") else None
            from .icons import badged_icon_path
            path = badged_icon_path(kind_icon, badge)
            if path:
                return path
        except Exception:
            pass
        try:
            return icon_path(self._status_icon())
        except Exception:
            return icon_path(str(getattr(self, "_icon", None) or self._default_icon))

    def getToolTip(self) -> str:
        obj = self.Object
        if obj is None:
            return ""
        status = str(getattr(obj, "Status", "Rascunho") or "Rascunho")
        message = str(getattr(obj, "StatusMessage", "") or "")
        text = f"{getattr(obj, 'Label', 'Operação')} — {operations.op_type_label(getattr(obj, 'Kind', ''))} · {status}"
        if status == "Gerada":
            from .op_state import warning_count
            n_warn = warning_count(obj)
            if n_warn:
                text += f" com {n_warn} aviso(s)"
        try:
            from .times import estimate_operation_time, format_duration
            est = estimate_operation_time(obj)
            if float(est.get("seconds", 0.0) or 0.0) > 0.0:
                text += f" · tempo est. {format_duration(est['seconds'])}"
        except Exception:
            pass
        if getattr(obj, "Suppressed", False):
            text += " · SUPRIMIDA"
        if message:
            text += f": {message}"
        return text

    def claimChildren(self) -> list[Any]:
        if self.Object is None:
            return []
        out = []
        for attr in ("PreviewGroup", "BoundaryGroup"):
            child = getattr(self.Object, attr, None)
            if child is not None:
                out.append(child)
        return out

    # Reordenar o programa arrastando uma operação sobre outra.
    def canDropObjects(self, *_args: Any) -> bool:
        return True

    def canDropObject(self, *args: Any) -> bool:
        return _can_reorder_drop(self.Object, _dragged_operation_from_args(args))

    def canDropObjectEx(self, *args: Any) -> bool:
        return _can_reorder_drop(self.Object, _dragged_operation_from_args(args))

    def dropObject(self, *args: Any) -> None:
        _drop_operation_onto(self.Object, args)

    def dropObjectEx(self, *args: Any) -> str:
        _drop_operation_onto(self.Object, args)
        return ""

    def _open_editor(self) -> bool:
        if self.Object is None:
            return False
        try:
            from .operation_editor import edit_operation

            return bool(edit_operation(self.Object))
        except Exception:
            import traceback

            traceback.print_exc()
            return False

    def setEdit(self, vobj: Any, mode: int) -> bool:  # noqa: N802
        return self._open_editor()

    def doubleClicked(self, vobj: Any) -> bool:
        # FreeCAD 26.x chama doubleClicked() no duplo clique da árvore.
        return self._open_editor()

    def updateData(self, fp: Any, prop: str) -> None:
        # Atualiza o ícone (tipo + selo de estado) na árvore quando o estado muda.
        if prop in ("Status", "Suppressed", "Kind"):
            try:
                vobj = getattr(fp, "ViewObject", None)
                if vobj is not None:
                    vobj.signalChangeIcon()
            except Exception:
                pass
        return None

    def detach(self, vobj: Any) -> None:
        try:
            obj = self.Object
            if obj is not None:
                from . import viewport as _vp
                _vp.clear_toolpath(obj)
        except Exception:
            pass

    def onDelete(self, vobj: Any, *_subelements: Any) -> bool:  # FreeCAD: (vobj, subelements)
        # Precisa devolver True: None/False faz o FreeCAD recusar a exclusão.
        try:
            obj = self.Object
            if obj is not None:
                from . import viewport as _vp
                _vp.clear_toolpath(obj)
                try:
                    from .boundary_items import remove_boundary_folder
                    remove_boundary_folder(obj)
                except Exception:
                    pass
                doc = getattr(obj, "Document", None)
                if doc is not None:
                    _vp.schedule_orphan_preview_cleanup(doc)
                refresh_setup_tree(getattr(obj, "Setup", None))
        except Exception:
            pass
        return True

    def onChanged(self, vobj: Any, prop: str) -> None:
        # O olho da operação na árvore mostra/oculta diretamente a Trajetória.
        if prop == "Visibility" and self.Object is not None:
            try:
                from . import viewport as viewport_preview

                viewport_preview.set_preview_visibility(self.Object, bool(getattr(vobj, "Visibility", True)))
            except Exception:
                pass

    # Menu de contexto na árvore: editar, duplicar (Ctrl+D), regenerar, excluir.
    def setupContextMenu(self, vobj: Any, menu: Any) -> bool:  # noqa: N802
        if _skip_menu_in_3d(getattr(self, "Object", None)):
            return False
        try:
            from PySide6 import QtGui, QtWidgets
        except ImportError:  # pragma: no cover
            from PySide2 import QtGui, QtWidgets  # type: ignore
        try:
            for action in list(menu.actions()):
                menu.removeAction(action)
        except Exception:
            pass
        def _icon(name: str) -> Any:
            try:
                return QtGui.QIcon(icon_path(name))
            except Exception:
                return QtGui.QIcon()

        def _run(cmd: str) -> None:
            try:
                import FreeCADGui as _Gui
                _Gui.Selection.clearSelection()
                _Gui.Selection.addSelection(self.Object)
                _Gui.runCommand(cmd, 0)
            except Exception:
                pass

        # Bloco 1 (Fusion): Editar · Gerar · Simular · Pós-processar
        edit_action = menu.addAction(_icon("fcam_operation"), "Editar operação")
        edit_action.setShortcut(QtGui.QKeySequence("Ctrl+E"))
        edit_action.triggered.connect(lambda _checked=False: self._open_editor())
        regen_action = menu.addAction(_icon("status_ok"), "Regenerar trajetória")
        regen_action.triggered.connect(lambda _checked=False: self._regenerate_operation())
        sim_action = menu.addAction(_icon("simulate"), "Simular")
        sim_action.triggered.connect(lambda _checked=False: _run("Fcam_Simulate"))
        post_action = menu.addAction(_icon("tools_export"), "Pós-processar…")
        post_action.triggered.connect(lambda _checked=False: _run("Fcam_PostFanuc"))
        menu.addSeparator()
        # Bloco 2: Duplicar · Derivar · Mover
        dup_action = menu.addAction("Duplicar operação")
        dup_action.setShortcut(QtGui.QKeySequence("Ctrl+D"))
        dup_action.triggered.connect(lambda _checked=False: self._duplicate_operation())
        # Derived Operations (Fusion): outra estratégia da mesma família mantendo parâmetros.
        try:
            current_kind = str(getattr(self.Object, "Kind", "") or "")
            family = operations.op_family(current_kind)
            derive_menu = None
            for kind_key, spec in operations.OP_TYPES.items():
                if (kind_key == current_kind or operations.op_family(kind_key) != family
                        or not operations.is_implemented(kind_key)):
                    continue
                if derive_menu is None:
                    derive_menu = menu.addMenu("Derivar como")
                act = derive_menu.addAction(str(spec.get("label", kind_key)))
                act.triggered.connect(
                    lambda _checked=False, k=kind_key: self._derive_operation(k)
                )
        except Exception:
            pass
        # Reordenar operação entre as irmãs do mesmo Setup.
        try:
            up_action = menu.addAction("Mover para cima")
            up_action.triggered.connect(lambda _checked=False: self._move_order(-1))
            down_action = menu.addAction("Mover para baixo")
            down_action.triggered.connect(lambda _checked=False: self._move_order(1))
            start_action = menu.addAction("Mover para o início do programa")
            start_action.triggered.connect(lambda _checked=False: self._move_to_edge(False))
            end_action = menu.addAction("Mover para o fim do programa")
            end_action.triggered.connect(lambda _checked=False: self._move_to_edge(True))
        except Exception:
            pass
        # E4: mover para outro Setup compatível do mesmo trabalho.
        candidates: list[Any] = []
        try:
            obj = self.Object
            job = next((o for o in getattr(obj, "InList", []) if _is_job(o)), None) or find_job(obj.Document)
            if job is not None:
                family = operations.op_family(str(getattr(obj, "Kind", "") or ""))
                current = getattr(obj, "Setup", None)
                candidates = [s for s in compatible_setups(job, family) if s is not current]
        except Exception:
            candidates = []
        if candidates:
            move_menu = menu.addMenu("Mover para setup")
            for target in candidates:
                act = move_menu.addAction(str(getattr(target, "Label", "Setup")))
                act.triggered.connect(
                    lambda _checked=False, s=target: self._move_operation_to_setup(s)
                )
        try:
            obj = self.Object
            job = next((o for o in getattr(obj, "InList", []) if _is_job(o)), None) or find_job(obj.Document)
            folders = [o for o in getattr(job, "Group", []) if _is_folder(o)] if job is not None else []
            if folders:
                folder_menu = menu.addMenu("Mover para pasta")
                for folder in folders:
                    act = folder_menu.addAction(str(getattr(folder, "Label", "Pasta")))
                    act.triggered.connect(
                        lambda _checked=False, f=folder: move_operation_to_folder(self.Object, f)
                    )
        except Exception:
            pass
        menu.addSeparator()
        # Bloco 3: Suprimir · Log
        suppressed = bool(getattr(self.Object, "Suppressed", False)) if self.Object is not None else False
        sup_action = menu.addAction(_icon("status_warning"),
                                    "Reativar operação" if suppressed else "Suprimir operação")
        sup_action.triggered.connect(lambda _checked=False: self._toggle_suppressed())
        log_action = menu.addAction("Ver log / avisos…")
        log_action.triggered.connect(lambda _checked=False: self._show_operation_log())
        menu.addSeparator()
        delete_action = menu.addAction(_icon("status_error"), "Excluir operação")
        delete_action.setShortcut(QtGui.QKeySequence("Delete"))
        delete_action.triggered.connect(lambda _checked=False: self._delete_operation())
        _keep_only_fcam_actions(menu)
        return True

    def _derive_operation(self, kind: str) -> bool:
        if self.Object is None:
            return False
        try:
            derive_operation(self.Object.Document, self.Object, str(kind))
            return True
        except Exception as exc:
            try:
                import FreeCAD as App
                App.Console.PrintWarning(f"Fcam: não foi possível derivar a operação: {exc}\n")
                _uimsg.warning(None, "Derivar operação", str(exc))
            except Exception:
                pass
            return False

    def _move_to_edge(self, to_end: bool) -> bool:
        if self.Object is None:
            return False
        return move_operation_to_program_edge(self.Object, to_end=bool(to_end))

    def _move_order(self, delta: int) -> bool:
        if self.Object is None:
            return False
        ok = move_operation_order(self.Object, int(delta))
        if ok:
            try:
                doc = self.Object.Document
                for obj in doc.Objects:
                    vo = getattr(obj, "ViewObject", None)
                    if vo is not None:
                        try:
                            vo.update()
                        except Exception:
                            pass
            except Exception:
                pass
        return ok

    def _operation_log_text(self) -> str:
        obj = self.Object
        if obj is None:
            return ""
        lines = [
            f"Operação: {getattr(obj, 'Label', '')}",
            f"Tipo: {operations.op_type_label(str(getattr(obj, 'Kind', '') or ''))}",
            f"Estado: {getattr(obj, 'Status', 'Rascunho')}",
            f"Mensagem: {getattr(obj, 'StatusMessage', '') or '(sem mensagem)'}",
        ]
        try:
            data = _loads(str(getattr(obj, "ToolpathJson", "[]") or "[]"), {})
            if isinstance(data, dict):
                warns = list(data.get("warnings") or [])
                if warns:
                    lines.append("\nAvisos da trajetória:")
                    lines.extend(f"• {w}" for w in warns)
                lc = data.get("link_counts")
                if isinstance(lc, dict) and lc:
                    lines.append("Ligações: " + ", ".join(f"{k}={v}" for k, v in lc.items()))
                if data.get("retract_policy_reason"):
                    lines.append(f"Retração: {data.get('retract_policy_reason')}")
        except Exception:
            pass
        return "\n".join(lines)

    def _show_operation_log(self) -> bool:
        if self.Object is None:
            return False
        try:
            from PySide6 import QtWidgets
        except ImportError:  # pragma: no cover
            from PySide2 import QtWidgets  # type: ignore
        if QtWidgets.QApplication.instance() is None:
            return False
        _uimsg.information(
            None, f"FCam — Log de {getattr(self.Object, 'Label', 'operação')}",
            self._operation_log_text(),
        )
        return True

    def _toggle_suppressed(self) -> bool:
        if self.Object is None:
            return False
        ok = set_operation_suppressed(self.Object, not bool(getattr(self.Object, "Suppressed", False)))
        try:
            if ok and hasattr(self.Object, "ViewObject"):
                self.Object.ViewObject.update()
        except Exception:
            pass
        return ok

    def _duplicate_operation(self) -> bool:
        if self.Object is None:
            return False
        try:
            duplicate_operation(self.Object.Document, self.Object)
            return True
        except Exception as exc:
            try:
                import FreeCAD as App

                App.Console.PrintWarning(f"Fcam: não foi possível duplicar a operação: {exc}\n")
            except Exception:
                pass
            return False

    def _regenerate_operation(self) -> bool:
        if self.Object is None:
            return False
        try:
            regenerate_with_progress(self.Object)
            return True
        except Exception as exc:
            try:
                import FreeCAD as App

                App.Console.PrintWarning(f"Fcam: não foi possível regenerar a operação: {exc}\n")
            except Exception:
                pass
            return False

    def _move_operation_to_setup(self, setup: Any) -> bool:
        if self.Object is None:
            return False
        try:
            res = move_operation_to_setup(self.Object, setup)
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        if not res.get("ok"):
            msg = str(res.get("error", "Não foi possível mover a operação."))
            try:
                import FreeCAD as App

                App.Console.PrintWarning(f"Fcam: {msg}\n")
            except Exception:
                pass
            try:
                from PySide6 import QtWidgets

                _uimsg.warning(
                    None, "Mover operação para Setup",
                    f"{msg}\n\nA operação continua no Setup de destino para correção ou volte a movê-la.",
                )
            except Exception:
                pass
            return False
        return True

    def _delete_operation(self) -> bool:
        if self.Object is None:
            return False
        try:
            return delete_operation(self.Object)
        except Exception:
            return False


# ---------------------------------------------------------------------------
# API de criação (testável sem GUI)
# ---------------------------------------------------------------------------

def _is_job(obj: Any) -> bool:
    if not (hasattr(obj, "ActiveSetup") and hasattr(obj, "Group")):
        return False
    return getattr(obj, "TypeId", "") in ("App::DocumentObjectGroupPython", "App::DocumentObjectGroup")


# ---------------------------------------------------------------------------
# Exclusão em cascata: apagar um Setup/Trabalho apaga tudo o que é dele.
def _group_descendants(obj: Any, out: list[Any]) -> None:
    for child in list(getattr(obj, "Group", None) or []):
        if child not in out:
            out.append(child)
            _group_descendants(child, out)


def owned_objects(container: Any) -> list[Any]:
    """Objetos FCam pertencentes a um Setup ou Trabalho CAM (sem o próprio)."""
    out: list[Any] = []
    if container is None:
        return out
    if _is_setup(container):
        job = None
        for parent in getattr(container, "InList", []) or []:
            if hasattr(parent, "ActiveSetup") and hasattr(parent, "Group"):
                job = parent
                break
        for attr in ("WCSObject", "ToolsGroup"):
            o = getattr(container, attr, None)
            if o is not None and o not in out:
                out.append(o)
                _group_descendants(o, out)
        for o in list(getattr(job, "Group", []) or []) if job is not None else []:
            if (_is_operation(o) and getattr(o, "Setup", None) is container) or (
                    _is_folder(o) and _folder_setup(o, job) is container):
                if o not in out:
                    out.append(o)
                    _group_descendants(o, out)
    else:
        _group_descendants(container, out)
        for o in list(out):
            for attr in ("WCSObject", "ToolsGroup"):
                extra = getattr(o, attr, None)
                if extra is not None and extra not in out:
                    out.append(extra)
                    _group_descendants(extra, out)
    for o in list(out):
        for _attr in ("PreviewGroup", "BoundaryGroup"):
            pg = getattr(o, _attr, None) if _is_operation(o) else None
            if pg is not None and pg not in out:
                out.append(pg)
                _group_descendants(pg, out)
    return out


def delete_owned_objects(container: Any) -> int:
    """Remove do documento tudo o que pertence ao Setup/Trabalho. Devolve a contagem."""
    doc = getattr(container, "Document", None)
    if doc is None:
        return 0
    objs = owned_objects(container)
    for o in objs:
        if _is_operation(o):
            try:
                from . import viewport as _vp
                _vp.clear_toolpath(o)
            except Exception:
                pass
    removed = 0
    # Operações primeiro, depois pastas/ferramentas, por último WCS (de dentro para fora).
    for o in reversed(objs):
        try:
            name = o.Name
            if name != container.Name and doc.getObject(name) is not None:
                doc.removeObject(name)
                removed += 1
        except Exception:
            pass
    return removed


def _is_setup(obj: Any) -> bool:
    return hasattr(obj, "StockLength") and hasattr(obj, "StockType")


def _is_tool(obj: Any) -> bool:
    return hasattr(obj, "Definition") and hasattr(obj, "Number") and hasattr(obj, "ToolName")


def _is_folder(obj: Any) -> bool:
    proxy = getattr(obj, "Proxy", None)
    if proxy is not None and getattr(proxy, "Type", "") == FcamFolder.Type:
        return True
    return bool(getattr(obj, "IsOperationFolder", False)) and hasattr(obj, "Group")


def _folder_setup(folder: Any, job_or_group: Any = None) -> Any:
    """Setup dono de uma pasta: propriedade explícita ou o Setup das operações nela."""
    explicit = getattr(folder, "Setup", None)
    if explicit is not None and hasattr(explicit, "StockLength"):
        return explicit
    for o in getattr(folder, "Group", []) or []:
        if _is_operation(o) and getattr(o, "Setup", None) is not None:
            return o.Setup
    return None


def _is_operation(obj: Any) -> bool:
    return hasattr(obj, "Kind") and hasattr(obj, "ParametersJson")


def normalize_operation_setups(job: Any) -> None:
    """Garante Setup em operações antigas/sem vínculo para aparecerem dentro do Setup."""
    try:
        setups = job_setups(job)
        if not setups:
            return
        ops = job_operations(job)
        active = getattr(job, "ActiveSetup", None)
        for op in ops:
            try:
                if getattr(op, "Setup", None) is not None:
                    continue
                family = operations.op_family(str(getattr(op, "Kind", "") or ""))
                chosen = None
                if active is not None and setup_compatible(active, family):
                    chosen = active
                else:
                    compatible = [s for s in setups if setup_compatible(s, family)]
                    chosen = compatible[0] if compatible else active or setups[0]
                if chosen is not None:
                    op.Setup = chosen
            except Exception:
                continue
        # Atualiza as listas de claimChildren da árvore.
        try:
            doc = getattr(job, "Document", None)
            if doc is not None and App.GuiUp:
                for obj in doc.Objects:
                    vo = getattr(obj, "ViewObject", None)
                    if vo is not None:
                        try:
                            vo.update()
                        except Exception:
                            pass
        except Exception:
            pass
    except Exception:
        pass


def find_job(doc: Any) -> Any | None:
    """Job ativo: o último criado no documento (ordem dos objetos)."""
    jobs = [o for o in doc.Objects if _is_job(o)]
    return jobs[-1] if jobs else None


def ensure_job(doc: Any) -> Any:
    job = find_job(doc)
    if job is None:
        job = create_job(doc)
    return job


def create_job(doc: Any, label: str | None = None) -> Any:
    obj = doc.addObject("App::DocumentObjectGroupPython", "FcamJob")
    FcamJob(obj)
    if label:
        obj.Label = _unique_plain_label(doc, label)
    else:
        # "Trabalho CAM", "Trabalho CAM 2", ...
        used = {o.Label for o in doc.Objects if _is_job(o) and o is not obj}
        obj.Label = "Trabalho CAM" if "Trabalho CAM" not in used else _unique_numbered_label(doc, "Trabalho CAM")
    _attach_view_provider(obj, FcamJobViewProvider())
    doc.recompute()
    return obj


def _job_for(doc: Any, job: Any | None) -> Any:
    if job is None:
        return ensure_job(doc)
    if not _is_job(job):
        raise TypeError("job precisa ser um FcamJob.")
    return job


def _add_setup_via_editor(doc: Any, job: Any, operation_type: str) -> Any | None:
    """Cria o setup pela janela de Setup (invisível) para aplicar TODOS os padrões
    que o usuário salvou no ⋮ (alturas, estoque, pós, unidade, tolerâncias…),
    exatamente como um "Novo setup" confirmado sem mudanças. Sem GUI: None."""
    if not getattr(App, "GuiUp", False):
        return None
    try:
        from PySide6 import QtWidgets  # type: ignore
    except ImportError:  # pragma: no cover
        try:
            from PySide2 import QtWidgets  # type: ignore
        except ImportError:
            return None
    if QtWidgets.QApplication.instance() is None:
        return None
    messages: list[str] = []
    original_warning = QtWidgets.QMessageBox.warning

    def _quiet(*args: Any, **_kw: Any) -> Any:
        messages.append(str(args[2]) if len(args) > 2 else "")
        return QtWidgets.QMessageBox.Ok

    try:
        from .setup_editor import SetupDialog
        QtWidgets.QMessageBox.warning = _quiet  # sem caixas modais num diálogo oculto
        dialog = SetupDialog(doc, job, None, default_operation_type=operation_type,
                             parent=None, freecad_gui=None)
        dialog._on_accept()
        setup = getattr(dialog, "created_setup", None)
        try:
            dialog.deleteLater()
        except Exception:
            pass
        return setup
    except Exception:
        return None
    finally:
        QtWidgets.QMessageBox.warning = original_warning


def add_setup(
    doc: Any,
    job: Any | None = None,
    label: str | None = None,
    *,
    stock: tuple[float, float, float] = (100.0, 100.0, 20.0),
    stock_type: str = "Box",
    wcs_origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
    wcs_name: str = "G54",
    model: Any | None = None,
    machine: str = "",
    fixture: str = "",
    operation_type: str = "Milling",
    post_processor: str = "fanuc",
    apply_user_defaults: bool = False,
) -> Any:
    job = _job_for(doc, job)
    if apply_user_defaults:
        made = _add_setup_via_editor(doc, job, operation_type)
        if made is not None:
            return made
    obj = doc.addObject("App::FeaturePython", "FcamSetup")
    FcamSetup(obj)
    if operation_type not in FcamSetup.OPERATION_TYPES:
        operation_type = "Milling"
    obj.OperationType = operation_type
    if operation_type in ("Turning", "MillTurn"):
        obj.StockMode = "Cylinder"
        obj.StockType = "Cylinder"
    obj.Label = _unique_plain_label(doc, label) if label else _unique_numbered_label(doc, "Setup")
    if stock_type not in FcamSetup.STOCK_TYPES:
        stock_type = "Box"
    obj.StockType = stock_type
    obj.StockLength = float(stock[0])
    obj.StockWidth = float(stock[1])
    obj.StockHeight = float(stock[2])
    obj.WCSOrigin = App.Vector(*[float(v) for v in wcs_origin])
    obj.WCSName = wcs_name
    obj.Machine = machine
    obj.Fixture = fixture
    obj.PostProcessor = str(post_processor or "fanuc")
    if model is not None:
        obj.Model = model
    if apply_user_defaults:
        # Setup criado sem a janela (ex.: primeira operação): usa as alturas
        # salvas pelo usuário no ⋮ do Setup, como a janela faria.
        try:
            from . import user_defaults as _ud
            saved = _ud.stored_setup_heights()
            if saved:
                heights = operation_params.heights_from_setup(obj)
                for key, entry in saved.items():
                    if key in heights:
                        heights[key].update(entry)
                obj.DefaultHeightsJson = operation_params.heights_to_setup_json(heights)
        except Exception:
            pass
    job.addObject(obj)
    job.ActiveSetup = obj
    _attach_view_provider(obj, FcamSetupViewProvider())
    try:
        ensure_setup_wcs(doc, obj)
    except Exception:
        pass
    doc.recompute()
    return obj


def add_tool(doc: Any, tool_data: dict[str, Any], job: Any | None = None, *, source: str = "Biblioteca",
             setup: Any | None = None) -> Any:
    """Cria uma ferramenta no documento dentro da pasta Ferramentas do setup.

    Sem setup explícito, usa o setup ativo do trabalho; se ainda não houver
    setup, cria o Setup 1 padrão para servir de pasta.
    """
    job = _job_for(doc, job)
    tool = models.normalize_tool(tool_data)
    errors = models.validate_tool(tool)
    if errors:
        raise models.ToolValidationError(errors)
    setup_obj = _resolve_setup(job, setup)
    if setup_obj is None:
        setup_obj = add_setup(doc, job, apply_user_defaults=True)
    tools_group = ensure_tools_group(doc, setup_obj, job)
    obj = doc.addObject("App::FeaturePython", "FcamTool")
    FcamTool(obj, tool)
    obj.Label = _unique_plain_label(doc, tool["name"])
    obj.SourceLibrary = source
    tools_group.addObject(obj)
    _attach_view_provider(obj, FcamToolViewProvider())
    if App.GuiUp and getattr(obj, "ViewObject", None) is not None:
        try:
            group_visible = bool(getattr(getattr(tools_group, "ViewObject", None), "Visibility", True))
            obj.ViewObject.Visibility = group_visible
        except Exception:
            pass
    doc.recompute()
    return obj


def _resolve_setup(job: Any, setup: Any | None) -> Any | None:
    if setup is not None:
        return setup
    active = getattr(job, "ActiveSetup", None)
    if active is not None:
        return active
    setups = [o for o in getattr(job, "Group", []) if _is_setup(o)]
    return setups[0] if setups else None


def add_operation(
    doc: Any,
    kind: str = operations.DEFAULT_OPERATION_KIND,
    *,
    job: Any | None = None,
    setup: Any | None = None,
    tool: Any | None = None,
    label: str | None = None,
    parameters: dict[str, Any] | None = None,
) -> Any:
    if not operations.is_valid_kind(kind):
        raise ValueError(f"Tipo de operação desconhecido: {kind!r}")
    job = _job_for(doc, job)
    obj = doc.addObject("App::FeaturePython", "FcamOperation")
    FcamOperation(obj, kind)
    obj.Label = (
        _unique_plain_label(doc, label) if label else _unique_numbered_label(doc, operations.op_type_label(kind))
    )
    setup_obj = _resolve_setup(job, setup)
    if setup_obj is None and setup is None:
        # Uma operação sempre pertence a um setup; cria o primeiro se faltar.
        setup_obj = add_setup(doc, job, apply_user_defaults=True)
    if setup_obj is not None:
        obj.Setup = setup_obj
    if tool is not None:
        obj.Tool = tool
        try:
            job.LastTool = str(getattr(tool, "Name", "") or "")
        except Exception:
            pass
    if parameters:
        obj.Proxy.set_parameters(obj, parameters)
    job.addObject(obj)
    _attach_view_provider(obj, FcamOperationViewProvider())
    refresh_setup_tree(setup_obj)
    doc.recompute()
    return obj


def setup_job(setup: Any) -> Any | None:
    for parent in getattr(setup, "InList", []) or []:
        if hasattr(parent, "ActiveSetup") and hasattr(parent, "Group"):
            return parent
    return None


def is_active_setup(setup: Any) -> bool:
    job = setup_job(setup)
    return job is not None and getattr(job, "ActiveSetup", None) is setup


def refresh_setup_icons(job: Any) -> None:
    """Atualiza o ícone dos setups na árvore (o ativo leva o selo verde)."""
    for o in getattr(job, "Group", []) or []:
        if hasattr(o, "StockLength") and hasattr(o, "StockType"):
            try:
                vo = getattr(o, "ViewObject", None)
                if vo is not None:
                    vo.signalChangeIcon()
            except Exception:
                pass


def set_active_setup(setup: Any) -> bool:
    """Torna o setup ativo no trabalho CAM (como o "Active body" do PartDesign)."""
    job = setup_job(setup)
    if job is None:
        return False
    if getattr(job, "ActiveSetup", None) is not setup:
        job.ActiveSetup = setup
    refresh_setup_icons(job)
    return True


def refresh_setup_tree(*setups: Any) -> None:
    """Faz a árvore reler os filhos dos setups (operações/pastas).

    O setup exibe as operações do trabalho que apontam para ele; a árvore só
    reavalia isso quando o próprio setup muda. Sem este toque, uma operação
    recém-criada (ou movida de setup) aparece solta na raiz do documento."""
    for setup in setups:
        if setup is None:
            continue
        try:
            setup.touch()
        except Exception:
            pass


def job_setups(job: Any) -> list[Any]:
    return [o for o in getattr(job, "Group", []) if _is_setup(o)]


def setup_family(setup: Any) -> str:
    """Família de usinagem compatível com o setup (Milling, Turning ou Wire)."""
    op_type = str(getattr(setup, "OperationType", "Milling") or "Milling")
    if op_type == "Turning":
        return "turning"
    if op_type == "Wire":
        return "wire"
    return "milling"


def setup_compatible(setup: Any, family: str) -> bool:
    if setup is None:
        return False
    op_type = str(getattr(setup, "OperationType", "Milling") or "Milling")
    if family == "turning":
        return op_type in ("Turning", "MillTurn")
    if family == "wire":
        return op_type == "Wire"
    return op_type in ("Milling", "MillTurn")


def compatible_setups(job: Any, family: str) -> list[Any]:
    return [s for s in job_setups(job) if setup_compatible(s, family)]


def operation_is_suppressed(operation: Any) -> bool:
    return bool(getattr(operation, "Suppressed", False))


def set_operation_suppressed(operation: Any, suppressed: bool) -> bool:
    if not _is_operation(operation):
        return False
    operation.Suppressed = bool(suppressed)
    try:
        operation.Document.recompute()
    except Exception:
        pass
    return True


def active_operations(operations_list: list[Any]) -> list[Any]:
    return [o for o in operations_list if not operation_is_suppressed(o)]


def _is_tool_group(obj: Any) -> bool:
    proxy = getattr(obj, "Proxy", None)
    if proxy is not None and getattr(proxy, "Type", "") == FcamToolsGroup.Type:
        return True
    return (
        str(getattr(obj, "TypeId", "")) == "App::DocumentObjectGroupPython"
        and hasattr(obj, "Group")
        and not hasattr(obj, "ActiveSetup")
        and not hasattr(obj, "StockLength")
    )


def job_tools(job: Any) -> list[Any]:
    """Todas as ferramentas do trabalho: nas pastas dos setups e as legadas na raiz."""
    tools: list[Any] = []
    for obj in getattr(job, "Group", []):
        if _is_tool(obj):
            tools.append(obj)
        elif _is_tool_group(obj):
            tools.extend(o for o in getattr(obj, "Group", []) if _is_tool(o))
    return tools


def ensure_tools_group(doc: Any, setup: Any, job: Any | None = None) -> Any:
    """Devolve (criando se preciso) a pasta 'Ferramentas' do setup."""
    existing = getattr(setup, "ToolsGroup", None)
    if existing is not None:
        return existing
    job = job or next((o for o in getattr(setup, "InList", []) if _is_job(o)), None) or ensure_job(doc)
    group = doc.addObject("App::DocumentObjectGroupPython", "FcamTools")
    FcamToolsGroup(group)
    group.Label = _unique_plain_label(doc, "Ferramentas")
    job.addObject(group)
    setup.ToolsGroup = group
    _attach_view_provider(group, FcamToolsGroupViewProvider())
    return group


def _collect_operations(container: Any, out: list[Any], seen: set[str]) -> None:
    for o in getattr(container, "Group", []) or []:
        if o.Name in seen:
            continue
        seen.add(o.Name)
        if _is_operation(o):
            out.append(o)
        elif _is_folder(o):
            _collect_operations(o, out, seen)


def job_operations(job: Any) -> list[Any]:
    out: list[Any] = []
    _collect_operations(job, out, set())
    return out


def create_folder(doc: Any, job: Any, label: str = "Pasta") -> Any:
    job = _job_for(doc, job)
    obj = doc.addObject("App::DocumentObjectGroupPython", "FcamFolder")
    FcamFolder(obj)
    obj.Label = _unique_plain_label(doc, label)
    active_setup = getattr(job, "ActiveSetup", None)
    if active_setup is not None:
        try:
            obj.Setup = active_setup
        except Exception:
            pass
    job.addObject(obj)
    _attach_view_provider(obj, FcamFolderViewProvider())
    refresh_setup_tree(active_setup)
    doc.recompute()
    return obj


def move_operation_to_folder(operation: Any, folder: Any) -> bool:
    if not _is_operation(operation) or folder is None or not _is_folder(folder):
        return False
    doc = operation.Document
    for parent in list(getattr(operation, "InList", []) or []):
        try:
            if operation in getattr(parent, "Group", []):
                parent.removeObject(operation)
        except Exception:
            pass
    try:
        folder.addObject(operation)
        doc.recompute()
        return True
    except Exception:
        return False


def pattern_operation(doc: Any, operation: Any, nx: int = 2, ny: int = 1,
                      spacing_x: float = 10.0, spacing_y: float = 10.0) -> list[Any]:
    """Cria cópias da operação em matriz (nx × ny), deslocando o percurso."""
    if not _is_operation(operation):
        return []
    nx = max(1, int(nx)); ny = max(1, int(ny))
    created: list[Any] = []
    job = next((o for o in getattr(operation, "InList", []) if _is_job(o)), None) or ensure_job(doc)
    for ix in range(nx):
        for iy in range(ny):
            if ix == 0 and iy == 0:
                continue
            copy_op = duplicate_operation(doc, operation, label=f"{getattr(operation, 'Label', 'Operação')} ({ix + 1},{iy + 1})")
            try:
                copy_op.PatternOffsetX = float(ix) * float(spacing_x)
                copy_op.PatternOffsetY = float(iy) * float(spacing_y)
            except Exception:
                pass
            regenerate_operation(copy_op)
            created.append(copy_op)
    return created


def selected_job_operations(job: Any) -> list[Any]:
    """Operações do trabalho atualmente selecionadas na árvore, na ordem do trabalho."""
    try:
        import FreeCADGui as Gui

        selection = list(Gui.Selection.getSelection())
    except Exception:
        return []
    chosen = {o.Name for o in selection if _is_operation(o)}
    if not chosen:
        return []
    return [o for o in job_operations(job) if o.Name in chosen]


def job_summary(job: Any) -> dict[str, Any]:
    """Resumo simples para testes, relatórios e depuração."""
    return {
        "label": job.Label,
        "setups": [o.Label for o in job_setups(job)],
        "tools": [f"T{int(o.Number):02d} {o.ToolName}" for o in job_tools(job)],
        "operations": [
            {
                "label": o.Label,
                "kind": o.Kind,
                "tool": getattr(getattr(o, "Tool", None), "Label", None),
                "setup": getattr(getattr(o, "Setup", None), "Label", None),
                "status": o.Status,
            }
            for o in job_operations(job)
        ],
    }


# ---------------------------------------------------------------------------
# Ações de operação: duplicar, regenerar, excluir
# ---------------------------------------------------------------------------

def duplicate_operation(doc: Any, operation: Any, label: str | None = None) -> Any:
    """Duplica uma operação com parâmetros e geometria; gera a trajetória se possível."""
    if not _is_operation(operation):
        raise TypeError("Objeto não é uma operação CAM.")
    job = next((o for o in getattr(operation, "InList", []) if _is_job(o)), None) or ensure_job(doc)
    base_label = label or f"{getattr(operation, 'Label', 'Operação')} (cópia)"
    new_op = add_operation(
        doc,
        str(operation.Kind),
        job=job,
        setup=getattr(operation, "Setup", None),
        tool=getattr(operation, "Tool", None),
        label=base_label,
        parameters=operation.Proxy.get_parameters(operation),
    )
    new_op.Proxy.set_geometry(new_op, operation.Proxy.get_geometry(operation))
    # Duplicar já regenera: trocar só a geometria depois é suficiente.
    regenerate_operation(new_op)
    return new_op


def regenerate_operation(operation: Any) -> dict[str, Any]:
    """Regenera a trajetória da operação e atualiza a prévia no viewport."""
    from .toolpath import generate_operation

    result = generate_operation(operation)
    try:
        from . import viewport as viewport_preview

        if result.get("ok"):
            viewport_preview.show_toolpath(
                operation, result.get("moves", []), origin=result.get("origin"),
                boundaries=result.get("boundaries"), boundary_z=result.get("boundary_z"),
            )
        else:
            viewport_preview.clear_toolpath(operation)
    except Exception:
        pass
    return result


def move_operation_to_setup(operation: Any, setup: Any) -> dict[str, Any]:
    """Move a operação para outro Setup compatível e recalcula no WCS novo."""
    if not _is_operation(operation):
        return {"ok": False, "error": "Objeto não é uma operação CAM."}
    if setup is None or not _is_setup(setup):
        return {"ok": False, "error": "Escolha um Setup válido."}
    doc = operation.Document
    job = next((o for o in getattr(operation, "InList", []) if _is_job(o)), None)
    if job is None:
        job = find_job(doc)
    if job is None or setup not in job_setups(job):
        return {"ok": False, "error": "O Setup de destino não pertence a este trabalho CAM."}
    old_setup = getattr(operation, "Setup", None)
    if old_setup is setup:
        return {"ok": False, "error": "A operação já está neste Setup."}
    family = operations.op_family(str(getattr(operation, "Kind", "") or ""))
    if not setup_compatible(setup, family):
        label = {"milling": "fresamento", "turning": "torneamento", "wire": "fio"}.get(family, family)
        return {"ok": False, "error": f"O Setup '{setup.Label}' não é compatível com {label}."}
    operation.Setup = setup
    refresh_setup_tree(old_setup, setup)
    try:
        doc.recompute()
    except Exception:
        pass
    result = regenerate_operation(operation)
    out = {
        "ok": bool(result.get("ok")),
        "setup": str(getattr(setup, "Label", "")),
        "old_setup": str(getattr(old_setup, "Label", "")) if old_setup is not None else "",
        "result": result,
        "error": str(result.get("error", "") or ""),
    }
    return out


def derive_operation(doc: Any, operation: Any, new_kind: str, label: str | None = None) -> Any:
    """Deriva a operação para outra estratégia da mesma família preservando ferramenta/parâmetros/geometria."""
    if not _is_operation(operation):
        raise TypeError("Objeto não é uma operação CAM.")
    if not operations.is_valid_kind(new_kind):
        raise ValueError(f"Tipo de operação desconhecido: {new_kind!r}")
    old_kind = str(getattr(operation, "Kind", "") or "")
    old_family = operations.op_family(old_kind)
    new_family = operations.op_family(new_kind)
    if old_family != new_family:
        raise ValueError("Derivar só é permitido para estratégias da mesma família (fresamento, torno ou fio).")
    job = next((o for o in getattr(operation, "InList", []) if _is_job(o)), None) or ensure_job(doc)
    base_label = label or f"{getattr(operation, 'Label', 'Operação')} → {operations.op_type_label(new_kind)}"
    try:
        params = copy.deepcopy(operation.Proxy.get_parameters(operation))
    except Exception:
        params = {}
    if isinstance(params, dict):
        params.pop("cutting", None)  # reaplica defaults da ferramenta (preset/F&V)
    new_op = add_operation(
        doc, new_kind, job=job,
        setup=getattr(operation, "Setup", None),
        tool=getattr(operation, "Tool", None),
        label=base_label,
        parameters=params,
    )
    try:
        new_op.Proxy.set_geometry(new_op, operation.Proxy.get_geometry(operation))
    except Exception:
        pass
    # Copia ajustes específicos não presentes no dicionário bruto (resolvidos)
    try:
        p2 = new_op.Proxy.get_parameters(new_op)
        p2["cutting"] = copy.deepcopy(operation.Proxy.get_parameters(operation).get("cutting", {}))
        new_op.Proxy.set_parameters(new_op, p2)
    except Exception:
        pass
    if hasattr(operation, "PatternOffsetX"):
        try:
            new_op.PatternOffsetX = float(operation.PatternOffsetX)
            new_op.PatternOffsetY = float(operation.PatternOffsetY)
        except Exception:
            pass
    regenerate_operation(new_op)
    return new_op


def move_operation_order(operation: Any, delta: int) -> bool:
    """Reordena a operação entre as irmãs do mesmo Setup (delta -1 sobe, +1 desce)."""
    if not _is_operation(operation) or int(delta) == 0:
        return False
    doc = operation.Document
    job = next((o for o in getattr(operation, "InList", []) or [] if _is_job(o)), None) or find_job(doc)
    if job is None:
        return False
    setup = getattr(operation, "Setup", None)
    if not _is_setup(setup):
        return False
    siblings = [
        o for o in job_operations(job)
        if getattr(o, "Setup", None) is setup
    ]
    if operation not in siblings:
        return False
    pos = siblings.index(operation)
    target_pos = pos + int(delta)
    if target_pos < 0 or target_pos >= len(siblings):
        return False
    target = siblings[target_pos]
    return move_operation_relative(operation, target, after=int(delta) > 0)


def move_operation_relative(operation: Any, target: Any, *, after: bool = False) -> bool:
    """Move a operação para antes/depois de outra operação do mesmo Setup.

    Também funciona ao arrastar de/para pastas: a operação é retirada do
    contêiner atual (job ou pasta) e inserida no contêiner da operação alvo,
    preservando a ordem relativa dos demais objetos.
    """
    if (
        not _is_operation(operation)
        or not _is_operation(target)
        or operation is target
    ):
        return False
    doc = operation.Document
    job = next((o for o in getattr(operation, "InList", []) if _is_job(o)), None) or find_job(doc)
    if job is None:
        return False
    setup = getattr(operation, "Setup", None)
    if not _is_setup(setup) or getattr(target, "Setup", None) is not setup:
        return False
    try:
        src_parent = _operation_container(operation, job)
        dst_parent = _operation_container(target, job)
        src_group = list(getattr(src_parent, "Group", None) or [])
        dst_group = list(getattr(dst_parent, "Group", None) or [])
        if operation not in src_group or target not in dst_group:
            return False
        src_group.remove(operation)
        if src_parent is dst_parent:
            dst_group = src_group
        idx = dst_group.index(target)
        if after:
            idx += 1
        dst_group.insert(idx, operation)
        if src_parent is not dst_parent:
            src_parent.Group = src_group
        dst_parent.Group = dst_group
    except Exception:
        return False
    # Só a árvore precisa reler a ordem: sem recompute (no documento com ciclo de
    # dependência ele falhava) e sem atualizar os demais objetos (isso abria a
    # árvore do modelo/Body sozinha).
    _bump_tree_order(setup, src_parent, dst_parent)
    return True


def _bump_tree_order(*objs: Any) -> None:
    """Faz a árvore reler os filhos (nova ordem) sem recompute.

    A árvore do FreeCAD relê ``claimChildren`` quando uma propriedade do objeto
    muda; ``touch()`` não basta. Usa uma propriedade escondida do tipo Output
    (não marca o documento para recompute)."""
    for obj in dict.fromkeys(o for o in objs if o is not None):
        try:
            if not hasattr(obj, "TreeOrder"):
                obj.addProperty("App::PropertyInteger", "TreeOrder", "Fcam", "Revisão da ordem na árvore")
                try:
                    obj.setPropertyStatus("TreeOrder", ["Hidden", "Output"])
                except Exception:
                    obj.setEditorMode("TreeOrder", 2)
            obj.TreeOrder = int(getattr(obj, "TreeOrder", 0) or 0) + 1
        except Exception:
            try:
                obj.touch()
            except Exception:
                pass


def move_operation_to_program_edge(operation: Any, *, to_end: bool = False) -> bool:
    """Move a operação para o início ou para o fim do programa do mesmo Setup."""
    if not _is_operation(operation):
        return False
    doc = operation.Document
    job = next((o for o in getattr(operation, "InList", []) or [] if _is_job(o)), None) or find_job(doc)
    if job is None:
        return False
    setup = getattr(operation, "Setup", None)
    if not _is_setup(setup):
        return False
    siblings = [
        o for o in job_operations(job)
        if getattr(o, "Setup", None) is setup and o is not operation
    ]
    if not siblings:
        return False
    target = siblings[-1] if to_end else siblings[0]
    return move_operation_relative(operation, target, after=bool(to_end))


def _operation_container(operation: Any, job: Any) -> Any:
    """Contêiner real (job ou pasta) cuja propriedade Group contém a operação."""
    for parent in getattr(operation, "InList", None) or []:
        if parent is job or _is_folder(parent):
            try:
                if operation in (getattr(parent, "Group", None) or []):
                    return parent
            except Exception:
                pass
    return job


def _dragged_operation_from_args(args: tuple[Any, ...]) -> Any:
    """Extrai a operação arrastada dos argumentos dos callbacks DnD do FreeCAD."""
    for arg in args:
        try:
            if _is_operation(arg):
                return arg
        except Exception:
            continue
    return None


def _can_reorder_drop(target: Any, dragged: Any) -> bool:
    if not _is_operation(dragged) or dragged is None:
        return False
    if _is_operation(target):
        setup = getattr(target, "Setup", None)
        if dragged is target or not _is_setup(setup):
            return False
    elif _is_setup(target):
        setup = target
    else:
        return False
    if getattr(dragged, "Setup", None) is not setup:
        return False
    # Não deixa o Qt/FreeCAD transformar em cópia/atalho com Ctrl/Alt.
    try:
        from PySide6 import QtCore, QtWidgets
        mods = QtWidgets.QApplication.keyboardModifiers()
        if mods & (QtCore.Qt.ControlModifier | QtCore.Qt.AltModifier):
            return False
    except Exception:
        pass
    return True


def _hovered_tree_operation(setup: Any) -> tuple[Any, bool]:
    """Retorna (operação sob o cursor, cursor na metade inferior da linha)."""
    try:
        from PySide6 import QtGui, QtWidgets
        import FreeCADGui as Gui
        mw = Gui.getMainWindow()
    except Exception:
        return None, False
    if mw is None or setup is None:
        return None, False
    try:
        job = None
        for parent in getattr(setup, "InList", None) or []:
            if _is_job(parent):
                job = parent
                break
        job = job or find_job(getattr(setup, "Document", None))
        if job is None:
            return None, False
        pos = QtGui.QCursor.pos()
        for tree in mw.findChildren(QtWidgets.QTreeWidget):
            try:
                if tree.metaObject().className() != "Gui::TreeWidget" or not tree.isVisible():
                    continue
                viewport = tree.viewport()
                local = viewport.mapFromGlobal(pos)
                if not viewport.rect().contains(local):
                    continue
                item = tree.itemAt(local)
                if item is None:
                    continue
                label = str(item.text(0))
                for op in job_operations(job):
                    if (str(getattr(op, "Label", "")) == label
                            and getattr(op, "Setup", None) is setup):
                        rect = tree.visualItemRect(item)
                        return op, local.y() > rect.center().y()
            except Exception:
                continue
    except Exception:
        pass
    return None, False


def _cursor_is_after_operation(target: Any) -> bool:
    setup = getattr(target, "Setup", None)
    hovered, after = _hovered_tree_operation(setup)
    if hovered is target:
        return bool(after)
    return False


def _drop_operation_onto(target: Any, args: tuple[Any, ...]) -> bool:
    dragged = _dragged_operation_from_args(args)
    if not _can_reorder_drop(target, dragged):
        return False
    ok = False
    if _is_operation(target):
        after = _cursor_is_after_operation(target)
        ok = move_operation_relative(dragged, target, after=after)
    elif _is_setup(target):
        setup = target
        hovered, after = _hovered_tree_operation(setup)
        if hovered is not None and hovered is not dragged:
            ok = move_operation_relative(dragged, hovered, after=after)
        else:
            # Solto no cabeçalho do Setup: manda para o começo do programa.
            job = next((o for o in getattr(setup, "InList", []) or [] if _is_job(o)), None) or find_job(setup.Document)
            if job is not None:
                others = [
                    o for o in job_operations(job)
                    if getattr(o, "Setup", None) is setup and o is not dragged
                ]
                if others:
                    ok = move_operation_relative(dragged, others[0], after=False)
    if ok:
        _reselect_operation_after_drop(dragged)
    return ok


def _reselect_operation_after_drop(operation: Any) -> None:
    try:
        from PySide6 import QtCore
    except Exception:
        return
    try:
        name = str(operation.Name)
        doc = operation.Document
    except Exception:
        return

    def _restore() -> None:
        try:
            import FreeCADGui as Gui
            obj = doc.getObject(name) if doc is not None else None
            if obj is None:
                return
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(obj)
        except Exception:
            pass

    try:
        QtCore.QTimer.singleShot(0, _restore)
    except Exception:
        pass


def delete_operation(operation: Any) -> bool:
    """Remove a operação e sua prévia do documento."""
    if not _is_operation(operation):
        return False
    doc = operation.Document
    try:
        from . import viewport as viewport_preview

        viewport_preview.clear_toolpath(operation)
        try:
            from .boundary_items import remove_boundary_folder
            remove_boundary_folder(operation)
        except Exception:
            pass
    except Exception:
        pass
    setup = getattr(operation, "Setup", None)
    try:
        if doc.getObject(operation.Name) is not None:
            doc.removeObject(operation.Name)
            refresh_setup_tree(setup)
            # Depois que a operação saiu do documento, nenhuma pasta Trajetória
            # pode continuar sendo considerada "referenciada" por ela.
            try:
                viewport_preview._cleanup_orphan_previews(doc)
            except Exception:
                pass
            try:
                for obj in list(doc.Objects):
                    if (str(getattr(obj, "TypeId", "")) == "App::DocumentObjectGroup"
                            and str(getattr(obj, "Label", "")).startswith(("Trajetória", "Trajetoria"))
                            and not getattr(obj, "Group", [])):
                        doc.removeObject(obj.Name)
            except Exception:
                pass
            doc.recompute()
            return True
    except Exception:
        return False
    return False

# ---------------------------------------------------------------------------
# Observador global: qualquer exclusão de operação (inclusive Delete nativo da
# árvore) limpa as pastas Trajetória órfãs no próximo ciclo de eventos.
# ---------------------------------------------------------------------------
_DELETION_OBSERVER = None


class _FcamDocumentCleanupObserver:
    def _on_removed(self, *args: Any) -> None:
        try:
            obj = args[0] if args else None
            doc = getattr(obj, "Document", None) if obj is not None else None
            if doc is None:
                return
            try:
                from . import viewport as _vp
                if obj is not None and _is_operation(obj):
                    try:
                        _vp.clear_toolpath(obj)
                    except Exception:
                        pass
                _vp.schedule_orphan_preview_cleanup(doc)
            except Exception:
                pass
        except Exception:
            pass

    def slotDeletedObject(self, *args: Any) -> None:
        self._on_removed(*args)

    def slotRemovedObject(self, *args: Any) -> None:
        self._on_removed(*args)

    # Métodos exigidos pelo contrato de DocumentObserver (no-op)
    def slotCreatedObject(self, *args: Any) -> None:
        return None

    def slotChangedObject(self, *args: Any) -> None:
        return None

    def slotRelabelObject(self, *args: Any) -> None:
        return None

    def slotActivatedObject(self, *args: Any) -> None:
        return None

    def slotStartRecompute(self, *args: Any) -> None:
        return None

    def slotFinishRecompute(self, *args: Any) -> None:
        return None

    def slotRecomputedDocument(self, doc: Any, *args: Any) -> None:
        # Modelo da peça alterado: operações geradas a partir dele ficam desatualizadas.
        if _AUTO_UPDATE_STATE["busy"]:
            return
        stale: list[Any] = []
        try:
            from .op_state import refresh_document
            refresh_document(doc, collect=stale)
        except Exception:
            pass
        if stale:
            _schedule_auto_update(doc, stale)


_AUTO_UPDATE_STATE: dict[str, Any] = {"busy": False, "pending": {}}


def _schedule_auto_update(doc: Any, operations: list[Any]) -> None:
    """Agenda (fora do recompute) a atualização das operações após editar o modelo."""
    try:
        from . import preferences
        if not preferences.get_bool("AutoRegenerate") or not App.GuiUp:
            return
        from PySide6 import QtCore  # type: ignore
    except Exception:
        try:
            from PySide2 import QtCore  # type: ignore
        except Exception:
            return
    pending = _AUTO_UPDATE_STATE["pending"].setdefault(doc.Name, [])
    first = not pending
    for op in operations:
        if op.Name not in pending:
            pending.append(op.Name)
    if first:
        QtCore.QTimer.singleShot(150, lambda name=doc.Name: run_auto_update(name))


def run_auto_update(doc_name: str) -> dict[str, Any] | None:
    """Refaz links e regenera as operações desatualizadas pelo modelo (com progresso/Cancelar)."""
    names = _AUTO_UPDATE_STATE["pending"].pop(doc_name, [])
    try:
        doc = App.getDocument(doc_name)
    except Exception:
        return None
    ops = [doc.getObject(n) for n in names]
    ops = [o for o in ops if o is not None and str(getattr(o, "Status", "")) == "Desatualizada"]
    if not ops:
        return None
    from . import op_state
    from . import toolpath as _tp
    dlg = None
    try:
        from PySide6 import QtCore, QtWidgets  # type: ignore
    except Exception:
        QtCore = QtWidgets = None  # type: ignore
    if QtWidgets is not None and QtWidgets.QApplication.instance() is not None:
        try:
            import FreeCADGui as Gui
            dlg = QtWidgets.QProgressDialog("Modelo alterado: atualizando operações…", "Cancelar",
                                            0, len(ops) * 100, Gui.getMainWindow())
            dlg.setWindowTitle("FCam — atualizar operações")
            dlg.setWindowModality(QtCore.Qt.WindowModal)
            dlg.setMinimumDuration(300)
        except Exception:
            dlg = None
    state = {"i": 0}

    def progress(i: int, n: int, op: Any) -> None:
        state["i"] = i
        if dlg is not None:
            dlg.setLabelText(f"Modelo alterado: atualizando {op.Label} ({i + 1}/{n})…")
            dlg.setValue(i * 100)
            QtWidgets.QApplication.processEvents()
            if dlg.wasCanceled():
                raise _tp.GenerationCancelled("Atualização cancelada.")

    def gen_progress(percent: int = 0, _msg: str = "") -> None:
        if dlg is not None:
            dlg.setValue(state["i"] * 100 + max(0, min(99, int(percent))))
            QtWidgets.QApplication.processEvents()
            if dlg.wasCanceled():
                raise _tp.GenerationCancelled("Atualização cancelada.")

    def regen(op: Any) -> dict[str, Any]:
        _tp.set_progress_callback(gen_progress)
        try:
            return regenerate_operation(op)
        finally:
            _tp.set_progress_callback(None)

    _AUTO_UPDATE_STATE["busy"] = True
    try:
        result = op_state.update_after_model_change(ops, regenerate=regen, progress=progress)
    except Exception:
        result = None
    finally:
        _AUTO_UPDATE_STATE["busy"] = False
        if dlg is not None:
            dlg.close()
    if result and result["lost"] and QtWidgets is not None:
        lines = [f"• {op.Label}: " + ", ".join(sub for _o, sub in lost[:6]) for op, lost in result["lost"]]
        try:
            from . import ui_messages as _uimsg
            _uimsg.warning(None, "Links perdidos após editar o modelo",
                           "Estas operações usam faces/arestas que não existem mais no modelo:\n\n"
                           + "\n".join(lines)
                           + "\n\nAbra cada operação (duplo clique) e selecione de novo a geometria. "
                           "As demais operações foram recalculadas.")
        except Exception:
            pass
    return result


def regenerate_with_progress(operation: Any) -> dict[str, Any] | None:
    """Regenera a operação com barra de progresso e Cancelar (sem "não responde").

    O progresso vem dos geradores (report_progress/tick), que também processam
    eventos da interface; Cancelar interrompe a geração.
    """
    from . import toolpath as _tp
    try:
        from PySide6 import QtCore, QtWidgets  # type: ignore
    except Exception:
        try:
            from PySide2 import QtCore, QtWidgets  # type: ignore
        except Exception:
            return regenerate_operation(operation)
    if QtWidgets.QApplication.instance() is None:
        return regenerate_operation(operation)
    label = str(getattr(operation, "Label", "") or getattr(operation, "Name", ""))
    try:
        import FreeCADGui as Gui
        parent = Gui.getMainWindow()
    except Exception:
        parent = None
    dlg = QtWidgets.QProgressDialog(f"Calculando a trajetória de {label}…", "Cancelar", 0, 100, parent)
    dlg.setWindowTitle("FCam — regenerar trajetória")
    dlg.setWindowModality(QtCore.Qt.WindowModal)
    dlg.setMinimumDuration(0)
    dlg.setAutoClose(False)
    dlg.setAutoReset(False)
    dlg.setValue(0)
    dlg.show()
    QtWidgets.QApplication.processEvents()

    def gen_progress(percent: int = 0, msg: str = "") -> None:
        dlg.setValue(max(0, min(99, int(percent))))
        if msg:
            dlg.setLabelText(f"{label}: {msg}")
        QtWidgets.QApplication.processEvents()
        if dlg.wasCanceled():
            raise _tp.GenerationCancelled("Geração cancelada.")

    _tp.set_progress_callback(gen_progress)
    try:
        result = regenerate_operation(operation)
    except _tp.GenerationCancelled:
        result = {"ok": False, "cancelled": True, "error": "Geração cancelada."}
    finally:
        _tp.set_progress_callback(None)
        dlg.close()
    if isinstance(result, dict) and not result.get("ok"):
        try:
            from . import ui_messages as _uimsg
            if result.get("cancelled"):
                _uimsg.information(None, "Geração cancelada",
                                   f"A trajetória de {label} não foi recalculada.")
            else:
                _uimsg.warning(None, "A trajetória não foi gerada",
                               f"{label}: {result.get('error', 'Falha ao gerar a trajetória.')}")
        except Exception:
            pass
    return result


def install_document_cleanup_observer() -> None:
    global _DELETION_OBSERVER
    if _DELETION_OBSERVER is not None:
        return
    try:
        obs = _FcamDocumentCleanupObserver()
        App.addDocumentObserver(obs)
        _DELETION_OBSERVER = obs
    except Exception:
        _DELETION_OBSERVER = None


try:
    install_document_cleanup_observer()
except Exception:
    pass
