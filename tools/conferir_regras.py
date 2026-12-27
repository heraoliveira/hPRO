"""Confere docs/REGRAS.md contra os testes.

- toda regra (### RN-xxx) tem ao menos um teste com `rnxxx` no nome;
- nenhum teste cita código que não existe;
- nenhum código aparece duas vezes no documento, nem passa do “próximo código livre”.
Uso: python tools/conferir_regras.py  (sai com código 1 se algo estiver errado)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEAD = re.compile(r"^### RN-(\d{3}) — (.+)$", re.M)
NEXT = re.compile(r"próximo código livre é o \*\*RN-(\d{3})")
TEST = re.compile(r"^\s*(?:async\s+)?def (test_\w+)\(", re.M)
CITE = re.compile(r"rn(\d{3})")


def rules(text: str) -> tuple[dict[str, str], list[str]]:
    """({código: título}, repetidos)"""
    found: dict[str, str] = {}
    dup: list[str] = []
    for code, title in HEAD.findall(text):
        if code in found:
            dup.append(code)
        found[code] = title
    return found, dup


def cited(tests_dir: Path) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for f in sorted(tests_dir.glob("test_*.py")):
        for name in TEST.findall(f.read_text("utf-8")):
            for code in CITE.findall(name):
                out.setdefault(code, []).append(f"{f.name}::{name}")
    return out


def check(root: Path = ROOT) -> list[str]:
    text = (root / "docs" / "REGRAS.md").read_text("utf-8")
    doc, dup = rules(text)
    tests = cited(root / "tests")
    errors = [f"RN-{c} aparece mais de uma vez em REGRAS.md" for c in dup]
    errors += [f"RN-{c} ({t}) não tem teste com 'rn{c}' no nome"
               for c, t in sorted(doc.items()) if c not in tests]
    errors += [f"{where} cita RN-{c}, que não existe em REGRAS.md"
               for c, ws in sorted(tests.items()) if c not in doc for where in ws]
    free = NEXT.search(text)
    if free and doc and max(doc) >= free[1]:
        errors.append(f"o próximo código livre já não é o RN-{free[1]}: existe a RN-{max(doc)}")
    return errors


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # console do Windows (cp1252) não tem ✓/✗
    errors = check()
    for e in errors:
        print("✗", e)
    if not errors:
        doc, _ = rules((ROOT / "docs" / "REGRAS.md").read_text("utf-8"))
        print(f"✓ {len(doc)} regras conferidas com os testes")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
