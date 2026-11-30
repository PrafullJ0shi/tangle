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


def edges(conn, kinds) -> list[tuple[str, str]]:
    q = ("MATCH (a:Module)-[r:IMPORTS]->(b:Module) "
         f"WHERE r.kind IN {kinds_filter(list(kinds))} RETURN a.name AS a, b.name AS b")
    return [(r["a"], r["b"]) for r in rows(conn, q)]


def impact(conn, module: str, kinds=("top", "lazy")) -> list[str]:
    """Every module that imports `module`, directly or through others.

    Walks the graph one hop at a time with Cypher (breadth first), so the cost grows with
    the number of modules, not with the number of paths between them.
    """
    q = ("MATCH (d:Module)-[r:IMPORTS]->(m:Module) WHERE m.name IN $frontier "
         f"AND r.kind IN {kinds_filter(list(kinds))} RETURN DISTINCT d.name AS name")
    seen, frontier = {module}, [module]
    while frontier:
        found = [r["name"] for r in rows(conn, q, {"frontier": frontier})]
        frontier = [n for n in found if n not in seen]
        seen.update(frontier)
    seen.discard(module)
    return sorted(seen)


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


def tangles(conn, kinds=("top",), ignore_parents: bool = False) -> list[dict]:
    """Groups of modules that reach each other through imports (strongly connected
    components with more than one module), each with one shortest example cycle.

    Every module in a group can be reached from every other, so changing one can break an
    import in any of them. With ignore_parents, imports from a submodule to one of its own
    parent packages are left out; that pattern is common and usually works. Edges come from Cypher; the grouping is Tarjan's algorithm.
    """
    adj: dict[str, list[str]] = {}
    for a, b in edges(conn, kinds):
        if ignore_parents and a.startswith(b + "."):
            continue  # a submodule importing its own package: usually intentional
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, [])
    groups = scc(adj)
    out = []
    for g in groups:
        if len(g) < 2:
            continue
        members = set(g)
        start = min(g)
        out.append({"size": len(g), "modules": sorted(g), "example": shortest_cycle(adj, start, members)})
    return sorted(out, key=lambda d: (-d["size"], d["modules"]))


def scc(adj: dict[str, list[str]]) -> list[list[str]]:
    """Tarjan's strongly connected components, iterative (no recursion limit)."""
    index, low, on, stack, out, counter = {}, {}, set(), [], [], [0]
    for root in sorted(adj):
        if root in index:
            continue
        work = [(root, iter(sorted(adj[root])))]
        index[root] = low[root] = counter[0]; counter[0] += 1
        stack.append(root); on.add(root)
        while work:
            v, it = work[-1]
            nxt = next(it, None)
            if nxt is not None:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter[0]; counter[0] += 1
                    stack.append(nxt); on.add(nxt)
                    work.append((nxt, iter(sorted(adj[nxt]))))
                elif nxt in on:
                    low[v] = min(low[v], index[nxt])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop(); on.discard(w); comp.append(w)
                    if w == v:
                        break
                out.append(comp)
    return out


def shortest_cycle(adj, start, members) -> list[str]:
    """Breadth-first search for the shortest cycle through `start` inside `members`."""
    prev, q = {start: None}, [start]
    while q:
        nq = []
        for v in q:
            for w in sorted(adj[v]):
                if w not in members:
                    continue
                if w == start:
                    path = [v]
                    while prev[path[-1]] is not None:
                        path.append(prev[path[-1]])
                    return path[::-1]
                if w not in prev:
                    prev[w] = v
                    nq.append(w)
        q = nq
    return [start]
