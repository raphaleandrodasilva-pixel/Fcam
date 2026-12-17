#!/usr/bin/env bash
# Teste de fumaça da interface (offscreen) dentro do FreeCADCmd.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export FCAM_ROOT="$ROOT"
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}"
exec freecad.cmd -c "exec(open('$ROOT/tests/ui_smoke.py', encoding='utf-8').read())"
