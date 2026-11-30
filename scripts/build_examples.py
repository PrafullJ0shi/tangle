"""Scan two real packages into examples/*.rl and record the numbers in docs/results.json.

python scripts/build_examples.py

Uses the installed copies of requests and scikit-learn (their versions are recorded), with
scikit-learn's test folders excluded so the graph shows the library itself.
"""
import importlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from tangle import graph as G  # noqa: E402
from tangle.scan import scan  # noqa: E402

TARGETS = [("requests", "requests", [], "requests.compat"),
           ("sklearn", "scikit-learn", ["tests", "_test_common"], "sklearn.utils.validation")]
out = {}
for mod, dist, exclude, probe in TARGETS:
    pkg = importlib.import_module(mod)
    path = Path(pkg.__file__).parent
    t0 = time.perf_counter()
    res = scan(path, exclude=set(exclude))
    db = ROOT / "examples" / f"{mod}.rl"
    conn = G.open_db(db, fresh=True)
    s = G.store(conn, res)
    conn.close()
    scan_s = time.perf_counter() - t0
    conn = G.open_db(db, read_only=True)
    t1 = time.perf_counter()
    top = G.tangles(conn)
    t_cyc = time.perf_counter() - t1
    noparent = G.tangles(conn, ignore_parents=True)
    anyk = G.tangles(conn, kinds=("top", "lazy", "typing"))
    t2 = time.perf_counter()
    imp = G.impact(conn, probe)
    t_imp = time.perf_counter() - t2
    out[mod] = {
        "distribution": dist, "version": pkg.__version__, "excluded_folders": exclude,
        "modules": s["modules"], "internal_imports": s["edges"], "by_kind": G.stats(conn)["by_kind"],
        "outside_packages": s["externals"], "skipped_files": s["errors"],
        "store_bytes": db.stat().st_size,
        "cycle_groups_import_time": {"groups": len(top), "modules": sum(g["size"] for g in top),
                                     "largest": top[0]["size"] if top else 0},
        "cycle_groups_without_parent_imports": {"groups": len(noparent), "modules": sum(g["size"] for g in noparent),
                                                "examples": [g["example"] for g in noparent[:3]]},
        "cycle_groups_any_import": {"groups": len(anyk), "modules": sum(g["size"] for g in anyk)},
        "most_imported": G.most_imported(conn, 5),
        "impact_probe": {"module": probe, "dependents": len(imp)},
        "seconds": {"scan_and_store": round(scan_s, 2), "cycles": round(t_cyc, 3), "impact": round(t_imp, 3)},
    }
    print(mod, json.dumps(out[mod]["cycle_groups_import_time"]), out[mod]["modules"], out[mod]["store_bytes"])
(ROOT / "docs" / "results.json").write_text(json.dumps(out, indent=2) + "\n")
