# Bounded OODA proposal DSL

This is an **offline, deterministic, typed proposal language** for a CHITIN research fixture. It cannot change the live game, dispatch tools, mutate SQLite, execute generated Python/shell, send messages or grant authority. The existing imperial controller does not run it. It does not claim Turing completeness, accurate predictions, strategic superiority, or a full Predictive OODA Memory OS implementation.

Sources: [Predictive OODA Memory OS v1.1](https://drive.google.com/file/d/14pl1nfHZdhUTTTWBcEIYWUSKDtyQqLZ8/view) and [CHITIN strategic assessment](https://drive.google.com/file/d/1-am0cKoWsvAtuz0ZzZF4YhBCscgoMKxd/view). The OS document is a design contract, not a report of runtime completion.

Each accepted program has a `Seq` root and executes a sequence, `If` branch and bounded `Repeat` before any output is released. Whitelisted primitives are `Read` of selected observation fields, `If` predicates (`ge`, `lt`, `is_legal`), `Propose` of a named existing action, and `Goal` for actor-alive at a finite tick horizon. All branches, including unselected ones, are syntax-checked; `Repeat` is 1–8, AST maximum 64 nodes/depth 10, inputs 16 KiB, global execution fuel 128, outputs at most 8. Nested loops share the single budget. Missing facts remain UNKNOWN: an UNKNOWN predicate stops and returns `unresolved`, never selects the else branch, and discards partial proposals.

The snapshot carries seed, episode, actor, model and source hashes and a knowledge cutoff equal to its observation tick. Canonical hash binds the whole candidate cohort and each goal to that snapshot; the bounded deadline and actor are explicit. A legal-action list is **an assertion in the supplied snapshot**, not a standalone proof that live actions remain eligible; any future executor must independently recheck authoritative current eligibility and safety. This prototype supplies no executor. Static schema and hashes do not authenticate input values or prevent a dishonest producer from encoding false information in an otherwise valid value.

The `dsl_demo.py` runner creates a fresh isolated `ImperialWorld`, records a real observation, and appends the JSON program and proposal **before** its ordinary `_choose` executes. The proposal never replaces that choice. It appends the actual action and actual actor-alive observation at the fixed deadline. If the actual action differs from proposed candidates, the conditional goal is `excluded_unchosen`; an early halt is censored and missing/late measurement unresolved. A `Goal` is a desired condition, `probability=null`; the result is not a prediction calibrated against a measured baseline and no unchosen action is observed.

Example (choose a *new* file under Downloads):

```
python -B CHITIN/lab/ooda_shadow/dsl_demo.py --seed 42 --out C:/Users/rmanov/Downloads/chitin-ooda-dsl-demo.jsonl
```

`dsl_demo.replay(path, expected_head=...)` re-evaluates the proposal from the recorded snapshot and program, checks action/tick and evidence order, and never runs the simulator or invokes a model. The JSONL writer is single-writer, bounded and hash-linked. Without a final hash saved **independently** of the file, a full rewrite and rehash or deletion cannot be detected. The demo is one decision, not complete game telemetry, and it provides neither independently verified external evidence nor semantic/production acceptance of the OODA specification. See the sibling `README.md` for evidence limitations.
