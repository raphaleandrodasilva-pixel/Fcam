"""Estado das operações: fontes geométricas e avisos.

Uma operação "Gerada" guarda a assinatura das fontes geométricas usadas
(modelo do setup e objetos citados na geometria). Se o modelo mudar depois,
a operação passa a "Desatualizada" — a trajetória não corresponde mais à peça.
Também guarda quantos avisos o validador deixou, para o ícone/tooltip mostrar
"gerada com avisos" sem reler a trajetória inteira.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

STALE_MODEL_MESSAGE = "O modelo da peça mudou depois da geração; regenere a operação."

# (nome, hashCode) -> assinatura: evita recalcular volume/área do mesmo shape.
_SIG_CACHE: dict[tuple[str, int], str] = {}


def ensure_state_props(obj: Any) -> None:
    if not hasattr(obj, "SourceSignature"):
        obj.addProperty("App::PropertyString", "SourceSignature", "Fcam",
                        "Assinatura do modelo usado na geração (detecta modelo alterado)")
        obj.SourceSignature = ""
        try:
            obj.setEditorMode("SourceSignature", 2)
        except Exception:
            pass
    if not hasattr(obj, "WarningCount"):
        obj.addProperty("App::PropertyInteger", "WarningCount", "Fcam", "Avisos da última geração")
        obj.WarningCount = 0
        try:
            obj.setEditorMode("WarningCount", 1)
        except Exception:
            pass


def _shape_signature(obj: Any) -> str:
    name = str(getattr(obj, "Name", "") or "")
    shape = getattr(obj, "Shape", None)
    if shape is None:
        return f"{name}:-"
    try:
        key = (name, int(shape.hashCode()))
    except Exception:
        key = None
    if key is not None and key in _SIG_CACHE:
        return _SIG_CACHE[key]
    try:
        if shape.isNull():
            sig = f"{name}:null"
        else:
            bb = shape.BoundBox
            vol = float(shape.Volume) if shape.Solids else 0.0
            sig = "{}:{:.5f}:{:.5f}:{}:{}:{}".format(
                name, vol, float(shape.Area), len(shape.Faces), len(shape.Edges),
                ",".join(f"{v:.5f}" for v in (bb.XMin, bb.YMin, bb.ZMin, bb.XMax, bb.YMax, bb.ZMax)))
    except Exception:
        sig = f"{name}:?"
    if key is not None:
        if len(_SIG_CACHE) > 256:
            _SIG_CACHE.clear()
        _SIG_CACHE[key] = sig
    return sig


def _referenced_names(data: Any, out: set[str]) -> None:
    """Nomes de objetos citados em refs [["Objeto", "Face1"], ...] da geometria."""
    if isinstance(data, dict):
        for v in data.values():
            _referenced_names(v, out)
    elif isinstance(data, (list, tuple)):
        if len(data) == 2 and all(isinstance(x, str) for x in data) and data[1][:4] in ("Face", "Edge", "Vert"):
            out.add(data[0])
            return
        for v in data:
            _referenced_names(v, out)


def source_objects(operation: Any) -> list[Any]:
    doc = getattr(operation, "Document", None)
    objs: list[Any] = []
    setup = getattr(operation, "Setup", None)
    model = getattr(setup, "Model", None) if setup is not None else None
    if model is not None:
        objs.append(model)
    try:
        from .toolpath.fixtures import load_fixtures
        for fx in load_fixtures(setup) if setup is not None else []:
            fobj = doc.getObject(fx["object"]) if doc is not None else None
            if fobj is not None and fobj not in objs:
                objs.append(fobj)
    except Exception:
        pass
    stock_obj = getattr(setup, "StockObject", None) if setup is not None else None
    if stock_obj is not None and str(getattr(setup, "StockMode", "")) == "Solid" and stock_obj not in objs:
        objs.append(stock_obj)
    names: set[str] = set()
    try:
        _referenced_names(json.loads(getattr(operation, "GeometryJson", "{}") or "{}"), names)
    except Exception:
        pass
    for name in sorted(names):
        obj = doc.getObject(name) if doc is not None else None
        if obj is not None and obj not in objs:
            objs.append(obj)
    return objs


def source_signature(operation: Any) -> str:
    parts = [_shape_signature(o) for o in source_objects(operation)]
    if not parts:
        return ""
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()


def mark_generated(operation: Any, result: dict[str, Any]) -> None:
    """Chamado ao gravar uma trajetória válida."""
    try:
        ensure_state_props(operation)
        operation.SourceSignature = source_signature(operation)
        operation.WarningCount = len(result.get("warnings") or [])
    except Exception:
        pass


def refresh_status(operation: Any) -> bool:
    """Marca como desatualizada se o modelo mudou desde a geração. True se mudou o estado."""
    if str(getattr(operation, "Status", "")) != "Gerada":
        return False
    saved = str(getattr(operation, "SourceSignature", "") or "")
    if not saved:
        return False
    current = source_signature(operation)
    if current and current != saved:
        operation.Status = "Desatualizada"
        operation.StatusMessage = STALE_MODEL_MESSAGE
        return True
    return False


def refresh_document(doc: Any) -> int:
    """Confere todas as operações geradas do documento; devolve quantas ficaram desatualizadas."""
    count = 0
    try:
        objs = list(doc.Objects)
    except Exception:
        return 0
    for obj in objs:
        proxy = getattr(obj, "Proxy", None)
        if getattr(proxy, "Type", "") != "Fcam::Operation":
            continue
        try:
            if refresh_status(obj):
                count += 1
        except Exception:
            pass
    return count


def warning_count(operation: Any) -> int:
    try:
        return int(getattr(operation, "WarningCount", 0) or 0)
    except Exception:
        return 0
