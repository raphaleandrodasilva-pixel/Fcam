#!/usr/bin/env bash
# Suíte rápida (dia a dia): pula os testes lentos de tests/slow_tests.txt.
# Antes de commit/push rode a completa: scripts/test.sh
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export FCAM_ROOT="$ROOT"
export FCAM_QUICK=1
exec freecad.cmd -c "import sys; sys.path.insert(0, '$ROOT'); exec(open('$ROOT/tests/run_all.py', encoding='utf-8').read())"
