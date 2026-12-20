"""Recarrega os módulos Python da workbench Fcam sem reiniciar o FreeCAD.

No console Python do FreeCAD (View > Panels > Python Console), cole:

    exec(open("/home/rafa/My_apps/Fcam2/reload_fcam.py").read())

Feche diálogos da Fcam abertos antes de recarregar e reabra o editor/operação
depois. A árvore e os ViewProviders dos documentos abertos são atualizados.
"""

from __future__ import annotations

import importlib
import pkgutil
import sys

try:
    import FreeCAD as App  # type: ignore
except Exception as exc:  # pragma: no cover
    print("FCam reload: FreeCAD indisponível:", exc)
    raise SystemExit

try:
    import FreeCADGui as Gui  # type: ignore
except Exception:
    Gui = None

try:
    import fcam
except Exception as exc:
    print("FCam reload: não foi possível importar fcam:", exc)
    raise SystemExit

# Remove a ribbon atual antes de recarregar (o reload zera a referência a ela).
_ribbon_was_active = False
try:
    _old_ribbon = sys.modules.get("fcam.ribbon")
    if _old_ribbon is not None and _old_ribbon._RIBBON.get("active"):
        _ribbon_was_active = True
        _old_ribbon.hide_ribbon(restore_tasks=False)
except Exception:
    pass

# Fecha Verificar posição / Simulação abertas: depois do reload ninguém mais
# teria a referência e a peça/ferramenta antigas ficariam presas na vista 3D.
for _mod_name, _attr in (("fcam.sim.verify", "_ACTIVE_SESSION"), ("fcam.sim.playback", "_ACTIVE_SIM")):
    try:
        _sess = getattr(sys.modules.get(_mod_name), _attr, None)
        if _sess is not None and not getattr(_sess, "closed", True):
            _sess.close()
    except Exception:
        pass
try:
    _sess = getattr(App, "_fcam_verify_session", None)
    if _sess is not None and not getattr(_sess, "closed", True):
        _sess.close()
except Exception:
    pass

names = {m.name for m in pkgutil.walk_packages(fcam.__path__, "fcam.")}
names.update(n for n in list(sys.modules) if n.startswith("fcam."))
errors = []
# Importação do zero (não importlib.reload em passadas): recarregar módulo a
# módulo deixava classes duplicadas — ex.: geometry levantava o ToolpathError
# novo e o mill3d/pocket só capturava o antigo, e o erro "offset result has no
# wires" escapava do try. Tirando todos os fcam.* do sys.modules, cada classe
# existe uma única vez.
for _n in [n for n in list(sys.modules) if n == "fcam" or n.startswith("fcam.")]:
    sys.modules.pop(_n, None)
importlib.invalidate_caches()
import fcam  # noqa: E402,F811
for name in sorted(names, key=lambda s: (s.count("."), s)):
    try:
        importlib.import_module(name)
    except Exception as exc:
        errors.append((name, str(exc)))

try:
    from fcam import document as camdoc
    try:
        camdoc.install_document_cleanup_observer()
    except Exception:
        pass
    if Gui is not None:
        if hasattr(Gui, "listCommands"):
            try:
                from fcam import commands
                commands.register_commands()
            except Exception as exc:
                errors.append(("commands.register_commands", str(exc)))
        # Atualiza os proxies dos objetos CAM nos documentos abertos para as
        # classes recém-carregadas (área de trabalho, setup, WCS, ferramenta...).
        for doc in list(App.listDocuments().values()):
            for obj in list(getattr(doc, "Objects", []) or []):
                # Proxy do objeto (Python) aponta para a classe do módulo novo:
                # com a importação do zero, a instância antiga ainda usaria o
                # código e as classes antigas.
                try:
                    _px = getattr(obj, "Proxy", None)
                    _cls = type(_px)
                    _mod = getattr(_cls, "__module__", "") or ""
                    if _px is not None and (_mod == "fcam" or _mod.startswith("fcam.")):
                        _new_cls = getattr(sys.modules.get(_mod), _cls.__name__, None)
                        if isinstance(_new_cls, type) and _new_cls is not _cls:
                            _px.__class__ = _new_cls
                except Exception as exc:
                    errors.append((f"{doc.Name}.{obj.Name} proxy", str(exc)))
                vo = getattr(obj, "ViewObject", None)
                if vo is None:
                    continue
                try:
                    _vpx = getattr(vo, "Proxy", None)
                    _vcls = type(_vpx)
                    _vmod = getattr(_vcls, "__module__", "") or ""
                    if _vpx is not None and _vmod.startswith("fcam."):
                        _nv = getattr(sys.modules.get(_vmod), _vcls.__name__, None)
                        if isinstance(_nv, type) and _nv is not _vcls:
                            _vpx.__class__ = _nv
                except Exception:
                    pass
                try:
                    if camdoc._is_job(obj):
                        vo.Proxy = camdoc.FcamJobViewProvider(vo)
                    elif camdoc._is_setup(obj):
                        vo.Proxy = camdoc.FcamSetupViewProvider(vo)
                    elif camdoc._is_operation(obj):
                        vo.Proxy = camdoc.FcamOperationViewProvider(vo)
                    elif camdoc._is_tool(obj):
                        vo.Proxy = camdoc.FcamToolViewProvider(vo)
                    elif camdoc._is_folder(obj):
                        vo.Proxy = camdoc.FcamFolderViewProvider(vo)
                    else:
                        proxy_type = str(getattr(getattr(obj, "Proxy", None), "Type", "") or "")
                        if proxy_type == "Fcam::WCS":
                            vo.Proxy = camdoc.FcamWCSViewProvider(vo)
                        elif proxy_type == "Fcam::ToolsGroup":
                            vo.Proxy = camdoc.FcamToolsGroupViewProvider(vo)
                except Exception as exc:
                    errors.append((f"{doc.Name}.{obj.Name}", str(exc)))
            try:
                doc.recompute()
            except Exception:
                pass
    try:
        from fcam import viewport as _vp
        for doc in list(App.listDocuments().values()):
            if hasattr(_vp, "schedule_orphan_preview_cleanup"):
                _vp.schedule_orphan_preview_cleanup(doc)
    except Exception:
        pass
except Exception as exc:
    errors.append(("refresh", str(exc)))

# Remonta a ribbon com o código novo.
if _ribbon_was_active:
    try:
        from fcam import ribbon as _ribbon
        _ribbon.show_ribbon()
    except Exception as exc:
        errors.append(("ribbon", str(exc)))

# Filtro do painel de propriedades e arrasto de operações com o código novo
# (trocam os antigos), sempre que a bancada FCam estiver ativa.
try:
    import FreeCADGui as _Gui
    _fcam_wb = type(_Gui.activeWorkbench()).__name__ == "FcamWorkbench"
except Exception:
    _fcam_wb = False
if _ribbon_was_active or _fcam_wb:
    try:
        from fcam import property_filter as _pf
        _pf.activate()
    except Exception as exc:
        errors.append(("property_filter", str(exc)))
    try:
        from fcam import tree_reorder as _tr
        _tr.install()
    except Exception as exc:
        errors.append(("tree_reorder", str(exc)))

if errors:
    print("FCam recarregado com avisos:", errors)
else:
    print("FCam recarregado com sucesso. Feche diálogos antigos e abra a operação/WCS de novo.")
