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

import json
from typing import Any

import FreeCAD as App

from . import models, operation_params, operations
from .icons import icon_path
from .library import LibraryError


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
        if not hasattr(obj, "Post"):
            obj.addProperty("App::PropertyString", "Post", "Fcam", "Pós-processador (fase posterior)")
            obj.Post = ""
        if not hasattr(obj, "Notes"):
            obj.addProperty("App::PropertyString", "Notes", "Fcam", "Observações do trabalho")
            obj.Notes = ""

    def execute(self, obj: Any) -> None:
        return None

    def onDocumentRestored(self, obj: Any) -> None:
        obj.Proxy = self
        self._ensure_props(obj)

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
    STOCK_MODES = ["FixedBox", "RelativeBox", "Cylinder"]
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

    def onDocumentRestored(self, obj: Any) -> None:
        obj.Proxy = self
        self._ensure_props(obj)

    def __getstate__(self) -> dict[str, Any]:
        return {}

    def __setstate__(self, state: dict[str, Any]) -> None:
        return None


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
        if not hasattr(obj, "IsOperationFolder"):
            obj.addProperty("App::PropertyBool", "IsOperationFolder", "Fcam", "Pasta de operações")
            obj.IsOperationFolder = True
        if not hasattr(obj, "Notes"):
            obj.addProperty("App::PropertyString", "Notes", "Fcam", "Observações da pasta")
            obj.Notes = ""

    def execute(self, obj: Any) -> None:
        return None

    def onDocumentRestored(self, obj: Any) -> None:
        obj.Proxy = self
        if not hasattr(obj, "IsOperationFolder"):
            obj.addProperty("App::PropertyBool", "IsOperationFolder", "Fcam", "Pasta de operações")
            obj.IsOperationFolder = True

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

    def claimChildren(self) -> list[Any]:
        group = list(getattr(self.Object, "Group", None) or [])
        # As pastas de ferramentas pertencem visualmente aos seus setups e as
        # prévias de trajetória às suas operações; não aparecem soltas na raiz
        # do trabalho CAM (são exibidas dentro de cada setup/operação).
        owned: set[str] = set()
        for o in group:
            tools_group = getattr(o, "ToolsGroup", None)
            if tools_group is not None:
                owned.add(tools_group.Name)
            preview_group = getattr(o, "PreviewGroup", None)
            if preview_group is not None:
                owned.add(preview_group.Name)
        return [o for o in group if o.Name not in owned]

    # Menu de contexto do trabalho: pós-processar programa inteiro ou operações selecionadas.
    def setupContextMenu(self, vobj: Any, menu: Any) -> bool:  # noqa: N802
        try:
            for action in list(menu.actions()):
                menu.removeAction(action)
        except Exception:
            pass
        post_all = menu.addAction("Pós-processar programa inteiro (Fanuc)…")
        post_all.triggered.connect(lambda _checked=False: self._post_operations(False))
        post_sel = menu.addAction("Pós-processar operações selecionadas (Fanuc)…")
        post_sel.triggered.connect(lambda _checked=False: self._post_operations(True))
        sheet_action = menu.addAction("Gerar folha de setup (HTML)…")
        sheet_action.triggered.connect(lambda _checked=False: self._generate_setup_sheet())
        folder_action = menu.addAction("Nova pasta de operações…")
        folder_action.triggered.connect(lambda _checked=False: self._create_folder_ui())
        # True impede que o menu padrão do FreeCAD seja acrescentado por cima.
        return True

    def _create_folder_ui(self) -> Any | None:
        if self.Object is None:
            return None
        try:
            from PySide6 import QtWidgets
        except ImportError:  # pragma: no cover
            from PySide2 import QtWidgets  # type: ignore
        name, ok = QtWidgets.QInputDialog.getText(None, "Nova pasta de operações", "Nome da pasta:", text="Pasta de operações")
        if not ok or not str(name or "").strip():
            return None
        try:
            return create_folder(self.Object.Document, self.Object, str(name).strip())
        except Exception as exc:
            QtWidgets.QMessageBox.warning(None, "Não foi possível criar a pasta", str(exc))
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
            QtWidgets.QMessageBox.warning(None, "Não foi possível gerar a folha de setup", str(exc))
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
                QtWidgets.QMessageBox.information(
                    None,
                    "Pós-processar operações selecionadas",
                    "Selecione uma ou mais operações na árvore (Ctrl+clique) e use novamente "
                    "Trabalho CAM → Pós-processar operações selecionadas (Fanuc)…",
                )
                return False
            default_name = "operacoes_selecionadas.nc"
        else:
            ops = job_operations(job)
            if not ops:
                QtWidgets.QMessageBox.information(
                    None, "Pós-processar programa inteiro",
                    "O trabalho CAM ainda não tem operações para pós-processar.",
                )
                return False
            base = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(job.Label or "programa"))
            default_name = f"{base}.nc"
        active_ops = [o for o in ops if not getattr(o, "Suppressed", False)]
        if not active_ops:
            QtWidgets.QMessageBox.information(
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
            QtWidgets.QMessageBox.warning(None, "Não foi possível pós-processar", str(exc))
            return False
        except Exception as exc:
            QtWidgets.QMessageBox.warning(None, "Não foi possível pós-processar", str(exc))
            return False
        path, _filt = QtWidgets.QFileDialog.getSaveFileName(
            None, "Salvar programa G-code Fanuc", default_name,
            "G-code (*.nc *.tap *.gcode);;Todos os arquivos (*)",
        )
        if not path:
            return False
        try:
            write_program(ops, path, job=job, **post_opts)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(None, "Não foi possível salvar o G-code", str(exc))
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

    def updateData(self, fp: Any, prop: str) -> None:
        if prop in ("Definition", "ToolType"):
            self._refresh_icon()

    def getIcon(self) -> str:
        try:
            self._refresh_icon()
        except Exception:
            pass
        return icon_path(str(getattr(self, "_icon", None) or self._default_icon))


class FcamSetupViewProvider(_BaseViewProvider):
    _default_icon = "fcam_setup"

    def __init__(self, vobj: Any | None = None):
        super().__init__(vobj, icon="fcam_setup")

    def attach(self, vobj: Any) -> None:
        super().attach(vobj)
        # Setup não é um grupo próprio; exibe apenas a pasta Ferramentas.
    def claimChildren(self) -> list[Any]:
        tools_group = getattr(self.Object, "ToolsGroup", None)
        return [tools_group] if tools_group is not None else []

    def getToolTip(self) -> str:
        obj = getattr(self, "Object", None)
        if obj is None:
            return ""
        text = f"{getattr(obj, 'Label', 'Setup')} — Setup {getattr(obj, 'OperationType', '')}"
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
            return "status_ok"
        return operations.op_icon_name(getattr(obj, "Kind", "") if obj is not None else "")

    def attach(self, vobj: Any) -> None:
        super().attach(vobj)

    def getIcon(self) -> str:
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
        preview = getattr(self.Object, "PreviewGroup", None) if self.Object is not None else None
        return [preview] if preview is not None else []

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
        return None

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
        try:
            from PySide6 import QtGui, QtWidgets
        except ImportError:  # pragma: no cover
            from PySide2 import QtGui, QtWidgets  # type: ignore
        try:
            for action in list(menu.actions()):
                menu.removeAction(action)
        except Exception:
            pass
        edit_action = menu.addAction("Editar operação")
        edit_action.setShortcut(QtGui.QKeySequence("Ctrl+E"))
        edit_action.triggered.connect(lambda _checked=False: self._open_editor())
        dup_action = menu.addAction("Duplicar operação")
        dup_action.setShortcut(QtGui.QKeySequence("Ctrl+D"))
        dup_action.triggered.connect(lambda _checked=False: self._duplicate_operation())
        regen_action = menu.addAction("Regenerar trajetória")
        regen_action.triggered.connect(lambda _checked=False: self._regenerate_operation())
        suppressed = bool(getattr(self.Object, "Suppressed", False)) if self.Object is not None else False
        sup_action = menu.addAction("Reativar operação" if suppressed else "Suprimir operação")
        sup_action.triggered.connect(lambda _checked=False: self._toggle_suppressed())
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
        delete_action = menu.addAction("Excluir operação")
        delete_action.setShortcut(QtGui.QKeySequence("Delete"))
        delete_action.triggered.connect(lambda _checked=False: self._delete_operation())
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
            regenerate_operation(self.Object)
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

                QtWidgets.QMessageBox.warning(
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


def _is_setup(obj: Any) -> bool:
    return hasattr(obj, "StockLength") and hasattr(obj, "StockType")


def _is_tool(obj: Any) -> bool:
    return hasattr(obj, "Definition") and hasattr(obj, "Number") and hasattr(obj, "ToolName")


def _is_folder(obj: Any) -> bool:
    proxy = getattr(obj, "Proxy", None)
    if proxy is not None and getattr(proxy, "Type", "") == FcamFolder.Type:
        return True
    return bool(getattr(obj, "IsOperationFolder", False)) and hasattr(obj, "Group")


def _is_operation(obj: Any) -> bool:
    return hasattr(obj, "Kind") and hasattr(obj, "ParametersJson")


def find_job(doc: Any) -> Any | None:
    """Job ativo: o último criado no documento (ordem dos objetos)."""
    jobs = [o for o in doc.Objects if _is_job(o)]
    return jobs[-1] if jobs else None


def ensure_job(doc: Any) -> Any:
    job = find_job(doc)
    if job is None:
        job = create_job(doc)
    return job


def create_job(doc: Any, label: str | None = None, post: str = "") -> Any:
    obj = doc.addObject("App::DocumentObjectGroupPython", "FcamJob")
    FcamJob(obj)
    if label:
        obj.Label = _unique_plain_label(doc, label)
    else:
        # "Trabalho CAM", "Trabalho CAM 2", ...
        used = {o.Label for o in doc.Objects if _is_job(o) and o is not obj}
        obj.Label = "Trabalho CAM" if "Trabalho CAM" not in used else _unique_numbered_label(doc, "Trabalho CAM")
    obj.Post = post
    _attach_view_provider(obj, FcamJobViewProvider())
    doc.recompute()
    return obj


def _job_for(doc: Any, job: Any | None) -> Any:
    if job is None:
        return ensure_job(doc)
    if not _is_job(job):
        raise TypeError("job precisa ser um FcamJob.")
    return job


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
) -> Any:
    job = _job_for(doc, job)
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
    if model is not None:
        obj.Model = model
    job.addObject(obj)
    job.ActiveSetup = obj
    _attach_view_provider(obj, FcamSetupViewProvider())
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
        setup_obj = add_setup(doc, job)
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
        setup_obj = add_setup(doc, job)
    if setup_obj is not None:
        obj.Setup = setup_obj
    if tool is not None:
        obj.Tool = tool
    if parameters:
        obj.Proxy.set_parameters(obj, parameters)
    job.addObject(obj)
    _attach_view_provider(obj, FcamOperationViewProvider())
    doc.recompute()
    return obj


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
    job.addObject(obj)
    _attach_view_provider(obj, FcamFolderViewProvider())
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


def delete_operation(operation: Any) -> bool:
    """Remove a operação e sua prévia do documento."""
    if not _is_operation(operation):
        return False
    doc = operation.Document
    try:
        from . import viewport as viewport_preview

        viewport_preview.clear_toolpath(operation)
    except Exception:
        pass
    try:
        if doc.getObject(operation.Name) is not None:
            doc.removeObject(operation.Name)
            doc.recompute()
            return True
    except Exception:
        return False
    return False
