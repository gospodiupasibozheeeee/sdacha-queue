#!/usr/bin/env python3
"""Traceability check: reglament → specs → contract.

Checks:
1. every §N.M reference in the specs, active deltas, PRD and contract points to an existing clause of
   the reglament edition in force;
2. every requirement in the specs and active deltas cites a clause or an owner decision (D-NN);
3. every error code from ErrorCode in the contract is mapped to a reglament clause or marked as
   technical (the table in the ErrorCode description);
4. every error code mentioned in the specs exists in the contract, and vice versa — every
   non-technical contract code is covered by at least one scenario.

Run: python3 tools/check_refs.py  (standard library only)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tools.reglament import active_text, points  # noqa: E402

SPECS = sorted((ROOT / "openspec" / "specs").glob("*/spec.md"))
CONTRACT = ROOT / "api" / "openapi.yaml"
PRD = ROOT / "docs" / "product" / "PRD.md"
DECISIONS = ROOT / "docs" / "product" / "owner-decisions.md"


def cited(text: str, valid: set[str] | None = None) -> set[str]:
    out = set()
    for m in re.finditer(r"§\s?(\d+(?:\.\d+)?)(?:\s?[–-]\s?(\d+(?:\.\d+)?))?", text):
        a, b = m.group(1), m.group(2)
        out.add(a)
        if not b:
            continue
        out.add(b)
        section, _, start = a.partition(".")
        end_section, _, end = b.partition(".")
        if section != end_section or not start or not end:
            continue
        if valid is None:
            valid = points(active_text()[1])
        for i in range(int(start), int(end)):
            ref = f"{section}.{i}"
            out.add(ref)
            if ref not in valid:
                break
    return out


def has_delta(text: str) -> bool:
    text = re.sub(r"<!--.*?-->", "", text.lstrip("\ufeff"), flags=re.S)
    for section in re.split(r"^## ", text, flags=re.M)[1:]:
        title, _, body = section.partition("\n")
        title = title.strip().rstrip("#").strip().lower()
        if title in ("added requirements", "modified requirements"):
            for block in re.split(r"^### Requirement: ", body, flags=re.M)[1:]:
                name, _, rule = block.partition("\n")
                description, _, example = rule.partition("#### Scenario: ")
                scenario, _, steps = example.partition("\n")
                if name.strip() and description.strip() and scenario.strip() and steps.strip():
                    return True
        if title == "removed requirements" and re.search(r"^(?:[-*+] )?`?### Requirement: \S", body, re.M):
            return True
        if title == "renamed requirements":
            names = re.findall(r"(FROM|TO):\s*`?### Requirement: \S", body)
            if "FROM" in names and "TO" in names:
                return True
    return False


def main() -> int:
    reg_id, reg_text = active_text()
    valid = points(reg_text)
    decisions_text = DECISIONS.read_text(encoding="utf-8")
    decisions = set(re.findall(r"\|\s*(D-\d+)\s*\|", decisions_text)) | set(
        re.findall(r"^\s*-\s+\*\*(D-\d+)\.", decisions_text, re.M)
    )
    errors: list[str] = []

    contract = CONTRACT.read_text(encoding="utf-8")
    deltas = sorted((ROOT / "openspec/changes").glob("*/specs/*/spec.md"))
    for path in [*SPECS, *deltas, PRD, CONTRACT]:
        for ref in sorted(cited(path.read_text(encoding="utf-8"), valid) - valid):
            errors.append(f"{path.relative_to(ROOT)}: §{ref} is not in {reg_id}")

    spec_codes: set[str] = set()
    for spec in [*SPECS, *deltas]:
        text = spec.read_text(encoding="utf-8")
        if spec in SPECS:
            spec_codes |= set(re.findall(r"`\d{3} ([A-Z_]+)`", text))
        elif not has_delta(text):
            errors.append(f"{spec.relative_to(ROOT)}: missing requirement change or scenario")
        for block in re.split(r"^### Requirement: ", text, flags=re.M)[1:]:
            title, _, body = block.partition("\n")
            head = body.split("#### Scenario")[0]
            refs = re.findall(r"D-\d+", head)
            if not cited(head, valid) and not refs:
                errors.append(f"{spec.relative_to(ROOT)}: requirement «{title}» has no reglament reference")
            for d in sorted(set(re.findall(r"D-\d+", body)) - decisions):
                errors.append(f"{spec.relative_to(ROOT)}: «{title}» references a missing {d}")

    enum = re.search(r"ErrorCode:\n(?:.*\n)*?\s+enum:\n((?:\s+- [A-Z_]+\n)+)", contract)
    codes = re.findall(r"- ([A-Z_]+)", enum.group(1)) if enum else []
    mapping = dict(re.findall(r"-\s+([A-Z_]+):\s*(.+)", contract))
    technical = {c for c, v in mapping.items() if v.strip() == "technical"}
    for code in codes:
        if code not in mapping:
            errors.append(f"api/openapi.yaml: code {code} is not mapped to a reglament clause")
        elif code not in technical and not cited(mapping[code], valid) and not re.search(r"D-\d+", mapping[code]):
            errors.append(f"api/openapi.yaml: code {code}: «{mapping[code]}» — no § reference")
    for code in sorted(spec_codes - set(codes)):
        errors.append(f"openspec: code {code} is in a scenario but not in the contract")
    for code in sorted(set(codes) - technical - spec_codes):
        errors.append(f"api/openapi.yaml: code {code} is not covered by any OpenSpec scenario")

    for e in errors:
        print("ERROR:", e)
    print(f"{reg_id}: clauses {len(valid)}; specs {len(SPECS)}; deltas {len(deltas)}; error codes {len(codes)}; "
          f"trace errors {len(errors)}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
