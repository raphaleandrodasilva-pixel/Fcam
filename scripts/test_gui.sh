#!/usr/bin/env bash
# Teste de integração da workbench dentro do FreeCAD com GUI (offscreen).
# Requer o addon instalado em UserAppData/Mod/Fcam2 (veja o README).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export FCAM_ROOT="$ROOT"
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}"
exec freecad "$ROOT/tests/gui_smoke.py"
