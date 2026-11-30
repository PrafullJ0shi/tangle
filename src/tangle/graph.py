"""Store and query the import graph in Relate (https://relatedb.ai), an embedded graph
database with Cypher. The whole graph lives in one .rl file.

Schema:
  (:Module {name, path, loc, is_package, top})   top = first part of the dotted name
  (:External {name})                              a third-party or standard-library package
  (:Module)-[:IMPORTS {kind, line, count}]->(:Module | :External)
  (:Scan {root, modules, edges, externals, errors})   one node describing the scan
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import relate

from .scan import ScanResult, resolve


def open_db(path: str | Path, fresh: bool = False, read_only: bool = False):
    p = Path(path)
    if fresh and p.exists():
        shutil.rmtree(p) if p.is_dir() else os.remove(p)
    if read_only and not p.exists():
        raise FileNotFoundError(f"{p} does not exist; run `tangle scan` first")
    return relate.connect(str(p), read_only=read_only)


def store(conn, res: ScanResult) -> dict:
    edges = resolve(res)
    mods = [{"name": m.name, "path": m.path, "loc": m.loc, "is_package": m.is_package,
             "top": m.name.split(".")[0]} for m in res.modules.values()]
    exts = sorted({e["dst"] for e in edges if e["external"]})
    conn.execute("UNWIND $rows AS r CREATE (:Module {name: r.name, path: r.path, loc: r.loc, "
                 "is_package: r.is_package, top: r.top})", {"rows": mods})
    conn.execute("UNWIND $names AS n CREATE (:External {name: n})", {"names": exts})
    internal = [e for e in edges if not e["external"]]
    external = [e for e in edges if e["external"]]
    conn.execute("UNWIND $rows AS r MATCH (a:Module {name: r.src}), (b:Module {name: r.dst}) "
                 "CREATE (a)-[:IMPORTS {kind: r.kind, line: r.line, count: r.count}]->(b)", {"rows": internal})
    conn.execute("UNWIND $rows AS r MATCH (a:Module {name: r.src}), (b:External {name: r.dst}) "
                 "CREATE (a)-[:IMPORTS {kind: r.kind, line: r.line, count: r.count}]->(b)", {"rows": external})
    summary = {"root": Path(res.root).name, "modules": len(mods), "edges": len(internal),
               "external_edges": len(external), "externals": len(exts), "errors": len(res.errors)}
    conn.execute("CREATE (:Scan {root: $root, modules: $modules, edges: $edges, "
                 "external_edges: $external_edges, externals: $externals, errors: $errors})", summary)
    return summary


def rows(conn, query: str, params: dict | None = None) -> list[dict]:
    return [dict(r) for r in conn.execute(query, params or {})]


def kinds_filter(kinds: list[str]) -> str:
    return "[" + ", ".join(f"'{k}'" for k in kinds) + "]"


def stats(conn) -> dict:
    s = rows(conn, "MATCH (s:Scan) RETURN s.root AS root, s.modules AS modules, s.edges AS edges, "
                   "s.external_edges AS external_edges, s.externals AS externals, s.errors AS errors")[0]
    s["by_kind"] = {r["kind"]: r["n"] for r in rows(conn, "MATCH (:Module)-[r:IMPORTS]->(:Module) "
                                                         "RETURN r.kind AS kind, count(*) AS n ORDER BY kind")}
    return s


def most_imported(conn, limit=10) -> list[dict]:
    return rows(conn, "MATCH (m:Module)<-[r:IMPORTS]-(:Module) RETURN m.name AS module, "
                      "count(DISTINCT startNode(r)) AS importers ORDER BY importers DESC, module LIMIT $k", {"k": limit})


def most_importing(conn, limit=10) -> list[dict]:
    return rows(conn, "MATCH (m:Module)-[r:IMPORTS]->(:Module) RETURN m.name AS module, "
                      "count(DISTINCT endNode(r)) AS imports ORDER BY imports DESC, module LIMIT $k", {"k": limit})


def externals(conn, limit=15) -> list[dict]:
    return rows(conn, "MATCH (e:External)<-[:IMPORTS]-(m:Module) RETURN e.name AS package, "
                      "count(DISTINCT m) AS modules ORDER BY modules DESC, package LIMIT $k", {"k": limit})


def impact(conn, module: str, kinds=("top", "lazy")) -> list[str]:
    """Every module that imports `module`, directly or through others."""
    q = ("MATCH (m:Module {name: $name})<-[rs:IMPORTS*1..]-(d:Module) "
         f"WHERE all(r IN rs WHERE r.kind IN {kinds_filter(list(kinds))}) "
         "RETURN DISTINCT d.name AS name ORDER BY name")
    return [r["name"] for r in rows(conn, q, {"name": module})]


def why(conn, a: str, b: str) -> list[dict] | None:
    """A shortest import chain from a to b, with the line of each import."""
    q = ("MATCH p = shortestPath((x:Module {name: $a})-[:IMPORTS*]->(y {name: $b})) "
         "RETURN [n IN nodes(p) | n.name] AS names, [r IN relationships(p) | r.line] AS lines, "
         "[r IN relationships(p) | r.kind] AS kinds, [n IN nodes(p) | n.path] AS paths")
    r = rows(conn, q, {"a": a, "b": b})
    if not r:
        return None
    r = r[0]
    return [{"module": n, "path": p, "line": ln, "kind": k}
            for n, p, ln, k in zip(r["names"], r["paths"], r["lines"] + [None], r["kinds"] + [None])]


def cycles(conn, max_len: int = 6, kinds=("top",)) -> list[list[str]]:
    """Distinct import cycles up to max_len modules, using only the given kinds of import."""
    q = (f"MATCH p = (a:Module)-[rs:IMPORTS*1..{int(max_len)}]->(a) "
         f"WHERE all(r IN rs WHERE r.kind IN {kinds_filter(list(kinds))}) "
         "RETURN [n IN nodes(p) | n.name] AS c")
    seen, out = set(), []
    for r in rows(conn, q):
        c = r["c"][:-1]
        if len(set(c)) != len(c):
            continue  # a walk that repeats a module is not a simple cycle
        i = c.index(min(c))
        canon = tuple(c[i:] + c[:i])
        if canon not in seen:
            seen.add(canon)
            out.append(list(canon))
    return sorted(out, key=lambda c: (len(c), c))
