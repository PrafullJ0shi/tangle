"""Command line: tangle scan | stats | top | cycles | impact | why | query."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from . import graph as G
from .scan import scan

DEFAULT_DB = "tangle.rl"


def _out(a, data, text):
    if a.json:
        print(json.dumps(data, indent=2, default=str))
    else:
        print(text())


def cmd_scan(a) -> int:
    res = scan(a.path, exclude=set(a.exclude or []))
    if not res.modules:
        print(f"tangle: no Python files under {a.path}", file=sys.stderr)
        return 2
    conn = G.open_db(a.db, fresh=True)
    s = G.store(conn, res)
    conn.close()
    print(f"Scanned {s['modules']} modules in {res.root}")
    print(f"  {s['edges']} imports between them, {s['external_edges']} to {s['externals']} outside packages")
    for path, msg in res.errors[:5]:
        print(f"  ! skipped {path}: {msg}")
    print(f"Graph written to {a.db}")
    return 0


def cmd_stats(a) -> int:
    c = G.open_db(a.db, read_only=True)
    s = G.stats(c)
    _out(a, s, lambda: "\n".join([
        f"{s['root']}: {s['modules']} modules, {s['edges']} internal imports "
        f"({', '.join(f'{v} {k}' for k, v in s['by_kind'].items())}), "
        f"{s['externals']} outside packages"]))
    return 0


def cmd_top(a) -> int:
    c = G.open_db(a.db, read_only=True)
    d = {"most_imported": G.most_imported(c, a.n), "most_importing": G.most_importing(c, a.n),
         "outside_packages": G.externals(c, a.n)}

    def text():
        w = max([len(r["module"]) for r in d["most_imported"] + d["most_importing"]] + [10])
        lines = ["Most imported (modules that import it)"]
        lines += [f"  {r['module']:<{w}}  {r['importers']:>4}" for r in d["most_imported"]]
        lines += ["", "Imports the most (modules it imports)"]
        lines += [f"  {r['module']:<{w}}  {r['imports']:>4}" for r in d["most_importing"]]
        lines += ["", "Outside packages (modules that use it)"]
        lines += [f"  {r['package']:<{w}}  {r['modules']:>4}" for r in d["outside_packages"]]
        return "\n".join(lines)
    _out(a, d, text)
    return 0


def cmd_cycles(a) -> int:
    c = G.open_db(a.db, read_only=True)
    kinds = ["top", "lazy", "typing"] if a.all else ["top"]
    t = G.tangles(c, kinds, a.ignore_parents)

    def text():
        what = "any import" if a.all else "import-time imports"
        if not t:
            return f"No import cycles through {what}."
        n = sum(g["size"] for g in t)
        lines = [f"{len(t)} group(s) of modules import each other in a loop through {what} ({n} modules):"]
        for g in t[:a.limit]:
            ex = g["example"]
            lines.append(f"  {g['size']} modules, e.g. " + " -> ".join(ex + [ex[0]]))
        if len(t) > a.limit:
            lines.append(f"  ... and {len(t) - a.limit} more (--limit)")
        return "\n".join(lines)
    _out(a, t, text)
    return 1 if t and a.strict else 0


def cmd_impact(a) -> int:
    c = G.open_db(a.db, read_only=True)
    if not G.rows(c, "MATCH (m:Module {name: $n}) RETURN m.name AS n", {"n": a.module}):
        print(f"tangle: no module named {a.module!r} in {a.db}", file=sys.stderr)
        return 2
    kinds = ["top", "lazy", "typing"] if a.typing else ["top", "lazy"]
    deps = G.impact(c, a.module, kinds)
    total = G.stats(c)["modules"]
    _out(a, deps, lambda: f"{len(deps)} of {total} modules depend on {a.module}, directly or indirectly"
         + ("" if not deps else ":\n" + "\n".join("  " + d for d in deps[:a.limit])
            + (f"\n  ... and {len(deps) - a.limit} more (--limit)" if len(deps) > a.limit else "")))
    return 0


def cmd_why(a) -> int:
    c = G.open_db(a.db, read_only=True)
    chain = G.why(c, a.source, a.target)
    if chain is None:
        print(f"{a.source} does not import {a.target}, directly or indirectly.")
        return 1

    def text():
        lines = [f"{a.source} reaches {a.target} in {len(chain) - 1} step(s):"]
        for i, s in enumerate(chain[:-1]):
            lines.append(f"  {s['module']}  ({s['path']}:{s['line']}, {s['kind']})")
            lines.append("    imports")
        lines.append(f"  {chain[-1]['module']}")
        return "\n".join(lines)
    _out(a, chain, text)
    return 0


def cmd_query(a) -> int:
    c = G.open_db(a.db, read_only=True)
    r = G.rows(c, a.cypher)
    print(json.dumps(r, indent=2, default=str))
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tangle", description="Map a Python project's imports into a Relate graph and ask questions about it.")
    p.add_argument("--version", action="version", version=f"tangle {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, hlp):
        s = sub.add_parser(name, help=hlp)
        s.add_argument("--db", default=DEFAULT_DB, help=f"graph file (default {DEFAULT_DB})")
        s.add_argument("--json", action="store_true")
        s.set_defaults(func=fn)
        return s

    s = add("scan", cmd_scan, "scan a source tree and write the graph")
    s.add_argument("path")
    s.add_argument("--exclude", action="append", help="skip folders with this name, e.g. tests (repeatable)")
    add("stats", cmd_stats, "size of the graph")
    add("top", cmd_top, "most imported and most importing modules").add_argument("-n", type=int, default=10)
    s = add("cycles", cmd_cycles, "find groups of modules that import each other in a loop")
    s.add_argument("--all", action="store_true", help="include lazy and type-checking imports")
    s.add_argument("--ignore-parents", action="store_true", help="leave out submodules importing their own package")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--strict", action="store_true", help="exit with 1 if there are cycles")
    s = add("impact", cmd_impact, "everything that depends on a module")
    s.add_argument("module")
    s.add_argument("--typing", action="store_true", help="include type-checking-only imports")
    s.add_argument("--limit", type=int, default=30)
    s = add("why", cmd_why, "the shortest import chain from one module to another")
    s.add_argument("source")
    s.add_argument("target")
    add("query", cmd_query, "run your own Cypher query").add_argument("cypher")
    return p


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    try:
        return a.func(a)
    except FileNotFoundError as e:
        print(f"tangle: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
