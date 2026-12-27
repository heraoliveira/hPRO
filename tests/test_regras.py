"""O próprio conferidor de regras (docs/REGRAS.md x testes)."""
import importlib.util
from pathlib import Path

_p = Path(__file__).resolve().parent.parent / "tools" / "conferir_regras.py"
_spec = importlib.util.spec_from_file_location("conferir_regras", _p)
cr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cr)


def test_rules_document_matches_tests():
    assert cr.check() == []


def test_checker_catches_missing_unknown_and_repeated(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "docs" / "REGRAS.md").write_text(
        "O próximo código livre é o **RN-003**.\n### RN-001 — a\n### RN-003 — c\n### RN-003 — c de novo\n", "utf-8")
    (tmp_path / "tests" / "test_x.py").write_text(
        "def test_rn001_ok():\n    pass\n\ndef test_rn009_nada():\n    pass\n", "utf-8")
    errs = "\n".join(cr.check(tmp_path))
    assert "RN-003 aparece mais de uma vez" in errs and "RN-003 (c de novo) não tem teste" in errs
    assert "RN-009, que não existe" in errs and "já não é o RN-003" in errs
    assert "RN-001" not in errs
