# Design

tangle answers the questions a developer asks before changing a Python codebase: what
depends on this module, why does A end up importing B, and where are the import cycles?
It stores the import graph in a Relate graph database so each question is one short Cypher
query, and so the graph file can be kept, shared and queried later without re-scanning.

## Principles

1. One file per graph. The scan writes a single `.rl` file that anyone can open with Relate
   and query with Cypher.
2. Show the evidence. Every edge keeps the line number of the import, so "why" answers can be
   checked in the source.
3. Separate import-time edges from lazy and type-checking-only imports, because only the
   first kind can cause circular-import errors.
4. Plain, aligned terminal output; `--json` for scripts.

## README tokens

| Role | Light | Dark |
|---|---|---|
| paper | `#FAF9F6` | `#14161A` |
| ink | `#1B1D22` | `#ECEAE5` |
| muted | `#5B606B` | `#A2A6AF` |
| accent | `#0F6E6E` | `#6FC7C2` |

Fonts: **Sora** for headings, **Fira Code** for code and output. No gradients, glows or
emoji.
