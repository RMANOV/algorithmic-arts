# CHITIN association experiments, 10 November 2026

This isolated experiment imports the exact fifteen Windows source files frozen
for the 5 November context experiment. SHA-256 values match both the archived
PACKAGE_MANIFEST and the reserved source freeze. The reported integration commit
5a071c1 is not present in the public Git remote. The snapshot is reproduced by
content, not represented as a verified current running Windows checkout.

The public baseline `_move` has the same AST as the archived Windows kernel.
Neither source is edited. New coordination changes only target steering. New
pair diagnostics invoke the actual movement kernel with fixed goals, preserving
separation, obstacle projection and movement energy charges. They do not claim
to reproduce the full application session or its metabolism and combat.

The coordinated trial uses ContextPolicy PURE as its strong A0 reference,
maintains the original action selector, combat/reproduction/food/metal accounting,
and isolates exogenous random streams. A1 uses fixed cohesion; A2 gates the same
cohesion using current local threat, crowding and obstacle context. Alignment is
a separately labelled exploratory arm using only previously seen ally positions.

The pair candidate uses one retained local waypoint after observed stagnation.
Both actors use the same relative-side rule, with no UID-based privilege. The
no-separation ablation is an unsafe diagnostic. No candidate is deployed.

All constants, seeds, stopping rules, contrasts, resource limits and precision
calculations are in protocol.json. Development output is kept separately. The
evaluation runner requires a clean committed tree and writes outside the repo.
Only one primary contrast per experiment is prespecified; other cells/metrics
are exploratory Pareto comparisons, not secretly combined utility scores.

Commands (from the repository root):

```sh
python3 -B -m unittest discover -s experiments/chitin_association -p 'test_*.py' -v
python3 -B experiments/chitin_association/experiment.py --experiment coordination --phase evaluation --protocol experiments/chitin_association/protocol.json --output /absolute/new/output
python3 -B experiments/chitin_association/recount.py /absolute/new/output
```

Use `--experiment deadlock` for the separate pair study. Evaluation output must
not already exist; failed or invalid attempts remain intact. Raw gzip JSONL,
freeze, receipt, aggregates and independent raw-ledger recount are distinct
artifacts. The recount does not import this runner or any simulator module.

License: this repository's MIT license; source remains attributed to RMANOV.
