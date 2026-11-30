# Changelog

## 0.1.0 (1 December 2026)

- AST scanner with relative-import resolution and three kinds of import (top, lazy,
  typing).
- Graph stored in a single Relate file with `:Module`, `:External` and `:IMPORTS` (with line
  numbers).
- Commands: `scan`, `stats`, `top`, `cycles` (strongly connected groups with an example
  loop), `impact`, `why` (shortest chain with lines), and `query` for raw Cypher.
- Example graphs of requests 2.34.2 and scikit-learn 1.9.1; 10 tests.
