# Results

From `python scripts/build_examples.py`, run on 1 December 2026 against the installed copies
of requests 2.34.2 and scikit-learn 1.9.1 (scikit-learn's `tests` and `_test_common` folders
excluded). Raw output: [results.json](results.json). Both graphs are committed in
[`examples/`](../examples) and can be queried without scanning.

| | requests | scikit-learn |
|---|---|---|
| Modules | 19 | 351 |
| Internal imports (top / lazy / typing) | 80 (61 / 0 / 19) | 1,774 (1,741 / 31 / 2) |
| Outside packages used | 42 | 93 |
| Store file | 80 KB | 676 KB |
| Import-time loop groups | 0 | 17 groups, 90 modules, largest 18 |
| ... without submodule-to-parent imports | 0 | 0 |
| Loop groups counting every import | 1 group of 8 | 10 groups, 190 modules |
| Scan and store | 0.07 s | 1.26 s |
| `cycles` | 0.001 s | 0.010 s |
| `impact` | 0.001 s (`requests.compat`: 13 dependents) | 0.022 s (`sklearn.utils.validation`: 237 dependents) |

Times are from one run on a shared cloud CPU.

## What the graphs show

- **requests** has no import-time loops. Its 8-module loop exists only through the 19
  type-checking imports (for example `requests._types` and `requests.cookies` refer to each
  other's types), which never run.
- **scikit-learn** has 17 import-time loop groups, and every one of them goes through a
  submodule importing its own parent package. `sklearn/__init__.py` imports `sklearn.base`
  (line 70), and `sklearn/base.py` imports `from sklearn import __version__` (line 17). With
  `--ignore-parents` no loops remain. This is a deliberate, working pattern, and it is why
  that option exists.
- The most imported scikit-learn module is `sklearn.utils._param_validation` (147 modules),
  ahead of `sklearn.utils.validation` (141) and `sklearn.base` (132). A change to
  `sklearn.utils.validation` can reach 237 of the 351 modules.
- The lazy imports in scikit-learn are mostly optional dependencies: 9 each of matplotlib
  and pandas (`tangle query`, see the README).

## Checks

- 10 pytest tests on a small fixture project with relative imports, `TYPE_CHECKING`, lazy
  imports, a missing module, a syntax error and a known loop.
- `impact` is checked against a plain Python reverse search over the same edges.
- The component grouping is checked on a hand-made graph with a known answer.

## Limits

- Static analysis: imports built at run time (`importlib.import_module(name)`, `__import__`)
  are not seen.
- `from x import *` points at `x` only.
- Compiled extension modules (`.so`, `.pyd`) are not modules in the graph; imports of them
  point at their parent package.
- Only Python files; no Cython `.pyx`.
