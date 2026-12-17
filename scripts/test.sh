#!/usr/bin/env bash
# Roda a suíte de testes dentro do FreeCADCmd (console do FreeCAD).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export FCAM_ROOT="$ROOT"
exec freecad.cmd -c "import sys; sys.path.insert(0, '$ROOT'); exec(open('$ROOT/tests/run_all.py', encoding='utf-8').read())"
