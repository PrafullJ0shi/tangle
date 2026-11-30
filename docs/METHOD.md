# Method

## Scanning

`tangle scan PATH` walks every `.py` file under PATH (skipping `.git`, virtual environments,
`build`, `dist`, caches, and any `--exclude` folder names) and parses it with Python's own
`ast` module, so nothing is imported or executed. Files that do not parse are listed and
skipped.

Module names are dotted paths relative to PATH. If PATH itself contains `__init__.py`, it is
treated as a package and its name starts every module name (`requests/models.py` becomes
`requests.models`).

## Resolving imports

| Statement | Edge to |
|---|---|
| `import a.b.c` | the longest internal module among `a.b.c`, `a.b`, `a` |
| `from a.b import c` | `a.b.c` if it is a module, otherwise `a.b` |
| `from . import x`, `from ..pkg import y` | resolved against the importing module's package, as Python does |
| anything not in the tree | an `:External` node named after its top-level package |

An import of a missing submodule (`from ..missing import x`) still points at its nearest
existing parent package, because Python runs that package's `__init__.py` first.

## Kinds of import

- **top**: runs when the module is imported (module level, including `if`/`try` blocks and
  class bodies).
- **lazy**: inside a function or lambda; runs only when called.
- **typing**: inside `if TYPE_CHECKING:`; never runs.

Only top imports can cause a circular-import error, so `tangle cycles` uses them by default.

## The graph in Relate

The scan is written to one Relate store file (default `tangle.rl`):

```text
(:Module {name, path, loc, is_package, top})
(:External {name})
(:Module)-[:IMPORTS {kind, line, count}]->(:Module | :External)
(:Scan {root, modules, edges, external_edges, externals, errors})
```

Several import statements between the same two modules with the same kind become one edge,
with the first line number and a count. Nodes and edges are created with `UNWIND` batches.

## Queries

| Command | How |
|---|---|
| `stats`, `top` | Cypher aggregations over `:IMPORTS` |
| `why A B` | Cypher `shortestPath` from A to B, returning each module's path and import line |
| `impact M` | breadth-first: repeated one-hop Cypher queries over reverse `:IMPORTS` edges, so the cost grows with the number of modules, not the number of paths |
| `cycles` | edges fetched with Cypher, grouped into strongly connected components (Tarjan's algorithm); each group gets one shortest example loop found by breadth-first search |
| `query` | any read-only Cypher you write |

An early version enumerated cycles with a variable-length Cypher pattern
(`(a)-[:IMPORTS*1..6]->(a)`). On scikit-learn the number of paths explodes, so cycles are now
grouped as components instead, which is linear in the size of the graph. `impact` was changed
from an unbounded variable-length pattern to a breadth-first walk for the same reason.

`--ignore-parents` leaves out imports from a submodule to one of its own parent packages
(`sklearn.base` doing `from sklearn import __version__`). That pattern is a loop in the graph,
but it is common and works as long as the parent defines the name before importing the
submodule.
