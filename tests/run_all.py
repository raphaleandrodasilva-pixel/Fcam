"""Roda a suíte de testes dentro do FreeCADCmd.

Uso:
    scripts/test.sh          # suíte completa (antes de commit/push)
    scripts/test_quick.sh    # suíte rápida: pula os testes de tests/slow_tests.txt

Variáveis:
    FCAM_QUICK=1      pula os testes lentos listados em tests/slow_tests.txt
    FCAM_DURATIONS=N  mostra os N testes mais lentos no fim (atualizar a lista)
"""

import os
import sys
import unittest

ROOT = os.environ.get("FCAM_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
TESTS = os.path.join(ROOT, "tests")
if TESTS not in sys.path:
    sys.path.insert(0, TESTS)


def _iter_tests(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _iter_tests(item)
        else:
            yield item


def _slow_ids() -> set:
    path = os.path.join(TESTS, "slow_tests.txt")
    try:
        with open(path, encoding="utf-8") as fh:
            return {ln.strip() for ln in fh if ln.strip() and not ln.lstrip().startswith("#")}
    except OSError:
        return set()


suite = unittest.defaultTestLoader.discover(TESTS, pattern="test_*.py", top_level_dir=TESTS)
if os.environ.get("FCAM_QUICK"):
    slow = _slow_ids()
    kept = [t for t in _iter_tests(suite) if t.id() not in slow]
    print(f"Suíte rápida: {len(kept)} testes ({len(slow)} lentos pulados; rode scripts/test.sh antes do commit).")
    suite = unittest.TestSuite(kept)
kwargs = {}
if os.environ.get("FCAM_DURATIONS"):
    kwargs["durations"] = int(os.environ["FCAM_DURATIONS"])
result = unittest.TextTestRunner(verbosity=2, **kwargs).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
