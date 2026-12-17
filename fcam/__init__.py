"""Fcam2 - bancada CAM para FreeCAD.

Pacote principal da workbench. A interface gráfica só é importada pelos
módulos que precisam dela; o núcleo e o documento funcionam também no
FreeCADCmd.
"""

from .version import __version__

__all__ = ["__version__"]
