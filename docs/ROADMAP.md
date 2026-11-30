# Roadmap

- [ ] `tangle diff old.rl new.rl`: new loops and new dependents introduced by a change, for
      pull request checks.
- [ ] Layer rules ("`app.ui` must not import `app.db`") checked with Cypher and reported with
      the offending line.
- [ ] An interactive view using Relate's WebAssembly build, loading the `.rl` file in the
      browser.
- [ ] Track `importlib.import_module("literal")` calls.
- [ ] Function-level call edges for the most imported modules.
