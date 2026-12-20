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
    if not hasattr(obj, "RefFingerprints"):
        obj.addProperty("App::PropertyString", "RefFingerprints", "Fcam",
                        "Impressão digital das faces/arestas escolhidas (refaz links após editar o modelo)")
        obj.RefFingerprints = ""
        try:
            obj.setEditorMode("RefFingerprints", 2)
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
        operation.RefFingerprints = json.dumps(capture_fingerprints(operation), sort_keys=True)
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


def refresh_document(doc: Any, collect: list[Any] | None = None) -> int:
    """Confere todas as operações geradas do documento; devolve quantas ficaram desatualizadas
    (e as acrescenta em ``collect``, se dado)."""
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
                if collect is not None:
                    collect.append(obj)
        except Exception:
            pass
    return count


def warning_count(operation: Any) -> int:
    try:
        return int(getattr(operation, "WarningCount", 0) or 0)
    except Exception:
        return 0


# ----------------------------------------------------------- links da geometria
# Ao editar o modelo, o FreeCAD pode renumerar faces/arestas (Face7 vira Face9)
# ou a face escolhida pode deixar de existir. Guardamos uma impressão digital de
# cada elemento na geração; depois conferimos: mesmo nome e mesma natureza = ok;
# nome mudou = procura o elemento equivalente e refaz o link; senão = perdido.

def _is_ref(data: Any) -> bool:
    return (isinstance(data, (list, tuple)) and len(data) == 2 and all(isinstance(x, str) for x in data)
            and data[1][:4] in ("Face", "Edge", "Vert"))


def _iter_refs(data: Any, out: list[tuple[str, str]]) -> None:
    if isinstance(data, dict):
        for v in data.values():
            _iter_refs(v, out)
    elif _is_ref(data):
        out.append((data[0], data[1]))
    elif isinstance(data, (list, tuple)):
        for v in data:
            _iter_refs(v, out)


def _map_refs(data: Any, mapping: dict[tuple[str, str], str]) -> Any:
    if isinstance(data, dict):
        return {k: _map_refs(v, mapping) for k, v in data.items()}
    if _is_ref(data):
        new_sub = mapping.get((data[0], data[1]))
        return [data[0], new_sub] if new_sub else list(data)
    if isinstance(data, list):
        return [_map_refs(v, mapping) for v in data]
    return data


def geometry_refs(operation: Any) -> list[tuple[str, str]]:
    refs: list[tuple[str, str]] = []
    try:
        _iter_refs(json.loads(getattr(operation, "GeometryJson", "{}") or "{}"), refs)
    except Exception:
        pass
    return list(dict.fromkeys(refs))


def _kind(sub: str) -> str:
    return "Face" if sub.startswith("Face") else ("Edge" if sub.startswith("Edge") else "Vertex")


def element_fingerprint(el: Any, kind: str) -> dict[str, Any]:
    fp: dict[str, Any] = {"k": kind}
    try:
        if kind == "Vertex":
            p = el.Point
            fp.update({"t": "Vertex", "s": 0.0})
        elif kind == "Face":
            fp["t"] = type(el.Surface).__name__
            fp["s"] = float(el.Area)
            p = el.CenterOfMass
            if fp["t"] == "Plane":
                u0, u1, v0, v1 = el.ParameterRange
                n = el.normalAt((u0 + u1) / 2.0, (v0 + v1) / 2.0)
                fp["n"] = [round(float(n.x), 4), round(float(n.y), 4), round(float(n.z), 4)]
        else:
            fp["t"] = type(el.Curve).__name__
            fp["s"] = float(el.Length)
            p = el.CenterOfMass
            if fp["t"] in ("Line", "LineSegment"):
                d = el.Vertexes[-1].Point - el.Vertexes[0].Point
                if d.Length > 1e-9:
                    d.normalize()
                    fp["n"] = [round(abs(float(d.x)), 4), round(abs(float(d.y)), 4), round(abs(float(d.z)), 4)]
        fp["c"] = [round(float(p.x), 4), round(float(p.y), 4), round(float(p.z), 4)]
    except Exception:
        pass
    return fp


def capture_fingerprints(operation: Any) -> dict[str, Any]:
    doc = getattr(operation, "Document", None)
    out: dict[str, Any] = {}
    for obj_name, sub in geometry_refs(operation):
        try:
            el = doc.getObject(obj_name).Shape.getElement(sub)
        except Exception:
            continue
        out[f"{obj_name}:{sub}"] = element_fingerprint(el, _kind(sub))
    return out


def _same_nature(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a.get("k") != b.get("k") or a.get("t") != b.get("t"):
        return False
    na, nb = a.get("n"), b.get("n")
    if na and nb:
        return sum(x * y for x, y in zip(na, nb)) > 0.995
    return True


def _dist(a: dict[str, Any], b: dict[str, Any]) -> float:
    ca, cb = a.get("c"), b.get("c")
    if not ca or not cb:
        return float("inf")
    return sum((x - y) ** 2 for x, y in zip(ca, cb)) ** 0.5


def _find_equivalent(shape: Any, fp: dict[str, Any]) -> str | None:
    found = _find_equivalent_d(shape, fp)
    return found[0] if found else None


def _find_equivalent_d(shape: Any, fp: dict[str, Any]) -> tuple[str, float] | None:
    """Elemento do shape atual equivalente ao da impressão digital (nome novo) ou None."""
    kind = fp.get("k", "Face")
    elems = {"Face": shape.Faces, "Edge": shape.Edges, "Vertex": shape.Vertexes}.get(kind, [])
    size = float(fp.get("s", 0.0) or 0.0)
    limit = max(10.0, 3.0 * (size ** 0.5) if kind == "Face" else size)
    best, best_d = None, float("inf")
    for i, el in enumerate(elems, 1):
        cand = element_fingerprint(el, kind)
        if not _same_nature(fp, cand):
            continue
        cs = float(cand.get("s", 0.0) or 0.0)
        if size > 1e-9 and not (0.5 <= cs / size <= 2.0):
            continue
        d = _dist(fp, cand)
        if d < best_d:
            best, best_d = f"{kind}{i}", d
    return (best, best_d) if best is not None and best_d <= limit else None


def check_links(operation: Any) -> tuple[dict[tuple[str, str], str], list[tuple[str, str]]]:
    """Confere os links da geometria contra o modelo atual.

    Devolve (remapeamentos {(obj, sub_antigo): sub_novo}, perdidos [(obj, sub)])."""
    doc = getattr(operation, "Document", None)
    try:
        saved = json.loads(getattr(operation, "RefFingerprints", "") or "{}")
    except Exception:
        saved = {}
    remap: dict[tuple[str, str], str] = {}
    lost: list[tuple[str, str]] = []
    for obj_name, sub in geometry_refs(operation):
        obj = doc.getObject(obj_name) if doc is not None else None
        shape = getattr(obj, "Shape", None) if obj is not None else None
        if shape is None or shape.isNull():
            lost.append((obj_name, sub))
            continue
        fp = saved.get(f"{obj_name}:{sub}")
        try:
            el = shape.getElement(sub)
        except Exception:
            el = None
        if el is not None and not fp:
            continue
        if el is not None:
            cur = element_fingerprint(el, _kind(sub))
            if _same_nature(fp, cur):
                continue
        new_sub = _find_equivalent(shape, fp) if fp else None
        if new_sub and new_sub != sub:
            remap[(obj_name, sub)] = new_sub
        elif new_sub == sub:
            continue
        else:
            lost.append((obj_name, sub))
    return remap, lost


def repair_links(operation: Any) -> list[tuple[str, str]]:
    """Refaz os links renumerados e devolve os perdidos (vazio = geometria ok)."""
    remap, lost = check_links(operation)
    if remap:
        try:
            data = json.loads(getattr(operation, "GeometryJson", "{}") or "{}")
            operation.GeometryJson = json.dumps(_map_refs(data, remap))
        except Exception:
            pass
    return lost


def lost_links_message(operation: Any, lost: list[tuple[str, str]]) -> str:
    doc = getattr(operation, "Document", None)
    names = []
    for obj_name, sub in lost[:6]:
        obj = doc.getObject(obj_name) if doc is not None else None
        names.append(f"{getattr(obj, 'Label', obj_name)}.{sub}")
    more = f" (+{len(lost) - 6})" if len(lost) > 6 else ""
    return ("O modelo mudou e a geometria escolhida não foi encontrada: " + ", ".join(names) + more
            + ". Abra a operação e selecione de novo as faces/arestas/contornos.")


def update_after_model_change(operations: list[Any], regenerate: Any = None,
                              progress: Any = None) -> dict[str, list[Any]]:
    """Depois de editar o modelo: refaz links e regenera; operações com links
    perdidos ficam Desatualizadas com a lista do que reselecionar.

    ``regenerate(op) -> dict`` (padrão: toolpath.generate_operation);
    ``progress(i, n, op)`` pode levantar exceção para cancelar o restante."""
    if regenerate is None:
        from .toolpath import generate_operation as regenerate
    done: dict[str, list[Any]] = {"regenerated": [], "lost": [], "failed": []}
    n = len(operations)
    for i, op in enumerate(operations):
        if progress is not None:
            progress(i, n, op)
        lost = repair_links(op)
        if lost:
            op.Status = "Desatualizada"
            op.StatusMessage = lost_links_message(op, lost)
            done["lost"].append((op, lost))
            continue
        try:
            res = regenerate(op)
        except Exception as exc:
            res = {"ok": False, "error": str(exc)}
        (done["regenerated"] if res.get("ok") else done["failed"]).append(op)
    return done
