"""Registro da workbench Fcam na interface do FreeCAD."""

import os
import sys


def _fcam_root():
    """Diretório do addon.

    O FreeCAD executa o InitGui.py sem definir __file__; nesse caso o
    diretório do addon é localizado no sys.path (o FreeCAD adiciona a pasta
    do addon a sys.path) e, em último caso, em UserAppData/Mod/Fcam2.
    """
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        pass
    for entry in sys.path:
        if not entry:
            continue
        try:
            candidate = os.path.abspath(entry)
            if (
                os.path.isfile(os.path.join(candidate, "InitGui.py"))
                and os.path.isfile(os.path.join(candidate, "fcam", "icons.py"))
                and os.path.isfile(os.path.join(candidate, "resources", "icons", "fcam_workbench.svg"))
            ):
                return candidate
        except OSError:
            continue
    try:
        import FreeCAD  # type: ignore

        return os.path.join(FreeCAD.getUserAppDataDir(), "Mod", "Fcam2")
    except Exception:
        return os.getcwd()


_root = _fcam_root()
if _root not in sys.path:
    sys.path.insert(0, _root)

# Pré-carrega o módulo dos objetos persistentes antes de o FreeCAD restaurar
# documentos abertos pela linha de comando/duplo clique. Sem isso o
# PropertyPythonObject::Restore bloqueia a importação de fcam.document durante
# o restore (o addon ainda não está carregado como workbench).
try:
    import fcam.document as _fcam_document  # noqa: F401
except Exception:
    pass

import FreeCADGui as Gui  # noqa: E402

# Página em Editar → Preferências → FCam (disponível mesmo sem ativar a bancada).
try:
    from fcam import preferences as _fcam_preferences

    _fcam_preferences.register_page()
except Exception:
    pass


class FcamWorkbench(Workbench):
    MenuText = "FCam"
    ToolTip = "FCam — bancada de fresamento, torneamento e fio com fluxo por operação"

    def __init__(self):
        # Caminho absoluto (como as workbenches nativas): o FreeCAD não
        # resolve "resources/..." relativo à pasta do addon. Os imports e a
        # busca da pasta são locais porque o carregador de InitGui pode
        # inicializar a classe fora do namespace do módulo.
        import os
        import sys

        root = None
        try:
            candidate = os.path.dirname(os.path.abspath(__file__))
            if os.path.isfile(os.path.join(candidate, "resources", "icons", "Fcam.png")):
                root = candidate
        except Exception:
            root = None
        if root is None:
            for entry in sys.path:
                if not entry:
                    continue
                try:
                    candidate = os.path.abspath(entry)
                    if os.path.isfile(os.path.join(candidate, "resources", "icons", "Fcam.png")):
                        root = candidate
                        break
                except OSError:
                    continue
        if root is None:
            try:
                import FreeCAD

                candidate = os.path.join(FreeCAD.getUserAppDataDir(), "Mod", "Fcam2")
                if os.path.isfile(os.path.join(candidate, "resources", "icons", "Fcam.png")):
                    root = candidate
            except Exception:
                root = None
        icon = None
        if root is not None:
            icon = os.path.join(root, "resources", "icons", "fcam_workbench.svg")
            if not os.path.isfile(icon):
                icon = os.path.join(root, "resources", "icons", "Fcam.png")
        if icon and os.path.isfile(icon):
            self.__class__.Icon = icon
        else:
            # Deixa o ícone padrão do FreeCAD se o recurso não for encontrado.
            self.__class__.Icon = ":/icons/freecad.svg"
        self.__class__.MenuText = "FCam"
        self.__class__.ToolTip = (
            "FCam — bancada de fresamento, torneamento e fio com fluxo por operação"
        )

    def Initialize(self):
        from fcam import commands

        commands.register_commands()
        self.appendMenu("FCam", list(commands.MENU))

    def Activated(self):
        from fcam import ribbon

        ribbon.show_ribbon()

    def Deactivated(self):
        from fcam import ribbon

        ribbon.hide_ribbon()

    def ContextMenu(self, recipient):
        # Área gráfica (3D): com objeto FCam selecionado, usa o mesmo menu da árvore.
        try:
            from fcam import document

            document.view_context_menu(recipient)
        except Exception:
            pass

    def GetClassName(self):
        return "Gui::PythonWorkbench"


Gui.addWorkbench(FcamWorkbench())
