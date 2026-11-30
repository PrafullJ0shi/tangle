"""Find every module in a source tree and every import it makes, using Python's own parser.

Each import is classified by when it runs:
  top     at import time (module level, including inside if/try blocks and class bodies)
  lazy    inside a function, so it runs only when the function is called
  typing  inside `if TYPE_CHECKING:`, so it never runs
Only "top" imports can cause a circular-import error.
"""
from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path

SKIP_DIRS = {".git", ".hg", ".venv", "venv", "env", "__pycache__", "node_modules", "build", "dist", ".tox", ".mypy_cache"}


@dataclass
class Module:
    name: str
    path: str
    loc: int
    is_package: bool


@dataclass
class Import:
    src: str
    target: str      # dotted name as written, resolved for relative imports
    names: list[str]  # for "from x import a, b"
    line: int
    kind: str        # top | lazy | typing


@dataclass
class ScanResult:
    root: str
    modules: dict[str, Module] = field(default_factory=dict)
    imports: list[Import] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)  # path, message


def module_name(path: Path, root: Path) -> tuple[str, bool]:
    rel = path.relative_to(root).with_suffix("")
    parts = list(rel.parts)
    if (root / "__init__.py").exists():   # the root is itself a package: names start with it
        parts = [root.name] + parts
    is_pkg = parts[-1] == "__init__"
    if is_pkg:
        parts = parts[:-1]
    return ".".join(parts), is_pkg


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or \
           (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")


class _Visitor(ast.NodeVisitor):
    def __init__(self, mod: Module):
        self.mod, self.out, self.depth, self.typing = mod, [], 0, 0

    def kind(self):
        return "typing" if self.typing else ("lazy" if self.depth else "top")

    def _func(self, node):
        self.depth += 1
        self.generic_visit(node)
        self.depth -= 1

    visit_FunctionDef = visit_AsyncFunctionDef = visit_Lambda = _func

    def visit_If(self, node: ast.If):
        if _is_type_checking(node.test):
            self.typing += 1
            for n in node.body:
                self.visit(n)
            self.typing -= 1
            for n in node.orelse:
                self.visit(n)
        else:
            self.generic_visit(node)

    def visit_Import(self, node: ast.Import):
        for a in node.names:
            self.out.append(Import(self.mod.name, a.name, [], node.lineno, self.kind()))

    def visit_ImportFrom(self, node: ast.ImportFrom):
        base = node.module or ""
        if node.level:
            pkg = self.mod.name.split(".") if self.mod.is_package else self.mod.name.split(".")[:-1]
            up = node.level - 1
            if up > len(pkg):
                return  # beyond the top of the tree; Python would raise ImportError
            pkg = pkg[:len(pkg) - up] if up else pkg
            base = ".".join(pkg + ([base] if base else []))
        self.out.append(Import(self.mod.name, base, [a.name for a in node.names], node.lineno, self.kind()))


def scan(root: str | Path, exclude: set[str] | None = None) -> ScanResult:
    """Scan a directory. Module names are dotted paths relative to `root`."""
    root = Path(root).resolve()
    res = ScanResult(str(root))
    skip = SKIP_DIRS | set(exclude or ())
    files = sorted(p for p in root.rglob("*.py") if not (set(p.relative_to(root).parts[:-1]) & skip))
    for f in files:
        name, is_pkg = module_name(f, root)
        try:
            src = f.read_text(encoding="utf-8")
            tree = ast.parse(src, filename=str(f))
        except (SyntaxError, UnicodeDecodeError, ValueError) as e:
            res.errors.append((str(f.relative_to(root)), str(e).split("\n")[0]))
            continue
        m = Module(name, f.relative_to(root).as_posix(), sum(1 for ln in src.splitlines() if ln.strip()), is_pkg)
        res.modules[name] = m
        v = _Visitor(m)
        v.visit(tree)
        res.imports.extend(v.out)
    return res


def resolve(res: ScanResult) -> list[dict]:
    """Turn imports into edges: to an internal module when one matches, else to an external
    top-level package. Returns one edge per (source, target, kind), with the first line and
    the number of import statements."""
    mods = res.modules
    edges: dict[tuple[str, str, str], dict] = {}

    def longest_internal(dotted: str) -> str | None:
        parts = dotted.split(".")
        for i in range(len(parts), 0, -1):
            cand = ".".join(parts[:i])
            if cand in mods:
                return cand
        return None

    for imp in res.imports:
        targets = []
        if imp.names:  # from X import a, b: a may itself be a submodule
            for n in imp.names:
                sub = f"{imp.target}.{n}" if imp.target else n
                if n != "*" and sub in mods:
                    targets.append(sub)
                else:
                    targets.append(imp.target)
        else:
            targets.append(imp.target)
        for t in dict.fromkeys(targets):
            if not t:
                continue
            internal = longest_internal(t)
            dst, ext = (internal, False) if internal else (t.split(".")[0], True)
            if dst == imp.src:
                continue
            key = (imp.src, dst, imp.kind)
            e = edges.get(key)
            if e:
                e["count"] += 1
                e["line"] = min(e["line"], imp.line)
            else:
                edges[key] = {"src": imp.src, "dst": dst, "external": ext, "kind": imp.kind,
                              "line": imp.line, "count": 1}
    return list(edges.values())
