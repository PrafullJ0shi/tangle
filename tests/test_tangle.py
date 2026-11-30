import json
from pathlib import Path

import pytest

from tangle import cli
from tangle import graph as G
from tangle.scan import resolve, scan

FIX = Path(__file__).parent / "fixtures" / "shop"


@pytest.fixture(scope="module")
def res():
    return scan(FIX)


@pytest.fixture()
def db(tmp_path, res):
    path = tmp_path / "shop.rl"
    conn = G.open_db(path, fresh=True)
    G.store(conn, res)
    conn.close()
    return path


def edge_set(res):
    return {(e["src"], e["dst"], e["kind"]) for e in resolve(res)}


def test_module_names_and_errors(res):
    assert set(res.modules) == {"shop", "shop.orders", "shop.inventory", "shop.reports",
                                "shop.payments", "shop.payments.gateway"}
    assert res.modules["shop.payments"].is_package
    assert [p for p, _ in res.errors] == ["broken.py"]


def test_relative_and_absolute_imports_resolve(res):
    e = edge_set(res)
    assert ("shop", "shop.orders", "top") in e
    assert ("shop.orders", "shop.inventory", "top") in e          # from . import inventory
    assert ("shop.orders", "shop.payments", "top") in e           # from .payments import charge
    assert ("shop.inventory", "shop.orders", "top") in e          # from shop import orders
    assert ("shop.payments.gateway", "shop.inventory", "top") in e  # from .. import inventory
    assert ("shop.payments.gateway", "shop", "top") in e          # ..missing still runs shop/__init__


def test_import_kinds(res):
    e = edge_set(res)
    assert ("shop.orders", "shop.reports", "typing") in e
    assert ("shop.reports", "shop.payments.gateway", "lazy") in e
    assert ("shop.orders", "decimal", "lazy") in e
    ext = {(x["src"], x["dst"]) for x in resolve(res) if x["external"]}
    assert ("shop.inventory", "json") in ext and ("shop.payments.gateway", "os") in ext


def test_graph_file_is_persistent(db):
    conn = G.open_db(db, read_only=True)
    s = G.stats(conn)
    assert s["modules"] == 6 and s["errors"] == 1
    assert s["by_kind"]["typing"] == 1


def test_impact_walks_reverse_edges(db, res):
    conn = G.open_db(db, read_only=True)
    got = G.impact(conn, "shop.inventory")
    # cross-check with a plain Python reverse search over the same edges
    rev = {}
    for e in resolve(res):
        if not e["external"] and e["kind"] in ("top", "lazy"):
            rev.setdefault(e["dst"], set()).add(e["src"])
    seen, todo = set(), ["shop.inventory"]
    while todo:
        for s in rev.get(todo.pop(), ()):
            if s not in seen:
                seen.add(s)
                todo.append(s)
    seen.discard("shop.inventory")
    assert got == sorted(seen)


def test_why_gives_lines(db):
    chain = G.why(G.open_db(db, read_only=True), "shop", "shop.inventory")
    assert [c["module"] for c in chain] == ["shop", "shop.orders", "shop.inventory"]
    assert chain[0]["line"] == 1 and chain[1]["line"] == 3


def test_tangles(db):
    conn = G.open_db(db, read_only=True)
    t = G.tangles(conn)
    assert len(t) == 1 and set(t[0]["modules"]) == {"shop", "shop.orders", "shop.inventory",
                                                     "shop.payments", "shop.payments.gateway"}
    t2 = G.tangles(conn, ignore_parents=True)
    # orders -> payments -> gateway -> inventory -> orders remains without the parent edge
    assert [g["modules"] for g in t2] == [["shop.inventory", "shop.orders", "shop.payments", "shop.payments.gateway"]]
    assert t2[0]["example"] == ["shop.inventory", "shop.orders"]


def test_scc_matches_a_known_graph():
    adj = {"a": ["b"], "b": ["c"], "c": ["a", "d"], "d": ["e"], "e": ["d"], "f": []}
    comps = sorted(sorted(c) for c in G.scc(adj))
    assert comps == [["a", "b", "c"], ["d", "e"], ["f"]]
    assert G.shortest_cycle(adj, "a", {"a", "b", "c"}) == ["a", "b", "c"]


def test_cli_end_to_end(tmp_path, capsys):
    db = str(tmp_path / "g.rl")
    assert cli.main(["scan", str(FIX), "--db", db]) == 0
    assert "Scanned 6 modules" in capsys.readouterr().out
    assert cli.main(["cycles", "--db", db, "--strict"]) == 1
    capsys.readouterr()
    assert cli.main(["impact", "shop.orders", "--db", db, "--json"]) == 0
    assert "shop.inventory" in json.loads(capsys.readouterr().out)
    assert cli.main(["query", "MATCH (m:Module) RETURN count(m) AS n", "--db", db]) == 0
    assert json.loads(capsys.readouterr().out) == [{"n": 6}]
    assert cli.main(["impact", "nope", "--db", db]) == 2
    assert cli.main(["stats", "--db", str(tmp_path / "missing.rl")]) == 2


def test_example_store_opens():
    conn = G.open_db(Path(__file__).parents[1] / "examples" / "requests.rl", read_only=True)
    assert G.stats(conn)["modules"] == 19
