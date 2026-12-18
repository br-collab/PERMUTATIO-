"""Inventory of every domain term the repository defines, each with its source.

SIMULATOR, NO REAL MONEY, NOT A BANK.

Reads the code (static parse, nothing is imported or run) and the charter tables, and
lists each term with the file and line it comes from. It writes nothing unless asked:

    uv run python scripts/ontology_inventory.py            # counts and homonyms
    uv run python scripts/ontology_inventory.py --out terms.csv

The inventory is raw material. The curated core terms are `data/ontology_core.json`,
and `tests/order_16/` checks that each of them still has its source. Line numbers
here are informational and move whenever a file is edited, so no test depends on them.
"""

from __future__ import annotations

import argparse
import ast
import csv
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
MARKER = "SIMULATOR, NO REAL MONEY, NOT A BANK."
CHARTER = "docs/governance/PERMUTATIO-POL-001-v0_12.md"
DRAFT = "docs/governance/ORDER-TREASURY-ORCHESTRATION-DRAFT.md"
FIELDS = ["origin", "kind", "term", "parent", "value", "source", "gloss"]

Row = dict[str, str]


def _first_line(node: ast.AST) -> str:
    doc = ast.get_docstring(node) if isinstance(node, ast.ClassDef | ast.Module) else None
    return doc.strip().splitlines()[0][:200] if doc else ""


def _class_kind(node: ast.ClassDef) -> str:
    bases = [ast.unparse(b) for b in node.bases]
    if any("Enum" in b for b in bases):
        return "enum"
    if any("dataclass" in ast.unparse(d) for d in node.decorator_list):
        return "dataclass"
    if any("Protocol" in b for b in bases):
        return "protocol"
    if any("Error" in b or "Exception" in b for b in bases):
        return "exception"
    return "class"


def code_terms(root: Path = ROOT) -> list[Row]:
    rows: list[Row] = []
    for path in sorted((root / "permutatio").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                kind = _class_kind(node)
                rows.append(_row("code", kind, node.name, "", "", f"{rel}:{node.lineno}", node))
                for item in node.body:
                    rows.extend(_members(rel, node, kind, item))
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id.isupper():
                        value = ast.unparse(node.value)[:120]
                        source = f"{rel}:{node.lineno}"
                        rows.append(_row("code", "constant", target.id, "", value, source))
    return rows


def _members(rel: str, cls: ast.ClassDef, kind: str, item: ast.stmt) -> list[Row]:
    out: list[Row] = []
    if kind == "enum" and isinstance(item, ast.Assign):
        for target in item.targets:
            if isinstance(target, ast.Name):
                term = f"{cls.name}.{target.id}"
                value = ast.unparse(item.value)
                out.append(
                    _row("code", "enum_member", term, cls.name, value, f"{rel}:{item.lineno}")
                )
    elif (
        kind == "dataclass"
        and isinstance(item, ast.AnnAssign)
        and isinstance(item.target, ast.Name)
    ):
        term = f"{cls.name}.{item.target.id}"
        value = ast.unparse(item.annotation)
        out.append(_row("code", "field", term, cls.name, value, f"{rel}:{item.lineno}"))
    return out


def _row(
    origin: str, kind: str, term: str, parent: str, value: str, source: str, node: Any = None
) -> Row:
    gloss = _first_line(node) if node is not None else ""
    return {
        "origin": origin,
        "kind": kind,
        "term": term,
        "parent": parent,
        "value": value,
        "source": source,
        "gloss": gloss,
    }


def _clean(cell: str) -> str:
    return re.sub(r"\s+", " ", cell.replace("`", "").replace("**", "")).strip()


def _table(lines: list[str], heading: str, nth: int = 1) -> list[tuple[int, list[str]]]:
    """The nth table after the first line that starts with `heading`, without its header."""
    start = next((i for i, line in enumerate(lines) if line.startswith(heading)), None)
    if start is None:
        raise ValueError(f"heading not found: {heading}")
    seen, i = 0, start + 1
    while i < len(lines):
        if not lines[i].startswith("|"):
            i += 1
            continue
        block: list[tuple[int, list[str]]] = []
        while i < len(lines) and lines[i].startswith("|"):
            cells = [_clean(c) for c in lines[i].strip().strip("|").split("|")]
            block.append((i + 1, cells))
            i += 1
        seen += 1
        if seen == nth:
            return block[2:]
    return []


def document_terms(root: Path = ROOT) -> list[Row]:
    charter = (root / CHARTER).read_text(encoding="utf-8").splitlines()
    draft = (root / DRAFT).read_text(encoding="utf-8").splitlines()
    readme = (root / "README.md").read_text(encoding="utf-8").splitlines()
    rows: list[Row] = []

    def add(kind: str, term: str, source: str, value: str = "", gloss: str = "", parent: str = ""):
        rows.append(_row("document", kind, term, parent, value, source, None) | {"gloss": gloss})

    for ln, c in _table(charter, "## Acronyms"):
        add("acronym", c[0], f"{CHARTER}:{ln}", gloss=c[1])
    for ln, c in _table(charter, "### 8.1 Authority tiers"):
        add("authority_tier", c[0], f"{CHARTER}:{ln}", value=c[1], gloss=c[2])
    for ln, c in _table(charter, "### 8.2 The workforce"):
        add("agent_role", c[0], f"{CHARTER}:{ln}", value=f"class={c[1]}; max_tier={c[2]}")
    for ln, c in _table(charter, "### 8.8 Know Your Agent"):
        add("kya_register_field", f"KYA.{c[0]}", f"{CHARTER}:{ln}", gloss=f"{c[1]} | {c[2]}")
    for n, kind in ((1, "disposition"), (2, "funding_disposition")):
        for ln, c in _table(charter, "### 8.6 The exception message standard", n):
            add(kind, c[0], f"{CHARTER}:{ln}", gloss=f"{c[1]} | {c[2]}")
    for ln, c in _table(charter, "### 8.5 Explainability"):
        add("xai_audience", f"Audience.{c[0]}", f"{CHARTER}:{ln}", gloss=c[1])
    for ln, c in _table(draft, "## Management and authority"):
        add("principal", c[0], f"{DRAFT}:{ln}", gloss=f"{c[1]} | {c[2]}")
    for ln, c in _table(readme, "## Segments and limits"):
        add("segment", c[0], f"README.md:{ln}", value=f"{c[1]} | {c[2]} | {c[3]}")
    for i, line in enumerate(charter):
        m = re.match(r"^(?:\d+\.\s+)?\*\*(B\d+)\.\s+([^*]+)\*\*", line)
        if m:
            add("binding_rule", m.group(1), f"{CHARTER}:{i + 1}", value=m.group(2).strip(". "))
    return rows


def homonyms(root: Path = ROOT) -> dict[str, list[str]]:
    """Class names defined in more than one module, whatever their kind."""
    found: dict[str, list[str]] = defaultdict(list)
    for path in sorted((root / "permutatio").rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef):
                found[node.name].append(f"{rel}:{node.lineno}")
    return {name: where for name, where in found.items() if len(where) > 1}


def inventory(root: Path = ROOT) -> list[Row]:
    return document_terms(root) + code_terms(root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=MARKER)
    parser.add_argument("--out", type=Path, default=None, help="write the inventory as CSV")
    args = parser.parse_args(argv)
    rows = inventory()
    print(MARKER)
    kinds: dict[str, int] = defaultdict(int)
    for row in rows:
        kinds[f"{row['origin']}:{row['kind']}"] += 1
    print(f"{len(rows)} terms")
    for key in sorted(kinds):
        print(f"  {key}: {kinds[key]}")
    print("class names defined in more than one module:")
    for name, where in homonyms().items():
        print(f"  {name}: {', '.join(where)}")
    if args.out is not None:
        with args.out.open("w", newline="", encoding="utf-8") as handle:
            handle.write(f"# {MARKER}\n")
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
