<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/banner-dark.png">
    <img alt="tangle: map a Python project's imports into a Relate graph and query it" src="docs/assets/banner-light.png" width="100%">
  </picture>
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-0F6E6E"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-0F6E6E">
  <img alt="Tests: 10 passed" src="https://img.shields.io/badge/pytest-10%20passed-0F6E6E">
  <a href="https://relatedb.ai"><img alt="Graph: Relate, single file" src="https://img.shields.io/badge/graph-Relate%20single%20file-0F6E6E"></a>
  <a href="docs/RESULTS.md"><img alt="scikit-learn: 351 modules mapped" src="https://img.shields.io/badge/scikit--learn-351%20modules-0F6E6E"></a>
</p>

# tangle: a Python import graph and circular import finder, stored in a Relate graph database

**tangle** maps every import in a Python project into a graph and answers the questions you
ask before changing code: what depends on this module, why does A end up importing B, and
where are the import loops? The graph is stored in one [Relate](https://relatedb.ai) file, so
every answer is a short Cypher query, and the file can be kept, shared and queried later
without scanning again.

**Project page:** [prafullj0shi.github.io/tangle](https://prafullj0shi.github.io/tangle/)

## Use case

In a large codebase, a change to one module can break modules you have never opened, and a
new import can create a circular-import error that only shows up at run time. The
relationships that matter are **module imports module** (with the line, and whether it runs
at import time, lazily inside a function, or only for type checking) and **module uses
outside package**. tangle turns those into a graph and gives four answers:

- `impact M`: every module that depends on M, directly or through others.
- `why A B`: the shortest import chain from A to B, with file and line for each step.
- `cycles`: groups of modules that import each other in a loop, with one example loop each.
- `top`: the most imported modules and the most used outside packages.

| Loops in scikit-learn | Why and impact |
|---|---|
| ![17 import-time loop groups in scikit-learn, none left without parent-package imports](docs/assets/demo-cycles.png) | ![The import chain from requests.api to requests.compat with lines; 237 modules depend on sklearn.utils.validation](docs/assets/demo-why-impact.png) |

## How it works

```mermaid
flowchart LR
  P["Python project<br/>*.py files"] -->|"AST scan"| S["scan.py<br/>resolve imports"]
  S -->|"Module, External, IMPORTS"| R[("tangle.rl<br/>Relate single file")]
  R -->|Cypher| Q["impact · why · cycles · top · query"]
```

## How it uses Relate

- **Mode:** single file (`tangle.rl` by default; examples in [`examples/`](examples)).
- **Why this mode:** the graph is a build artefact of one codebase. One file can be written
  by `tangle scan`, committed next to the code or attached to a CI run, opened read-only by
  every later command, and inspected by anyone with Relate. No server to run, and an
  in-memory graph would have to be rebuilt for every question.
- **What the graph models:**

```text
(:Module {name, path, loc, is_package, top})
(:External {name})                                   a third-party or standard-library package
(:Module)-[:IMPORTS {kind, line, count}]->(:Module | :External)   kind: top | lazy | typing
(:Scan {root, modules, edges, external_edges, externals, errors})
```

- **Queries:** `why` is a Cypher `shortestPath`; `impact` is a breadth-first walk of one-hop
  Cypher queries; `top` and `stats` are Cypher aggregations; `cycles` reads the edges with
  Cypher and groups them into strongly connected components. `tangle query` runs any Cypher
  you write. Details and the reasons behind each choice: [docs/METHOD.md](docs/METHOD.md).

## Setup and run

Python 3.10 or newer. On Windows (PowerShell):

```powershell
git clone https://github.com/PrafullJ0shi/tangle
cd tangle
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

On macOS or Linux, use `python3 -m venv .venv` and `source .venv/bin/activate` instead.
This installs `relate-db` (the embedded Relate engine) from PyPI.

Query the committed example graphs straight away:

```powershell
tangle stats  --db examples\sklearn.rl
tangle cycles --db examples\sklearn.rl
tangle cycles --db examples\sklearn.rl --ignore-parents
tangle why requests.api requests.compat --db examples\requests.rl
tangle impact sklearn.utils.validation --db examples\sklearn.rl
tangle query "MATCH (m:Module)-[r:IMPORTS {kind: 'lazy'}]->(e:External) RETURN e.name AS package, count(*) AS n ORDER BY n DESC LIMIT 3" --db examples\sklearn.rl
```

Scan your own project (writes `tangle.rl`):

```powershell
tangle scan path\to\your\project --exclude tests
tangle top
tangle cycles --strict      # exit code 1 if there are import-time loops, for CI
```

Every command takes `--json`.

## Where the data lives

- [`examples/sklearn.rl`](examples/sklearn.rl): Relate single-file store of scikit-learn
  1.9.1 (351 modules, 1,774 internal imports, 676 KB).
- [`examples/requests.rl`](examples/requests.rl): requests 2.34.2 (19 modules, 80 internal
  imports, 80 KB).
- `tangle.rl` in the working folder for your own scans (change it with `--db`).

Open a store with any Relate client, for example in Python:

```python
import relate
conn = relate.connect("examples/sklearn.rl", read_only=True)
conn.execute("MATCH (m:Module)<-[:IMPORTS]-(d) RETURN m.name AS m, count(d) AS n ORDER BY n DESC LIMIT 3").data()
```

## Results

On the installed copies of requests 2.34.2 and scikit-learn 1.9.1 ([full results](docs/RESULTS.md)):

| | requests | scikit-learn |
|---|---|---|
| Modules / internal imports | 19 / 80 | 351 / 1,774 |
| Import-time loop groups | 0 | 17 (90 modules) |
| ... without submodule-to-parent imports | 0 | 0 |
| Store file | 80 KB | 676 KB |
| Scan and store | 0.07 s | 1.26 s |

All 17 scikit-learn loops go through a submodule importing its own package (`sklearn/base.py`
line 17 imports `from sklearn import __version__`, while `sklearn/__init__.py` line 70
imports `sklearn.base`), a pattern that works when the order is right. requests has a loop
only through type-checking imports, which never run.

## Tests

```powershell
pytest                              # 10 tests on a fixture project
python scripts/build_examples.py    # rebuild examples/*.rl and docs/results.json
```

Result on 1 December 2026: 10 passed, 0 failed.

## Project layout

```text
src/tangle/scan.py      AST scanner and import resolution
src/tangle/graph.py     Relate store, Cypher queries, loop grouping
src/tangle/cli.py       the tangle command
examples/*.rl           Relate graphs of requests and scikit-learn
scripts/                example and results builder
docs/                   method, results, roadmap
tests/                  pytest suite and a small fixture project
```

## Documentation

[Method](docs/METHOD.md) · [Results](docs/RESULTS.md) · [Roadmap](docs/ROADMAP.md) ·
[Changelog](CHANGELOG.md) · [Design notes](DESIGN.md)

## Roadmap

- `tangle diff old.rl new.rl`: new loops and new dependents introduced by a change, for pull
  request checks.
- Layer rules ("`app.ui` must not import `app.db`") checked with Cypher.
- An interactive view that loads the `.rl` file in the browser.

Full list: [docs/ROADMAP.md](docs/ROADMAP.md).

## Limits

- Static analysis only, so `importlib.import_module(name)` and other dynamic imports are not
  seen.
- Compiled extension modules are not nodes.
- Tested on two real projects (requests and scikit-learn) and a fixture; very large monorepos
  have not been measured.

## Credits

Built on [Relate](https://github.com/relatedb/relate) (`relate-db` 1.4.0). Example graphs are
of [requests](https://github.com/psf/requests) (Apache 2.0) and
[scikit-learn](https://github.com/scikit-learn/scikit-learn) (BSD 3-Clause); only their import
structure is stored, not their code. Fonts in the banner: Sora and Fira Code (SIL Open Font
License). This project was built with AI-assisted coding. Every number in it comes from a
script in this repository and can be re-run.

## Licence

MIT. See [LICENSE](LICENSE).
